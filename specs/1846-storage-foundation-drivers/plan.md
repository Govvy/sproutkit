# Plan: Storage interface, env-selected factory, local + in-memory drivers with contract tests

**Issue**: #1846 (round 2)  **Spec**: `specs/1846-storage-foundation-drivers/spec.md` (Status: Clarified)
**Conventions touched**: CONV-CFG-01, CONV-CFG-02, CONV-API-01, CONV-API-04. No deviation.
**Area context**: partially missing — `.agents/areas/README.md` exists, but the issue carries no
`area:*` label and no area file owns `apps/api/src/storage/**` (api-domain owns `secrets/**`;
api-http owns `main.py`, `settings.py`, `api/**`). The plan follows api-http (settings, route
registration) and the email/secrets driver conventions in api-events/api-domain.

Round 1 settled the design (approved by plan-check round 1); this plan carries it forward and
closes the plan-check notes: F1 — concrete error triggers per driver (spec FR-004 clarification);
F2 — the `get`/`open` lifecycle difference (spec FR-001 clarification); F3 — router registration
named as the `main.py` `include_router` block; F4 — signing is `pyjwt` only, `hashlib` is used
only for SHA-256/etag digests.

## Approach

Mirror the existing env-selected driver pattern: `apps/api/src/secrets/` (`SecretStore` ABC in
`base.py` + `build_secret_store` in `factory.py`, `ValueError` naming supported drivers) and
`apps/api/src/email/` (`EmailSender` ABC + `EmailDriver` StrEnum in `base.py`,
`build_email_sender` in `factory.py`, in-memory `ConsoleEmailSender`, blocking SMTP via
`asyncio.to_thread` at `email/smtp.py:41`).

New package `apps/api/src/storage/` with the `StorageAdapter` ABC, the two drivers, and
`build_storage()` selected by `STORAGE_DRIVER` (default `local`). Both drivers implement the
same surface; the in-memory driver is the dev/test driver (the `ConsoleEmailSender` precedent).
Blocking local file I/O runs via `asyncio.to_thread` (same call as `email/smtp.py:41` and
`jobs/executor.py:60`) so no driver operation stalls the event loop (FR-002).

Numeric defaults, settled in the spec clarification and fixed here: max key length 1024
characters, default list page size 100, default signed-URL lifetime 900 seconds, default stream
chunk size 64 KiB, default content type `application/octet-stream` when the caller gives none.

Interface contract (FR-001, F2 settled): `get` returns an async iterator that yields chunks
incrementally and is released by exhausting the iteration; `open` is an async context manager
yielding chunk iteration and releases the underlying resource on exit even if reading did not
finish. `etag` equals the SHA-256 hex digest on both drivers (one definition, no divergence).

Error triggers (FR-004, F1 settled): reading/inspecting/copying/signing an absent key raises
`NotFound` on both drivers (delete of an absent key is idempotent, not an error). On the local
driver: an OS permission refusal (`PermissionError`) maps to `AccessDenied`; a configured
directory that cannot be created or accessed, or any other underlying `OSError` that is neither
permission nor not-found, maps to `StorageUnavailable`. The in-memory driver raises neither
`AccessDenied` nor `StorageUnavailable` during normal operations, so the shared contract suite
asserts only `NotFound` and the other two mappings are tested on the local driver only.

Signed URLs (FR-007): the local driver cannot presign (no S3), so the API serves downloads
itself. `signed_url` mints an app-signed, expiring token with the installed `pyjwt` (HS256,
`settings.secret_key` — the pattern in `core/security/tokens.py:8,29-35`; `pyjwt>=2.10` is
already a dependency in `apps/api/pyproject.toml:15`) and returns
`/api/v1/storage/download?token=<jwt>`. The token carries the key, an `exp` claim (default
900 s), and the optional download filename. A minimal route verifies the token (expiry and
signature enforced by `jwt.decode`), then streams the object through the same adapter — this is
the only serving in scope; full upload/download endpoints belong to the later sibling issue.
The in-memory driver mints the identical shape through the shared base helper, so calling code
is unchanged when a later S3 driver returns presigned URLs instead. `public_url` composes the
configurable base URL with the key on both drivers. No new dependency: signing is `pyjwt`
only; `hashlib` computes SHA-256 digests/etags only (F4).

