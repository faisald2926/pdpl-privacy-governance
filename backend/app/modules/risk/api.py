"""HTTP API of the Risk module, mounted at `/api/m/risk` (see docs/modules/risk.md)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.service import ai_service
from app.core.ai.types import Basis
from app.core.contracts.catalog import CATALOG_QUERY, CatalogQuery
from app.core.db import utcnow
from app.core.dependencies import RegistryDep, SessionDep, SettingsDep
from app.core.errors import ApiError
from app.core.pagination import Page, PageQuery
from app.core.registry import ModuleRegistry
from app.core.security.deps import CurrentUserDep, require
from app.core.security.principal import CurrentUser
from app.modules.risk import service, views, visuals
from app.modules.risk.ai import ExplainOutput, explainer, fact_extractor
from app.modules.risk.models import Activity, EvidenceRequest, Mitigation
from app.modules.risk.permissions import APPROVE, EDIT, READ
from app.modules.risk.rules import RulesError, active_rules
from app.modules.risk.schemas import (
    ActivityCreate,
    ActivityDetail,
    ActivityRow,
    ActivityUpdate,
    ApproveIn,
    AssessmentDetail,
    CatalogElementsOut,
    ConfirmFactsIn,
    ElementsAdd,
    EvidenceRequestIn,
    EvidenceRequestOut,
    EvidenceRequestUpdate,
    ExtractIn,
    ExtractOut,
    ManualElementIn,
    MetaOut,
    MitigationIn,
    MitigationUpdate,
    Overview,
    ReturnIn,
    SubmitIn,
)
from app.modules.risk.steps import StepsOut
from app.modules.risk.taxonomy import taxonomy


def rules_ready() -> None:
    """Fail fast: never assess with rules that did not validate."""
    try:
        active_rules()
    except RulesError as exc:
        service.log_rules_problem(exc)
        raise ApiError(503, "risk_rules_invalid", {"problems": len(exc.problems)}) from exc


router = APIRouter(tags=["risk"], dependencies=[Depends(rules_ready)])

ReaderDep = Annotated[CurrentUser, Depends(require(READ))]
EditorDep = Annotated[CurrentUser, Depends(require(EDIT))]
ApproverDep = Annotated[CurrentUser, Depends(require(APPROVE))]


def require_any(*permissions: str) -> Callable[[CurrentUser], CurrentUser]:
    def dependency(user: CurrentUserDep) -> CurrentUser:
        if not any(user.has(p) for p in permissions):
            raise ApiError(403, "forbidden", {"permission": permissions[0]})
        return user

    return dependency


EditorOrApproverDep = Annotated[CurrentUser, Depends(require_any(EDIT, APPROVE))]


def catalog_of(registry: ModuleRegistry, session: Session) -> CatalogQuery | None:
    """`catalog.query` from Discovery, or None (degraded mode: manual, declared entry)."""
    capability = registry.capability(CATALOG_QUERY, session)
    return capability if isinstance(capability, CatalogQuery) else None


def _activity_detail(
    session: Session, registry: ModuleRegistry, activity: Activity
) -> ActivityDetail:
    assessment = service.assessment_of(session, activity)
    return views.activity_detail(
        session,
        activity,
        assessment,
        catalog_available=registry.capability_available(session, CATALOG_QUERY),
    )


def _assessment_detail(
    session: Session, assessment_id: uuid.UUID, user: CurrentUser
) -> AssessmentDetail:
    assessment = service.get_assessment(session, assessment_id)
    activity = service.get_activity(session, assessment.activity_id)
    return views.assessment_detail(session, assessment, activity, user)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]
    return slug if len(slug) >= 2 else ""


def _unique_key(session: Session, preferred: str | None, name_en: str) -> str:
    base = preferred or _slug(name_en) or f"act-{uuid.uuid4().hex[:8]}"
    key, n = base, 2
    while session.scalar(select(Activity.id).where(Activity.key == key)) is not None:
        if preferred:
            raise ApiError(409, "risk_activity_key_taken", {"key": preferred})
        key, n = f"{base}-{n}", n + 1
    return key


def _sources(raw: dict[str, str]) -> dict[str, Basis]:
    return {path: Basis(value) for path, value in raw.items()}


def _manual(items: list[ManualElementIn]) -> list[tuple[str, dict[str, Any], Basis]]:
    return [
        (m.label, m.model_dump(include={"type", "pdpl_category", "flags"}), Basis(m.basis))
        for m in items
    ]


# ---------------------------------------------------------------------- metadata
@router.get("/meta")
def meta(_: ReaderDep, session: SessionDep, registry: RegistryDep) -> MetaOut:
    rules = active_rules()
    tax = taxonomy()
    return MetaOut(
        rules_version=rules.version,
        rules_last_verified=rules.last_verified,
        rules_approval=rules.approval.status,
        catalog_available=registry.capability_available(session, CATALOG_QUERY),
        fact_labels=service.fact_labels(rules),
        required_facts=[f.model_dump(mode="json") for f in rules.required_facts],
        mitigations=[
            {
                "id": m.id,
                "title": m.title.model_dump(),
                "citation": m.citation if isinstance(m.citation, str) else m.citation.model_dump(),
                "reduces": m.reduces,
                "amount": m.amount,
                "explanation": m.explanation.model_dump(),
            }
            for m in rules.mitigations
        ],
        data_types=[
            {
                "key": t.key,
                "label": t.label.model_dump(),
                "pdpl": t.pdpl,
                "flags": list(t.flags),
                "domain": t.domain,
            }
            for t in tax.types.values()
        ],
        flags=dict(tax.flags),
        domains=dict(tax.domains),
        risk_levels=[lvl.model_dump() for lvl in rules.levels.risk],
        severity_levels=[lvl.model_dump() for lvl in rules.levels.severity],
        likelihood_levels=[lvl.model_dump() for lvl in rules.levels.likelihood],
        principles=[p.model_dump(mode="json") for p in rules.principles],
        priorities={level: p.model_dump() for level, p in rules.review_priority.levels.items()},
        large_volume_threshold=rules.large_volume_threshold,
    )


@router.get("/overview")
def overview(_: ReaderDep, session: SessionDep, registry: RegistryDep) -> Overview:
    return views.overview(
        session, catalog_available=registry.capability_available(session, CATALOG_QUERY)
    )


# ---------------------------------------------------------------------- activities
@router.get("/activities")
def list_activities(
    _: ReaderDep,
    session: SessionDep,
    paging: PageQuery,
    q: Annotated[str | None, Query(max_length=100)] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    level: Annotated[str | None, Query(max_length=16)] = None,
) -> Page[ActivityRow]:
    rows = views.list_activities(session, q=q, status=status, level=level)
    start = paging.offset
    return Page[ActivityRow](
        items=rows[start : start + paging.page_size],
        total=len(rows),
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/activities", status_code=201)
def create_activity(
    body: ActivityCreate, user: EditorDep, session: SessionDep, registry: RegistryDep
) -> ActivityDetail:
    name = body.name.to_l10n()
    refs = []
    if body.catalog_element_ids:
        catalog = catalog_of(registry, session)
        if catalog is None:
            raise ApiError(409, "risk_catalog_unavailable")
        roles = frozenset(user.roles)
        refs = [
            r
            for r in (catalog.element(i, viewer_roles=roles) for i in body.catalog_element_ids)
            if r is not None
        ]
    activity, _assessment = service.create_activity(
        session,
        key=_unique_key(session, body.key, name.en),
        name=name,
        owner=body.owner.strip(),
        actor=user,
        purpose=body.purpose.to_l10n() if body.purpose else None,
        description=body.description.to_l10n() if body.description else None,
        department=body.department,
        systems=body.systems,
        internal_recipients=body.internal_recipients,
        security_measures=body.security_measures,
        facts=body.facts.model_dump(mode="json", exclude_unset=True),
        fact_sources=_sources(dict(body.fact_sources)),
        ai_model=body.ai_model,
        catalog_elements=refs,
        manual_elements=_manual(body.data_categories),
    )
    session.commit()
    return _activity_detail(session, registry, activity)


@router.get("/activities/{activity_id}")
def get_activity(
    activity_id: uuid.UUID, _: ReaderDep, session: SessionDep, registry: RegistryDep
) -> ActivityDetail:
    return _activity_detail(session, registry, service.get_activity(session, activity_id))


@router.get("/activities/{activity_id}/flow")
def activity_flow(
    activity_id: uuid.UUID, _: ReaderDep, session: SessionDep, registry: RegistryDep
) -> visuals.FlowOut:
    """The activity's data-flow map: stages, flows, factor overlays, unknowns, safeguards."""
    activity = service.get_activity(session, activity_id)
    return visuals.activity_flow(
        session,
        activity,
        service.assessment_of(session, activity),
        catalog_available=registry.capability_available(session, CATALOG_QUERY),
    )


