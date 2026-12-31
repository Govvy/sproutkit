# Operations: observability, retention, backup/restore

## Request tracing

Every HTTP response carries `X-Request-ID`. Send your own (`curl -H
"X-Request-ID: abc123" …`) to correlate client-side with server-side, or let
the API mint one (16 hex chars). The id is echoed back on the response and
anchors one INFO log line per request:

```
rid=abc123 GET /api/v1/workspaces/{id} -> 200 12ms
```

Path labels use route templates, never raw ids. `GET /healthz` and `GET
/readyz` stay unauthenticated for load-balancer probes.

## Client IP attribution

The API never parses `X-Forwarded-For` itself. It records `scope["client"]`,
which uvicorn's `ProxyHeadersMiddleware` overwrites from `X-Forwarded-For` —
but only when uvicorn runs with `--proxy-headers` and the connecting peer
matches `--forwarded-allow-ips`. Everything recorded from that address (session
rows, audit log entries, webhook deliveries) is correct as long as that flag
names your proxy. `infra/docker/docker-compose.prod.yml` pins the compose
network to `172.30.0.0/24` and defaults `FORWARDED_ALLOW_IPS` to that subnet —
the api service publishes no ports, so nginx is its only peer — and
`infra/docker/.env` overrides it. The test that keeps this trust list narrow
reads the compose default only, so an override is yours to check. If Docker
reports that the subnet overlaps an existing network, change the subnet and the
`FORWARDED_ALLOW_IPS` default in that file together; the same test fails if
only one of them moves.

Keep the list narrow: `'*'` is a wildcard only as the whole value (`'*, 127.0.0.1'`
trusts nothing beyond loopback), and under it uvicorn takes the leftmost
`X-Forwarded-For` entry verbatim, so any peer that can reach the API port picks
the address recorded against it. Set the flag to your proxy's IP, CIDR, or a
comma-separated list. Uvicorn parses the entries and rejects none: an entry it
cannot read as an address or a CIDR network becomes a literal that matches no
peer, so the stack starts and nothing is logged. When that entry was the proxy,
every recorded client IP becomes the proxy's, and the rate limits keyed on the
client IP become shared by every client: registration and the mail-volume
backstop each become one bucket, sign-in one bucket per email, and each OAuth
endpoint one bucket per provider. After changing the list, create an API key
and check the IP column of its entry in Workspace settings → Audit Log.
Running the image outside compose already supplies both proxy flags: the CMD
wires `--forwarded-allow-ips` to `FORWARDED_ALLOW_IPS` with a loopback-only default, quoted so a value with spaces stays one argv.
Set `FORWARDED_ALLOW_IPS` to your proxy's address; until you do, no header is
honoured and every address is the proxy's. The CMD does not run migrations
(only the compose `command:` does), so apply `alembic upgrade heads` yourself
before starting the image outside compose.

Behind an external load balancer or CDN, add its address to
`FORWARDED_ALLOW_IPS`. nginx appends to `X-Forwarded-For`, so an unlisted LB
makes uvicorn stop at the LB entry: every recorded client IP becomes the LB's,
and every IP-keyed limiter collapses into one bucket shared by all users —
the OAuth limiter (`oauth:{ip}:{provider}` at
`apps/api/src/api/routes/oauth.py`) and, worse, the register limiter
(`apps/api/src/api/routes/auth.py`), whose key is the client IP alone: all
signups site-wide share one register window, so one abuser behind that
shared address blocks every new user from registering until it drains.

Only `X-Forwarded-For` is honoured. `X-Real-IP` and `CF-Connecting-IP` are read
by neither uvicorn nor this code, and nor is RFC 7239 `Forwarded`, so a proxy
configured to send only one of those records the proxy's address.

## Client scheme attribution

`cookie_secure_for()` (`apps/api/src/core/security/cookies.py`) sets `Secure`
on the refresh cookie for HTTPS sessions, reading the scheme from
`request.url.scheme` or the leftmost `X-Forwarded-Proto`. For a request it sees
as plain HTTP it still sets `Secure`, unless `ENVIRONMENT` is `development` (the
default) or `test`; `REFRESH_COOKIE_SECURE`, when set, overrides both. A
TLS-terminating load balancer ends HTTPS and forwards plain HTTP to nginx, so
nginx's `$scheme` is always `http`; without a fix the API never sees `https`,
and a deployment left on `ENVIRONMENT=development` skips `Secure`.

