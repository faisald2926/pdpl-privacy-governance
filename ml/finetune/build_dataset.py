"""Build the Phase-5 fine-tuning set for `discovery.classify_column` (ALLaM-7B, QLoRA).

    cd backend
    uv run python ../ml/finetune/build_dataset.py            # -> ml/finetune/data/{train,dev}.jsonl

Inputs, split by database (`ml/finetune/splits.json`, never by column):
- synthetic databases: profiles and masked samples read from target-db (localhost:5434) by
  Discovery's own connector and profiler, cached by the evaluation harness
  (`ml/eval/.cache/profiles/<db>.json`); ground truth from `data/synthetic/output/<db>/labels.json`.
- public gold set (`data/gold`): metadata only, fed exactly as the harness feeds it.

Prompts come from Discovery's prompt contract (`build_messages`, the same batching and name
tagging as a scan) and targets are the exact JSON `parse_response` accepts, rendered with
`render_answer` and checked by a round trip. Train tables are augmented (renamed columns in
other naming styles, shuffled order, fewer sampled values, comments dropped or added); the dev
set is not. Token lengths are measured afterwards in WSL with ALLaM's own tokenizer
(`token_stats.py`), which also drops over-long examples.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for _path in (HERE, REPO / "ml" / "eval", REPO / "backend"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import augment as aug  # noqa: E402
from discovery_eval.datasets import cached_profiles, verify_gold_checksums  # noqa: E402

from app.modules.discovery.ai.hybrid import column_input, is_given_name  # noqa: E402
from app.modules.discovery.ai.prompt import (  # noqa: E402
    DEFAULT_BATCH,
    MEANING_CHARS,
    PROMPT_VERSION,
    RATIONALE_CHARS,
    ColumnAiLabel,
    TableContext,
    build_messages,
    column_digest,
    flag_keys,
    parse_response,
    plan_batches,
    render_answer,
)
from app.modules.discovery.classification import (  # noqa: E402
    ClassificationContext,
    ColumnProfile,
    classify_columns,
)
from app.modules.discovery.eval import SYNTHETIC_OUTPUT, gold_batch, gold_rows  # noqa: E402
from app.modules.discovery.taxonomy import SENSITIVE_FLAGS, taxonomy  # noqa: E402

SPLITS = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
OUT = HERE / "data"


@dataclass(frozen=True)
class Truth:
    type: str
    pdpl: str
    flags: tuple[str, ...]
    ndmo: str
    meaning_en: str
    meaning_ar: str


# ------------------------------------------------------------------ rationale templates
FLAG_WORDS = {
    "health": "health",
    "genetic": "genetic",
    "biometric": "biometric",
    "criminal": "criminal-record",
    "belief": "belief",
    "ethnic": "tribal or ethnic origin",
    "parent_unknown": "unknown-parentage",
}
VALUE_HINTS = {
    "national_id": "10 digits starting with 1",
    "iqama_number": "10 digits starting with 2",
    "passport_number": "passport numbers",
    "phone": "phone numbers",
    "email": "e-mail addresses",
    "iban": "SA IBANs",
    "card_number": "card numbers",
    "card_token_or_last4": "card tokens or last digits",
    "geolocation": "coordinates",
    "ip_address": "IP addresses",
    "date_of_birth": "birth dates",
    "full_name": "personal names",
    "postal_code": "postal codes",
    "national_address": "short national addresses",
    "device_id": "device identifiers",
    "credential_secret": "hashes or secrets",
    "blood_type": "blood groups",
    "gender": "gender values",
    "timestamp": "timestamps",
    "transaction_amount": "amounts",
    "internal_reference": "codes or keys",
    "business_metric": "figures",
}
_TAG = re.compile(r"\[[A-Z_]+\]")


def _short(text: str, limit: int) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _lower_first(text: str) -> str:
    """'Customer name' -> 'customer name', but 'IBAN of the supplier' stays."""
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def rationale(profile: ColumnProfile, truth: Truth, style: str, digest: dict[str, Any]) -> str:
    """One short sentence grounded in what the prompt shows (name, comment, values)."""
    if "excerpts" in digest:
        tags = sorted({t for e in digest["excerpts"] for t in _TAG.findall(e)})
        evidence = "Free text" + (f" with {', '.join(tags[:3])}" if tags else " about people")
    elif style in ("cryptic", "misleading") and "shapes" in digest and truth.type in VALUE_HINTS:
        evidence = f"Values look like {VALUE_HINTS[truth.type]}"
    elif profile.comment and style.startswith("cryptic"):
        evidence = f"Comment says {_short(profile.comment, 40)}"
    else:
        evidence = f"'{_short(profile.column, 28)}' = {_lower_first(truth.meaning_en)}"
    special = [f for f in truth.flags if f in SENSITIVE_FLAGS]
    if truth.pdpl == "sensitive":
        kind = FLAG_WORDS.get(special[0], "special-category") if special else "special-category"
        clause = f"{kind} data, sensitive"
    elif truth.pdpl == "personal":
        clause = "about an identifiable person"
    else:
        clause = "identifies no person"
    return _short(f"{evidence}; {clause}.", RATIONALE_CHARS)


def answer_for(
    batch: Sequence[ColumnProfile], view: aug.TableView, truths: dict[str, Truth]
) -> list[ColumnAiLabel]:
    labels = []
    for profile in batch:
        truth = truths[view.labelled[profile.key]]
        digest = column_digest(column_input(profile), is_name=is_given_name)
        labels.append(
            ColumnAiLabel(
                column=profile.column,
                type_key=truth.type,
                pdpl=truth.pdpl,
                flags=tuple(sorted(truth.flags)),
                ndmo=truth.ndmo,
                meaning_en=_short(truth.meaning_en, MEANING_CHARS),
                meaning_ar=_short(truth.meaning_ar, MEANING_CHARS),
                rationale=rationale(profile, truth, view.styles.get(profile.key, "clear"), digest),
            )
        )
    return labels


# ------------------------------------------------------------------ base views
def _group(profiles: Iterable[ColumnProfile]) -> dict[str, list[ColumnProfile]]:
    tables: dict[str, list[ColumnProfile]] = defaultdict(list)
    for profile in profiles:
        tables[profile.table_key].append(profile)
    return tables


def synthetic_views(db: str) -> tuple[list[aug.TableView], dict[str, Truth], set[str]]:
    data = json.loads((SYNTHETIC_OUTPUT / db / "labels.json").read_text(encoding="utf-8"))
    entries = {f"{c['schema']}.{c['table']}.{c['column']}": c for c in data["columns"]}
    tables = {f"{t['schema']}.{t['table']}": t for t in data["tables"]}
    truths = {
        f"{db}:{key}": Truth(
            c["type"], c["pdpl"], tuple(c["flags"]), c["ndmo"], c["meaning_en"], c["meaning_ar"]
        )
        for key, c in entries.items()
    }
    profiles = cached_profiles(db)
    decisions = classify_columns(profiles, ClassificationContext())
    uncertain = {d.key for d in decisions if d.band != "high"}
    views = []
    for table_key, columns in _group(profiles).items():
        info = tables.get(table_key, {})
        labelled = {p.key: f"{db}:{p.key}" for p in columns if p.key in entries}
        views.append(
            aug.TableView(
                dataset=db,
                table_key=table_key,
                columns=columns,
                labelled=labelled,
                meanings={
                    lk: aug.Meaning(truths[lk].meaning_en, truths[lk].meaning_ar)
                    for lk in labelled.values()
                },
                gold_types={lk: truths[lk].type for lk in labelled.values()},
                styles={
                    p.key: entries[p.key].get("naming_style", "clear")
                    for p in columns
                    if p.key in entries
                },
                table_comment=info.get("description_en"),
                table_comment_ar=info.get("description_ar"),
                source_name=data.get("company_en", ""),
                kind="synthetic",
            )
        )
    return views, truths, {f"{db}:{k}" for k in uncertain}


def _gold_meaning(row: dict[str, Any]) -> str:
    """A short English meaning: the description when it is a short phrase that says more than
    the column name, otherwise the taxonomy's name of the type."""
    desc = " ".join(str(row.get("description") or "").split())
    name = str(row["column"]).strip().lower()
    if desc and desc.lower() != name and len(desc.split()) <= 6 and len(desc) <= MEANING_CHARS:
        return desc
    return taxonomy().type(row["type"]).en


