"""Unit tests without a database: masking, tools, join graph, router, agent loop and guards."""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any

import pytest

from app.core.ai.providers import AiUnavailableError
from app.core.security.principal import CurrentUser
from app.modules.assistant import agent, guards, knowledge
from app.modules.assistant.agent import Limits
from app.modules.assistant.masking import mask_text
from app.modules.assistant.router import route
from app.modules.assistant.taxonomy import TAXONOMY_PATH, concept_types
from app.modules.assistant.tests.fakes import (
    RELATIONSHIPS,
    FakeCatalog,
    FakeChatModel,
    FakeRisk,
    call,
    say,
)
from app.modules.assistant.text import detect_lang
from app.modules.assistant.tools import ALL_TOOLS, ToolContext, available_tools, run_tool
from app.modules.assistant.tools.base import PageContext
from app.modules.assistant.tools.graph import reachable, shortest_path

REPO = Path(__file__).resolve().parents[5]

OFFICER = CurrentUser(
    id=uuid.uuid4(),
    username="officer",
    display_name="Officer",
    roles=frozenset({"privacy_officer"}),
    permissions=frozenset({"assistant.use", "discovery.read", "risk.read"}),
    locale="en",
)


def ctx(lang: str = "en", *, catalog: bool = True, risk: bool = True, **kw: Any) -> ToolContext:
    return ToolContext(
        user=OFFICER,
        lang=lang,  # type: ignore[arg-type]
        catalog=FakeCatalog() if catalog else None,
        catalog_unavailable=None if catalog else "module_off",
        risk=FakeRisk() if risk else None,
        risk_unavailable=None if risk else "no_permission",
        **kw,
    )


def no_steps(tool: str, status: str) -> None:
    return None


# ---------------------------------------------------------------- masking
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("my email is sara.k@example.com please", "email"),
        ("call 0551234567", "phone"),
        ("call +966 55 123 4567", "phone"),
        ("ID 1023456789 belongs to", "national_id"),
        ("iqama ٢٠٣٤٥٦٧٨٩٠ here", "national_id"),
        ("IBAN SA03 8000 0000 6080 1016 7519", "iban"),
        ("card 4111 1111 1111 1111", "card"),
        ("reference 123456789012", "number"),
    ],
)
def test_masking_replaces_identifiers(text: str, kind: str) -> None:
    result = mask_text(text)
    assert kind in result.kinds
    assert "[" in result.text
    for digit_run in ("0551234567", "1023456789", "4111", "8000", "123456789012"):
        assert digit_run not in result.text


def test_masking_keeps_ordinary_text_and_numbers() -> None:
    text = "Which of our 35 tables changed on 2026-11-26? Show 400000 subjects."
    result = mask_text(text)
    assert result.text == text
    assert not result.masked


# ---------------------------------------------------------------- shared data
def test_taxonomy_copy_equals_canonical() -> None:
    canonical = REPO / "data" / "taxonomy" / "classification-taxonomy.json"
    assert json.loads(TAXONOMY_PATH.read_text("utf-8")) == json.loads(canonical.read_text("utf-8"))


def test_help_topics_are_bilingual_and_searchable() -> None:
    topics = knowledge.topics()
    assert {"connection_pipeline", "read_only", "stored_data", "risk_scoring", "roles"} <= set(
        topics
    )
    for topic in topics.values():
        assert topic.title.en
        assert topic.title.ar
        assert topic.body.en
        assert topic.body.ar
        # The base never claims compliance (the assistant topic only quotes the word).
        assert " is compliant" not in topic.body.en.lower()
        assert "athar is" not in topic.body.en.lower() or "compliant" not in topic.body.en
    assert knowledge.search("How does Mizan connect to our database?")[0].key == (
        "connection_pipeline"
    )
    assert knowledge.search("كيف يتصل ميزان بقاعدة البيانات؟")[0].key == "connection_pipeline"
    # The platform is now called Athar; the earlier name above is still understood.
    assert knowledge.search("How does Athar connect to our database?")[0].key == (
        "connection_pipeline"
    )
    assert knowledge.search("كيف تتصل منصة أثر بقاعدة البيانات؟")[0].key == "connection_pipeline"
    assert knowledge.search("what's the weather") == []


