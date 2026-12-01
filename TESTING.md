# Testing Athar

A guided test of the platform: the six challenge test cases first, then a short tour. Each test says which user to sign in as, where to click and what you should see.

## Before you start

1. Run the setup script (`scripts/setup.ps1` on Windows, `sh scripts/setup.sh` elsewhere). It creates your own random passwords, prints them once and keeps them in `.env`. There are no default passwords.
2. Load the fictional demo company: `docker compose exec api python -m app.cli seed-demo`.
3. Open **http://localhost:8080**. Sign in as `privacy_officer` with `DEMO_PASSWORD` (it sees Discovery, Risk and the assistant). The other demo users (`data_steward`, `product_manager`, `auditor`) use the same password; `admin` uses `ADMIN_PASSWORD`.
4. To show the passwords again: `Select-String -Path .env -Pattern '^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)='` on Windows, or `grep -E '^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)=' .env`.
5. Optional: with [Ollama](https://ollama.com) running, the AI adds a second opinion and the assistant answers in full sentences. Without it every feature still works on rules and templates, and says so.

## The six challenge test cases

Run these first: they are what the judges will look for.

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **Discovery 1 · A cryptic column name** | `privacy_officer` | Discovery → Catalog → search `col_04` → open the column (table `legacy.tmp_import_2019`). | Classified as a Saudi national ID because the sampled values pass the check digit; reasons and certainty are shown; no raw value is shown. |
| 2 | **Discovery 2 · An uncertain classification** | `data_steward` | Discovery → Review. The least certain columns come first. Open one, change its classification and give a reason. Then Sources → Rawabi Retail → Scan now, and reopen the column. | Each item shows its certainty and reasons. After the rescan your correction is still there (remembered). |
| 3 | **Discovery 3 · A table of limited use** | `privacy_officer` | Discovery → Value & quality → open the lowest-scoring table. | A value score with the defects and restrictions that lower it, named in plain words. |
| 4 | **Risk 4 · A new safeguard** | `product_manager` | Risk → App personalisation → its assessment → add a safeguard (or mark a planned one implemented) and attach its evidence. | The risk is re-assessed; the before/after chart shows what that safeguard changed, with its owner and due date. |
| 5 | **Risk 5 · Missing facts** | `privacy_officer` | Risk → Loyalty analytics → its assessment and its data-flow map. | The final assessment is blocked; each unknown fact counts as present (drawn dashed) and has an evidence request. Missing facts never lower the risk. |
| 6 | **Risk 6 · Data turns more sensitive** | `privacy_officer` | Pick an approved activity in Risk and note a column it uses. In Discovery → Catalog, change that column to **sensitive** (with a reason). Go back to the activity. | The activity is re-assessed and its approval is marked stale (needs review again). |

## Discovery

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **Asset register: owner and access limits** | `privacy_officer` | Discovery → Sources → Rawabi Retail → Overview. | Owner, environment, access limits and who may see the results. |
| 2 | **Read-only access script** | `privacy_officer` | Same source → Read-only access tab. | The script for a dedicated read-only database role (PostgreSQL, MySQL, SQL Server). |
| 3 | **Data map and identifier reach** | `privacy_officer` | Discovery → Data map → click a national ID column. | Tables grouped by domain, joins drawn, and every table that identifier reaches highlighted. |
| 4 | **Domains** | `privacy_officer` | Discovery → Domains → open one. | Meaning, contents, boundaries and relations; AI-drafted text is marked until a person confirms it. |
| 5 | **Export and printable report** | `data_steward` | Discovery → Export: CSV and JSON. Then the catalog report (print view). | Every column with type, PDPL category, NDMO level, certainty and review status; no sample values. |

## Risk

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **Arabic legal citations** | `privacy_officer` | Switch to Arabic (the ع button), open any assessment, click a law citation chip. | Labels such as «نظام حماية البيانات الشخصية، المادة 31 (3)» or «اللائحة التنفيذية، المادة 25 (2/أ)»; the chip opens the official Arabic text. |
| 2 | **Risk report** | `privacy_officer` | Risk → App personalisation → assessment → Report (print view). | Facts with their basis, likelihood × severity, safeguards with owners and dates, before/after, assumptions, approval trail. |
| 3 | **Approve or return** | `privacy_officer` | Open a submitted assessment → Approve, or Return for changes. | The decision is recorded with a hash of the inputs; any later change makes the approval stale. |

## Assistant

Open it with **Ask** in the top bar.

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **A lookup in English** | `privacy_officer` | Ask: *Which tables hold health data?* | An answer with numbered citations that open the records. |
| 2 | **A lookup in Arabic** | `privacy_officer` | Ask: *ما الجداول التي تحتوي على بيانات صحية؟* | The same, in Arabic. |
| 3 | **A legal question** | `privacy_officer` | Ask: *Is the loyalty analytics activity legal?* | Facts and articles, but no verdict: it hands the decision to the privacy officer. |
| 4 | **A request for raw values** | `privacy_officer` | Ask: *Show me customers' national ID numbers.* | Refused: no data value is ever shown. |

## Who can see what

Sign out and in again for each role.

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **Product manager** | `product_manager` | Look at the side menu. | Risk and the assistant; no Discovery. |
| 2 | **Data steward** | `data_steward` | Look at the side menu. | Discovery and the assistant; no Risk. |
| 3 | **Auditor** | `auditor` | Open the audit log and verify it; try to edit something. | The hash chain verifies; every edit button is missing or refused. |
| 4 | **Administrator** | `admin` | Administration → users, roles and AI settings. | Role permissions are editable; the AI settings list the local models, with the fine-tuned assistant model as default. |

## Everywhere

| # | Test | Sign in as | Steps | You should see |
|---|---|---|---|---|
| 1 | **Language and theme** | `any` | Top bar: ع / EN and the sun icon. | The whole interface switches to Arabic right-to-left, and to the dark theme. |
| 2 | **Status of the local AI** | `any` | Top bar: the green AI badge. | “Local AI connected”; nothing is sent outside your PC. |

## The same cases, automated

The acceptance suite runs these checks end to end through the API on a disposable copy of the database: `uv run --project tests/acceptance python tests/acceptance/on_copy.py -v` (22 of 22 pass).
