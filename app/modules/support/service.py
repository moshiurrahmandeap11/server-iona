"""Business logic for live customer support chat, Resend email alerts, and SSE events."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.permissions import CurrentUser
from app.core.security import (
    SUPPORT_COOKIE_NAME,
    constant_time_equals,
    generate_opaque_token,
    hash_token,
)
from app.modules.notifications.service import create_admin_notification, send_templated_email
from app.modules.settings.service import get_setting
from app.modules.support.enums import SupportSenderType, SupportThreadStatus
from app.modules.support.exceptions import (
    SupportAccessDeniedError,
    SupportThreadClosedError,
    SupportThreadNotFoundError,
)
from app.modules.support.models import SupportMessage, SupportThread
from app.modules.support.repository import SupportRepository
from app.modules.support.schemas import (
    SupportMessageCreate,
    SupportMessageRead,
    SupportThreadAdminUpdate,
    SupportThreadCreate,
    SupportThreadDetail,
    SupportThreadSummary,
)
from app.modules.support.sse import SupportEventBroker, support_broker
from app.shared.base_model import utc_now
from app.shared.pagination import Page

logger = get_logger(__name__)

SettingGetter = Callable[[AsyncSession, str, object], Awaitable[object]]
EmailAlertDispatcher = Callable[
    [AsyncSession, str, str, str, dict[str, Any]], Awaitable[object]
]

DEFAULT_ALERT_COOLDOWN_MINUTES = 15
_SUPPORT_COOKIE_MAX_AGE_SECONDS = 90 * 86400


def set_support_guest_cookie(response: Response, raw_token: str) -> None:
    """Attach the httpOnly `iona_support` cookie for guest support chat ownership."""
    response.set_cookie(
        key=SUPPORT_COOKIE_NAME,
        value=raw_token,
        max_age=_SUPPORT_COOKIE_MAX_AGE_SECONDS,
        path="/",
        domain=settings.cookie_domain_or_none,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


def should_send_admin_alert(
    *,
    is_new_thread: bool,
    previous_status: str | None,
    admin_alert_sent_at: datetime | None,
    cooldown_minutes: int,
    now: datetime | None = None,
) -> bool:
    """Determine whether an incoming customer message should trigger an admin email alert.

    Rules:
    - Always alert on a new thread.
    - Always alert when a customer reopens a previously `resolved` thread.
    - Always alert if no alert was ever sent.
    - Otherwise alert only after `cooldown_minutes` have elapsed since the last alert.
    """
    if is_new_thread:
        return True
    if previous_status == SupportThreadStatus.RESOLVED.value:
        return True
    if admin_alert_sent_at is None:
        return True
    ref_now = now or utc_now()
    cooldown = timedelta(minutes=max(0, cooldown_minutes))
    return (ref_now - admin_alert_sent_at) >= cooldown


def _assert_customer_thread_access(
    thread: SupportThread,
    *,
    current_user: CurrentUser | None,
    guest_token_hash: str | None,
) -> None:
    """Enforce strict IDOR ownership protection for customer support threads."""
    if thread.user_id is not None:
        if current_user is not None and thread.user_id == current_user.id:
            return
        raise SupportAccessDeniedError()

    # Guest thread: require matching SHA-256 hash from `iona_support` cookie.
    if (
        guest_token_hash
        and thread.guest_token_hash
        and constant_time_equals(thread.guest_token_hash, guest_token_hash)
    ):
        return
    raise SupportAccessDeniedError()


async def _default_email_dispatcher(
    session: AsyncSession,
    to_email: str,
    template: str,
    subject: str,
    context: dict[str, Any],
) -> object:
    result, _log = await send_templated_email(
        session,
        to_email=to_email,
        template=template,
        subject=subject,
        context=context,
    )
    return result


class SupportService:
    """Orchestrates live customer support threads, ownership, email alerts, and SSE events."""

    def __init__(
        self,
        *,
        repository: SupportRepository | None = None,
        broker: SupportEventBroker | None = None,
        setting_getter: SettingGetter | None = None,
        email_dispatcher: EmailAlertDispatcher | None = None,
        enqueue_alert: Callable[[Callable[[], Awaitable[object]]], object] | None = None,
    ) -> None:
        self.repository = repository or SupportRepository()
        self.broker = broker or support_broker
        self._setting_getter: SettingGetter = setting_getter or get_setting
        self._email_dispatcher: EmailAlertDispatcher = email_dispatcher or _default_email_dispatcher
        self._enqueue_alert = enqueue_alert

    async def _resolve_alert_email(self, session: AsyncSession) -> str:
        from_settings = await self._setting_getter(session, "support.alert_email", "")
        candidate = str(from_settings or "").strip()
        if candidate:
            return candidate
        return (settings.SUPPORT_ALERT_EMAIL or "").strip()

    async def _resolve_cooldown_minutes(self, session: AsyncSession) -> int:
        raw = await self._setting_getter(
            session, "support.alert_cooldown_minutes", DEFAULT_ALERT_COOLDOWN_MINUTES
        )
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return max(0, int(raw))
        return DEFAULT_ALERT_COOLDOWN_MINUTES

    async def _dispatch_admin_email_alert(
        self,
        session: AsyncSession,
        thread: SupportThread,
        message_body: str,
    ) -> bool:
        """Send support alert email to admin safely without failing the request."""
        alert_email = await self._resolve_alert_email(session)
        if not alert_email:
            logger.info("support_alert_email_not_configured", thread_id=str(thread.id))
            return False

        admin_base = settings.ADMIN_URL.rstrip("/")
        admin_thread_url = f"{admin_base}/support/{thread.id}"
        snippet = message_body.strip()[:320]
        subject = f"[Iona Support] নতুন মেসেজ: {thread.subject}"
        context: dict[str, Any] = {
            "thread_id": str(thread.id),
            "customer_name": thread.customer_name,
            "customer_phone": thread.customer_phone,
            "customer_email": thread.customer_email,
            "order_number": thread.order_number,
            "subject": thread.subject,
            "message_snippet": snippet,
            "admin_thread_url": admin_thread_url,
        }

        async def _send() -> object:
            try:
                return await self._email_dispatcher(
                    session,
                    alert_email,
                    "support_admin_alert.html",
                    subject,
                    context,
                )
            except Exception as exc:
                logger.warning(
                    "support_admin_email_alert_failed",
                    thread_id=str(thread.id),
                    error=str(exc),
                )
                return None

        if self._enqueue_alert is not None:
            self._enqueue_alert(_send)
            return True
        await _send()
        return True

    async def _dispatch_customer_reply_email(
        self,
        session: AsyncSession,
        thread: SupportThread,
        reply_body: str,
    ) -> bool:
        """Send reply notification email to customer if email is present."""
        if not thread.customer_email:
            return False

        store_base = settings.STORE_URL.rstrip("/")
        thread_url = f"{store_base}/support/{thread.id}"
        subject = f"Iona Support — আপনার প্রশ্নের উত্তর এসেছে ({thread.subject})"
        context: dict[str, Any] = {
            "customer_name": thread.customer_name,
            "order_number": thread.order_number,
            "subject": thread.subject,
            "reply_snippet": reply_body.strip()[:400],
            "thread_url": thread_url,
        }

        async def _send() -> object:
            try:
                return await self._email_dispatcher(
                    session,
                    thread.customer_email or "",
                    "support_customer_reply.html",
                    subject,
                    context,
                )
            except Exception as exc:
                logger.warning(
                    "support_customer_reply_email_failed",
                    thread_id=str(thread.id),
                    error=str(exc),
                )
                return None

        if self._enqueue_alert is not None:
            self._enqueue_alert(_send)
            return True
        await _send()
        return True

    async def _build_detail(
        self, session: AsyncSession, thread: SupportThread
    ) -> SupportThreadDetail:
        messages = await self.repository.get_messages_for_thread(session, thread.id)
        summary = SupportThreadSummary.model_validate(thread)
        return SupportThreadDetail(
            **summary.model_dump(),
            messages=[SupportMessageRead.model_validate(m) for m in messages],
        )

    # ------------------------------------------------------------------
    # Customer Operations
    # ------------------------------------------------------------------

    async def create_thread(
        self,
        session: AsyncSession,
        *,
        payload: SupportThreadCreate,
        current_user: CurrentUser | None,
        existing_guest_token: str | None,
    ) -> tuple[SupportThreadDetail, str | None]:
        """Open a new support chat thread and return `(detail, new_guest_token_if_created)`."""
        now = utc_now()
        new_guest_token: str | None = None
        guest_token_hash: str | None = None

        if current_user is not None:
            user_id: uuid.UUID | None = current_user.id
            customer_name = (payload.customer_name or current_user.full_name).strip()
            customer_email = (
                str(payload.customer_email) if payload.customer_email else current_user.email
            )
            customer_phone = payload.customer_phone or current_user.phone
        else:
            user_id = None
            raw_guest = (existing_guest_token or "").strip()
            if not raw_guest:
                raw_guest = generate_opaque_token(32)
                new_guest_token = raw_guest
            guest_token_hash = hash_token(raw_guest)
            customer_name = (payload.customer_name or "অতিথি গ্রাহক").strip()
            customer_email = str(payload.customer_email) if payload.customer_email else None
            customer_phone = payload.customer_phone

        thread = SupportThread(
            user_id=user_id,
            guest_token_hash=guest_token_hash,
            customer_name=customer_name[:150],
            customer_email=customer_email,
            customer_phone=customer_phone,
            subject=payload.subject.strip()[:200],
            order_number=payload.order_number.strip().upper() if payload.order_number else None,
            status=SupportThreadStatus.PENDING_ADMIN.value,
            admin_alert_sent_at=now,
            last_message_at=now,
            unread_by_admin=1,
            unread_by_customer=0,
        )
        saved_thread = await self.repository.create_thread(session, thread)

        first_msg = SupportMessage(
            thread_id=saved_thread.id,
            sender_type=SupportSenderType.CUSTOMER.value,
            sender_id=user_id,
            body=payload.message.strip(),
            attachments=list(payload.attachments),
        )
        saved_msg = await self.repository.create_message(session, first_msg)

        try:
            await create_admin_notification(
                session,
                type="support_thread",
                title=f"নতুন সাপোর্ট চ্যাট: {saved_thread.subject}",
                body=f"{saved_thread.customer_name}: {saved_msg.body[:120]}",
                link=f"/support/{saved_thread.id}",
            )
        except Exception as exc:
            logger.warning("support_admin_inapp_notification_failed", error=str(exc))

        await session.commit()

        # Notify admin email and SSE subscribers after commit
        await self._dispatch_admin_email_alert(session, saved_thread, saved_msg.body)
        await self.broker.publish(
            saved_thread.id,
            "message",
            SupportMessageRead.model_validate(saved_msg).model_dump(mode="json"),
        )

        detail = await self._build_detail(session, saved_thread)
        return detail, new_guest_token

    async def list_customer_threads(
        self,
        session: AsyncSession,
        *,
        current_user: CurrentUser | None,
        guest_token: str | None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[SupportThreadSummary]:
        user_id = current_user.id if current_user is not None else None
        guest_hash = (
            hash_token(guest_token.strip()) if (guest_token and guest_token.strip()) else None
        )
        if user_id is None and guest_hash is None:
            return Page.create(items=[], total=0, page=page, page_size=page_size)

        offset = (page - 1) * page_size
        rows, total = await self.repository.list_customer_threads(
            session,
            user_id=user_id,
            guest_token_hash=guest_hash,
            offset=offset,
            limit=page_size,
        )
        return Page.create(
            items=[SupportThreadSummary.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_customer_thread(
        self,
        session: AsyncSession,
        *,
        thread_id: uuid.UUID,
        current_user: CurrentUser | None,
        guest_token: str | None,
    ) -> SupportThreadDetail:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()
        guest_hash = (
            hash_token(guest_token.strip()) if (guest_token and guest_token.strip()) else None
        )
        _assert_customer_thread_access(
            thread, current_user=current_user, guest_token_hash=guest_hash
        )

        if thread.unread_by_customer > 0:
            thread.unread_by_customer = 0
            session.add(thread)
            await session.commit()
            await session.refresh(thread)
        return await self._build_detail(session, thread)

    async def verify_customer_stream_access(
        self,
        session: AsyncSession,
        *,
        thread_id: uuid.UUID,
        current_user: CurrentUser | None,
        guest_token: str | None,
    ) -> SupportThread:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()
        guest_hash = (
            hash_token(guest_token.strip()) if (guest_token and guest_token.strip()) else None
        )
        _assert_customer_thread_access(
            thread, current_user=current_user, guest_token_hash=guest_hash
        )
        return thread

    async def post_customer_message(
        self,
        session: AsyncSession,
        *,
        thread_id: uuid.UUID,
        payload: SupportMessageCreate,
        current_user: CurrentUser | None,
        guest_token: str | None,
    ) -> SupportMessageRead:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()
        guest_hash = (
            hash_token(guest_token.strip()) if (guest_token and guest_token.strip()) else None
        )
        _assert_customer_thread_access(
            thread, current_user=current_user, guest_token_hash=guest_hash
        )

        if thread.status == SupportThreadStatus.CLOSED.value:
            raise SupportThreadClosedError()

        now = utc_now()
        previous_status = thread.status
        cooldown_minutes = await self._resolve_cooldown_minutes(session)
        alert_due = should_send_admin_alert(
            is_new_thread=False,
            previous_status=previous_status,
            admin_alert_sent_at=thread.admin_alert_sent_at,
            cooldown_minutes=cooldown_minutes,
            now=now,
        )

        msg = SupportMessage(
            thread_id=thread.id,
            sender_type=SupportSenderType.CUSTOMER.value,
            sender_id=current_user.id if current_user is not None else None,
            body=payload.body.strip(),
            attachments=list(payload.attachments),
        )
        saved_msg = await self.repository.create_message(session, msg)

        thread.status = SupportThreadStatus.PENDING_ADMIN.value
        thread.last_message_at = now
        thread.unread_by_admin += 1
        thread.updated_at = now
        if alert_due:
            thread.admin_alert_sent_at = now
        session.add(thread)

        if alert_due:
            try:
                await create_admin_notification(
                    session,
                    type="support_message",
                    title=f"গ্রাহকের নতুন মেসেজ: {thread.subject}",
                    body=f"{thread.customer_name}: {saved_msg.body[:120]}",
                    link=f"/support/{thread.id}",
                )
            except Exception as exc:
                logger.warning("support_admin_inapp_notification_failed", error=str(exc))

        await session.commit()

        if alert_due:
            await self._dispatch_admin_email_alert(session, thread, saved_msg.body)

        msg_read = SupportMessageRead.model_validate(saved_msg)
        await self.broker.publish(thread.id, "message", msg_read.model_dump(mode="json"))
        return msg_read

    # ------------------------------------------------------------------
    # Admin Operations
    # ------------------------------------------------------------------

    async def list_admin_threads(
        self,
        session: AsyncSession,
        *,
        status: SupportThreadStatus | None = None,
        assigned_to: uuid.UUID | None = None,
        unassigned_only: bool = False,
        q: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[SupportThreadSummary]:
        offset = (page - 1) * page_size
        rows, total = await self.repository.list_admin_threads(
            session,
            status=status,
            assigned_to=assigned_to,
            unassigned_only=unassigned_only,
            search=q,
            offset=offset,
            limit=page_size,
        )
        return Page.create(
            items=[SupportThreadSummary.model_validate(r) for r in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_admin_thread(
        self, session: AsyncSession, *, thread_id: uuid.UUID
    ) -> SupportThreadDetail:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()
        if thread.unread_by_admin > 0:
            thread.unread_by_admin = 0
            session.add(thread)
            await session.commit()
            await session.refresh(thread)
        return await self._build_detail(session, thread)

    async def post_admin_reply(
        self,
        session: AsyncSession,
        *,
        thread_id: uuid.UUID,
        admin_id: uuid.UUID,
        payload: SupportMessageCreate,
    ) -> SupportMessageRead:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()

        now = utc_now()
        msg = SupportMessage(
            thread_id=thread.id,
            sender_type=SupportSenderType.ADMIN.value,
            sender_id=admin_id,
            body=payload.body.strip(),
            attachments=list(payload.attachments),
        )
        saved_msg = await self.repository.create_message(session, msg)

        if thread.assigned_to is None:
            thread.assigned_to = admin_id
        thread.status = SupportThreadStatus.WAITING_CUSTOMER.value
        thread.last_message_at = now
        thread.unread_by_admin = 0
        thread.unread_by_customer += 1
        thread.updated_at = now
        session.add(thread)
        await session.commit()

        await self._dispatch_customer_reply_email(session, thread, saved_msg.body)
        msg_read = SupportMessageRead.model_validate(saved_msg)
        await self.broker.publish(thread.id, "message", msg_read.model_dump(mode="json"))
        return msg_read

    async def update_admin_thread(
        self,
        session: AsyncSession,
        *,
        thread_id: uuid.UUID,
        payload: SupportThreadAdminUpdate,
    ) -> SupportThreadSummary:
        thread = await self.repository.get_thread_by_id(session, thread_id)
        if thread is None:
            raise SupportThreadNotFoundError()

        data = payload.model_dump(exclude_unset=True)
        if "assigned_to" in data:
            thread.assigned_to = data["assigned_to"]
        if "status" in data and data["status"] is not None:
            thread.status = SupportThreadStatus(data["status"]).value
        thread.updated_at = utc_now()
        session.add(thread)
        await session.commit()
        await session.refresh(thread)

        summary = SupportThreadSummary.model_validate(thread)
        await self.broker.publish(
            thread.id,
            "status",
            {
                "status": thread.status,
                "assigned_to": str(thread.assigned_to) if thread.assigned_to else None,
            },
        )
        return summary