## Files to change

New files (paths mirror `secrets/` and `email/` layouts, both confirmed with `ls`):

- `apps/api/src/storage/__init__.py` — package marker (as `secrets/__init__.py`, `email/__init__.py`).
- `apps/api/src/storage/base.py` — `StorageDriver` StrEnum (`local`/`memory`), `StorageAdapter`
  ABC, typed errors `StorageError` / `NotFound` / `AccessDenied` / `StorageUnavailable`, value
  types `StoredObject` (key, size, content_type, sha256, etag) and `ListPage` (items,
  next_cursor), key validation and content-addressed key helpers, shared signed-token
  mint/verify helpers, numeric defaults (1024 / 100 / 900 s / 64 KiB /
  `application/octet-stream`).
- `apps/api/src/storage/memory.py` — `MemoryStorageAdapter`: dict-backed driver; chunked
  slicing for `get`/`open`; same signing/public helpers inherited from base.
- `apps/api/src/storage/local.py` — `LocalStorageAdapter`: objects under the configured
  directory (default resolved under `~/.local/share/sproutkit/storage`, mirroring
  `db/embedded.py:29`); all sync file I/O via `asyncio.to_thread`; atomic write via temp file
  in the destination directory + `os.replace` (concurrent writes leave one complete value);
  objects under `objects/` (plain keys) or `hashed/` (keys with a component over 200 UTF-8
  bytes), with `*.meta.json` sidecar metadata (`content_type`, `sha256`, `etag`, `size`) under
  the disjoint `meta-plain/` and `meta-hashed/` trees so `head` does not rehash and no user
  key can address another entry's object or sidecar; error mapping per FR-004 above; root
  directory created (and verified) at construction, failures raised as `StorageUnavailable`.
- `apps/api/src/storage/factory.py` — `build_storage() -> StorageAdapter`: reads
  `settings.storage_driver`; `local` → `LocalStorageAdapter` with the `STORAGE_*` settings;
  `memory` → `MemoryStorageAdapter`; unknown value raises
  `ValueError(f"unsupported STORAGE_DRIVER: {driver!r} (available: ...)")`, the
  `secrets/factory.py` / `email/factory.py` message shape. Callers read settings only here
  (CONV-CFG-01 check: no `settings.storage_*` read outside `factory.py`).
- `apps/api/src/api/routes/storage.py` — minimal download route `GET /storage/download`:
  verifies the signed token, streams via `build_storage()` using `open`, sets
  `Content-Disposition: attachment` with the requested filename when present; error bodies in
  the CONV-API-04 shape (`{"detail": ..., "code": ...}`): invalid/expired/tampered token →
  403 `storage_url_invalid`; missing object → 404 `storage_not_found`.
- `apps/api/tests/test_storage.py` — shared contract suite plus factory, local-only, and
  route tests (see Test plan).

Edited files (all confirmed with `ls`/`grep`):

- `apps/api/src/settings.py` — six additive fields after the email block (near
  `email_driver:78` / `secret_store_driver:62`): `storage_driver: str = "local"` (str field so
  the factory, not pydantic, owns the unsupported-value error — the `secret_store_driver`
  precedent), `storage_dir: str = ""`, `storage_prefix: str = ""`,
  `storage_public_base_url: str = ""`,
  `storage_max_key_length: int = 1024`, `storage_signed_url_ttl_seconds: int = 900`.
  Env names: `STORAGE_DRIVER`, `STORAGE_DIR`, `STORAGE_PREFIX`, `STORAGE_PUBLIC_BASE_URL`,
  `STORAGE_MAX_KEY_LENGTH`, `STORAGE_SIGNED_URL_TTL_SECONDS`. `settings.py` is a
  high-impact file (imported widely); fields are additive with defaults, no existing field changes.
