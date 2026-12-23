"""Tests for product reviews and live customer support chat (alerts + SSE + IDOR)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.database import get_session
from app.core.exceptions import register_exception_handlers
from app.core.permissions import CurrentUser, get_current_user, get_current_user_optional
from app.core.security import SUPPORT_COOKIE_NAME, hash_token
from app.modules.reviews.admin_router import (
    admin_router as reviews_admin_router,
)
from app.modules.reviews.admin_router import (
    get_review_service as get_admin_review_service,
)
from app.modules.reviews.exceptions import (
    DuplicateReviewError,
    ReviewNotFoundError,
    ReviewPermissionError,
)
from app.modules.reviews.models import ProductReview
from app.modules.reviews.router import (
    get_review_service as get_public_review_service,
)
from app.modules.reviews.router import (
    router as reviews_public_router,
)
from app.modules.reviews.schemas import (
    ProductReviewCreate,
    ProductReviewRead,
    ProductReviewsResponse,
    ProductReviewUpdate,
)
from app.modules.reviews.service import ReviewService, compute_rating_stats
from app.modules.support.admin_router import (
    admin_router as support_admin_router,
)
from app.modules.support.admin_router import (
    get_support_service as get_admin_support_service,
)
from app.modules.support.enums import SupportSenderType, SupportThreadStatus
from app.modules.support.exceptions import (
    SupportAccessDeniedError,
    SupportThreadClosedError,
)
from app.modules.support.models import SupportMessage, SupportThread
from app.modules.support.router import (
    get_support_service as get_customer_support_service,
)
from app.modules.support.router import (
    router as support_customer_router,
)
from app.modules.support.schemas import (
    SupportMessageCreate,
    SupportThreadCreate,
)
from app.modules.support.service import (
    SupportService,
    should_send_admin_alert,
)
from app.modules.support.sse import (
    SSE_HEADERS,
    SupportEventBroker,
    format_sse_event,
    format_sse_heartbeat,
    support_channel_name,
)
from app.shared.enums import ReviewStatus
from app.shared.ids import uuid7


def _make_user(
    *,
    user_id: uuid.UUID | None = None,
    permissions: frozenset[str] = frozenset(),
    is_staff: bool = False,
    is_super_admin: bool = False,
) -> CurrentUser:
    return CurrentUser(
        id=user_id or uuid7(),
        email="user@iona.bd",
        full_name="Ayesha Rahman",
        phone="01712345678",
        roles=frozenset({"staff"}) if is_staff else frozenset(),
        permissions=permissions,
        is_staff=is_staff,
        is_super_admin=is_super_admin,
        perm_ver=1,
    )


def _make_review(
    *,
    product_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    status: str = ReviewStatus.PENDING.value,
    rating: int = 5,
    helpful_count: int = 0,
) -> ProductReview:
    now = datetime.now(UTC)
    return ProductReview(
        id=uuid7(),
        product_id=product_id or uuid7(),
        user_id=user_id or uuid7(),
        rating=rating,
        title="খুবই সুন্দর",
        comment="ফেব্রিকের মান দারুণ হয়েছে।",
        images=["https://res.cloudinary.com/demo-cloud/image/upload/r1.jpg"],
        is_verified_purchase=True,
        status=status,
        helpful_count=helpful_count,
        created_at=now,
        updated_at=now,
    )


def _make_thread(
    *,
    user_id: uuid.UUID | None = None,
    guest_token_hash: str | None = None,
    status: str = SupportThreadStatus.OPEN.value,
    admin_alert_sent_at: datetime | None = None,
    customer_email: str | None = "buyer@example.com",
) -> SupportThread:
    now = datetime.now(UTC)
    return SupportThread(
        id=uuid7(),
        user_id=user_id,
        guest_token_hash=guest_token_hash,
        customer_name="Nusrat Jahan",
        customer_email=customer_email,
        customer_phone="01812345678",
        subject="ডেলিভারি আপডেট",
        order_number="IONA-261223-AB12",
        status=status,
        admin_alert_sent_at=admin_alert_sent_at,
        last_message_at=now,
        unread_by_admin=1,
        unread_by_customer=0,
        created_at=now,
        updated_at=now,
    )


# ---------------------------------------------------------------------------
# Reviews tests
# ---------------------------------------------------------------------------


def test_compute_rating_stats() -> None:
    assert compute_rating_stats({}) == (0.0, 0)
    assert compute_rating_stats({1: 0, 2: 0, 3: 0, 4: 0, 5: 0}) == (0.0, 0)
    avg, count = compute_rating_stats({5: 3, 4: 1, 3: 1})
    assert count == 5
    assert avg == 4.4


def test_review_schema_validates_images_and_rating() -> None:
    valid = ProductReviewCreate(
        rating=5,
        title="Great",
        comment="Lovely borka!",
        images=["https://example.com/1.jpg", "https://example.com/2.jpg"],
    )
    assert len(valid.images) == 2

    # More than 3 images rejected
    with pytest.raises(ValidationError):
        ProductReviewCreate(
            rating=5,
            comment="Too many",
            images=[f"https://example.com/{i}.jpg" for i in range(4)],
        )

    # Unsafe scheme rejected
    with pytest.raises(ValidationError):
        ProductReviewCreate(
            rating=4,
            comment="Bad link",
            images=["javascript:alert(1)"],
        )

    # Rating out of 1..5 rejected
    with pytest.raises(ValidationError):
        ProductReviewCreate(rating=6, comment="Invalid rating")


async def test_review_create_approval_and_auto_approve_flows() -> None:
    product_id = uuid7()
    user_id = uuid7()
    order_id = uuid7()
    order_item_id = uuid7()

    repo = MagicMock()
    repo.get_active_product_id_by_slug = AsyncMock(return_value=product_id)
    repo.find_verified_order_item = AsyncMock(return_value=(order_id, order_item_id))
    repo.has_existing_unlinked_review = AsyncMock(return_value=False)
    repo.create = AsyncMock(side_effect=lambda _s, r: r)
    repo.get_rating_breakdown = AsyncMock(return_value={5: 2, 4: 1})

    catalog_svc = MagicMock()
    catalog_svc.update_product_rating_stats = AsyncMock()

    session = MagicMock()
    session.commit = AsyncMock()

    # Case 1: require_approval = True -> pending + admin notification, no rating sync
    with patch(
        "app.modules.reviews.service.create_admin_notification", new_callable=AsyncMock
    ) as mock_notify:
        service = ReviewService(
            repository=repo,
            catalog_service=catalog_svc,
            setting_getter=AsyncMock(return_value=True),
        )
        created = await service.create_review(
            session,
            slug="dubai-borka",
            user_id=user_id,
            payload=ProductReviewCreate(rating=5, comment="দারুণ কোয়ালিটি"),
        )
        assert created.status == ReviewStatus.PENDING.value
        assert created.is_verified_purchase is True
        assert created.order_item_id == order_item_id
        mock_notify.assert_awaited_once()
        catalog_svc.update_product_rating_stats.assert_not_awaited()

    # Case 2: require_approval = False -> approved immediately + rating sync
    service_auto = ReviewService(
        repository=repo,
        catalog_service=catalog_svc,
        setting_getter=AsyncMock(return_value=False),
    )
    created_auto = await service_auto.create_review(
        session,
        slug="dubai-borka",
        user_id=user_id,
        payload=ProductReviewCreate(rating=5, comment="অসাধারণ"),
    )
    assert created_auto.status == ReviewStatus.APPROVED.value
    catalog_svc.update_product_rating_stats.assert_awaited_once_with(
        session, product_id, 4.67, 3
    )

    # Case 3: duplicate unlinked review rejected
    repo.find_verified_order_item = AsyncMock(return_value=None)
    repo.has_existing_unlinked_review = AsyncMock(return_value=True)
    with pytest.raises(DuplicateReviewError):
        await service_auto.create_review(
            session,
            slug="dubai-borka",
            user_id=user_id,
            payload=ProductReviewCreate(rating=4, comment="Duplicate review"),
        )


async def test_review_ownership_moderation_reply_and_helpful() -> None:
    owner_id = uuid7()
    other_id = uuid7()
    admin_id = uuid7()
    review = _make_review(user_id=owner_id, status=ReviewStatus.APPROVED.value, rating=4)

    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value=review)
    repo.delete = AsyncMock()
    repo.get_rating_breakdown = AsyncMock(return_value={5: 1, 4: 1})

    catalog_svc = MagicMock()
    catalog_svc.update_product_rating_stats = AsyncMock()

    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    service = ReviewService(
        repository=repo,
        catalog_service=catalog_svc,
        setting_getter=AsyncMock(return_value=True),
    )

    # Other user cannot update or delete
    with pytest.raises(ReviewPermissionError):
        await service.update_my_review(
            session,
            review_id=review.id,
            user_id=other_id,
            payload=ProductReviewUpdate(comment="Hacked"),
        )
    with pytest.raises(ReviewPermissionError):
        await service.delete_my_review(session, review_id=review.id, user_id=other_id)

    # Helpful vote increments approved review
    vote = await service.mark_helpful(session, review_id=review.id)
    assert vote.helpful_count == 1

    # Owner update returns review to pending when require_approval=True & syncs stats
    updated = await service.update_my_review(
        session,
        review_id=review.id,
        user_id=owner_id,
        payload=ProductReviewUpdate(rating=5),
    )
    assert updated.status == ReviewStatus.PENDING.value
    assert catalog_svc.update_product_rating_stats.await_count == 1

    # Cannot mark pending review helpful
    with pytest.raises(ReviewNotFoundError):
        await service.mark_helpful(session, review_id=review.id)

    # Admin approve & reply
    approved = await service.moderate_review(
        session, review_id=review.id, new_status=ReviewStatus.APPROVED
    )
    assert approved.status == ReviewStatus.APPROVED.value
    replied = await service.reply_to_review(
        session, review_id=review.id, admin_id=admin_id, reply="ধন্যবাদ আপনার মতামতের জন্য!"
    )
    assert replied.admin_reply == "ধন্যবাদ আপনার মতামতের জন্য!"
    assert replied.replied_by == admin_id

    # Admin delete recomputes rating stats
    await service.admin_delete_review(session, review_id=review.id)
    repo.delete.assert_awaited_once_with(session, review)


# ---------------------------------------------------------------------------
# Support tests
# ---------------------------------------------------------------------------


def test_support_schemas_normalize_bangla_phone_and_validate_attachments() -> None:
    payload = SupportThreadCreate(
        customer_name="সুমাইয়া",
        customer_phone="০১৭১২-৩৪৫৬৭৮",
        subject="সাইজ জানতে চাই",
        message="৫২ সাইজ কি আছে?",
        attachments=["https://res.cloudinary.com/demo-cloud/image/upload/size.png"],
    )
    assert payload.customer_phone == "01712345678"

    with pytest.raises(ValidationError):
        SupportMessageCreate(body="bad", attachments=["javascript:alert(1)"])

    with pytest.raises(ValidationError):
        SupportMessageCreate(
            body="too many",
            attachments=[f"https://example.com/{i}.png" for i in range(6)],
        )


def test_should_send_admin_alert_cooldown_and_reopen_rules() -> None:
    now = datetime.now(UTC)
    assert should_send_admin_alert(
        is_new_thread=True,
        previous_status=None,
        admin_alert_sent_at=now,
        cooldown_minutes=15,
        now=now,
    )
    assert should_send_admin_alert(
        is_new_thread=False,
        previous_status=SupportThreadStatus.RESOLVED.value,
        admin_alert_sent_at=now - timedelta(minutes=1),
        cooldown_minutes=15,
        now=now,
    )
    assert should_send_admin_alert(
        is_new_thread=False,
        previous_status=SupportThreadStatus.PENDING_ADMIN.value,
        admin_alert_sent_at=None,
        cooldown_minutes=15,
        now=now,
    )
    assert not should_send_admin_alert(
        is_new_thread=False,
        previous_status=SupportThreadStatus.PENDING_ADMIN.value,
        admin_alert_sent_at=now - timedelta(minutes=5),
        cooldown_minutes=15,
        now=now,
    )
    assert should_send_admin_alert(
        is_new_thread=False,
        previous_status=SupportThreadStatus.PENDING_ADMIN.value,
        admin_alert_sent_at=now - timedelta(minutes=16),
        cooldown_minutes=15,
        now=now,
    )


async def test_support_guest_creation_alert_email_and_idor_protection() -> None:
    created_threads: list[SupportThread] = []
    created_msgs: list[SupportMessage] = []

    repo = MagicMock()
    repo.create_thread = AsyncMock(
        side_effect=lambda _s, t: (created_threads.append(t) or t)
    )
    repo.create_message = AsyncMock(
        side_effect=lambda _s, m: (created_msgs.append(m) or m)
    )
    repo.get_messages_for_thread = AsyncMock(side_effect=lambda _s, _tid: list(created_msgs))
    repo.get_thread_by_id = AsyncMock(
        side_effect=lambda _s, tid: next((t for t in created_threads if t.id == tid), None)
    )

    email_dispatcher = AsyncMock(return_value=True)
    broker = SupportEventBroker()
    session = MagicMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    async def _fake_setting(_s: object, key: str, default: object = None) -> object:
        if key == "support.alert_email":
            return "support-admin@iona.bd"
        if key == "support.alert_cooldown_minutes":
            return 15
        return default

    service = SupportService(
        repository=repo,
        broker=broker,
        setting_getter=_fake_setting,
        email_dispatcher=email_dispatcher,
    )

    with patch(
        "app.modules.support.service.create_admin_notification", new_callable=AsyncMock
    ) as mock_notify:
        detail, raw_guest_cookie = await service.create_thread(
            session,
            payload=SupportThreadCreate(
                customer_name="Guest Buyer",
                customer_email="guest@example.com",
                customer_phone="01711223344",
                subject="অর্ডার সমস্যা",
                order_number="iona-261223-xy99",
                message="আমার বিকাশ ট্রানজেকশন আইডি চেক করুন।",
            ),
            current_user=None,
            existing_guest_token=None,
        )

    assert raw_guest_cookie is not None
    stored_thread = created_threads[0]
    assert stored_thread.guest_token_hash == hash_token(raw_guest_cookie)
    assert stored_thread.guest_token_hash != raw_guest_cookie  # hashed, never plaintext
    assert detail.order_number == "IONA-261223-XY99"
    mock_notify.assert_awaited_once()
    email_dispatcher.assert_awaited_once()
    call_args = email_dispatcher.await_args
    assert call_args is not None
    assert call_args.args[1] == "support-admin@iona.bd"
    assert call_args.args[2] == "support_admin_alert.html"
    assert f"/support/{stored_thread.id}" in call_args.args[4]["admin_thread_url"]

    # Wrong/missing guest cookie cannot read thread (IDOR blocked)
    with pytest.raises(SupportAccessDeniedError):
        await service.get_customer_thread(
            session, thread_id=stored_thread.id, current_user=None, guest_token=None
        )
    with pytest.raises(SupportAccessDeniedError):
        await service.get_customer_thread(
            session, thread_id=stored_thread.id, current_user=None, guest_token="wrong-token"
        )

    # Matching guest cookie succeeds
    fetched = await service.get_customer_thread(
        session, thread_id=stored_thread.id, current_user=None, guest_token=raw_guest_cookie
    )
    assert fetched.id == stored_thread.id

    # Follow-up message within cooldown does NOT send a second email alert
    email_dispatcher.reset_mock()
    await service.post_customer_message(
        session,
        thread_id=stored_thread.id,
        payload=SupportMessageCreate(body="আমি অপেক্ষা করছি।"),
        current_user=None,
        guest_token=raw_guest_cookie,
    )
    email_dispatcher.assert_not_awaited()

    # Reopening a resolved thread immediately triggers admin alert email
    stored_thread.status = SupportThreadStatus.RESOLVED.value
    await service.post_customer_message(
        session,
        thread_id=stored_thread.id,
        payload=SupportMessageCreate(body="আবার সাহায্য লাগবে।"),
        current_user=None,
        guest_token=raw_guest_cookie,
    )
    email_dispatcher.assert_awaited_once()

    # Closed thread rejects further customer messages
    stored_thread.status = SupportThreadStatus.CLOSED.value
    with pytest.raises(SupportThreadClosedError):
        await service.post_customer_message(
            session,
            thread_id=stored_thread.id,
            payload=SupportMessageCreate(body="হ্যালো?"),
            current_user=None,
            guest_token=raw_guest_cookie,
        )

    # Admin reply sends customer reply email and does not fail if email dispatcher raises
    email_dispatcher.reset_mock()
    email_dispatcher.side_effect = RuntimeError("Resend timeout")
    reply = await service.post_admin_reply(
        session,
        thread_id=stored_thread.id,
        admin_id=uuid7(),
        payload=SupportMessageCreate(body="আপনার পেমেন্ট যাচাই করা হয়েছে।"),
    )
    assert reply.sender_type == SupportSenderType.ADMIN.value
    assert stored_thread.status == SupportThreadStatus.WAITING_CUSTOMER.value
    email_dispatcher.assert_awaited_once()
    assert email_dispatcher.await_args is not None
    assert email_dispatcher.await_args.args[2] == "support_customer_reply.html"


async def test_support_sse_broker_in_memory_fallback_and_cleanup() -> None:
    broker = SupportEventBroker()
    thread_id = uuid7()
    channel = support_channel_name(thread_id)

    assert format_sse_heartbeat() == ": heartbeat\n\n"
    assert "event: message\n" in format_sse_event("message", {"body": "হ্যালো"})
    assert SSE_HEADERS["X-Accel-Buffering"] == "no"

    received: list[str] = []

    async def _consumer() -> None:
        async for frame in broker.subscribe(thread_id, heartbeat_seconds=0.05, max_events=1):
            received.append(frame)

    with patch("app.modules.support.sse.get_redis", return_value=None):
        task = asyncio.create_task(_consumer())
        await asyncio.sleep(0.02)
        await broker.publish(thread_id, "message", {"body": "টেস্ট মেসেজ"})
        await asyncio.wait_for(task, timeout=1.0)

    assert received[0].startswith("event: connected\n")
    data_line = next(ln for ln in received[1].splitlines() if ln.startswith("data: "))
    assert json.loads(data_line[6:]) == {"body": "টেস্ট মেসেজ"}
    # Subscriber cleaned up on exit
    assert channel not in broker._subscribers


# ---------------------------------------------------------------------------
# Router & RBAC enforcement tests
# ---------------------------------------------------------------------------


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(reviews_public_router, prefix="/api/v1")
    app.include_router(reviews_admin_router, prefix="/api/v1")
    app.include_router(support_customer_router, prefix="/api/v1")
    app.include_router(support_admin_router, prefix="/api/v1")

    async def _fake_session() -> object:
        yield MagicMock()

    app.dependency_overrides[get_session] = _fake_session
    return app


async def test_reviews_and_support_route_permissions() -> None:
    app = _build_test_app()
    fake_review_svc = MagicMock()
    fake_review_svc.list_product_reviews = AsyncMock(
        return_value=ProductReviewsResponse(
            items=[],
            total=0,
            page=1,
            page_size=20,
            total_pages=0,
            has_next=False,
            has_prev=False,
            rating_avg=0.0,
            rating_count=0,
            breakdown={1: 0, 2: 0, 3: 0, 4: 0, 5: 0},
        )
    )
    fake_review_svc.moderate_review = AsyncMock(
        return_value=ProductReviewRead.model_validate(
            _make_review(status=ReviewStatus.APPROVED.value)
        )
    )

    fake_support_svc = MagicMock()
    sample_thread = _make_thread(guest_token_hash=hash_token("tok123"))
    fake_support_svc.update_admin_thread = AsyncMock(return_value=sample_thread)
    fake_support_svc.post_admin_reply = AsyncMock(
        return_value=SupportMessage(
            id=uuid7(),
            thread_id=sample_thread.id,
            sender_type=SupportSenderType.ADMIN.value,
            body="Reply",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )

    app.dependency_overrides[get_public_review_service] = lambda: fake_review_svc
    app.dependency_overrides[get_admin_review_service] = lambda: fake_review_svc
    app.dependency_overrides[get_customer_support_service] = lambda: fake_support_svc
    app.dependency_overrides[get_admin_support_service] = lambda: fake_support_svc
    app.dependency_overrides[get_current_user_optional] = lambda: None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Public reviews endpoint works unauthenticated
        assert (await client.get("/api/v1/products/dubai-borka/reviews")).status_code == 200
        # Creating a review requires auth
        r = await client.post(
            "/api/v1/products/dubai-borka/reviews",
            json={"rating": 5, "comment": "Nice!"},
        )
        assert r.status_code == 401

        # Staff with only review:read cannot approve
        app.dependency_overrides[get_current_user] = lambda: _make_user(
            is_staff=True, permissions=frozenset({"review:read", "support:read"})
        )
        assert (
            await client.post(f"/api/v1/admin/reviews/{uuid.uuid4()}/approve")
        ).status_code == 403
        # Cannot reply or close support thread with only support:read
        assert (
            await client.post(
                f"/api/v1/admin/support/threads/{sample_thread.id}/messages",
                json={"body": "Hi"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/admin/support/threads/{sample_thread.id}",
                json={"status": "resolved"},
            )
        ).status_code == 403
        assert (
            await client.patch(
                f"/api/v1/admin/support/threads/{sample_thread.id}",
                json={"assigned_to": str(uuid.uuid4())},
            )
        ).status_code == 403

        # Grant required permissions
        app.dependency_overrides[get_current_user] = lambda: _make_user(
            is_staff=True,
            permissions=frozenset(
                {"review:moderate", "support:read", "support:reply", "support:close"}
            ),
        )
        assert (
            await client.post(f"/api/v1/admin/reviews/{uuid.uuid4()}/approve")
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/admin/support/threads/{sample_thread.id}/messages",
                json={"body": "Hi there"},
            )
        ).status_code == 201
        assert (
            await client.patch(
                f"/api/v1/admin/support/threads/{sample_thread.id}",
                json={"status": "resolved"},
            )
        ).status_code == 200

        # Guest cookie constant sanity
        assert SUPPORT_COOKIE_NAME == "iona_support"
