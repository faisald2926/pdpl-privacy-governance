"""Conversations, the question/answer turn, retention, suggestions and the dashboard."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings, get_settings
from app.core.contracts.catalog import CATALOG_QUERY, CatalogExploreQuery
from app.core.contracts.common import DashboardSummary, Kpi
from app.core.contracts.risk import RISK_QUERY, RiskExploreQuery
from app.core.db import Database, rowcount, utcnow
from app.core.errors import ApiError
from app.core.events import EventEnvelope
from app.core.i18n import l10n
from app.core.logging import exception_fields
from app.core.registry import ModuleRegistry
from app.core.security.principal import CurrentUser
from app.modules.assistant import runtime
from app.modules.assistant.agent import Answer, Emit, answer, fallback
from app.modules.assistant.masking import mask_text
from app.modules.assistant.models import Conversation, Feedback, Message
from app.modules.assistant.permissions import DISCOVERY_READ, RISK_READ
from app.modules.assistant.schemas import (
    ChatIn,
    ConversationDetail,
    ConversationOut,
    MessageOut,
    StepOut,
)
from app.modules.assistant.text import Lang, detect_lang, shorten
from app.modules.assistant.tools import PageContext, ToolContext
from app.modules.assistant.tools.base import Unavailable
from app.modules.assistant.tools.resolve import column_label, table_label
from app.modules.assistant.tools.risk import activity_name

log = structlog.get_logger(__name__)

MODULE = "assistant"


# ---------------------------------------------------------------- tool context
def tool_context(
    session: Session,
    registry: ModuleRegistry,
    user: CurrentUser,
    *,
    lang: Lang,
    page: PageContext | None = None,
) -> ToolContext:
    """The tools' view of the platform for this user: capabilities, permissions, roles."""
    catalog: CatalogExploreQuery | None = None
    catalog_unavailable: Unavailable | None = None
    if not user.has(DISCOVERY_READ):
        catalog_unavailable = "no_permission"
    else:
        provider = registry.capability(CATALOG_QUERY, session)
        if provider is None:
            catalog_unavailable = "module_off"
        elif isinstance(provider, CatalogExploreQuery):
            catalog = provider
        else:
            catalog_unavailable = "explore_missing"
    risk: RiskExploreQuery | None = None
    risk_unavailable: Unavailable | None = None
    if not user.has(RISK_READ):
        risk_unavailable = "no_permission"
    else:
        provider = registry.capability(RISK_QUERY, session)
        if provider is None:
            risk_unavailable = "module_off"
        elif isinstance(provider, RiskExploreQuery):
            risk = provider
        else:
            risk_unavailable = "explore_missing"
    return ToolContext(
        user=user,
        lang=lang,
        catalog=catalog,
        catalog_unavailable=catalog_unavailable,
        risk=risk,
        risk_unavailable=risk_unavailable,
        page=page,
    )


# ---------------------------------------------------------------- conversations
def _cutoff(session: Session, settings: Settings) -> datetime:
    return utcnow() - timedelta(days=runtime.retention_days(session, settings))


def own_conversation(
    session: Session, settings: Settings, user: CurrentUser, conversation_id: uuid.UUID
) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if (
        conversation is None
        or conversation.user_id != user.id
        or conversation.last_message_at < _cutoff(session, settings)
    ):
        raise ApiError(404, "not_found", {"entity": "conversation"})
    return conversation


def conversation_out(conversation: Conversation, retention: int) -> ConversationOut:
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        locale=conversation.locale,
        created_at=conversation.created_at,
        last_message_at=conversation.last_message_at,
        message_count=conversation.message_count,
        expires_at=conversation.last_message_at + timedelta(days=retention),
    )


def message_out(message: Message) -> MessageOut:
    return MessageOut(
        id=message.id,
        role="assistant" if message.role == "assistant" else "user",
        content=message.content,
        created_at=message.created_at,
        engine="ai" if message.engine == "ai" else "fallback" if message.engine else None,
        model=message.model,
        fallback_reason=message.fallback_reason,
        citations=list(message.citations or []),
        steps=[StepOut.model_validate(s) for s in (message.steps or [])],
        flags=list(message.flags or []),
        latency_ms=message.latency_ms,
        rating="up" if message.rating == "up" else "down" if message.rating == "down" else None,
    )


def list_conversations(
    session: Session, settings: Settings, user: CurrentUser, *, limit: int = 50
) -> list[ConversationOut]:
    retention = runtime.retention_days(session, settings)
    rows = session.scalars(
        select(Conversation)
        .where(
            Conversation.user_id == user.id,
            Conversation.last_message_at >= utcnow() - timedelta(days=retention),
        )
        .order_by(Conversation.last_message_at.desc())
        .limit(limit)
    )
    return [conversation_out(c, retention) for c in rows]


