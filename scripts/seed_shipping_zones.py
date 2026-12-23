"""Idempotent script to seed the 4 Netrokona-centric delivery shipping zones.

Usage:
    python -m uv run python scripts/seed_shipping_zones.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.core.database import close_db, get_session_factory, init_db  # noqa: E402
from app.db import registry as _registry  # noqa: E402, F401
from app.modules.checkout.service import seed_shipping_zones  # noqa: E402


async def main() -> None:
    init_db()
    try:
        factory = get_session_factory()
        async with factory() as session:
            summary = await seed_shipping_zones(session)
        print(
            f"Shipping zones seed complete: created={summary['created']}, total={summary['total']}."
        )
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
