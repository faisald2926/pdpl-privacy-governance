# Data card: the assistant's tool-use training conversations (Phase 8)

**What it is.** Bilingual (English and Arabic) conversations in the assistant's own format: the product's system prompt (`assistant.chat/v4`) and tool schemas, a question, the lookups the product's router runs first for it (given to the model as its own first step, as `agent.answer` does at inference), the correct further tool calls, each tool's real output, and a final answer. They train `mizan-assistant-ft:4b-q4km` (Qwen3-4B-Instruct-2507 + QLoRA).

**How it is made** (`build_dataset.py`, deterministic, seed 20261129):

- The questions come from templates (several phrasings per kind of question and language) filled with real names from the training platform: tables, columns, kinds of data (the taxonomy's names), activities, owners, safeguards. No LLM wrote a question or an answer.
- The tool calls (the gold plan per kind of question) are chosen by code and run through the product's own tools (`run_tool`) on the training platform; the model sees exactly the compact JSON the product sends.
- The answers are built by code from those tool results only, with the product's own bilingual renderers for the right intent (`router.py`, `router_views.py`), so every name and number in an answer comes from a tool result. An answer holding a value-shaped string would be dropped (none was).
- Loss on the model's own turns only: its tool calls that the planned lookups did not already cover, and the final answer.

**Sources and licences**

| Source | What | Licence | Split |
|---|---|---|---|
| `nawras_telecom`, `manara_schools` (`data/synthetic`) | fictional company databases, scanned by Discovery (rules only) | the project's own synthetic data | train |
| `qafila_logistics` (`data/synthetic`) | fictional company database | the project's own synthetic data | dev |
| Risk scenarios `RK-001`... (`data/scenarios/risk`) | 15 hand-written processing activities (5 per company), linked to each company's columns of the scenario's data types, with realistic states (approved, submitted, returned, evidence requested, stale, draft), safeguards, owners and due dates | the project's own | as their company |
| BIRD dev schemas (`data/public`, `bird_dev`): financial, student_club, codebase_community, thrombosis_prediction, debit_card_specializing | **real public database schemas** (32 tables, 259 columns; names and types only, tables empty: no value, real or invented), loaded into a Postgres database and scanned (`public_schemas.py`) | CC BY-SA 4.0 | train |
| How Mizan works, out of scope | the help base's questions | the project's own | train |

**Never the test company.** Rawabi Retail is not registered on the training platform (both scripts refuse to run if it is); round 4's questions were frozen before this dataset was built, and the generator never reads them.

**Counts and lengths**: `data/build_report.json` (examples by split, company, language and kind of question; how many the planned lookups already answered) and the training run's `token_stats.json`. The jsonl files (about 8 MB) are not committed; they are rebuilt byte for byte from the training platform.

**Limits.** The answers are templated (the router's renderers), so the model learns their style; questions are templates, not free paraphrases; the synthetic companies share the generator's value formats and naming habits; one training platform holds all sources (a question about one company can return another company's columns, as in a multi-source catalog).