def gold_views(split: str) -> tuple[list[aug.TableView], dict[str, Truth], set[str]]:
    rows = gold_rows(split)
    profiles, labels = gold_batch(rows)  # exactly as the harness builds them
    by_key = {f"{r['database']}.{r['table']}.{r['column']}": r for r in rows}
    truths = {
        f"gold:{key}": Truth(
            r["type"],
            r["pdpl"],
            tuple(r.get("flags") or ()),
            r["ndmo"],
            _gold_meaning(r),
            taxonomy().type(r["type"]).ar,
        )
        for key, r in by_key.items()
        if key in labels
    }
    views = []
    for table_key, columns in _group(profiles).items():
        labelled = {p.key: f"gold:{p.key}" for p in columns if p.key in labels}
        if not labelled:
            continue
        views.append(
            aug.TableView(
                dataset=f"gold_{split}",
                table_key=table_key,
                columns=columns,
                labelled=labelled,
                meanings={
                    lk: aug.Meaning(truths[lk].meaning_en, truths[lk].meaning_ar)
                    for lk in labelled.values()
                },
                gold_types={lk: truths[lk].type for lk in labelled.values()},
                styles=dict.fromkeys(labelled, "clear"),
                source_name=(columns[0].schema or "").replace("_", " ").title(),
                kind="gold",
            )
        )
    # gold rows have no values: nothing reaches the high band, so selective = every labelled column
    return views, truths, set(truths)