- `apps/api/.env.example` — matching `STORAGE_*` block after the `EMAIL_*` block, each entry
  with a comment (CONV-CFG-02; the check in `CONVENTIONS.md:341`).
- `apps/api/src/main.py` — import the new router in the `from src.api.routes import (...)`
  block (`main.py:12`) and register it in the existing `include_router` block
  (`main.py:182-197`, i.e. next to `app.include_router(ws.router, prefix=API)`):
  `app.include_router(storage.router, prefix=API)`. (`api/routes/__init__.py` is empty and is
  not the registration point — F3.)
- `docs/architecture/CONVENTIONS.md` — add the storage row to the CONV-CFG-01 backend table
  (`STORAGE_DRIVER` | `build_storage` in `apps/api/src/storage/factory.py` | `local`).

No change: `apps/api/pyproject.toml` (no new dependency), models/migrations (no stored-files
table in this issue), `apps/web/**`.

## Data and contract changes

Public interface in `apps/api/src/storage/base.py` (async unless noted):

- `put(key, data: bytes | AsyncIterable[bytes], *, content_type: str | None = None) -> StoredObject`
  — accepts bytes or a chunk stream; default content type `application/octet-stream`; returns
  stored key (prefix applied), size, content type, `sha256`, `etag`.
- `get(key, *, chunk_size: int = 65536) -> AsyncIterator[bytes]` — async iterator, released by
  exhausting it; never buffers the whole object.
- `open(key, *, chunk_size: int = 65536) -> AsyncContextManager[AsyncIterator[bytes]]` —
  releases the underlying resource on context exit, even if reading is unfinished.
- `head(key) -> StoredObject`; `exists(key) -> bool`.
- `delete(key) -> None` — idempotent.
- `delete_prefix(prefix) -> int` — number of objects removed; no matches is success.
- `list(prefix: str = "", *, page_size: int = 100, cursor: str | None = None) -> ListPage` —
  past-the-end page is empty with no next cursor.
- `copy(source_key, destination_key) -> StoredObject` — destination replaced if present.
- `signed_url(key, *, expires_seconds: int | None = None, download_name: str | None = None) -> str`
  — app-signed URL (both drivers, same shape); absent key raises `NotFound`.
- `public_url(key) -> str` — sync; composes the configured base URL with the prefixed key.
- `content_key(data: bytes, ext: str) -> str` — `<prefix>/<sha256>.<ext>`; identical content
  yields the identical key (FR-005). The instance prefix is applied inside every operation, so
  callers always pass logical keys; key validation (FR-003) runs on the logical key.

Settings/env: the six `STORAGE_*` names above (`apps/api/src/settings.py` fields +
`apps/api/.env.example` block). Dependencies: None (`pyjwt>=2.10` installed at
`apps/api/pyproject.toml:15`; `hashlib` stdlib digests only). Persisted data: local-driver
object files under the `objects/`/`hashed/` trees plus `*.meta.json` sidecars under the
`meta-plain/`/`meta-hashed/` trees in `STORAGE_DIR`; no database schema change.

## Test plan

Tests first, in `apps/api/tests/test_storage.py` (layout mirrors `tests/test_email.py` /
`tests/test_secrets.py`; `asyncio_mode = "auto"` in `apps/api/pyproject.toml`, so async tests
need no marker). The shared contract suite is one set of test functions driven by a fixture
parametrized over both drivers (`local` on `tmp_path`, `memory` in-process) with no
driver-specific branching in the assertions — the same suite shape a future driver runs
unchanged (AC-8). Factory tests monkeypatch `settings` attributes, the `test_email.py:189`
pattern.

- AC-1: contract cases — `put` from bytes and from a chunk stream on both drivers; read back
  via `open` and compare bytes, size, content type, `sha256`, `etag`; default content type
  when none is given.
- AC-2: contract cases — `get` exhausted without explicit close; `open` entered and exited
  before exhaustion releases the resource (no error, object still readable afterwards);
  `head`/`exists`; idempotent `delete` of present and absent keys; `delete_prefix` (matching
  and no-match prefixes); paginated `list` across pages and past the last page; `copy`
  (including copy onto an existing key).