`infra/docker/nginx.conf` fixes this on the `/api/` and `/api/v1/ws` locations.
It proves the requesting peer is a proxy this deployment trusts — a
`geo $trusted_proxy` set covering all of RFC1918 plus loopback, the
`172.30.0.0/24` compose subnet included, no trust-all default — and only for such
a peer forwards that peer's `X-Forwarded-Proto` (leftmost entry of a chain,
`http` or `https`, case-insensitive) to the API. Any other peer, including a
client that forges the header straight at nginx, falls back to the local
`$scheme`, so a spoofed `https` cannot upgrade a plain-HTTP request. Inside a
cloud VPC the set is wider than the compose subnet — every RFC1918 peer can
reach it — and an IPv6 peer matches no entry and is therefore untrusted. Behind
an IPv6 load balancer the API sees every HTTPS session as `http`, so a
deployment left on `ENVIRONMENT=development` omits `Secure` with no error. Add
the load balancer's IPv6 range to the set, and set `ENVIRONMENT=production`.

Edit the trust set before going public. nginx has no env-configurable `geo`, so
edit the ranges in `infra/docker/nginx.conf`: for a load balancer inside a
private network, trim them to its exact address; for one with a public address
(ALB in a public subnet, CloudFront, Cloudflare), add its CIDR as a new entry —
the shipped ranges do not contain it, so narrowing leaves the LB untrusted and
the bug in place. The one conf is baked into the web image (Dockerfile.web), so
every deployment running that image shares this edit.

## Secrets

Outside `ENVIRONMENT=development` and `test`, the API does not start while
`SECRET_KEY` is empty or still has the default value from this repository or
its Helm chart: anyone could sign a valid access token with it. Set a random
value, for example from `openssl rand -hex 32`. Changing it makes issued access
tokens and signed download links invalid; browsers get a new token by
themselves.

A default value in `FERNET_KEYS` is logged as an error on every start. To
replace it, append a random key (`old,new`) and set `SECRET_ENCRYPT_VERSION` to
its position. Keep the old key in the list, or the secrets already stored
cannot be decrypted. The Helm chart has no value for `SECRET_ENCRYPT_VERSION`:
supply both through `existingSecret`.

## Metrics

`GET /api/v1/metrics` exposes Prometheus text exposition. Outside local
development it requires the shared bearer token configured with
`METRICS_TOKEN`:

| `METRICS_TOKEN` | `ENVIRONMENT` | Result |
|---|---|---|
| Set | Any, including `development` | `200` only with exactly one `Authorization: Bearer <token>` header presenting the configured value; otherwise `401` |
| Unset | `development` | `200` with no credential |
| Unset | Anything else (including `test`) | `404`, with or without a credential |

A value that is only whitespace counts as unset. Any other value is used
exactly as configured, so do not add surrounding spaces to `METRICS_TOKEN`;
use a token with no spaces. The scheme name is case-insensitive; the token
is case-sensitive. No user, session, or API key credential substitutes for
the token.

`/healthz` and `/readyz` need no credential and are unchanged.

Upgrade warning: an unauthenticated scrape outside development stops
working after this change until the token is set on both the API and the
scraper (see the examples below).

Break-glass: to reopen `/metrics` in an emergency without setting a token,
unset `METRICS_TOKEN` and set `ENVIRONMENT=development`. This exposes the
endpoint with no credential; use it only to restore scraping temporarily,
then set a token and return to the real environment value. Unsetting the
token in any other environment gives `404`, not an open endpoint.

Prometheus scrape example:

```yaml
scrape_configs:
  - job_name: sproutkit-api
    metrics_path: /api/v1/metrics
    authorization:
      type: Bearer
      credentials: <value of METRICS_TOKEN from the secret store>
    static_configs:
      - targets: ["api.example.com"]
```

OpenTelemetry Collector `prometheus` receiver example:

```yaml
receivers:
  prometheus:
    config:
      scrape_configs:
        - job_name: sproutkit-api
          metrics_path: /api/v1/metrics
          authorization:
            type: Bearer
            credentials: <value of METRICS_TOKEN from the secret store>
          static_configs:
            - targets: ["api.example.com"]
```

