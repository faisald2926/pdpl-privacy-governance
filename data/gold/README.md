# Public gold set v1 (assistant draft)

Labelled column-classification set built from public schema metadata (BIRD dev, Spider, Synthea dictionary). Labels are **assistant drafts** (`label_source: assistant_draft`, `needs_human_check: true`) and follow `data/taxonomy/classification-taxonomy.json`. See `LABELING.md` for the guideline.

Files:

- `public_gold_v1.jsonl` - all labelled columns (one JSON object per line)
- `splits.json` - database -> split assignment (split by database; no database appears in two splits)
- `public_gold_v1_test.jsonl` - the frozen test split; hashes in `CHECKSUMS`
- `candidates.jsonl`, `labels/part*.tsv` - sampling output and the hand-written labels (source of truth)
- `scripts/` - `select_sample.py`, `build_gold.py` (regenerates everything here); `tests/` - validator

Not covered: Arabic column names (no open Arabic source was reachable; the synthetic generator covers Arabic) and real data values (metadata only).

## Size

| split | databases | columns |
|---|---|---|
| train | 31 | 304 |
| dev | 7 | 73 |
| test | 10 | 125 |
| **all** | 48 | 502 |

## Split x PDPL category

| split | non_personal | personal | sensitive | total |
|---|---|---|---|---|
| train | 176 | 104 | 24 | 304 |
| dev | 42 | 25 | 6 | 73 |
| test | 69 | 38 | 18 | 125 |

## Split x domain

| domain | train | dev | test | total |
|---|---|---|---|---|
| identity | 34 | 10 | 14 | 58 |
| contact | 7 | 0 | 2 | 9 |
| location | 10 | 1 | 6 | 17 |
| financial | 5 | 1 | 1 | 7 |
| health | 20 | 1 | 19 | 40 |
| employment | 14 | 1 | 6 | 21 |
| education | 4 | 0 | 1 | 5 |
| family | 0 | 1 | 1 | 2 |
| special | 5 | 5 | 1 | 11 |
| online | 15 | 9 | 2 | 26 |
| commerce | 9 | 1 | 2 | 12 |
| business | 93 | 20 | 31 | 144 |
| technical | 84 | 22 | 39 | 145 |
| free_text | 4 | 1 | 0 | 5 |

## Split x PDPL category x domain

| split | pdpl | identity | contact | location | financial | health | employment | education | family | special | online | commerce | business | technical | free_text |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| train | non_personal | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 93 | 83 | 0 |
| train | personal | 34 | 7 | 10 | 5 | 1 | 14 | 4 | 0 | 0 | 15 | 9 | 0 | 1 | 4 |
| train | sensitive | 0 | 0 | 0 | 0 | 19 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 0 |
| dev | non_personal | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 20 | 22 | 0 |
| dev | personal | 10 | 0 | 1 | 1 | 0 | 1 | 0 | 1 | 0 | 9 | 1 | 0 | 0 | 1 |
| dev | sensitive | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 5 | 0 | 0 | 0 | 0 | 0 |
| test | non_personal | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 38 | 0 |
| test | personal | 14 | 2 | 6 | 1 | 2 | 6 | 1 | 1 | 0 | 2 | 2 | 0 | 1 | 0 |
| test | sensitive | 0 | 0 | 0 | 0 | 17 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |

## Split x source dataset

| source | train | dev | test |
|---|---|---|---|
| bird_dev | 144 | 38 | 19 |
| spider | 160 | 35 | 56 |
| synthea_dictionary | 0 | 0 | 50 |

## Confidence

| confidence | columns |
|---|---|
| high | 380 |
| medium | 108 |
| low | 14 |

## Databases per split

- **train**: behavior_monitoring, california_schools, chinook_1, club_1, county_public_safety, customers_and_addresses, customers_card_transactions, debit_card_specializing, driving_school, election_representative, european_football_2, formula_1, hospital_1, insurance_policies, loan_1, pets_1, sakila_1, scholar, school_bus, small_bank_1, store_1, student_1, student_assessment, student_club, superhero, thrombosis_prediction, toxicology, tracking_grants_for_research, twitter_1, voter_1, voter_2
- **dev**: allergy_1, apartment_rentals, codebase_community, department_store, e_government, financial, perpetrator
- **test**: card_games, company_employee, dog_kennels, e_learning, gymnast, hr_1, insurance_and_eClaims, insurance_fnol, synthea, wedding
