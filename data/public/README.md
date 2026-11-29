# data/public - public column-metadata corpus

Real-world-shaped column metadata from public datasets, used to build the Discovery gold set (`data/gold/`) and, later, fine-tuning data. Only schema-level metadata and clearly synthetic text are kept; no database rows.

## Sources

Details and hashes are written to `sources.json` by `scripts/download.py`.

| id | what | licence | size kept |
|---|---|---|---|
| `bird_dev` | BIRD benchmark dev set: 75 `database_description` CSVs (11 databases: column names, descriptions, value descriptions) + `dev_tables.json`. https://bird-bench.github.io/ | CC BY-SA 4.0 | ~77 KB (the 346 MB archive is downloaded, stripped and deleted) |
| `spider` | Spider `tables.json`: 166 databases, names and types only. https://yale-lily.github.io/spider (file from github.com/taoyds/spider) | CC BY-SA 4.0 | 811 KB |
| `synthea_dictionary` | Synthea CSV exporter data dictionary (GitHub wiki), 256 columns of a fully synthetic health schema | Apache-2.0 | 27 KB |
| `gretel_pii_finance_en` | `gretelai/synthetic_pii_finance_multilingual`, English train parquet; synthetic finance documents with PII spans (a 3,000-row subset is processed) | Apache-2.0 | 24 MB |

CC BY-SA 4.0 is share-alike: derivatives that embed BIRD/Spider metadata (`processed/columns.jsonl`, the gold set) inherit that licence and need attribution.

## Outputs (`processed/`, committed)

- `columns.jsonl`: one row per column: `id, source_dataset, database, table, column, column_norm, name_expanded, data_type, description, value_examples (<=5, enumerated codes only, anything resembling an email/phone/long number dropped), language, license`. 5,557 columns from 178 databases; de-duplicated on (source, database, table, normalised column).
- `freetext_pii.jsonl`: 3,000 English snippets with character-offset PII spans. Gretel labels are mapped to taxonomy type keys (`source_label` is kept). Mappings flagged `note` are approximate (e.g. driver licence and SSN map to `national_id`; bank routing/SWIFT codes map to `company_identifier`). Sampled round-robin over 60 document types. The synthetic text contains made-up credentials in real vendor formats; `clean.py` swaps each vendor prefix for a same-length one (`AKIA`/`AIza` → `FAKE`, `ghp_` → `fke_`, `sk_live_` → `sk_fake_`, `xoxb-` → `fake-`, and the Square and SendGrid prefixes likewise), and every span labelled `api_key` starts with `FAKE`, so secret scanners stay quiet and the span offsets stay valid.

## Reproduce

```bash
cd data/public
uv sync
uv run python scripts/download.py   # raw/ is gitignored; needs network, ~350 MB transient for BIRD
uv run python scripts/clean.py      # writes processed/
```

Then the gold set: `uv run python ../gold/scripts/select_sample.py` and `python ../gold/scripts/build_gold.py` (see `data/gold/README.md`), tests with `uv run pytest ../gold/tests`.

## Real tables (Phase 8)

`real/` holds 579 real, openly licensed tables (Qatar Open Data Portal with Arabic headers,
UCI ML Repository, US open-government portals) as column metadata, value shapes and masked
samples only, labelled and split by source group, with the frozen test set
`public_real_v1_test.jsonl`. Scripts in `scripts/real/`; sources, licences and labelling in
`real/DATA_CARD.md`.

## Excluded and why

- OPP-115 / APP-350 / MAPP and other non-commercial corpora (licence).
- ALARB (real personal names in Saudi court cases), MIMIC and any credentialed health data (real patients; schema-only would still need credentialing).
- Saudi Open Data Portal (open.data.gov.sa): the API rejects automated requests ("Request Rejected" firewall page), so no Arabic column-name source was obtained. Arabic coverage must come from the synthetic generator.
- BIRD/Spider SQLite databases and any data rows (only descriptions are needed; some contain real-world derived records).
- GitTables / SOTAB samples: not downloaded in this pass (candidate follow-up for column semantic types; licence CC BY 4.0 per research notes, per-table licences to verify).
- Non-English Gretel splits: not needed for the English free-text set.
