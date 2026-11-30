"""The tool-calling loop of `assistant.chat`, with hard caps and the deterministic fallback.

One question = at most `max_steps` model calls within `time_budget_s`. Each step either calls
tools (run with the user's permissions, results fed back as compact JSON) or answers. Text
deltas stream to the UI as they arrive; a step that turns into tool calls resets them. The final
answer passes the guards (identifier masking, legal-conclusion deferral) and gets citations
built only from tool results. Any model failure (off, unreachable, timeout, invalid output, out
of budget) hands the question to the router, which answers without AI and says so.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import structlog

from app.core.ai.providers import AiError
from app.modules.assistant import grounding, guards, prompts
from app.modules.assistant.citations import Citation
from app.modules.assistant.llm import ChatCancelledError, ChatModel
from app.modules.assistant.masking import mask_text
from app.modules.assistant.router import route
from app.modules.assistant.tools import TOOLS_BY_NAME, ToolContext, available_tools, run_tool
from app.modules.assistant.tools.base import ToolModule
from app.modules.assistant.tools.resolve import column_label, table_label
from app.modules.assistant.tools.risk import activity_name

log = structlog.get_logger(__name__)

Emit = Callable[[str, dict[str, Any]], None]
Engine = Literal["ai", "fallback"]

MAX_TOOL_CALLS_PER_STEP = 4
MAX_TOOL_OUTPUT_CHARS = 7000
HISTORY_MESSAGES = 6
HISTORY_CHARS = 1200


@dataclass(frozen=True)
class Limits:
    max_steps: int = 6
    time_budget_s: float = 90.0
    call_timeout_s: float = 60.0
    # Run the router's lookups first and give their results to the model as its first step
    # (code plans the obvious lookups; the model checks them, looks up more and writes).
    planned_lookups: bool = True


# Router outcomes whose lookups are not a plan for the question: a search of the whole
# question's words (nothing recognised) or no lookup at all.
_NOT_A_PLAN = frozenset({"clarify", "not_found", "unknown", "unavailable", "clarify_activity"})
MAX_PLANNED_LOOKUPS = 3


@dataclass
class Answer:
    content: str
    engine: Engine
    model: str | None
    citations: list[Citation] = field(default_factory=list)
    steps: list[dict[str, Any]] = field(default_factory=list)
    fallback_reason: str | None = None
    flags: list[str] = field(default_factory=list)
    stopped: bool = False
    intent: str | None = None
    planned: list[str] = field(default_factory=list)  # lookups the router ran for the model

    @property
    def tools(self) -> list[str]:
        return [str(s["tool"]) for s in self.steps]


@dataclass
class _Steps:
    emit: Emit
    rows: list[dict[str, Any]] = field(default_factory=list)
    _started: dict[int, float] = field(default_factory=dict)

    def start(self, tool: str) -> int:
        index = len(self.rows)
        step = _tool_step(tool)
        self.rows.append({"tool": tool, "step": step, "status": "running", "ms": None})
        self._started[index] = time.monotonic()
        self.emit("step", {"index": index, "tool": tool, "step": step, "status": "running"})
        return index

    def finish(self, index: int, status: str) -> None:
        row = self.rows[index]
        row["status"] = status
        row["ms"] = round((time.monotonic() - self._started.get(index, time.monotonic())) * 1000)
        self.emit(
            "step", {"index": index, "tool": row["tool"], "step": row["step"], "status": status}
        )


def _tool_step(name: str) -> str:
    tool = TOOLS_BY_NAME.get(name)
    return tool.step if tool else "lookup"


def page_description(ctx: ToolContext) -> str | None:
    """A short, model-facing description of the page the user is on (names only)."""
    page = ctx.page
    if page is None or not page.id:
        return None
    try:
        if page.kind in ("table", "map") and ctx.catalog is not None:
            table = next((t for t in ctx.tables() if t.id == page.id), None)
            if table is not None:
                where = "the data map focused on" if page.kind == "map" else "the table"
                return f"{where} {table_label(table)}"
        if page.kind == "column" and ctx.catalog is not None:
            column = next((c for c in ctx.all_columns() if c.id == page.id), None)
            if column is not None:
                return f"the column {column_label(column)}"
        if page.kind in ("activity", "assessment") and ctx.risk is not None:
            for activity in ctx.activities():
                if page.id in (activity.id, activity.assessment_id):
                    what = "processing activity" if page.kind == "activity" else "assessment of"
                    return f"the {what} '{activity_name(activity, 'en')}'"
    except Exception:  # noqa: BLE001 - the page hint is optional
        return None
    return None


def _unavailable_modules(ctx: ToolContext) -> dict[str, str]:
    out: dict[str, str] = {}
    modules: tuple[tuple[ToolModule, str], ...] = (
        ("discovery", "Discovery (data catalog)"),
        ("risk", "Risk assessment"),
    )
    for module, label in modules:
        reason = ctx.unavailable(module)
        if reason is not None:
            out[label] = reason
    return out


def _compact(data: dict[str, Any]) -> str:
    """A tool result as the model sees it. Tools return no values, but free text people wrote
    (descriptions, owners, purposes) could hold a pasted identifier: it is masked here too."""
    text = mask_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)).text
    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        text = text[:MAX_TOOL_OUTPUT_CHARS] + '…"(truncated)"'
    return text


def fallback(
    ctx: ToolContext,
    question: str,
    *,
    reason: str,
    emit: Emit,
    steps: _Steps | None = None,
) -> Answer:
    """Answer with the deterministic router ("answered without AI")."""
    tracker = steps or _Steps(emit)
    current: dict[str, int] = {}

    def on_step(tool: str, status: str) -> None:
        if status == "running":
            current[tool] = tracker.start(tool)
        elif tool in current:
            tracker.finish(current.pop(tool), status)

    routed = route(ctx, question, on_step)
    content, flags = guards.apply_guards(routed.content, ctx.lang)
    return Answer(
        content=content,
        engine="fallback",
        model=None,
        citations=guards.choose_citations(content, routed.citations),
        steps=tracker.rows,
        fallback_reason=reason,
        flags=flags,
        intent=routed.intent,
    )


def _grounded(
    content: str,
    *,
    question: str,
    tool_texts: list[str],
    messages: list[dict[str, Any]],
    model: ChatModel,
    ctx: ToolContext,
    limits: Limits,
    started: float,
    cancel: threading.Event,
    on_delta: Callable[[str], None],
    reset: Callable[[], None],
) -> tuple[str, list[str]]:
    """The grounding check: numbers and names must come from the tool results. One rewrite by
    the model, then unsupported sentences are dropped (and flagged). Raises `ai_ungrounded`
    when nothing supported is left."""
    flags: list[str] = []
    if not tool_texts:
        return content, flags
    evidence = grounding.evidence(tool_texts, question)
    # Value-shaped strings are masked by the guards afterwards; they are not "facts" here.
    problems = grounding.check(mask_text(content).text, evidence)
    if not problems.any:
        return content, flags
    remaining = limits.time_budget_s - (time.monotonic() - started)
    if remaining >= 6:
        reset()
        retry = [
            *messages,
            {"role": "assistant", "content": content},
            {"role": "user", "content": grounding.rewrite_request(problems, ctx.lang)},
        ]
        turn = model.chat(
            retry,
            [],
            on_delta=on_delta,
            cancel=cancel,
            timeout=min(remaining, limits.call_timeout_s),
        )
        rewritten = turn.content.strip()
        if rewritten:
            content = rewritten
            flags.append("grounding_rewritten")
            problems = grounding.check(mask_text(content).text, evidence)
    if problems.items():
        content, dropped = grounding.drop_unsupported(content, problems)
        if dropped:
            flags.append("grounding_dropped")
        if not content.strip():
            raise AiError("ai_ungrounded")
    return content, flags


def answer(  # noqa: PLR0912, PLR0915 - one readable loop
    ctx: ToolContext,
    question: str,
    *,
    history: list[dict[str, str]],
    model: ChatModel | None,
    model_unavailable: str | None,
    limits: Limits,
    emit: Emit,
    cancel: threading.Event,
) -> Answer:
    """Answer one (masked) question; never raises for model problems."""
    if model is None:
        return fallback(ctx, question, reason=model_unavailable or "ai_disabled", emit=emit)

    started = time.monotonic()
    tools = available_tools(ctx)
    schemas = [tool.schema() for tool in tools]
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": prompts.system_prompt(
                lang=ctx.lang,
                unavailable=_unavailable_modules(ctx),
                page=page_description(ctx),
            ),
        }
    ]
    for item in history[-HISTORY_MESSAGES:]:
        messages.append({"role": item["role"], "content": item["content"][:HISTORY_CHARS]})
    messages.append({"role": "user", "content": question})

    steps = _Steps(emit)
    collected: list[Citation] = []
    tool_texts: list[str] = []  # the tool results exactly as the model saw them
    successful_tools = 0
    nudged = False
    streamed: list[str] = []

    def on_delta(text: str) -> None:
        streamed.append(text)
        emit("delta", {"text": text})

    def reset() -> None:
        if streamed:
            streamed.clear()
            emit("reset", {})

    planned: list[Any] = []
    if limits.planned_lookups and tools:
        # The router's lookups for this question, as if the model had made them: the model
        # sees their results first and decides whether they answer the question.
        names = {t.name for t in tools}
        routed = route(ctx, question, lambda *_: None)
        planned = [
            lookup
            for lookup in routed.lookups
            if lookup.result.ok and lookup.tool in names and routed.intent not in _NOT_A_PLAN
        ][:MAX_PLANNED_LOOKUPS]
        if planned:
            messages.append(
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": p.tool, "arguments": p.args}} for p in planned
                    ],
                }
            )
            for p in planned:
                index = steps.start(p.tool)
                steps.finish(index, "done")
                successful_tools += 1
                collected.extend(p.result.citations)
                text = _compact(p.result.data)
                tool_texts.append(text)
                messages.append({"role": "tool", "tool_name": p.tool, "content": text})

    try:
        for step in range(limits.max_steps):
            remaining = limits.time_budget_s - (time.monotonic() - started)
            if remaining < 3:
                raise AiError("ai_timeout")
            last = step == limits.max_steps - 1
            turn = model.chat(
                messages,
                [] if last else schemas,
                on_delta=on_delta,
                cancel=cancel,
                timeout=min(remaining, limits.call_timeout_s),
            )
            if turn.tool_calls and not last:
                reset()
                calls = turn.tool_calls[:MAX_TOOL_CALLS_PER_STEP]
                messages.append(
                    {
                        "role": "assistant",
                        "content": turn.content,
                        "tool_calls": [
                            {"function": {"name": c.name, "arguments": c.arguments}} for c in calls
                        ],
                    }
                )
                for call in calls:
                    index = steps.start(call.name)
                    result = run_tool(ctx, call.name, call.arguments)
                    steps.finish(index, "done" if result.ok else "error")
                    if result.ok:
                        successful_tools += 1
                        collected.extend(result.citations)
                    text = _compact(result.data)
                    tool_texts.append(text)
                    messages.append({"role": "tool", "tool_name": call.name, "content": text})
                continue
            content = turn.content.strip()
            if not content:
                raise AiError("ai_invalid_output")
            if successful_tools == 0 and not nudged and step < limits.max_steps - 2 and tools:
                # Grounding: an answer that looked nothing up gets one nudge to use the tools.
                nudged = True
                reset()
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": prompts.NUDGE})
                continue
            if successful_tools == 0 and tools:
                # Still nothing looked up (after the nudge, or no room left for one): the
                # model's prose is not shown; the router answers from the tools instead.
                raise AiError("ai_ungrounded")
            content, grounding_flags = _grounded(
                content,
                question=question,
                tool_texts=tool_texts,
                messages=messages,
                model=model,
                ctx=ctx,
                limits=limits,
                started=started,
                cancel=cancel,
                on_delta=on_delta,
                reset=reset,
            )
            verdict_cut = False
            if guards.asks_legal(question):
                # A verdict question: no sentence that states a verdict is shown, whatever
                # the model wrote (the facts stay; the deferral note follows).
                stripped, verdict_cut = guards.strip_legal_conclusions(content)
                if verdict_cut and stripped.strip():
                    content = stripped
            final, flags = guards.apply_guards(content, ctx.lang)
            flags.extend(grounding_flags)
            if verdict_cut:
                flags.append("verdict_removed")
            if guards.asks_legal(question) and "legal_guard" not in flags:
                # A question that asks for a legal verdict always gets the deferral, even
                # when the model's answer did not use a verdict word.
                final = f"{final.rstrip()}\n\n{guards.DEFERRAL['ar' if ctx.lang == 'ar' else 'en']}"
                flags.append("legal_question")
            if successful_tools == 0:
                flags.append("ungrounded")
            return Answer(
                content=final,
                engine="ai",
                model=model.name,
                citations=guards.choose_citations(final, collected),
                steps=steps.rows,
                flags=flags,
                planned=[p.tool for p in planned],
            )
        raise AiError("ai_step_limit")
    except ChatCancelledError:
        partial, flags = guards.apply_guards("".join(streamed), ctx.lang)
        return Answer(
            content=partial,
            engine="ai",
            model=model.name,
            citations=guards.choose_citations(partial, collected) if partial else [],
            steps=steps.rows,
            flags=[*flags, "stopped"],
            stopped=True,
        )
    except AiError as exc:
        log.warning("assistant_fallback", reason=exc.code, model=model.name)
        reset()
        emit("fallback", {"reason": exc.code})
        return fallback(ctx, question, reason=exc.code, emit=emit, steps=steps)
