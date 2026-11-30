"""Memorisation audit of Discovery's fine-tuned column classifier (files only, no model calls).

Did the fine-tuned model learn the task, or memorise answers? The audit reads the training
examples the model was trained on, the frozen test sets and the committed per-row predictions,
and measures:

1. Exact leakage: test columns that appear in training as the same (database, table, column),
   or as the same (table, column) under any database, against both the training source columns
   and the names the training prompts showed (augmented renames included); and near-duplicate
   descriptions (token Jaccard >= 0.8) between test and train columns.
2. Name overlap: whether each test column's normalised name was answered in training, and PDPL
   accuracy on seen-name against unseen-name columns for the fine-tuned model alone, the
   untrained base control alone, the shipped configuration and the rules alone (Wilson 95%
   intervals, Newcombe interval and two-proportion test for the difference, and a bootstrap
   that resamples whole tables).
3. The fine-tuning gain (fine-tuned minus base on the same columns) on unseen names and on seen
   names, and the difference between the two (a memorising model gains mostly on seen names).
4. The same split per test set, by script (Arabic against Latin column names), by naming style
   and by how often a name was seen in training.
5. A label-conflict probe: on test columns whose name was answered in training with a different
   PDPL category than the test gold, how often does each model repeat the training answer?

Re-run it for another model by changing the arguments, for example a v2:

    python ml/eval/memorization_audit.py --model mizan-qwen3-ft:4b-v2-q4km \
        --base qwen3-base:4b-q4km --train-jsonl ml/finetune/data_v2b/train.fit.jsonl \
        --alone <v2 model_alone.json> --shipped <v2 configuration result> --pair "" \
        --out <path>

The training JSONL is gitignored; `ml/finetune/build_dataset.py` (and `build_real.py` for v2)
rebuilds it byte for byte and `token_stats.py` writes the `*.fit.jsonl` that was trained on.
Its SHA-256 is recorded in the output so a re-run can confirm it audited the same file.
Standard library only; deterministic (fixed bootstrap seed).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RESULTS = REPO / "backend" / "app" / "modules" / "discovery" / "eval_results"

TEST_SETS = ("gold_test", "shifa_clinic", "masar_fintech", "public_real_test")
POOLS: dict[str, tuple[str, ...]] = {
    "all_four_sets": TEST_SETS,
    "phase5_three_sets": ("gold_test", "shifa_clinic", "masar_fintech"),
    "independent_sets": ("gold_test", "public_real_test"),
    "synthetic_sets": ("shifa_clinic", "masar_fintech"),
    "gold_test": ("gold_test",),
    "shifa_clinic": ("shifa_clinic",),
    "masar_fintech": ("masar_fintech",),
    "public_real_test": ("public_real_test",),
}
Z = 1.959963984540054  # two-sided 95%


# ------------------------------------------------------------------ text normalisation
# Same word splitter as the augmentation (`ml/finetune/augment.py`), so a re-cased or
# re-spaced rename normalises to the same name: customerId, CUSTOMER_ID, Customer ID -> customer_id.
_SPLIT = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[؀-ۿ]+")
_AR_MARKS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_AR_FOLD = str.maketrans(
    {"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"}
)
_ARABIC = re.compile(r"[؀-ۿ]")
_TOKEN = re.compile(r"[^\W_]+")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    return _AR_MARKS.sub("", text).translate(_AR_FOLD)


def norm_name(name: str) -> str:
    """Case, separators, camelCase and Arabic letter variants removed: one key per name."""
    text = _fold(name)
    parts = _SPLIT.findall(text)
    return "_".join(p.lower() for p in parts) if parts else text.strip().casefold()


def desc_tokens(text: str | None) -> frozenset[str]:
    return frozenset(_TOKEN.findall(_fold(text or "").casefold()))


def script_of(name: str) -> str:
    return "arabic" if _ARABIC.search(name or "") else "latin"


# ------------------------------------------------------------------ statistics
def _wilson_raw(k: int, n: int) -> tuple[float, float]:
    p = k / n
    d = 1 + Z * Z / n
    c = (p + Z * Z / (2 * n)) / d
    h = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def wilson(k: int, n: int) -> list[float] | None:
    return [round(x, 4) for x in _wilson_raw(k, n)] if n else None


def newcombe(k1: int, n1: int, k2: int, n2: int) -> list[float] | None:
    """Newcombe's hybrid score interval for p1 - p2 (independent samples)."""
    if not n1 or not n2:
        return None
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = _wilson_raw(k1, n1)
    l2, u2 = _wilson_raw(k2, n2)
    d = p1 - p2
    lo = d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return [round(lo, 4), round(hi, 4)]


