import argparse
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from app.database import SessionLocal
from app.models import ApiCredential

ALLOWED_SOURCES = (
    "goatvpn", "probe", "backend", "subscription", "github", "telegram_scraper", "engine"
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Issue a scoped GMVPN Admin device ingestion credential.")
    parser.add_argument("--name", required=True, help="Human-readable credential label")
    parser.add_argument("--source", required=True, choices=ALLOWED_SOURCES)
    parser.add_argument("--instance-id", required=True, help="Stable pseudonymous instance identifier")
    parser.add_argument("--expires-days", type=int, default=90)
    args = parser.parse_args()
    if not args.instance_id or len(args.instance_id) > 160:
        raise SystemExit("Instance ID must contain 1-160 characters.")
    if args.expires_days < 1 or args.expires_days > 365:
        raise SystemExit("Expiry must be between 1 and 365 days.")

    prefix = "gmad_" + secrets.token_hex(6)
    token = prefix + "." + secrets.token_urlsafe(32)
    credential = ApiCredential(
        name=args.name,
        credential_type="device",
        token_prefix=prefix,
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        source=args.source,
        source_instance_id=args.instance_id,
        scopes=["ingest:events"],
        expires_at=datetime.now(timezone.utc) + timedelta(days=args.expires_days),
    )
    with SessionLocal() as db:
        db.add(credential)
        db.commit()
    print("Credential created. Copy it now; it cannot be retrieved again:")
    print(token)


if __name__ == "__main__":
    main()
