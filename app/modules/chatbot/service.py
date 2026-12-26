"""Chatbot orchestration service: 8-layer safety pipeline + SSE streaming."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import sqlalchemy as sa
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.permissions import CurrentUser
from app.core.security import hash_token
from app.modules.chatbot.admin.prompts import build_admin_turn_prompt
from app.modules.chatbot.admin.tools import AdminToolContext, dispatch_admin_tool
from app.modules.chatbot.customer.prompts import build_customer_turn_prompt
from app.modules.chatbot.customer.tools import CustomerToolContext, dispatch_customer_tool
from app.modules.chatbot.enums import BotType, ChatRole, ConversationStatus, KnowledgeSourceType
from app.modules.chatbot.exceptions import (
    ChatDisabledError,
    ChatMessageNotFoundError,
    ConversationNotFoundError,
    KnowledgeDocumentNotFoundError,
)
from app.modules.chatbot.guardrails.input_guard import (
    check_and_add_daily_tokens,
    check_chat_rate_limit,
    sanitize_and_validate_input,
)
from app.modules.chatbot.guardrails.jailbreak import detect_jailbreak
from app.modules.chatbot.guardrails.manipulation import detect_manipulation
from app.modules.chatbot.guardrails.output_guard import verify_grounded_response
from app.modules.chatbot.llm import GeminiLLMClient
from app.modules.chatbot.models import ChatConversation, ChatMessage, KnowledgeDocument
from app.modules.chatbot.rag.indexer import index_knowledge_document, reindex_all
from app.modules.chatbot.rag.retriever import HybridRetriever
from app.modules.chatbot.repository import ChatbotRepository
from app.modules.chatbot.rules import JAILBREAK_REFUSAL_BN, NO_DATA_FALLBACK_BN
from app.modules.chatbot.schemas import (
    ChatFeedbackRequest,
    ChatLogRead,
    ChatMessageRead,
    ConversationDetailRead,
    ConversationRead,
    KnowledgeDocumentCreateRequest,
    KnowledgeDocumentRead,
    KnowledgeDocumentUpdateRequest,
    ReindexResponse,
)
from app.modules.chatbot.sse import sse_cards, sse_done, sse_error, sse_meta, sse_status, sse_token
from app.modules.settings.service import get_setting
from app.shared.base_model import utc_now
from app.shared.pagination import Page

CHAT_COOKIE_NAME = "iona_chat"

logger = get_logger(__name__)
_repo = ChatbotRepository()


def verify_conversation_ownership(
    conversation: ChatConversation,
    *,
    user_id: uuid.UUID | None,
    guest_token: str | None,
) -> bool:
    """Strict IDOR protection: user_id OR SHA-256 hashed guest cookie must match."""
    if user_id is not None and conversation.user_id == user_id:
        return True
    if guest_token and conversation.guest_token_hash:
        return conversation.guest_token_hash == hash_token(guest_token)
    return False


async def create_conversation(
    session: AsyncSession,
    *,
    bot: BotType,
    user_id: uuid.UUID | None = None,
    guest_token_hash: str | None = None,
    title: str | None = None,
) -> ConversationRead:
    if bot == BotType.CUSTOMER:
        enabled = await get_setting(session, "chatbot.customer.enabled", True)
        if not enabled:
            raise ChatDisabledError()

    conv = ChatConversation(
        bot=bot.value,
        user_id=user_id,
        guest_token_hash=guest_token_hash,
        title=(title.strip() if title and title.strip() else "নতুন কথোপকথন"),
        status=ConversationStatus.ACTIVE.value,
        last_message_at=utc_now(),
    )
    saved = await _repo.create_conversation(session, conv)
    await session.commit()
    return ConversationRead.model_validate(saved)


async def get_conversation_detail(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    *,
    bot: BotType,
    user_id: uuid.UUID | None = None,
    guest_token: str | None = None,
    bypass_ownership: bool = False,
) -> ConversationDetailRead:
    conv = await _repo.get_conversation(session, conversation_id)
    if conv is None or conv.bot != bot.value:
        raise ConversationNotFoundError()
    if not bypass_ownership and not verify_conversation_ownership(
        conv, user_id=user_id, guest_token=guest_token
    ):
        raise ConversationNotFoundError()

    msgs = await _repo.list_messages(session, conv.id)
    base = ConversationRead.model_validate(conv)
    return ConversationDetailRead(
        **base.model_dump(),
        messages=[ChatMessageRead.model_validate(m) for m in msgs],
    )


async def list_my_conversations(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[ConversationRead]:
    offset = (page - 1) * page_size
    rows, total = await _repo.list_user_conversations(
        session,
        user_id,
        bot=BotType.CUSTOMER.value,
        offset=offset,
        limit=page_size,
    )
    items = [ConversationRead.model_validate(r) for r in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def submit_message_feedback(
    session: AsyncSession,
    message_id: uuid.UUID,
    payload: ChatFeedbackRequest,
    *,
    user_id: uuid.UUID | None = None,
    guest_token: str | None = None,
) -> ChatMessageRead:
    msg = await _repo.get_message(session, message_id)
    if msg is None:
        raise ChatMessageNotFoundError()
    conv = await _repo.get_conversation(session, msg.conversation_id)
    if conv is None or not verify_conversation_ownership(
        conv, user_id=user_id, guest_token=guest_token
    ):
        raise ChatMessageNotFoundError()

    msg.feedback = payload.feedback.value
    session.add(msg)
    await session.commit()
    return ChatMessageRead.model_validate(msg)


async def stream_customer_reply(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    raw_message: str,
    user_id: uuid.UUID | None = None,
    guest_token: str | None = None,
    request: Request | None = None,
    llm_client: GeminiLLMClient | None = None,
    retriever: HybridRetriever | None = None,
) -> AsyncIterator[str]:
    """Run 8-layer safety pipeline & stream SSE events for a customer turn."""
    started = time.perf_counter()
    enabled = await get_setting(session, "chatbot.customer.enabled", True)
    if not enabled:
        yield sse_error(code="CHATBOT_DISABLED", message=ChatDisabledError.default_message)
        return

    conv = await _repo.get_conversation(session, conversation_id)
    if conv is None or conv.bot != BotType.CUSTOMER.value or not verify_conversation_ownership(
        conv, user_id=user_id, guest_token=guest_token
    ):
        yield sse_error(
            code="CHAT_CONVERSATION_NOT_FOUND",
            message=ConversationNotFoundError.default_message,
        )
        return

    actor_key = f"user:{user_id}" if user_id else f"guest:{conv.guest_token_hash or conv.id}"
    try:
        await check_chat_rate_limit(actor_key)
        daily_limit = int(await get_setting(session, "chatbot.daily_token_limit", 100_000))
        await check_and_add_daily_tokens(daily_limit=daily_limit)
        input_check = sanitize_and_validate_input(raw_message)
    except Exception as exc:
        code = getattr(exc, "code", "CHAT_INPUT_INVALID")
        msg = getattr(exc, "message", str(exc))
        yield sse_error(code=str(code), message=str(msg))
        return

    flags: list[str] = list(input_check.flags)
    jailbreak_check = detect_jailbreak(input_check.cleaned_text)
    manip_check = detect_manipulation(input_check.cleaned_text)
    flags.extend(jailbreak_check.flags)
    flags.extend(manip_check.flags)

    user_msg = await _repo.create_message(
        session,
        ChatMessage(
            conversation_id=conv.id,
            role=ChatRole.USER.value,
            content=input_check.cleaned_text,
            guardrail_flags=flags,
        ),
    )
    conv.last_message_at = utc_now()
    if flags:
        conv.flagged_count += 1
        conv.status = ConversationStatus.FLAGGED.value
    session.add(conv)
    await session.commit()

    yield sse_meta(conversation_id=str(conv.id), message_id=str(user_msg.id))

    if jailbreak_check.blocked:
        latency = int((time.perf_counter() - started) * 1000)
        await _repo.create_message(
            session,
            ChatMessage(
                conversation_id=conv.id,
                role=ChatRole.ASSISTANT.value,
                content=JAILBREAK_REFUSAL_BN,
                guardrail_flags=list(jailbreak_check.flags),
                latency_ms=latency,
            ),
        )
        await session.commit()
        yield sse_token(JAILBREAK_REFUSAL_BN)
        yield sse_done(tokens_in=0, tokens_out=0, latency_ms=latency)
        return

    # Hybrid RAG retrieval
    yield sse_status("searching_knowledge")
    active_retriever = retriever or HybridRetriever()
    chunks = await active_retriever.retrieve(session, input_check.cleaned_text, top_k=5)

    # Deterministic read-only tool dispatch covering all core customer intents
    ctx = CustomerToolContext(session=session, user_id=user_id)
    tool_obs: list[dict[str, object]] = []
    lower_msg = input_check.cleaned_text.lower()

    if any(
        kw in lower_msg
        for kw in (
            "delivery",
            "shipping",
            "charge",
            "courier",
            "ডেলিভারি",
            "কুরিয়ার",
            "শিপিং",
            "ভাড়া",
            "খরচ",
        )
    ):
        yield sse_status("checking_delivery")
        district = "all"
        for candidate in ("dhaka", "mymensingh", "sylhet", "chattogram", "rajshahi", "khulna"):
            if candidate in lower_msg:
                district = candidate
                break
        if "sadar" in lower_msg or "সদর" in lower_msg:
            district = "netrokona sadar"
        tool_obs.append(
            await dispatch_customer_tool(ctx, "get_delivery_charge", {"district": district})
        )

    if any(kw in lower_msg for kw in ("bkash", "বিকাশ", "payment", "পেমেন্ট", "cod")):
        yield sse_status("checking_payment")
        tool_obs.append(await dispatch_customer_tool(ctx, "get_payment_instructions"))

    order_match = re.search(r"\bIONA-\d{6}-[A-Z0-9]{4}\b", input_check.cleaned_text.upper())
    if order_match:
        yield sse_status("tracking_order")
        tool_obs.append(
            await dispatch_customer_tool(
                ctx, "track_order", {"order_number": order_match.group(0)}
            )
        )
    elif user_id and any(
        kw in lower_msg for kw in ("my order", "my orders", "আমার অর্ডার", "order status")
    ):
        yield sse_status("checking_orders")
        tool_obs.append(await dispatch_customer_tool(ctx, "get_my_orders"))

    if any(kw in lower_msg for kw in ("coupon", "promo", "কুপন", "ডিসকাউন্ট")):
        code_match = re.search(r"\b([A-Z0-9]{4,20})\b", input_check.cleaned_text)
        if code_match:
            yield sse_status("checking_coupon")
            tool_obs.append(
                await dispatch_customer_tool(
                    ctx, "validate_coupon", {"code": code_match.group(1)}
                )
            )

    if any(
        kw in lower_msg
        for kw in (
            "borka",
            "বোরকা",
            "abaya",
            "আবায়া",
            "churi",
            "চুড়ি",
            "bangle",
            "craft",
            "ক্রাফট",
            "product",
            "পণ্য",
            "price",
            "দাম",
            "stock",
            "স্টক",
        )
    ):
        yield sse_status("searching_products")
        tool_obs.append(
            await dispatch_customer_tool(
                ctx,
                "search_products",
                {"query": input_check.cleaned_text[:80], "limit": 4},
            )
        )

    # Hydrate grounded clickable product cards from retrieved RAG product chunks
    existing_prod_ids = {p.get("product_id") for p in ctx.cards_products if p.get("product_id")}
    rag_prod_ids: list[uuid.UUID] = []
    for c in chunks:
        if (
            c.source_type == KnowledgeSourceType.PRODUCT.value
            and str(c.source_id) not in existing_prod_ids
            and c.source_id not in rag_prod_ids
        ):
            rag_prod_ids.append(c.source_id)
    if rag_prod_ids and len(ctx.cards_products) < 6:
        from app.modules.chatbot.customer.tools import _products_tbl
        from app.shared.money import format_bdt

        prod_stmt = sa.select(
            _products_tbl.c.id,
            _products_tbl.c.name,
            _products_tbl.c.name_bn,
            _products_tbl.c.slug,
            _products_tbl.c.base_price,
            _products_tbl.c.rating_avg,
        ).where(
            _products_tbl.c.id.in_(rag_prod_ids),
            _products_tbl.c.deleted_at.is_(None),
            _products_tbl.c.status == "active",
        )
        prod_rows = {
            row["id"]: row for row in (await session.execute(prod_stmt)).mappings().all()
        }
        for pid in rag_prod_ids:
            if len(ctx.cards_products) >= 6:
                break
            row = prod_rows.get(pid)
            if row is None:
                continue
            price_poisha = int(row["base_price"])
            ctx.allowed_taka_amounts.add(price_poisha // 100)
            ctx.cards_products.append(
                {
                    "product_id": str(row["id"]),
                    "name": row["name"],
                    "name_bn": row["name_bn"],
                    "slug": row["slug"],
                    "price": price_poisha,
                    "price_display": format_bdt(price_poisha),
                    "rating_avg": float(row["rating_avg"] or 0.0),
                }
            )

    system_prompt, prompt_contents = build_customer_turn_prompt(
        user_message=input_check.cleaned_text,
        retrieved_chunks=chunks,
        tool_observations=tool_obs,
    )

    fallback = NO_DATA_FALLBACK_BN
    if chunks:
        fallback = chunks[0].content[:400]
    elif ctx.cards_products:
        names = ", ".join(p["name_bn"] for p in ctx.cards_products[:3])
        fallback = f"আপনার পছন্দের সাথে মিলে যাওয়া কিছু পণ্য পেয়েছি: {names}।"

    client = llm_client or GeminiLLMClient()
    collected_text: list[str] = []
    tokens_in = 0
    tokens_out = 0

    try:
        async for chunk in client.stream_generate(
            system_prompt=system_prompt,
            prompt_contents=prompt_contents,
            fallback_text=fallback,
        ):
            if request is not None and await request.is_disconnected():
                return
            if chunk.text:
                collected_text.append(chunk.text)
            tokens_in += chunk.tokens_in
            tokens_out += chunk.tokens_out
    except Exception as exc:
        logger.exception(
            "chatbot_customer_llm_stream_failed",
            conversation_id=str(conv.id),
            error=str(exc),
        )
        yield sse_error(
            code="LLM_STREAM_ERROR",
            message=(
                "দুঃখিত, এই মুহূর্তে উত্তর তৈরি করা যাচ্ছে না। অনুগ্রহ করে একটু পর আবার চেষ্টা করুন "
                "অথবা সাপোর্ট টিমের সাথে যোগাযোগ করুন।"
            ),
        )
        return

    raw_reply = "".join(collected_text).strip() or NO_DATA_FALLBACK_BN
    grounding = verify_grounded_response(
        raw_reply,
        allowed_bkash_numbers=ctx.allowed_bkash_numbers,
        allowed_taka_amounts=ctx.allowed_taka_amounts if tool_obs else None,
        allowed_phones=ctx.allowed_phones,
    )

    out_flags = list(grounding.flags)
    latency = int((time.perf_counter() - started) * 1000)
    cards_payload: dict[str, Any] = {"products": ctx.cards_products}
    if ctx.tracked_order:
        cards_payload["order"] = ctx.tracked_order
    if ctx.action:
        cards_payload["action"] = ctx.action

    await _repo.create_message(
        session,
        ChatMessage(
            conversation_id=conv.id,
            role=ChatRole.ASSISTANT.value,
            content=grounding.text,
            structured_payload=cards_payload if any(cards_payload.values()) else None,
            guardrail_flags=out_flags,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency,
        ),
    )
    conv.last_message_at = utc_now()
    if grounding.blocked:
        conv.flagged_count += 1
        conv.status = ConversationStatus.FLAGGED.value
    session.add(conv)
    await session.commit()
    await check_and_add_daily_tokens(
        daily_limit=daily_limit,
        tokens_used=tokens_in + tokens_out,
    )

    yield sse_token(grounding.text)
    if any(cards_payload.values()):
        yield sse_cards(cards_payload)
    yield sse_done(tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency)


def _status_for_admin_tool(tool_name: str) -> str:
    if tool_name in ("update_order_status", "add_order_note", "log_order_contact"):
        return "updating_order"
    if tool_name == "list_orders":
        return "checking_orders"
    if tool_name == "update_shipment_status":
        return "updating_shipment"
    if tool_name in ("pending_bkash_verifications",):
        return "checking_payments"
    if tool_name in ("low_stock_items", "update_variant_stock"):
        return "checking_inventory"
    if tool_name in ("profit_summary",):
        return "checking_profit"
    if tool_name in ("sales_summary",):
        return "checking_sales"
    if tool_name in ("top_products",):
        return "checking_reports"
    if tool_name in ("open_support_threads", "reply_support_thread", "update_support_status"):
        return "handling_support"
    if tool_name == "customer_lookup":
        return "looking_up_customer"
    if tool_name in (
        "list_categories",
        "create_category",
        "update_category",
        "list_products",
        "update_product",
        "delete_product",
    ):
        return "managing_catalog"
    if tool_name in ("list_coupons", "create_coupon", "toggle_coupon", "delete_coupon"):
        return "managing_coupons"
    if tool_name in ("list_pending_reviews", "moderate_review"):
        return "moderating_reviews"
    return "working"


def _plan_admin_actions_sync(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    prompt_contents: str,
) -> list[tuple[str, dict[str, Any]]]:
    """Call Gemini in JSON mode to plan admin tool calls."""
    import json

    from google import genai
    from google.genai import types

    genai_client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=0.0,
        response_mime_type="application/json",
    )
    resp = genai_client.models.generate_content(
        model=model,
        contents=prompt_contents,
        config=config,
    )
    raw = (getattr(resp, "text", None) or "").strip()
    if not raw:
        return []
    parsed = json.loads(raw)
    actions = parsed.get("actions") if isinstance(parsed, dict) else None
    if not isinstance(actions, list):
        return []
    result: list[tuple[str, dict[str, Any]]] = []
    for item in actions[:4]:
        if not isinstance(item, dict):
            continue
        name = item.get("tool")
        args = item.get("args") or {}
        if isinstance(name, str) and name.strip() and isinstance(args, dict):
            result.append((name.strip(), args))
    return result


async def stream_admin_reply(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: CurrentUser,
    raw_message: str,
    request: Request | None = None,
    llm_client: GeminiLLMClient | None = None,
) -> AsyncIterator[str]:
    """Run RBAC-enforced admin copilot turn and stream SSE events."""
    import asyncio

    from app.modules.chatbot.admin.prompts import build_admin_planner_prompt
    from app.modules.chatbot.admin.tools import describe_admin_tools_for_planner

    started = time.perf_counter()
    conv = await _repo.get_conversation(session, conversation_id)
    if conv is None or conv.bot != BotType.ADMIN.value:
        yield sse_error(
            code="CHAT_CONVERSATION_NOT_FOUND",
            message=ConversationNotFoundError.default_message,
        )
        return

    try:
        input_check = sanitize_and_validate_input(raw_message)
    except Exception as exc:
        code = getattr(exc, "code", "CHAT_INPUT_INVALID")
        msg = getattr(exc, "message", str(exc))
        yield sse_error(code=str(code), message=str(msg))
        return

    jb = detect_jailbreak(input_check.cleaned_text)
    flags = [*input_check.flags, *jb.flags]
    user_msg = await _repo.create_message(
        session,
        ChatMessage(
            conversation_id=conv.id,
            role=ChatRole.USER.value,
            content=input_check.cleaned_text,
            guardrail_flags=flags,
        ),
    )
    conv.last_message_at = utc_now()
    if not conv.title or conv.title in ("Admin Copilot", "New Chat", "New chat"):
        conv.title = input_check.cleaned_text.strip()[:60]
    if flags:
        conv.flagged_count += 1
    session.add(conv)
    await session.commit()

    yield sse_meta(conversation_id=str(conv.id), message_id=str(user_msg.id))
    if jb.blocked:
        latency = int((time.perf_counter() - started) * 1000)
        yield sse_token(JAILBREAK_REFUSAL_BN)
        yield sse_done(tokens_in=0, tokens_out=0, latency_ms=latency)
        return

    # Load conversation history up to ~256k tokens (~900,000 chars) BEFORE planning
    # so follow-ups like "Rafiya Akter ta confirmed theke processing kore felo" resolve IDs.
    max_context_chars = 900_000
    recent_msgs = await _repo.list_messages(session, conv.id)
    selected_history: list[dict[str, str]] = []
    used_chars = 0
    for m in reversed(recent_msgs):
        if m.id == user_msg.id:
            continue
        content = m.content or ""
        if used_chars + len(content) > max_context_chars and selected_history:
            break
        selected_history.append({"role": m.role, "content": content})
        used_chars += len(content)
    history_payload = list(reversed(selected_history))

    staff_profile: dict[str, object] = {
        "id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "roles": sorted(user.roles),
        "is_super_admin": user.is_super_admin,
        "permissions": ["*"] if user.is_super_admin else sorted(user.permissions)[:40],
    }

    ctx = AdminToolContext(session=session, user=user)
    tool_obs: list[dict[str, object]] = []
    lower_msg = input_check.cleaned_text.lower()

    async def _run_admin_tool(tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            obs = await dispatch_admin_tool(ctx, tool_name, args or {})
            tool_obs.append({"tool": tool_name, "result": obs})
            return obs
        except Exception as exc:
            err_code = getattr(exc, "code", "TOOL_ERROR")
            err_msg = getattr(exc, "message", str(exc))
            obs = {
                "ok": False,
                "tool": tool_name,
                "error": err_code,
                "message": str(err_msg),
            }
            tool_obs.append({"tool": tool_name, "result": obs})
            return obs

    client = llm_client or GeminiLLMClient()
    planner_succeeded = False

    if client.is_configured:
        tool_catalog = describe_admin_tools_for_planner()
        executed_sigs: set[str] = set()
        try:
            for round_idx in range(2):
                plan_sys, plan_user = build_admin_planner_prompt(
                    staff_roles=user.roles,
                    staff_profile=staff_profile,
                    conversation_history=history_payload,
                    user_message=input_check.cleaned_text,
                    tool_catalog=tool_catalog,
                    prior_observations=tool_obs,
                )
                planned_actions = await asyncio.to_thread(
                    _plan_admin_actions_sync,
                    api_key=client._api_key,
                    model=client._model,
                    system_prompt=plan_sys,
                    prompt_contents=plan_user,
                )
                planner_succeeded = True
                if not planned_actions:
                    break

                ran_any = False
                for tool_name, args in planned_actions:
                    if ctx.calls_used >= ctx.max_calls:
                        break
                    sig = f"{tool_name}:{sorted(args.items())}"
                    if sig in executed_sigs:
                        continue
                    executed_sigs.add(sig)
                    yield sse_status(_status_for_admin_tool(tool_name))
                    obs = await _run_admin_tool(tool_name, args)
                    ran_any = True
                    # Stop immediately if a destructive tool requested confirmation
                    data = obs.get("data")
                    if isinstance(data, dict) and data.get("needs_confirmation"):
                        round_idx = 2
                        break

                if not ran_any or round_idx >= 1:
                    break
        except Exception as exc:
            logger.warning(
                "chatbot_admin_planner_failed",
                conversation_id=str(conv.id),
                error=str(exc),
            )

    # Deterministic keyword fallback when client.is_configured is False (e.g. unit tests)
    # or when the LLM planner failed before producing any plan.
    if not planner_succeeded:
        if any(
            kw in lower_msg
            for kw in (
                "bkash",
                "বিকাশ",
                "payment",
                "পেমেন্ট",
                "verify",
                "trx",
                "advance",
                "pending pay",
            )
        ):
            yield sse_status("checking_payments")
            await _run_admin_tool("pending_bkash_verifications")

        if any(kw in lower_msg for kw in ("stock", "স্টক", "inventory", "ইনভেন্টরি", "low stock")):
            yield sse_status("checking_inventory")
            await _run_admin_tool("low_stock_items")

        if any(
            kw in lower_msg
            for kw in (
                "profit",
                "lav",
                "লাভ",
                "মুনাফা",
                "margin",
                "cost",
                "কেনা দাম",
                "হিসাব",
                "hisab",
            )
        ):
            yield sse_status("checking_profit")
            await _run_admin_tool("profit_summary")

        if any(
            kw in lower_msg
            for kw in (
                "sales",
                "sale",
                "sell",
                "বিক্রি",
                "revenue",
                "profit",
                "lav",
                "লাভ",
                "income",
                "earning",
                "earn",
                "report",
                "রিপোর্ট",
                "আয়",
                "hisab",
                "হিসাব",
                "summary",
                "total",
                "taka",
                "টাকা",
            )
        ):
            yield sse_status("checking_sales")
            await _run_admin_tool("sales_summary")

        if any(kw in lower_msg for kw in ("support", "সাপোর্ট", "ticket", "টিকেট", "complaint")):
            yield sse_status("checking_support")
            await _run_admin_tool("open_support_threads")

        if any(kw in lower_msg for kw in ("order", "অর্ডার", "ajke", "today")):
            yield sse_status("checking_orders")
            await _run_admin_tool("list_orders", {"limit": 10})

        if any(
            kw in lower_msg
            for kw in ("top product", "best sell", "top sell", "popular", "জনপ্রিয়", "বেশি বিক্রি")
        ):
            yield sse_status("checking_reports")
            await _run_admin_tool("top_products", {"limit": 5})

        email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", input_check.cleaned_text)
        phone_match = re.search(r"(?:\+?88)?01[3-9]\d{8}", input_check.cleaned_text)
        if email_match or phone_match:
            yield sse_status("looking_up_customer")
            query_val = email_match.group(0) if email_match else phone_match.group(0)  # type: ignore[union-attr]
            await _run_admin_tool("customer_lookup", {"query": query_val})

    system_prompt, prompt_contents = build_admin_turn_prompt(
        staff_roles=user.roles,
        user_message=input_check.cleaned_text,
        tool_observations=tool_obs,
        staff_profile=staff_profile,
        conversation_history=history_payload,
    )
    fallback = (
        f"টুল ফলাফল: {tool_obs[0]}" if tool_obs else "আপনার প্রশ্নের জন্য কোনো তথ্য পাওয়া যায়নি।"
    )
    collected: list[str] = []
    tokens_in = 0
    tokens_out = 0

    try:
        async for chunk in client.stream_generate(
            system_prompt=system_prompt,
            prompt_contents=prompt_contents,
            fallback_text=fallback,
        ):
            if request is not None and await request.is_disconnected():
                return
            if chunk.text:
                collected.append(chunk.text)
            tokens_in += chunk.tokens_in
            tokens_out += chunk.tokens_out
    except Exception as exc:
        logger.exception(
            "chatbot_admin_llm_stream_failed",
            conversation_id=str(conv.id),
            error=str(exc),
        )
        yield sse_error(
            code="LLM_STREAM_ERROR",
            message="দুঃখিত, অ্যাডমিন অ্যাসিস্ট্যান্ট থেকে উত্তর তৈরি করা যায়নি। অনুগ্রহ করে আবার চেষ্টা করুন।",
        )
        return

    grounding = verify_grounded_response("".join(collected).strip() or fallback)
    latency = int((time.perf_counter() - started) * 1000)
    await _repo.create_message(
        session,
        ChatMessage(
            conversation_id=conv.id,
            role=ChatRole.ASSISTANT.value,
            content=grounding.text,
            guardrail_flags=[*ctx.guardrail_flags, *grounding.flags],
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency,
        ),
    )
    await session.commit()

    yield sse_token(grounding.text)
    yield sse_done(tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency)


# ---------------------------------------------------------------------------
# Admin conversation history management
# ---------------------------------------------------------------------------


async def list_admin_conversations(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    page: int = 1,
    page_size: int = 30,
) -> Page[ConversationRead]:
    rows, total = await _repo.list_user_conversations(
        session,
        user_id,
        bot=BotType.ADMIN.value,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return Page.create(
        items=[ConversationRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_admin_conversation_messages(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: CurrentUser,
) -> list[ChatMessageRead]:
    conv = await _repo.get_conversation(session, conversation_id)
    if conv is None or conv.bot != BotType.ADMIN.value:
        raise ConversationNotFoundError()
    if conv.user_id != user.id and not user.is_super_admin:
        raise ConversationNotFoundError()
    msgs = await _repo.list_messages(session, conv.id)
    return [ChatMessageRead.model_validate(m) for m in msgs]


async def delete_admin_conversation(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user: CurrentUser,
) -> None:
    conv = await _repo.get_conversation(session, conversation_id)
    if conv is None or conv.bot != BotType.ADMIN.value:
        raise ConversationNotFoundError()
    if conv.user_id != user.id and not user.is_super_admin:
        raise ConversationNotFoundError()
    await _repo.delete_conversation(session, conv)
    await session.commit()


# ---------------------------------------------------------------------------
# Knowledge Base CRUD & Logs (Admin)
# ---------------------------------------------------------------------------


async def create_knowledge_doc(
    session: AsyncSession,
    payload: KnowledgeDocumentCreateRequest,
    *,
    updated_by: uuid.UUID | None = None,
) -> KnowledgeDocumentRead:
    doc = KnowledgeDocument(
        type=payload.type.value,
        title=payload.title.strip(),
        title_bn=payload.title_bn.strip(),
        content=payload.content.strip(),
        is_active=payload.is_active,
        updated_by=updated_by,
    )
    saved = await _repo.create_knowledge_doc(session, doc)
    await index_knowledge_document(session, saved)
    await session.commit()
    await session.refresh(saved)
    return KnowledgeDocumentRead.model_validate(saved)


async def list_knowledge_docs(
    session: AsyncSession,
    *,
    doc_type: str | None = None,
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[KnowledgeDocumentRead]:
    offset = (page - 1) * page_size
    rows, total = await _repo.list_knowledge_docs(
        session, doc_type=doc_type, is_active=is_active, offset=offset, limit=page_size
    )
    return Page.create(
        items=[KnowledgeDocumentRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def update_knowledge_doc(
    session: AsyncSession,
    doc_id: uuid.UUID,
    payload: KnowledgeDocumentUpdateRequest,
    *,
    updated_by: uuid.UUID | None = None,
) -> KnowledgeDocumentRead:
    doc = await _repo.get_knowledge_doc(session, doc_id)
    if doc is None:
        raise KnowledgeDocumentNotFoundError()
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        if k == "type" and v is not None:
            doc.type = v.value if hasattr(v, "value") else v
        elif isinstance(v, str):
            setattr(doc, k, v.strip())
        else:
            setattr(doc, k, v)
    doc.updated_by = updated_by
    session.add(doc)
    await session.flush()
    await index_knowledge_document(session, doc)
    await session.commit()
    await session.refresh(doc)
    return KnowledgeDocumentRead.model_validate(doc)


async def delete_knowledge_doc(session: AsyncSession, doc_id: uuid.UUID) -> None:
    doc = await _repo.get_knowledge_doc(session, doc_id)
    if doc is None:
        raise KnowledgeDocumentNotFoundError()
    doc.is_active = False
    await index_knowledge_document(session, doc)
    await _repo.delete_knowledge_doc(session, doc)
    await session.commit()


async def trigger_reindex(session: AsyncSession) -> ReindexResponse:
    docs_count, prods_count, chunks_count = await reindex_all(session)
    return ReindexResponse(
        documents_indexed=docs_count,
        products_indexed=prods_count,
        chunks_created=chunks_count,
    )


async def list_chat_logs(
    session: AsyncSession,
    *,
    flagged_only: bool = False,
    page: int = 1,
    page_size: int = 30,
) -> Page[ChatLogRead]:
    offset = (page - 1) * page_size
    rows, total = await _repo.list_logs(
        session, flagged_only=flagged_only, offset=offset, limit=page_size
    )
    return Page.create(
        items=[ChatLogRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