@router.patch("/activities/{activity_id}")
def update_activity(
    activity_id: uuid.UUID,
    body: ActivityUpdate,
    user: EditorDep,
    session: SessionDep,
    registry: RegistryDep,
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    record: dict[str, Any] = {}
    for field in body.model_fields_set - {"facts", "fact_sources", "ai_model"}:
        value = getattr(body, field)
        if field in ("name", "purpose", "description"):
            if field == "name" and value is None:
                continue
            record[field] = value.to_l10n() if value is not None else None
        elif field == "owner" and value is None:
            continue
        else:
            record[field] = value
    facts = body.facts.model_dump(mode="json", exclude_unset=True) if body.facts else {}
    service.update_activity(
        session,
        activity,
        actor=user,
        record=record,
        facts=facts,
        fact_sources=_sources(dict(body.fact_sources)),
        ai_model=body.ai_model,
    )
    session.commit()
    return _activity_detail(session, registry, activity)


@router.post("/activities/{activity_id}/elements")
def add_elements(
    activity_id: uuid.UUID,
    body: ElementsAdd,
    user: EditorDep,
    session: SessionDep,
    registry: RegistryDep,
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    if body.catalog_element_ids:
        catalog = catalog_of(registry, session)
        if catalog is None:
            raise ApiError(409, "risk_catalog_unavailable")
        refs = []
        for element_id in body.catalog_element_ids:
            ref = catalog.element(element_id, viewer_roles=frozenset(user.roles))
            if ref is None:
                raise ApiError(404, "not_found", {"entity": "catalog_element"})
            refs.append(ref)
        service.add_catalog_elements(session, activity, refs, user)
    if body.manual:
        service.add_manual_elements(session, activity, _manual(body.manual), user)
    session.commit()
    return _activity_detail(session, registry, activity)


@router.delete("/activities/{activity_id}/elements/{element_id}")
def remove_element(
    activity_id: uuid.UUID,
    element_id: uuid.UUID,
    user: EditorDep,
    session: SessionDep,
    registry: RegistryDep,
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    service.remove_element(session, activity, element_id, user)
    session.commit()
    return _activity_detail(session, registry, activity)


@router.post("/activities/{activity_id}/elements/sync")
def sync_elements(
    activity_id: uuid.UUID, user: EditorDep, session: SessionDep, registry: RegistryDep
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    catalog = catalog_of(registry, session)
    if catalog is None:
        raise ApiError(409, "risk_catalog_unavailable")
    ids = [
        e.catalog_element_id
        for e in service.elements_of(session, activity.id)
        if e.catalog_element_id
    ]
    service.sync_from_catalog(session, activity, service.lookup_elements(catalog, ids), user)
    session.commit()
    return _activity_detail(session, registry, activity)


@router.post("/activities/{activity_id}/facts/confirm")
def confirm_facts(
    activity_id: uuid.UUID,
    body: ConfirmFactsIn,
    user: EditorOrApproverDep,
    session: SessionDep,
    registry: RegistryDep,
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    service.confirm_facts(session, activity, body.paths, user, specialist=user.has(APPROVE))
    session.commit()
    return _activity_detail(session, registry, activity)


@router.post("/activities/{activity_id}/evidence-requests")
def request_evidence(
    activity_id: uuid.UUID,
    body: EvidenceRequestIn,
    user: EditorOrApproverDep,
    session: SessionDep,
    registry: RegistryDep,
) -> ActivityDetail:
    activity = service.get_activity(session, activity_id)
    service.request_evidence(session, activity, body.paths, body.message, user)
    session.commit()
    return _activity_detail(session, registry, activity)


@router.patch("/evidence-requests/{request_id}")
def update_evidence_request(
    request_id: uuid.UUID,
    body: EvidenceRequestUpdate,
    user: EditorOrApproverDep,
    session: SessionDep,
) -> EvidenceRequestOut:
    request = session.get(EvidenceRequest, request_id)
    if request is None:
        raise ApiError(404, "not_found", {"entity": "risk_evidence_request"})
    request.status = body.status
    request.closed_at = None if body.status == "open" else utcnow()
    service.record_audit(
        session,
        user,
        "evidence.updated",
        "risk_activity",
        request.activity_id,
        {"path": request.fact_path, "status": body.status},
    )
    session.commit()
    return views.request_out(request, service.fact_labels())


# ---------------------------------------------------------------------- register visuals
@router.get("/actions")
def action_board(
    _: ReaderDep,
    session: SessionDep,
    activity_id: uuid.UUID | None = None,
    owner: Annotated[str | None, Query(max_length=120)] = None,
    level: Annotated[str | None, Query(pattern="^(low|medium|high|very_high)$")] = None,
    status: Annotated[str | None, Query(pattern="^(planned|in_progress|implemented)$")] = None,
) -> visuals.ActionBoard:
    """Every safeguard with its owner, due date and status, and the risks that have none."""
    return visuals.action_board(
        session, activity_id=activity_id, owner=owner, level=level, status=status
    )


@router.get("/lineage")
def lineage(
    _: ReaderDep,
    session: SessionDep,
    registry: RegistryDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
) -> visuals.LineageOut:
    """Catalog elements and the activities that use them."""
    return visuals.lineage(
        session, q=q, catalog_available=registry.capability_available(session, CATALOG_QUERY)
    )


@router.get("/catalog/elements")
def catalog_elements(
    user: ReaderDep,
    session: SessionDep,
    registry: RegistryDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    system: Annotated[str | None, Query(max_length=200)] = None,
    personal_only: bool = True,
) -> CatalogElementsOut:
    """The element picker. `available: false` = degraded mode (manual, declared entry)."""
    catalog = catalog_of(registry, session)
    if catalog is None:
        return CatalogElementsOut(available=False, items=[])
    items = catalog.elements(
        system=system or None, personal_only=personal_only, viewer_roles=frozenset(user.roles)
    )
    needle = (q or "").strip().lower()
    if needle:
        items = [
            e
            for e in items
            if needle in f"{e.system}.{e.table}.{e.column} {e.type_key or ''}".lower()
        ]
    return CatalogElementsOut(
        available=True, items=[e.model_dump(mode="json") for e in items[:500]]
    )


@router.post("/extract-facts")
def extract_facts(
    body: ExtractIn, _: EditorDep, session: SessionDep, settings: SettingsDep
) -> ExtractOut:
    """`risk.extract_facts`: suggestions only (basis ai_suggested, with the model's name);
    nothing is saved. The heuristic answers when AI is off or fails (`fallback_reason`)."""
    rules = active_rules()
    extractor = fact_extractor(ai_service(session, settings))
    out = extractor.extract(body.text, required=[f.path for f in rules.required_facts])
    return ExtractOut(
        engine=out.engine,
        model=out.model,
        facts=[f.model_dump(mode="json") for f in out.facts],
        data_types=[d.model_dump(mode="json") for d in out.data_types],
        missing=out.missing,
        dropped=[d.model_dump(mode="json") for d in out.dropped],
        fallback_reason=out.fallback_reason,
    )


# ---------------------------------------------------------------------- assessments
@router.get("/assessments/{assessment_id}")
def get_assessment(
    assessment_id: uuid.UUID, user: ReaderDep, session: SessionDep
) -> AssessmentDetail:
    return _assessment_detail(session, assessment_id, user)


@router.get("/assessments/{assessment_id}/explain")
def explain(
    assessment_id: uuid.UUID, _: ReaderDep, session: SessionDep, settings: SettingsDep
) -> ExplainOutput:
    """`risk.explain`: built only from the engine's stored result; every factor it cites is in
    that result. The rule templates answer when AI is off or nothing grounded comes back."""
    assessment = service.get_assessment(session, assessment_id)
    result = service.engine_result(assessment)
    if result is None:  # pragma: no cover - assessed on creation
        raise ApiError(409, "risk_not_assessed")
    return explainer(ai_service(session, settings)).explain(result, active_rules())


@router.get("/assessments/{assessment_id}/steps")
def assessment_steps(assessment_id: uuid.UUID, _: ReaderDep, session: SessionDep) -> StepsOut:
    """Before / after (scenario R3): inherent -> each evidenced safeguard -> residual -> planned."""
    return visuals.assessment_steps(session, service.get_assessment(session, assessment_id))


@router.post("/assessments/{assessment_id}/mitigations", status_code=201)
def add_mitigation(
    assessment_id: uuid.UUID, body: MitigationIn, user: EditorDep, session: SessionDep
) -> AssessmentDetail:
    assessment = service.get_assessment(session, assessment_id)
    service.add_mitigation(
        session,
        assessment,
        actor=user,
        rule_id=body.rule_id,
        title=body.title.to_l10n() if body.title else None,
        owner=body.owner.strip(),
        due_date=body.due_date,
        status=body.status,
        evidence_ref=body.evidence_ref,
        notes=body.notes,
        risk_keys=body.risk_keys,
    )
    session.commit()
    return _assessment_detail(session, assessment_id, user)


def _mitigation(session: Session, mitigation_id: uuid.UUID) -> Mitigation:
    mitigation = session.get(Mitigation, mitigation_id)
    if mitigation is None:
        raise ApiError(404, "not_found", {"entity": "risk_mitigation"})
    return mitigation


@router.patch("/mitigations/{mitigation_id}")
def update_mitigation(
    mitigation_id: uuid.UUID, body: MitigationUpdate, user: EditorDep, session: SessionDep
) -> AssessmentDetail:
    mitigation = _mitigation(session, mitigation_id)
    changes: dict[str, Any] = {}
    for field in body.model_fields_set:
        value = getattr(body, field)
        if field == "title":
            if value is not None:
                changes["title"] = value.to_l10n()
        elif field in ("owner", "status") and value is None:
            continue
        else:
            changes[field] = value
    service.update_mitigation(session, mitigation, changes, user)
    session.commit()
    return _assessment_detail(session, mitigation.assessment_id, user)


@router.delete("/mitigations/{mitigation_id}")
def delete_mitigation(
    mitigation_id: uuid.UUID, user: EditorDep, session: SessionDep
) -> AssessmentDetail:
    mitigation = _mitigation(session, mitigation_id)
    assessment_id = mitigation.assessment_id
    service.delete_mitigation(session, mitigation, user)
    session.commit()
    return _assessment_detail(session, assessment_id, user)


@router.post("/assessments/{assessment_id}/submit")
def submit(
    assessment_id: uuid.UUID, body: SubmitIn, user: EditorDep, session: SessionDep
) -> AssessmentDetail:
    service.submit(session, service.get_assessment(session, assessment_id), user, body.comment)
    session.commit()
    return _assessment_detail(session, assessment_id, user)


@router.post("/assessments/{assessment_id}/approve")
def approve(
    assessment_id: uuid.UUID, body: ApproveIn, user: ApproverDep, session: SessionDep
) -> AssessmentDetail:
    service.approve(
        session,
        service.get_assessment(session, assessment_id),
        user,
        version=body.version,
        comment=body.comment,
    )
    session.commit()
    return _assessment_detail(session, assessment_id, user)


@router.post("/assessments/{assessment_id}/return")
def return_assessment(
    assessment_id: uuid.UUID, body: ReturnIn, user: ApproverDep, session: SessionDep
) -> AssessmentDetail:
    service.return_for_changes(
        session, service.get_assessment(session, assessment_id), user, body.comment.strip()
    )
    session.commit()
    return _assessment_detail(session, assessment_id, user)