Counters:

| Counter | Labels | Meaning |
|---|---|---|
| `http_requests_total` | `method`, `path` (route template), `status` | requests served |
| `job_runs_total` | `key`, `status` | finished job runs by outcome |
| `webhook_deliveries_total` | `outcome` | delivery attempts by outcome |

Counters are process-level and reset on restart (Prometheus treats this as a
counter reset). Multi-replica deployments should scrape every replica or
federate behind a gateway.

## Retention

Settings (env vars, days; `0` disables that cutoff):

| Setting | Default | Deletes |
|---|---|---|
| `JOBS_RUN_RETENTION` | 1000 | newest-N job runs per definition (scheduler housekeeping, hourly) |
| `JOBS_LOG_RETENTION_DAYS` | 90 | job runs + logs older than cutoff |
| `NOTIFICATIONS_RETENTION_DAYS` | 90 | acknowledged notifications older than cutoff (unacknowledged are kept) |
| `AUDIT_LOG_RETENTION_DAYS` | 0 (forever) | audit entries older than cutoff, only when non-zero |
| `API_KEY_RETENTION_DAYS` | 30 | API keys revoked before the cutoff, in every workspace (`apikeys.cleanup`; 0 keeps them) |
| `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS` | 24 | pending uploads older than this many hours (`storage.cleanup`; 0 disables that category) |

The `system.retention_cleanup` builtin job (global, daily 04:00 UTC, enabled
by default) enforces the day-based cutoffs above, except
`API_KEY_RETENTION_DAYS`. Audit rows are append-only and
kept forever unless the operator explicitly opts into deletion by setting a
non-zero `AUDIT_LOG_RETENTION_DAYS` — this breaks the ARCHITECTURE.md
"never updated or deleted" guarantee, so only enable it where a data-
retention policy requires it.

The `apikeys.cleanup` builtin job (global, daily 05:00 UTC, enabled by
default) enforces `API_KEY_RETENTION_DAYS`. It revokes keys that are not
already revoked and whose `expires_at` has passed — those keys already fail
authentication, so revoking them records state that stopped working — then
hard-deletes every key whose `revoked_at` is past the cutoff. That
hard-delete has no workspace filter, so one run removes rows in every
workspace of every tenant. The clock runs from `revoked_at`, not from
`expires_at`: a key revoked by a user starts the window then, and a key
expired by the job starts when the job revoked it, so nothing is hard-deleted
on the day it expires. Each revocation publishes an `apikeys.revoked` event
and an `apikey.revoked` audit entry with `reason: "expired"` and no actor.

The `storage.cleanup` builtin job (global, daily 06:00 UTC, enabled by
default) keeps the object store and the file records consistent: it removes
expired pending uploads (object first, then record; a pending upload expires
only when it is strictly older than `STORAGE_ABANDONED_UPLOAD_RETENTION_HOURS`,
and 0 disables that category), ready records whose object is definitively
absent (dangling), and objects with no file record (orphans), in that order.
Determination completes before any deletion, so a listing or database failure
aborts the run with nothing deleted; a per-item failure skips only that item
and fails the run. Every run logs removed and skipped counts per category at
INFO level; individual keys are not logged. No live file can be removed in
the normal scheduler path: each deletion re-checks its precondition against
fresh state.

**Give each installation its own storage.** An orphan is any object without a
file record in this installation's database, whoever created it. The job looks
at every object under `STORAGE_PREFIX`, or in the whole bucket or directory
when the prefix is empty. If staging and production share a bucket without
prefixes, each deletes the other's files on its next run. Use a separate bucket
or directory for each installation, or a separate prefix for every one of them:
one installation without a prefix still sees all the others. Prefixes must not
be nested: `app` also lists and deletes everything under `app/staging/`.

Set `STORAGE_PREFIX` before an installation stores its first file. File records
hold keys without the prefix, so after adding or changing it the existing files
are not found, and the job deletes their records. On an S3 installation that
already has files, disable the job and move the objects under the new prefix
first. With local storage, moving files under a prefix is not enough, because
the metadata files also hold the full key. Use a separate `STORAGE_DIR`
instead, in this order: disable the job, stop the API, copy the whole storage
directory to the new `STORAGE_DIR`, start the API with it, check that downloads
work, then enable the job. With an empty new directory the job deletes every
file record.

