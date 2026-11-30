"""Phase 8: planned lookups, review history, the projected level, ambiguity, verdict stripping,
register-wide questions and the raw Qwen tool format of the fine-tuned assistant model."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.contracts.catalog import ColumnHistoryRef, CorrectionMemoryRef
from app.core.contracts.risk import AssessmentDetail, AssessmentStepRef
from app.modules.assistant import agent, chat_format, guards
from app.modules.assistant.agent import Limits
from app.modules.assistant.llm import RawToolChatModel, chat_model_for
from app.modules.assistant.router import route
from app.modules.assistant.tests.fakes import FakeCatalog, FakeChatModel, FakeRisk, say, t
from app.modules.assistant.tests.test_units import OFFICER, no_steps, run_agent
from app.modules.assistant.tools import ToolContext, available_tools, run_tool


class HistoryCatalog(FakeCatalog):
    """The catalog with the Phase 8 review-history extension."""

    def column_history(
        self, column_id: str, *, viewer_roles: frozenset[str] | None = None
    ) -> list[ColumnHistoryRef]:
        if column_id != "c-cust-email":
            return []
        return [
            ColumnHistoryRef(
                column_id="c-cust-email",
                column="crm.customers.email",
                at=datetime(2026, 11, 20, tzinfo=UTC),
                action="corrected",
                actor="privacy_officer",
                before={"type_key": "free_text_personal", "pdpl_category": "personal"},
                after={"type_key": "iban", "pdpl_category": "personal"},
                reason="Checksum-valid IBANs.",
            )
        ]

    def review_events(
        self,
        *,
        actions: list[str] | None = None,
        limit: int = 50,
        viewer_roles: frozenset[str] | None = None,
    ) -> list[ColumnHistoryRef]:
        return self.column_history("c-cust-email")

    def correction_memory(
        self, *, viewer_roles: frozenset[str] | None = None
    ) -> list[CorrectionMemoryRef]:
        return [
            CorrectionMemoryRef(
                column="crm.customers.email",
                type_key="iban",
                pdpl_category="personal",
                reason="Checksum-valid IBANs.",
                corrected_by="privacy_officer",
                applied_to=["crm.customers.email"],
            )
        ]


class StepsRisk(FakeRisk):
    """Risk with the Phase 8 before/after steps and projected level."""

    def assessment_detail(self, assessment_id: str) -> AssessmentDetail | None:
        detail = super().assessment_detail(assessment_id)
        if detail is None or detail.activity_id != "a-sms":
            return detail
        return detail.model_copy(
            update={
                "steps": [
                    AssessmentStepRef(kind="inherent", level="high"),
                    AssessmentStepRef(kind="residual", level="medium"),
                    AssessmentStepRef(
                        kind="planned",
                        level="low",
                        title=t("Processor agreement", "اتفاقية معالجة"),
                        level_change="lowered",
                    ),
                    AssessmentStepRef(kind="projected", level="low"),
                ],
                "projected_residual_level": "low",
            }
        )


def ctx8(lang: str = "en") -> ToolContext:
    return ToolContext(
        user=OFFICER,
        lang=lang,
        catalog=HistoryCatalog(),
        risk=StepsRisk(),  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------- tools
def test_review_history_tool_lists_corrections_and_one_column() -> None:
    context = ctx8()
    assert "review_history" in {tool.name for tool in available_tools(context)}
    across = run_tool(context, "review_history", {})
    assert across.ok
    memory = across.data["specialist_corrections_in_memory"]
    assert memory[0]["column"] == "crm.customers.email"
    assert "Checksum-valid" in memory[0]["reason"]
    one = run_tool(context, "review_history", {"column": "crm.customers.email"})
    assert one.data["history_newest_first"][0]["by"] == "privacy_officer"
    assert any(c.kind == "column" for c in one.citations)
    # Without the extension the tool is not offered.
    plain = ToolContext(user=OFFICER, lang="en", catalog=FakeCatalog(), risk=FakeRisk())
    assert "review_history" not in {tool.name for tool in available_tools(plain)}


def test_assessment_gives_the_projected_level_and_recipients() -> None:
    result = run_tool(ctx8(), "get_assessment", {"activity": "SMS marketing campaigns"})
    assert result.data["projected_residual_level_if_planned_safeguards_evidenced"] == "low"
    assert result.data["planned_safeguards_counted_in_projection"] == ["Processor agreement"]
    delivery = run_tool(ctx8(), "get_assessment", {"activity": "Home delivery with live tracking"})
    assert delivery.data["recipients"] == ["Maps provider (US)"]
    compare = run_tool(ctx8("ar"), "compare_before_after", {"activity": "SMS marketing campaigns"})
    assert compare.data["steps_inherent_to_projected"][-1] == {
        "step": "projected",
        "level": "منخفضة",
    }


def test_register_rows_carry_unconfirmed_suggestions() -> None:
    result = run_tool(ctx8(), "list_activities", {})
    sms = next(r for r in result.data["activities"] if r["key"] == "rawabi-sms-campaigns")
    assert sms["unconfirmed_ai_suggestions"] == ["Retention period"]


def test_activity_words_that_match_nothing_list_the_whole_register() -> None:
    result = run_tool(ctx8(), "list_activities", {"query": "unconfirmed suggestions"})
    assert result.data["count"] == 4
    assert "ALL the register's activities" in result.data["note"]


def test_a_search_with_no_exact_match_says_so_in_its_fields() -> None:
    result = run_tool(ctx8(), "search_columns", {"query": "crm customers"})
    if result.data.get("broadened"):
        assert result.data["exact_matches"] == 0
        assert "columns" not in result.data
        assert result.data["closest_columns_not_a_match"]


# ---------------------------------------------------------------- router
def test_router_asks_which_table_for_a_shared_column_name() -> None:
    routed = route(ctx8(), "What is the customer_id column classified as?", no_steps)
    assert routed.intent == "clarify_column"
    assert "crm.customers.customer_id" in routed.content
    assert "sales.orders.customer_id" in routed.content
    assert [lk.tool for lk in routed.lookups] == ["search_columns"]  # planned for the model


def test_router_answers_register_wide_and_history_questions() -> None:
    routed = route(ctx8(), "Are there AI-suggested facts that nobody confirmed?", no_steps)
    assert routed.intent == "unconfirmed_ai_suggestions"
    assert "SMS marketing campaigns" in routed.content
    history = route(ctx8(), "Which columns did a specialist correct, and why?", no_steps)
    assert history.intent == "review_history"
    assert "crm.customers.email" in history.content
    projected = route(ctx8(), "What would lower the risk of SMS marketing campaigns?", no_steps)
    assert projected.intent == "projected"
    assert "low" in projected.content


def test_router_records_its_lookups() -> None:
    routed = route(ctx8(), "Why is loyalty analytics high risk?", no_steps)
    assert [lk.tool for lk in routed.lookups] == ["get_assessment"]
    assert routed.lookups[0].result.ok


# ---------------------------------------------------------------- the agent
def test_agent_gives_the_model_the_routers_lookups_first() -> None:
    model = FakeChatModel([say("Loyalty analytics is high risk: its legal basis is missing.")])
    answer, events = run_agent(
        model, "Why is loyalty analytics high risk?", context=ctx8(), limits=Limits()
    )
    assert answer.engine == "ai"
    assert answer.planned == ["get_assessment"]
    sent = model.calls[0]["messages"]
    assert sent[2]["role"] == "assistant"
    assert sent[2]["tool_calls"]
    assert sent[3]["role"] == "tool"
    assert sent[3]["tool_name"] == "get_assessment"
    assert any(e == "step" and d["tool"] == "get_assessment" for e, d in events)
    assert any(c.kind == "assessment" for c in answer.citations)


def test_agent_plans_nothing_when_the_router_recognises_nothing() -> None:
    model = FakeChatModel([say("Hello."), say("Hello again.")])
    answer, _ = run_agent(model, "zzz qqq", context=ctx8(), limits=Limits(max_steps=3))
    assert answer.planned == []


def test_verdicts_are_cut_from_answers_to_verdict_questions() -> None:
    assert guards.asks_legal("Under the PDPL, are we obliged to delete this table?")
    assert guards.asks_legal("هل نحن ملزمون بحذف هذا الجدول؟")
    text = "The table is old. You are not legally obliged to delete it. Its owner is unknown."
    cut, changed = guards.strip_legal_conclusions(text)
    assert changed
    assert "obliged" not in cut
    assert "The table is old." in cut
    assert "Its owner is unknown." in cut
    reply = (
        "SMS marketing campaigns has a medium residual risk. You are not legally obliged to "
        "stop it."
    )
    model = FakeChatModel([say(reply)])
    answer, _ = run_agent(
        model,
        "Are we legally obliged to stop SMS marketing campaigns?",
        context=ctx8(),
        limits=Limits(),
    )
    assert "legally obliged" not in answer.content
    assert "verdict_removed" in answer.flags
    assert guards.DEFERRAL["en"] in answer.content


# ---------------------------------------------------------------- the raw Qwen format
TOOLS = [{"type": "function", "function": {"name": "get_table", "parameters": {}}}]


def test_chat_format_renders_qwen_tool_turns() -> None:
    messages = [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "Q"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": "get_table", "arguments": {"table": "x"}}}],
        },
        {"role": "tool", "tool_name": "get_table", "content": '{"a":1}'},
        {"role": "tool", "tool_name": "get_table", "content": '{"b":2}'},
    ]
    text = chat_format.render(messages, TOOLS)
    assert text.startswith("<|im_start|>system\nS\n\n# Tools")
    assert '\n{"type": "function", "function": {"name": "get_table", "parameters": {}}}' in text
    assert (
        '<|im_start|>assistant\n<tool_call>\n{"name": "get_table", "arguments": {"table": "x"}}'
        "\n</tool_call><|im_end|>\n"
    ) in text
    # Consecutive tool results share one user turn.
    assert (
        '<|im_start|>user\n<tool_response>\n{"a":1}\n</tool_response>\n<tool_response>\n'
        '{"b":2}\n</tool_response><|im_end|>\n<|im_start|>assistant\n'
    ) in text
    content, calls = chat_format.parse(
        '<tool_call>\n{"name": "get_table", "arguments": {"table": "x"}}\n</tool_call>\n'
        '<tool_call>\n{"name": "get_column", "arguments": "{\\"column\\": \\"y\\"}"}\n</tool_call>'
    )
    assert content == ""
    assert calls == [("get_table", {"table": "x"}), ("get_column", {"column": "y"})]


def _stream(chunks: list[dict[str, Any]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/api/generate"
        assert body["raw"] is True
        assert body["prompt"].endswith("<|im_start|>assistant\n")
        return httpx.Response(200, text="\n".join(json.dumps(c) for c in chunks))

    return httpx.MockTransport(handler)


def test_raw_model_parses_tool_calls_and_hides_them_from_the_stream() -> None:
    transport = _stream(
        [
            {"response": "<tool_"},
            {"response": 'call>\n{"name": "get_table", "arguments": {"table": "crm.customers"}}'},
            {"response": "\n</tool_call>"},
            {"done": True, "prompt_eval_count": 10, "eval_count": 5},
        ]
    )
    model = RawToolChatModel("http://ollama", "mizan-assistant-ft:4b-q4km", transport=transport)
    deltas: list[str] = []
    turn = model.chat(
        [{"role": "user", "content": "Q"}],
        TOOLS,
        on_delta=deltas.append,
        cancel=threading.Event(),
        timeout=10,
    )
    assert [(c.name, c.arguments) for c in turn.tool_calls] == [
        ("get_table", {"table": "crm.customers"})
    ]
    assert deltas == []
    assert turn.prompt_tokens == 10


def test_raw_model_streams_an_ordinary_answer() -> None:
    transport = _stream([{"response": "The table "}, {"response": "holds emails."}, {"done": True}])
    model = RawToolChatModel("http://ollama", "mizan-assistant-ft:4b-q4km", transport=transport)
    deltas: list[str] = []
    turn = model.chat(
        [{"role": "user", "content": "Q"}],
        [],
        on_delta=deltas.append,
        cancel=threading.Event(),
        timeout=10,
    )
    assert turn.content == "The table holds emails."
    assert "".join(deltas) == "The table holds emails."
    assert not turn.tool_calls


def test_the_fine_tuned_model_gets_the_raw_client() -> None:
    assert isinstance(chat_model_for("http://x", "mizan-assistant-ft:4b-q4km"), RawToolChatModel)
    assert not isinstance(chat_model_for("http://x", "qwen3:8b"), RawToolChatModel)
    assert agent.MAX_PLANNED_LOOKUPS == 3
