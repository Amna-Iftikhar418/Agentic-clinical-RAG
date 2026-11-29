"""Create or update the single clinic administrator from .env.

Run: python -m backend.scripts.seed_admin
This script is idempotent: one existing admin is updated, never duplicated.
"""
from sqlalchemy import select
from backend.config.database import Base, engine, SessionLocal
from backend.config.settings import settings
from backend.models import AuthUser  # imports model metadata
from backend.routes.auth import _hash


def main():
    if not settings.admin_email or not settings.admin_password:
        raise SystemExit("Set ADMIN_EMAIL and ADMIN_PASSWORD in the project .env first.")
    if len(settings.admin_password) < 12:
        raise SystemExit("ADMIN_PASSWORD must contain at least 12 characters.")
    Base.metadata.create_all(bind=engine)
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    with engine.begin() as conn:
        if "display_name" not in {c["name"] for c in inspector.get_columns("auth_users")}:
            conn.execute(text("ALTER TABLE auth_users ADD COLUMN display_name VARCHAR(120)"))
        if "approval_status" not in {c["name"] for c in inspector.get_columns("dentists")}:
            conn.execute(text("ALTER TABLE dentists ADD COLUMN approval_status VARCHAR(20) NOT NULL DEFAULT 'approved'"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dentists_approval_status ON dentists (approval_status)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_auth_users_single_admin ON auth_users (role) WHERE role = 'admin'"))
    with SessionLocal() as db:
        admins = list(db.scalars(select(AuthUser).where(AuthUser.role == "admin")).all())
        if len(admins) > 1:
            raise SystemExit("More than one admin already exists. Resolve this manually before seeding; refusing to delete accounts automatically.")
        email = settings.admin_email.strip().lower()
        duplicate = db.scalar(select(AuthUser).where(AuthUser.email == email))
        if duplicate and duplicate.role != "admin":
            raise SystemExit("ADMIN_EMAIL belongs to a non-admin account. Choose a different email.")
        if admins:
            admin = admins[0]
            if duplicate and duplicate.id != admin.id:
                raise SystemExit("ADMIN_EMAIL belongs to another account. Choose a different email.")
            admin.email = email
            admin.password_hash = _hash(settings.admin_password)
            admin.display_name = settings.admin_full_name.strip()
            admin.patient_id = None
            admin.dentist_id = None
            print("Existing single Admin account updated from .env.")
        else:
            admin = AuthUser(email=email, password_hash=_hash(settings.admin_password), role="admin", display_name=settings.admin_full_name.strip())
            db.add(admin)
            print("Single Admin account created.")
        db.commit()
        print(f"Admin email: {email}")
        print("For security, do not print or share the password.")

if __name__ == "__main__":
    main()