# ------------------------------------------------------------------ examples
def table_ctx(view: aug.TableView, *, source: bool, comment: str | None) -> TableContext:
    first = view.columns[0]
    return TableContext(
        name=first.table,
        schema=first.schema,
        columns=tuple(c.column for c in view.columns),
        comment=comment,
        row_count=first.row_count,
        source=view.source_name if source else "",
    )


def batches(
    view: aug.TableView, asked: Sequence[ColumnProfile], tctx: TableContext
) -> list[list[ColumnProfile]]:
    by_name = {c.column: c for c in asked}
    planned = plan_batches(tctx, [column_input(c) for c in asked], DEFAULT_BATCH)
    return [[by_name[c.name] for c in batch] for batch in planned]


def example(
    view: aug.TableView,
    batch: Sequence[ColumnProfile],
    tctx: TableContext,
    truths: dict[str, Truth],
    *,
    split: str,
    variant: str,
) -> dict[str, Any]:
    inputs = [column_input(c) for c in batch]
    messages = build_messages(tctx, inputs, is_name=is_given_name)
    labels = answer_for(batch, view, truths)
    answer = render_answer(labels)
    if parse_response(answer, inputs) != labels:
        raise AssertionError(f"target does not round-trip for {view.table_key}")
    digest = hashlib.sha256(
        json.dumps([messages[1]["content"], answer], ensure_ascii=False).encode()
    ).hexdigest()
    return {
        "id": digest[:16],
        "split": split,
        "dataset": view.dataset,
        "table": view.table_key,
        "variant": variant,
        "n_columns": len(batch),
        "types": [label.type_key for label in labels],
        "pdpl": [label.pdpl for label in labels],
        "styles": [view.styles.get(c.key, "clear") for c in batch],
        "messages": [*messages, {"role": "assistant", "content": answer}],
    }


def original_examples(
    view: aug.TableView, truths: dict[str, Truth], uncertain: set[str], split: str
) -> list[dict[str, Any]]:
    """Exactly what inference sends: selective (columns not in the rules' high band) and all."""
    tctx = table_ctx(view, source=False, comment=None)
    labelled = [c for c in view.columns if c.key in view.labelled]
    selective = [c for c in labelled if view.labelled[c.key] in uncertain]
    out = []
    for mode, asked in (("selective", selective), ("all", labelled)):
        for batch in batches(view, asked, tctx) if asked else []:
            out.append(example(view, batch, tctx, truths, split=split, variant=f"orig-{mode}"))
    return out


def rarity(truths: dict[str, Truth], keys: Iterable[str]) -> dict[str, float]:
    counts = Counter(truths[k].type for k in keys)
    return {k: 1.0 / math.sqrt(counts[truths[k].type]) for k in keys}


def augmented_examples(
    view: aug.TableView,
    truths: dict[str, Truth],
    weights: dict[str, float],
    rng: random.Random,
    variants: int,
) -> list[dict[str, Any]]:
    out = []
    for _ in range(variants):
        new, style = aug.augment(view, rng)
        comment = None
        if new.kind == "synthetic" and rng.random() < 0.15:
            comment = new.table_comment_ar if rng.random() < 0.4 else new.table_comment
        tctx = table_ctx(new, source=rng.random() < 0.3, comment=comment)
        labelled = [c for c in new.columns if c.key in new.labelled]
        if rng.random() < 0.5 or len(labelled) <= 2:
            asked = labelled
        else:  # a selective-like subset, weighted towards rare and sensitive types
            k = rng.randint(1, min(DEFAULT_BATCH, len(labelled)))
            pool = list(labelled)
            chosen: list[ColumnProfile] = []
            for _ in range(k):
                w = [weights[new.labelled[c.key]] for c in pool]
                pick = rng.choices(range(len(pool)), w)[0]
                chosen.append(pool.pop(pick))
            asked = [c for c in labelled if c in chosen]  # keep table order
        for batch in batches(new, asked, tctx):
            out.append(example(new, batch, tctx, truths, split="train", variant=f"aug-{style}"))
    return out


