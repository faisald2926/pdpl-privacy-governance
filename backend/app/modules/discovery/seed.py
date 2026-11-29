"""Demo state for the fictional company Rawabi Retail (روابي للتجزئة). Idempotent.

Registers the read-only "Rawabi Retail" source (TARGET_DB_HOST / TARGET_DB_PORT_INTERNAL,
database rawabi_retail, role mizan_reader), records one specialist correction in memory
(supplier IBANs belong to companies) and runs the first scan inline, so the demo opens
with a populated catalog and a review queue. If the demo database is unreachable the scan
is queued for the worker instead.
"""

from __future__ import annotations

import os
from pathlib import Path

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.jobs import JobError, enqueue
from app.core.security.secret_box import SecretBox
from app.modules.discovery.ai.runtime import build_runtime
from app.modules.discovery.models import Correction, Scan, Source
from app.modules.discovery.profiling import fingerprint
from app.modules.discovery.scan import JOB_KIND, MODULE, connection_config, run_scan
from app.modules.discovery.service import connection_status, test_config

log = structlog.get_logger(__name__)

DEMO_NAME = "Rawabi Retail"


def _env(key: str, default: str = "") -> str:
    value = os.environ.get(key)
    if value:
        return value
    for path in (Path.cwd() / ".env", Path.cwd().parent / ".env"):
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                name, sep, raw = line.partition("=")
                if sep and name.strip() == key and raw.strip():
                    return raw.strip()
    return default


def seed_demo(session: Session) -> None:
    settings = get_settings()
    source = session.scalars(select(Source).where(Source.name == DEMO_NAME)).first()
    if source is None:
        source = Source(
            name=DEMO_NAME,
            kind="postgresql",
            owner=(
                "Noura Al-Harbi, Chief Data Officer (Data Office) / نورة الحربي، رئيسة البيانات"
            ),
            business_description=(
                "Rawabi Retail's operational database: stores and online shop, customers and "
                "loyalty, "
                "orders and payments, delivery, customer support, marketing and HR. "
                "قاعدة البيانات التشغيلية لشركة روابي للتجزئة: "
                "الفروع والمتجر الإلكتروني والعملاء "
                "والولاء والطلبات والمدفوعات والتوصيل والدعم والتسويق والموارد البشرية."
            ),
            environment="production",
            access_limits=(
                "Read-only role mizan_reader; results on the hr and legacy schemas are restricted "
                "to the privacy office. "
                "دور للقراءة فقط؛ نتائج مخططي الموارد البشرية والبيانات القديمة لمكتب الخصوصية فقط."
            ),
            visible_to_roles=[],
            connection={
                "host": _env("TARGET_DB_HOST", "target-db"),
                "port": int(_env("TARGET_DB_PORT_INTERNAL", "5432")),
                "database": "rawabi_retail",
                "username": "mizan_reader",
                "sslmode": "prefer",
                "schemas": [],
            },
            sample_size=500,
        )
        password = _env("TARGET_DB_READER_PASSWORD")
        if password:
            source.secret_encrypted = SecretBox.from_settings(settings).encrypt(password)
        session.add(source)
        session.flush()
        audit.record(
            session,
            actor=None,
            action="discovery.source.created",
            entity_type="source",
            entity_id=source.id,
            summary={"kind": "postgresql", "seed": True},
            module=MODULE,
        )

    memo_key = fingerprint("finance", "suppliers", "iban", "varchar(34)")
    if (
        session.scalars(select(Correction).where(Correction.fingerprint == memo_key)).first()
        is None
    ):
        session.add(
            Correction(
                fingerprint=memo_key,
                column_label="finance.suppliers.iban",
                type_key="iban",
                pdpl_category="non_personal",
                special_flags=["financial"],
                ndmo_level="confidential",
                reason="Supplier IBANs belong to companies (legal entities), not natural persons. "
                "حسابات الموردين لمنشآت لا لأشخاص طبيعيين.",
                corrected_by_name="privacy_officer",
            )
        )
    session.flush()

    if source.connection_check is None:  # show the read-only check in the demo
        check = test_config(connection_config(source, settings))
        source.connection_check = check
        source.connection_status = connection_status(check)

    done = session.scalars(
        select(Scan).where(Scan.source_id == source.id, Scan.status == "succeeded")
    ).first()
    if done is not None:
        return
    scan = Scan(source_id=source.id, status="queued", stats={}, triggered_by_name="seed")
    session.add(scan)
    session.commit()
    try:
        # Rules-only inline (seconds); with a connected model the worker adds the AI pass.
        run_scan(session, scan.id, lambda _: None, settings, use_ai=False)
        if build_runtime(session, settings).connected:
            rescan = Scan(source_id=source.id, status="queued", stats={}, triggered_by_name="seed")
            session.add(rescan)
            session.flush()
            rescan.job_id = enqueue(
                session,
                JOB_KIND,
                {"scan_id": str(rescan.id), "source_id": str(source.id)},
                max_attempts=3,
            ).id
    except JobError as exc:  # demo DB not reachable yet: queue the scan for the worker
        session.rollback()
        log.warning("discovery_seed_scan_queued", error=exc.code)
        scan = session.get_one(Scan, scan.id)
        scan.job_id = enqueue(
            session,
            JOB_KIND,
            {"scan_id": str(scan.id), "source_id": str(source.id)},
            max_attempts=5,
        ).id
