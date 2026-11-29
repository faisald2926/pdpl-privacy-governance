"""Facts for AI note drafts, taken only from the explore capabilities.

Each builder reads one object through `CatalogExploreQuery` or `RiskExploreQuery` and returns:

* `sheet`: the compact, value-free fact sheet the model sees (names, types, labels, counts;
  never sample values, raw or masked: the explore DTOs carry none);
* `names`: every table, column, system, domain, activity and label the draft may name;
* `numbers`: every number the draft may state (all numbers that appear in the sheet);
* `data`: structured facts for the deterministic template note.

The guards (`guards.py`) check a draft against `names` and `numbers`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from app.core.contracts.catalog import (
    CATALOG_QUERY,
    CatalogExploreQuery,
    ColumnDetail,
    DomainRef,
    RelationshipRef,
    TableRef,
)
from app.core.contracts.risk import (
    RISK_QUERY,
    ActivityRef,
    AssessmentDetail,
    RiskExploreQuery,
)
from app.core.i18n import LocalizedText

MAX_COLUMNS = 60
MAX_TABLES = 40
MAX_RELATIONSHIPS = 30
MAX_FACT_LINES = 40
FACT_BASES = frozenset({"declared", "ai_suggested", "specialist_confirmed", "observed", "rule"})
# A number as written in English or Arabic text (thousands separators, decimal point).
NUMBER = re.compile(r"\d{1,3}(?:[,٬]\d{3})+(?:[.٫]\d+)?|\d+(?:[.٫]\d+)?")


class FactsUnavailableError(Exception):
    """No facts: the capability is missing or the object is not found (`code` says which)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class DraftFacts:
    facts_key: str  # catalog.table | catalog.domain | catalog.source | risk.activity | ...
    subject: LocalizedText  # what the note is about, e.g. the table name
    lines: list[str] = field(default_factory=list)
    names: set[str] = field(default_factory=set)
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def sheet(self) -> str:
        return "\n".join(self.lines)

    @property
    def numbers(self) -> frozenset[str]:
        return frozenset(normalize_number(n) for n in NUMBER.findall(self.sheet))

    def add_names(self, *values: str | LocalizedText | None) -> None:
        for value in values:
            if value is None:
                continue
            texts = [value.en, value.ar] if isinstance(value, LocalizedText) else [value]
            for raw in texts:
                text = raw.strip()
                if text:
                    self.names.add(text)
                    if "." in text:  # "public.customers" may be named "customers"
                        self.names.add(text.rsplit(".", 1)[1])


def normalize_number(value: str) -> str:
    """`1200`, `1,200`, `١٢٠٠` and `1200.0` compare equal."""
    digits = value.translate(_ARABIC_DIGITS).replace(",", "").replace("٬", "").replace("٫", ".")
    whole, _, fraction = digits.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return f"{whole}.{fraction}" if fraction else whole


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _text(value: LocalizedText | None) -> str:
    if value is None:
        return ""
    return value.en if value.en == value.ar else f"{value.en} / {value.ar}"


def _list(values: Iterable[str]) -> str:
    items = [v for v in values if v]
    return ", ".join(items) if items else "none"


def _flatten(prefix: str, value: Any, out: list[tuple[str, str]]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), item, out)
    elif isinstance(value, list):
        rendered = [str(v) for v in value if not isinstance(v, (dict, list))]
        nested = [v for v in value if isinstance(v, (dict, list))]
        if rendered:
            out.append((prefix, ", ".join(rendered)))
        for i, item in enumerate(nested):
            _flatten(f"{prefix}[{i}]", item, out)
    elif value is not None and value != "":
        out.append((prefix, str(value)))


# ------------------------------------------------------------------ catalog


def _column_line(column: ColumnDetail) -> str:
    traits = [f"type {column.type_key or 'unknown'}", f"PDPL {column.pdpl_category}"]
    if column.special_flags:
        traits.append(f"flags {_list(column.special_flags)}")
    traits.append(f"NDMO {column.ndmo_level}")
    if column.is_primary_key:
        traits.append("primary key")
    if column.is_foreign_key:
        traits.append("foreign key")
    if column.identifier_strength not in ("", "none"):
        traits.append(f"identifier {column.identifier_strength}")
    traits.append(f"review {column.review_status}")
    if column.data_type:
        traits.append(f"SQL {column.data_type}")
    return f"- {column.column}: " + "; ".join(traits)


def _relationship_line(rel: RelationshipRef) -> str:
    how = "declared foreign key" if rel.declared else "inferred"
    return (
        f"- {rel.from_table}({_list(rel.from_columns)}) -> {rel.to_table}"
        f"({_list(rel.to_columns)}), {how}"
    )


