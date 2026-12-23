"""Central SQLModel table registry imported by Alembic `env.py`.

Imports every module's `models` module so `SQLModel.metadata` includes all tables
for Alembic autogenerate and test setup.
(`tracking` and `reports` have no database tables of their own.)
"""

from sqlmodel import SQLModel

from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.auth import models as _auth_models  # noqa: F401
from app.modules.cart import models as _cart_models  # noqa: F401
from app.modules.catalog import models as _catalog_models  # noqa: F401
from app.modules.chatbot import models as _chatbot_models  # noqa: F401
from app.modules.checkout import models as _checkout_models  # noqa: F401
from app.modules.coupons import models as _coupons_models  # noqa: F401
from app.modules.inventory import models as _inventory_models  # noqa: F401
from app.modules.media import models as _media_models  # noqa: F401
from app.modules.notifications import models as _notifications_models  # noqa: F401
from app.modules.orders import models as _orders_models  # noqa: F401
from app.modules.payments import models as _payments_models  # noqa: F401
from app.modules.rbac import models as _rbac_models  # noqa: F401
from app.modules.reviews import models as _reviews_models  # noqa: F401
from app.modules.settings import models as _settings_models  # noqa: F401
from app.modules.shipping import models as _shipping_models  # noqa: F401
from app.modules.support import models as _support_models  # noqa: F401
from app.modules.users import models as _users_models  # noqa: F401
from app.modules.wishlist import models as _wishlist_models  # noqa: F401

target_metadata = SQLModel.metadata

__all__ = ["SQLModel", "target_metadata"]
