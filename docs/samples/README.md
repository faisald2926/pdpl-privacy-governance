# Sample outputs

What the platform produces for the fictional company **Rawabi Retail** (seeded demo, scanned by the rules and the fine-tuned local classifier). Every value is synthetic; no real person, company secret or credential appears in these files. They were generated from a freshly seeded stack by `e2e/tests/samples.spec.ts` (`npm run samples` in `e2e/`), as a user would get them: API exports, the browser's print view and the pages' own image exports.

| File | Challenge | What it shows | Produced by |
|---|---|---|---|
| `catalog-export-excerpt.csv` | 1 | The data catalog as exported (UTF-8 with BOM, opens in Excel with Arabic intact): per column its type (both languages), PDPL category, special flags, NDMO level, identifier strength, domain, calibrated certainty, band, basis and review status. Excerpt: `crm.customers`, `legacy.tmp_import_2019` (cryptic `col_01`..`col_10`), `sales.returns` (misleading `ref_code`), `support.tickets`. | `GET /api/m/discovery/export.csv?source_id=...` |
| `catalog-export-excerpt.json` | 1 | The same export as JSON (`crm.customers` and `legacy.tmp_import_2019`; the file says how many of the 354 columns it keeps). No sample values are exported, masked or not. | `GET /api/m/discovery/export.json` |
| `catalog-report-rawabi-en.pdf`, `-ar.pdf` | 1 | The printable catalog report: the information asset (owner, environment, access limits), counts by PDPL category and NDMO level, then every table with its value statement and every column with its type, category, level, certainty and review status. | `/m/discovery/report?source_id=<id>` (print) |
| `data-map-rawabi.svg` | 1 | The data map as the page exports it: tables grouped by domain, declared and inferred relationships. | Data map → *Export* → *Vector drawing (SVG)* |
| `data-flow-loyalty-analytics.png` | 2 | The data-flow map of the loyalty analytics activity: subjects to retention in eight stages, the five unknown facts drawn dashed "counted as present", each with its evidence request. | Activity → *Data-flow map* → *PNG* |
| `dpia-report-app-personalisation-en.pdf`, `-ar.pdf` | 2 | A DPIA report printed from the browser: facts with their basis, risks with likelihood x severity, mitigations with owners and dates, before/after comparisons, assumptions, approval trail. | `/m/risk/assessments/<id>/report` (print) |

## What was checked before publishing

- The exports and the catalog report contain no sample values (the catalog stores only masked samples, and exports and reports leave even those out).
- Owner names in the reports are fictional personas of the demo company.
- No secret from `.env` appears in any file (the acceptance suite also searches API answers and container logs for known raw values).
