"""How well does each model draft `discovery.describe_domain`? (the seeded Rawabi Retail domains)

    cd backend
    DATABASE_URL=<seeded database, read only> uv run python ../ml/eval_tasks/discovery_describe_domain.py
    ... --offline              # cached answers only (no GPU)
    ... --models qwen3:8b      # one model (a batch)
    ... --refresh              # ask again and overwrite the cache

For every domain of the seeded "Rawabi Retail" source, the product's own code builds the prompt
(`domain_prompt` + `SYSTEM`: catalog metadata only, never a value), the model drafts the eight
fields (meaning, contents, boundaries, relations; English and Arabic) through the task's JSON
schema, and the shipped merge (`merge_draft`) keeps each field written in the right language and
keeps the templated text for the others. Counted per model:

- **fields kept** (the primary metric): drafted fields the product shows; the rest are
  *wrong-language* fields replaced by the template; a draft with no field kept is not stored;
- **invented table names**: `schema.table` names in a kept field that are not in the prompt;
- **numbers not in the prompt**: digits in a kept field that the prompt does not contain;
- latency per draft.

Nothing is written to the database. Results: backend/app/modules/discovery/eval_results/
describe_domain.json; cached answers: ml/eval_tasks/cache/discovery.describe_domain/.
"""

from __future__ import annotations

import argparse
import re
import statistics
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from common import BACKEND, CachingProvider, provider, write_json
from sqlalchemy import select

from app.core.ai.providers import AiError
from app.core.ai.service import AiService
from app.core.config import get_settings
from app.core.db import Database
from app.modules.discovery.ai.domains import (
    SECTIONS,
    SYSTEM,
    domain_prompt,
    draft_to_description,
    in_language,
)
from app.modules.discovery.ai.tasks import DESCRIBE_DOMAIN
from app.modules.discovery.models import CatalogColumn, Domain, Source

OUT = BACKEND / "app" / "modules" / "discovery" / "eval_results" / "describe_domain.json"
MODELS = ("iKhalid/ALLaM:7b", "qwen3:8b")
SOURCE = "Rawabi Retail"
_TABLE = re.compile(r"\b[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\b")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def load_prompts() -> list[dict[str, Any]]:
    """The prompts the product would send for each domain of the demo source (read only)."""
    settings = get_settings()
    db = Database(settings.database_url)
    out: list[dict[str, Any]] = []
    with db.session() as session:
        source = session.scalars(select(Source).where(Source.name == SOURCE)).first()
        if source is None:
            raise SystemExit(f"no source named {SOURCE!r}: seed the demo first")
        types: dict[str, Counter[str]] = {}
        for domain_key, type_key in session.execute(
            select(CatalogColumn.domain_key, CatalogColumn.type_key).where(
                CatalogColumn.source_id == source.id, CatalogColumn.present.is_(True)
            )
        ):
            types.setdefault(domain_key or "", Counter())[type_key] += 1
        domains = session.scalars(
            select(Domain).where(Domain.source_id == source.id).order_by(Domain.key)
        )
        for domain in domains:
            generated = dict(domain.generated or {})
            out.append(
                {
                    "key": domain.key,
                    "prompt": domain_prompt(
                        domain, source.name, types.get(domain.key, Counter()), generated
                    ),
                }
            )
    return out


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text.translate(_ARABIC_DIGITS))}


def run_model(model: str, prompts: list[dict[str, Any]], cached: CachingProvider) -> dict[str, Any]:
    service = AiService(cached, models={DESCRIBE_DOMAIN.key: model}, timeout_s=600)
    counts: Counter[str] = Counter()
    before = len(cached.seconds)
    rows = []
    for item in prompts:
        prompt = item["prompt"]
        try:
            draft = service.run(DESCRIBE_DOMAIN, prompt, system=SYSTEM)
        except AiError as exc:
            counts[f"error_{exc.code}"] += 1
            rows.append({"domain": item["key"], "error": exc.code})
            continue
        counts["answers"] += 1
        description = draft_to_description(draft)
        allowed_tables = set(_TABLE.findall(prompt))
        allowed_numbers = _numbers(prompt)
        kept = wrong = invented = numbers = 0
        wrong_fields = []
        for section in SECTIONS:
            for lang in ("en", "ar"):
                text = description[section][lang].strip()
                if not in_language(text, lang):
                    wrong += 1
                    wrong_fields.append(f"{section}_{lang}")
                    continue
                kept += 1
                invented += len(set(_TABLE.findall(text)) - allowed_tables)
                numbers += len(_numbers(text) - allowed_numbers)
        counts["fields_kept"] += kept
        counts["fields_wrong_language"] += wrong
        counts["invented_tables"] += invented
        counts["numbers_not_in_prompt"] += numbers
        counts["drafts_all_kept"] += int(kept == 2 * len(SECTIONS))
        counts["drafts_none_kept"] += int(kept == 0)
        rows.append(
            {
                "domain": item["key"],
                "kept": kept,
                "wrong_language": wrong_fields,
                "invented_tables": invented,
                "numbers_not_in_prompt": numbers,
            }
        )
    seconds = cached.seconds[before:]
    fields = 2 * len(SECTIONS) * len(prompts)
    return {
        "domains": len(prompts),
        "fields": fields,
        "fields_kept": counts["fields_kept"],
        "fields_kept_share": round(counts["fields_kept"] / fields, 3) if fields else None,
        "fields_wrong_language": counts["fields_wrong_language"],
        "drafts_all_fields_kept": counts["drafts_all_kept"],
        "drafts_not_stored": counts["drafts_none_kept"] + sum(
            v for k, v in counts.items() if k.startswith("error_")
        ),
        "invented_tables": counts["invented_tables"],
        "numbers_not_in_prompt": counts["numbers_not_in_prompt"],
        "errors": {k: v for k, v in counts.items() if k.startswith("error_")},
        "latency_s": {
            "median": round(statistics.median(seconds), 2) if seconds else None,
            "max": round(max(seconds), 2) if seconds else None,
        },
        "per_domain": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument(
        "--refresh", action="store_true", help="ask the models again and overwrite the cache"
    )
    args = parser.parse_args()
    prompts = load_prompts()
    cached = provider(args.offline, refresh=args.refresh)
    results = {model: run_model(model, prompts, cached) for model in args.models}
    write_json(
        OUT,
        {
            "task": DESCRIBE_DOMAIN.key,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source": SOURCE,
            "primary_metric": "fields_kept (drafted fields in the right language, shown as drafted)",
            "cache": {"hits": cached.hits, "misses": cached.misses, "changed": cached.changed},
            "results": results,
        },
    )
    for model, r in results.items():
        print(
            f"{model}: kept {r['fields_kept']}/{r['fields']}, wrong language "
            f"{r['fields_wrong_language']}, invented tables {r['invented_tables']}, "
            f"numbers {r['numbers_not_in_prompt']}, median {r['latency_s']['median']} s"
        )
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
