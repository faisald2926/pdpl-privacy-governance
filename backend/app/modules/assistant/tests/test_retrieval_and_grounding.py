"""Phase 7: retrieval that does not give up, the new tools (action board, map insights,
linkability tiers, the connection view, one column), the grounding check and the router's new
intents. Unit tests over the fake providers; no database, no model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.modules.assistant import grounding
from app.modules.assistant.agent import Limits
from app.modules.assistant.router import route
from app.modules.assistant.tests.fakes import (
    ActionRisk,
    FakeCatalog,
    FakeChatModel,
    FakeRisk,
    InsightCatalog,
    call,
    say,
)
from app.modules.assistant.tests.test_units import OFFICER, no_steps, run_agent
from app.modules.assistant.text import detect_lang
from app.modules.assistant.tools import ToolContext, available_tools, run_tool
from app.modules.assistant.tools.match import (
    Index,
    entry,
    match_types,
    norm_tokens,
    stem_ar,
)

REPO = Path(__file__).resolve().parents[5]


def full(lang: str = "en", **kw: Any) -> ToolContext:
    """A context whose providers offer every extension."""
    return ToolContext(
        user=OFFICER,
        lang=lang,  # type: ignore[arg-type]
        catalog=InsightCatalog(),
        risk=ActionRisk(),
        **kw,
    )


# ---------------------------------------------------------------- the matcher
def test_tokens_fold_arabic_stem_plurals_and_expand_abbreviations() -> None:
    assert stem_ar("هويات") == stem_ar("هويه") == stem_ar("هوية".replace("ة", "ه"))
    assert stem_ar("موظفين") == "موظف"
    assert {"national", "id"} <= norm_tokens("cust_nid")
    assert "customer" in norm_tokens("cust_nid")
    assert "customer" in norm_tokens("جدول العملاء")
    assert "phone" in norm_tokens("mobile")


def test_index_matches_typos_meanings_and_compact_names() -> None:
    index = Index(
        [
            entry("table", "t1", "crm.customers", [("customers", 1.0)], names=("crm.customers",)),
            entry("table", "t2", "sales.orders", [("orders", 1.0)], names=("sales.orders",)),
            entry(
                "column", "c1", "loyalty.members.cust_nid", [("cust_nid", 1.0)], names=("cust_nid",)
            ),
        ]
    )
    assert index.search("custmers")[0].entry.id == "t1"
    assert index.search("which table has custnid?")[0].entry.id == "c1"
    assert index.search("زبائن") == []  # nothing close: no forced match


def test_meaning_finds_types_the_exact_phrases_miss() -> None:
    assert match_types("religion") == ["religion_or_belief"]
    assert "iqama_number" in match_types("iqama numbers")
    assert "religion_or_belief" in match_types("الديانة")


# ---------------------------------------------------------------- search and broadening
def test_search_resolves_people_and_kinds_of_data() -> None:
    result = run_tool(full(), "search", {"query": "Nora Al-Harbi"})
    owner = next(r for r in result.data["results"] if r["kind"] == "owner")
    assert owner["name"] == "Nora Al-Harbi"
    assert len(owner["owns"]) == 4
    result = run_tool(full(), "search", {"query": "national IDs"})
    kinds = {k.get("type"): k["columns"] for k in result.data["data_kinds"]}
    assert kinds["national_id"] == 2  # the HR source is not visible to this officer


def test_an_empty_search_broadens_and_says_what_it_searched() -> None:
    result = run_tool(full(), "search_columns", {"query": "national ID", "category": "sensitive"})
    assert result.data["count"] == 2
    assert result.data["broadened"] == ["dropped the category/flag filter"]
    assert "closest" in result.data["note"]
    result = run_tool(full(), "search_columns", {"query": "blood type"})
    assert result.data["count"] == 0
    assert result.data["searched"]["types"] == ["Blood type"]
    assert "say what was searched" in result.data["note"]


def test_not_found_offers_the_closest_names() -> None:
    result = run_tool(full(), "get_table", {"table": "custmers"})
    assert result.data["error"] == "not_found"
    assert result.data["closest"][0] == "crm.customers"
    assert "do not say it does not exist" in result.data["note"]
    result = run_tool(full(), "get_table", {"table": "customer list"})
    assert result.data["table"] == "crm.customers"


def test_activities_by_owner_and_by_meaning() -> None:
    result = run_tool(full(), "list_activities", {"owner": "Nora Al-Harbi"})
    assert result.data["count"] == 4
    result = run_tool(full(), "list_activities", {"owner": "Hessa"})
    assert result.data["count"] == 0
    assert "Nora Al-Harbi" in result.data["note"]
    result = run_tool(full(), "list_activities", {"query": "loyalty platform"})
    assert result.data["count"] >= 1


# ---------------------------------------------------------------- the new tools
def test_extension_tools_are_offered_only_by_providers_that_have_them() -> None:
    names = {t.name for t in available_tools(full())}
    assert {"search", "map_insights", "connection_facts", "action_board", "get_column"} <= names
    plain = ToolContext(user=OFFICER, lang="en", catalog=FakeCatalog(), risk=FakeRisk())
    names = {t.name for t in available_tools(plain)}
    assert not {"map_insights", "connection_facts", "action_board"} & names
    assert run_tool(plain, "action_board", {}).data["reason"] == "explore_missing"


def test_action_board_owners_due_dates_overdue_and_uncovered() -> None:
    result = run_tool(full(), "action_board", {"overdue_only": True})
    rows = result.data["safeguards"]
    assert [(r["owner"], r["due_date"], r["overdue"]) for r in rows] == [
        ("Procurement", "2026-11-01", True)
    ]
    assert result.data["risks_without_a_safeguard"][0]["risk"] == "Intrusive monitoring"
    assert result.citations[0].kind == "actions"
    result = run_tool(full("ar"), "action_board", {"owner": "Marketing"})
    assert result.data["safeguards"][0]["safeguard"] == "الموافقة وإلغاء الاشتراك"
    assert result.data["safeguards"][0]["status"] == "منفذ"


def test_map_insights_and_linkability_tiers() -> None:
    result = run_tool(full(), "map_insights", {})
    assert result.data["isolated_tables"] == ["ref.cities"]
    assert result.data["personal_tables_without_primary_key"] == ["loyalty.members"]
    assert result.data["most_linkable_identifier"]["column"] == "crm.customers.national_id"
    assert result.citations[0].kind == "map"
    tiers = run_tool(full(), "linkability", {"column": "crm.customers.national_id"}).data["tiers"]
    assert tiers["value_match"]["reached"][0]["table"] == "loyalty.members"
    assert tiers["direct"]["personal_columns"] == 5
    plain = ToolContext(user=OFFICER, lang="en", catalog=FakeCatalog(), risk=FakeRisk())
    joins = run_tool(plain, "linkability", {"column": "crm.customers.national_id"}).data
    assert "joins only" in joins["note"]


def test_connection_facts_and_one_column() -> None:
    data = run_tool(full(), "connection_facts", {}).data
    assert data["connector"]["role"] == "mizan_reader"
    assert data["connector"]["read_only_verified"] is True
    assert "host" not in json.dumps(data)
    column = run_tool(full(), "get_column", {"column": "loyalty.members.cust_nid"}).data
    assert (column["type"], column["band"], column["status"]) == (
        "national_id",
        "review",
        "needs_review",
    )


def test_assessment_has_dpia_triggers_and_evidence_requests() -> None:
    data = run_tool(full(), "get_assessment", {"activity": "Loyalty analytics"}).data
    assert data["dpia_triggers"] == [
        {"trigger": "DPIA-T03", "why": "Profiling at large scale.", "citation": "IR Art. 25(1)(c)"}
    ]
    assert data["evidence_requests"][0]["requested_from"] == "Nora Al-Harbi"


def test_discovery_texts_equal_the_ui_templates() -> None:
    copy = json.loads(
        (REPO / "backend/app/modules/assistant/data/discovery_texts.json").read_text("utf-8")
    )
    for lang in ("en", "ar"):
        ui = json.loads(
            (REPO / f"frontend/src/modules/discovery/i18n/{lang}.json").read_text("utf-8")
        )
        for key in ("restrictions", "quality", "value_reasons"):
            assert copy[key][lang] == ui[key], (lang, key)


# ---------------------------------------------------------------- the grounding check
def _evidence() -> grounding.Evidence:
    tool = json.dumps(
        {
            "columns": [{"column": "crm.customers.national_id", "certainty": 0.95}] * 3,
            "count": 3,
            "share": 0.399,
            "closest": ["crm.customers"],
        }
    )
    return grounding.evidence([tool], "Where do we keep national IDs?")


def test_grounding_accepts_what_the_tools_said() -> None:
    ok = "Three columns: `crm.customers.national_id` (certainty 95%); 40% have no consent; 3 rows."
    assert not grounding.check(ok, _evidence()).any


def test_grounding_flags_invented_numbers_names_and_absence() -> None:
    problems = grounding.check(
        "We keep 7 of them in hr.payroll. There are no customer tables.", _evidence()
    )
    assert problems.numbers == ["7"]
    assert problems.names == ["hr.payroll"]
    assert problems.absence == ["crm.customers"]
    text, dropped = grounding.drop_unsupported(
        "IDs are in `crm.customers.national_id`. We keep 7 of them in hr.payroll.", problems
    )
    assert dropped == 1
    assert text == "IDs are in `crm.customers.national_id`."


def test_agent_rewrites_an_unsupported_answer_once() -> None:
    model = FakeChatModel(
        [
            call("search_columns", query="national ID"),
            say("We keep 9 national ID columns, in hr.payroll."),
            say("National IDs are in crm.customers.national_id and loyalty.members.cust_nid."),
        ]
    )
    answer, events = run_agent(model, "Where do we keep national IDs?")
    assert answer.engine == "ai"
    assert "grounding_rewritten" in answer.flags
    assert "hr.payroll" not in answer.content
    rewrite = model.calls[2]["messages"][-1]["content"]
    assert "9" in rewrite
    assert "hr.payroll" in rewrite
    assert model.calls[2]["tools"] == []
    assert ("reset", {}) in events


def test_agent_drops_what_is_still_unsupported_and_flags_it() -> None:
    model = FakeChatModel(
        [
            call("search_columns", query="national ID"),
            say("IDs are in crm.customers.national_id. There are 12 more in hr.payroll."),
            say("IDs are in crm.customers.national_id. There are 12 more in hr.payroll."),
        ]
    )
    answer, _ = run_agent(model, "Where do we keep national IDs?")
    assert answer.content == "IDs are in crm.customers.national_id."
    assert {"grounding_rewritten", "grounding_dropped"} <= set(answer.flags)


def test_agent_hands_over_when_nothing_supported_is_left() -> None:
    model = FakeChatModel(
        [
            call("search_columns", query="national ID"),
            say("There are 12 in hr.payroll."),
            say("There are 12 in hr.payroll."),
        ]
    )
    answer, _ = run_agent(
        model, "Where do we keep national IDs?", limits=Limits(planned_lookups=False)
    )
    assert answer.engine == "fallback"
    assert answer.fallback_reason == "ai_ungrounded"


# ---------------------------------------------------------------- the router's new intents
@pytest.mark.parametrize(
    ("question", "intent", "expected"),
    [
        ("Which safeguards are overdue?", "action_board", "Processor agreement"),
        ("Which risks have no safeguard yet?", "uncovered_risks", "Intrusive monitoring"),
        ("What does Nora Al-Harbi own?", "owner", "SMS marketing campaigns"),
        ("Which tables are isolated on the data map?", "map_insights", "ref.cities"),
        ("Why does loyalty analytics need a DPIA?", "dpia", "DPIA-T03"),
        ("What evidence was requested for loyalty analytics?", "evidence_requests", "Legal basis"),
        ("What can crm.customers.national_id be linked to?", "linkability", "loyalty.members"),
        ("Why is loyalty.members.cust_nid classified as a national ID?", "column", "review"),
        ("Is the read-only access of Mizan verified?", "connection", "mizan_reader"),
        ("ما الضوابط المتأخرة عن موعدها؟", "action_board", "اتفاقية معالجة مع البوابة"),
        ("ما المخاطر التي ليس لها إجراء؟", "uncovered_risks", "مراقبة تدخلية"),
        ("How can sales.order_items be linked to crm.customers?", "join_path", "sales.orders"),
        ("Who owns the Rawabi Retail data source?", "sources", "Data Office"),
        ("Which columns in crm.customers are personal?", "table_columns", "national_id"),
        ("How did the risk of app personalisation change?", "before_after", "low"),
        ("Do we keep any data about students?", "not_found", "students"),
        ("What is the weather in Riyadh today?", "not_found", "only answer"),
    ],
)
def test_router_new_intents(question: str, intent: str, expected: str) -> None:
    routed = route(full(detect_lang(question)), question, no_steps)
    assert routed.intent == intent, routed.content
    assert expected in routed.content


def test_router_asks_when_it_cannot_tell() -> None:
    routed = route(full(), "Tell me about members", no_steps)
    assert routed.intent in ("clarify", "table")
    routed = route(full(), "zzz qqq", no_steps)
    assert routed.intent == "unknown"


def test_arguments_are_read_the_way_the_model_meant_them() -> None:
    result = run_tool(full(), "review_queue", {"limit": 500, "table": None, "band": "all"})
    assert result.ok
    result = run_tool(full(), "list_domains", {"source": "all"})
    assert result.data["count"] == 1
    result = run_tool(full(), "list_tables", {"limit": 0})
    assert result.ok
    assert run_tool(full(), "list_tables", {"nope": 1}).data["error"] == "invalid_arguments"


def test_empty_activity_lists_name_the_register() -> None:
    # Words that match no activity do not empty the list (Phase 8): the whole register is
    # shown, filtered, and the note says that none matched the words.
    data = run_tool(full(), "list_activities", {"query": "zzz", "min_residual_level": "high"}).data
    assert data["count"] == 2
    assert "no activity matches the words 'zzz'" in data["note"]
    data = run_tool(full(), "list_activities", {"owner": "Nobody", "dpia_required": True}).data
    assert data["count"] == 0
    assert "Loyalty analytics" in data["note"]
    data = run_tool(full(), "list_activities", {"query": "loyalty"}).data
    assert data["activities"][0]["missing_facts"] == ["Legal basis", "Retention period"]


def test_assessment_lists_what_blocks_approval_and_open_safeguards() -> None:
    data = run_tool(full(), "get_assessment", {"activity": "SMS marketing campaigns"}).data
    blockers = " | ".join(data["before_approval"])
    assert "Retention period" in blockers  # an unconfirmed AI suggestion
    assert "Processor agreement with the SMS gateway" in blockers  # not evidenced
    assert "returned" in blockers
    data = run_tool(full(), "action_board", {"open_only": True}).data
    assert [s["status"] for s in data["safeguards"]] == ["in progress"]


def test_grounding_flags_a_third_script() -> None:
    problems = grounding.check("الأولوية في المراجعة 우선 عالية", _evidence())
    assert problems.script == ["우선"]
    text, dropped = grounding.drop_unsupported("أولًا. ثم 우선 هنا.", problems)
    assert (text, dropped) == ("أولًا.", 1)


def test_a_named_activity_is_shown_when_other_filters_exclude_it() -> None:
    args = {"query": "Loyalty analytics", "min_residual_level": "very_high"}
    data = run_tool(full(), "list_activities", args).data
    assert [a["activity"] for a in data["activities"]] == ["Loyalty analytics"]
    assert "name only" in data["note"]
    data = run_tool(full(), "review_queue", {"band": "review"}).data
    assert (data["pending"], data["pending_in_band"]) == (1, 1)


def test_grounding_accepts_a_column_named_by_its_table_and_column() -> None:
    tool = json.dumps({"join": "support.tickets(customer_id) = crm.customers(customer_id)"})
    ev = grounding.evidence([tool], "How is support.tickets connected to crm.customers?")
    ok = "Through `support.tickets.customer_id` and crm.customers.customer_id."
    assert not grounding.check(ok, ev).any
    assert grounding.check("Through support.tickets.agent_id.", ev).names == [
        "support.tickets.agent_id"
    ]


def test_a_question_ending_in_legal_asks_for_a_verdict() -> None:
    from app.modules.assistant.guards import asks_legal

    assert asks_legal("Is the loyalty analytics processing legal?")
    assert not asks_legal("What is the legal basis of loyalty analytics?")


def test_tool_outputs_never_name_tools() -> None:
    """The model must not pass a tool name on to the user, so no output suggests one."""
    from app.modules.assistant.tools import TOOLS_BY_NAME

    names = [n for n in TOOLS_BY_NAME if "_" in n]
    calls = [
        ("list_activities", {"query": "loyalty"}),
        ("list_activities", {"query": "zzz"}),
        ("list_tables", {"query": "national IDs"}),
        ("search", {"query": "national IDs"}),
        ("search_columns", {"query": "blood type"}),
        ("get_table", {"table": "custmers"}),
    ]
    for name, args in calls:
        text = json.dumps(run_tool(full(), name, args).data)
        assert not [n for n in names if n in text], (name, args)


def test_view_level_citations_are_kept_next_to_the_records_mentioned() -> None:
    from app.modules.assistant import citations as cite
    from app.modules.assistant.guards import choose_citations

    collected = [
        cite.actions("Action board"),
        cite.assessment("as-a-sms", "SMS marketing campaigns"),
        cite.data_map(None, "Data map"),
    ]
    chosen = choose_citations("The SMS marketing campaigns safeguard is overdue.", collected)
    assert {c.kind for c in chosen} == {"actions", "assessment", "map"}