def conversation_detail(
    session: Session, settings: Settings, user: CurrentUser, conversation_id: uuid.UUID
) -> ConversationDetail:
    conversation = own_conversation(session, settings, user, conversation_id)
    retention = runtime.retention_days(session, settings)
    messages = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at, Message.role.desc())
    )
    base = conversation_out(conversation, retention)
    return ConversationDetail(**base.model_dump(), messages=[message_out(m) for m in messages])


def _scrub_feedback(session: Session, conversation_ids: list[uuid.UUID]) -> None:
    """Feedback outlives a deleted conversation only as a rating: no comment, no user."""
    if not conversation_ids:
        return
    message_ids = select(Message.id).where(Message.conversation_id.in_(conversation_ids))
    session.execute(
        update(Feedback)
        .where(Feedback.message_id.in_(message_ids))
        .values(comment=None, user_id=None)
    )


def delete_conversation(
    session: Session, settings: Settings, user: CurrentUser, conversation_id: uuid.UUID
) -> None:
    conversation = own_conversation(session, settings, user, conversation_id)
    _scrub_feedback(session, [conversation.id])
    count = conversation.message_count
    session.delete(conversation)
    session.flush()
    audit.record(
        session,
        actor=user,
        action="assistant.conversation.deleted",
        entity_type="assistant_conversation",
        entity_id=conversation_id,
        summary={"messages": count},
        module=MODULE,
    )


def delete_history(session: Session, user: CurrentUser) -> int:
    ids = list(session.scalars(select(Conversation.id).where(Conversation.user_id == user.id)))
    _scrub_feedback(session, ids)
    result = session.execute(delete(Conversation).where(Conversation.user_id == user.id))
    deleted = rowcount(result)
    audit.record(
        session,
        actor=user,
        action="assistant.history.deleted",
        entity_type="assistant_history",
        entity_id=user.id,
        summary={"conversations": deleted},
        module=MODULE,
    )
    return deleted


def record_feedback(
    session: Session,
    settings: Settings,
    user: CurrentUser,
    message_id: uuid.UUID,
    *,
    rating: str,
    comment: str | None,
) -> MessageOut:
    message = session.get(Message, message_id)
    if message is None or message.role != "assistant":
        raise ApiError(404, "not_found", {"entity": "message"})
    own_conversation(session, settings, user, message.conversation_id)
    masked_comment = shorten(mask_text(comment).text, 500) if comment else None
    message.rating = rating
    session.add(
        Feedback(
            message_id=message.id,
            user_id=user.id,
            rating=rating,
            comment=masked_comment,
            engine=message.engine,
            model=message.model,
            tools=[str(s.get("tool")) for s in (message.steps or [])],
        )
    )
    session.flush()
    audit.record(
        session,
        actor=user,
        action="assistant.feedback.recorded",
        entity_type="assistant_message",
        entity_id=message.id,
        summary={"rating": rating, "comment": masked_comment is not None, "engine": message.engine},
        module=MODULE,
    )
    return message_out(message)


# ---------------------------------------------------------------- one turn
@dataclass(frozen=True)
class TurnSetup:
    conversation_id: uuid.UUID
    user_message_id: uuid.UUID
    question: str  # masked
    masked_kinds: list[str]
    lang: Lang
    history: list[dict[str, str]]
    new_conversation: bool
    page: PageContext | None
    mode: str


def start_turn(session: Session, settings: Settings, user: CurrentUser, body: ChatIn) -> TurnSetup:
    """Validate, mask and store the question (committed before the answer streams)."""
    masked = mask_text(body.message.strip())
    lang = detect_lang(masked.text, fallback=body.locale)
    history: list[dict[str, str]] = []
    if body.conversation_id is not None:
        conversation = own_conversation(session, settings, user, body.conversation_id)
        new = False
        previous = session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.desc(), Message.role)
            .limit(6)
        ).all()
        history = [{"role": m.role, "content": m.content} for m in reversed(previous) if m.content]
    else:
        conversation = Conversation(
            user_id=user.id, title=shorten(masked.text, 120), locale=body.locale
        )
        session.add(conversation)
        session.flush()
        new = True
    message = Message(
        conversation_id=conversation.id,
        role="user",
        content=masked.text,
        flags=[f"masked:{k}" for k in masked.kinds],
        page_context=body.page.model_dump() if body.page else None,
    )
    session.add(message)
    conversation.message_count += 1
    conversation.last_message_at = utcnow()
    session.flush()
    if new:
        audit.record(
            session,
            actor=user,
            action="assistant.conversation.started",
            entity_type="assistant_conversation",
            entity_id=conversation.id,
            summary={"locale": body.locale},
            module=MODULE,
        )
    session.commit()
    return TurnSetup(
        conversation_id=conversation.id,
        user_message_id=message.id,
        question=masked.text,
        masked_kinds=masked.kinds,
        lang=lang,
        history=history,
        new_conversation=new,
        page=body.page,
        mode=body.mode,
    )