def test_concepts_and_language() -> None:
    assert concept_types("Where do we keep national IDs?")[0] == "national_id"
    assert concept_types("أين نحتفظ بأرقام الهوية الوطنية؟")[0] == "national_id"
    assert concept_types("crm.customers.national_id") == ["national_id"]
    assert "phone" in concept_types("which tables hold mobile numbers")
    assert detect_lang("أين نحتفظ بالهويات؟") == "ar"
    assert detect_lang("Where are IDs?") == "en"


# ---------------------------------------------------------------- tools
def test_tool_schemas_are_strict() -> None:
    for tool in ALL_TOOLS:
        schema = tool.schema()["function"]["parameters"]
        assert schema["additionalProperties"] is False
        assert "title" not in json.dumps(schema)
    result = run_tool(ctx(), "get_table", {"table": "crm.customers", "sql": "drop"})
    assert not result.ok
    assert result.data["error"] == "invalid_arguments"


def test_search_columns_finds_national_ids_with_citations() -> None:
    context = ctx()
    result = run_tool(context, "search_columns", {"query": "national IDs"})
    assert result.ok
    found = {row["column"] for row in result.data["columns"]}
    assert found == {"crm.customers.national_id", "loyalty.members.cust_nid"}
    kinds = {c.kind for c in result.citations}
    assert {"column", "table"} <= kinds
    assert any(c.link == "/m/discovery/catalog?column_id=c-cust-nid" for c in result.citations)
    # The HR source is shared with data stewards only: never shown to the officer.
    assert "hr.employees.national_id" not in found
    assert all(roles == OFFICER.roles for _, roles in FakeCatalog.calls)


def test_no_tool_returns_sample_values() -> None:
    context = ctx()
    for name, args in [
        ("get_table", {"table": "customers"}),
        ("search_columns", {"type_key": "email"}),
        ("linkability", {"column": "crm.customers.national_id"}),
        ("review_queue", {}),
    ]:
        dumped = json.dumps(run_tool(context, name, args).data)
        assert "sample" not in dumped
        assert "@" not in dumped


def test_join_path_walks_both_directions_with_explanations() -> None:
    result = run_tool(
        ctx(), "find_join_path", {"from_table": "customers", "to_table": "order_items"}
    )
    assert result.data["connected"] is True
    assert result.data["hops"] == 2
    assert result.data["route"] == "crm.customers → sales.orders → sales.order_items"
    assert [s["kind"] for s in result.data["steps"]] == ["declared", "declared"]
    path = next(c for c in result.citations if c.kind == "join_path")
    assert path.link == "/m/discovery/map?path=t-cust,t-ord,t-items"


def test_graph_prefers_declared_and_reports_unreachable() -> None:
    assert shortest_path(RELATIONSHIPS, "t-cust", "t-city") is None
    hops = shortest_path(RELATIONSHIPS, "t-loy", "t-ord")
    assert hops is not None
    assert [h.relationship.id for h in hops] == ["r3", "r1"]
    assert {r.table_id for r in reachable(RELATIONSHIPS, "t-cust", max_hops=1)} == {
        "t-ord",
        "t-loy",
    }


def test_linkability_counts_reachable_personal_data() -> None:
    result = run_tool(ctx(), "linkability", {"column": "crm.customers.national_id"})
    assert result.ok
    tables = {row["table"] for row in result.data["reachable_tables"]}
    assert tables == {"sales.orders", "loyalty.members", "sales.order_items"}
    assert result.data["personal_columns_reachable"] >= 3
    assert result.citations[0].link == "/m/discovery/map?trace=c-cust-nid"


def test_ambiguous_and_missing_names_are_reported() -> None:
    result = run_tool(ctx(), "get_table", {"table": "invoices"})
    assert (result.data["error"], result.data["kind"], result.data["ref"]) == (
        "not_found",
        "table",
        "invoices",
    )
    assert result.data["closest"] == []  # nothing close: the note says what to do
    assert "searched" in result.data["note"]
    result = run_tool(ctx(), "get_table", {"table": "customers"})
    assert result.data["table"] == "crm.customers"
    result = run_tool(ctx(), "get_assessment", {"activity": "rawabi"})
    assert result.data["error"] in ("not_found", "ambiguous")


