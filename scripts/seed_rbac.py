"""Idempotent async script to seed RBAC permissions and default system roles.

Usage:
    python -m uv run python scripts/seed_rbac.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.database import close_db, get_session_factory, init_db  # noqa: E402
from app.core.redis import close_redis, init_redis  # noqa: E402
from app.db import registry as _registry  # noqa: E402, F401
from app.modules.rbac.service import seed_rbac  # noqa: E402


async def main() -> None:
    init_db()
    await init_redis()
    try:
        factory = get_session_factory()
        async with factory() as session:
            summary = await seed_rbac(session)
        print(
            "RBAC seed complete: "
            f"permissions created={summary['permissions_created']} "
            f"(total={summary['permissions_total']}), "
            f"roles created={summary['roles_created']} "
            f"(total={summary['roles_total']})."
        )
    finally:
        await close_redis()
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
