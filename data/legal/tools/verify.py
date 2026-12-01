#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["jsonschema>=4.21", "pyyaml>=6", "pymupdf>=1.24"]
# ///
"""Verify the Risk rules, the official-source manifest and the Risk evaluation scenarios.

Checks (any failure -> exit code 1):
  schemas        sources.json, risk-rules.yaml and every risk scenario validate against
                 data/legal/schemas/*.schema.json; scenario facts validate against risk-facts.schema.json
  sources        manifest integrity; SHA-256 of every local official PDF, and of the normalised text
                 extract of every official web page (`format: html`), matches the manifest
  articles       every risk-rule citation and related article exists (article, paragraph and
                 sub-paragraph) in an in-force source; no rule cites a draft, proposed or superseded text;
                 a rule cites the authoritative (Arabic) text whenever it is in force, and a reference
                 must resolve in the authoritative text AND in its in-force translations (the English
                 article number is used as is: a reference that resolves in only one of them is a
                 numbering difference and fails). Paragraph layouts that differ inside a cited article
                 without affecting the reference are printed as NOTE.
  fields         every JSON-Logic condition uses allowed operators and only fields defined in
                 risk-facts.schema.json
  integrity      rule ids unique, dates valid, the risk-facts flags equal the taxonomy flags
  scenarios      risk scenarios reference existing DPIA triggers, mitigations and required facts,
                 and cover the Risk acceptance scenarios R1-R3

Usage:  uv run --project data/legal python data/legal/tools/verify.py [--allow-missing-sources]
        --allow-missing-sources  downgrade 'official PDF / text extract not present' to SKIP
                                 (for clean clones and CI, where the PDFs are not committed).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import yaml  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402

import jsonlogic  # noqa: E402
import textnorm  # noqa: E402

LEGAL = TOOLS.parent
REPO = LEGAL.parent.parent
SCENARIOS = REPO / "data" / "scenarios"
SCHEMAS = LEGAL / "schemas"
MIN_RISK_SCENARIOS = 30
ACCEPTANCE_CASES = {"R1", "R2", "R3"}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class Report:
    def __init__(self) -> None:
        self.failed = 0
        self.skipped: list[str] = []
        self.notes: list[str] = []

    def result(self, name: str, problems: list[str], detail: str = "") -> None:
        if problems:
            self.failed += 1
            print(f"FAIL  {name}: {len(problems)} problem(s)")
            for p in problems[:50]:
                print(f"      - {p}")
            if len(problems) > 50:
                print(f"      ... and {len(problems) - 50} more")
        else:
            print(f"PASS  {name}{(' - ' + detail) if detail else ''}")

    def skip(self, message: str) -> None:
        self.skipped.append(message)

    def note(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)


class Library:
    """Everything verify.py and the tests need, loaded once."""

    def __init__(self, repo: Path = REPO) -> None:
        legal = repo / "data" / "legal"
        self.repo = repo
        self.sources_doc = load_json(legal / "sources.json")
        self.sources = {s["id"]: s for s in self.sources_doc["sources"]}
        self.risk_rules = yaml.safe_load((legal / "risk-rules.yaml").read_text(encoding="utf-8"))
        self.facts_schema = load_json(legal / "risk-facts.schema.json")
        self.taxonomy = load_json(repo / "data" / "taxonomy" / "classification-taxonomy.json")
        self.schemas = {p.name: load_json(p) for p in sorted((legal / "schemas").glob("*.schema.json"))}
        self.scenarios = [(p, load_json(p)) for p in sorted((repo / "data" / "scenarios" / "risk").glob("*.json"))]
        self._texts: dict[str, tuple[str | None, str]] = {}
        # citation prefix -> the texts a reference with that prefix must resolve in: the in-force
        # sources (authoritative text first, then its translations), or the superseded ones if none.
        families: dict[str, dict[str, list[dict[str, Any]]]] = {"in_force": {}, "superseded": {}}
        for s in sorted(self.sources.values(), key=lambda s: not s["authoritative"]):
            if s.get("citation_prefix") and s["status"] in families:
                families[s["status"]].setdefault(s["citation_prefix"], []).append(s)
        self.by_prefix: dict[str, list[dict[str, Any]]] = {**families["superseded"], **families["in_force"]}

    def text(self, source_id: str) -> tuple[str | None, str]:
        """(text, origin). origin 'unreadable: ...' when the official file is present but its text
        cannot be read reliably (e.g. pdf_ar_extract.ExtractError) - never skipped, always a failure."""
        if source_id not in self._texts:
            try:
                self._texts[source_id] = textnorm.load_source_text(self.sources[source_id], self.repo)
            except ValueError as exc:
                self._texts[source_id] = (None, f"unreadable: {exc}")
        return self._texts[source_id]

    def all_risk_rules(self) -> list[dict[str, Any]]:
        rr = self.risk_rules
        return (rr["dpia_triggers"] + rr["severity"]["floors"] + rr["severity"]["aggravating"]
                + rr["likelihood"]["factors"])


# --------------------------------------------------------------------------- helpers

def schema_has_path(schema: dict[str, Any], path: str) -> bool:
    node = schema
    for part in path.split("."):
        props = node.get("properties") or {}
        if part not in props:
            return False
        node = props[part]
    return True


def validate_with(schema: dict[str, Any], instance: Any, label: str) -> list[str]:
    validator = Draft202012Validator(schema)
    return [f"{label}: {'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in sorted(validator.iter_errors(instance), key=lambda e: list(map(str, e.absolute_path)))]


def resolve_reference(lib: Library, ref: str, source_id: str | None, report: Report,
                      allow_missing: bool) -> tuple[dict[str, str], str | None]:
    """Return ({source id: located text}, problem). Empty with problem None when skipped.

    An article reference ("PDPL Art. 31(3)") must resolve in every text of its prefix: the
    authoritative Arabic text and its English translation, when both are in force."""
    m = textnorm.ARTICLE_REF.match(ref)
    if m:
        family = lib.by_prefix.get(m["prefix"], [])
        if not family:
            return {}, f"{ref!r}: no loaded source for prefix {m['prefix']}"
        ids = [s["id"] for s in family]
        if source_id and source_id not in ids:
            return {}, f"{ref!r}: prefix belongs to {'/'.join(ids)}, but the item cites {source_id}"
        number, subs = int(m["num"]), textnorm.parse_subs(m["subs"])
        found: dict[str, str | None] = {}
        articles: dict[str, str | None] = {}
        for src in family:
            text, origin = lib.text(src["id"])
            if text is None:
                if origin.startswith("unreadable"):
                    return {}, f"{ref!r}: source text for {src['id']} {origin}"
                if allow_missing:
                    report.skip(f"{ref}: source text for {src['id']} not present")
                    continue
                return {}, f"{ref!r}: source text for {src['id']} not present (PDF or extract)"
            arabic = src["language"] == "ar"
            found[src["id"]] = textnorm.locate(text, src["article_heading_regex"], number, subs, arabic)
            articles[src["id"]] = textnorm.locate(text, src["article_heading_regex"], number, [], arabic)
        located = {sid: block for sid, block in found.items() if block is not None}
        if found and not located:
            return {}, f"{ref!r}: article/paragraph not found in {'/'.join(found)}"
        if len(located) < len(found):
            missing = [sid for sid in found if sid not in located]
            return {}, (f"{ref!r}: numbering differs between the texts - found in {', '.join(located)}, "
                        f"not in {', '.join(missing)}")
        outlines = {sid: textnorm.paragraph_numbers(block) for sid, block in articles.items() if block}
        if len({tuple(o) for o in outlines.values()}) > 1:
            shown = "; ".join(f"{sid} {o[-1] if o else 0} numbered paragraph(s)" for sid, o in outlines.items())
            report.note(f"{m['prefix']} Art. {number}: paragraph numbering differs ({shown}); "
                        f"the references to it still resolve in every text")
        return located, None
    m = textnorm.SECTION_REF.match(ref) or textnorm.PARAGRAPH_SIGN_REF.match(ref)
    if m:
        prefix = m.groupdict().get("prefix")
        src = (lib.by_prefix.get(prefix) or [None])[0] if prefix else lib.sources.get(source_id or "")
        if src is None:
            return {}, f"{ref!r}: cannot determine source"
        if source_id and src["id"] != source_id:
            return {}, f"{ref!r}: section belongs to {src['id']}, but the item cites {source_id}"
        text, origin = lib.text(src["id"])
        if text is None:
            if origin.startswith("unreadable"):
                return {}, f"{ref!r}: source text for {src['id']} {origin}"
            if allow_missing:
                report.skip(f"{ref}: source text for {src['id']} not present")
                return {}, None
            return {}, f"{ref!r}: source text for {src['id']} not present"
        if textnorm.normalize(m["section"]) not in textnorm.normalize(text):
            return {}, f"{ref!r}: section heading not found in {src['id']}"
        return {src["id"]: text}, None
    return {}, f"{ref!r}: unrecognised reference format"


# --------------------------------------------------------------------------- checks

def check_schemas(lib: Library, report: Report) -> None:
    problems: list[str] = []
    for name, schema in [*lib.schemas.items(), ("risk-facts.schema.json", lib.facts_schema)]:
        try:
            Draft202012Validator.check_schema(schema)
        except Exception as exc:  # pragma: no cover - reported
            problems.append(f"{name}: invalid schema: {exc}")
    problems += validate_with(lib.schemas["sources.schema.json"], lib.sources_doc, "sources.json")
    problems += validate_with(lib.schemas["risk-rules.schema.json"], lib.risk_rules, "risk-rules.yaml")
    for path, doc in lib.scenarios:
        problems += validate_with(lib.schemas["scenario-risk.schema.json"], doc, f"scenarios/risk/{path.name}")
        for key in ("facts", "previous_facts"):
            if key in doc:
                problems += validate_with(lib.facts_schema, doc[key], f"{path.name}:{key}")
    report.result("schemas", problems, f"{len(lib.schemas) + 1} schemas, sources and rules, "
                                       f"{len(lib.scenarios)} scenario files valid")


def check_sources(lib: Library, report: Report, allow_missing: bool) -> None:
    problems: list[str] = []
    ids = [s["id"] for s in lib.sources_doc["sources"]]
    dupes = [i for i, c in Counter(ids).items() if c > 1]
    problems += [f"duplicate source id {d}" for d in dupes]
    hashed = web_hashed = 0
    for s in lib.sources.values():
        if s["translation_of"] and s["translation_of"] not in lib.sources:
            problems.append(f"{s['id']}: translation_of {s['translation_of']} is not a source")
        if s.get("format") == "html" and s["sha256"]:
            extract = lib.repo / s["text_extract"]
            if not extract.is_file():
                if allow_missing:
                    report.skip(f"sha256 {s['id']}: {s['text_extract']} not present")
                else:
                    problems.append(f"{s['id']}: text extract of the official page not found: {s['text_extract']}")
                continue
            actual = textnorm.sha256_text(extract.read_text(encoding="utf-8"))
            if actual != s["sha256"]:
                problems.append(f"{s['id']}: SHA-256 mismatch for {s['text_extract']} (manifest {s['sha256'][:12]}..., extract {actual[:12]}...) - the official text or its extract changed: re-verify the citations and get specialist approval")
            else:
                web_hashed += 1
        if s["local_file"]:
            pdf = lib.repo / s["local_file"]
            if not pdf.is_file():
                if allow_missing:
                    report.skip(f"sha256 {s['id']}: {s['local_file']} not present")
                else:
                    problems.append(f"{s['id']}: local file not found: {s['local_file']}")
                continue
            actual = textnorm.sha256_file(pdf)
            if actual != s["sha256"]:
                problems.append(f"{s['id']}: SHA-256 mismatch for {s['local_file']} (manifest {s['sha256'][:12]}..., file {actual[:12]}...) - the official file changed: re-verify the citations and get specialist approval")
            else:
                hashed += 1
    report.result("sources", problems, f"{len(ids)} sources, {hashed} PDF hashes and {web_hashed} official web-page "
                                       f"extract hash(es) match")


def _cited_items(lib: Library) -> list[tuple[str, dict[str, Any]]]:
    """(label, item) for every rules item that carries a citation and related articles."""
    rr = lib.risk_rules
    items = [(p["id"], p) for p in rr["principles"]]
    items += [(f"required_facts.{f['path']}", f) for f in rr["required_facts"]]
    items += [(i["id"], i) for i in lib.all_risk_rules() + rr["mitigations"] + rr["reassessment_triggers"]]
    items.append(("matrix", rr["matrix"]))
    items += [(f"parameters.{name}", p) for name, p in rr["parameters"].items()]
    return items


def check_articles(lib: Library, report: Report, allow_missing: bool) -> None:
    problems: list[str] = []
    n = 0
    resolved: Counter[tuple[str, str]] = Counter()  # (source id, "citations" | "related") -> count

    def ref(ref_text: str, source_id: str | None, label: str, kind: str) -> None:
        nonlocal n
        located, problem = resolve_reference(lib, ref_text, source_id, report, allow_missing)
        if problem:
            problems.append(f"{label}: {problem}")
        elif located:
            n += 1
            resolved.update((sid, kind) for sid in located)

    def cite(item: dict[str, Any], label: str) -> None:
        c = item.get("citation")
        if isinstance(c, dict):
            src = lib.sources.get(c["source_id"])
            if src is None:
                problems.append(f"{label}: unknown source {c['source_id']}")
                return
            if src["kind"] == "draft" or src["status"] != "in_force":
                problems.append(f"{label}: cites {c['source_id']} (kind {src['kind']}, status {src['status']})")
                return
            original = lib.sources.get(src["translation_of"] or "")
            if not src["authoritative"] and original and original["status"] == "in_force":
                problems.append(f"{label}: cites the translation {src['id']} although the authoritative text "
                                f"{original['id']} is in force: cite {original['id']}")
                return
            ref(c["article"], c["source_id"], label, "citations")
        for rel in item.get("related_articles", []):
            ref(rel, None, f"{label} related", "related")

    for label, item in _cited_items(lib):
        cite(item, label)
    arabic = sorted({sid for sid, _ in resolved if lib.sources[sid]["language"] == "ar"
                     and lib.sources[sid]["authoritative"]})
    in_arabic = ", ".join(f"{sid} {resolved[(sid, 'citations')]} citation(s) + {resolved[(sid, 'related')]} related"
                          for sid in arabic)
    report.result("articles", problems, f"{n} article references resolved in in-force sources"
                                        + (f"; in the authoritative Arabic text: {in_arabic}" if arabic else ""))


def check_fields(lib: Library, report: Report) -> None:
    problems: list[str] = []
    n = 0

    def logic(expr: Any, label: str) -> None:
        nonlocal n
        problems.extend(f"{label}: {p}" for p in jsonlogic.validate(expr))
        for path in jsonlogic.var_paths(expr):
            n += 1
            if not schema_has_path(lib.facts_schema, path):
                problems.append(f"{label}: unknown field {path!r}")

    rr = lib.risk_rules
    for item in lib.all_risk_rules():
        logic(item["condition"], item["id"])
    for m in rr["mitigations"]:
        logic(m["applies_if"], m["id"])
    for f in rr["required_facts"]:
        n += 1
        if not schema_has_path(lib.facts_schema, f["path"]):
            problems.append(f"required_facts: unknown field {f['path']!r}")
    report.result("fields", problems, f"{n} field references exist in the facts schema")


def check_integrity(lib: Library, report: Report) -> None:
    problems: list[str] = []
    today = dt.date.today()
    rr = lib.risk_rules
    rule_ids = [x["id"] for x in lib.all_risk_rules() + rr["mitigations"] + rr["principles"]
                + rr["reassessment_triggers"]]
    problems += [f"duplicate risk rule id {i}" for i, c in Counter(rule_ids).items() if c > 1]
    for label, value in (("risk-rules.yaml", rr["last_verified"]),
                         ("sources.json", lib.sources_doc["last_verified"])):
        try:
            if dt.date.fromisoformat(str(value)) > today:
                problems.append(f"{label}: last_verified {value} is in the future")
        except ValueError:
            problems.append(f"{label}: invalid last_verified {value!r}")
    # taxonomy sync (canonical file: data/taxonomy/classification-taxonomy.json)
    tax_flags = [f["key"] for f in lib.taxonomy["special_flags"]]
    facts_flags = lib.facts_schema["properties"]["data_categories"]["items"]["properties"]["flags"]["items"]["enum"]
    if facts_flags != tax_flags:
        problems.append("risk-facts flags enum differs from the taxonomy flags")
    report.result("integrity", problems, f"{len(rule_ids)} unique rule ids, taxonomy in sync")


def check_scenarios(lib: Library, report: Report) -> None:
    problems: list[str] = []
    trig_ids = {t["id"] for t in lib.risk_rules["dpia_triggers"]}
    mit_ids = {m["id"] for m in lib.risk_rules["mitigations"]}
    fact_paths = {f["path"] for f in lib.risk_rules["required_facts"]}
    files = lib.scenarios
    if len(files) < MIN_RISK_SCENARIOS:
        problems.append(f"risk: {len(files)} scenarios (expected at least {MIN_RISK_SCENARIOS})")
    ids = [d["id"] for _, d in files]
    problems += [f"risk: duplicate scenario id {i}" for i, c in Counter(ids).items() if c > 1]
    missing_cases = ACCEPTANCE_CASES - ({d.get("acceptance_case") for _, d in files} - {None})
    if missing_cases:
        problems.append(f"risk: no scenario covers acceptance scenario(s) {sorted(missing_cases)}")
    for path, d in files:
        label = f"risk/{path.name}"
        if not path.name.startswith(d["id"]):
            problems.append(f"{path.name}: file name must start with the scenario id {d['id']}")
        problems += [f"{label}: unknown DPIA trigger {t}" for t in d["expected_dpia_triggers"] if t not in trig_ids]
        for m in d["mitigations"] + d.get("previous_mitigations", []):
            if m["id"] not in mit_ids:
                problems.append(f"{label}: unknown mitigation {m['id']}")
        problems += [f"{label}: {f} is not a required fact" for f in d["expected_missing_fields"] if f not in fact_paths]
        if d["expected_dpia_required"] != bool(d["expected_dpia_triggers"]):
            problems.append(f"{label}: expected_dpia_required inconsistent with triggers")
    report.result("scenarios", problems, f"risk {len(files)}")


def print_counts(lib: Library) -> None:
    rr = lib.risk_rules
    print("\nCounts")
    print("  sources by status: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(s["status"] for s in lib.sources.values()).items())))
    print(f"  risk rules: {len(rr['dpia_triggers'])} DPIA triggers, {len(rr['severity']['floors'])} severity floors, "
          f"{len(rr['severity']['aggravating'])} aggravating, {len(rr['likelihood']['factors'])} likelihood factors, "
          f"{len(rr['mitigations'])} mitigations, {len(rr['principles'])} principles, "
          f"{len(rr['reassessment_triggers'])} re-assessment triggers")
    cited = Counter(item["citation"]["source_id"] for _, item in _cited_items(lib)
                    if isinstance(item.get("citation"), dict))
    print("  rule citations by source: " + ", ".join(f"{k} {v}" for k, v in sorted(cited.items())))
    print(f"  risk scenarios: {len(lib.scenarios)}")
    print(f"  rules last verified: {rr['last_verified']}")


def run(allow_missing: bool = False, repo: Path = REPO, show_counts: bool = True) -> int:
    report = Report()
    lib = Library(repo)
    check_schemas(lib, report)
    check_sources(lib, report, allow_missing)
    check_articles(lib, report, allow_missing)
    check_fields(lib, report)
    check_integrity(lib, report)
    check_scenarios(lib, report)
    if report.skipped:
        print(f"SKIP  {len(report.skipped)} check(s) skipped because official files are not present locally")
        for s in sorted(set(report.skipped))[:10]:
            print(f"      - {s}")
    for note in report.notes:
        print(f"NOTE  {note}")
    if show_counts:
        print_counts(lib)
    print("\nRESULT: " + ("FAILED" if report.failed else "ALL CHECKS PASSED")
          + (f" ({report.failed} check group(s) failed)" if report.failed else ""))
    return 1 if report.failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--allow-missing-sources", action="store_true",
                        help="skip hash and article checks for official files that are not present locally")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass
    return run(allow_missing=args.allow_missing_sources)


if __name__ == "__main__":
    sys.exit(main())