def _table_domain(catalog: CatalogExploreQuery, table: TableRef) -> DomainRef | None:
    domains = catalog.domains(source_id=table.source_id, viewer_roles=None)
    by_table = next((d for d in domains if table.id in d.table_ids), None)
    return by_table or next((d for d in domains if d.key == table.domain), None)


def catalog_table(
    catalog: CatalogExploreQuery, table_id: str, roles: frozenset[str] | None
) -> DraftFacts:
    table = catalog.table(table_id, viewer_roles=roles)
    if table is None:
        raise FactsUnavailableError("object_missing")
    columns = catalog.columns(table_id=table_id, limit=MAX_COLUMNS, viewer_roles=roles)
    relationships = catalog.relationships(table_id=table_id, viewer_roles=roles)
    domain = _table_domain(catalog, table)

    facts = DraftFacts("catalog.table", LocalizedText(en=table.table, ar=table.table))
    facts.add_names(table.table, table.system, table.schema_name, table.subject)
    qualified = f"{table.schema_name}.{table.table}" if table.schema_name else table.table
    facts.add_names(qualified)
    lines = facts.lines
    lines.append(f'Object: table "{qualified}" in system "{table.system}"')
    if table.row_estimate is not None:
        lines.append(f"Estimated rows: {table.row_estimate}")
    lines.append(f"Data subject (whose rows these are): {table.subject}")
    lines.append(f"Highest PDPL category: {table.pdpl_max}; highest NDMO level: {table.ndmo_max}")
    lines.append(
        f"Columns: {table.column_count} in total, {table.personal_columns} personal, "
        f"{table.sensitive_columns} sensitive, {table.pending_review} pending review"
    )
    if domain is not None:
        lines.append(f"Domain: {_text(domain.name)}")
        facts.add_names(domain.name, domain.key)
    elif table.domain:
        lines.append(f"Domain: {table.domain}")
        facts.add_names(table.domain)
    if table.value_statement is not None:
        lines.append(f"Value statement: {_text(table.value_statement)}")
    if table.value_score is not None:
        lines.append(f"Value score: {table.value_score} of 100")
    if table.restrictions:
        lines.append(f"Restrictions: {_list(table.restrictions)}")
        facts.add_names(*table.restrictions)
    lines.append(f"Columns ({len(columns)} listed):")
    for column in columns:
        lines.append(_column_line(column))
        facts.add_names(column.column, column.type_key, *column.special_flags)
    shown = relationships[:MAX_RELATIONSHIPS]
    lines.append(f"Relationships ({len(shown)}):" if shown else "Relationships: none")
    for rel in shown:
        lines.append(_relationship_line(rel))
        facts.add_names(rel.from_table, rel.to_table, *rel.from_columns, *rel.to_columns)
    facts.data = {
        "table": table.model_dump(mode="json"),
        "qualified": qualified,
        "columns": [c.model_dump(mode="json", exclude={"reasons", "quality"}) for c in columns],
        "relationships": [r.model_dump(mode="json") for r in shown],
        "domain": domain.model_dump(mode="json") if domain else None,
    }
    return facts


def catalog_domain(
    catalog: CatalogExploreQuery, domain_id: str, roles: frozenset[str] | None
) -> DraftFacts:
    domain = next((d for d in catalog.domains(viewer_roles=roles) if d.id == domain_id), None)
    if domain is None:
        raise FactsUnavailableError("object_missing")
    tables = [
        t
        for t in catalog.tables(source_id=domain.source_id, viewer_roles=roles)
        if t.id in domain.table_ids
    ][:MAX_TABLES]
    facts = DraftFacts("catalog.domain", domain.name)
    facts.add_names(domain.name, domain.key, *domain.related_keys)
    lines = facts.lines
    lines.append(f"Object: data domain {_text(domain.name)} (key {domain.key})")
    if domain.description is not None:
        lines.append(f"Description: {_text(domain.description)}")
    lines.append(f"Basis of the grouping: {domain.basis.value}")
    lines.append(
        f"Tables: {len(domain.table_ids)}; personal columns {domain.personal}, "
        f"sensitive columns {domain.sensitive}"
    )
    if domain.related_keys:
        lines.append(f"Related domains: {_list(domain.related_keys)}")
    lines.append(f"Tables ({len(tables)} listed):")
    for table in tables:
        lines.append(
            f"- {table.table} (system {table.system}): PDPL max {table.pdpl_max}, "
            f"NDMO max {table.ndmo_max}, {table.personal_columns} personal and "
            f"{table.sensitive_columns} sensitive columns of {table.column_count}"
        )
        facts.add_names(table.table, table.system)
    facts.data = {
        "domain": domain.model_dump(mode="json"),
        "tables": [t.model_dump(mode="json") for t in tables],
    }
    return facts