- AC-3: heartbeat check — a counter task increments on a tick while a local-driver operation
  with an injected sync delay runs; assert the counter advanced during the operation (the
  operation must go through `asyncio.to_thread`).
- AC-4: contract cases — `..`, leading `/`, empty, and over-length keys rejected on both
  drivers on every key-taking operation (one representative operation per key shape plus a
  sweep over operations where practical); key exactly at 1024 accepted, 1025 rejected;
  `NotFound` on read/inspect/copy/sign of an absent key. Local-only: permission refusal →
  `AccessDenied` (deterministic monkeypatched `PermissionError` from the sync file helper —
  chmod is unreliable under root); uncreatable/inaccessible `STORAGE_DIR` →
  `StorageUnavailable`. In-memory driver asserts it raises neither in normal operations
  (covered by the contract cases passing).
- AC-5: contract cases — configured prefix present on stored/returned keys; `content_key`
  returns the same key for the same content and a different key for different content.
- AC-6: factory tests — each supported value builds the matching driver class; unset setting
  builds the local driver (default); unsupported value raises `ValueError` naming the
  supported options, mirroring `test_email.py:289` (`test_factory_unknown_driver_raises`).
- AC-7: local-only — persistence: write, build a new handle on the same directory, read back.
  Route tests via the existing test client fixtures in `apps/api/tests/conftest.py`
  (`AsyncClient`/`ASGITransport`): `signed_url` downloads before expiry (200, exact bytes,
  `Content-Disposition` filename honored when given), fails after expiry (minted with a
  negative/past expiry), fails with a tampered token; `public_url` composes base URL + key
  exactly. Contract cases assert `signed_url`/`public_url` shapes on both drivers.
- AC-8: the parametrized contract suite passing on both drivers is the proof; plus a
  context-free test that calls `build_storage()` and does put/get directly — no request,
  client, user, or workspace fixture (FR-009).
- Edge cases (spec): empty object round-trip with the empty-content digest; overwrite
  replaces completely; concurrent `asyncio.gather` writes to one key leave one complete
  value, never an interleaving; copy from an absent key raises `NotFound`.

Smoke test (smallest real run the repo documents): import + factory construction without the
server, then the documented boot command:

```bash
cd apps/api && uv run python -c "from src.storage.factory import build_storage; print(type(build_storage()).__name__)"
make api   # Makefile:192-193: uvicorn src.main:app; then GET /healthz (routes/meta.py:12)
```

Quality gate (sources: `Makefile:195-199`, `.github/workflows/ci.yml` jobs `api-test` and
`api-lint`): `make api-test` and `make api-lint`; plus the CONV-CFG-02 settings/env grep from
`docs/architecture/CONVENTIONS.md:341`. `db-check` is not gated by this change (no model or
migration change).

## Risks

- New public interface + config + an API-served URL path (issue `risk:high`): the `StorageAdapter`
  surface and the six `STORAGE_*` settings become commitments for #1847/#1849/#1850; keep
  signatures exactly as in Data and contract changes above.
- The signed-download route must stay minimal and be reused, not duplicated, by the later
  upload/download-endpoints issue; token verification must enforce both signature and expiry.
- Local sidecar metadata (`*.meta.json` under the meta trees) must carry content type, sha256, etag, and size
  so the later `stored_files` table can adopt it without a format change.
- `settings.py` is high-impact (AGENTS.md): additive fields with defaults only.
- A sync file call outside `asyncio.to_thread` in either driver stalls the event loop (AC-3
  heartbeat test guards this); streaming reads must not buffer whole objects (AC-2).

## Rollback

Revert the implementation commit(s): the change is additive — a new package, one new route and
its `main.py` registration, six defaulted settings fields, one `.env.example` block, tests, and
one conventions-table row. No migration, no data model, no dependency to unwind. Objects stored
under `STORAGE_DIR` become orphaned files on rollback (nothing references them — no
`stored_files` table exists yet); the operator deletes the directory manually.