def two_proportion_p(k1: int, n1: int, k2: int, n2: int) -> float | None:
    if not n1 or not n2:
        return None
    pooled = (k1 + k2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se == 0:
        return 1.0
    zval = (k1 / n1 - k2 / n2) / se
    return _sig(math.erfc(abs(zval) / math.sqrt(2)))


def mcnemar_p(b: int, c: int) -> float:
    """Exact two-sided McNemar test on the discordant pairs."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2**n
    return _sig(min(1.0, 2 * tail))


def _sig(p: float) -> float:
    """A p-value to three significant digits (small ones stay readable, never 0.0)."""
    return float(f"{p:.3g}")


def _pct(values: list[float], q: float) -> float:
    values = sorted(values)
    pos = q * (len(values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)


def cluster_bootstrap(
    rows: Sequence[Row],
    vec: Callable[[Row], list[float]],
    stats: Callable[[list[float]], dict[str, float | None]],
    *,
    resamples: int,
    seed: int,
) -> dict[str, list[float] | None]:
    """95% percentile intervals from resampling whole tables with replacement within each test
    set (columns of one table are correlated, so a column-level bootstrap is too narrow)."""
    sums: dict[tuple[str, str], list[float]] = {}
    for row in rows:
        v = vec(row)
        key = (row.set, row.cluster)
        if key in sums:
            sums[key] = [a + b for a, b in zip(sums[key], v, strict=True)]
        else:
            sums[key] = list(v)
    strata: dict[str, list[list[float]]] = defaultdict(list)
    for (stratum, _), v in sorted(sums.items()):
        strata[stratum].append(v)
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    draws: dict[str, list[float]] = defaultdict(list)
    for _ in range(resamples):
        chosen: list[list[float]] = []
        for stratum in sorted(strata):
            group = strata[stratum]
            chosen.extend(rng.choices(group, k=len(group)))
        total = [sum(col) for col in zip(*chosen, strict=True)]
        for name, value in stats(total).items():
            if value is not None:
                draws[name].append(value)
    return {
        name: [round(_pct(vals, 0.025), 4), round(_pct(vals, 0.975), 4)]
        if len(vals) >= resamples * 0.9
        else None
        for name, vals in draws.items()
    }


def _ratio(k: float, n: float) -> float | None:
    return k / n if n else None


def _sub(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def proportion(k: int, n: int) -> dict[str, Any]:
    return {"n": n, "correct": k, "accuracy": _r(_ratio(k, n)), "wilson_95": wilson(k, n)}


# ------------------------------------------------------------------ inputs
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def shown_path(path: Path) -> str:
    """Repository-relative path (also for files in another checkout of the same repository)."""
    path = path.resolve()
    for root in (REPO, *path.parents):
        if (root / ".git").exists():
            try:
                return path.relative_to(root).as_posix()
            except ValueError:
                continue
    return path.name


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@dataclass
class TrainColumn:
    dataset: str
    database: str
    table: str  # full table name as the source has it (synthetic: schema.table)
    bare_table: str
    column: str
    pdpl: str
    type: str
    description: str | None
    origin: str  # "prompt" (as the training prompt showed it) or "source" (original column)


@dataclass
class TrainingSet:
    examples: int = 0
    answers: list[TrainColumn] = field(default_factory=list)
    neighbours: set[str] = field(default_factory=set)  # normalised names shown as context
    descriptions: list[tuple[frozenset[str], str, str, str]] = field(default_factory=list)
    by_dataset: Counter = field(default_factory=Counter)


_TABLE_LINE = re.compile(r"^Table: (.+?)(?: \(\d+ rows\))?$")
_ITEM_LINE = re.compile(r"^(\d+)\. (.*)$")
_COMMENT = re.compile(r" \| comment=(.*?) \| (?:keys|nulls)=")


def _shown_identity(
    dataset: str, table_key: str, shown_table: str, real_groups: dict[str, str]
) -> tuple[str, str, str]:
    """(database, table, bare table) of the table as a training prompt showed it.

    gold: the key and the prompt are `database.table`; real tables have no schema; synthetic
    tables are `schema.table` in the company's database (augmentation may rename the table
    part, never the schema)."""
    if dataset.startswith("gold_"):
        database = table_key.split(".", 1)[0]
        table = shown_table.removeprefix(database + ".")
        return database, table, table
    if dataset.startswith("public_real_"):
        return real_groups.get(table_key, "public_real"), shown_table, shown_table
    schema = table_key.split(".", 1)[0] if "." in table_key else ""
    bare = shown_table.removeprefix(schema + ".") if schema else shown_table
    return dataset, shown_table, bare


def load_training(path: Path, real_groups: dict[str, str]) -> TrainingSet:
    out = TrainingSet()
    for ex in read_jsonl(path):
        out.examples += 1
        roles = {m["role"]: m["content"] for m in ex["messages"]}
        user, answer = roles["user"], json.loads(roles["assistant"])["columns"]
        lines = user.splitlines()
        shown_table = next(m.group(1) for ln in lines if (m := _TABLE_LINE.match(ln)))
        database, full, bare = _shown_identity(ex["dataset"], ex["table"], shown_table, real_groups)
        for ln in lines:
            if ln.startswith("Neighbouring columns: "):
                for name in ln.removeprefix("Neighbouring columns: ").split(", "):
                    if not name.startswith("… (+"):
                        out.neighbours.add(norm_name(name))
        items = {int(m.group(1)): m.group(2) for ln in lines if (m := _ITEM_LINE.match(ln))}
        for index, label in enumerate(answer, start=1):
            line = items.get(index, "")
            if not line.startswith(f"{label['column']} | "):
                raise SystemExit(f"{path}: answer {index} of {ex['id']} does not match its line")
            comment = m.group(1) if (m := _COMMENT.search(line)) else None
            out.answers.append(
                TrainColumn(
                    ex["dataset"],
                    database,
                    full,
                    bare,
                    label["column"],
                    label["pdpl"],
                    label["type"],
                    comment,
                    "prompt",
                )
            )
            if comment:
                out.descriptions.append(
                    (desc_tokens(comment), comment, label["pdpl"], "prompt comment")
                )
            if label.get("meaning_en"):
                out.descriptions.append(
                    (
                        desc_tokens(label["meaning_en"]),
                        label["meaning_en"],
                        label["pdpl"],
                        "answer meaning_en",
                    )
                )
            out.by_dataset[ex["dataset"]] += 1
    return out


def load_sources(
    datasets: Iterable[str],
    *,
    gold: list[dict[str, Any]],
    real: list[dict[str, Any]],
    real_groups: dict[str, str],
    synthetic_output: Path | None,
    used: dict[str, Path],
) -> tuple[list[TrainColumn], list[str]]:
    """The original columns of every training source (before any augmentation)."""
    out: list[TrainColumn] = []
    missing: list[str] = []
    for dataset in sorted(set(datasets)):
        if dataset.startswith("gold_"):
            split = dataset.removeprefix("gold_")
            for r in gold:
                if r["split"] == split:
                    out.append(
                        TrainColumn(
                            dataset,
                            r["database"],
                            r["table"],
                            r["table"],
                            r["column"],
                            r["pdpl"],
                            r["type"],
                            r.get("description"),
                            "source",
                        )
                    )
        elif dataset.startswith("public_real_"):
            split = dataset.removeprefix("public_real_")
            for r in real:
                if r["split"] == split:
                    out.append(
                        TrainColumn(
                            dataset,
                            real_groups.get(r["table"], r["source"]),
                            r["table"],
                            r["table"],
                            r["column"],
                            r["pdpl"],
                            r["type"],
                            r.get("comment"),
                            "source",
                        )
                    )
        else:
            path = synthetic_output / dataset / "labels.json" if synthetic_output else None
            if not path or not path.exists():
                missing.append(dataset)
                continue
            used[f"labels.json of {dataset}"] = path
            for c in json.loads(path.read_text(encoding="utf-8"))["columns"]:
                out.append(
                    TrainColumn(
                        dataset,
                        dataset,
                        f"{c['schema']}.{c['table']}",
                        c["table"],
                        c["column"],
                        c["pdpl"],
                        c["type"],
                        None,
                        "source",
                    )
                )
    return out, missing


# ------------------------------------------------------------------ test rows
@dataclass
class Row:
    set: str
    key: str
    database: str
    table: str
    bare_table: str
    column: str
    description: str | None
    script: str
    style: str
    gold_pdpl: str
    gold_type: str | None
    cluster: str
    norm: str = ""
    seen: bool = False
    seen_any: bool = False
    seen_raw: bool = False
    seen_count: int = 0
    train_pdpl: Counter = field(default_factory=Counter)
    preds: dict[str, str] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)

    @property
    def train_majority(self) -> str | None:
        if not self.train_pdpl:
            return None
        top = max(self.train_pdpl.values())
        tied = sorted(k for k, v in self.train_pdpl.items() if v == top)
        return self.gold_pdpl if self.gold_pdpl in tied else tied[0]

    @property
    def category(self) -> str:
        if not self.seen:
            return "unseen"
        agree = self.train_majority == self.gold_pdpl
        consistent = len(self.train_pdpl) == 1
        return f"seen_{'consistent' if consistent else 'mixed'}_{'agree' if agree else 'conflict'}"


def model_rows(path: Path, model: str) -> dict[str, dict[str, Any]] | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "models" in data:  # a model-alone diagnostics file
        block = data["models"].get(model)
        return {s: block[s] for s in block} if block else None
    if data.get("model") == model or data.get("approach") == model:  # a configuration result
        return dict(data["datasets"])
    return None


def build_rows(
    alone: dict[str, Any],
    gold_test: list[dict[str, Any]],
    real_test: list[dict[str, Any]],
    real_groups: dict[str, str],
) -> list[Row]:
    gold_by_key = {f"{r['database']}.{r['table']}.{r['column']}": r for r in gold_test}
    real_by_key = {f"{r['table']}.{r['column']}": r for r in real_test}
    rows: list[Row] = []
    for set_name in TEST_SETS:
        if set_name not in alone:
            continue
        for r in alone[set_name]["rows"]:
            key = r["key"]
            if set_name == "gold_test":
                g = gold_by_key[key]
                db, table, bare, column, desc = (
                    g["database"],
                    g["table"],
                    g["table"],
                    g["column"],
                    g.get("description"),
                )
            elif set_name == "public_real_test":
                g = real_by_key[key]
                db = real_groups.get(g["table"], g["source"])
                table = bare = g["table"]
                column, desc = g["column"], g.get("comment")
            else:
                schema, bare, column = key.split(".", 2)
                db, table, desc = set_name, f"{schema}.{bare}", None
            rows.append(
                Row(
                    set_name,
                    key,
                    db,
                    table,
                    bare,
                    column,
                    desc,
                    script_of(column),
                    r.get("style", ""),
                    r["gold_pdpl"],
                    r.get("gold_type"),
                    table,
                )
            )
    return rows


# ------------------------------------------------------------------ analyses
def seen_vs_unseen(
    rows: Sequence[Row],
    roles: Sequence[str],
    pair: tuple[str, str] | None,
    *,
    resamples: int,
    seed: int,
) -> dict[str, Any]:
    """PDPL (and, for models alone, type) accuracy on seen-name and unseen-name columns."""
    rows = [r for r in rows if all(role in r.preds for role in roles)]
    groups = (True, False)
    width = len(roles) * 2 * 3

    def vec(r: Row) -> list[float]:
        v = [0.0] * width
        for i, role in enumerate(roles):
            base = (i * 2 + (0 if r.seen else 1)) * 3
            v[base] = 1.0
            v[base + 1] = float(r.preds[role] == r.gold_pdpl)
            v[base + 2] = float(role in r.types and r.types[role] == r.gold_type)
        return v

    def acc(total: list[float], role: str, seen: bool, what: int = 1) -> float | None:
        base = (roles.index(role) * 2 + (0 if seen else 1)) * 3
        return _ratio(total[base + what], total[base])

    def stats(total: list[float]) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for role in roles:
            out[f"{role}:diff"] = _sub(acc(total, role, True), acc(total, role, False))
        if pair:
            ft, base = pair
            for seen in groups:
                tag = "seen" if seen else "unseen"
                out[f"gain:{tag}"] = _sub(acc(total, ft, seen), acc(total, base, seen))
                out[f"type_gain:{tag}"] = _sub(acc(total, ft, seen, 2), acc(total, base, seen, 2))
            out["gain:did"] = _sub(out["gain:seen"], out["gain:unseen"])
            out["type_gain:did"] = _sub(out["type_gain:seen"], out["type_gain:unseen"])
        return out

    boot = cluster_bootstrap(rows, vec, stats, resamples=resamples, seed=seed) if rows else {}
    seen_rows = [r for r in rows if r.seen]
    unseen_rows = [r for r in rows if not r.seen]
    result: dict[str, Any] = {
        "columns": len(rows),
        "tables": len({(r.set, r.cluster) for r in rows}),
        "seen": len(seen_rows),
        "unseen": len(unseen_rows),
        "share_seen": _r(_ratio(len(seen_rows), len(rows))),
        "share_seen_wilson_95": wilson(len(seen_rows), len(rows)),
        "pdpl_accuracy": {},
    }
    for role in roles:
        ks = sum(r.preds[role] == r.gold_pdpl for r in seen_rows)
        ku = sum(r.preds[role] == r.gold_pdpl for r in unseen_rows)
        ns, nu = len(seen_rows), len(unseen_rows)
        result["pdpl_accuracy"][role] = {
            "seen": proportion(ks, ns),
            "unseen": proportion(ku, nu),
            "seen_minus_unseen": {
                "value": _r(_sub(_ratio(ks, ns), _ratio(ku, nu))),
                "newcombe_95": newcombe(ks, ns, ku, nu),
                "two_proportion_p": two_proportion_p(ks, ns, ku, nu),
                "table_bootstrap_95": boot.get(f"{role}:diff"),
            },
        }
    if pair:
        ft, base = pair
        block: dict[str, Any] = {}
        for seen in groups:
            tag = "seen" if seen else "unseen"
            part = seen_rows if seen else unseen_rows
            for metric, pred, gold in (
                ("pdpl", lambda r, m: r.preds[m], lambda r: r.gold_pdpl),
                ("type", lambda r, m: r.types.get(m), lambda r: r.gold_type),
            ):
                f_ok = [pred(r, ft) == gold(r) for r in part]
                b_ok = [pred(r, base) == gold(r) for r in part]
                b = sum(f and not o for f, o in zip(f_ok, b_ok, strict=True))
                c = sum(o and not f for f, o in zip(f_ok, b_ok, strict=True))
                block.setdefault(tag, {})[metric] = {
                    "n": len(part),
                    "fine_tuned": proportion(sum(f_ok), len(part)),
                    "base": proportion(sum(b_ok), len(part)),
                    "gain": _r(_sub(_ratio(sum(f_ok), len(part)), _ratio(sum(b_ok), len(part)))),
                    "fine_tuned_only_correct": b,
                    "base_only_correct": c,
                    "mcnemar_exact_p": mcnemar_p(b, c),
                    "table_bootstrap_95": boot.get(
                        f"{'gain' if metric == 'pdpl' else 'type_gain'}:{tag}"
                    ),
                }
        for metric in ("pdpl", "type"):
            prefix = "gain" if metric == "pdpl" else "type_gain"
            block.setdefault("gain_seen_minus_gain_unseen", {})[metric] = {
                "value": _r(_sub(block["seen"][metric]["gain"], block["unseen"][metric]["gain"])),
                "table_bootstrap_95": boot.get(f"{prefix}:did"),
            }
        result["fine_tuning_gain"] = {"fine_tuned": ft, "base": base, **block}
    return result


def accuracy_table(rows: Sequence[Row], roles: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"n": len(rows)}
    for role in roles:
        part = [r for r in rows if role in r.preds]
        out[role] = proportion(sum(r.preds[role] == r.gold_pdpl for r in part), len(part))
    return out


def conflict_probe(
    rows: Sequence[Row], roles: Sequence[str], pairs: Sequence[tuple[str, str]]
) -> dict[str, Any]:
    """Columns whose name was answered in training with another PDPL category than the gold:
    a model that recalls names repeats the training answer; one that reads evidence need not.
    The untrained base shows how often the evidence itself points to the training answer."""
    out: dict[str, Any] = {"categories": {}}
    for cat in (
        "unseen",
        "seen_consistent_agree",
        "seen_mixed_agree",
        "seen_mixed_conflict",
        "seen_consistent_conflict",
    ):
        part = [r for r in rows if r.category == cat]
        out["categories"][cat] = (
            _with_repeats(part, roles, pairs)
            if "conflict" in cat
            else (accuracy_table(part, roles))
        )
    out["conflict_all"] = _with_repeats([r for r in rows if "conflict" in r.category], roles, pairs)
    return out


def _with_repeats(
    rows: Sequence[Row], roles: Sequence[str], pairs: Sequence[tuple[str, str]] = ()
) -> dict[str, Any]:
    block = accuracy_table(rows, roles)
    for role in roles:
        rs = [r for r in rows if role in r.preds]
        k = sum(r.preds[role] == r.train_majority for r in rs)
        block[role]["repeats_training_category"] = {
            "n": len(rs),
            "count": k,
            "share": _r(_ratio(k, len(rs))),
            "wilson_95": wilson(k, len(rs)),
        }
    for ft, base in pairs:
        rs = [r for r in rows if ft in r.preds and base in r.preds]
        only_ft = sum(r.preds[ft] == r.train_majority != r.preds[base] for r in rs)
        only_base = sum(r.preds[base] == r.train_majority != r.preds[ft] for r in rs)
        block[f"{ft} vs {base}: repeats"] = {
            "n": len(rs),
            "only_fine_tuned_repeats": only_ft,
            "only_base_repeats": only_base,
            "mcnemar_exact_p": mcnemar_p(only_ft, only_base),
        }
    return block


def exposure_bins(rows: Sequence[Row], roles: Sequence[str]) -> dict[str, Any]:
    bins = (("unseen", 0, 0), ("1-4", 1, 4), ("5-19", 5, 19), ("20+", 20, 10**9))
    return {
        label: accuracy_table([r for r in rows if lo <= r.seen_count <= hi], roles)
        for label, lo, hi in bins
    }


def leakage(
    rows: Sequence[Row], train: Sequence[TrainColumn], roles: Sequence[str], limit: int
) -> dict[str, Any]:
    levels: dict[str, Callable[[Any], tuple[str, ...]]] = {
        "database_table_column": lambda c: (
            c.database.casefold(),
            c.table.casefold(),
            c.column.casefold(),
        ),
        "table_column_any_database": lambda c: (c.bare_table.casefold(), c.column.casefold()),
        "table_column_any_database_normalised": lambda c: (
            norm_name(c.bare_table),
            norm_name(c.column),
        ),
    }
    out: dict[str, Any] = {}
    for level, key in levels.items():
        index: dict[tuple[str, ...], list[TrainColumn]] = defaultdict(list)
        for c in train:
            index[key(c)].append(c)
        hits = [(r, index[key(r)]) for r in rows if key(r) in index]
        out[level] = {
            "test_columns_found_in_training": len(hits),
            "of": len(rows),
            "by_set": dict(Counter(r.set for r, _ in hits)),
            "training_category_equals_test_gold": sum(
                1 for r, found in hits if {c.pdpl for c in found} == {r.gold_pdpl}
            ),
            "accuracy_on_these": accuracy_table([r for r, _ in hits], roles),
            "examples": [
                {
                    "test": r.key,
                    "set": r.set,
                    "gold_pdpl": r.gold_pdpl,
                    "predicted": {role: r.preds.get(role) for role in roles},
                    "training": sorted(
                        {
                            f"{c.dataset}:{c.database}.{c.table}.{c.column} ({c.pdpl}, {c.origin})"
                            for c in found
                        }
                    )[:5],
                }
                for r, found in hits[:limit]
            ],
        }
    return out


def near_duplicates(
    rows: Sequence[Row],
    descriptions: Sequence[tuple[frozenset[str], str, str, str]],
    roles: Sequence[str],
    threshold: float,
    limit: int,
) -> dict[str, Any]:
    index: dict[str, list[int]] = defaultdict(list)
    unique: dict[tuple[frozenset[str], str], tuple[frozenset[str], str, str, str]] = {}
    for tokens, text, pdpl, kind in descriptions:
        if tokens:
            unique.setdefault((tokens, pdpl), (tokens, text, pdpl, kind))
    items = list(unique.values())
    for i, (tokens, *_rest) in enumerate(items):
        for t in tokens:
            index[t].append(i)
    with_desc = [r for r in rows if desc_tokens(r.description)]
    best_of: list[tuple[Row, float, tuple[frozenset[str], str, str, str] | None]] = []
    for r in with_desc:
        tokens = desc_tokens(r.description)
        best: tuple[float, int] | None = None
        for i in sorted({i for t in tokens for i in index.get(t, ())}):
            other = items[i][0]
            j = len(tokens & other) / len(tokens | other)
            if best is None or j > best[0]:
                best = (j, i)
        best_of.append((r, best[0], items[best[1]]) if best else (r, 0.0, None))
    matched = [(r, j, d) for r, j, d in best_of if d is not None and j >= threshold]
    hit_keys = {(r.set, r.key) for r, _, _ in matched}
    edges = (0.0, 0.2, 0.4, 0.6, threshold, 1.0001)
    histogram = {
        f"[{lo:.1f}, {min(hi, 1.0):.1f}{']' if hi > 1 else ')'}": sum(
            1 for _, j, _ in best_of if lo <= j < hi
        )
        for lo, hi in pairwise(edges)
    }
    return {
        "threshold": threshold,
        "test_columns_with_a_description": len(with_desc),
        "by_set_with_description": dict(Counter(r.set for r in with_desc)),
        "training_descriptions_compared": len(items),
        "best_jaccard_histogram": histogram,
        "closest_pairs": [
            {
                "test": r.key,
                "test_description": r.description,
                "jaccard": round(j, 3),
                "training_text": d[1],
                "training_field": d[3],
            }
            for r, j, d in sorted(
                (m for m in best_of if m[2] is not None), key=lambda m: (-m[1], m[0].key)
            )[:limit]
        ],
        "near_duplicates": len(matched),
        "exact_token_duplicates": sum(1 for _, j, _ in matched if j == 1.0),
        "by_set": dict(Counter(r.set for r, _, _ in matched)),
        "training_label_equals_test_gold": sum(1 for r, _, d in matched if d[2] == r.gold_pdpl),
        "accuracy_near_duplicate": accuracy_table([r for r, _, _ in matched], roles),
        "accuracy_other_described_columns": accuracy_table(
            [r for r in with_desc if (r.set, r.key) not in hit_keys], roles
        ),
        "near_duplicate_examples": [
            {
                "test": r.key,
                "test_description": r.description,
                "gold_pdpl": r.gold_pdpl,
                "jaccard": round(j, 3),
                "training_text": d[1],
                "training_pdpl": d[2],
                "training_field": d[3],
            }
            for r, j, d in sorted(matched, key=lambda m: (-m[1], m[0].key))[:limit]
        ],
    }


def common_seen_names(rows: Sequence[Row], limit: int) -> list[dict[str, Any]]:
    by_name: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        if r.seen:
            by_name[r.norm].append(r)
    ranked = sorted(by_name.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:limit]
    return [
        {
            "normalised_name": name,
            "test_columns": len(rs),
            "by_set": dict(Counter(r.set for r in rs)),
            "test_gold_pdpl": dict(Counter(r.gold_pdpl for r in rs)),
            "training_answers": rs[0].seen_count,
            "training_pdpl": dict(rs[0].train_pdpl),
        }
        for name, rs in ranked
    ]


def by_style(rows: Sequence[Row], roles: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for style in sorted({r.style for r in rows}):
        part = [r for r in rows if r.style == style]
        block = accuracy_table(part, roles)
        block["seen"] = sum(r.seen for r in part)
        block["share_seen"] = _r(_ratio(block["seen"], len(part)))
        out[style] = block
    return out


# ------------------------------------------------------------------ main
def main(argv: Sequence[str] | None = None) -> int:  # noqa: PLR0912, PLR0915 - one report
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--model", default="mizan-qwen3-ft:4b-q4km", help="fine-tuned model")
    parser.add_argument("--base", default="qwen3-base:4b-q4km", help="untrained base control")
    parser.add_argument(
        "--train-jsonl",
        default=str(REPO / "ml" / "finetune" / "data" / "train.fit.jsonl"),
        help="the training examples the model was trained on (gitignored; rebuildable)",
    )
    parser.add_argument(
        "--alone",
        nargs="+",
        default=[
            str(RESULTS / "phase8" / "final" / "diagnostics" / "model_alone.json"),
            str(RESULTS / "diagnostics" / "model_alone.json"),
        ],
        help="model-alone diagnostics; the first file holding a model is used for it",
    )
    parser.add_argument(
        "--shipped",
        default=str(RESULTS / "phase8" / "final" / "rules_llm_mizan_qwen3_ft_4b_q4km.json"),
        help="result file of the shipped configuration (rules + the model)",
    )
    parser.add_argument(
        "--rules", default=str(RESULTS / "phase8" / "final" / "rules.json"), help="rules alone"
    )
    parser.add_argument(
        "--pair",
        nargs="*",
        default=["mizan-allam-ft:7b-q4km=allam-base:7b-q4km"],
        help="other FINE_TUNED=BASE pairs trained on the same --train-jsonl",
    )
    parser.add_argument(
        "--synthetic-output",
        default=os.environ.get("MIZAN_SYNTHETIC_OUTPUT")
        or str(REPO / "data" / "synthetic" / "output"),
        help="synthetic generator output (labels.json per database; optional, gitignored)",
    )
    parser.add_argument("--gold", default=str(REPO / "data/gold/public_gold_v1.jsonl"))
    parser.add_argument("--gold-test", default=str(REPO / "data/gold/public_gold_v1_test.jsonl"))
    parser.add_argument("--real", default=str(REPO / "data/public/real/public_real_v1.jsonl"))
    parser.add_argument(
        "--real-test", default=str(REPO / "data/public/real/public_real_v1_test.jsonl")
    )
    parser.add_argument("--real-tables", default=str(REPO / "data/public/real/tables.jsonl"))
    parser.add_argument("--jaccard", type=float, default=0.8)
    parser.add_argument("--resamples", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261124)
    parser.add_argument("--examples", type=int, default=12, help="examples kept per finding")
    parser.add_argument("--out", default=str(RESULTS / "diagnostics" / "memorization_audit.json"))
    args = parser.parse_args(argv)

    used: dict[str, Path] = {}
    for name in ("train_jsonl", "gold", "gold_test", "real", "real_test", "real_tables"):
        used[name] = Path(getattr(args, name))
    real_groups = {t["table"]: t["group"] for t in read_jsonl(used["real_tables"])}
    gold, real = read_jsonl(used["gold"]), read_jsonl(used["real"])

    # ---- predictions
    def find(model: str) -> tuple[dict[str, Any], Path]:
        for p in args.alone:
            block = model_rows(Path(p), model)
            if block:
                return block, Path(p)
        raise SystemExit(f"{model}: not found in any --alone file")

    roles: dict[str, str] = {}
    blocks: dict[str, dict[str, Any]] = {}
    ft_block, ft_path = find(args.model)
    blocks["fine_tuned"], roles["fine_tuned"] = ft_block, f"{args.model}, model alone"
    used["model_alone (fine_tuned)"] = ft_path
    base_block, base_path = find(args.base)
    blocks["base"], roles["base"] = base_block, f"{args.base}, model alone (untrained control)"
    used["model_alone (base)"] = base_path
    if args.shipped:
        data = json.loads(Path(args.shipped).read_text(encoding="utf-8"))
        blocks["shipped"] = dict(data["datasets"])
        roles["shipped"] = f"{data.get('approach')} (shipped configuration)"
        used["shipped"] = Path(args.shipped)
    if args.rules:
        data = json.loads(Path(args.rules).read_text(encoding="utf-8"))
        blocks["rules"], roles["rules"] = dict(data["datasets"]), "rules alone (reference)"
        used["rules"] = Path(args.rules)
    pairs: list[tuple[str, str]] = []
    for spec in [p for p in args.pair if p]:
        ft, _, base = spec.partition("=")
        (bf, pf), (bb, pb) = find(ft), find(base)
        tag = ft.split(":")[0]
        blocks[f"{tag}:fine_tuned"], roles[f"{tag}:fine_tuned"] = bf, f"{ft}, model alone"
        blocks[f"{tag}:base"], roles[f"{tag}:base"] = bb, f"{base}, model alone"
        used[f"model_alone ({ft})"], used[f"model_alone ({base})"] = pf, pb
        pairs.append((f"{tag}:fine_tuned", f"{tag}:base"))

    rows = build_rows(
        ft_block, read_jsonl(used["gold_test"]), read_jsonl(used["real_test"]), real_groups
    )
    by_key = {(r.set, r.key): r for r in rows}
    sanity: dict[str, Any] = {}
    for role, block in blocks.items():
        for set_name, sblock in block.items():
            if set_name not in TEST_SETS:
                continue
            ok = 0
            for pr in sblock["rows"]:
                row = by_key.get((set_name, pr["key"]))
                if row is None:
                    raise SystemExit(f"{role}: unknown test column {set_name}:{pr['key']}")
                row.preds[role] = pr["pdpl"]
                if role not in ("shipped", "rules"):
                    row.types[role] = pr.get("type")
                ok += pr["pdpl"] == pr["gold_pdpl"]
            committed = sblock["metrics"]["pdpl_accuracy"]
            sanity[f"{role}/{set_name}"] = {
                "recomputed": round(ok / len(sblock["rows"]), 4),
                "committed": committed,
                "match": abs(ok / len(sblock["rows"]) - committed) < 6e-5,
            }

    # ---- training set
    training = load_training(used["train_jsonl"], real_groups)
    sources, missing = load_sources(
        training.by_dataset,
        gold=gold,
        real=real,
        real_groups=real_groups,
        synthetic_output=Path(args.synthetic_output) if args.synthetic_output else None,
        used=used,
    )
    for src in sources:
        if src.description:
            training.descriptions.append(
                (desc_tokens(src.description), src.description, src.pdpl, "source description")
            )
    answered: dict[str, Counter] = defaultdict(Counter)
    raw_answered: set[str] = set()
    for a in training.answers:
        answered[norm_name(a.column)][a.pdpl] += 1
        raw_answered.add(a.column)
    for r in rows:
        r.norm = norm_name(r.column)
        r.train_pdpl = Counter(answered.get(r.norm, {}))
        r.seen_count = sum(r.train_pdpl.values())
        r.seen = r.seen_count > 0
        r.seen_any = r.seen or r.norm in training.neighbours
        r.seen_raw = r.column in raw_answered
    source_names = {norm_name(s.column) for s in sources}

    # ---- analyses
    main_roles = [k for k in ("fine_tuned", "base", "shipped", "rules") if k in roles]
    pools: dict[str, Any] = {}
    for pool, sets in POOLS.items():
        part = [r for r in rows if r.set in sets]
        if part:
            pools[pool] = seen_vs_unseen(
                part, main_roles, ("fine_tuned", "base"), resamples=args.resamples, seed=args.seed
            )
    seen_any_pools: dict[str, Any] = {}
    for pool in ("all_four_sets", "independent_sets", "public_real_test"):
        part = [r for r in rows if r.set in POOLS[pool]]
        swapped = []
        for r in part:
            clone = Row(**{**r.__dict__, "seen": r.seen_any})
            swapped.append(clone)
        seen_any_pools[pool] = seen_vs_unseen(
            swapped, main_roles, ("fine_tuned", "base"), resamples=args.resamples, seed=args.seed
        )
    by_script: dict[str, Any] = {}
    for pool in ("all_four_sets", "public_real_test", "synthetic_sets"):
        for script in ("arabic", "latin"):
            part = [r for r in rows if r.set in POOLS[pool] and r.script == script]
            if part:
                by_script[f"{pool}/{script}"] = seen_vs_unseen(
                    part,
                    main_roles,
                    ("fine_tuned", "base"),
                    resamples=args.resamples,
                    seed=args.seed,
                )
    pair_results: dict[str, Any] = {}
    for ft, base in pairs:
        have = {r.set for r in rows if ft in r.preds and base in r.preds}
        for pool, sets in POOLS.items():
            part = [r for r in rows if r.set in sets and r.set in have]
            if part and set(sets) <= have:
                pair_results.setdefault(ft.split(":")[0], {})[pool] = seen_vs_unseen(
                    part, [ft, base], (ft, base), resamples=args.resamples, seed=args.seed
                )
    alone_roles = ["fine_tuned", "base"] + [x for p in pairs for x in p]
    probe_roles = alone_roles + [k for k in ("shipped", "rules") if k in roles]
    probe_pairs = [("fine_tuned", "base"), *pairs]

    committed_paired: dict[str, Any] = {}
    alone_data = json.loads(ft_path.read_text(encoding="utf-8"))
    for set_name in TEST_SETS:
        entry = alone_data.get("paired", {}).get(f"{args.model} vs {args.base} on {set_name}")
        if entry:
            committed_paired[set_name] = {
                m: entry[m]
                for m in (
                    "pdpl_accuracy",
                    "type_accuracy",
                    "personal_or_sensitive_recall",
                    "sensitive_recall",
                    "under_flag_rate",
                    "over_flag_rate",
                )
                if entry.get(m)
            }

    test_names = {r.norm for r in rows}
    report = {
        "audit": "memorization_audit/v1",
        "generated_at": datetime.now().replace(microsecond=0).isoformat(),
        "question": "Did the fine-tuned column classifier learn the task or memorise answers?",
        "model": args.model,
        "base_control": args.base,
        "roles": roles,
        "inputs": {
            name: {"path": shown_path(p), "sha256": sha256(p)} for name, p in sorted(used.items())
        },
        "definitions": {
            "normalised_name": "NFKC; Arabic diacritics and tatweel removed, alef/ya/ta-marbuta "
            "variants folded; split into words with the augmentation's splitter (camelCase, "
            "separators, digits, Arabic runs); lower-cased and joined with '_'. customerId, "
            "CUSTOMER_ID and 'Customer ID' all become customer_id.",
            "seen_name": "the test column's normalised name equals the normalised name of a "
            "column answered in at least one training example (the --train-jsonl file actually "
            "trained on; augmented renames included). Dev examples were never trained on and "
            "do not count.",
            "seen_anywhere": "seen_name, or shown as a neighbouring column in a training prompt",
            "category": "unseen; seen_consistent (every training answer for the name has one "
            "PDPL category) or seen_mixed; _agree when the training majority category equals "
            "the test gold, _conflict otherwise",
            "accuracy": "PDPL category of the row equals the gold category (the committed "
            "per-row predictions; a model-alone row without a valid answer counts as personal)",
            "intervals": "Wilson 95% for proportions; Newcombe hybrid score 95% and a pooled "
            "two-proportion z-test for seen minus unseen; exact McNemar for paired model "
            "comparisons; table_bootstrap_95 = 95% percentile interval from "
            f"{args.resamples} resamples of whole tables within each test set (seed {args.seed})",
            "leakage_levels": "database_table_column: same database (synthetic company, gold "
            "database, real-data source group), table (synthetic schema.table) and column, case "
            "folded; table_column_any_database: same bare table name and column under any "
            "database; _normalised: both normalised. The training side is the union of the "
            "original source columns and every table/column name the training prompts showed.",
            "description_near_duplicate": f"token Jaccard >= {args.jaccard} between a test "
            "column's description (gold_test description, public_real_test comment; the "
            "synthetic test databases carry no column comments) and any training description "
            "(comments shown in training prompts, source descriptions, answer meaning_en)",
        },
        "training_set": {
            "examples": training.examples,
            "column_answers": len(training.answers),
            "answers_by_dataset": dict(training.by_dataset),
            "distinct_answered_names_raw": len(raw_answered),
            "distinct_answered_names_normalised": len(answered),
            "distinct_names_anywhere_normalised": len(set(answered) | training.neighbours),
            "source_columns": len(sources),
            "source_columns_by_dataset": dict(Counter(s.dataset for s in sources)),
            "sources_not_available": missing,
            "test_names_in_source_but_not_answered": sum(
                1 for r in rows if r.norm in source_names and not r.seen
            ),
        },
        "test_sets": {
            s: {
                "columns": sum(r.set == s for r in rows),
                "databases_or_source_groups": len({r.database for r in rows if r.set == s}),
                "tables": len({r.cluster for r in rows if r.set == s}),
                "distinct_normalised_names": len({r.norm for r in rows if r.set == s}),
            }
            for s in TEST_SETS
        },
        "distinct_test_names_normalised": len(test_names),
        "distinct_test_names_seen": len(test_names & set(answered)),
        "exact_leakage": leakage(rows, sources + training.answers, probe_roles, args.examples),
        "description_near_duplicates": near_duplicates(
            rows, training.descriptions, probe_roles, args.jaccard, args.examples
        ),
        "name_overlap": {
            "most_common_seen_names": common_seen_names(rows, 2 * args.examples),
            "seen_share_raw_exact_name": {
                s: _r(
                    _ratio(
                        sum(r.seen_raw for r in rows if r.set == s), sum(r.set == s for r in rows)
                    )
                )
                for s in TEST_SETS
            },
            "by_pool": pools,
            "seen_anywhere_by_pool": seen_any_pools,
        },
        "by_script": by_script,
        "by_naming_style": {
            "synthetic_sets": by_style(
                [r for r in rows if r.set in POOLS["synthetic_sets"]], probe_roles
            ),
            "public_real_test": by_style(
                [r for r in rows if r.set == "public_real_test"], probe_roles
            ),
            "gold_test_by_label_confidence": by_style(
                [r for r in rows if r.set == "gold_test"], probe_roles
            ),
        },
        "by_training_exposure": {
            pool: exposure_bins([r for r in rows if r.set in POOLS[pool]], probe_roles)
            for pool in ("all_four_sets", "independent_sets", "synthetic_sets")
        },
        "label_conflict_probe": {
            pool: conflict_probe(
                [r for r in rows if r.set in POOLS[pool]], probe_roles, probe_pairs
            )
            for pool in (
                "all_four_sets",
                "phase5_three_sets",
                "independent_sets",
                "synthetic_sets",
                "public_real_test",
            )
        },
        "label_conflict_examples": [
            {
                "test": r.key,
                "set": r.set,
                "column": r.column,
                "training_pdpl_counts": dict(r.train_pdpl),
                "gold_pdpl": r.gold_pdpl,
                **{role: r.preds.get(role) for role in probe_roles},
            }
            for r in sorted(
                (r for r in rows if r.category == "seen_consistent_conflict"),
                key=lambda r: (-r.seen_count, r.set, r.key),
            )[: args.examples]
        ],
        "other_pairs": pair_results,
        "committed_paired_fine_tuned_vs_base": {
            "source": shown_path(ft_path),
            "note": "paired column bootstrap from the evaluation harness, copied for context",
            "sets": committed_paired,
        },
        "sanity_recomputed_accuracy": sanity,
    }
    report = {**{k: report[k] for k in list(report)[:5]}, "headline": headline(report), **report}
    if not all(v["match"] for v in sanity.values()):
        print("warning: a recomputed accuracy differs from the committed metric", file=sys.stderr)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(report["headline"], ensure_ascii=False, indent=1))
    return 0


def _get(tree: dict[str, Any], path: str) -> Any:
    node: Any = tree
    for part in path.split("/"):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def headline(report: dict[str, Any]) -> dict[str, Any]:
    """The numbers a reader asks for first, each with the path that holds it in this file."""
    paths = {
        "leakage_same_database_table_column": "exact_leakage/database_table_column/"
        "test_columns_found_in_training",
        "leakage_same_table_column_any_database": "exact_leakage/table_column_any_database/"
        "test_columns_found_in_training",
        "near_duplicate_descriptions": "description_near_duplicates/near_duplicates",
        "share_of_test_columns_with_a_seen_name": "name_overlap/by_pool/all_four_sets/share_seen",
        "fine_tuned_alone_seen": "name_overlap/by_pool/all_four_sets/pdpl_accuracy/fine_tuned/seen",
        "fine_tuned_alone_unseen": "name_overlap/by_pool/all_four_sets/pdpl_accuracy/fine_tuned/"
        "unseen",
        "shipped_seen": "name_overlap/by_pool/all_four_sets/pdpl_accuracy/shipped/seen",
        "shipped_unseen": "name_overlap/by_pool/all_four_sets/pdpl_accuracy/shipped/unseen",
        "fine_tuning_gain_on_unseen_names": "name_overlap/by_pool/all_four_sets/fine_tuning_gain/"
        "unseen/pdpl",
        "fine_tuning_gain_on_seen_names": "name_overlap/by_pool/all_four_sets/fine_tuning_gain/"
        "seen/pdpl",
        "gain_seen_minus_gain_unseen": "name_overlap/by_pool/all_four_sets/fine_tuning_gain/"
        "gain_seen_minus_gain_unseen/pdpl",
        "conflict_probe_repeats_fine_tuned": "label_conflict_probe/all_four_sets/conflict_all/"
        "fine_tuned/repeats_training_category",
        "conflict_probe_repeats_base": "label_conflict_probe/all_four_sets/conflict_all/base/"
        "repeats_training_category",
    }
    return {name: {"value": _get(report, path), "path": path} for name, path in paths.items()}


if __name__ == "__main__":
    raise SystemExit(main())