def catalog_source(
    catalog: CatalogExploreQuery, source_id: str, roles: frozenset[str] | None
) -> DraftFacts:
    source = next((s for s in catalog.sources(viewer_roles=roles) if s.id == source_id), None)
    if source is None:
        raise FactsUnavailableError("object_missing")
    tables = catalog.tables(source_id=source_id, viewer_roles=roles)
    domains = catalog.domains(source_id=source_id, viewer_roles=roles)
    facts = DraftFacts("catalog.source", LocalizedText(en=source.name, ar=source.name))
    facts.add_names(source.name)
    lines = facts.lines
    lines.append(f'Object: source system "{source.name}" ({source.kind})')
    if source.owner:
        lines.append(f"Owner: {source.owner}")
    if source.business_description:
        lines.append(f"Business description: {source.business_description}")
    if source.environment:
        lines.append(f"Environment: {source.environment}")
    if source.access_limits:
        lines.append(f"Access limits: {source.access_limits}")
    read_only = {True: "verified", False: "NOT read-only", None: "not verified"}[source.read_only]
    lines.append(f"Connection: {source.connection_status}; read-only: {read_only}")
    lines.append(
        f"Catalog: {source.tables} tables, {source.columns} columns, {source.personal} personal, "
        f"{source.sensitive} sensitive, {source.pending_review} pending review"
    )
    if domains:
        lines.append("Domains: " + _list(_text(d.name) for d in domains))
        for d in domains:
            facts.add_names(d.name, d.key)
    ranked = sorted(tables, key=lambda t: (-t.sensitive_columns, -t.personal_columns, t.table))
    lines.append(f"Tables with the most personal data ({min(len(ranked), MAX_TABLES)} listed):")
    for table in ranked[:MAX_TABLES]:
        lines.append(
            f"- {table.table}: PDPL max {table.pdpl_max}, {table.personal_columns} personal, "
            f"{table.sensitive_columns} sensitive"
        )
        facts.add_names(table.table)
    facts.data = {
        "source": source.model_dump(mode="json"),
        "tables": [t.model_dump(mode="json") for t in ranked[:MAX_TABLES]],
        "domains": [d.model_dump(mode="json") for d in domains],
    }
    return facts


# ------------------------------------------------------------------ risk


def _activity_lines(facts: DraftFacts, activity: ActivityRef) -> None:
    lines = facts.lines
    facts.add_names(activity.name, activity.key, activity.owner, activity.department)
    facts.add_names(*activity.systems, *activity.internal_recipients, *activity.security_measures)
    lines.append(f"Object: processing activity {_text(activity.name)} (key {activity.key})")
    if activity.purpose is not None:
        lines.append(f"Purpose: {_text(activity.purpose)}")
    if activity.description is not None:
        lines.append(f"Description: {_text(activity.description)}")
    if activity.owner:
        lines.append(f"Owner: {activity.owner}")
    lines.append(f"Systems: {_list(activity.systems)}")
    lines.append(f"Internal recipients: {_list(activity.internal_recipients)}")
    lines.append(f"Security measures: {_list(activity.security_measures)}")
    flat: list[tuple[str, str]] = []
    _flatten("", activity.facts, flat)
    confirmed: list[tuple[str, str, str]] = []
    unconfirmed: list[str] = []
    for path, value in flat:
        basis = activity.fact_basis.get(path) or activity.fact_basis.get(path.split(".")[0])
        if basis == "ai_suggested":
            unconfirmed.append(path)  # an AI suggestion is not a fact: its value is left out
        else:
            # Only the basis word: anything else (times, names) would widen what a draft may say.
            confirmed.append((path, value, f" [{basis}]" if basis in FACT_BASES else ""))
    if confirmed:
        lines.append("Declared facts (path: value [basis]):")
        lines.extend(f"- {p}: {v}{shown}" for p, v, shown in confirmed[:MAX_FACT_LINES])
    if unconfirmed:
        lines.append(f"Unconfirmed AI suggestions (not facts yet): {_list(unconfirmed)}")
    sensitive = [e for e in activity.elements if e.pdpl_category == "sensitive"]
    lines.append(
        f"Personal data elements: {len(activity.elements)} in total, {len(sensitive)} sensitive"
    )
    for element in activity.elements[:MAX_COLUMNS]:
        where = (
            f" from {element.table}.{element.column}" if element.table and element.column else ""
        )
        flags = f", flags {_list(element.flags)}" if element.flags else ""
        lines.append(
            f"- {element.label}: type {element.type_key}, PDPL {element.pdpl_category}"
            f"{flags}{where} [{element.basis}]"
        )
        facts.add_names(element.label, element.type_key, element.table, element.column)
        facts.add_names(element.system, *element.flags)


