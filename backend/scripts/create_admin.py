from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.models.auth import User

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIN_ADMIN_PASSWORD_LENGTH = 12
MAX_ADMIN_PASSWORD_LENGTH = 255
_email_adapter = TypeAdapter(EmailStr)


def _ensure_backend_on_sys_path() -> None:
    backend_dir_str = str(BACKEND_DIR)
    if backend_dir_str not in sys.path:
        sys.path.insert(0, backend_dir_str)


def create_admin_user(
    db: Session,
    *,
    username: str,
    email: str,
    full_name: str,
    password: str,
    allow_additional: bool = False,
) -> User:
    _ensure_backend_on_sys_path()
    from app.core.security import hash_password
    from app.models.auth import Role, User

    normalized_username = username.strip()
    if not normalized_username or len(normalized_username) > 64:
        raise ValueError("Username must be between 1 and 64 non-whitespace characters.")

    normalized_full_name = full_name.strip()
    if not normalized_full_name or len(normalized_full_name) > 150:
        raise ValueError("Full name must be between 1 and 150 non-whitespace characters.")

    try:
        validated_email = str(_email_adapter.validate_python(email.strip())).lower()
    except ValidationError as exc:
        raise ValueError("A valid email address is required.") from exc

    if len(password) < MIN_ADMIN_PASSWORD_LENGTH or len(password) > MAX_ADMIN_PASSWORD_LENGTH:
        raise ValueError(
            f"Admin password must be between {MIN_ADMIN_PASSWORD_LENGTH} and "
            f"{MAX_ADMIN_PASSWORD_LENGTH} characters."
        )

    admin_role = db.scalar(select(Role).where(Role.key == "admin"))
    if admin_role is None:
        raise ValueError("Role 'admin' not found. Run scripts/seed_roles.py first.")

    if not allow_additional:
        existing_admin_id = db.scalar(
            select(User.id).where(User.role_id == admin_role.id).limit(1)
        )
        if existing_admin_id is not None:
            raise ValueError(
                "An admin account already exists. Pass --allow-additional to create another admin."
            )

    duplicate_user = db.scalar(
        select(User).where(
            or_(
                func.lower(User.username) == normalized_username.lower(),
                func.lower(User.email) == validated_email,
            )
        )
    )
    if duplicate_user is not None:
        raise ValueError("A user with that username or email already exists.")

    admin_user = User(
        username=normalized_username,
        email=validated_email,
        full_name=normalized_full_name,
        password_hash=hash_password(password),
        role_id=admin_role.id,
        facility_id=None,
        totp_secret_encrypted=None,
        totp_enabled=False,
        is_active=True,
    )
    db.add(admin_user)
    db.flush()
    return admin_user


def _prompt_password() -> str:
    password = getpass.getpass("Admin password (min 12 chars): ")
    confirmation = getpass.getpass("Confirm admin password: ")
    if password != confirmation:
        raise ValueError("Passwords do not match.")
    return password


def main(argv: list[str] | None = None) -> int:
    _ensure_backend_on_sys_path()
    from app.core.db import SessionLocal

    parser = argparse.ArgumentParser(
        description="Bootstrap an initial AfyaCity AI admin account."
    )
    parser.add_argument("--username", required=True, help="Unique admin username.")
    parser.add_argument("--email", required=True, help="Unique admin email address.")
    parser.add_argument("--full-name", required=True, help="Full display name.")
    parser.add_argument(
        "--password",
        default=None,
        help="Admin password (if omitted, prompted interactively without echo).",
    )
    parser.add_argument(
        "--allow-additional",
        action="store_true",
        help="Allow creating an additional admin when one already exists.",
    )
    args = parser.parse_args(argv)

    try:
        password = args.password if args.password is not None else _prompt_password()
        with SessionLocal() as db:
            try:
                admin_user = create_admin_user(
                    db,
                    username=args.username,
                    email=args.email,
                    full_name=args.full_name,
                    password=password,
                    allow_additional=args.allow_additional,
                )
                created_username = admin_user.username
                created_email = admin_user.email
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise ValueError("A user with that username or email already exists.") from exc
            print(f"Created admin user '{created_username}' ({created_email}).")
    except (EOFError, KeyboardInterrupt):
        print("Error: Admin creation cancelled.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
