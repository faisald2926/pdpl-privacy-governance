"""`discovery.describe_domain`: LLM-drafted bilingual domain descriptions.

The model sees only catalog metadata (domain, table names, counts of column types, related
domains and the templated text), never values. A draft is stored with basis `ai_suggested`
and the model's name; it stays editable, `reset` restores the templated text, and a
description a specialist confirmed is never overwritten.
"""

# ruff: noqa: E501 - prompt text is kept verbatim (line breaks would change the prompt)

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Callable
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.core.config import Settings, get_settings
from app.core.db import utcnow
from app.core.jobs import JobContext
from app.modules.discovery.ai.runtime import build_runtime
from app.modules.discovery.ai.tasks import DESCRIBE_DOMAIN, DomainDescriptionDraft
from app.modules.discovery.models import CatalogColumn, Domain, Source
from app.modules.discovery.taxonomy import taxonomy

log = structlog.get_logger(__name__)

JOB_KIND = "discovery.describe_domains"
AI_BASIS = "ai_suggested"
CONFIRMED = "specialist_confirmed"
SECTIONS = ("meaning", "contents", "boundaries", "relations")

SYSTEM = """You write short data-catalog descriptions for a privacy team, in English and Arabic.
Use only the facts given (domain, tables, counts, related domains, draft text); do not invent tables, columns, purposes or numbers. Plain, formal sentences.
meaning: what the domain is about (1 sentence). contents: what it holds, naming the main tables and element types (1-2 sentences). boundaries: what belongs here and what does not, with the personal and sensitive counts (1-2 sentences). relations: which other domains it connects to and through which tables (1 sentence).
Language: every *_en field is written in English only. Every *_ar field is its translation into Modern Standard Arabic (table names stay as given). Never put Arabic in an *_en field. Answer JSON only.
اكتب الحقول المنتهية بـ _en بالإنجليزية فقط، والحقول المنتهية بـ _ar بالعربية الفصحى، دون اختلاق معلومات."""


def domain_prompt(
    domain: Domain, source_name: str, type_counts: Counter[str], generated: dict[str, Any]
) -> str:
    tax = taxonomy()
    name = domain.name or {}
    lines = [
        f"Source: {source_name}",
        f"Domain: {name.get('en', domain.key)} / {name.get('ar', domain.key)} (key {domain.key})",
        "Stats: " + json.dumps(domain.stats or {}, ensure_ascii=False),
        "Tables (name: columns in this domain): "
        + ", ".join(f"{t.get('name')}: {t.get('columns')}" for t in (domain.tables or [])[:12]),
        "Element types (count): "
        + ", ".join(f"{tax.type(k).en} ({n})" for k, n in type_counts.most_common(10)),
        "Related domains: "
        + (
            "; ".join(
                f"{tax.domains.get(r.get('key', ''), {}).get('en', r.get('key'))} via {r.get('via')}"
                for r in (domain.related or [])[:5]
            )
            or "none"
        ),
        "Draft (templated) description:",
    ]
    for section in SECTIONS:
        text = (generated.get(section) or {}).get("en", "")
        lines.append(f"- {section}: {text}")
    return "\n".join(lines)


def draft_to_description(draft: DomainDescriptionDraft) -> dict[str, dict[str, str]]:
    return {
        "meaning": {"en": draft.meaning_en, "ar": draft.meaning_ar},
        "contents": {"en": draft.contents_en, "ar": draft.contents_ar},
        "boundaries": {"en": draft.boundaries_en, "ar": draft.boundaries_ar},
        "relations": {"en": draft.relations_en, "ar": draft.relations_ar},
    }


_ARABIC_LETTER = re.compile(r"[ء-يٱ-ۓ]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")


def in_language(text: str, lang: str) -> bool:
    """English text is mostly Latin letters; Arabic text mostly Arabic letters (it may name
    tables in Latin script)."""
    arabic = len(_ARABIC_LETTER.findall(text))
    latin = len(_LATIN_LETTER.findall(text))
    total = arabic + latin
    if not text.strip() or not total:
        return False
    return latin / total >= 0.8 if lang == "en" else arabic / total >= 0.4


