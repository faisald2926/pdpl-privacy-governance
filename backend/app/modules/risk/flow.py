"""Data-flow map of one processing activity (activity page, tab `flow`).

How personal data moves through the activity, left to right: data subjects -> collection
sources -> data elements (grouped by taxonomy domain) -> systems -> purpose and legal basis ->
recipients -> destination countries -> retention. The engine's present factors are anchored on
the nodes and edges they come from; a fact the engine does not know becomes a dashed `unknown`
node that lists the factors it counts as present (RISK-P-001: missing information never lowers
risk); safeguards are attached to the factors (or stages) they address.

Pure: it reads what `views.activity_flow` loads and never touches the database. The layout is
the browser's (ELK); this module only decides what is drawn and why.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.ai.types import Basis
from app.core.i18n import LocalizedText
from app.modules.risk import jsonlogic
from app.modules.risk.engine import (
    DISCLOSURE_ROLES,
    INDIRECT_SOURCES,
    MARKETING_PURPOSES,
    PROCESSOR_ROLES,
    EngineResult,
    FactorKind,
)
from app.modules.risk.explain import THEMES_BY_KEY, FactorView, weakest
from app.modules.risk.rules import Citation, RiskRules
from app.modules.risk.taxonomy import Taxonomy

Stage = Literal[
    "subjects", "sources", "data", "systems", "purpose", "recipients", "countries", "retention"
]
STAGES: tuple[Stage, ...] = (
    "subjects",
    "sources",
    "data",
    "systems",
    "purpose",
    "recipients",
    "countries",
    "retention",
)
NodeState = Literal["known", "unknown", "suggested", "none"]
HOME_COUNTRY = "SA"

# Where an unanswered fact is drawn (the stage it belongs to).
FACT_STAGE: Mapping[str, Stage] = {
    "data_subject_categories": "subjects",
    "data_subjects_count": "subjects",
    "collection_sources": "sources",
    "links_datasets_from_different_sources": "sources",
    "data_categories": "data",
    "new_technology": "systems",
    "purpose": "purpose",
    "purpose_category": "purpose",
    "legal_basis": "purpose",
    "profiling": "purpose",
    "automated_decisions": "purpose",
    "continuous_monitoring": "purpose",
    "access_scope": "purpose",
    "serious_harm_likely": "purpose",
    "recipients": "recipients",
    "transfers_outside_ksa": "countries",
    "retention_period": "retention",
}
PROCESSING_FACTS: tuple[str, ...] = (
    "profiling",
    "automated_decisions",
    "continuous_monitoring",
    "access_scope",
    "serious_harm_likely",
)

# Which factors each catalogue safeguard addresses, and the stage it acts on when none of them
# is present. A platform mapping read from the rules' `applies_if` conditions and the risk themes
# (explain.RISK_THEMES); a safeguard lowers risk only when evidenced (RISK-P-003).
MITIGATION_TARGETS: Mapping[str, tuple[tuple[str, ...], Stage]] = {
    "MIT-TRANSFER-SAFEGUARDS": (("LIK-03",), "countries"),
    "MIT-PROCESSOR-CONTRACT": (("LIK-02",), "recipients"),
    "MIT-CONSENT-OPTOUT": (("LIK-09",), "purpose"),
    "MIT-HUMAN-REVIEW": (("SEV-A2", "DPIA-T06"), "purpose"),
    "MIT-ACCESS-CONTROL": (("LIK-10",), "systems"),
    "MIT-PSEUDONYMISATION": (("@severity_floors",), "data"),
    "MIT-RETENTION-AUTOMATION": ((), "retention"),
    "MIT-ENCRYPTION": ((), "systems"),
    "MIT-BREACH-READINESS": ((), "systems"),
}


class FlowElement(BaseModel):
    id: uuid.UUID
    label: str
    type_key: str
    type_label: LocalizedText | None
    pdpl_category: str
    flags: list[str]
    basis: Basis
    # A real catalog id (Discovery's column); synthetic `demo:` ids are left out.
    catalog_element_id: str | None
    system: str | None
    table: str | None
    column: str | None


class FlowNode(BaseModel):
    id: str
    stage: Stage
    kind: str  # subject|volume|source|data_group|system|catalog_source|purpose|processing|
    #            recipient|country|retention|unknown|none
    value: Any = None
    label: LocalizedText | None = None
    state: NodeState = "known"
    basis: Basis | None = None
    model: str | None = None  # the AI model behind a suggested answer
    fact_paths: list[str] = Field(default_factory=list)
    role: str | None = None  # recipients: internal | processor | third_party
    country: str | None = None
    cross_border: bool = False
    sensitive: bool = False
    flags: list[str] = Field(default_factory=list)
    elements: list[FlowElement] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    factor_ids: list[str] = Field(default_factory=list)  # present factors anchored here
    assumed_factor_ids: list[str] = Field(default_factory=list)  # counted as present: unknown
    required: bool = False
    blocks_final: bool = False
    open_request_id: uuid.UUID | None = None
    mitigation_ids: list[str] = Field(default_factory=list)


class FlowEdge(BaseModel):
    id: str
    source: str
    target: str
    cross_border: bool = False
    unknown: bool = False
    factor_ids: list[str] = Field(default_factory=list)


class FlowFactor(BaseModel):
    id: str
    kind: FactorKind
    assumed: bool
    basis: Basis
    explanation: LocalizedText
    citation: Citation
    level: int | None = None
    add: int | None = None
    points: int | None = None
    node_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)
    mitigation_ids: list[str] = Field(default_factory=list)


class FlowMitigation(BaseModel):
    id: str
    rule_id: str | None
    title: LocalizedText
    status: str
    owner: str
    due_date: date | None
    overdue: bool
    evidenced: bool
    applied: bool
    ignored_reason: str | None
    reduces: str | None
    amount: int | None
    factor_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)


class FlowMissing(BaseModel):
    path: str
    label: LocalizedText
    state: Literal["missing", "unconfirmed"]
    required: bool
    node_id: str | None
    assumed_factor_ids: list[str]
    open_request_id: uuid.UUID | None


class FlowGraph(BaseModel):
    nodes: list[FlowNode]
    edges: list[FlowEdge]
    factors: list[FlowFactor]
    mitigations: list[FlowMitigation]
    missing: list[FlowMissing]


class MitigationInfo(BaseModel):
    """What the map needs about one recorded safeguard (from views.MitigationOut)."""

    id: uuid.UUID
    rule_id: str | None
    title: LocalizedText
    status: str
    owner: str
    due_date: date | None
    overdue: bool
    evidenced: bool
    applied: bool
    ignored_reason: str | None
    reduces: str | None
    amount: int | None
    risk_keys: list[str]


class ElementInfo(BaseModel):
    id: uuid.UUID
    label: str
    type_key: str
    pdpl_category: str
    flags: list[str]
    basis: Basis
    catalog_element_id: str | None
    system: str | None
    table: str | None
    column: str | None


class FlowInput(BaseModel):
    """Everything the builder reads, already loaded."""

    answers: dict[str, Any]  # the stored answers (AI suggestions included)
    engine_facts: dict[str, Any]  # what the engine saw (suggestions left out)
    fact_basis: dict[str, Basis]
    fact_models: dict[str, str]
    purpose: LocalizedText | None
    systems: list[str]
    internal_recipients: list[str]
    elements: list[ElementInfo]
    mitigations: list[MitigationInfo]
    open_requests: dict[str, uuid.UUID]  # fact path -> open evidence request
    unconfirmed: list[str]  # required facts resting on an unconfirmed AI suggestion
    labels: dict[str, LocalizedText]


def _is_catalog_id(value: str | None) -> bool:
    return bool(value) and not str(value).startswith("demo:")


class _Builder:
    def __init__(
        self, data: FlowInput, result: EngineResult, rules: RiskRules, tax: Taxonomy
    ) -> None:
        self.data = data
        self.result = result
        self.rules = rules
        self.tax = tax
        self.nodes: dict[str, FlowNode] = {}
        self.edges: dict[str, FlowEdge] = {}
        self.required = {f.path for f in rules.required_facts}
        self.missing = set(result.missing_fields) | set(data.unconfirmed)
        self.main = "purpose"  # the purpose node (or its unknown placeholder)

    # ------------------------------------------------------------------ helpers
    def state(self, path: str) -> NodeState:
        """known; unknown to the engine; or answered by an unconfirmed AI suggestion."""
        if path == "data_categories":
            if not self.data.elements:
                return "unknown"
            return "known" if "data_categories" in self.data.engine_facts else "suggested"
        if path == "purpose":
            return "known" if self.data.engine_facts.get("purpose") else "unknown"
        raw = self.data.answers.get(path)
        if raw is not None and self.data.fact_basis.get(path) == Basis.AI_SUGGESTED:
            return "suggested"
        # Unanswered, or answered in a way that leaves it missing (legal basis "undetermined").
        if raw is None or path in self.result.missing_fields:
            return "unknown"
        return "known"

    def basis(self, path: str) -> Basis | None:
        if path == "data_categories":
            return weakest(e.basis for e in self.data.elements)
        return self.data.fact_basis.get(path, Basis.DECLARED)

    def add(self, node: FlowNode) -> FlowNode:
        paths = node.fact_paths
        if node.state in ("unknown", "suggested"):
            node.required = any(p in self.required for p in paths)
            node.blocks_final = any(p in self.missing for p in paths)
        node.open_request_id = next(
            (self.data.open_requests[p] for p in paths if p in self.data.open_requests), None
        )
        if node.state == "suggested":
            node.model = next(
                (self.data.fact_models[p] for p in paths if p in self.data.fact_models), None
            )
        self.nodes[node.id] = node
        return node

    def placeholder(self, path: str, *, label: LocalizedText | None = None) -> FlowNode:
        state = self.state(path)
        value = self.data.answers.get(path) if state == "suggested" else None
        return self.add(
            FlowNode(
                id=f"unknown:{path}",
                stage=FACT_STAGE[path],
                kind="unknown",
                value=value,
                label=label or self.data.labels.get(path, LocalizedText(en=path, ar=path)),
                state="unknown" if state == "known" else state,
                fact_paths=[path],
            )
        )

    def link(self, source: str, target: str) -> None:
        if source not in self.nodes or target not in self.nodes or source == target:
            return
        edge_id = f"{source}->{target}"
        if edge_id in self.edges:
            return
        src, tgt = self.nodes[source], self.nodes[target]
        self.edges[edge_id] = FlowEdge(
            id=edge_id,
            source=source,
            target=target,
            cross_border=tgt.kind == "country" and tgt.cross_border,
            unknown=src.state in ("unknown", "suggested") or tgt.state in ("unknown", "suggested"),
        )

    def stage_ids(self, stage: Stage, *, flow_only: bool = True) -> list[str]:
        """Node ids of a stage; `flow_only` leaves out property boxes (volume, processing...)."""
        props = {"volume", "processing"}
        return [
            n.id
            for n in self.nodes.values()
            if n.stage == stage
            and not (flow_only and (n.kind in props or n.attributes.get("property")))
        ]

    # ------------------------------------------------------------------ stages
    def subjects(self) -> None:
        path = "data_subject_categories"
        state = self.state(path)
        if state == "unknown":
            self.placeholder(path)
        else:
            for category in self.data.answers.get(path) or []:
                self.add(
                    FlowNode(
                        id=f"subject:{category}",
                        stage="subjects",
                        kind="subject",
                        value=category,
                        state=state,
                        basis=self.basis(path),
                        fact_paths=[path],
                    )
                )
        count = self.data.answers.get("data_subjects_count")
        large = self.data.answers.get("large_scale")
        count_state = self.state("data_subjects_count")
        if count_state == "known" or large is True:
            self.add(
                FlowNode(
                    id="volume",
                    stage="subjects",
                    kind="volume",
                    value=count if count_state == "known" else None,
                    state="known",
                    basis=self.basis("data_subjects_count" if count is not None else "large_scale"),
                    fact_paths=["data_subjects_count", "large_scale"],
                    attributes={
                        "large_scale": large,
                        "threshold": self.rules.large_volume_threshold,
                        "large_volume": self.result.derived.get("large_volume"),
                    },
                )
            )
        if count_state != "known" and large is not True:
            self.placeholder("data_subjects_count").attributes["property"] = True

    def sources(self) -> None:
        path = "collection_sources"
        state = self.state(path)
        if state == "unknown":
            self.placeholder(path)
        else:
            for source in self.data.answers.get(path) or []:
                self.add(
                    FlowNode(
                        id=f"source:{source}",
                        stage="sources",
                        kind="source",
                        value=source,
                        state=state,
                        basis=self.basis(path),
                        fact_paths=[path],
                        attributes={"indirect": source in INDIRECT_SOURCES},
                    )
                )
        if self.state("links_datasets_from_different_sources") != "known":
            node = self.placeholder("links_datasets_from_different_sources")
            node.attributes["property"] = True

    def data_groups(self) -> None:
        state = self.state("data_categories")
        if state == "unknown":
            self.placeholder("data_categories")
            return
        groups: dict[str, list[ElementInfo]] = {}
        for element in self.data.elements:
            known = self.tax.types.get(element.type_key)
            groups.setdefault(known.domain if known else "technical", []).append(element)
        order = list(self.tax.domains)
        for domain in sorted(groups, key=lambda d: order.index(d) if d in order else 99):
            items = groups[domain]
            flags = sorted({f for e in items for f in e.flags})
            self.add(
                FlowNode(
                    id=f"data:{domain}",
                    stage="data",
                    kind="data_group",
                    value=domain,
                    label=self.tax.domains.get(domain),
                    state=state,
                    basis=weakest(e.basis for e in items),
                    fact_paths=["data_categories"],
                    sensitive=any(e.pdpl_category == "sensitive" for e in items),
                    flags=flags,
                    elements=[self._element(e) for e in items],
                )
            )

    def _element(self, e: ElementInfo) -> FlowElement:
        known = self.tax.types.get(e.type_key)
        return FlowElement(
            id=e.id,
            label=e.label,
            type_key=e.type_key,
            type_label=known.label if known else None,
            pdpl_category=e.pdpl_category,
            flags=list(e.flags),
            basis=e.basis,
            catalog_element_id=e.catalog_element_id
            if _is_catalog_id(e.catalog_element_id)
            else None,
            system=e.system,
            table=e.table,
            column=e.column,
        )

    def systems(self) -> None:
        for i, name in enumerate(self.data.systems):
            self.add(
                FlowNode(
                    id=f"system:{i}",
                    stage="systems",
                    kind="system",
                    label=LocalizedText(en=name, ar=name),
                    basis=Basis.DECLARED,
                    attributes={"new_technology": self.data.answers.get("new_technology")},
                )
            )
        catalog_systems = sorted(
            {e.system for e in self.data.elements if e.system and e.catalog_element_id}
        )
        for name in catalog_systems:
            linked = any(
                _is_catalog_id(e.catalog_element_id) for e in self.data.elements if e.system == name
            )
            self.add(
                FlowNode(
                    id=f"catalog:{name}",
                    stage="systems",
                    kind="catalog_source",
                    value=name,
                    label=LocalizedText(en=name, ar=name),
                    basis=Basis.OBSERVED if linked else Basis.DECLARED,
                    attributes={"linked": linked},
                )
            )
        if not self.data.systems and not catalog_systems:
            self.add(FlowNode(id="systems:none", stage="systems", kind="none", state="none"))
        if self.state("new_technology") != "known":
            node = self.placeholder("new_technology")
            node.attributes["property"] = True

    def purpose(self) -> str:
        if self.state("purpose") == "known":
            main = self.add(
                FlowNode(
                    id="purpose",
                    stage="purpose",
                    kind="purpose",
                    label=self.data.purpose,
                    basis=self.basis("purpose"),
                    fact_paths=["purpose", "purpose_category", "legal_basis"],
                    attributes={
                        k: self.data.answers.get(k)
                        for k in ("purpose_category", "legal_basis", "controller_type")
                        if self.state(k) == "known"
                    },
                )
            ).id
        else:
            main = self.placeholder("purpose").id
        for path in ("purpose_category", "legal_basis"):
            if self.state(path) != "known":
                self.placeholder(path).attributes["property"] = True
        known = {p: self.data.answers.get(p) for p in PROCESSING_FACTS if self.state(p) == "known"}
        if known:
            self.add(
                FlowNode(
                    id="processing",
                    stage="purpose",
                    kind="processing",
                    basis=weakest(b for p in known if (b := self.basis(p)) is not None),
                    fact_paths=list(known),
                    attributes=known,
                )
            )
        for path in PROCESSING_FACTS:
            if path not in known:
                self.placeholder(path).attributes["property"] = True
        return main

    def recipients(self) -> None:
        for i, name in enumerate(self.data.internal_recipients):
            self.add(
                FlowNode(
                    id=f"internal:{i}",
                    stage="recipients",
                    kind="recipient",
                    role="internal",
                    label=LocalizedText(en=name, ar=name),
                    basis=Basis.DECLARED,
                )
            )
        path = "recipients"
        state = self.state(path)
        if state == "unknown":
            self.placeholder(path)
            return
        recipients = self.data.answers.get(path) or []
        if not recipients:
            self.add(
                FlowNode(
                    id="recipients:none",
                    stage="recipients",
                    kind="none",
                    state="none",
                    basis=self.basis(path),
                    fact_paths=[path],
                )
            )
        for i, r in enumerate(recipients):
            role = str(r.get("role", "other"))
            country = r.get("country")
            self.add(
                FlowNode(
                    id=f"recipient:{i}",
                    stage="recipients",
                    kind="recipient",
                    value=role,
                    role="processor" if role in PROCESSOR_ROLES else "third_party",
                    label=LocalizedText(en=str(r.get("name", "")), ar=str(r.get("name", ""))),
                    country=country,
                    cross_border=bool(country) and country != HOME_COUNTRY,
                    state=state,
                    basis=self.basis(path),
                    fact_paths=[path],
                )
            )

    def _country(self, code: str, *, declared_only: bool = False) -> str:
        node_id = f"country:{code}"
        if node_id not in self.nodes:
            self.add(
                FlowNode(
                    id=node_id,
                    stage="countries",
                    kind="country",
                    value=code,
                    country=code,
                    cross_border=code != HOME_COUNTRY,
                    basis=self.basis("transfer_countries" if declared_only else "recipients"),
                    fact_paths=["transfers_outside_ksa", "transfer_countries", "recipients"],
                )
            )
        return node_id

    def countries(self, main: str) -> None:
        known = self.state("recipients") != "unknown"
        recipients = (self.data.answers.get("recipients") or []) if known else []
        reached: set[str] = set()
        for i, r in enumerate(recipients):
            country = r.get("country")
            if country:
                self.link(f"recipient:{i}", self._country(str(country)))
                reached.add(str(country))
            else:
                if "country:unknown" not in self.nodes:
                    self.add(
                        FlowNode(
                            id="country:unknown",
                            stage="countries",
                            kind="unknown",
                            value="recipient_country",
                            state="unknown",
                            label=LocalizedText(
                                en="Recipient's country not stated",
                                ar="لم تُذكر دولة الجهة المستلمة",
                            ),
                            fact_paths=["recipients", "transfer_countries"],
                        )
                    )
                self.link(f"recipient:{i}", "country:unknown")
        declared = self.data.answers.get("transfer_countries") or []
        if self.state("transfer_countries") == "known" or declared:
            for code in declared:
                if code not in reached:
                    self.link(main, self._country(str(code), declared_only=True))
        transfer_state = self.state("transfers_outside_ksa")
        if transfer_state != "known":
            self.placeholder("transfers_outside_ksa")
            self.link(main, "unknown:transfers_outside_ksa")
        elif self.data.answers.get("transfers_outside_ksa") is True and not any(
            n.kind == "country" and n.cross_border for n in self.nodes.values()
        ):
            # Declared: data leaves the Kingdom, but no destination is named.
            self.add(
                FlowNode(
                    id="country:abroad",
                    stage="countries",
                    kind="country",
                    cross_border=True,
                    basis=self.basis("transfers_outside_ksa"),
                    fact_paths=["transfers_outside_ksa", "transfer_countries"],
                )
            )
            self.link(main, "country:abroad")
        elif not [n for n in self.nodes.values() if n.stage == "countries"]:
            # Declared: nothing leaves the Kingdom.
            self.link(main, self._country(HOME_COUNTRY, declared_only=True))
            self.nodes[f"country:{HOME_COUNTRY}"].fact_paths = ["transfers_outside_ksa"]
            self.nodes[f"country:{HOME_COUNTRY}"].basis = self.basis("transfers_outside_ksa")

    def retention(self) -> None:
        path = "retention_period"
        state = self.state(path)
        if state == "unknown":
            self.placeholder(path)
            return
        value = self.data.answers.get(path)
        self.add(
            FlowNode(
                id="retention",
                stage="retention",
                kind="retention",
                value=value,
                state=state,
                basis=self.basis(path),
                fact_paths=[path],
                attributes={"indefinite": value == "indefinite"},
            )
        )

    # ------------------------------------------------------------------ edges
    def flows(self, main: str) -> None:
        subjects = self.stage_ids("subjects")
        sources = self.stage_ids("sources")
        data = self.stage_ids("data")
        systems = self.stage_ids("systems")
        for s in subjects:
            for t in sources:
                self.link(s, t)
        for s in sources:
            for t in data:
                self.link(s, t)
        business = [i for i in systems if not i.startswith("catalog:")]
        for group_id in data:
            group = self.nodes[group_id]
            own = {f"catalog:{e.system}" for e in group.elements if e.system}
            targets = [i for i in systems if i in own] + business
            for t in targets or systems:
                self.link(group_id, t)
        for s in systems:
            self.link(s, main)
        for r in self.stage_ids("recipients"):
            self.link(main, r)
        retention = self.stage_ids("retention")
        for t in retention:
            self.link(main, t)

    # ------------------------------------------------------------------ overlays
    def _rule_condition(self, factor_id: str) -> Any:
        for floor in self.rules.severity.floors:
            if floor.id == factor_id:
                return floor.condition
        for agg in self.rules.severity.aggravating:
            if agg.id == factor_id:
                return agg.condition
        for lik in self.rules.likelihood.factors:
            if lik.id == factor_id:
                return lik.condition
        for trig in self.rules.dpia_triggers:
            if trig.id == factor_id:
                return trig.condition
        return None

    def _truthy(self, path: str) -> bool:
        value = self.data.engine_facts.get(path)
        return value not in (None, False, "none", "need_to_know", "team", [], "")

    def _anchors_for_var(self, var: str, factor: FactorView) -> list[str]:
        """The nodes a present (known) factor comes from, for one variable of its condition."""
        handlers: dict[str, Callable[[FactorView], list[str]]] = {
            "derived.sensitive_data": self._anchor_data,
            "derived.data_flags": self._anchor_data,
            "derived.minors_involved": self._anchor_minors,
            "derived.large_volume": lambda _f: ["volume"],
            "derived.has_disclosure_recipients": lambda _f: self._recipients(DISCLOSURE_ROLES),
            "derived.has_processors": lambda _f: self._recipients(PROCESSOR_ROLES),
            "derived.has_recipients": lambda _f: self._recipients(None),
            "derived.cross_border": lambda _f: [
                n.id for n in self.nodes.values() if n.kind == "country" and n.cross_border
            ],
            "derived.retention_missing_or_indefinite": lambda _f: ["retention"],
            "derived.indirect_collection": lambda _f: [
                n.id for n in self.nodes.values() if n.attributes.get("indirect")
            ],
            "derived.marketing_or_profiling": self._anchor_marketing,
            "computed.inherent_level": lambda _f: ["purpose"],
            "purpose_category": lambda _f: ["purpose"],
        }
        handler = handlers.get(var)
        if handler is not None:
            found = handler(factor)
        elif not self._truthy(var):
            found = []
        elif var == "links_datasets_from_different_sources":
            found = self.stage_ids("sources")
        elif var == "new_technology":
            found = [n.id for n in self.nodes.values() if n.kind in ("system", "catalog_source")]
        else:
            found = ["processing"] if var in PROCESSING_FACTS else []
        return [i for i in found if i in self.nodes]

    def _anchor_data(self, factor: FactorView) -> list[str]:
        element_ids = {s.ref for s in factor.sources if s.kind == "element"}
        groups = [n for n in self.nodes.values() if n.kind == "data_group"]
        hit = [g.id for g in groups if any(str(e.id) in element_ids for e in g.elements)]
        return hit or [g.id for g in groups if g.sensitive]

    def _anchor_minors(self, _factor: FactorView) -> list[str]:
        groups = [n for n in self.nodes.values() if n.kind == "data_group"]
        return ["subject:minors", *(g.id for g in groups if "children" in g.flags)]

    def _anchor_marketing(self, _factor: FactorView) -> list[str]:
        out = []
        if self.data.engine_facts.get("purpose_category") in MARKETING_PURPOSES:
            out.append("purpose")
        if self.data.engine_facts.get("profiling") is True:
            out.append("processing")
        return out

    def _recipients(self, roles: frozenset[str] | None) -> list[str]:
        return [
            n.id
            for n in self.nodes.values()
            if n.kind == "recipient"
            and n.role != "internal"
            and (roles is None or n.value in roles)
        ]

    def overlay(self, factors: Sequence[FactorView]) -> list[FlowFactor]:
        out: list[FlowFactor] = []
        for factor in factors:
            if not factor.present:
                continue
            if factor.assumed:
                node_ids = [
                    n.id
                    for n in self.nodes.values()
                    if n.state in ("unknown", "suggested")
                    and set(n.fact_paths) & set(factor.fact_paths)
                ]
            else:
                condition = self._rule_condition(factor.id)
                node_ids = []
                for var in sorted(jsonlogic.var_paths(condition)):
                    node_ids += self._anchors_for_var(var, factor)
            node_ids = list(dict.fromkeys(node_ids)) or (
                [] if factor.kind == "dpia_trigger" else [self.main]
            )
            edge_ids = [
                e.id
                for e in self.edges.values()
                if e.target in node_ids and (e.cross_border or (factor.assumed and e.unknown))
            ]
            for node_id in node_ids:
                node = self.nodes[node_id]
                target = node.assumed_factor_ids if factor.assumed else node.factor_ids
                target.append(factor.id)
            for edge_id in edge_ids:
                self.edges[edge_id].factor_ids.append(factor.id)
            out.append(
                FlowFactor(
                    id=factor.id,
                    kind=factor.kind,
                    assumed=factor.assumed,
                    basis=factor.basis,
                    explanation=factor.explanation,
                    citation=factor.citation,
                    level=factor.level,
                    add=factor.add,
                    points=factor.points,
                    node_ids=node_ids,
                    edge_ids=edge_ids,
                )
            )
        return out

    def attach(self, flow_factors: list[FlowFactor]) -> list[FlowMitigation]:
        by_id = {f.id: f for f in flow_factors}
        out: list[FlowMitigation] = []
        for m in self.data.mitigations:
            wanted: tuple[str, ...]
            if m.rule_id and m.rule_id in MITIGATION_TARGETS:
                wanted, stage = MITIGATION_TARGETS[m.rule_id]
            else:
                themes = [THEMES_BY_KEY[k] for k in m.risk_keys if k in THEMES_BY_KEY]
                wanted = tuple(f for t in themes for f in t.likelihood_factors)
                stage = "purpose"
            if "@severity_floors" in wanted:
                wanted = tuple(f.id for f in flow_factors if f.kind == "severity_floor")
            factor_ids = [f for f in dict.fromkeys(wanted) if f in by_id]
            node_ids = [n for f in factor_ids for n in by_id[f].node_ids]
            if not node_ids:
                node_ids = self._stage_anchor(stage)
            node_ids = list(dict.fromkeys(node_ids)) or [self.main]
            for f in factor_ids:
                by_id[f].mitigation_ids.append(str(m.id))
            for node_id in node_ids:
                self.nodes[node_id].mitigation_ids.append(str(m.id))
            out.append(
                FlowMitigation(
                    id=str(m.id),
                    rule_id=m.rule_id,
                    title=m.title,
                    status=m.status,
                    owner=m.owner,
                    due_date=m.due_date,
                    overdue=m.overdue,
                    evidenced=m.evidenced,
                    applied=m.applied,
                    ignored_reason=m.ignored_reason,
                    reduces=m.reduces,
                    amount=m.amount,
                    factor_ids=factor_ids,
                    node_ids=node_ids,
                )
            )
        return out

    def _stage_anchor(self, stage: Stage) -> list[str]:
        kinds: Mapping[Stage, Iterable[str]] = {
            "systems": ("system", "catalog_source"),
            "data": ("data_group",),
            "retention": ("retention",),
            "countries": ("country",),
            "recipients": ("recipient",),
            "purpose": ("purpose",),
        }
        wanted = set(kinds.get(stage, ()))
        nodes = [n for n in self.nodes.values() if n.stage == stage]
        if stage == "countries":
            hit = [n.id for n in nodes if n.kind == "country" and n.cross_border]
        elif stage == "recipients":
            hit = [n.id for n in nodes if n.role == "processor"]
        else:
            hit = [n.id for n in nodes if n.kind in wanted]
        return hit or [n.id for n in nodes if not n.attributes.get("property")]

    def missing_list(self) -> list[FlowMissing]:
        out: list[FlowMissing] = []
        node_for = {
            p: n.id
            for n in self.nodes.values()
            if n.state in ("unknown", "suggested")
            for p in n.fact_paths
        }
        for path in [*self.result.missing_fields, *self.data.unconfirmed]:
            if any(m.path == path for m in out):
                continue
            node_id = node_for.get(path)
            out.append(
                FlowMissing(
                    path=path,
                    label=self.data.labels.get(path, LocalizedText(en=path, ar=path)),
                    state="unconfirmed" if path in self.data.unconfirmed else "missing",
                    required=path in self.required,
                    node_id=node_id,
                    assumed_factor_ids=list(self.nodes[node_id].assumed_factor_ids)
                    if node_id
                    else [],
                    open_request_id=self.data.open_requests.get(path),
                )
            )
        return out


def build_flow(
    data: FlowInput,
    result: EngineResult,
    factors: Sequence[FactorView],
    rules: RiskRules,
    tax: Taxonomy,
) -> FlowGraph:
    """The graph of one activity: nodes per stage, flows, factor overlays, safeguards, gaps."""
    b = _Builder(data, result, rules, tax)
    b.subjects()
    b.sources()
    b.data_groups()
    b.systems()
    b.main = b.purpose()
    b.recipients()
    b.retention()
    b.flows(b.main)
    b.countries(b.main)
    flow_factors = b.overlay(factors)
    mitigations = b.attach(flow_factors)
    order = {s: i for i, s in enumerate(STAGES)}
    nodes = sorted(b.nodes.values(), key=lambda n: order[n.stage])
    return FlowGraph(
        nodes=nodes,
        edges=list(b.edges.values()),
        factors=flow_factors,
        mitigations=mitigations,
        missing=b.missing_list(),
    )
