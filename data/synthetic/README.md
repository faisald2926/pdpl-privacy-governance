# mizan_synth: synthetic Saudi company databases

Deterministic generator of **fully fictional** operational databases for Athar. They serve two purposes:

1. the **live demo database** the Discovery module connects to (`rawabi_retail`, plus five more), and
2. **ground truth** for measuring the column classifier: every column has a label from
   `data/taxonomy/classification-taxonomy.json`, and the train/test split is **by database**.

Same seed, same bytes: `build --seed 42` always produces byte-identical output (fixed snapshot date `2026-10-31`).

## Databases

| Database | Company (fictional) | Sector | Split | Tables | Columns | Rows |
|---|---|---|---|---:|---:|---:|
| `rawabi_retail` | Rawabi Retail Co. / شركة روابي للتجزئة | omnichannel retail (demo) | train | 35 | 354 | ~476k |
| `shifa_clinic` | Shifa Clinics Co. / شركة عيادات شفاء | healthcare | **test** | 15 | 138 | ~161k |
| `masar_fintech` | Masar Pay Co. / شركة مسار باي | wallet + BNPL | **test** | 17 | 148 | ~228k |
| `nawras_telecom` | Nawras Telecom Co. / شركة نورس للاتصالات | telecom | train | 9 | 71 | ~122k |
| `manara_schools` | Manara Private Schools / مدارس المنارة الأهلية | education | train | 9 | 66 | ~76k |
| `qafila_logistics` | Qafila Logistics Co. / شركة قافلة للخدمات اللوجستية | logistics | train | 8 | 73 | ~89k |

Run `uv run python -m mizan_synth stats --out output --types` for exact counts and the label distribution.

`rawabi_retail` schemas: `catalog` (public products/stores), `crm`, `sales`, `loyalty`, `app` (events, device IDs,
geolocation), `delivery` (drivers, shipments, GPS breadcrumbs), `support` (Arabic/English tickets that sometimes contain
phones, IDs, IBANs and health remarks), `marketing` (campaigns, audiences, deliberately incomplete consent), `hr`
(iqama/national IDs, salaries, IBANs, sick-leave reasons, dependants, religion, blood group), `finance` (supplier
invoices with CR/VAT: non-personal), `legacy` (an Arabic-column-name import, a "bad practice" card log with full test
PANs and CVV, and a cryptic `col_01..col_10` spreadsheet import).

Each company uses its own naming convention so a model is tested on conventions it has not seen:
camelCase quoted identifiers (`masar_fintech`), heavy abbreviations (`shifa_clinic`: `pt_nid`, `rx_drug`),
Oracle-style `UPPER_CASE` (`nawras_telecom`), Arabic transliteration (`manara_schools`: `hawiyat_wali`, `al_qabila`),
legacy short names (`qafila_logistics`: `cnee_ph`, `f01..f10`).

## Quick start

```bash
cd data/synthetic
uv sync
uv run pytest                                              # ~30 s, builds a 15 % scale copy in a temp dir
uv run python -m mizan_synth build --seed 42 --out output  # ~1 min, all six databases
uv run python -m mizan_synth stats --out output --types
```

Load into any PostgreSQL 16 server (passwords are read from environment variables, never from the command line):

```bash
export TARGET_DB_PASSWORD=...           # superuser of the target server
export TARGET_DB_READER_PASSWORD=...    # password to give the read-only role
uv run python -m mizan_synth load --dsn "host=localhost port=5434 user=postgres dbname=postgres" --out output
uv run python -m mizan_synth create-reader --dsn "host=localhost port=5434 user=postgres dbname=postgres"
uv run python -m mizan_synth check-reader --dsn "host=localhost port=5434 user=mizan_reader dbname=postgres"
uv run python -m mizan_synth stats --out output --dsn "host=localhost port=5434 user=postgres dbname=postgres"
```

`load` is idempotent: each database gets a `COMMENT ON DATABASE` marker with the build's content hash; a database whose
marker matches is skipped, one holding a different build or foreign tables is left alone unless `--force` (drop and
recreate). Each database loads in a single transaction (DDL, `COPY`, then foreign keys and indexes).

## Docker (`target-db` on host port 5434)

```bash
export TARGET_DB_PASSWORD=...  TARGET_DB_READER_PASSWORD=...
docker compose -f data/synthetic/compose.yml up -d --build
docker compose -f data/synthetic/compose.yml logs target-seed
```

- `target-db`: `postgres:16-alpine`, named volume `mizan_target_db_data`, healthcheck, creates the six empty databases on
  first start (`docker/initdb/01-create-databases.sql`).
- `target-seed`: one-shot. The image generates the dataset at **build** time (`ARG SEED=42`); at run time it waits for
  the server, loads every database (skipped if already loaded) and creates or refreshes the role `mizan_reader`:
  `LOGIN`, `CONNECT` on the six databases only (`CONNECT` revoked from `PUBLIC`), `USAGE` on their schemas, `SELECT` on
  their tables (plus default privileges), `default_transaction_read_only = on`, `statement_timeout = 60s`. No other
  privilege, so writes fail even if a session turns read-only mode off.
- The compose file works standalone and can be pulled into the root compose with
  `include: [data/synthetic/compose.yml]` (paths are relative to this folder).

### Environment variables

