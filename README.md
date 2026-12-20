# GMVPN Admin Backend

Private control plane for GMVPN Admin.

## Architecture
- FastAPI is the only application interface.
- PostgreSQL is a separate private service; never commit database files, backups, credentials, or production data.
- The public gmvpn-admin-runner uses ephemeral GitHub-hosted Actions runners and communicates with this API over HTTPS.
- Runner must never receive database credentials or connect directly to PostgreSQL.
- Android Admin communicates only with this API.

## Status
Initial foundation only: liveness endpoint and configuration scaffold. Authentication, migrations, ingestion contracts, collectors, dashboards, and runner dispatch are not enabled. Do not expose this as a production service until these controls are implemented and reviewed.

## Local development
1. Copy .env.example to .env and replace placeholders with locally generated values.
2. Add POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD to the local .env before starting the database.
3. Start PostgreSQL with docker compose up -d db.
4. Install requirements.txt and run uvicorn app.main:app --reload.

## Production
Use private PostgreSQL networking, HTTPS, a secret manager, restricted DB ingress, backups, restore tests, monitoring, and audit logging.