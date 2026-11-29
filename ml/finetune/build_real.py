"""Phase 8: the v2 fine-tuning set = the Phase-5 examples, unchanged, plus real public tables.

    cd backend
    uv run python ../ml/finetune/build_real.py --v1 <dir with v1 train.fit.jsonl, dev.fit.jsonl> \
        --variants 0 --out ../ml/finetune/data_v2a      # mix A: real originals only
    uv run python ../ml/finetune/build_real.py --v1 ... --variants 1 --out ../ml/finetune/data_v2b

Real tables (`data/public/real`, train split for training and the dev split for the dev loss)
are fed exactly as the harness feeds them: Discovery's file-connector profiles from the local
cache (`ml/eval/.cache/public_real`), the dataset title as the table comment (what a scan of
a database with table comments sends), the scan's batching and masking (`build_messages`).
Targets are the labels of `public_real_v1.jsonl` rendered with `render_answer` (round-trip
checked). The test split (`public_real_v1_test.jsonl`) is never read. `--variants N` adds N
augmented copies per real table (renaming, order, sampled values, comments), train only.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for _path in (HERE, REPO / "ml" / "eval", REPO / "backend"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import augment as aug  # noqa: E402
import build_dataset as bd  # noqa: E402
from discovery_eval.datasets import REAL_DIR, load_real  # noqa: E402

from app.modules.discovery.ai.prompt import MEANING_CHARS  # noqa: E402
from app.modules.discovery.classification import classify_columns  # noqa: E402
from app.modules.discovery.taxonomy import taxonomy  # noqa: E402

AR = re.compile(r"[؀-ۿ]")
_v1_rationale = bd.rationale


def _rationale(profile: Any, truth: bd.Truth, style: str, digest: dict[str, Any]) -> str:
    """The v1 template, except that non-personal free text (listing titles, descriptions of
    things) is not called "free text about people"."""
    text = _v1_rationale(profile, truth, style, digest)
    if truth.pdpl == "non_personal":
        text = text.replace("Free text about people;", "Free text;")
    return text


bd.rationale = _rationale  # used by bd.answer_for for the real examples (v1 rows are verbatim)


def _meanings(row: dict[str, Any]) -> tuple[str, str]:
    spec = taxonomy().type(row["type"])
    header = str(row.get("header") or row["column"])
    comment = " ".join(str(row.get("comment") or "").split())
    if comment and len(comment.split()) <= 6 and len(comment) <= MEANING_CHARS:
        en = comment
    elif not AR.search(header):
        words = " ".join(aug.words(header)).strip()
        en = words.capitalize() if words and len(words.split()) <= 6 else spec.en
    else:
        en = spec.en
    ar = " ".join(header.replace("_", " ").split()) if AR.search(header) else spec.ar
    return en[:MEANING_CHARS], ar[:MEANING_CHARS]


def real_views(split: str) -> tuple[list[aug.TableView], dict[str, bd.Truth], set[str]]:
    if split == "test":
        raise SystemExit("the real test split is never used for training")
    ds = load_real(f"public_real_{split}")
    rows = {
        f"{r['table']}.{r['column']}": r
        for r in (
            json.loads(line)
            for line in (REAL_DIR / "public_real_v1.jsonl").read_text("utf-8").splitlines()
            if line
        )
        if r["split"] == split
    }
    truths: dict[str, bd.Truth] = {}
    for key, r in rows.items():
        en, ar = _meanings(r)
        truths[f"real:{key}"] = bd.Truth(
            r["type"], r["pdpl"], tuple(r.get("flags") or ()), r["ndmo"], en, ar
        )
    decisions = classify_columns(ds.profiles, ds.context)
    uncertain = {f"real:{d.key}" for d in decisions if d.band != "high"}
    by_table: dict[str, list[Any]] = defaultdict(list)
    for p in ds.profiles:
        by_table[p.table_key].append(p)
    views = []
    for table_key, columns in by_table.items():
        labelled = {p.key: f"real:{p.key}" for p in columns if p.key in rows}
        if not labelled:
            continue
        info = ds.context.tables.get(table_key)
        views.append(
            aug.TableView(
                dataset=f"public_real_{split}",
                table_key=table_key,
                columns=columns,
                labelled=labelled,
                meanings={
                    lk: aug.Meaning(truths[lk].meaning_en, truths[lk].meaning_ar)
                    for lk in labelled.values()
                },
                gold_types={lk: truths[lk].type for lk in labelled.values()},
                styles=dict.fromkeys(labelled, "clear"),
                table_comment=info.comment if info else None,
                kind="real",
            )
        )
    return views, truths, uncertain


def originals(view: aug.TableView, truths: dict[str, bd.Truth], uncertain: set[str], split: str):
    """What a scan sends for this table (with its title as the table comment)."""
    tctx = bd.table_ctx(view, source=False, comment=view.table_comment)
    labelled = [c for c in view.columns if c.key in view.labelled]
    selective = [c for c in labelled if view.labelled[c.key] in uncertain]
    out = []
    for mode, asked in (("selective", selective), ("all", labelled)):
        for batch in bd.batches(view, asked, tctx) if asked else []:
            out.append(bd.example(view, batch, tctx, truths, split=split, variant=f"orig-{mode}"))
    return out


def variants(view, truths, rng: random.Random, n: int):
    out = []
    for _ in range(n):
        new, style = aug.augment(view, rng)
        comment = new.table_comment if rng.random() < 0.7 else None
        tctx = bd.table_ctx(new, source=False, comment=comment)
        labelled = [c for c in new.columns if c.key in new.labelled]
        for batch in bd.batches(new, labelled, tctx):
            out.append(bd.example(new, batch, tctx, truths, split="train", variant=f"aug-{style}"))
    return out


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--v1", required=True, help="folder with v1 train.fit.jsonl / dev.fit.jsonl"
    )
    parser.add_argument("--variants", type=int, default=0)
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    rng = random.Random(args.seed)  # noqa: S311 - reproducible augmentation
    v1_train = read_jsonl(Path(args.v1) / "train.fit.jsonl")
    v1_dev = read_jsonl(Path(args.v1) / "dev.fit.jsonl")
    for row in v1_train + v1_dev:  # token counts belong to another tokenizer
        row.pop("prompt_tokens", None)
        row.pop("answer_tokens", None)

    train_views, train_truths, train_unc = real_views("train")
    dev_views, dev_truths, dev_unc = real_views("dev")
    real_train: list[dict[str, Any]] = []
    for view in train_views:
        real_train += originals(view, train_truths, train_unc, "train")
        if args.variants:
            real_train += variants(view, train_truths, rng, args.variants)
    real_dev: list[dict[str, Any]] = []
    for view in dev_views:
        real_dev += originals(view, dev_truths, dev_unc, "dev")
    real_train, real_dev = bd.dedupe(real_train), bd.dedupe(real_dev)
    train = bd.dedupe(v1_train + real_train)
    dev = bd.dedupe(v1_dev + real_dev)
    dev_prompts = {r["messages"][1]["content"] for r in dev}
    if any(r["messages"][1]["content"] in dev_prompts for r in train):
        raise SystemExit("a train prompt equals a dev prompt")
    rng.shuffle(train)
    out = Path(args.out)
    bd._write(out / "train.jsonl", train)
    bd._write(out / "dev.jsonl", dev)
    report = {
        "seed": args.seed,
        "variants_per_real_table": args.variants,
        "v1_train": len(v1_train),
        "v1_dev": len(v1_dev),
        "real_train": bd.summary(real_train),
        "real_dev": bd.summary(real_dev),
        "train": bd.summary(train),
        "dev": bd.summary(dev),
    }
    (out / "build_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({k: report[k]["examples"] for k in ("real_train", "real_dev", "train", "dev")})
    )
    print(json.dumps(report["train"]["pdpl"]), json.dumps(report["real_train"]["pdpl"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