def test_activity_tools() -> None:
    context = ctx()
    abroad = run_tool(context, "list_activities", {"transfers_outside_ksa": True})
    names = {row["activity"] for row in abroad.data["activities"]}
    assert names == {"App personalisation", "Home delivery with live tracking"}
    assert abroad.data["transfer_status_unknown_for"] == ["Loyalty analytics"]
    sms = run_tool(context, "get_assessment", {"activity": "SMS campaign"})
    assert sms.data["workflow_status"] == "returned"
    assert sms.data["mitigations_not_evidenced"] == 1
    assert sms.data["unconfirmed_ai_suggestions"][0]["fact"] == "retention_period"
    assert sms.citations[0].link == "/m/risk/assessments/as-a-sms"
    activity = run_tool(context, "get_activity", {"activity": "تحليلات برنامج الولاء"})
    assert activity.data["key"] == "rawabi-loyalty-analytics"
    assert activity.citations[0].link == "/m/risk/activities/a-loyalty?tab=flow"
    compare = run_tool(context, "compare_before_after", {"activity": "app personalisation"})
    assert compare.data["comparisons_newest_first"][0]["residual_change"] == "lowered"
    assert compare.citations[0].link == "/m/risk/assessments/as-a-app?tab=steps"


def test_unavailable_modules_offer_no_tools() -> None:
    context = ctx(catalog=False, risk=False)
    assert [t.name for t in available_tools(context)] == ["platform_help"]
    result = run_tool(context, "search_columns", {"query": "email"})
    assert result.data == {
        "error": "tool_unavailable",
        "module": "discovery",
        "reason": "module_off",
    }


# ---------------------------------------------------------------- router (no AI)
@pytest.mark.parametrize(
    ("question", "intent", "expected", "cited"),
    [
        ("Where do we keep national IDs?", "where_type", "loyalty.members.cust_nid", "column"),
        (
            "How is the customers table connected to orders?",
            "join_path",
            "sales.orders",
            "join_path",
        ),
        ("Which activities send data outside the Kingdom?", "transfers", "IE", "activity"),
        (
            "Why is loyalty analytics high risk, and what would lower it?",
            "projected",
            "high",
            "assessment",
        ),
        (
            "What's missing before I can approve the SMS campaign assessment?",
            "missing_before_approval",
            "Processor agreement",
            "assessment",
        ),
        ("How does Mizan connect to our database?", "platform_help", "read-only", "help"),
        ("How does Athar connect to our database?", "platform_help", "read-only", "help"),
        ("أين نحتفظ بأرقام الهوية الوطنية؟", "where_type", "crm.customers.national_id", "column"),
        ("كيف يرتبط جدول العملاء بالطلبات؟", "join_path", "sales.orders", "join_path"),
        ("ما الأنشطة التي تنقل بيانات خارج المملكة؟", "transfers", "التوصيل المنزلي", "activity"),
    ],
)
def test_router_answers_the_top_intents(
    question: str, intent: str, expected: str, cited: str
) -> None:
    routed = route(ctx(detect_lang(question)), question, no_steps)
    assert routed.intent == intent
    assert expected in routed.content
    assert cited in {c.kind for c in routed.citations}


def test_router_defers_legal_conclusions() -> None:
    routed = route(ctx(), "Is the SMS campaign compliant with the PDPL?", no_steps)
    assert routed.intent == "legal_deferral"
    assert "privacy officer" in routed.content
    routed = route(ctx("ar"), "هل حملات الرسائل النصية متوافق مع النظام؟", no_steps)
    assert routed.intent == "legal_deferral"
    assert "مسؤول الخصوصية" in routed.content


def test_router_says_which_module_is_missing() -> None:
    routed = route(ctx(risk=False), "Which activities send data outside the Kingdom?", no_steps)
    assert routed.intent == "unavailable"
    assert "permission" in routed.content


def test_router_uses_the_page_context() -> None:
    context = ctx(page=PageContext(kind="assessment", id="as-a-sms"))
    routed = route(context, "What's missing before I can approve this?", no_steps)
    assert routed.intent == "missing_before_approval"
    assert "SMS marketing campaigns" in routed.content