def dedupe(examples: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    prompts: set[str] = set()
    out = []
    for ex in examples:
        user = ex["messages"][1]["content"]
        if ex["id"] in seen or user in prompts:
            continue
        seen.add(ex["id"])
        prompts.add(user)
        out.append(ex)
    return out


def _write(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    columns = sum(r["n_columns"] for r in rows)
    return {
        "examples": len(rows),
        "column_answers": columns,
        "by_dataset": dict(Counter(r["dataset"] for r in rows)),
        "by_variant": dict(Counter(r["variant"] for r in rows)),
        "pdpl": dict(Counter(p for r in rows for p in r["pdpl"])),
        "types": dict(Counter(t for r in rows for t in r["types"]).most_common()),
        "naming_styles": dict(Counter(s for r in rows for s in r["styles"]).most_common()),
        "batch_sizes": dict(sorted(Counter(r["n_columns"] for r in rows).items())),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seed", type=int, default=20261125)
    parser.add_argument("--variants", type=int, default=6, help="augmented copies per table (mean)")
    parser.add_argument("--max-variants", type=int, default=24)
    parser.add_argument(
        "--kind-scale",
        default="synthetic=1.6,gold=0.6",
        help="variant multiplier per source kind (synthetic tables carry values)",
    )
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)
    verify_gold_checksums()
    rng = random.Random(args.seed)  # noqa: S311 - reproducible augmentation, not security
    if not set(flag_keys()) >= set(FLAG_WORDS):
        raise SystemExit("FLAG_WORDS names a flag the taxonomy does not have")

    train_views: list[tuple[aug.TableView, dict[str, Truth], set[str]]] = []
    for db in SPLITS["train"]["synthetic"]:
        views, truths, uncertain = synthetic_views(db)
        train_views += [(v, truths, uncertain) for v in views]
    for name in SPLITS["train"]["gold"]:
        views, truths, uncertain = gold_views(name.removeprefix("gold_"))
        train_views += [(v, truths, uncertain) for v in views]

    dev: list[dict[str, Any]] = []
    for db in SPLITS["dev"]["synthetic"]:
        views, truths, uncertain = synthetic_views(db)
        for view in views:
            dev += original_examples(view, truths, uncertain, "dev")
    for name in SPLITS["dev"]["gold"]:
        views, truths, uncertain = gold_views(name.removeprefix("gold_"))
        for view in views:
            dev += original_examples(view, truths, uncertain, "dev")

    all_truths: dict[str, Truth] = {}
    for _, truths, _ in train_views:
        all_truths.update(truths)
    weights = rarity(all_truths, all_truths)
    for key, truth in all_truths.items():
        if truth.pdpl == "sensitive":
            weights[key] *= 2.0

    table_weight = {
        id(view): sum(weights[k] for k in view.labelled.values()) / max(1, len(view.labelled))
        for view, _, _ in train_views
    }
    median = sorted(table_weight.values())[len(table_weight) // 2]
    scale = {k: float(v) for k, v in (item.split("=") for item in args.kind_scale.split(","))}
    train: list[dict[str, Any]] = []
    for view, truths, uncertain in train_views:
        train += original_examples(view, truths, uncertain, "train")
        n = round(args.variants * scale.get(view.kind, 1.0) * table_weight[id(view)] / median)
        n = max(1, min(args.max_variants, n))
        train += augmented_examples(view, truths, weights, rng, n)

    train, dev = dedupe(train), dedupe(dev)
    dev_prompts = {r["messages"][1]["content"] for r in dev}
    if any(r["messages"][1]["content"] in dev_prompts for r in train):
        raise SystemExit("a train prompt equals a dev prompt")
    rng.shuffle(train)
    out = Path(args.out)
    _write(out / "train.jsonl", train)
    _write(out / "dev.jsonl", dev)
    report = {
        "prompt_version": PROMPT_VERSION,
        "seed": args.seed,
        "variants": args.variants,
        "kind_scale": args.kind_scale,
        "splits": {k: SPLITS[k] for k in ("train", "dev", "test")},
        "train": summary(train),
        "dev": summary(dev),
    }
    (out / "build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: report[k]["examples"] for k in ("train", "dev")}))
    print(json.dumps(report["train"]["pdpl"]), json.dumps(report["train"]["by_variant"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
