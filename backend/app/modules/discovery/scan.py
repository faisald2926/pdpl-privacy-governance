"""The scan job (`discovery.scan`): introspect, profile, classify, relate, assess, persist.

Raw samples exist only inside this function. What is stored: metadata, the classification
with its evidence, a profile, a few masked samples, quality and value. A rescan keeps
reviews whose inputs did not change, re-opens those whose machine label changed (an
approval goes stale when its inputs change) and applies correction memory.
"""

from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import date
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import audit, events, jobs
from app.core.config import Settings, get_settings
from app.core.db import utcnow
from app.core.jobs import JobContext, JobError
from app.core.security.secret_box import SecretBox, SecretDecryptionError
from app.modules.discovery import domains as domain_rules
from app.modules.discovery import quality as quality_rules
from app.modules.discovery import relationships
from app.modules.discovery.ai import domains as ai_domains
from app.modules.discovery.ai.hybrid import AiPlan, classify_hybrid
from app.modules.discovery.ai.runtime import build_runtime
from app.modules.discovery.classification import (
    ClassificationContext,
    ColumnDecision,
    CorrectionMemo,
)
from app.modules.discovery.classification.lexicon import table_subject
from app.modules.discovery.classification.text import name_tokens, singular
from app.modules.discovery.connectors import ConnectionConfig, ConnectorError, open_connector
from app.modules.discovery.connectors.base import Snapshot, TableSnapshot
from app.modules.discovery.models import (
    CatalogColumn,
    CatalogTable,
    ColumnHistory,
    Correction,
    Domain,
    Relationship,
    Scan,
    Source,
    Upload,
)
from app.modules.discovery.profiling import (
    build_profiles,
    column_key,
    masked_samples,
    stored_profile,
)
from app.modules.discovery.taxonomy import max_ndmo, max_pdpl, pdpl_rank, taxonomy

log = structlog.get_logger(__name__)

JOB_KIND = "discovery.scan"
MODULE = "discovery"
EVENT_SCAN_COMPLETED = "discovery.scan.completed"
EVENT_CLASSIFICATION_CHANGED = "discovery.element.classification_changed"
RETRYABLE = frozenset({"unreachable", "timeout", "connection_failed"})

Progress = Callable[[float], None]


def connection_config(source: Source, settings: Settings) -> ConnectionConfig:
    conn = source.connection or {}
    password = ""
    if source.secret_encrypted:
        try:
            password = SecretBox.from_settings(settings).decrypt(source.secret_encrypted)
        except SecretDecryptionError as exc:
            raise ConnectorError("secret_undecryptable") from exc
    return ConnectionConfig(
        kind=source.kind,
        host=str(conn.get("host", "")),
        port=conn.get("port"),
        database=str(conn.get("database", "")),
        username=str(conn.get("username", "")),
        password=password,
        sslmode=conn.get("sslmode"),
        schemas=tuple(conn.get("schemas") or ()),
        sample_size=source.sample_size,
    )


def load_upload(session: Session, source: Source, settings: Settings) -> tuple[bytes, str] | None:
    upload = session.scalars(
        select(Upload)
        .where(Upload.source_id == source.id)
        .order_by(Upload.created_at.desc())
        .limit(1)
    ).first()
    if upload is None:
        return None
    try:
        raw = SecretBox.from_settings(settings).decrypt(upload.content_encrypted)
    except SecretDecryptionError as exc:
        raise ConnectorError("secret_undecryptable") from exc
    return base64.b64decode(raw), upload.filename


def decision_state(column: CatalogColumn) -> dict[str, Any]:
    return {
        "type_key": column.type_key,
        "pdpl_category": column.pdpl_category,
        "ndmo_level": column.ndmo_level,
        "special_flags": list(column.special_flags or []),
        "certainty": column.certainty,
        "band": column.band,
    }


# The labels other modules act on; `old` and `new` of the change event carry all four.
CLASSIFICATION_LABELS = ("type_key", "pdpl_category", "special_flags", "ndmo_level")