def run_turn(
    db: Database,
    settings: Settings,
    registry: ModuleRegistry,
    user: CurrentUser,
    setup: TurnSetup,
    *,
    emit: Emit,
    cancel: threading.Event,
) -> None:
    """Answer and store the result; runs in a worker thread while the answer streams."""
    started = time.monotonic()
    with db.session() as session:
        try:
            ctx = tool_context(session, registry, user, lang=setup.lang, page=setup.page)
            if setup.mode == "fallback":
                result: Answer = fallback(ctx, setup.question, reason="user_choice", emit=emit)
            else:
                model, reason = runtime.chat_model(session, settings)
                limits = runtime.limits(session, settings)
                session.rollback()  # no transaction held open while the model thinks
                result = answer(
                    ctx,
                    setup.question,
                    history=setup.history,
                    model=model,
                    model_unavailable=reason,
                    limits=limits,
                    emit=emit,
                    cancel=cancel,
                )
            session.rollback()
            latency = round((time.monotonic() - started) * 1000)
            stored = _store_answer(session, user, setup, result, latency)
            session.commit()
            emit("done", {"message": stored.model_dump(mode="json")})
        except Exception as exc:  # noqa: BLE001 - the stream must end with an event
            session.rollback()
            log.error("assistant_turn_failed", **exception_fields(exc))
            emit("error", {"code": "assistant_failed"})


def _store_answer(
    session: Session, user: CurrentUser, setup: TurnSetup, result: Answer, latency: int
) -> MessageOut:
    message = Message(
        conversation_id=setup.conversation_id,
        role="assistant",
        content=result.content,
        engine=result.engine,
        model=result.model,
        fallback_reason=result.fallback_reason,
        citations=[c.model_dump() for c in result.citations],
        steps=result.steps,
        flags=result.flags,
        latency_ms=latency,
    )
    session.add(message)
    conversation = session.get(Conversation, setup.conversation_id)
    if conversation is not None:
        conversation.message_count += 1
        conversation.last_message_at = utcnow()
    session.flush()
    audit.record(
        session,
        actor=user,
        action="assistant.question.answered",
        entity_type="assistant_conversation",
        entity_id=setup.conversation_id,
        summary={
            "engine": result.engine,
            "model": result.model,
            "fallback_reason": result.fallback_reason,
            "tools": result.tools,
            "citations": len(result.citations),
            "masked": setup.masked_kinds,
            "flags": result.flags,
            "latency_ms": latency,
        },
        module=MODULE,
    )
    return message_out(message)


# ---------------------------------------------------------------- retention
def purge_expired(session: Session, settings: Settings) -> dict[str, int]:
    cutoff = _cutoff(session, settings)
    expired = list(
        session.scalars(select(Conversation.id).where(Conversation.last_message_at < cutoff))
    )
    _scrub_feedback(session, expired)
    conversations = 0
    if expired:
        conversations = rowcount(
            session.execute(delete(Conversation).where(Conversation.id.in_(expired)))
        )
    feedback = rowcount(session.execute(delete(Feedback).where(Feedback.created_at < cutoff)))
    return {"conversations": conversations, "feedback": feedback}


def on_retention_purge(session: Session, event: EventEnvelope) -> None:
    """`core.retention.purge`: delete expired conversations and old feedback (idempotent)."""
    settings = get_settings()
    counts = purge_expired(session, settings)
    if any(counts.values()):
        audit.record(
            session,
            actor=None,
            action="assistant.retention.purged",
            entity_type="assistant_history",
            entity_id="retention",
            summary={**counts, "days": runtime.retention_days(session, settings)},
            module=MODULE,
        )


# ---------------------------------------------------------------- suggestions
_GENERAL = {
    "en": [
        "Where do we keep national IDs?",
        "Which activities send data outside the Kingdom?",
        "What is waiting for review in the catalog?",
        "How does Athar connect to our database?",
    ],
    "ar": [
        "أين نحتفظ بأرقام الهوية الوطنية؟",
        "ما الأنشطة التي تنقل بيانات خارج المملكة؟",
        "ما التصنيفات التي تنتظر المراجعة في الفهرس؟",
        "كيف تتصل منصة أثر بقاعدة بياناتنا؟",
    ],
}


