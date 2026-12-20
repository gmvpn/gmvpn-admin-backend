from getpass import getpass
import re

from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import AdminUser, AuditLog
from app.security import hash_password


def main() -> None:
    username = input("Admin username: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username):
        raise SystemExit("Username must be 3-80 characters: letters, digits, dot, underscore or hyphen.")
    password = getpass("New admin password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12:
        raise SystemExit("Password must contain at least 12 characters.")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")

    with SessionLocal() as db:
        existing = db.scalar(select(func.count()).select_from(AdminUser))
        if existing:
            raise SystemExit("Bootstrap refused: an admin account already exists.")
        admin = AdminUser(username=username, password_hash=hash_password(password), is_active=True)
        db.add(admin)
        db.flush()
        db.add(AuditLog(actor_type="system", actor_id="bootstrap-cli", action="admin.bootstrap", target_type="admin_user", target_id=str(admin.id), outcome="success"))
        db.commit()
    print("Initial Admin account created. No password was written to disk or logs.")


if __name__ == "__main__":
    main()