def classification_labels(state: Mapping[str, Any]) -> dict[str, Any]:
    labels = {key: state.get(key) for key in CLASSIFICATION_LABELS}
    labels["special_flags"] = sorted(state.get("special_flags") or [])
    return labels


def classification_changed_payload(
    element_id: uuid.UUID,
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    *,
    system: str | None = None,
) -> dict[str, Any] | None:
    """Payload of `discovery.element.classification_changed`, or None when no label changed.

    `{element_id, system, old, new, pdpl_category, sensitivity_raised}` where `old` / `new` are
    `{type_key, pdpl_category, special_flags, ndmo_level}` (Risk reads the flags and the type,
    not only the category) and `system` is the source's name as `catalog.query` lists it, so a
    consumer can tell which linked products are affected.
    """
    old, new = classification_labels(before), classification_labels(after)
    if old == new:
        return None
    payload: dict[str, Any] = {
        "element_id": str(element_id),
        "old": old,
        "new": new,
        "pdpl_category": new["pdpl_category"],
        "sensitivity_raised": pdpl_rank(new["pdpl_category"]) > pdpl_rank(old["pdpl_category"]),
    }
    if system is not None:
        payload["system"] = system
    return payload


def machine_state(decision: ColumnDecision, calibrated_for: str | None = None) -> dict[str, Any]:
    ai_models = sorted(
        {str(ev.params.get("model") or ev.rule) for ev in decision.evidence if ev.ai}
    )
    return {
        "type_key": decision.type_key,
        "pdpl_category": decision.pdpl_category,
        "ndmo_level": decision.ndmo_level,
        "special_flags": list(decision.special_flags),
        "certainty": decision.certainty,
        "band": decision.band,
        "basis": str(decision.basis),
        "evidence_digest": decision.evidence_digest,
        "calibrated_for": calibrated_for if decision.calibrated else None,
        "ai_models": ai_models,
    }


def _signals(decision: ColumnDecision) -> list[dict[str, Any]]:
    out = []
    for ev in decision.evidence:
        out.append(
            {
                "source": ev.source,
                "producer": "llm" if ev.ai else ev.producer,
                "rule": ev.rule,
                "type_key": ev.type_key,
                "pdpl": next(
                    (s.label for s in decision.signals if s.source == ev.source), "personal"
                ),
                "strength": ev.strength,
                "hard": ev.hard,
                "basis": str(ev.basis),
                "reason": {"key": ev.reason_key, "params": {**ev.params, "type": ev.type_key}},
                "supports": ev.type_key == decision.type_key,
                "contains": list(ev.contains),
                "model": str(ev.params.get("model") or ev.rule) if ev.ai else None,
            }
        )
    return out


def _is_master(table: TableSnapshot) -> bool:
    if len(table.primary_key) != 1:
        return False
    stem = {
        singular(w) for w in name_tokens(table.primary_key[0]) if w not in ("id", "no", "pk", "key")
    }
    return not stem or stem <= {singular(w) for w in name_tokens(table.name)}


def apply_decision(
    column: CatalogColumn,
    decision: ColumnDecision,
    table: TableSnapshot,
    name: str,
    calibrated_for: str | None = None,
) -> None:
    spec = taxonomy().type(decision.type_key)
    column.type_key = decision.type_key
    column.pdpl_category = decision.pdpl_category
    column.special_flags = list(decision.special_flags)
    column.ndmo_level = decision.ndmo_level
    column.identifier_strength = decision.identifier_strength
    column.domain_key = decision.domain_key
    column.certainty = decision.certainty
    column.band = decision.band
    column.needs_review = decision.needs_review
    column.calibrated = decision.calibrated
    column.basis = str(decision.basis)
    column.reasons = [{"key": r.key, "params": r.params} for r in decision.reasons]
    column.signals = _signals(decision)
    column.alternatives = [
        {"type_key": a.type_key, "score": a.score, "pdpl": a.pdpl} for a in decision.alternatives
    ]
    column.contains = list(decision.contains)
    column.meaning = {"en": spec.en, "ar": spec.ar}
    column.machine = machine_state(decision, calibrated_for)
    column.memory_applied = decision.memory_applied
    column.profile = stored_profile(table, name)
    column.masked_samples = masked_samples(table, name, decision.type_key)


