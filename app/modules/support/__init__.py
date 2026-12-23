"""Live customer support chat module with admin Resend alerts and SSE streaming."""

from app.modules.support.enums import SupportSenderType, SupportThreadStatus
from app.modules.support.models import SupportMessage, SupportThread
from app.modules.support.schemas import (
    SupportMessageCreate,
    SupportMessageRead,
    SupportThreadAdminUpdate,
    SupportThreadCreate,
    SupportThreadDetail,
    SupportThreadSummary,
)
from app.modules.support.service import (
    SupportService,
    set_support_guest_cookie,
    should_send_admin_alert,
)
from app.modules.support.sse import (
    SSE_HEADERS,
    SupportEventBroker,
    format_sse_event,
    format_sse_heartbeat,
    support_broker,
    support_channel_name,
)

__all__ = [
    "SSE_HEADERS",
    "SupportEventBroker",
    "SupportMessage",
    "SupportMessageCreate",
    "SupportMessageRead",
    "SupportSenderType",
    "SupportService",
    "SupportThread",
    "SupportThreadAdminUpdate",
    "SupportThreadCreate",
    "SupportThreadDetail",
    "SupportThreadStatus",
    "SupportThreadSummary",
    "format_sse_event",
    "format_sse_heartbeat",
    "set_support_guest_cookie",
    "should_send_admin_alert",
    "support_broker",
    "support_channel_name",
]
