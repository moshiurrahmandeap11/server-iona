"""Create or promote a super_admin user safely via CLI arguments, env vars, or prompts.

Never hardcodes a password.

Usage:
    python -m uv run python scripts/create_superadmin.py --email admin@iona.bd --name "Owner"
    # Or via env vars: SUPERADMIN_EMAIL, SUPERADMIN_NAME, SUPERADMIN_PASSWORD, SUPERADMIN_PHONE
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.database import close_db, get_session_factory, init_db  # noqa: E402
from app.core.redis import close_redis, init_redis  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db import registry as _registry  # noqa: E402, F401
from app.modules.rbac import repository as rbac_repo  # noqa: E402
from app.modules.rbac.constants import SUPER_ADMIN_ROLE_KEY  # noqa: E402
from app.modules.rbac.models import UserRole  # noqa: E402
from app.modules.rbac.service import invalidate_user_perm_cache, seed_rbac  # noqa: E402
from app.modules.users import repository as user_repo  # noqa: E402
from app.modules.users.enums import UserStatus  # noqa: E402
from app.modules.users.models import User  # noqa: E402
from app.shared.base_model import utc_now  # noqa: E402
from app.shared.phone import normalize_bd_phone  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create or promote an Iona super_admin account.")
    parser.add_argument(
        "--email",
        default=os.environ.get("SUPERADMIN_EMAIL", ""),
        help="Super admin email address (or set SUPERADMIN_EMAIL)",
    )
    parser.add_argument(
        "--name",
        default=os.environ.get("SUPERADMIN_NAME", ""),
        help="Full name (or set SUPERADMIN_NAME)",
    )
    parser.add_argument(
        "--phone",
        default=os.environ.get("SUPERADMIN_PHONE", ""),
        help="Optional BD mobile number (or set SUPERADMIN_PHONE)",
    )
    return parser.parse_args()


def _prompt_password() -> str:
    env_password = os.environ.get("SUPERADMIN_PASSWORD", "")
    if env_password:
        if len(env_password) < 8:
            raise SystemExit("SUPERADMIN_PASSWORD must be at least 8 characters.")
        return env_password

    pw = getpass.getpass("Super Admin Password (min 8 chars): ")
    confirm = getpass.getpass("Confirm Password: ")
    if pw != confirm:
        raise SystemExit("Passwords do not match.")
    if len(pw) < 8:
        raise SystemExit("Password must be at least 8 characters.")
    return pw


async def create_or_promote_superadmin(
    *,
    email: str,
    full_name: str,
    password: str | None,
    phone: str | None = None,
) -> None:
    normalized_email = email.strip().lower()
    if not normalized_email or "@" not in normalized_email:
        raise SystemExit("A valid email address is required.")

    normalized_phone = normalize_bd_phone(phone) if phone and phone.strip() else None

    init_db()
    await init_redis()
    try:
        factory = get_session_factory()
        async with factory() as session:
            await seed_rbac(session)

            role = await rbac_repo.get_role_by_key(session, SUPER_ADMIN_ROLE_KEY)
            if role is None:
                raise SystemExit("super_admin role missing after RBAC seed.")

            user = await user_repo.get_user_by_email(session, normalized_email)
            now = utc_now()
            if user is None:
                if not password:
                    raise SystemExit("Password is required when creating a new super_admin.")
                user = User(
                    email=normalized_email,
                    email_verified_at=now,
                    password_hash=hash_password(password),
                    full_name=full_name.strip() or "Super Admin",
                    phone=normalized_phone,
                    status=UserStatus.ACTIVE.value,
                    perm_ver=1,
                )
                session.add(user)
                await session.flush()
                action = "Created"
            else:
                user.status = UserStatus.ACTIVE.value
                user.deleted_at = None
                user.email_verified_at = user.email_verified_at or now
                if password:
                    user.password_hash = hash_password(password)
                if full_name.strip():
                    user.full_name = full_name.strip()
                if normalized_phone:
                    user.phone = normalized_phone
                user.perm_ver += 1
                session.add(user)
                await session.flush()
                action = "Updated/promoted"

            has_role = await rbac_repo.user_has_role_key(session, user.id, SUPER_ADMIN_ROLE_KEY)
            if not has_role:
                session.add(UserRole(user_id=user.id, role_id=role.id, assigned_by=None))

            await session.commit()
            await invalidate_user_perm_cache(user.id)
            print(f"{action} super_admin: {user.email} (id={user.id})")
    finally:
        await close_redis()
        await close_db()


def main() -> None:
    args = _parse_args()
    email = args.email.strip() or input("Super Admin Email: ").strip()
    name = args.name.strip() or input("Full Name [Super Admin]: ").strip() or "Super Admin"
    phone = args.phone.strip() or None
    password = _prompt_password()

    asyncio.run(
        create_or_promote_superadmin(
            email=email,
            full_name=name,
            password=password,
            phone=phone,
        )
    )


if __name__ == "__main__":
    main()