def run_scan(
    session: Session,
    scan_id: uuid.UUID,
    progress: Progress,
    settings: Settings | None = None,
    *,
    use_ai: bool = True,
) -> dict[str, Any]:
    """Scan one source. `use_ai=False` skips the AI pass (the demo seed scans rules-only
    inline, then queues a rules + AI rescan for the worker)."""
    settings = settings or get_settings()
    started = time.monotonic()
    scan = session.get(Scan, scan_id)
    if scan is None:
        raise JobError("scan_missing", retryable=False)
    source = session.get(Source, scan.source_id)
    if source is None:
        raise JobError("source_missing", retryable=False)
    scan.status = "running"
    scan.started_at = utcnow()
    try:
        file_payload = load_upload(session, source, settings) if source.kind == "file" else None
        if source.kind == "file" and file_payload is None:
            raise ConnectorError("file_missing")
        config = connection_config(source, settings)
        data, filename = file_payload if file_payload else (None, "")
        connector = open_connector(config, data, filename)
        try:
            snapshot = connector.snapshot(progress=lambda f: progress(0.05 + 0.5 * f))
            progress(0.58)
            links = relationships.infer(snapshot, connector.overlap)
        finally:
            connector.close()
    except ConnectorError as exc:
        raise JobError(exc.code, retryable=exc.code in RETRYABLE) from exc
    progress(0.68)
    runtime = build_runtime(session, settings) if use_ai else None
    plan = runtime.plan if runtime is not None else AiPlan()
    result = persist_snapshot(session, source, scan, snapshot, links, progress, plan)
    if source.kind == "file":
        session.execute(delete(Upload).where(Upload.source_id == source.id))
        info = dict(source.file_info or {})
        info["pending_scan"] = False
        source.file_info = info
    result["duration_ms"] = int((time.monotonic() - started) * 1000)
    scan.stats = result
    scan.status = "succeeded"
    scan.finished_at = utcnow()
    source.last_scan_id = scan.id
    events.publish(
        session,
        EVENT_SCAN_COMPLETED,
        {"source_id": str(source.id), "scan_id": str(scan.id), "system": source.name},
        source_module=MODULE,
    )
    if runtime is not None and runtime.describe_available():
        jobs.enqueue(
            session,
            ai_domains.JOB_KIND,
            {"source_id": str(source.id)},
            max_attempts=2,
            dedupe_key=f"{ai_domains.JOB_KIND}:{source.id}",
        )
    audit.record(
        session,
        actor=None,
        action="discovery.scan.completed",
        entity_type="source",
        entity_id=source.id,
        summary={
            "tables": result["tables"],
            "columns": result["columns"],
            "changed": result["changed"],
        },
        module=MODULE,
    )
    progress(1.0)
    log.info(
        "discovery_scan_completed",
        source_id=str(source.id),
        columns=result["columns"],
        duration_ms=result["duration_ms"],
    )
    return result


