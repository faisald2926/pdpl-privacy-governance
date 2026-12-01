# Legal data for the Risk module (Saudi PDPL)

Machine-readable, verifiable legal content behind the Risk module (privacy risk assessment / DPIA): the deterministic rules
that score a processing activity, the facts they read, and the official sources they cite.
**Traceability beats volume**: every rule points to an exact article that code checks against the
official file, or is labelled a platform proposal.

> Rules last verified: **2026-12-01** (`last_verified` in `risk-rules.yaml` and `sources.json`). Content
> approval by the privacy specialist: **pending** (`approval.status` in `risk-rules.yaml`).

## Layout

| Path | What it is |
|---|---|
| `sources.json` | Manifest of official sources: issuer, version, date, language, authoritative or translation, local PDF name, **SHA-256**, official URL, status (`in_force`, `proposed`, `superseded`, `pending_download`). |
| `risk-facts.schema.json` | JSON Schema of the facts of one processing activity, plus the `derived` / `computed` blocks the engine fills in. |
| `risk-rules.yaml` | Deterministic, editable Risk rules: DPIA triggers, severity and likelihood factors, mitigations, matrix, priorities, re-assessment triggers. |
| `schemas/` | JSON Schemas for the manifest, the rules and the risk scenario files. |
| `tools/verify.py` | The verifier (see below). |
| `tools/risk_engine.py` | Reference engine: the semantics the Risk module must reproduce, tested against `data/scenarios/risk/`. |
| `tools/categories.py` | Raises a declared data category to its taxonomy defaults (`data/taxonomy/classification-taxonomy.json`). |
| `tools/jsonlogic.py`, `tools/textnorm.py` | Three-valued JSON-Logic evaluator; source loading, text normalisation, article locator (English and Arabic numbering). |
| `tools/boe_extract.py` | Builds the in-force Arabic PDPL from the Bureau of Experts page (applies the amendment notes shown under each article). |
| `tools/pdf_ar_extract.py` | Reads an Arabic PDF whose text layer is in drawing order (the SDAIA Implementing Regulation): `python data/legal/tools/pdf_ar_extract.py ir-ar` writes the extract and prints the outline and SHA-256. |
| `tests/` | pytest suite (verifier and its negative cases, engine vs. scenarios, safe-side properties). |

The Risk module keeps byte-identical copies of `risk-rules.yaml`, `risk-facts.schema.json`,
`sources.json` (citation links) and the taxonomy in `backend/app/modules/risk/data/`; a backend test
fails when they drift.

## Conditions (JSON-Logic subset, three-valued)

Operators: `var`, `missing`, `==`, `!=`, `!`, `!!`, `and`, `or`, `in`, `<`, `<=`, `>`, `>=`.
A field that is absent or `null` is **UNKNOWN**; unknown propagates (Kleene logic: `and` is false if any
operand is false, `or` is true if any operand is true, otherwise unknown). `==` is strict. Conditions may
reference only fields defined in `risk-facts.schema.json`; `verify.py` enforces it.

## Risk rules (risk-rules.yaml)

DPIA triggers cite IR Art. 25(1)(a)-(d). Severity = highest floor of the present factors (sensitive,
biometric/genetic, criminal/parents unknown, health, credit, minors, official ID, financial, location),
plus aggravating factors (large volume, solely automated decisions), capped at 4. Likelihood = points of
present factors (recipients, processors, transfer, retention, monitoring, linking, new technology,
indirect collection, marketing/profiling, broad access) mapped to 1-4. Risk = matrix(severity, likelihood).
**Unknown facts count as present** and missing required facts **block** the final assessment; safeguards
lower risk only with evidence and never push severity below 2 while sensitive data remains. Weights,
thresholds and the matrix are platform proposals (`citation: platform_proposed`), not law.

## Verification

```
uv run --project data/legal python data/legal/tools/verify.py          # or: uv run data/legal/tools/verify.py
uv run --project data/legal pytest data/legal
```

`verify.py` exits non-zero on any failure. It checks:

* **schemas** - the manifest, the rules and every risk scenario validate against `schemas/`; scenario facts validate against the facts schema.
* **sources** - the SHA-256 of every local official PDF matches `sources.json`; an official text published as a web page (`format: html`, such as the Arabic PDPL on the Bureau of Experts portal) is kept as a local plain-text extract and its normalised SHA-256 is checked the same way. A PDF whose text layer is stored in drawing order (`text_layer: visual_rtl`, the Arabic Implementing Regulation) is read through `tools/pdf_ar_extract.py`; if that reader meets anything it does not recognise, the check fails rather than skipping.
* **articles** - every rule citation and related article exists (article, paragraph and sub-paragraph) in the cited source, found in the text extracted from the hashed PDF (PyMuPDF) or from the local text extract when PyMuPDF is unavailable; `page_range` separates instruments bundled in one PDF (the IR file also contains the 2023 Transfer Regulation). A rule may cite only an in-force source, never a draft, proposed, superseded or not-downloaded one. When the authoritative Arabic text is in force, a rule must cite it rather than the English translation, and every reference must resolve with the same numbering in both.
* **fields** - conditions use allowed operators and existing fields.
* **integrity** - unique rule ids, valid dates, risk-facts flags equal to the taxonomy flags.
* **scenarios** - at least 30 risk cases, ids, cross-references to triggers, mitigations and required facts, and coverage of the Risk acceptance scenarios (`acceptance_case` R1-R3).

The PDFs (repo root) and text extracts (`private/research/`) are gitignored. In a clean clone run
`verify.py --allow-missing-sources`: hash and article checks are reported as SKIP; everything else still runs.

## Update process

1. **Change detection.** Put the official files listed in `sources.json` in the repo root and run
   `verify.py`. A different SHA-256 fails the `sources` check: the official text changed, so every rule
   citing that source is re-checked.
2. **Manual specialist approval.** Changes to conditions, weights or citations are proposed as a new
   `version` of the rules, re-verified by `verify.py`, and approved by the privacy officer
   (`approval.status`). Nothing is applied before approval; the Risk module re-assesses on the new version.
3. **Drafts** (consultations such as the Oct 2026 IR amendments, `ir-draft-2026-10`) are registered in
   `sources.json` as `proposed` and never cited or applied. If adopted, the official text is downloaded,
   hashed and cited through the same approval.
4. `last_verified` is updated on each successful verification and approval.

## Coverage statement

Cited (in force, verified against the official Arabic texts and, with the same numbering, the official
English translations): the PDPL (amended) and its Implementing Regulation (Sept 2023), in particular the impact-assessment cases of IR Art. 25, the legal bases, sensitive,
health, credit and minors' data, processors, disclosure, transfers (PDPL Art. 29), retention, security and
direct marketing as risk factors; the NDMO Data Classification Policy only for the "highest level of
protection" principle.

Not covered / limits:

* **The PDPL is cited from its official Arabic text** (Bureau of Experts, amended by M/148; the
  extract is built by `tools/boe_extract.py`, which applies the amendment notes shown under each
  article and stops on any form it does not recognise). The English translation stays as a reference.
* **The Implementing Regulation is cited from its official Arabic text** (SDAIA PDF
  `ImplementingRegulationPersonalDataProtectionLawAr.pdf`, pages 2-21, downloaded by hand because
  SDAIA refuses automated downloads). Its text layer is stored in drawing order, with presentation
  forms, filler glyphs and two mis-mapped paragraph digits (Art. 27); `tools/pdf_ar_extract.py`
  rebuilds the reading order from glyph positions and stops on anything else. The PDF states no
  resolution number or issue date. The English translation differs in layout only in Art. 18 (it
  numbers both paragraphs "1-"), which no rule cites.
* **Arabic official text of the Transfer Regulation not yet added** (PDF only, not downloaded).
* **Transfer Regulation v2.0 (Sept 2024), SCCs, transfer risk-assessment guideline: pending download.**
  The 2023 transfer text bundled in the IR PDF is marked `superseded` and not cited.
* SDAIA guidelines on breach procedure, records of processing, privacy policy, minimisation and destruction
  are not loaded.
* **Sector-specific rules** (health, SAMA and the Credit Information Law, telecom, education) and other
  laws are out of scope; the rules raise severity for those data types and leave the legal judgement to the
  specialist.
* Laws of other countries are out of scope.

## Interpretation points flagged for the specialist

* PDPL Art. 22 reads as covering "any product or service" while IR Art. 25(1) lists DPIA cases. The rules
  score every processing activity and require a written DPIA in the IR cases.
* "Vital interest" (IR Art. 1(4)) is offered as a legal-basis label but is not one of the PDPL Art. 6
  grounds; the specialist decides.
* "Making decisions based on automated processing" (IR Art. 4(5), 25(1)(c)) is applied to assistive
  automated output reviewed by a person as well (safe side).
* "Large scale", "core activities" and "new technologies" are undefined; the 100,000-person threshold is a
  platform parameter.
* DPIA trigger IR Art. 25(1)(d) ("likely to cause serious harm") is also raised when the inherent risk is
  "very high" - a platform interpretation, labelled as such.
