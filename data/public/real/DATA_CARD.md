# Data card: real public tables for Discovery (Phase 8)

Real, openly licensed tables, profiled exactly as Discovery profiles an uploaded CSV, labelled
with the classification taxonomy, and used for three things: a new frozen test set
(`public_real_test`), a dev set for every Phase-8 choice (`public_real_dev`) and real training
data for the v2 fine-tune (`public_real_train`).

## Sources and licences

| Source | What | Licence | Tables used | Raw retrieved |
|---|---|---|---|---|
| Qatar Open Data Portal (www.data.gov.qa, Opendatasoft API) | government statistics; headers in Arabic and English (the portal's field labels) | CC BY 4.0 (each dataset's licence metadata reads "CC BY"; only those were kept) | 260 | 2026-11-28 |
| UCI Machine Learning Repository (archive.ics.uci.edu API) | research datasets with variable descriptions: clinical, census, credit, survey, physical and scientific measurements | CC BY 4.0 (the repository's licence statement) | 150 | 2026-11-28 |
| US open-government portals (Socrata Discovery API; the city, county, state and federal portals data.gov federates) | operational records: payroll, licences, inspections, 311, crashes, court and lobbying filings, budgets | per dataset, kept only when public domain or an open licence that allows redistribution: Public Domain (128), CC0 (9), ODC-PDDL (6), CC BY 4.0 (9), ODC-BY (9), ODbL (7), CC BY-SA 4.0 (1) | 169 from 51 portals | 2026-11-28 |

Not used: the Saudi Open Data portal (open.data.gov.sa). Its public category endpoint answers,
but its dataset search returns the firewall's "Request Rejected" page to automated clients,
and working around that would mean bypassing bot protection, so no Saudi table was fetched.
Arabic headers come from the Qatar portal instead. Kaggle and other sources whose terms
forbid redistribution were not considered.

The licences are recorded per table in `tables.jsonl` (`licence`, `url`).

## What is committed and what is not

- **Committed** (`data/public/real/`): `tables.jsonl` (per table: source, dataset id, title,
  publisher, licence, URL, row count, every column name, the labelled columns, the split
  group and split, the SHA-256 of the raw file), `columns.jsonl` (per labelled column: name,
  original header, declared comment, inferred data type, null and distinct ratios, value
  shapes and shape-masked samples, no character kept), `splits.json`, the labels
  (`public_real_v1.jsonl`, `public_real_v1_test.jsonl`), `CHECKSUMS`, `agreement_test.json`.
  **No raw value is committed**: where Discovery would show a model a tagged excerpt of free
  text, the committed file keeps only shape masks, because ordinary words of real text can
  name a person the taggers miss.
- **Not committed**: the raw downloads (`S:\mizan-ft-cache\public-raw\<source>\`, one new
  directory per source, parsed with `python -I`, never executed), the local profile cache
  with sampled raw values that the rules need for checksums and patterns
  (`ml/eval/.cache/public_real/profiles.json`), and the annotation sheets (which show up to
  six category values of low-cardinality columns).
- Rebuild: `fetch_qatar.py`, `fetch_uci.py`, `fetch_socrata.py`, then `build_columns.py`
  (`data/public/scripts/real/`, run from `backend` with `uv run python -I`).

## Profiling and selection

Every raw CSV (at most 2,000 rows) goes through Discovery's own `FileConnector` and
`build_profiles`, the path of an uploaded CSV: names are sanitised the same way, types are
inferred the same way, 500 rows are sampled. The dataset title is the table comment (what a
database with table comments gives the scanner). Per table at most 10 (Qatar), 12 (UCI) or
14 (US) columns are labelled; every column stays as context for the rules and the prompt.
Qatar tables label their Arabic headers first (plus at most three Latin ones), because
Arabic headers are the scarce resource. Near-identical Qatar tables (the same table published
for another year) were collapsed before download.

## Splits (by source group, never by column)

| Split | Tables | Labelled columns | Qatar (Arabic) | UCI | US portals |
|---|---|---|---|---|---|
| train | 454 | 3,813 | 792 (297) | 1,435 | 1,586 |
| dev | 61 | 389 | 200 (70) | 86 | 103 |
| test (frozen) | 64 | 438 | 276 (136) | 77 | 85 |

Groups: a Qatar header family (tables whose header sets overlap by Jaccard >= 0.5 are one
group, so a table and its near-copies share a split; one publisher holds 543 of the 700
downloaded tables, so the publisher could not be the unit), a UCI dataset, or a US portal
(city, county, state or agency). A seeded search (seed 1258) chose the assignment closest to
the per-source targets with at least 300 test columns and at least 30% Arabic. The test split
is 31.1% Arabic (136 of 438).

## Labels

The guideline is `ANNOTATION.md` (it extends `data/gold/LABELING.md`): decide what one row of
the table is (a person or a person's event, an organisation or thing, or an aggregate), then
label the column. Aggregates are non-personal throughout, record-level data about people is
personal, and health, criminal, ethnic, religious or political content of a person's own
record is sensitive.

- **Test (`public_real_v1_test.jsonl`)**: two blind annotators, both LLM agents (Claude),
  each labelling all 438 rows without the rules' pre-label and without access to the other's
  file. Agreement: PDPL category 100% (Cohen's kappa 1.00), type 99.5% (kappa 0.99); the 2
  type disagreements (same category) were decided by a third, independent LLM agent from the
  guideline (written rule: where type and category agree the label stands; otherwise the
  adjudicator decides). A first run of annotator B was **discarded**: its labels were
  identical to A's on every row and its file was written seconds after A's, so independence
  could not be shown; B was re-run with tool access restricted to the sheet. The set was
  frozen (SHA-256 in `CHECKSUMS`, commit `e4efdec`) before any rule change was evaluated,
  any model was trained and any threshold was tuned; the person running Phase 8 never read
  its rows.
- **Train and dev (`public_real_v1.jsonl`)**: one LLM agent per sheet of about 700 rows
  (Claude; the dev sheet and the test sheets with the larger model), shown the rules'
  pre-label as a hint and told it is often wrong; 3,085 of 4,202 labels differ from the
  pre-label's category (mostly aggregate and measurement columns the rules call personal). Spot check: 60 rows (20 per category, seed 7) read by the Phase-8
  operator; 4 were debatable (a crash district as `city_region`, blood-donation frequency as
  health, a lobbyist's employer as `job_info`, a Vietnam-era flag typed `job_info`), none
  clearly wrong.
- NDMO level, identifier strength and the sensitive floor follow the taxonomy
  (`assemble_labels.py`).

Category counts: test 358 non-personal / 49 personal / 31 sensitive; dev 325 / 52 / 12;
train 3,068 / 379 / 366. Qatar tables are all aggregates, so every Qatar column is
non-personal; the personal and sensitive test columns come from 14 record-level tables (7 UCI,
7 US), so they are strongly clustered.

## Known limits

- Both test annotators are the same model family with the same guideline: a kappa of 1.00
  says the guideline is unambiguous for them, not that two humans would agree as often. No
  human has reviewed the labels.
- Real government open data is mostly aggregate: 82% of the test columns are non-personal.
  The set therefore measures over-flagging (the rules' main weakness) far more than
  under-flagging, and its sensitive recall rests on 31 columns from 3 tables.
- De-identified research records (UCI) are labelled personal or sensitive because each row
  is a person; reviewers who treat them as anonymous data would label them non-personal.