def persist_snapshot(  # noqa: PLR0912, PLR0915 - one pass over the snapshot
    session: Session,
    source: Source,
    scan: Scan,
    snapshot: Snapshot,
    links: list[relationships.Link],
    progress: Progress,
    plan: AiPlan | None = None,
) -> dict[str, Any]:
    profiles = build_profiles(snapshot)
    refs = relationships.references(snapshot, links)
    profiles = [replace(p, references=p.references or refs.get(p.key)) for p in profiles]
    fingerprints = {p.fingerprint for p in profiles if p.fingerprint}
    memos = {
        c.fingerprint: CorrectionMemo(
            type_key=c.type_key,
            pdpl_category=c.pdpl_category,
            special_flags=tuple(c.special_flags or ()),
            ndmo_level=c.ndmo_level,
            reason=c.reason,
            corrected_by=c.corrected_by_name,
            evidence_digest=c.evidence_digest,
        )
        for c in session.scalars(select(Correction).where(Correction.fingerprint.in_(fingerprints)))
    }
    context = ClassificationContext(
        source_name=source.name,
        source_description=source.business_description,
        corrections=memos,
        as_of_year=date.today().year,
    )
    # Rules first; then, if AI is connected, the model on the columns the rules left uncertain
    # (batched per table); the referee lets the model only raise. See ai/hybrid.py.
    plan = plan or AiPlan()
    progress(0.70)
    decided, ai_report = classify_hybrid(
        profiles, context, plan, progress=lambda f: progress(0.70 + 0.18 * f)
    )
    decisions = {d.key: d for d in decided}
    calibrated_for = ai_report.calibrated_for
    profile_by_key = {p.key: p for p in profiles}
    progress(0.88)

    existing_tables = {
        (t.schema_name, t.table_name): t
        for t in session.scalars(select(CatalogTable).where(CatalogTable.source_id == source.id))
    }
    existing_columns: dict[uuid.UUID, dict[str, CatalogColumn]] = {}
    for col in session.scalars(select(CatalogColumn).where(CatalogColumn.source_id == source.id)):
        existing_columns.setdefault(col.table_id, {})[col.column_name] = col
    orphan_by_column = {(link.from_table, link.from_column): link.orphan_rate for link in links}

    stats = {
        "tables": 0,
        "columns": 0,
        "personal": 0,
        "sensitive": 0,
        "needs_review": 0,
        "high_band": 0,
        "relationships_inferred": len(links),
        "memory_applied": 0,
        "changed": 0,
        "reopened": 0,
    }
    ai_stats = ai_report.as_dict()
    seen_tables: set[uuid.UUID] = set()
    table_rows: dict[str, CatalogTable] = {}
    elements: list[domain_rules.Element] = []
    for snap in snapshot.tables:
        schema = snap.schema or ""
        row = existing_tables.get((schema, snap.name))
        if row is None:
            row = CatalogTable(
                id=uuid.uuid4(), source_id=source.id, schema_name=schema, table_name=snap.name
            )
            session.add(row)
            session.flush()  # no ORM relationships: insert parents before children
        subject, _ = table_subject(snap.name, snap.schema)
        row.row_estimate = snap.row_estimate
        row.column_count = len(snap.columns)
        row.primary_key = list(snap.primary_key)
        row.foreign_keys = {
            "declared": [
                {
                    "columns": list(fk.columns),
                    "references": f"{fk.ref_schema}.{fk.ref_table}"
                    if fk.ref_schema
                    else fk.ref_table,
                    "ref_columns": list(fk.ref_columns),
                }
                for fk in snap.foreign_keys
            ]
        }
        row.comment = snap.comment
        row.subject = subject
        row.present = True
        row.last_scan_id = scan.id
        seen_tables.add(row.id)
        table_rows[snap.key] = row
        stats["tables"] += 1
        current = existing_columns.get(row.id, {})
        table_decisions: dict[str, ColumnDecision] = {}
        qualities: dict[str, dict[str, Any]] = {}
        master = _is_master(snap)
        consent_table = bool(
            {singular(w) for w in name_tokens(snap.name)} & {"consent", "preference", "optin"}
        )
        seen_columns: set[str] = set()
        for meta in snap.columns:
            key = column_key(snap.schema, snap.name, meta.name)
            decision = decisions[key]
            found = current.get(meta.name)
            is_new = found is None
            if found is not None:
                col = found
            else:
                col = CatalogColumn(
                    id=uuid.uuid4(),
                    source_id=source.id,
                    table_id=row.id,
                    column_name=meta.name,
                    fingerprint=profile_by_key[key].fingerprint or "",
                )
                session.add(col)
                session.flush()
            previous = decision_state(col) if not is_new else None
            previous_machine = dict(col.machine or {}) if not is_new else {}
            col.ordinal = meta.ordinal
            col.data_type = meta.data_type[:128]
            col.nullable = meta.nullable
            col.is_primary_key = meta.name in snap.primary_key
            col.is_foreign_key = any(meta.name in fk.columns for fk in snap.foreign_keys)
            col.references = refs.get(key) or next(
                (
                    f"{fk.ref_schema}.{fk.ref_table}.{fk.ref_columns[0]}"
                    for fk in snap.foreign_keys
                    if fk.columns == (meta.name,) and fk.ref_columns
                ),
                None,
            )
            col.comment = meta.comment
            col.fingerprint = profile_by_key[key].fingerprint or ""
            col.present = True
            col.last_scan_id = scan.id
            apply_decision(col, decision, snap, meta.name, calibrated_for)
            quality = quality_rules.column_quality(
                snap,
                meta.name,
                decision,
                orphan_rate=orphan_by_column.get((snap.key, meta.name)),
                master=master,
                person_table=subject == "person",
                consent_table=consent_table,
            )
            col.quality = quality
            qualities[meta.name] = quality
            table_decisions[meta.name] = decision
            seen_columns.add(meta.name)

            # Review state across rescans.
            machine_changed = bool(previous_machine) and (
                previous_machine.get("type_key") != decision.type_key
                or previous_machine.get("pdpl_category") != decision.pdpl_category
            )
            if decision.memory_applied:
                stats["memory_applied"] += 1
                if col.review_status != "corrected":
                    col.review_status = "corrected"
                    session.add(
                        ColumnHistory(
                            column_id=col.id,
                            action="memory_applied",
                            before=previous,
                            after=decision_state(col),
                            scan_id=scan.id,
                        )
                    )
                if decision.needs_review:
                    col.review_status = "pending"
            elif col.review_status in ("confirmed", "corrected") and machine_changed:
                col.review_status = "pending"
                stats["reopened"] += 1
            if is_new:
                session.add(
                    ColumnHistory(
                        column_id=col.id,
                        action="classified",
                        after=decision_state(col),
                        scan_id=scan.id,
                    )
                )
            elif previous and (
                change := classification_changed_payload(
                    col.id, previous, decision_state(col), system=source.name
                )
            ):
                stats["changed"] += 1
                session.add(
                    ColumnHistory(
                        column_id=col.id,
                        action="reclassified",
                        before=previous,
                        after=decision_state(col),
                        scan_id=scan.id,
                    )
                )
                events.publish(session, EVENT_CLASSIFICATION_CHANGED, change, source_module=MODULE)
            stats["columns"] += 1
            stats["personal"] += col.pdpl_category != "non_personal"
            stats["sensitive"] += col.pdpl_category == "sensitive"
            stats["needs_review"] += col.review_status == "pending" and col.band != "high"
            stats["high_band"] += col.band == "high"
            elements.append(
                domain_rules.Element(str(col.id), str(row.id), col.type_key, col.pdpl_category)
            )
        for name, gone in current.items():
            if name not in seen_columns:
                gone.present = False

        # Table roll-up: sensitivity, linkage, quality, restrictions, value.
        row.personal_columns = sum(
            1 for d in table_decisions.values() if d.pdpl_category != "non_personal"
        )
        row.sensitive_columns = sum(
            1 for d in table_decisions.values() if d.pdpl_category == "sensitive"
        )
        row.pdpl_max = max_pdpl(
            "non_personal", *(d.pdpl_category for d in table_decisions.values())
        )
        ndmo = max_ndmo("public", *(d.ndmo_level for d in table_decisions.values()))
        direct = any(
            d.identifier_strength == "direct" and d.pdpl_category != "non_personal"
            for d in table_decisions.values()
        )
        if direct and row.sensitive_columns:  # taxonomy linkage rule
            ndmo = max_ndmo(ndmo, "secret")
        row.ndmo_max = ndmo
        table_quality = quality_rules.table_quality(qualities)
        restriction_list = quality_rules.restrictions(
            snap, table_decisions, qualities, has_owner=bool(source.owner)
        )
        row.quality = table_quality
        row.restrictions = restriction_list
        row.value = quality_rules.value(table_quality, restriction_list)
    for gone_table in existing_tables.values():
        if gone_table.id not in seen_tables:
            gone_table.present = False
    session.flush()
    progress(0.93)

    # Relationships: declared + inferred, rebuilt each scan.
    session.execute(delete(Relationship).where(Relationship.source_id == source.id))
    for snap in snapshot.tables:
        for fk in snap.foreign_keys:
            target_key = f"{fk.ref_schema}.{fk.ref_table}" if fk.ref_schema else fk.ref_table
            if target_key in table_rows:
                session.add(
                    Relationship(
                        source_id=source.id,
                        from_table_id=table_rows[snap.key].id,
                        from_columns=list(fk.columns),
                        to_table_id=table_rows[target_key].id,
                        to_columns=list(fk.ref_columns),
                        declared=True,
                        confidence=1.0,
                        evidence={},
                        last_scan_id=scan.id,
                    )
                )
    for link in links:
        session.add(
            Relationship(
                source_id=source.id,
                from_table_id=table_rows[link.from_table].id,
                from_columns=[link.from_column],
                to_table_id=table_rows[link.to_table].id,
                to_columns=[link.to_column],
                declared=False,
                confidence=link.confidence,
                evidence={
                    "name_score": link.name_score,
                    "overlap": round(link.overlap, 3),
                    "checked": link.checked,
                    "orphan_rate": round(link.orphan_rate, 3),
                },
                last_scan_id=scan.id,
            )
        )

    rebuild_domains(session, source, elements, table_rows)
    progress(0.97)
    return {**stats, "ai": ai_stats}


