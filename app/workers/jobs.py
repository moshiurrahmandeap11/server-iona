"""ARQ background jobs and graceful enqueue helper for server-iona."""

from __future__ import annotations

import contextlib
import importlib
import uuid
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.modules.notifications.service import create_admin_notification, send_templated_email
from app.modules.settings.service import get_setting

logger = get_logger(__name__)


async def send_email_job(
    _ctx: dict[str, Any],
    *,
    to_email: str,
    template: str,
    subject: str,
    context: dict[str, Any],
    text: str | None = None,
    from_email: str | None = None,
    reply_to: str | None = None,
) -> dict[str, Any]:
    """Send a templated email via Resend and record it in `email_logs`."""
    factory = get_session_factory()
    async with factory() as session:
        result, _log = await send_templated_email(
            session,
            to_email=to_email,
            template=template,
            subject=subject,
            context=context,
            text=text,
            from_email=from_email,
            reply_to=reply_to,
        )
    return {
        "status": result.status,
        "provider_message_id": result.provider_message_id,
        "error": result.error,
    }


async def send_support_alert_email_job(
    _ctx: dict[str, Any],
    *,
    thread_id: str,
    customer_name: str,
    subject: str,
    message_snippet: str,
    customer_phone: str | None = None,
    customer_email: str | None = None,
    order_number: str | None = None,
    to_email: str | None = None,
    admin_thread_url: str | None = None,
) -> dict[str, Any]:
    """Send immediate admin alert email (`support_admin_alert.html`) for a support chat knock."""
    factory = get_session_factory()
    async with factory() as session:
        recipient = (to_email or "").strip()
        if not recipient:
            from_settings = await get_setting(session, "support.alert_email", "")
            recipient = str(from_settings or settings.SUPPORT_ALERT_EMAIL or "").strip()
        if not recipient:
            logger.warning("support_alert_email_job_no_recipient", thread_id=thread_id)
            return {"status": "skipped", "reason": "no_recipient"}

        target_url = admin_thread_url or f"{settings.ADMIN_URL.rstrip('/')}/support/{thread_id}"
        result, _log = await send_templated_email(
            session,
            to_email=recipient,
            template="support_admin_alert.html",
            subject=f"[Iona Support] নতুন মেসেজ: {subject}",
            context={
                "thread_id": thread_id,
                "customer_name": customer_name,
                "customer_phone": customer_phone,
                "customer_email": customer_email,
                "order_number": order_number,
                "subject": subject,
                "message_snippet": message_snippet[:320],
                "admin_thread_url": target_url,
            },
        )
    return {
        "status": result.status,
        "provider_message_id": result.provider_message_id,
        "error": result.error,
    }


async def notify_admins_job(
    _ctx: dict[str, Any],
    *,
    type: str,
    title: str,
    body: str,
    link: str | None = None,
    user_id: str | None = None,
    role_key: str | None = None,
) -> dict[str, str]:
    """Persist an in-app notification for staff."""
    parsed_user_id = uuid.UUID(user_id) if user_id else None
    factory = get_session_factory()
    async with factory() as session:
        notification = await create_admin_notification(
            session,
            type=type,
            title=title,
            body=body,
            link=link,
            user_id=parsed_user_id,
            role_key=role_key,
        )
        await session.commit()
    return {"notification_id": str(notification.id)}


async def embed_product_job(_ctx: dict[str, Any], product_id: str) -> dict[str, Any]:
    """Re-embed a product in pgvector RAG index (dynamic import safe before Wave 6)."""
    try:
        indexer = importlib.import_module("app.modules.chatbot.rag.indexer")
    except ModuleNotFoundError:
        logger.warning("embed_product_job_indexer_missing", product_id=product_id)
        return {"status": "skipped", "reason": "indexer_not_available"}

    fn = getattr(indexer, "index_product", None)
    if fn is None:
        logger.warning("embed_product_job_fn_missing", product_id=product_id)
        return {"status": "skipped", "reason": "index_product_not_found"}

    factory = get_session_factory()
    async with factory() as session:
        await fn(session, uuid.UUID(product_id))
        await session.commit()
    return {"status": "indexed", "product_id": product_id}


async def embed_document_job(_ctx: dict[str, Any], document_id: str) -> dict[str, Any]:
    """Re-embed a knowledge document in pgvector RAG index (dynamic import safe before Wave 6)."""
    try:
        indexer = importlib.import_module("app.modules.chatbot.rag.indexer")
    except ModuleNotFoundError:
        logger.warning("embed_document_job_indexer_missing", document_id=document_id)
        return {"status": "skipped", "reason": "indexer_not_available"}

    fn = getattr(indexer, "index_knowledge_document", None)
    doc_model = getattr(indexer, "KnowledgeDocument", None)
    if fn is None or doc_model is None:
        logger.warning("embed_document_job_fn_missing", document_id=document_id)
        return {"status": "skipped", "reason": "index_knowledge_document_not_found"}

    factory = get_session_factory()
    async with factory() as session:
        doc = await session.get(doc_model, uuid.UUID(document_id))
        if doc is None:
            logger.info("embed_document_job_missing_row", document_id=document_id)
            return {"status": "skipped", "reason": "document_not_found"}
        await fn(session, doc)
        await session.commit()
    return {"status": "indexed", "document_id": document_id}


async def link_guest_orders_job(
    _ctx: dict[str, Any], user_id: str, email: str
) -> dict[str, Any]:
    """Link historical guest orders by verified email (dynamic import safe before Wave 6)."""
    try:
        orders_svc = importlib.import_module("app.modules.orders.service")
    except ModuleNotFoundError:
        logger.warning("link_guest_orders_job_orders_missing", user_id=user_id)
        return {"status": "skipped", "reason": "orders_service_not_available"}

    fn = getattr(orders_svc, "link_guest_orders_by_email", None)
    if fn is None:
        logger.warning("link_guest_orders_job_fn_missing", user_id=user_id)
        return {"status": "skipped", "reason": "link_guest_orders_by_email_not_found"}

    factory = get_session_factory()
    async with factory() as session:
        linked = await fn(session, user_id=uuid.UUID(user_id), verified_email=email)
        await session.commit()
    return {"status": "ok", "linked_count": int(linked or 0)}


async def enqueue_job(
    name: str,
    *args: Any,
    redis_url: str | None = None,
    **kwargs: Any,
) -> bool:
    """Enqueue an ARQ background job; returns False gracefully if Redis is unreachable."""
    dsn = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
    if not dsn:
        logger.warning("arq_enqueue_skipped_no_redis_url", job=name)
        return False

    pool = None
    try:
        pool = await create_pool(RedisSettings.from_dsn(dsn))
        await pool.enqueue_job(name, *args, **kwargs)
        return True
    except Exception as exc:
        logger.warning("arq_enqueue_failed", job=name, error=str(exc))
        return False
    finally:
        if pool is not None:
            with contextlib.suppress(Exception):
                await pool.aclose()