def suggestions(ctx: ToolContext, kind: str | None, item_id: str | None) -> tuple[str, list[str]]:
    lang = ctx.lang
    en = lang == "en"
    try:
        if kind in ("table", "map") and item_id and ctx.catalog is not None:
            table = next((t for t in ctx.tables() if t.id == item_id), None)
            if table is not None:
                name = table_label(table)
                return name, (
                    [
                        f"What personal data is in {name}?",
                        f"Which tables is {name} connected to?",
                        f"What can be linked from the identifiers in {name}?",
                        f"Why is the value of {name} reduced?",
                    ]
                    if en
                    else [
                        f"ما البيانات الشخصية في {name}؟",
                        f"بأي الجداول يرتبط {name}؟",
                        f"ما الذي يمكن ربطه انطلاقًا من معرّفات {name}؟",
                        f"لماذا قيمة بيانات {name} منخفضة؟",
                    ]
                )
        if kind == "column" and item_id and ctx.catalog is not None:
            column = next((c for c in ctx.all_columns() if c.id == item_id), None)
            if column is not None:
                name = column_label(column)
                return name, (
                    [
                        f"What personal data can be linked from {name}?",
                        f"Why is {name} classified this way?",
                    ]
                    if en
                    else [
                        f"ما البيانات الشخصية التي يمكن ربطها انطلاقًا من {name}؟",
                        f"لماذا صُنف {name} بهذا الشكل؟",
                    ]
                )
        if kind in ("activity", "assessment") and item_id and ctx.risk is not None:
            activity = next(
                (a for a in ctx.activities() if item_id in (a.id, a.assessment_id)), None
            )
            if activity is not None:
                name = activity_name(activity, lang)
                return name, (
                    [
                        f"Why is {name} rated at its current risk level, and what would lower it?",
                        f"What's missing before I can approve the {name} assessment?",
                        f"Where does the data of {name} come from in the catalog?",
                        f"What changed in the risk of {name} over time?",
                    ]
                    if en
                    else [
                        f"لماذا مستوى مخاطر {name} على ما هو عليه، وما الذي يخفضه؟",
                        f"ما الناقص قبل اعتماد تقييم {name}؟",
                        f"من أين تأتي بيانات {name} في الفهرس؟",
                        f"كيف تغيرت مخاطر {name} مع الوقت؟",
                    ]
                )
    except Exception:  # noqa: BLE001 - suggestions are optional
        log.warning("assistant_suggestions_failed")
    return "", list(_GENERAL[lang])


# ---------------------------------------------------------------- dashboard
def dashboard(session: Session, user: CurrentUser) -> DashboardSummary:
    since = utcnow() - timedelta(days=30)
    mine = session.scalar(
        select(func.count())
        .select_from(Conversation)
        .where(Conversation.user_id == user.id, Conversation.last_message_at >= since)
    )
    answers = session.execute(
        select(Message.engine, func.count())
        .where(Message.role == "assistant", Message.created_at >= since)
        .group_by(Message.engine)
    ).all()
    total = sum(int(n) for _, n in answers)
    ai = sum(int(n) for engine, n in answers if engine == "ai")
    ratings = session.execute(
        select(Feedback.rating, func.count())
        .where(Feedback.created_at >= since)
        .group_by(Feedback.rating)
    ).all()
    up = sum(int(n) for r, n in ratings if r == "up")
    rated = sum(int(n) for _, n in ratings)
    kpis = [
        Kpi(
            key="my_conversations",
            label=l10n("Your conversations (30 days)", "محادثاتك (30 يومًا)"),
            value=int(mine or 0),
        ),
        Kpi(
            key="ai_share",
            label=l10n("Answered with AI", "أُجيب بالذكاء الاصطناعي"),
            value=round(100 * ai / total) if total else "–",
            unit="%" if total else None,
        ),
        Kpi(
            key="helpful",
            label=l10n("Rated helpful", "قُيّمت مفيدة"),
            value=round(100 * up / rated) if rated else "–",
            unit="%" if rated else None,
            tone="good" if rated and up / rated >= 0.7 else None,
        ),
    ]
    return DashboardSummary(kpis=kpis, pending_reviews=0)


def feedback_summary(session: Session) -> dict[str, Any]:
    rows = session.execute(
        select(Feedback.engine, Feedback.model, Feedback.rating, func.count()).group_by(
            Feedback.engine, Feedback.model, Feedback.rating
        )
    ).all()
    buckets: dict[tuple[str | None, str | None], dict[str, int]] = {}
    for engine, model, rating, count in rows:
        bucket = buckets.setdefault((engine, model), {"up": 0, "down": 0})
        bucket["up" if rating == "up" else "down"] += int(count)
    up = sum(b["up"] for b in buckets.values())
    down = sum(b["down"] for b in buckets.values())
    return {
        "total": up + down,
        "up": up,
        "down": down,
        "by_engine": [
            {"engine": engine, "model": model, **counts}
            for (engine, model), counts in sorted(buckets.items(), key=lambda kv: str(kv[0]))
        ],
    }
