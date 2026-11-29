"""HTTP API of the Assistant module, mounted at `/api/m/assistant` (docs/modules/assistant.md).

`POST /chat` streams Server-Sent Events (`text/event-stream`, `X-Accel-Buffering: no`, so nginx
passes each event on at once): `meta`, `step`, `delta`, `reset`, `fallback`, then `done` with
the stored answer (or `error`). Closing the request stops the model (the Stop button).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.core import audit
from app.core.dependencies import ContextDep, RegistryDep, SessionDep, SettingsDep
from app.core.security.deps import require
from app.core.security.principal import CurrentUser
from app.modules.assistant import knowledge, prompts, runtime, service
from app.modules.assistant.permissions import MANAGE, USE
from app.modules.assistant.schemas import (
    ChatIn,
    ConversationDetail,
    ConversationOut,
    DeletedOut,
    EvaluationOut,
    FeedbackIn,
    FeedbackSummaryOut,
    HelpTopicOut,
    MessageOut,
    MetaOut,
    ModuleAvailability,
    SettingsIn,
    SettingsOut,
    SuggestionsOut,
)
from app.modules.assistant.text import Lang
from app.modules.assistant.tools import PageContext

router = APIRouter(tags=["assistant"])

UserDep = Annotated[CurrentUser, Depends(require(USE))]
ManagerDep = Annotated[CurrentUser, Depends(require(MANAGE))]

EVAL_RESULTS = Path(__file__).resolve().parent / "eval_results" / "assistant.json"


def _sse(event: str, data: dict[str, Any]) -> bytes:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event}\ndata: {payload}\n\n".encode()


@router.get("/meta")
def meta(
    user: UserDep, session: SessionDep, settings: SettingsDep, registry: RegistryDep
) -> MetaOut:
    ctx = service.tool_context(session, registry, user, lang=user.locale)
    problem = runtime.ai_problem(session, settings)
    own = runtime.load_settings(session)
    return MetaOut(
        engine="fallback" if problem else "ai",
        ai_reason=problem,
        model=runtime.model_name(session, settings),
        prompt_version=prompts.PROMPT_VERSION,
        discovery=ModuleAvailability(
            available=ctx.catalog is not None, reason=ctx.catalog_unavailable
        ),
        risk=ModuleAvailability(available=ctx.risk is not None, reason=ctx.risk_unavailable),
        retention_days=runtime.retention_days(session, settings),
        max_steps=own.max_steps,
        time_budget_s=own.time_budget_s,
        can_manage=user.has(MANAGE),
    )


@router.post("/chat")
def chat(
    body: ChatIn,
    user: UserDep,
    session: SessionDep,
    settings: SettingsDep,
    context: ContextDep,
) -> StreamingResponse:
    """Ask a question; the answer streams back as Server-Sent Events."""
    setup = service.start_turn(session, settings, user, body)
    registry = context.registry
    database = context.db

    async def events() -> AsyncIterator[bytes]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
        cancel = threading.Event()

        def emit(event: str, data: dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, (event, data))
            except RuntimeError:  # the loop is gone: the client left
                cancel.set()

        def work() -> None:
            try:
                service.run_turn(
                    database, settings, registry, user, setup, emit=emit, cancel=cancel
                )
            finally:
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(queue.put_nowait, None)

        yield _sse(
            "meta",
            {
                "conversation_id": str(setup.conversation_id),
                "user_message_id": str(setup.user_message_id),
                "question": setup.question,
                "masked": setup.masked_kinds,
                "lang": setup.lang,
                "new_conversation": setup.new_conversation,
            },
        )
        thread = threading.Thread(target=work, name="assistant-turn", daemon=True)
        thread.start()
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield _sse(item[0], item[1])
        finally:
            cancel.set()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations")
def conversations(
    user: UserDep, session: SessionDep, settings: SettingsDep
) -> list[ConversationOut]:
    return service.list_conversations(session, settings, user)


@router.get("/conversations/{conversation_id}")
def conversation(
    conversation_id: uuid.UUID, user: UserDep, session: SessionDep, settings: SettingsDep
) -> ConversationDetail:
    return service.conversation_detail(session, settings, user, conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: uuid.UUID, user: UserDep, session: SessionDep, settings: SettingsDep
) -> None:
    service.delete_conversation(session, settings, user, conversation_id)
    session.commit()


@router.delete("/conversations")
def delete_history(user: UserDep, session: SessionDep) -> DeletedOut:
    deleted = service.delete_history(session, user)
    session.commit()
    return DeletedOut(deleted=deleted)


@router.post("/messages/{message_id}/feedback")
def feedback(
    message_id: uuid.UUID,
    body: FeedbackIn,
    user: UserDep,
    session: SessionDep,
    settings: SettingsDep,
) -> MessageOut:
    out = service.record_feedback(
        session, settings, user, message_id, rating=body.rating, comment=body.comment
    )
    session.commit()
    return out


@router.get("/suggestions")
def suggestions(
    user: UserDep,
    session: SessionDep,
    registry: RegistryDep,
    kind: Annotated[str | None, Query(max_length=16)] = None,
    item_id: Annotated[str | None, Query(alias="id", max_length=100)] = None,
    locale: Annotated[str | None, Query(pattern="^(ar|en)$")] = None,
) -> SuggestionsOut:
    lang: Lang = "en" if (locale or user.locale) == "en" else "ar"
    page_kind = kind if kind in ("map", "table", "column", "activity", "assessment") else None
    page = PageContext.model_validate({"kind": page_kind, "id": item_id}) if page_kind else None
    ctx = service.tool_context(session, registry, user, lang=lang, page=page)
    context_label, questions = service.suggestions(ctx, page_kind, item_id)
    return SuggestionsOut(context=context_label, questions=questions)


@router.get("/help")
def help_topics(_: UserDep) -> list[HelpTopicOut]:
    return [
        HelpTopicOut(key=t.key, title=t.title, body=t.body) for t in knowledge.topics().values()
    ]


@router.get("/settings")
def get_settings(_: ManagerDep, session: SessionDep, settings: SettingsDep) -> SettingsOut:
    own = runtime.load_settings(session)
    return SettingsOut(
        retention_days=own.retention_days,
        effective_retention_days=runtime.retention_days(session, settings),
        max_steps=own.max_steps,
        time_budget_s=own.time_budget_s,
    )


@router.put("/settings")
def put_settings(
    body: SettingsIn, user: ManagerDep, session: SessionDep, settings: SettingsDep
) -> SettingsOut:
    before = runtime.load_settings(session)
    value = runtime.AssistantSettings.model_validate(body.model_dump())
    runtime.save_settings(session, value, updated_by=user.id)
    changed = sorted(
        name
        for name in runtime.AssistantSettings.model_fields
        if getattr(before, name) != getattr(value, name)
    )
    audit.record(
        session,
        actor=user,
        action="assistant.settings.updated",
        entity_type="assistant_settings",
        entity_id="assistant",
        summary={"changed": changed},
        module="assistant",
    )
    session.commit()
    return get_settings(user, session, settings)


@router.get("/feedback/summary")
def feedback_summary(_: ManagerDep, session: SessionDep) -> FeedbackSummaryOut:
    return FeedbackSummaryOut.model_validate(service.feedback_summary(session))


@router.get("/evaluation")
def evaluation(_: UserDep) -> EvaluationOut:
    if not EVAL_RESULTS.is_file():
        return EvaluationOut(available=False)
    return EvaluationOut(available=True, results=json.loads(EVAL_RESULTS.read_text("utf-8")))