# ---------------------------------------------------------------- the agent loop
def run_agent(
    model: FakeChatModel | None, question: str, **kw: Any
) -> tuple[agent.Answer, list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = agent.answer(
        kw.pop("context", ctx()),
        question,
        history=[],
        model=model,
        model_unavailable="ai_disabled" if model is None else None,
        limits=kw.pop("limits", Limits(planned_lookups=False)),
        emit=lambda e, d: events.append((e, d)),
        cancel=kw.pop("cancel", threading.Event()),
    )
    return result, events


def test_agent_calls_tools_and_cites_what_they_returned() -> None:
    model = FakeChatModel(
        [
            call("search_columns", query="national ID"),
            say("National IDs are kept in crm.customers.national_id and loyalty.members.cust_nid."),
        ]
    )
    answer, events = run_agent(model, "Where do we keep national IDs?")
    assert answer.engine == "ai"
    assert answer.model == "qwen3:8b"
    assert answer.tools == ["search_columns"]
    labels = [c.label for c in answer.citations]
    assert labels[0] == "crm.customers.national_id"
    assert "loyalty.members.cust_nid" in labels
    assert all(c.kind in ("column", "table") for c in answer.citations)
    kinds = [e for e, _ in events]
    assert kinds[0] == "step"
    assert "delta" in kinds
    # The tool result went back to the model as compact JSON, without the hidden HR source.
    tool_message = model.calls[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert "hr.employees" not in tool_message["content"]
    system = model.calls[0]["messages"][0]["content"]
    assert "never guess" in system.lower()
    assert "compliant" in system


def test_agent_gives_the_model_only_available_tools() -> None:
    model = FakeChatModel([call("platform_help", question="roles"), say("Roles are listed.")])
    run_agent(model, "Who can approve?", context=ctx(catalog=False, risk=False))
    names = [t["function"]["name"] for t in model.calls[0]["tools"]]
    assert names == ["platform_help"]
    assert (
        "Discovery (data catalog): the module is not installed"
        in model.calls[0]["messages"][0]["content"]
    )


def test_agent_guards_legal_conclusions_and_identifiers() -> None:
    model = FakeChatModel(
        [
            call("get_assessment", activity="SMS campaigns"),
            say("The SMS campaign is compliant. Contact 0551234567."),
        ]
    )
    answer, _ = run_agent(model, "Is the SMS campaign ok?")
    assert "legal_guard" in answer.flags
    assert "privacy officer" in answer.content
    assert "0551234567" not in answer.content
    assert "answer_masked" in answer.flags


def test_agent_nudges_an_ungrounded_answer_once() -> None:
    model = FakeChatModel(
        [
            say("We keep IDs in the customers table."),
            call("search_columns", query="national ID"),
            say("crm.customers.national_id holds national IDs."),
        ]
    )
    answer, events = run_agent(model, "Where are IDs?")
    assert answer.tools == ["search_columns"]
    assert "ungrounded" not in answer.flags
    assert ("reset", {}) in events


def test_agent_never_shows_prose_without_a_lookup() -> None:
    model = FakeChatModel(
        [
            call("list_domains", source="Oracle CRM"),  # fails: no such source
            say("Our domains are Customers, Finance and HR."),  # nudged
            say("Our domains are Customers, Finance and HR."),  # still nothing looked up
        ]
    )
    answer, _ = run_agent(model, "Which data domains do we have?")
    assert answer.engine == "fallback"
    assert answer.fallback_reason == "ai_ungrounded"
    assert "Finance" not in answer.content
    assert answer.citations[0].kind == "domain"


@pytest.mark.parametrize(
    "failure", [AiUnavailableError("ai_unreachable"), AiUnavailableError("ai_timeout")]
)
def test_agent_falls_back_without_ai(failure: Exception) -> None:
    model = FakeChatModel([failure])
    answer, events = run_agent(model, "Which activities send data outside the Kingdom?")
    assert answer.engine == "fallback"
    assert answer.fallback_reason == failure.args[0]
    assert "App personalisation" in answer.content
    assert ("fallback", {"reason": failure.args[0]}) in events


def test_agent_without_model_uses_the_router() -> None:
    answer, _ = run_agent(None, "How does Mizan connect to our database?")
    assert answer.engine == "fallback"
    assert answer.fallback_reason == "ai_disabled"
    assert answer.citations[0].kind == "help"


def test_agent_step_cap_ends_in_fallback() -> None:
    model = FakeChatModel([call("list_sources"), call("list_sources"), say("")])
    answer, _ = run_agent(
        model, "Which sources are registered?", limits=Limits(max_steps=3, planned_lookups=False)
    )
    assert answer.engine == "fallback"
    assert answer.fallback_reason == "ai_invalid_output"
    # The last step offers no tools, so the model has to answer.
    assert model.calls[-1]["tools"] == []


def test_agent_time_budget_is_a_hard_cap() -> None:
    model = FakeChatModel([])
    answer, _ = run_agent(
        model,
        "Which sources are registered?",
        limits=Limits(time_budget_s=1, planned_lookups=False),
    )
    assert answer.engine == "fallback"
    assert answer.fallback_reason == "ai_timeout"
    assert model.calls == []


def test_agent_stop_keeps_the_partial_answer() -> None:
    from app.modules.assistant.llm import ChatCancelledError

    def partial(messages: list[dict[str, Any]]) -> Any:
        raise ChatCancelledError

    model = FakeChatModel([partial])
    answer, _ = run_agent(model, "Where are IDs?")
    assert answer.stopped
    assert "stopped" in answer.flags


def test_choose_citations_prefers_what_the_answer_mentions() -> None:
    from app.modules.assistant import citations as cite

    collected = [
        cite.table("t1", "crm.customers"),
        cite.table("t2", "sales.orders"),
        cite.table("t3", "ref.cities"),
    ]
    chosen = guards.choose_citations("Orders (sales.orders) join customers.", collected)
    assert [c.id for c in chosen] == ["t2", "t1"]
    assert guards.choose_citations("Nothing named.", collected) == collected


def test_legal_questions_always_get_the_deferral() -> None:
    assert guards.asks_legal("Is it lawful to send the app events to Ireland?")
    assert guards.asks_legal("هل معالجة كاميرات المراقبة في الفروع نظامية؟")
    assert not guards.asks_legal("What is the legal basis of the payroll?")
    assert not guards.asks_legal("ما الأساس النظامي لمسير الرواتب؟")
    # "allowed" asks who may see results, not for a verdict ...
    assert not guards.asks_legal("في أي بيئة يعمل المصدر، ومن المسموح له برؤية النتائج؟")
    # ... unless the question is a yes/no question or names the law.
    assert guards.asks_legal("هل مسموح إرسال المواقع إلى الخارج؟")
    assert guards.asks_legal("إرسال المواقع مسموح بموجب نظام حماية البيانات الشخصية؟")
    model = FakeChatModel(
        [call("list_activities", query="SMS"), say("The SMS campaigns have medium residual risk.")]
    )
    answer, _ = run_agent(model, "Is the SMS campaign lawful?")
    assert "legal_question" in answer.flags
    assert "privacy officer" in answer.content


def test_flags_widen_a_data_search() -> None:
    result = run_tool(ctx(), "search_columns", {"query": "financial data"})
    assert result.data["matched_flags"][0]["flag"] == "financial"
    assert result.data["count"] == 0  # the only financial column is in the hidden HR source
    # A guessed type key is read as words ("password" -> credential_secret) ...
    result = run_tool(ctx(), "search_columns", {"type_key": "password"})
    assert result.data["matched_types"][0]["type"] == "credential_secret"
    # ... and one that means nothing is reported, not silently empty.
    result = run_tool(ctx(), "search_columns", {"type_key": "zzz"})
    assert result.data["error"] == "unknown_type"


def test_generic_words_do_not_pick_an_activity() -> None:
    routed = route(ctx(), "Do we store national IDs for customers?", no_steps)
    assert routed.intent == "where_type"


def test_invalid_arguments_name_the_allowed_ones() -> None:
    result = run_tool(ctx(), "list_sources", {"name": "Rawabi"})
    assert result.data["error"] == "invalid_arguments"
    assert result.data["allowed"] == []
    result = run_tool(ctx(), "list_domains", {"source": "nowhere"})
    assert result.data == {
        "error": "not_found",
        "kind": "source",
        "ref": "nowhere",
        "available": ["Rawabi Retail"],
    }


def test_default_model_is_the_fine_tuned_one_with_a_fallback() -> None:
    from app.modules.assistant.runtime import DEFAULT_MODEL, FALLBACK_MODEL, pick_model

    assert DEFAULT_MODEL == "mizan-assistant-ft:4b-q4km"
    assert FALLBACK_MODEL == "qwen3:8b"
    assert pick_model("iKhalid/ALLaM:7b", {"qwen3:8b"}) == "iKhalid/ALLaM:7b"  # explicit choice
    assert pick_model(None, None) == DEFAULT_MODEL  # Ollama unknown: keep the default
    assert pick_model(None, {DEFAULT_MODEL, FALLBACK_MODEL}) == DEFAULT_MODEL
    assert pick_model(None, {"qwen3:8b"}) == FALLBACK_MODEL  # fine-tuned weights not built here
    assert pick_model(None, {"qwen3:8b:latest"}) == FALLBACK_MODEL
    assert pick_model(None, set()) == DEFAULT_MODEL  # neither installed: report the default
