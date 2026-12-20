# GMVPN Admin Backend

Private control plane for the GMVPN Admin ecosystem.

## Authoritative contract

**[contract-json](./contract-json) is the source of truth.** Read the complete current file before every implementation task. The data definitions, status semantics, event envelope, idempotency, retention, API outline, and source-specific requirements in sections 1–15 remain binding. Section 16.1–16.5 adds the deployment and security boundary: private Backend, private independent PostgreSQL, and a public GitHub-hosted Runner. Do not silently diverge from it; contract changes require an explicit versioned amendment.

## Security architecture

- This repository is **Private** and contains the Admin API, models, migrations, and server-side logic.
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
- SQLAlchemy models for the contract's initial core tables (supplementary history tables are staged for later migrations).
- Alembic migration framework with an initial baseline migration.
- PostgreSQL connectivity and migration configuration.

## Not yet production-enabled

Authentication, ingestion, query APIs, collectors, metric calculations, Runner dispatch/lease protocol, deployment, backup/restore, and Android Admin remain separate implementation steps. A GitHub commit or file verification is not a runtime test.

## Local development

1. Copy `.env.example` to `.env`, replace every placeholder, and set `APP_ENV=development`.
2. Keep the real `.env` untracked.
3. Run `docker compose up --build`. The API and PostgreSQL start on a private Compose network; only the API is bound to host loopback (127.0.0.1:8000). The API container applies Alembic migrations before starting.
4. Open `http://127.0.0.1:8000/health/live` and `/health/ready` to check liveness and DB readiness.
5. For host-native development, use a separate local PostgreSQL instance and a host-resolvable `DATABASE_URL`; do not publish the production database port.

## Production

Use private PostgreSQL networking, HTTPS, a secret manager, restricted DB ingress, encrypted backups, restore tests, monitoring, audit logging, and least-privilege credentials. Do not reuse the local loopback port binding as a production exposure rule.
