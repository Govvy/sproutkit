# Plan: S3-compatible storage driver with MinIO contract tests in CI

**Issue**: #1847 **Spec**: `specs/1847-s3-storage-driver/spec.md` (Status: Clarified)
**Conventions touched**: CONV-CFG-01, CONV-CFG-02. No deviation. No new HTTP error code.
**Area context**: partially missing — `.agents/areas/README.md` has no glob owning
`apps/api/src/storage/**` (same gap noted on #1846). `api-http` owns `settings.py`,
`.env.example`, `pyproject.toml`; `infra-ci` owns `.github/workflows/**`, `Makefile`,
`scripts/**`; `api-domain` was read for test commands. Storage-package placement follows
the #1846 precedent.

Parent decisions carried from #18: env-selected driver pattern (same as secrets/email),
async interface or sync work in a thread pool, private by default, local driver serves
app-signed expiring URLs and S3 uses service-signed presigned GET, one shared contract
suite runs in CI against MinIO, typed errors `NotFound` / `AccessDenied` /
`StorageUnavailable`, credentials and signed URLs never logged.

## Approach

### SDK and async strategy (AC-4, FR-003)

Add `boto3` as a runtime dependency and drive its sync S3 client from `asyncio.to_thread`
per SDK call. Precedents in tree: SMTP delivery in `apps/api/src/email/smtp.py:41`
(`asyncio.to_thread(self._deliver, ...)`) and every blocking call in
`apps/api/src/storage/local.py:282-285` (`LocalStorageAdapter._run`). The spec
clarification permits either a wrapped sync client or a native async client provided
streaming is unbuffered in memory and the event loop does not stall.

Rejected: `aioboto3`/`aiobotocore` — a second async HTTP stack (`aiohttp`) for no
contract gain; managed-transfer and presign semantics are less battle-tested against
MinIO than the sync client's; fake-client unit tests would need an async fake for every
method. Rejected as separate choice: `botocore` alone — technically sufficient (the
low-level client is botocore's), but client creation, the ambient credential chain, and
all documentation are `boto3`-shaped; the extra tree (`s3transfer`, `jmespath`) is the
accepted cost for the canonical entry point.

No boto3 managed transfer (`upload_fileobj`/`download_fileobj`) is used. Managed upload
needs a seekable file object and manages its own multipart/abort/retry behaviour, which
conflicts with the manual retry, checksum, and abort requirements below. All operations
use explicit client calls (`put_object`, `create_multipart_upload`, `upload_part`,
`complete_multipart_upload`, `abort_multipart_upload`, `get_object`, `head_object`,
`delete_object`, `delete_objects`, `list_objects_v2`, `copy_object`, `head_bucket`,
`generate_presigned_url`), confirmed as the botocore S3 client surface via Context7
(boto3/botocore docs checked for `Config` `addressing_style`, retry semantics, and
`TransferConfig` before writing this plan).

Client construction (in `apps/api/src/storage/s3.py`, lazy `import boto3` inside the
builder so importing the factory never pays the boto3 import for local/memory
deployments and fake-client tests need no boto3 network setup):

- `boto3.client("s3", endpoint_url=<endpoint or None>, region_name=<region>,
  aws_access_key_id=..., aws_secret_access_key=..., config=Config(...))`
- `Config(s3={"addressing_style": "path" | "virtual"},
  retries={"max_attempts": 0, ...}, request_checksum_calculation="when_required",
  connect_timeout=3, read_timeout=10)`. SDK retries are disabled so the driver's own
  retry loop (below) is the only retry layer — no double retries. Botocore semantics
  (Context7): `max_attempts` counts retries after the initial attempt,
  `total_max_attempts` counts initial plus retries; `0` means no SDK retry.
  `request_checksum_calculation="when_required"` stops botocore adding its own default
  CRC32 checksum/trailer; only the driver's explicit SHA-256 checksum is sent.
- Credentials: both parts present → passed explicitly; both absent → `None`/`None` so
  botocore resolves the ambient chain (environment, shared config, instance/IAM role);
  exactly one present → `ValueError` at construction naming both env vars (FR-013).
  Explicit credentials are never stored on the instance beyond client construction and
  never logged.
- Adapter constructor accepts an injected `client=` (fake in unit tests) and test-only
  knobs `retry_base_seconds` and `readiness_timeout_seconds`; neither is a runtime
  setting (FR-007 leaves settings beyond the bounds to implementation choice).

### Write path: spool, then manual multipart (AC-3, AC-4, AC-6, FR-006, FR-008)

Decision point problem: an `AsyncIterable[bytes]` has unknown length and unknown
SHA-256 until consumed, but S3 multipart metadata (where the SHA-256 is persisted) is
fixed at `create_multipart_upload` time, and a single-object checksum header needs the
digest before sending. Holding the stream in memory violates FR-003. The mechanism is
therefore the same spool the local driver already uses (`local.py:310-340`: `mkstemp`
temp file, stream chunks with incremental `hashlib.sha256`, then publish):

- `bytes` input: size known up front; digest computed once in a thread
  (`asyncio.to_thread(hashlib.sha256, data)`); no spool file.
- Stream input: spool to a `tempfile.mkstemp` file chunk by chunk on the event loop
  (hashlib update per chunk, as `local.py:322-326`), size counted. Spool removed in a
  `finally` (close + unlink in a thread), including on cancellation. Peak memory is one
  caller chunk plus one part; disk use equals object size (documented risk).
- Size known after spool/hash →
  - `size < threshold`: one `put_object` (`Body` = the bytes, or the spool file object
    rewound to 0; `ContentType`; `ChecksumSHA256`; `Metadata={"sha256": hex}`).
  - `size >= threshold`: manual multipart — `create_multipart_upload` (`ContentType`,
    `Metadata={"sha256": hex}` set here, at create), then sequential `upload_part`
    calls (part size below), then `complete_multipart_upload`. Sequential parts, one
    part in memory at a time; parallel parts are not required by the spec and are left
    out (throughput risk noted).
  - Exactly at threshold → multipart; one byte below → single (spec edge cases). With
    the spool the boundary is exact for both input kinds.
- Effective part size: `max(threshold, 5 MiB)` (5 MiB is the minimum part size every
  S3-compatible service accepts, spec edge case). The threshold decides single vs
  multipart; the part size only slices. A threshold configured below 5 MiB still
  produces valid uploads: non-final parts are at least 5 MiB, the final part may be
  smaller. Parts are read from the spool sequentially (one sync helper doing
  seek/read/hash/upload inside its thread); for bytes input parts are
  `memoryview` slices converted in the upload thread.
- Any failure or cancellation after `create_multipart_upload` →
  `abort_multipart_upload` best effort (single attempt, in a thread, errors swallowed
  and logged sanitised), then the mapped error is raised. A multipart upload is not
  visible at the key until complete, so an aborted/failed upload leaves a previous
  object intact and a new key absent (FR-008). `complete_multipart_upload` is the last
  step; nothing after it can fail the put except the follow-up head (below), and if
  that head fails the object is already complete — the returned error is then
  `StorageUnavailable` despite the object existing (documented residual risk; the head
  is a single retry-wrapped call immediately after complete).
- Returned `StoredObject` for multipart comes from a `head_object` after complete, so
  `put` and a later `head` return identical key/size/content type/sha256/etag (the
  complete response does not reliably carry an etag across S3-compatible services).
  Single put uses the `put_object` response etag; sha256 is the computed digest.
  Service etags are normalised by stripping surrounding double quotes in both paths.

### Checksum (AC-3, FR-006)

Algorithm: **SHA-256**, sent on every upload.

- Single: `put_object(..., ChecksumSHA256=<base64 raw digest>)`.
- Multipart: `upload_part(..., ChecksumSHA256=<base64 digest of that part>)` per part;
  no full-object checksum on `complete_multipart_upload` (full-object checksums are
  algorithm-dependent composites and are the least portable part across AWS/MinIO;
  per-part verification on receipt satisfies "the service can verify integrity on
  receipt" for every byte range).
- Justification: the SHA-256 is already computed incrementally for the contract via
  C-accelerated `hashlib` (zero extra pass); AWS accepts `x-amz-checksum-sha256` on
  put and per-part upload; MinIO accepts the SHA-256 checksum header and
  `request_checksum_calculation="when_required"` prevents botocore adding its own
  CRC32/trailer MinIO may not expect. The contract run against real MinIO is the gate
  for this choice; the fallback if MinIO rejects per-part SHA-256 is per-part CRC32
  (`zlib.crc32`, stdlib) with the persisted sha256 metadata unchanged — a one-helper
  change, recorded as a risk, not a silent second deviation.
- Persisted digest: user metadata `sha256` (set at put/create, preserved by `copy`
  with metadata directive COPY). `head` returns `Metadata["sha256"]` if present, else
  the etag if it is a bare 64-hex digest, else `""` (object written outside this
  driver; spec only requires driver-written objects to round-trip without re-reading
  the body).
- Etag is the service-provided value (quotes stripped); equality with sha256 is not
  promised on this driver — documented contract exception 1 of 2.

### Read path (AC-4, FR-003)

Mirror `_LocalIterator`/`_LocalOpen` (`local.py:441-488`):

- `get(key, chunk_size)` validates the key synchronously (contract tests expect
  `ValueError` at call time, `test_storage.py:170`) and returns `_S3Iterator`.
  First `__anext__` runs `get_object` in a thread (errors mapped there, so
  `NotFound` surfaces inside iteration as `test_storage.py:307` expects). Each
  `__anext__` runs `body.read(chunk_size)` in a thread — one chunk in memory.
  Exhaustion, read error, `aclose()`, and context exit all close the body in a thread.
- `open` is an async context manager yielding the same iterator; exit closes the body
  even if reading did not finish. `_open_effective(effective_key)` implements the same
  for already-prefixed keys (signed-download route only, `routes/storage.py:63`).
- Early stop releases the transfer (`body.close()` aborts the HTTP response) and a
  later read re-opens from the start (spec AC-4).

### Presigned GET and public URL (AC-7, FR-010, FR-011)

- `signed_url` override: validate key, `head` first (absent → `NotFound` via the same
  mapping as head, including the 403 rule below), then `generate_presigned_url(
  "get_object", Params={"Bucket", "Key", "ResponseContentDisposition":
  'attachment; filename="<download_name>"'} if download_name else without disposition,
  ExpiresIn=ttl)`. Signing is local CPU work on the real client, called synchronously
  (no I/O, no thread hop needed; fake clients implement it as a plain method).
  Expired/tampered behaviour is the service's (MinIO/AWS reject after expiry).
- Contract exception 2 of 2: the returned address is the service-signed presigned URL,
  not the app-served `/api/v1/storage/download?token=...` the local/memory drivers mint.
- `public_url` is **not** overridden. The inherited base implementation
  (`base.py:170-173`) composes the configured `STORAGE_PUBLIC_BASE_URL` with the
  effective key, and with no base configured returns the relative path `/<key>` — it
  never reads the endpoint or bucket, satisfying FR-011. Private by default: no ACL
  parameter is sent on any write (no `ACL`, no bucket policy call).
- `_head_effective` is implemented (route `routes/storage.py:52` calls it; an
  `AccessDenied` from it already maps to the existing 503 `storage_unavailable`).

### Readiness (AC-8, FR-014)

Additive base method: `StorageAdapter.ready() -> bool` with default `True` (local,
memory; both already fail construction on an unusable root). S3 overrides:

- One `head_bucket` call, no retry loop (readiness must answer in bounded time rather
  than hang on retries, spec edge cases), wrapped in
  `asyncio.wait_for(..., readiness_timeout_seconds)` default 5.0 s. Any exception —
  timeout, connection error, `NoSuchBucket`, `AccessDenied`, other 4xx/5xx — returns
  `False`. Success returns `True`. The driver never creates the bucket.
- Incomplete configuration: bucket is required at build (FR-002), so there is no handle
  to ask. The plan treats the build-time `ValueError` naming `STORAGE_S3_BUCKET` as the
  fail-closed surface for that case and records the tension with FR-014 wording as a
  risk (below); endpoint-unreachable and bucket-absent are answered `False` by
  `ready()` itself.

### Retry (AC-5, FR-007)

Own loop in the driver, botocore retries disabled (above). One helper wraps every SDK
call:

- `_call(fn, *, op, key, missing_key=None)`: up to 4 attempts total (`asyncio.to_thread`
  per attempt); transient failures sleep `retry_base_seconds * 2**attempt` (default
  base 0.1 s) plus full jitter `uniform(0, delay)` via `asyncio.sleep`, then retry.
  Definitive failures raise the typed mapping immediately (1 attempt). Exhaustion
  raises `StorageUnavailable` with a fixed sanitised message.
- Transient = botocore connection/timeout errors (`EndpointConnectionError`,
  `ConnectTimeoutError`, `ReadTimeoutError`, `ConnectionClosedError`), HTTP 429/5xx,
  and error codes `Throttling`, `ThrottlingException`, `RequestThrottled`,
  `SlowDown`, `RequestTimeout`, `ServiceUnavailable`, `InternalError`, `PriorRequestNotComplete`.
  Plain `ConnectionError`/`TimeoutError` are also classified transient (fake clients
  in tests raise these shapes).
- Definitive = everything else, mapped by error code/status (table under Data and
  contract changes). `NoCredentialsError` is definitive → `StorageUnavailable`.
- Multipart interplay: each part upload gets its own 4-attempt budget through the same
  helper (spec edge case); `create`/`complete` go through the helper too; `abort` is a
  single best-effort attempt outside the helper; `head_bucket` (readiness) is a single
  attempt outside the helper.

### 403-on-missing-key rule (AC-5, AC-9, FR-005, spec edge cases)

S3 services may answer `403` for an absent key in a private bucket when the caller
lacks list permission, indistinguishable from a real refusal at the key level. Rule:

1. `404` / `NoSuchKey` on a key operation → `NotFound`.
2. `403` / permission codes on a key operation (`head`, `get_object` initiation,
   copy source) → disambiguate with one `list_objects_v2` probe
   (`Prefix=<effective key>`, `MaxKeys=1`… exact-key check on the returned keys,
   since a prefix listing can return longer keys): probe finds the exact key →
   `AccessDenied`; probe succeeds and key is absent → `NotFound`; probe itself is
   denied → `AccessDenied` (absence cannot be proven, so no false `NotFound`).
3. `exists()` catches only `NotFound` → `False`; `AccessDenied` propagates, matching
   `local.py:386-391`.

In CI the test credentials are MinIO root-equivalent, so the probe succeeds and absent
keys map to `NotFound` (contract behaviour). With least-privilege credentials lacking
`ListBucket`, an absent key surfaces as `AccessDenied` — documented limitation, and
the spec edge case only requires honouring the contract "whenever the service provides
any way to tell absence from refusal"; the listing is that way. Treating every 403 as
`NotFound` was considered and rejected: real permission failures would masquerade as
missing objects.

### Other operations

- `delete`: `delete_object` (absent key is success at the service). `403` → the
  permission mapping without probe (delete of an absent key is not an error either
  way, so no disambiguation is needed).
- `delete_prefix`: loop `list_objects_v2` with the effective prefix (internal
  continuation tokens, not exposed), `delete_objects` in batches of ≤1000 keys,
  return the deleted count; a per-key `Errors` entry in a delete response →
  `StorageUnavailable` (permission code → `AccessDenied`). No matches → `0`.
- `list`: `list_objects_v2(Prefix=<effective prefix>, MaxKeys=page_size+1,
  StartAfter=<cursor>)`. Cursor is the last returned key (same semantics as local:
  `local.py:419-427`), not the opaque S3 continuation token — this keeps the existing
  contract test `list(cursor="zzz")` → empty page (`test_storage.py:145-146`) valid on
  MinIO. Fetching `page_size+1` detects a next page; `next_cursor` is the last key of
  the page or `None`. Each item is then `head_object`-ed for content type/sha256
  (list responses carry neither), mirroring local `list` heading every page key
  (`local.py:423-426`); cost is one head per item, bounded by `page_size` (risk noted).
- `copy`: `copy_object(CopySource={Bucket, Key: source}, MetadataDirective="COPY")`
  (server-side, preserves content type and the sha256 metadata, replaces destination),
  then return `head(destination)`. Absent source → `NotFound` (with the 403 probe).
  Single `copy_object` limit is 5 GiB; larger copies are out of scope and surface as
  `StorageUnavailable`.
- `head`/`exists`: `head_object` via the helper with `missing_key` set.
- Key byte length: logical-key rules are inherited unchanged (FR-004). An effective
  key over S3's 1024-byte limit (possible with a long prefix plus a 1024-character
  key) surfaces as the service's `InvalidArgument`/`KeyTooLong` → `StorageUnavailable`.
  No extra validation is added; contract fixture keys are ASCII without prefix and sit
  at exactly 1024 bytes, which S3 accepts.

### Logging (AC-10, FR-015)

One `logging.getLogger(__name__)` in `s3.py`. A small async context manager
`_operation(op, effective_key)` times each public operation and logs one line on exit:
`storage op=<op> key=<effective key> size=<size or -> outcome=<ok|error class>
duration_ms=<n>`. Size is set by `put`/`get` (bytes streamed for reads). Failure lines
log only the typed exception class name — never `str(exc)`, because underlying errors
can embed credentials or presigned URLs (spec edge case). All mapped exception
messages are fixed strings (`"storage unavailable"`, `"storage access denied"`,
`"storage key not found"`) without the underlying message. Unit tests raise fake
errors whose messages embed a secret-looking string and a signed URL and assert
neither appears in `caplog` output nor in the raised typed exception.

### CI MinIO wiring (AC-9, FR-016)

Add the MinIO service to the existing `api-test` job (`.github/workflows/ci.yml:32-43`;
today it has no `services:` block and no `if:` guard — the fleet-gated jobs are
`branch-guard-test`, `label-contract`, `release-notes`, `source-guard-test`,
`merge-queue-test`, all `if: vars.FLEET_WORKFLOWS == 'true'`). No new job, no fleet
guard: the contract run must happen in every `api-test` run, template and derived.

- Service: `minio/minio:RELEASE.<pinned>` — repo pinning style is floating minor tags
  in compose (`postgres:16-alpine`, `nats:2.10-alpine` in
  `infra/docker/docker-compose.dev.yml`); MinIO publishes only full `RELEASE.*` tags,
  so the pin is one full release tag, never `:latest`. The exact tag is verified with
  `docker pull` at implementation time (candidate `RELEASE.2025-04-22T22-12-26Z`;
  pull must succeed before commit). Env `MINIO_ROOT_USER`/`MINIO_ROOT_PASSWORD`
  (throwaway CI-only credentials, password ≥ 8 chars), port `9000:9000`, server command
  default. No in-container healthcheck `options` (the MinIO image's tooling is not
  relied on): a runner step polls `http://localhost:9000/minio/health/live` with
  `curl` up to 30×2 s and fails the step — hence the job — if MinIO never becomes
  ready.
- Job env (test-only names, distinct from runtime `STORAGE_S3_*`, following the
  `$NATS_URL` precedent in `tests/test_nats_integration.py:7-12`):
  `STORAGE_S3_CONTRACT_REQUIRED=1`, `S3_TEST_ENDPOINT_URL=http://localhost:9000`,
  `S3_TEST_ACCESS_KEY_ID`, `S3_TEST_SECRET_ACCESS_KEY`, `S3_TEST_REGION=us-east-1`.
- Fixture gate in `tests/test_storage.py`: the `storage` fixture gains an `"s3"` param.
  Required flag set → endpoint env must be present and a per-test bucket must be
  creatable, otherwise the fixture fails (never skips). Flag unset → probe the
  endpoint; unreachable → `pytest.skip(...)` with the local `docker run` command in the
  message, so `make api-test` stays green without a service and MinIO-backed cases are
  reported skipped locally, failed in CI (AC-9).
- Bucket per test: the s3 fixture creates a fresh bucket (`sproutkit-it-<uuid>`) via a
  raw boto3 client built from the test env, yields an adapter with no prefix (contract
  `list` assertions expect exact key sets), and best-effort deletes objects + bucket on
  teardown. The driver itself never creates a bucket (FR-014).
- `e2e.yml` is web-only (`web-e2e` job, main only): unchanged.

## Files to change

New files (paths mirror `storage/` layout, confirmed with `ls`):

- `apps/api/src/storage/s3.py` — `S3StorageAdapter(StorageAdapter)`: lazy boto3 client
  builder (addressing style, retries disabled, `when_required` checksums, timeouts,
  explicit-or-ambient credentials, bucket/pair validation), `_call` retry+error-mapping
  helper with the 403 listing probe, `_operation` logging helper, `put` (spool/bytes,
  single + manual multipart + abort), `_S3Iterator`/`_S3Open` streaming reads, `head`,
  `exists`, `delete`, `delete_prefix`, `list` (StartAfter cursor), `copy`,
  `signed_url` (presigned GET), `ready()` (`head_bucket`).
- `apps/api/tests/test_storage_s3.py` — fake-client unit tests (retry counts and
  classification, multipart boundary/part slicing/checksum capture, abort behaviour,
  readiness incl. timeout, logging sanitisation, presign form, addressing-style URL
  form, credential-pair and missing-bucket build errors, ambient-chain pass-through)
  plus S3-specific real-service cases (MinIO multipart round-trip with a lowered
  threshold, presigned fetch before/after expiry, unauthenticated GET refused,
  prefix applied). Separate file mirrors `tests/test_nats_integration.py` as the
  real-service precedent; the shared suite stays in `test_storage.py`.

Edited files (all confirmed with `ls`/`grep`/`read`):

- `apps/api/src/storage/base.py` — add `StorageDriver.S3 = "s3"` (`base.py:31-33`);
  add concrete `async def ready(self) -> bool: return True` to `StorageAdapter` after
  `copy` (`base.py:234-236`). Additive only; local/memory behaviour unchanged.
- `apps/api/src/storage/factory.py` — import `S3StorageAdapter`; add the `s3` branch
  to `build_storage()` (`factory.py:27-43`) passing the new settings plus the existing
  `common` kwargs; add `"s3"` to `_STORAGE_DRIVERS` so the unsupported-value message
  names it. Factory remains the only reader of `settings.storage_*` (CONV-CFG-01).
- `apps/api/src/settings.py` — seven additive fields after `storage_signed_url_ttl_seconds`
  (line 94), same block/comment style:
  `storage_s3_endpoint: str = ""`, `storage_s3_region: str = "us-east-1"`,
  `storage_s3_bucket: str = ""`, `storage_s3_path_style: bool = True`,
  `storage_s3_access_key_id: str = ""`, `storage_s3_secret_access_key: str = ""`,
  `storage_s3_multipart_threshold_bytes: int = 8388608`. Env names:
  `STORAGE_S3_ENDPOINT`, `STORAGE_S3_REGION`, `STORAGE_S3_BUCKET`,
  `STORAGE_S3_PATH_STYLE`, `STORAGE_S3_ACCESS_KEY_ID`,
  `STORAGE_S3_SECRET_ACCESS_KEY`, `STORAGE_S3_MULTIPART_THRESHOLD_BYTES`.
  Reused unchanged: `STORAGE_DRIVER`, `STORAGE_PREFIX`, `STORAGE_PUBLIC_BASE_URL`,
  `STORAGE_MAX_KEY_LENGTH`, `STORAGE_SIGNED_URL_TTL_SECONDS`.
- `apps/api/.env.example` — matching commented block after line 59 (CONV-CFG-02):
  endpoint, region, bucket (required for s3), path-style toggle, access key, secret,
  multipart threshold bytes, each with its comment; bucket comment states it has no
  default and the driver never creates it.
- `apps/api/pyproject.toml` — add `"boto3>=1.36"` to runtime `dependencies`
  (lines 6-24; repo style is `>=` lower bounds, `uv.lock` pins exact versions).
  Regenerate `apps/api/uv.lock` with the repo tool (`uv lock`/`uv sync --extra dev`
  in `apps/api`) and commit it. Floor 1.36: first series with botocore
  `request_checksum_calculation` config and stable `ChecksumSHA256` params.
  Verified absent today: no `boto3`/`aioboto3`/`botocore`/`minio` in pyproject,
  `src/storage/`, or workflows (grep, empty).
- `apps/api/tests/test_storage.py` — `_make` gains an `"s3"` branch; fixture params
  become `["local", "memory", "s3"]` with the MinIO bucket/gate logic above; the two
  documented exception asserts (`test_put_bytes_roundtrip:52` etag,
  `test_signed_and_public_url_shapes:348` signed form) branch on driver; module
  docstring gains the local MinIO `docker run` instructions and skip behaviour.
  No other core-case assertions change.
- `.github/workflows/ci.yml` — `api-test` job only: MinIO service, job env
  (`STORAGE_S3_CONTRACT_REQUIRED=1` + `S3_TEST_*`), and the curl wait-for-MinIO step
  before the pytest step. No `if:` guard added.

No change: `apps/api/src/storage/local.py`, `memory.py` (drivers unchanged, FR-018);
`apps/api/src/api/routes/storage.py` (its `AccessDenied` → 503
`storage_unavailable` mapping at lines 55-56 already covers the new driver);
`apps/api/src/main.py`; models/migrations (`db-check` not gated by this change);
`docs/API_ERRORS.md` (no new HTTP codes — see below);
`docs/architecture/CONVENTIONS.md` (CFG-01 storage row already names
`build_storage`/`local` default); `apps/web/**`; `.github/workflows/e2e.yml`;
`Makefile` (existing `api-test`/`api-lint` targets are the gate).

## Data and contract changes

- Driver selection: `STORAGE_DRIVER=s3` added; default remains `local`; unsupported
  values still raise `ValueError` naming supported options (now including `s3`).
- New settings/env: the seven `STORAGE_S3_*` names above (fields in `settings.py` +
  commented `.env.example` entries, CONV-CFG-02). Test-only env (not settings):
  `STORAGE_S3_CONTRACT_REQUIRED`, `S3_TEST_ENDPOINT_URL`, `S3_TEST_ACCESS_KEY_ID`,
  `S3_TEST_SECRET_ACCESS_KEY`, `S3_TEST_REGION`.
- New dependency: `boto3>=1.36` (runtime) + regenerated `apps/api/uv.lock`. No other
  dependency; `aioboto3` not added.
- New interface surface: `StorageAdapter.ready()` (concrete default `True`);
  `StorageDriver.S3`. No existing signature changes.
- Error mapping (botocore error → typed, all definitive unless marked transient):
  `NoSuchKey`/404 on key ops → `NotFound` (no retry); 403-permission codes on key ops
  → listing probe → `NotFound`/`AccessDenied` (no retry); other permission codes
  (`InvalidAccessKeyId`, `SignatureDoesNotMatch`, …) → `AccessDenied` (no retry);
  `NoSuchBucket` → `StorageUnavailable` (no retry; readiness → `False`);
  transient codes/status/connection errors → retry ≤4 attempts → `StorageUnavailable`;
  other 4xx (`InvalidArgument`, `KeyTooLong`, `NoSuchUpload`, …) and
  `NoCredentialsError` → `StorageUnavailable` (no retry). Key validation `ValueError`
  from the base class is unchanged and happens before any client call.
- Error codes: **none new.** The driver raises only the existing typed exceptions
  (`base.py:36-49`); it adds no `ApiError(code=...)` literal and no exception class
  with a `code` attribute, so `test_every_code_is_documented`
  (`apps/api/tests/test_error_codes.py:171`, AST scan of code literals/class defaults
  against `docs/API_ERRORS.md`) is unaffected. The download route already documents
  `storage_not_found` (404), `storage_unavailable` (503, also for `AccessDenied`),
  `storage_url_invalid` (403) in `docs/API_ERRORS.md:170-172`.
- Persisted data: objects and multipart uploads in the operator-provisioned bucket,
  user metadata `sha256` on every driver-written object, content type as passed (or
  `application/octet-stream` default), no ACL grants (private by default). No database
  schema change; no bucket creation by the driver.
- Contract-suite exceptions (the only two, FR-016): (1) etag is service-provided, not
  equal to sha256 (`test_put_bytes_roundtrip` assert branches for s3: etag present,
  normalised, not asserted equal); (2) `signed_url` returns a service-signed presigned
  URL (`test_signed_and_public_url_shapes` branches for s3: starts with the configured
  endpoint). Every other parametrized case (`storage` fixture,
  `test_storage.py:28-30`) must pass unchanged against MinIO, including the
  filesystem-shaped cases (`test_multibyte_component_identical_on_both_drivers`,
  `test_key_at_exactly_1024_accepted`, `test_meta_suffix_key_coexists_with_base_key`,
  `test_hashed_impersonation_key_coexists_with_long_key`): all are ordinary keys on
  S3 semantics, verified by reading them; any failure there is a driver bug to fix,
  not a third exception to add.

## Test plan

Tests first (Phase 1 in tasks.md), in `apps/api/tests/test_storage.py` (fixture/contract
changes) and `apps/api/tests/test_storage_s3.py` (new). `asyncio_mode = "auto"`
(`apps/api/pyproject.toml:43`), so async tests need no marker. Fake client: in-test
class recording calls, implementing the client methods the driver uses, raising real
`botocore.exceptions.ClientError` shapes and plain connection/timeout exceptions.
Factory tests monkeypatch `settings` attributes (existing pattern,
`test_storage.py:576-593`).

- AC-1: factory tests — `s3` builds `S3StorageAdapter`; unset still builds local;
  unknown value raises naming options including `s3`; missing bucket raises
  `ValueError` naming `STORAGE_S3_BUCKET`; half credential pair raises naming both
  env vars (also AC-2).
- AC-2: addressing form — offline presign with a real boto3 client (explicit test
  credentials, no network): path-style URL contains `/<bucket>/<key>` after the
  endpoint; virtual-hosted contains `<bucket>.<host>/<key>`. Ambient chain — both
  credential settings empty → client builder receives no explicit keys (captured via
  monkeypatched builder or injected factory) and a real client resolves credentials
  from monkeypatched `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` env. Real MinIO
  contract run uses path-style (default).
- AC-3: contract put bytes/stream round-trips (s3 param) incl. head equality; fake
  boundary cases — size == threshold → `create_multipart_upload` called, size ==
  threshold−1 → only `put_object`; threshold setting moves the boundary (two adapter
  constructions); checksum captured == base64(sha256(body)) single and per-part;
  threshold below 5 MiB with a >5 MiB stream → non-final parts ≥5 MiB.
- AC-4: contract `get` exhaustion, `open` early-exit release, early-stop then full
  re-read; fake heartbeat — body `read` blocks in its thread (`time.sleep`), a counter
  task advances during the read (mirror `test_storage.py:607`); recorded part sizes
  during a streamed multipart put are all ≤ effective part size while total size is
  larger (memory bound proof without `tracemalloc` flakiness).
- AC-5: fake retry matrix — transient then success (no caller error, attempt count
  2–4); persistent transient → exactly 4 attempts then `StorageUnavailable`;
  definitive 404/403 → 1 attempt, `NotFound`/`AccessDenied`; backoff pure-function
  bounds (delay doubles per attempt, jitter within `[0, delay)`).
- AC-6: fake multipart abort — part fails definitively (`EntityTooSmall`-style or
  exhausted transient) → `abort_multipart_upload` called once with the upload id,
  `complete` never called, previous value at the key intact in the fake store, new
  key absent; abort itself failing still raises the original mapped error. Real
  MinIO multipart success + overwrite in `test_storage_s3.py`.
- AC-7: contract signed/public shapes (s3 exceptions); real MinIO presign — fetch via
  `httpx` before expiry → 200, exact bytes, `Content-Disposition` filename; after
  expiry (ttl 1 s, sleep) → service rejects; unauthenticated plain GET of the object
  URL → refused (403) proving no public grant; signing absent key → `NotFound`
  (contract); `public_url` composes configured base, and with no base returns
  `/<key>` containing neither endpoint nor bucket host (fake/adapter-kwarg test).
- AC-8: fake readiness — `head_bucket` ok → `True`; 404/403/connection error →
  `False`; sleeping fake + tiny `readiness_timeout_seconds` → `False` within a bounded
  elapsed time (assert elapsed < timeout + slack). Local/memory `ready()` default
  `True` covered by contract-adjacent asserts.
- AC-9: full parametrized contract suite against MinIO (CI service; locally via the
  docker smoke below). Local skip behaviour: with no `S3_TEST_*` env the s3 params
  skip and the suite passes — verified by running `make api-test` locally without
  MinIO. CI fail-on-skip: `STORAGE_S3_CONTRACT_REQUIRED=1` + unreachable endpoint →
  fixture fails (unit-testable by monkeypatching env in the fixture test).
- AC-10: `caplog` — success line carries op/key/size/outcome/duration; failure line
  and raised exception contain neither the embedded secret string nor the signed URL
  from the fake underlying error message.

Smoke test (smallest real run against a real service): local MinIO via docker, using
the same image/env as the CI service, then one contract case:

```bash
docker run -d --name sproutkit-minio -p 9000:9000 \
  -e MINIO_ROOT_USER=sproutkit-test -e MINIO_ROOT_PASSWORD=sproutkit-test-secret \
  minio/minio:RELEASE.<pinned> server /data
cd apps/api && S3_TEST_ENDPOINT_URL=http://localhost:9000 \
  S3_TEST_ACCESS_KEY_ID=sproutkit-test S3_TEST_SECRET_ACCESS_KEY=sproutkit-test-secret \
  uv run pytest tests/test_storage.py -k "s3 and test_put_bytes_roundtrip" -q
docker rm -f sproutkit-minio
```

Quality gate (sources: `Makefile:195-199` targets `api-test`/`api-lint`; CI jobs
`api-test` `.github/workflows/ci.yml:43` and `api-lint` `ci.yml:30`; area files
`.agents/areas/api-http.md:23-25`, `api-domain.md:25-27`):

- `make api-test` — `cd apps/api && uv run --extra dev pytest`
- `make api-lint` — `ruff check . && ruff format --check .`
- CONV-CFG-01 check (`docs/architecture/CONVENTIONS.md:338`): no
  `settings.storage_*` read outside `factory.py`.
- CONV-CFG-02 check (`CONVENTIONS.md:342`): every `settings.py` field has an
  `.env.example` entry (prints only the two known deviations).
- `db-check` not gated (no model/migration change); `web-*` not gated (no web change).

## Risks

- MinIO service quirks are the main unknown: per-part SHA-256 checksum acceptance,
  `StartAfter` listing, presigned URL form, and `head_bucket` codes are all gated by
  the real-MinIO contract run in Phase 1/CI, not assumed. Fallback for checksum
  rejection: per-part CRC32 via stdlib `zlib.crc32` (one helper; persisted sha256
  metadata unchanged) — recorded here so a switch is a deliberate, reviewed change.
- Virtual-hosted addressing cannot be exercised against `localhost` MinIO (bucket
  subdomain DNS does not resolve). AC-2's virtual-hosted half is proven by the offline
  presigned-URL form on a real client; live virtual-hosted I/O needs a service/DNS
  that supports it and is not claimed by the CI run.
- 403 disambiguation needs `ListBucket`; least-privilege credentials without it get
  `AccessDenied` for absent keys (documented limitation under Approach).
- Objects written by the multipart path rely on the post-complete head for the
  returned etag; if that head fails after a successful complete, the caller sees
  `StorageUnavailable` although the object exists (no partial-object risk — the value
  is complete — but a false failure). Single retry-wrapped call keeps this narrow.
- Spool writes the whole stream to temp disk: operators need `TMPDIR` space ≥ largest
  streamed object; disk-full surfaces sanitised as `StorageUnavailable`.
- Sequential part uploads trade throughput for one-part memory bound; a future
  bounded-parallel variant is possible without contract change.
- `list` heads every item on the page (parity with local `list`): latency grows with
  `page_size`; callers paging at 1000 pay 1000 heads. Accepted for contract fidelity.
- `copy_object` single-call limit (5 GiB) — larger copies fail as
  `StorageUnavailable`; no multipart copy in this issue.
- Effective keys over 1024 bytes (prefix + long key) fail at the service as
  `StorageUnavailable`; the logical character limit stays the contract rule (FR-004).
- `build_storage()` is called per download request by the existing route
  (`routes/storage.py:46`); under `s3` each call constructs a boto3 client (no network
  at construction). No container change is in scope; noted for the endpoints issue.
- `settings.py` is high-impact (imported widely): seven additive defaulted fields only.
- Spec tension recorded, not resolved by editing the spec: FR-002/AC-1 require build
  failure without a bucket, while FR-014/AC-8 phrase incomplete configuration as a
  not-ready readiness answer. This plan implements build-time failure for the missing
  bucket and `ready() == False` for every service-side failure; plan-check should
  confirm this reading.
- CI MinIO image tag must be pull-verified at implementation (`docker pull`); if the
  candidate tag does not exist, pin the current `RELEASE.*` tag instead. Never
  `:latest`.

## Rollback

The driver is opt-in: `STORAGE_DRIVER` default remains `local`, so rollback is
setting `STORAGE_DRIVER=local` (or `memory`) and redeploying — no code revert needed
for the running system, and objects already in the bucket are left intact (orphaned
there, operator's decision). Full code rollback is the revert of the implementation
commits: new `s3.py` + `test_storage_s3.py`, additive edits to `base.py`/`factory.py`/
`settings.py`/`.env.example`/`test_storage.py`, `boto3` in `pyproject.toml` +
`uv.lock`, and the `api-test` service/env in `.github/workflows/ci.yml`. Leftover
`STORAGE_S3_*` env vars are unread after revert (pydantic settings ignore unknown
env). No migration, no data model, no HTTP surface to unwind.