def merge_draft(
    draft: dict[str, dict[str, str]], generated: dict[str, Any]
) -> tuple[dict[str, dict[str, str]], int]:
    """Keep each drafted field that is in the right language; otherwise the templated text.
    Returns the description and how many drafted fields were kept."""
    out: dict[str, dict[str, str]] = {}
    kept = 0
    for section in SECTIONS:
        template = generated.get(section) or {}
        out[section] = {}
        for lang in ("en", "ar"):
            text = (draft.get(section) or {}).get(lang, "").strip()
            if in_language(text, lang):
                out[section][lang] = text
                kept += 1
            else:
                out[section][lang] = str(template.get(lang, ""))
    return out, kept


def describe_domains(
    session: Session,
    settings: Settings,
    source_id: uuid.UUID,
    domain_ids: list[uuid.UUID] | None = None,
) -> dict[str, Any]:
    """Draft descriptions for a source's domains that no specialist has confirmed."""
    runtime = build_runtime(session, settings)
    if not runtime.connected:
        return {"status": "unavailable", "reason": runtime.reason, "drafted": 0}
    source = session.get(Source, source_id)
    if source is None:
        return {"status": "missing_source", "drafted": 0}
    query = select(Domain).where(Domain.source_id == source_id)
    if domain_ids:
        query = query.where(Domain.id.in_(domain_ids))
    domains = list(session.scalars(query))
    types: dict[str, Counter[str]] = {}
    for domain_key, type_key in session.execute(
        select(CatalogColumn.domain_key, CatalogColumn.type_key).where(
            CatalogColumn.source_id == source_id, CatalogColumn.present.is_(True)
        )
    ):
        types.setdefault(domain_key or "", Counter())[type_key] += 1
    service = AiService(
        runtime.provider,
        models={DESCRIBE_DOMAIN.key: runtime.describe_model},
        timeout_s=runtime.timeout_s,
    )
    drafted, failed = 0, Counter[str]()
    for domain in domains:
        if domain.basis == CONFIRMED:
            continue
        prompt = domain_prompt(
            domain, source.name, types.get(domain.key, Counter()), dict(domain.generated or {})
        )
        try:
            draft = service.run(DESCRIBE_DOMAIN, prompt, system=SYSTEM)
        except AiError as exc:
            failed[exc.code] += 1
            continue
        description, kept = merge_draft(draft_to_description(draft), dict(domain.generated or {}))
        if kept == 0:
            failed["ai_invalid_output"] += 1
            continue
        if kept < 2 * len(SECTIONS):
            failed["ai_wrong_language_fields"] += 2 * len(SECTIONS) - kept
        session.refresh(domain)
        if domain.basis == CONFIRMED:  # a specialist confirmed it while the model was writing
            continue
        domain.description = description
        domain.basis = AI_BASIS
        domain.stats = {
            **(domain.stats or {}),
            "ai_model": runtime.describe_model,
            "ai_at": utcnow().isoformat(),
            "ai_fields": kept,
        }
        drafted += 1
    log.info("discovery_domains_described", source_id=str(source_id), drafted=drafted)
    return {
        "status": "ok" if drafted or not domains else "failed",
        "model": runtime.describe_model,
        "drafted": drafted,
        "errors": dict(failed),
    }


def make_job_handler(
    settings_factory: Callable[[], Settings] = get_settings,
) -> Callable[[Session, JobContext], dict[str, Any] | None]:
    def handle(session: Session, context: JobContext) -> dict[str, Any] | None:
        ids = [uuid.UUID(str(i)) for i in context.payload.get("domain_ids") or []]
        return describe_domains(
            session,
            settings_factory(),
            uuid.UUID(str(context.payload["source_id"])),
            ids or None,
        )

    return handle