def _assessment_lines(facts: DraftFacts, detail: AssessmentDetail) -> None:
    lines = facts.lines
    facts.add_names(detail.title, detail.name)
    lines.append(
        f"Assessment: status {detail.status}, version {detail.version or 0}, "
        f"inherent level {detail.inherent_level or 'unknown'}, "
        f"residual level {detail.residual_level or 'unknown'}, "
        f"DPIA required {'yes' if detail.dpia_required else 'no'}"
    )
    if detail.review_priority:
        lines.append(f"Review priority: {detail.review_priority}")
    if detail.stale or detail.needs_re_review:
        lines.append("The approval is out of date: inputs changed since it was approved")
    if detail.dpia_triggers:
        lines.append(f"DPIA triggers: {_list(detail.dpia_triggers)}")
        facts.add_names(*detail.dpia_triggers)
    if detail.missing_facts:
        lines.append(f"Missing facts: {_list(detail.missing_facts)}")
        facts.add_names(*detail.missing_facts)
    if detail.explanation is not None:
        lines.append(f"Explanation: {_text(detail.explanation)}")
    for risk in detail.risks[:12]:
        lines.append(
            f"- Risk {_text(risk.title)}: inherent {risk.inherent_level or 'unknown'}, "
            f"residual {risk.residual_level or 'unknown'}"
        )
        facts.add_names(risk.title, risk.key)
    for assumption in detail.assumptions[:8]:
        lines.append(f"- Assumption: {_text(assumption)}")
    lines.append(f"Mitigations ({len(detail.mitigations)}):")
    for mitigation in detail.mitigations[:20]:
        due = f", due {mitigation.due_date.isoformat()}" if mitigation.due_date else ""
        evidence = "evidence attached" if mitigation.evidenced else "no evidence"
        lines.append(f"- {_text(mitigation.title)}: {mitigation.status}, {evidence}{due}")
        facts.add_names(mitigation.title, mitigation.rule_id, mitigation.owner)


def risk_activity(risk: RiskExploreQuery, activity_id: str) -> DraftFacts:
    activity = risk.activity(activity_id)
    if activity is None:
        raise FactsUnavailableError("object_missing")
    facts = DraftFacts("risk.activity", activity.name)
    _activity_lines(facts, activity)
    detail = risk.assessment_detail(activity.assessment_id) if activity.assessment_id else None
    if detail is not None:
        _assessment_lines(facts, detail)
    else:
        facts.lines.append("Assessment: none yet")
    facts.data = {
        "activity": activity.model_dump(mode="json"),
        "assessment": detail.model_dump(mode="json") if detail else None,
    }
    return facts


def risk_assessment(risk: RiskExploreQuery, assessment_id: str) -> DraftFacts:
    detail = risk.assessment_detail(assessment_id)
    if detail is None:
        raise FactsUnavailableError("object_missing")
    activity = risk.activity(detail.activity_id) if detail.activity_id else None
    subject = detail.name or LocalizedText(en=detail.title, ar=detail.title)
    facts = DraftFacts("risk.assessment", subject)
    if activity is not None:
        _activity_lines(facts, activity)
    _assessment_lines(facts, detail)
    facts.data = {
        "activity": activity.model_dump(mode="json") if activity else None,
        "assessment": detail.model_dump(mode="json"),
    }
    return facts


# ------------------------------------------------------------------ dispatch

FACT_KEYS = (
    "catalog.table",
    "catalog.domain",
    "catalog.source",
    "risk.activity",
    "risk.assessment",
)


def gather_facts(
    facts_key: str,
    object_id: str,
    capability: Callable[[str], object | None],
    roles: frozenset[str] | None,
) -> DraftFacts:
    """Build the facts for `facts_key` through the capabilities (raises FactsUnavailableError)."""
    if facts_key.startswith("catalog."):
        catalog = capability(CATALOG_QUERY)
        if not isinstance(catalog, CatalogExploreQuery):
            raise FactsUnavailableError("capability_missing")
        builders = {
            "catalog.table": catalog_table,
            "catalog.domain": catalog_domain,
            "catalog.source": catalog_source,
        }
        builder = builders.get(facts_key)
        if builder is None:
            raise FactsUnavailableError("unknown_facts")
        return builder(catalog, object_id, roles)
    if facts_key.startswith("risk."):
        risk = capability(RISK_QUERY)
        if not isinstance(risk, RiskExploreQuery):
            raise FactsUnavailableError("capability_missing")
        if facts_key == "risk.activity":
            return risk_activity(risk, object_id)
        if facts_key == "risk.assessment":
            return risk_assessment(risk, object_id)
    raise FactsUnavailableError("unknown_facts")