| Variable | Required | Used by | Meaning |
|---|---|---|---|
| `TARGET_DB_PASSWORD` | yes | target-db, target-seed | password of the `postgres` superuser of the demo server (seeding only) |
| `TARGET_DB_READER_PASSWORD` | yes | target-seed | password set on the read-only role `mizan_reader`; the platform connects with it |
| `TARGET_DB_PORT` | no (5434) | target-db | host port |

Both passwords use `${VAR:?}`: compose refuses to start without them. Generate random values in the setup script; never
commit them. Platform connection (from the host): `host=localhost port=5434 user=mizan_reader dbname=rawabi_retail`;
from another container on the same compose network: `host=target-db port=5432`.

## Output layout

```
output/
  manifest.json              generator version, seed, scale, overall content hash, per-database summary
  splits.json                {"train": [...], "test": ["shifa_clinic", "masar_fintech"], "demo_database": "rawabi_retail"}
  csv/                       rawabi_crm_customers.csv, rawabi_hr_employees.csv, rawabi_sales_returns.csv,
                             rawabi_support_tickets.csv (UTF-8, no BOM, header row) + labels.json for the CSV-upload path
  <db>/
    schema.sql               schemas, tables, PK/UNIQUE/CHECK (pre-data)
    constraints.sql          declared foreign keys + indexes (post-data)
    data/<schema>.<table>.tsv  PostgreSQL COPY text format
    load.psql                manual load with psql \copy
    labels.json              ground truth for EVERY column (+ table list with declared/undeclared FKs)
    quality_defects.json     injected defects with affected keys, undeclared FKs, usage restrictions
    free_text_annotations.jsonl  entity spans inside free-text values (row-level ground truth)
    data_dictionary.md       bilingual EN/AR data dictionary
    manifest.json            sha256 of every file + content hash (used as the load marker)
```

### `labels.json` column entry

`schema, table, column, data_type, type` (taxonomy key), `pdpl, flags, ndmo, identifier, domain` (derived from the
type, merged with `contains` by the taxonomy's highest-wins rule, then the sensitive-floor rule), `meaning_en, meaning_ar,
naming_style, contains` (other types present inside free text / JSON / mixed columns), `null_rate`, and
`override_reason` when context overrides the type default (e.g. a company's bank account is an `iban` but not personal).

`naming_style`: `clear` (`national_id`, `nationalId`), `transliterated` (`hawiyat_wali`), `arabic` (`"رقم_الهوية"`),
`abbreviated` (`cust_nid`, `emp_iqm`), `cryptic` (`col_04`, `fld_a2`, `f06`), `misleading` (`notes` holding phone numbers,
`ref_code` holding national IDs, `license_no` holding iqama numbers, `memo` holding IBANs), `free_text`, `json`.

### `quality_defects.json`

- `defects[]`: `kind` (`null`, `duplicate`, `invalid_checksum`, `inconsistent_format`, `mixed_date_format`,
  `stale_record`, `out_of_range`, `orphan_fk`), data-quality `dimension`, `rate_target`, `rows_total`, `count`,
  `rate_actual`, EN/AR description and every affected primary key (`[duplicate, original]` pairs for duplicates).
  Rates are a fraction of all rows of the table at injection time.
- `undeclared_foreign_keys[]`: logical relationships with no constraint, and how many orphans each has.
- `usage_restrictions[]`: why data has less value or must not be used, e.g. `retention_exceeded`,
  `marketing_not_consented`, `consent_unknown`, `incomplete_proof`, `prohibited_storage` (PCI), `minors_data`,
  `purpose_limited`, `special_category`, `excessive_collection`, `unknown_purpose`, `employee_monitoring`.

## What makes it "Saudi-realistic"

`validators.py` + `gen.py`: national ID (starts with 1) and iqama (starts with 2) with the Luhn check digit; IBAN
`SA` + 22 digits, mod-97 valid, real SAMA bank codes weighted by market share; mobiles `05XXXXXXXX` / `+9665XXXXXXXX`
(and the messy variants as defects); national address (building, street, district, city, postal code, additional
number) and short address (4 letters + 4 digits); VAT (15 digits, starts and ends with 3); CR (10 digits, city prefix);
four-part Arabic names with English transliteration and Zipf-like frequencies, Arab and Asian expatriate names;
Gregorian and Umm al-Qura Hijri dates (`hijridate`); 13 regions, 22 cities, districts and coordinates; Arabic, English,
Saudi-dialect and Arabizi free text.

## Keeping it fictional

- No real people or companies: names are random combinations of common given and family names; companies, brands,
  insurers and merchants are invented.
- E-mail addresses use RFC 2606 reserved domains only (`example.com`, `*.example`), so none can reach a real mailbox.
- Card numbers are **only** published payment-network test numbers, and only in `rawabi_retail.legacy.pos_card_log`.
  Everywhere else cards appear as tokens or last-4 digits.
- National IDs, iqamas, IBANs and mobile numbers are random but checksum-valid, so a value can coincide with a real one
  by chance. Never use them to contact or look up anyone.

## Notes for consumers

- Ground-truth labels describe what the column **contains**, whatever its name says.
- `contains` lists the types found inside free text and JSON; free text with health remarks is labelled
  `free_text_personal` raised to `sensitive` (taxonomy note on `free_text_personal`).
- Classifier numbers measured on `rawabi_retail` are in-distribution (it is a train database); report held-out results
  on `shifa_clinic` and `masar_fintech`.
- The package ships a copy of the taxonomy; `tests/test_build.py` asserts it equals `data/taxonomy/`.
