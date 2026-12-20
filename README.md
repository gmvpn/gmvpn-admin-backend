# GMVPN Admin Backend

Control plane for the GMVPN Admin ecosystem.

## Authoritative contract

**[contract-json](./contract-json) is the source of truth.** Read the complete current file before every implementation task. The data definitions, status semantics, event envelope, idempotency, retention, API outline, and source-specific requirements in sections 1–15 remain binding. Section 16.1–16.5 adds the deployment and security boundary: private Backend, private independent PostgreSQL, and a public GitHub-hosted Runner. Do not silently diverge from it; contract changes require an explicit versioned amendment.

## Security architecture

- The target deployment keeps this repository **Private**. By the owner's explicit temporary decision, it remains **Public during development and testing**; no real credentials, production data, or secret configuration may be committed. Set it to Private before production use.
- PostgreSQL is an independent Admin database, separate from all operational GMVPN databases.
- PostgreSQL must remain on a private network. No public database port is published.
- Only this Backend connects directly to PostgreSQL.
- The public `gmvpn/gmvpn-admin-runner` repository uses ephemeral GitHub-hosted runners and communicates with this API over HTTPS using a dedicated Runner credential.
- Runner never receives database credentials and never connects directly to PostgreSQL.
- Android Admin communicates only with the Admin API.
- Admin, device, collector, and runner credentials are separate.
- Never commit secrets, real `.env` files, database files, backups, raw subscription/config links, or production data.

## Implemented foundation

- FastAPI application with liveness and database-backed readiness.
- SQLAlchemy models and additive Alembic migrations for core contract, supplementary history, authentication sessions, API credentials, and audit records.
- Admin login/refresh/logout with Argon2id password hashing, short-lived JWT access tokens, rotating opaque refresh tokens, DB-backed session revocation, and persistent login throttling.
- Source/instance-bound device ingestion credentials stored as hashes, bounded event batches, schema validation, sensitive-payload rejection, and PostgreSQL idempotent inserts.
- Explicit, linear Alembic migrations; CI applies them to PostgreSQL 17 and checks ORM/database schema parity.
- PostgreSQL connectivity and migration configuration.
- Contract-based retention command: raw operational history is pruned after 90 days, raw Probe heartbeats after 30 days, and daily aggregates are preserved.

## Not yet production-enabled

Query APIs, collectors, metric calculations, Runner dispatch/lease protocol, production deployment, backup/restore, and Android Admin remain separate implementation steps. Authentication and ingestion have code-level implementations but are not production-validated until a real PostgreSQL deployment and end-to-end sender test are completed.

## Local development

1. Copy `.env.example` to `.env`, replace every placeholder, and set `APP_ENV=development`.
2. Keep the real `.env` untracked.
3. Run `docker compose up --build`. The API and PostgreSQL start on a private Compose network; only the API is bound to host loopback (127.0.0.1:8000). The API container applies Alembic migrations before starting.
4. Open `http://127.0.0.1:8000/health/live` and `/health/ready` to check liveness and DB readiness.
5. For host-native development, use a separate local PostgreSQL instance and a host-resolvable `DATABASE_URL`; do not publish the production database port.

## Production

Use private PostgreSQL networking, HTTPS, a secret manager, restricted DB ingress, encrypted backups, restore tests, monitoring, audit logging, and least-privilege credentials. Do not reuse the local loopback port binding as a production exposure rule.


## Admin authentication and event ingestion

The API exposes the following versioned endpoints:

- `POST /api/v1/auth/login`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/me`
- `POST /api/v1/ingest/events`

Authentication remains unavailable until a random `JWT_SECRET` of at least 32 characters is configured in the deployment secret store and passed to the API container. Do not commit the value to Git.

After the database migration has completed, create the first administrator interactively:

```bash
docker compose exec api python -m app.bootstrap_admin
```

The bootstrap command refuses to create another administrator once one exists. It reads the password interactively and stores only an Argon2id password hash.

Issue an ingestion credential for one pseudonymous device instance from an administrative shell/container:

```bash
docker compose exec api python -m app.issue_device_credential --name probe-primary --source probe --instance-id YOUR_STABLE_PROBE_INSTANCE_ID
```

The credential is displayed once. Store it in the sender's protected secret storage. Only its SHA-256 hash is stored by Admin Backend. It is bound to the selected source and instance, has the `ingest:events` scope, and expires after 90 days by default.

Event batches are limited to 100 events by default. Each event must use schema version 1, include timezone-aware `occurred_at` and `sent_at` timestamps, and match the credential's source and instance. Duplicate events are acknowledged but not inserted again. Payloads containing credential keys, raw proxy/config URI schemes, or sensitive hardware/personal identifiers are rejected.

Apply contract retention from a trusted daily scheduler after deployment:

```bash
docker compose exec api python -m app.retention --dry-run
docker compose exec api python -m app.retention
```

The dry run reports eligible row counts only. The command intentionally preserves `daily_usage_metrics`; do not schedule it until database backups and restore procedures are configured.

The first version deliberately does not expose a public endpoint for creating, listing, or revoking credentials. Credential issuance is an operator-side command; revocation can be performed directly by an authorized database operator until the management API is implemented.


## Read-only Query API

All query endpoints require an Admin access token:

`Authorization: Bearer <access_token>`

The router is registered under `/api/v1`. Implemented endpoint groups:

- `GET /dashboard`, `GET /projects`
- Backend: `/backend/overview`, `/configs`, `/tests`, `/probe-queue`, `/scheduler`, `/runs`, `/errors`
- GoatVPN: `/goatvpn/overview`, `/installations`, `/active-users`, `/sessions`, `/connections`, `/speed-tests`, `/errors`, `/versions`
- Probe: `/probe/overview`, `/devices`, `/heartbeats`, `/batches`, `/results`, `/errors`
- GitHub: `/github/repositories`, `/workflows`, `/releases`, `/commits`
- Subscription: `/subscription/overview`, `/history`, `/protocols`
- Cross-source history: `GET /history?metric=<key>&from=<ISO-8601>&to=<ISO-8601>&interval=raw|hour|day&source=<source>&project=<project>&status=<status>`

List endpoints accept bounded `limit` and `offset` parameters. The maximum page size is 200 (history accepts up to 2,000 points). All endpoints are GET-only and require a valid, non-revoked Admin session. No endpoint in this router dispatches jobs, modifies source systems, or writes operational data.

Metric responses carry `value`, `unit`, `status`, `updated_at`, and `source`. A missing value is `null`, never a synthetic zero. Empty/not-yet-connected collectors report `not_implemented` or `requires_source_change`; release and commit collectors are explicitly marked `not_implemented` until their adapters are built. Source health is computed from the most recent persisted timestamp and its configured freshness window; it is not a live connectivity probe.

The dashboard is a read model over records already present in the Admin database. It does not itself call GitHub, the operational Backend, Subscription, GoatVPN, or Probe. The GitHub collector populates repository/workflow history plus latest release and commit metadata; the read-only releases and commits endpoints expose those stored records. Other source integrations remain separate steps.


## Read-only source collectors

The first source adapters are operator-invoked and are not exposed as public API
operations. They run inside the trusted Admin Backend environment and write
only to the independent Admin database:

```bash
# Run a specific collector
docker compose exec api python -m app.run_collectors --collector github
docker compose exec api python -m app.run_collectors --collector subscription
docker compose exec api python -m app.run_collectors --collector backend

# Run all adapters in sequence
docker compose exec api python -m app.run_collectors --collector all
```

- **GitHub:** reads metadata, latest commit metadata and up to 100 recent Actions
  runs per allow-listed repository. Workflow records are upserted by GitHub run
  ID; repository metrics are timestamped observations. The default allow-list
  follows the contract. Configure a fine-grained read-only token through the
  deployment secret store for private repository metadata and Actions access.
- **Subscription:** reads the configured HTTPS raw subscription file, computes
  its content hash and protocol counts in memory, and stores only the counts,
  hash and snapshot time. Raw lines and configuration links are never persisted
  or returned. Identical content hashes do not create duplicate snapshots.
- **Backend:** currently records `requires_source_change`. The operational
  Backend does not yet expose an approved structured read-only export API.
  This adapter deliberately does not open its SQLite database, download
  database files, inspect sensitive Git contents, or modify operational repos.

The collector CLI accepts only the fixed collector names `github`,
`subscription`, `backend`, and `all`. Repository allow-lists and the
Subscription URL are deployment configuration, never request parameters.
The Subscription URL is restricted to HTTPS on `raw.githubusercontent.com`.
Each collector uses a PostgreSQL transaction-scoped advisory lock to prevent overlapping runs. Collector exceptions and persisted error messages are sanitized; response
bodies, credentials and raw configuration lines are not logged.

No automatic schedule is enabled yet. Configure a trusted scheduler only after
deployment secrets, outbound egress restrictions, monitoring, and database
backups are ready. Suggested initial intervals are GitHub 5–15 minutes and
Subscription 15 minutes. Backend collection remains blocked until its source
export contract is approved. These collectors are read-only and do not dispatch
or mutate work in any operational GMVPN repository.