An older or new database has no record of newer files, so they are orphans
too:

- **After restoring a database**, put a full copy of the files in place before
  starting the API (see Backup / restore below), never an empty bucket or
  directory: the job deletes the record of every file it cannot find. A
  restored schedule is already due, so the job runs about 10 seconds after
  start with the default settings, before you can disable it. Files uploaded
  after the database backup are orphans and are deleted. To keep them, start
  with a copy of the storage and disable the job. Keep it disabled until the
  real storage is connected and you have checked that downloads work.
- **A new database** needs an empty bucket, directory or `STORAGE_PREFIX`.

## Backup / restore

A full backup has three parts: the database, the uploaded files and the
encryption keys.

- **Postgres** (`DATABASE_URL` set): with a managed database, use the
  provider's automated backups (e.g. RDS snapshots with point-in-time
  recovery). For ad-hoc dumps, remove `+asyncpg` from the address first,
  because `pg_dump` and `psql` do not accept it. Use a `pg_dump` that is at
  least as new as the server, and restore into an empty database:

  ```bash
  DB_URL=$(printf '%s' "$DATABASE_URL" | sed 's/+asyncpg//')
  pg_dump --no-owner "$DB_URL" > backup.sql
  psql -v ON_ERROR_STOP=1 --single-transaction "$DB_URL" < backup.sql
  ```

- **Embedded Postgres** (default dev, data dir from `src/db/embedded.py`):
  stop the API (the server owns the data dir), then copy the whole data
  directory. Restore by putting the directory back before restart.
- **Uploaded files**: back up the bucket (`STORAGE_DRIVER=s3`) or the
  directory (`STORAGE_DIR`, by default `~/.local/share/sproutkit/storage` of
  the user that runs the API) together with the database. **Restore the files
  before starting the API**: the daily `storage.cleanup` job deletes the record
  of every file it cannot find, and every file that has no record.
- **SQLite dev DB** (`USE_SQLITE=1`, `apps/api/dev.db`): stop the API, then
  `cp dev.db dev.db.bak`. Restore by copying back.
- Secrets at rest are Fernet-encrypted: keep `FERNET_KEYS` (and the
  `SECRET_ENCRYPT_VERSION` pointer) with the backup or restored rows cannot
  be decrypted.

### Uploads with more than one API server

With `STORAGE_DRIVER=local`, each API server sees only its own disk. If they do
not share that directory, files uploaded to one are missing on the others, and
`storage.cleanup` deletes their records. The Helm chart runs two API pods
without a shared or persistent disk, so set `STORAGE_DRIVER=s3` and the
`STORAGE_S3_*` settings there, through `existingSecret`.

## Release candidate click-through

`make release-candidate SHA=<sha>` runs a promotion candidate locally for
click-through verification. `SHA` is required: an empty or unresolvable
value exits non-zero with usage and creates nothing.

Sequence:

1. Validates `SHA` and creates a sibling worktree at exactly that commit
   (`<checkout>-<short-sha>` next to the current checkout). Re-running the
   same `SHA` refuses and names the existing path; nothing is deleted or
   reused.
2. Runs `make setup` and `make db-check` inside the worktree. A failure
   stops here; nothing is seeded or started.
3. Prints the latest staging-to-main promotion PR body before the app
   starts (the open PR first, else the most recently closed one, via
   `gh pr list --head staging --base main`; control characters stripped,
   newlines and tabs kept, otherwise verbatim). When the body cannot be
   fetched (no `gh`, no auth, no network, or no promotion PR yet), a
   warning states why and the local run still starts.
4. Runs `make dev` in the worktree in the foreground, so `scripts/dev.py`
   keeps its no-orphan teardown (Ctrl-C stops the API and web).

`API_PORT` / `WEB_PORT`, `USE_SQLITE=1`, and `EMBEDDED_DB_DIR` pass through
to the worktree run (`EMBEDDED_DB_DIR` defaults to a worktree-local
`.embedded-db` dir, so the candidate migrates and seeds its own embedded
postgres instead of the primary checkout's). Remove old candidates by hand
when done:
`git worktree remove <path>` (see `git worktree list`).