def rebuild_domains(
    session: Session,
    source: Source,
    elements: list[domain_rules.Element],
    table_rows: dict[str, CatalogTable],
) -> None:
    drafts, _, table_dom = domain_rules.group(elements)
    names = {
        str(t.id): f"{t.schema_name}.{t.table_name}" if t.schema_name else t.table_name
        for t in table_rows.values()
    }
    for row in table_rows.values():
        row.domain_key = table_dom.get(str(row.id))
    existing = {
        d.key: d for d in session.scalars(select(Domain).where(Domain.source_id == source.id))
    }
    tax = taxonomy()
    for key, draft in drafts.items():
        generated = domain_rules.describe(draft, names)
        domain = existing.pop(key, None)
        if domain is None:
            domain = Domain(source_id=source.id, key=key)
            session.add(domain)
        if not domain.name:
            meta = tax.domains.get(key, {"en": key, "ar": key})
            domain.name = {"en": meta["en"], "ar": meta["ar"]}
        domain.generated = generated
        # A specialist's text is kept; an AI draft too (the describe job refreshes it).
        if domain.basis not in ("specialist_confirmed", ai_domains.AI_BASIS):
            domain.description = generated
        domain.stats = {
            "tables": len(draft.tables),
            "columns": len(draft.columns),
            "personal": draft.personal,
            "sensitive": draft.sensitive,
        }
        domain.tables = [
            {
                "id": tid,
                "schema": names[tid].rsplit(".", 1)[0] if "." in names[tid] else "",
                "name": names[tid].rsplit(".", 1)[-1],
                "columns": n,
            }
            for tid, n in draft.tables.most_common()
        ]
        domain.related = domain_rules.related_list(draft, names)
    for stale in existing.values():
        session.delete(stale)


def make_job_handler() -> Callable[[Session, JobContext], dict[str, Any] | None]:
    def handle(session: Session, context: JobContext) -> dict[str, Any] | None:
        scan_id = uuid.UUID(str(context.payload["scan_id"]))
        return run_scan(session, scan_id, context.set_progress)

    return handle
