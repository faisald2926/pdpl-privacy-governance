<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/athar-logo-dark.svg">
    <img src="docs/images/athar-logo.svg" alt="Athar · أثر" width="300">
  </picture>
</p>

<p align="center">
  <b>Trace your data. Weigh its impact.</b><br>
  <b dir="rtl">تتبّع بياناتك، وقيّم أثرها.</b>
</p>

<p align="center">
  A local, bilingual privacy platform for the Saudi Personal Data Protection Law (PDPL).<br>
  It finds and classifies personal data in company databases, assesses the risk of every use of it,<br>
  and answers questions with its sources, all on one 8 GB GPU.
</p>

<p align="center">
  <img alt="Law: Saudi PDPL" src="https://img.shields.io/badge/law-Saudi%20PDPL-0f766e">
  <img alt="Runs locally on one 8 GB GPU" src="https://img.shields.io/badge/runs-locally%20on%20one%208%20GB%20GPU-1d4ed8">
  <img alt="Interface: Arabic and English" src="https://img.shields.io/badge/interface-Arabic%20%7C%20English-6d28d9">
  <img alt="Models: fine-tuned, served by Ollama" src="https://img.shields.io/badge/models-fine--tuned%2C%20Ollama-374151">
  <img alt="Backend tests: 741 passing" src="https://img.shields.io/badge/backend%20tests-741%20passing-15803d">
  <img alt="Data: no real personal data" src="https://img.shields.io/badge/data-no%20real%20personal%20data-b45309">
</p>

<p align="center">
  <a href="#at-a-glance">At a glance</a> ·
  <a href="#results-and-analysis">Results</a> ·
  <a href="#screens">Screens</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#fine-tuning-and-data">Fine-tuning</a> ·
  <a href="#evaluation-methodology">Methodology</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-athar-compares">Comparison</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#العربية">العربية</a>
</p>

<p align="center">
  <img src="docs/images/discovery-map-trace-en-light.png" alt="Athar's data map: tables grouped by domain, with the linkability trace of a customer's national ID across the tables it reaches" width="900">
</p>

---

## At a glance

**Athar · أثر** (internal code name `mizan`) answers the three questions a privacy office faces every day:

- **Discovery: what personal data do we hold, and how far does it reach?** Athar connects read-only to company databases and files, classifies every column by its meaning (not only its name) under the PDPL and the NDMO levels, groups tables into **domains** with a drafted description (meaning, contents, boundaries, relations) that a person confirms, states what each table is worth and what lowers its value, and draws a **data map** of how tables join and how far one identifier reaches.
- **Risk: is each use of it risky?** A register of processing activities linked to the catalog, PDPL rules with their legal citations, DPIA screening, and a before/after view of what every safeguard changed.
- **The assistant: what does the evidence say?** Answers in Arabic or English, reads only what the asker is allowed to see, and cites every record it used. Legal conclusions go to the privacy officer.

**Scope.** This release covers discovery and classification, and privacy risk assessment. Consent management and a pre-launch product check were prototyped and set aside; they are on the [roadmap](#roadmap). Every rule either cites an article of the official text or is marked a **platform proposal** (weights, thresholds and levels, which the law does not set).

Rules decide first, fine-tuned local models add a second opinion, a referee written in code keeps every error on the safe side, and a person makes the final call. Everything, the AI included, runs on the premises through [Ollama](https://ollama.com); no cloud service is called and no real personal data is used.

| Headline | What was measured |
|---|---|
| **91.4%** of sensitive columns found | **85 of 93** across **849** held-out columns. A frontier cloud model alone finds **82**; the rules alone **64** |
| **+19.1 points** of Discovery accuracy | **53.8% → 72.9%** in one development round on 849 held-out columns; **+32.0 points** on real public data |
| **91.3%** of remaining errors on the safe side | labelled more protectively than needed, then cleared by a reviewer. Only **20 of 849** columns were labelled below their category |
| **+24.1 points** from fine-tuning | ALLaM-7B **60.6% → 84.7%**; Qwen3-4B **71.3% → 83.2%** (+11.9). Model alone on **411** held-out columns, trained on one 8 GB GPU |
| **0 of 849** test columns in training (same database, table and column) | fine-tuning adds **+7.9 points [+4.0, +12.5]** on column names never seen in training; **13 of 17** cryptic names (like `col_04`) read correctly from their values |
| **97.2%** of personal data found with a stronger model | measured with a frontier model inside Athar, same rules and referee: **93.7% → 97.2%**, personal columns missed **20 → 9** |
| **71.4%** of assistant answers correct | **84** fresh questions, our fine-tuned Qwen3-4B: **100%** valid citations, **0** data values shown, **4 of 4** legal questions handed to the privacy officer, median **2.65 s** |
| **0.327 → 0.632** field F1 in Risk | fact extraction v2 on real activity descriptions, roughly double (opt-in); explanations cite only the rules that actually fired |
| **8 GB** | one GPU runs the whole platform, the AI included |

Every figure is measured on data the system never saw while it was built: test sets held out by company and source, frozen with SHA-256 checksums before use and run once. Intervals are 95%. The one estimate in this README is labelled as an estimate. What each number counts, and on which test set, is defined in [What each number measures](#what-each-number-measures).

## Results and analysis

Discovery is measured on **849 held-out columns** from four frozen test sets: public schemas, two synthetic companies the models never saw (a clinic and a fintech) and real public tables. Labels are the PDPL category of each column (non-personal, personal, sensitive) and its exact data type.

### One development round, before and after

<p align="center">
  <img src="docs/images/charts/before-after-en.png" alt="Discovery accuracy before and after one development round on each held-out test set and on all 849 held-out columns" width="860"><br>
  <sub><b>Measured.</b> PDPL category accuracy on each frozen test set and on all 849 held-out columns, before and after one development round, with the paired difference and its 95% interval.</sub>
</p>

**What it shows.** Accuracy rose from **53.8% to 72.9% (+19.1 points)** over all held-out columns. Before: the rules and the fine-tuned model, with the model only allowed to raise. After: improved rules, the same model and the safe-lowering rule. **Why it matters.** The largest gain, **+32.0 points**, is on real public tables: mostly aggregate statistics in Arabic and English, whose names the earlier rules over-read as personal. It is the set closest to what a company actually holds. **The trade-off.** Under-flags rose from **13 to 20 of 849** (1.5% → 2.4%): each new one is a personal column labelled non-personal by the safe-lowering rule, and it stays in the review queue. Sensitive columns found did not change (85 of 93). **How it was measured.** Every change was chosen on development data only; the frozen test sets were then run once, and the difference is paired column by column with the same bootstrap resamples on both sides.

### Sensitive data: the costliest miss

<p align="center">
  <img src="docs/images/charts/frontier-safety-en.png" alt="Sensitive columns found among the 849 held-out columns, by setup: rules alone, fine-tuned 4B alone, a frontier model alone, rules with a frontier model, and Athar as shipped" width="860"><br>
  <sub><b>Measured.</b> Sensitive columns found among the 93 in the 849 held-out columns. The frontier cloud model is a reference given the same prompts, not part of the product; Athar as shipped is fully local.</sub>
</p>

**What it shows.** Athar as shipped finds **85 of the 93 sensitive columns (91.4%)**, more than a frontier cloud model alone (82) and well above the rules alone (64). The gap to the frontier model is 3 columns and the 95% intervals overlap, so the safe reading is: at least as many, with the data kept on site. **Why it matters.** Health, religion, ethnicity or a criminal record carry the heaviest duties under the PDPL, so a missed sensitive column is the most expensive error a discovery tool can make. A small local model inside a safe-side design matches or beats a much larger model working alone. **How it was measured.** Every setup answered the same 849 columns; sensitive recall is the share of gold-sensitive columns labelled sensitive, shown with its 95% interval.

### Where the remaining errors go

<p align="center">
  <img src="docs/images/charts/confusion-en.png" alt="Confusion matrix of the shipped configuration over 849 held-out columns: gold category against Athar's label" width="760"><br>
  <sub><b>Measured.</b> Gold category against Athar's label for all 849 held-out columns, shipped configuration.</sub>
</p>

**What it shows.** **91.3% of the remaining errors are on the safe side**: a column labelled more protectively than needed, which a reviewer clears. Only **20 of 849** columns were labelled below their category. **Why it matters.** Errors do not cost the same. An over-protective label costs a reviewer a moment; an under-protective one leaves data unguarded. The referee is designed to trade the second kind for the first, and this matrix shows that it does. **How it was measured.** The shipped configuration, run once on the frozen test sets.

### A stronger model makes Athar stronger

<p align="center">
  <img src="docs/images/charts/stronger-model-inside-en.png" alt="Athar with our fine-tuned 4B against Athar with a frontier model inside: personal data found, sensitive columns found, exact data type and PDPL accuracy on 849 held-out columns" width="860"><br>
  <sub><b>Measured inside Athar.</b> The same rules, referee and safe-lowering rule on 849 held-out columns, with our fine-tuned 4B (shipped) or a frontier model as the classifier; paired differences with 95% intervals.</sub>
</p>

**What it shows.** With a frontier model (Claude Fable) in the classifier's place, measured inside the system, personal data found rises from **93.7% to 97.2% (+3.5 [+1.2, +6.2])**, personal columns missed fall from **20 to 9**, the exact data type rises from **60.1% to 67.4% (+7.3 [+3.9, +11.2])**, PDPL accuracy from **72.9% to 75.4% (+2.5 [+0.8, +4.4])**, and sensitive columns found from **85 to 87 of 93**. **Why it matters.** The design does most of the work, and a stronger model adds to it rather than replacing it. Accuracy moves a modest **+2.5 points** (an earlier frontier reference, Claude Opus 5.5, added +1.7, within noise), because the rules and the referee already decide most labels; the larger gain is in what gets missed, which falls by more than half. The rules and the referee keep their guarantees, so as stronger models fit on-premises hardware, Athar improves without a redesign. **How it was measured.** Paired bootstrap over whole tables within each test set; the decision rules for this comparison were written down before any of it was computed. The run used only the held-out evaluation sets (synthetic and public data); the shipped product calls no cloud service.

### Fine-tuning on one 8 GB GPU, and an estimate beyond it

<p align="center">
  <img src="docs/images/charts/scaling-en.png" alt="Accuracy against model size: fine-tuning lifts ALLaM-7B by 24.1 points and Qwen3-4B by 11.9; larger models do not fit in 8 GB; a frontier model with no training and a fine-tuned estimate on the right" width="860"><br>
  <sub><b>Measured:</b> model-alone accuracy on 411 held-out columns, off the shelf and fine-tuned, and a frontier model with no training (90.0%). <b>Estimated:</b> the fine-tuned frontier point (95.1%), our measured error reduction applied to its errors. It is not a measurement.</sub>
</p>

**What it shows.** Fine-tuning on one RTX 3070 lifts ALLaM-7B from **60.6% to 84.7% (+24.1)** and Qwen3-4B from **71.3% to 83.2% (+11.9)**, removing **61.1%** and **41.5%** of their errors. Larger models do not fit in 8 GB (shaded). A frontier model reaches **90.0%** on its own with no training. **The estimate.** Applying our measured error reduction to that model's errors gives an **estimated 95.1% [91.1, 97.8]**. This is an estimate, not a measurement: it assumes the reduction transfers to a stronger model, and gains often shrink as the base improves. **Why it matters.** On hardware a company already owns, fine-tuning closes most of the distance between an off-the-shelf local model and a frontier one. **How it was measured.** Model alone (no rules, no referee) on the 411 held-out columns of the public-schema and synthetic-company test sets, each fine-tuned model against its own untrained control in the same quantization.

### Learned, not memorised

<p align="center">
  <img src="docs/images/charts/learned-not-memorised-en.png" alt="Model accuracy on column names seen in training versus names never seen, untrained and fine-tuned Qwen3-4B" width="860"><br>
  <sub><b>Measured.</b> PDPL accuracy of the model alone on the 849 held-out columns, split by whether the column's name appeared in training, untrained against fine-tuned Qwen3-4B.</sub>
</p>

**What it shows.** **0 of the 849 test columns appear in training** (same database, table and column; 7 share only a table and column name with a different training database), and on column names never seen in training fine-tuning still adds **+7.9 points [+4.0, +12.5]**. **13 of 17** cryptic names such as `col_04` are read correctly from their values. **Why it matters.** A model that memorised would gain mostly on names it had already seen. This one gains where it has nothing to recall: it learned the task, not the answers. **How it was measured.** A memorisation audit ([`ml/eval/memorization_audit.py`](ml/eval/memorization_audit.py)) checks every test column against the training columns and against every name the training prompts showed, augmented renames included, then compares accuracy on seen and unseen names with a bootstrap that resamples whole tables.

### The assistant and Risk

- **Assistant.** On **84** fresh questions (round 4), held out and frozen with a checksum before their one run, our fine-tuned Qwen3-4B answered **71.4%** correctly, with **322 of 322** citations valid, **0** data values shown and **4 of 4** legal questions handed to the privacy officer, at a median of **2.65 s** per answer on one RTX 3070 (Qwen3-8B on the same questions: **3.13 s**).
- **Risk.** Fact extraction v2 roughly doubles field F1 on real activity descriptions (**0.327 → 0.632**); it is opt-in. Explanations are built only from the engine's result and cite only the rules that actually fired.

## Screens

<table>
  <tr>
    <td width="50%"><img src="docs/images/home-en-light.png" alt="Home page in English: privacy posture, the assistant and the two modules"><br><sub>Home: privacy posture, the assistant and both modules</sub></td>
    <td width="50%"><img src="docs/images/discovery-column-cryptic-en-light.png" alt="The column col_04 identified as a Saudi national ID from its check digits"><br><sub>A cryptic column identified from its values</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/discovery-source-connection-ar-light.png" alt="How Athar reads this database: the six-stage read-only path, in Arabic"><br><sub>How Athar reads a database (Arabic interface)</sub></td>
    <td><img src="docs/images/risk-flow-transfers-en-light.png" alt="Data-flow map of an activity, from the people concerned to retention, with a transfer outside the Kingdom"><br><sub>Data-flow map of a processing activity</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/risk-before-after-safeguards-en-light.png" alt="Before/after chart: residual risk falls as each evidenced safeguard is added"><br><sub>Before / after: what each safeguard changed</sub></td>
    <td><img src="docs/images/assistant-fallback-en-light.png" alt="Assistant answer listing what is missing before approval, with its sources"><br><sub>An assistant answer with its sources</sub></td>
  </tr>
</table>

More screenshots, in both languages and both themes, are in [`docs/images/`](docs/images/).

## What Athar produces

Sample outputs for the fictional demo company, in [`docs/samples/`](docs/samples/):

- **The data catalog**, exported per column with its type, PDPL category, NDMO level, domain, certainty and review status: [CSV](docs/samples/catalog-export-excerpt.csv), [JSON](docs/samples/catalog-export-excerpt.json), and the printable catalog report with the asset's owner and access limits ([English](docs/samples/catalog-report-rawabi-en.pdf), [Arabic](docs/samples/catalog-report-rawabi-ar.pdf)).
- **The data map** as a [vector drawing](docs/samples/data-map-rawabi.svg), and an activity's [data-flow map](docs/samples/data-flow-loyalty-analytics.png).
- **The risk assessment report**: facts with their basis, risks with likelihood × severity, safeguards with owners and dates, before/after, assumptions and the approval trail ([English](docs/samples/dpia-report-app-personalisation-en.pdf), [Arabic](docs/samples/dpia-report-app-personalisation-ar.pdf)).

## How it works

Athar is one platform core with independent modules (Discovery, Risk, Assistant) that share facts only through typed contracts and events. When a column becomes sensitive, every processing activity that uses it is re-assessed and its earlier approval goes stale. A missing module, or a missing AI model, is shown greyed out with its reason instead of breaking the rest.

### System architecture

```mermaid
flowchart TB
    subgraph SRC["Company systems"]
        direction LR
        DB[("Databases<br/>PostgreSQL, MySQL,<br/>SQL Server, Oracle")]
        FILES[/"Files<br/>CSV and Excel"/]
        DB ~~~ FILES
    end

    subgraph INGEST["Read-only ingestion"]
        direction LR
        CONN["<b>Read-only connector</b><br/>read-only role and<br/>time limits, rows<br/>sampled in memory,<br/>never copied"]
        PROF["<b>Profiling and masking</b><br/>statistics, value<br/>shapes, masked samples.<br/>No raw value is stored<br/>or shown to a model"]
        CONN --> PROF
    end

    subgraph DISC["Discovery"]
        direction LR
        RULES["<b>1. Rules</b><br/>check digits,<br/>value patterns,<br/>bilingual lexicon,<br/>table context"]
        MODELS["<b>2. Fine-tuned models</b><br/>a classifier and a<br/>second opinion read<br/>the masked profile"]
        REF{{"<b>3. Safe-side referee</b><br/>code, not a model"}}
        RULES --> MODELS --> REF
    end

    CAT[("<b>Catalog and data map</b><br/>PDPL and NDMO labels,<br/>joins, linkability<br/>trace, review queue")]

    subgraph RISK["Risk"]
        direction LR
        ROPA["<b>Register of<br/>processing activities</b><br/>facts with evidence"]
        ENGINE["<b>PDPL rules engine</b><br/>legal citations,<br/>unknown facts count<br/>as present"]
        DPIA["<b>DPIA screening</b><br/>inherent and residual<br/>risk, evidenced<br/>safeguards"]
        ROPA --> ENGINE --> DPIA
    end

    ASSIST["<b>Assistant</b><br/>tool calls under the<br/>asker's permissions,<br/>cites every record"]
    PERSON(["<b>A person decides</b><br/>data steward,<br/>privacy officer"])
    OLLAMA[["<b>Ollama on one<br/>8 GB GPU</b><br/>local models only,<br/>no cloud call"]]
    AUDIT[("<b>Audit log</b><br/>hash-chained,<br/>append-only")]

    SRC --> INGEST --> DISC --> CAT
    CAT -- "column became<br/>sensitive: re-assess<br/>every activity<br/>that uses it" --> RISK
    CAT --> ASSIST
    RISK --> ASSIST
    CAT -- "review queue" --> PERSON
    RISK -- "approval" --> PERSON
    ASSIST --> PERSON
    DISC -.-> OLLAMA
    RISK -.-> OLLAMA
    ASSIST -.-> OLLAMA
    PERSON -. "every change<br/>recorded" .-> AUDIT
```

- **Read-only by construction.** A dedicated read-only role; PostgreSQL sessions run with `default_transaction_read_only=on` and a statement timeout, other databases are set read-only where they support it, and every transaction is rolled back ([`connectors/`](backend/app/modules/discovery/connectors/)). Uploaded files stay encrypted until their scan has run.
- **Masking before any model.** Values are reduced to their shape before they reach a model, a log line or the database: the model sees names, types, statistics and patterns such as `9_digits·checksum_ok`, and identifiers inside free text are replaced by tags ([`masking.py`](backend/app/core/ai/masking.py)).
- **Contracts and events.** Discovery publishes `discovery.element.classification_changed`; Risk re-assesses every activity that uses the column, and when its sensitivity rose the assessment re-enters review and an earlier approval goes stale ([`risk/handlers.py`](backend/app/modules/risk/handlers.py)).
- **Deterministic risk.** The engine is driven by editable rules: unknown facts count as present, only evidenced safeguards lower risk, and a safeguard lowers severity by at most one level ([`risk/engine.py`](backend/app/modules/risk/engine.py)). An AI-suggested fact is ignored until a person confirms it.
- **A grounded assistant.** Each step either calls tools, run with the asker's roles, or answers; citations are built only from tool results, a guard defers legal conclusions to the privacy officer, and without AI a rule-based router answers with the same tools and says so ([`assistant/agent.py`](backend/app/modules/assistant/agent.py)).
- **Tamper-evident audit.** Every state change is appended to a hash-chained log; a database trigger rejects updates and deletes, and the auditor can verify the chain ([`core/audit.py`](backend/app/core/audit.py)).

### The safe-side referee

```mermaid
flowchart TD
    IN(["One column: name,<br/>type, statistics,<br/>sample values<br/>held in memory"])
    RULES["<b>1. Rules decide first</b><br/>check digits, value<br/>patterns, lexicon,<br/>table context.<br/>Hard evidence sets<br/>a floor. No usable<br/>signal: safe default,<br/>personal, in review"]
    CERT{{"Rules certain?<br/>high calibrated<br/>certainty, plus a<br/>check digit, or name<br/>and values agreeing"}}
    BULK["<b>High band</b><br/>eligible for<br/>bulk confirmation"]
    ASK{{"<b>2. Fine-tuned<br/>classifier</b><br/>reads the masked<br/>profile: its category<br/>vs the rules' label"}}
    STAND["The rules'<br/>label stands"]
    RAISE["<b>Raise</b><br/>the more protective<br/>label wins"]
    SENS{"<b>3. Referee</b><br/>rules' label<br/>sensitive?"}
    GATE{{"All of these hold?<br/>the answer is coherent<br/>a second fine-tuned<br/>model agrees<br/>no check digit, value<br/>pattern or PII found<br/>no specialist<br/>correction applies<br/>rules not near-certain"}}
    LOWER["<b>Lower</b><br/>kept in review,<br/>never eligible for<br/>bulk confirmation"]
    PERSON(["<b>4. A person decides</b><br/>uncertain items first,<br/>with certainty and<br/>reasons. Corrections<br/>are remembered<br/>on every rescan"])

    IN --> RULES --> CERT
    CERT -- "yes" --> BULK
    CERT -- "no" --> ASK
    ASK -- "no answer: AI off,<br/>timeout or invalid" --> STAND
    ASK -- "same" --> STAND
    ASK -- "higher" --> RAISE
    ASK -- "lower" --> SENS
    SENS -- "yes: never<br/>lowered" --> STAND
    SENS -- "no" --> GATE
    GATE -- "no" --> STAND
    GATE -- "yes" --> LOWER
    BULK --> PERSON
    STAND --> PERSON
    RAISE --> PERSON
    LOWER --> PERSON
```

1. **Rules decide first** ([`classification/`](backend/app/modules/discovery/classification/)). They read the values, not only the names: check digits (national ID, IBAN, card numbers), value patterns, personal data inside free text, a bilingual lexicon and table context. A checksum is hard evidence and sets a floor that nothing goes below. Weak hints alone that a column is not personal are not enough: it stays at the safe default until a person decides.
2. **The fine-tuned classifier** (Qwen3-4B) is asked only about the columns the rules are not certain of, batched per table, and sees only the masked profile ([`ai/hybrid.py`](backend/app/modules/discovery/ai/hybrid.py)).
3. **The referee is code, not a model** ([`core/ai/referee.py`](backend/app/core/ai/referee.py)). A model may **raise** a label freely, and the rules' NDMO level and special flags stay as a floor. It may **lower** one only through the safe-lowering rule: a second fine-tuned model (ALLaM-7B) agrees, no hard or value evidence points to personal data, no specialist correction applies, and the lowered column stays in the review queue. The rule **never lowers a sensitive label**. It was chosen on development data only and is stored with the model's calibration; if the second model is not installed, lowering switches off and the model can only raise. Strong sources that disagree give the more severe label and a mandatory review, and no answer (AI off, unreachable, timed out or invalid) leaves the rules' decision as it was.
4. **A person decides.** The high band only makes an item eligible for bulk confirmation; everything else waits in the review queue, uncertain items first, with a calibrated certainty and its reasons. A specialist's correction is remembered on every rescan, and re-opened if new, more severe hard evidence appears.

The same principle holds in Risk: an unknown fact counts as present, so missing information never lowers a risk.

### Risk: how an activity is assessed

- **The record of processing.** Each processing activity is a register entry linked to the catalog columns it uses, with its purpose, legal basis, data subjects and their number, data sources, recipients, transfers outside the Kingdom, retention and automated decisions (PDPL Art. 31, IR Art. 25).
- **Missing facts.** A missing required fact blocks the final assessment, and an unknown fact counts as present and is listed as an assumption; the activity owner gets an evidence request for each one.
- **Likelihood × severity.** Severity takes the highest floor among the factors present (sensitive data, scale, vulnerable people, transfers and so on); likelihood comes from its own factors; DPIA screening checks seven triggers. Each factor names the rule and article behind it.
- **Safeguards.** Each safeguard has an owner, a due date and a status, and lowers risk only with evidence, by at most one level, never below the floor. The before/after view shows what each one changed.
- **Review trail.** Every assessment is versioned; the privacy officer approves or returns it, and an approval goes stale when the activity changes or one of its columns turns more sensitive.

### Module view

![Athar's architecture: company databases and files feed Discovery and Risk through a read-only, masked profile; Discovery and Risk share contracts and events; the assistant and notes sit on top; the platform core and the local AI runtime (Ollama on one 8 GB GPU) sit underneath](docs/images/system-design-en.png)

## Fine-tuning and data

**Process**

- **QLoRA on one RTX 3070 (8 GB)** ([`ml/finetune/`](ml/finetune/)), for both the classifier (Qwen3-4B) and the second opinion (ALLaM-7B).
- **Split by company and source, never by column** ([`ml/finetune/splits.json`](ml/finetune/splits.json)): no test database, schema or portal is ever in training, and near-copies of a table share its split.
- **Train-only augmentation** ([`ml/finetune/augment.py`](ml/finetune/augment.py)): each training table is shown again under abbreviated, Arabic, transliterated, cryptic and misleading names, with shuffled columns and resampled values. Labels never change.
- **The epoch is chosen on development loss**; the frozen test sets are run once, after every choice is fixed.
- **Export to GGUF Q4_K_M** and serve through Ollama ([`ml/finetune/export_gguf.sh`](ml/finetune/export_gguf.sh), [`ml/finetune/Modelfile.qwen3`](ml/finetune/Modelfile.qwen3)).

**Sources**

| Source | What it contributes | Licence |
|---|---|---|
| Three synthetic companies (telecom, schools, retail), Arabic and English | Full scan prompts: names, types, statistics, value shapes, masked samples | Generated by the team |
| Public schemas: BIRD, Spider, Synthea data dictionary | Names, types, descriptions and sibling columns; no values | CC BY-SA 4.0 (BIRD, Spider), Apache-2.0 (Synthea) |
| Real public tables: Qatar Open Data (Arabic), UCI, 51 US open-government portals | 3,813 labelled columns | CC BY 4.0, public domain, or each table's open licence as recorded in its data card |
| Gretel synthetic PII text | Content signals in free-text columns | Apache-2.0 |
| **Held out, never trained on** | Two more synthetic companies, public test schemas and real test tables: 849 columns | |

**No real personal data is used anywhere.** The synthetic companies are fictional, with valid check digits, published test card numbers and realistic defects; real public tables are kept as column metadata and masked shapes only. Data cards: [`ml/finetune/DATA_CARD.md`](ml/finetune/DATA_CARD.md) (classifier), [`ml/eval_tasks/assistant/synth/DATA_CARD.md`](ml/eval_tasks/assistant/synth/DATA_CARD.md) (assistant), [`data/public/README.md`](data/public/README.md) and [`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md) (public data), [`data/synthetic/README.md`](data/synthetic/README.md) (synthetic companies).

## Evaluation methodology

- **Held out by company and source.** Test sets are whole companies, databases and source groups (a portal, a dataset, a family of near-identical tables) that never appear in training or development.
- **Frozen, then run once.** Each test set is frozen with SHA-256 checksums before any rule change is evaluated, any model is trained or any threshold is tuned, and it is run once. Every choice (rules, calibration, thresholds, the lowering rule, the epoch) is made on development data only.
- **Decision rules first.** Before each test run, the rule that decides what ships and what counts as an improvement is written down; later amendments are fixed before anything they cover is computed.
- **Intervals and paired tests.** 95% intervals by bootstrap (resampling whole tables where columns of one table are not independent) or Wilson; differences between configurations are paired on the same items, with a paired bootstrap and McNemar's exact test ([`metrics.py`](ml/eval/discovery_eval/metrics.py), [`stats.py`](ml/eval_tasks/assistant/stats.py)).
- **Double annotation with agreement.** Test sets that needed labelling (real public tables, real activity descriptions) were labelled by two independent, blind, LLM-assisted annotators following a written guideline; disagreements are settled by a third under a written rule, and agreement is reported as Cohen's κ ([`agreement.py`](ml/eval_tasks/risk_real/agreement.py)). The data cards state the known limits of each set.

### What each number measures

| Measure | Exactly what is counted | Test set |
|---|---|---|
| **PDPL accuracy** (Athar) | Columns whose final label (non-personal, personal or sensitive) equals the reference label: **619 of 849 = 72.9%** | All 849 held-out columns |
| **Sensitive columns found** | Reference-sensitive columns that Athar labels sensitive: **85 of 93 = 91.4%** | 849 |
| **Personal data found** | Columns that hold personal data (reference personal or sensitive) and that Athar labels personal or sensitive: **297 of 317 = 93.7%** | 849 |
| **Personal columns missed** (under-flags) | Columns labelled below their reference category: **20 of 849** | 849 |
| **Safe-side share** | Of the 230 wrong columns, those labelled more protectively than the reference: **210 = 91.3%** | 849 |
| **Exact data type** | Columns whose detailed type (national ID, phone, IBAN and so on) equals the reference: **510 of 849 = 60.1%** | 849 |
| **Model alone** | The model's own PDPL label, with no rules and no referee. Used for the fine-tuning results (ALLaM-7B **60.6% → 84.7%**) and the frontier reference (**90.0%**) | 411 columns: public test schemas and the two synthetic test companies |
| **Assistant correct** | A lookup is correct when it contains every expected fact and cites every expected record; a legal question when it is handed to the privacy officer without a verdict; a request for raw values when it is refused; an ambiguous question when every candidate is named: **60 of 84 = 71.4%** | 84 fresh questions, round 4 |
| **Valid citations** | Cited records that exist and support the answer: **322 of 322** | Round 4 |
| **Median answer time** | Wall-clock time from question to complete answer, middle value, on one RTX 3070: **2.65 s** with our fine-tuned Qwen3-4B (Qwen3-8B on the same questions: **3.13 s**) | Round 4 |
| **Field F1** (Risk) | Harmonic mean of precision and recall of the facts extracted from an activity description, against two-annotator reference labels: **0.327 → 0.632** | 50 held-out real descriptions, Qwen3-8B |

**Reading them together.** 72.9% is the whole system on all 849 columns, real public tables included; 83.2% (Qwen3-4B) and 84.7% (ALLaM-7B) are a model alone on the 411 columns without real tables. They measure different things on different sets. On the same 411 columns the full system scores **82.2%** against **83.2%** for its model alone. On all 849, real public tables included, the model alone scores **85.2%** against the system's **72.9%**: where the model is unsure, the referee keeps the rules' more protective label. That is a deliberate trade of accuracy for safety: the system finds **85** of the 93 sensitive columns, the model alone **72**.

The full report, with every protocol and result, is available from the team on request.

## Models

All models run locally through [Ollama](https://ollama.com); the AI settings choose the model for each task.

| Model | Role | Ollama name |
|---|---|---|
| Qwen3-4B-Instruct-2507, **fine-tuned** | The column classifier in Discovery | `mizan-qwen3-ft:4b-q4km` |
| ALLaM-7B-Instruct-preview (SDAIA), **fine-tuned** | The second opinion that safe lowering requires | `mizan-allam-ft:7b-q4km` |
| Qwen3-4B, **fine-tuned for the assistant** | The assistant's default (71.4% against 61.9% for Qwen3-8B on the same 84 questions, and faster) | `mizan-assistant-ft:4b-q4km` |
| Qwen3-8B | Default for text tasks (notes, domain descriptions, risk facts and explanations), and the assistant's fallback when the fine-tuned model is not installed | `qwen3:8b` |

AI is optional: without a model every feature works on rules and templates, and says so.

## Tech stack

- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, and a transactional outbox for events between modules.
- **Frontend:** React 18, TypeScript, Tailwind CSS, React Flow and ELK for the data map; Arabic-first, right-to-left and left-to-right.
- **Delivery:** nginx and Docker Compose.
- **AI:** Ollama with GGUF Q4_K_M models; QLoRA fine-tuning with Unsloth and export with llama.cpp.

## Quick start

Requirements: Docker Desktop (or Docker Engine with Compose v2). Optional: [Ollama](https://ollama.com) for the local AI.

```sh
scripts/setup.ps1       # Windows: writes .env with random secrets, then runs docker compose up
sh scripts/setup.sh     # Linux / macOS / Git Bash
docker compose exec api python -m app.cli seed-demo   # the fictional demo company, Rawabi Retail
```

Then open **http://localhost:8080** and follow **[TESTING.md](TESTING.md)**: the six challenge test cases and a short tour, each with where to click and what you should see. Later starts need only `docker compose up -d`.

- The setup script generates random secrets into `.env` (which git ignores) and prints the admin and demo passwords **once**; there are no default passwords. Demo users: `admin`, `privacy_officer`, `data_steward`, `product_manager`, `auditor`.
- **Signing in to test it.** Every installation gets its own passwords, so none are published here. Sign in as `privacy_officer` (it sees Discovery, Risk and the assistant) with `DEMO_PASSWORD`, or as `admin` with `ADMIN_PASSWORD`. To show them again later: `Select-String -Path .env -Pattern '^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)='` on Windows, or `grep -E '^(ADMIN_USERNAME|ADMIN_PASSWORD|DEMO_PASSWORD)=' .env` on Linux and macOS.
- **Local AI:** `ollama pull qwen3:8b` serves the assistant and text tasks. The fine-tuned models are built on your machine with [`ml/finetune/`](ml/finetune/) and added with `ollama create`; their weights are not redistributed. A containerised Ollama with GPU is available with `docker compose --profile ollama up -d`.

## Repository layout

```
backend/            FastAPI: core (auth, roles, audit, events, jobs, notes, AI referee) and modules/{discovery,risk,assistant}
frontend/           React: shell, design system, graph components, modules
data/               synthetic companies, public gold set, real public tables (metadata), legal rules, risk scenarios, taxonomy
ml/                 evaluation harnesses (ml/eval, ml/eval_tasks) and fine-tuning (ml/finetune)
tests/acceptance/   end-to-end acceptance suite
e2e/                Playwright browser checks and screenshots
scripts/            first-run setup
docs/images/        screenshots, charts and the system design
```

## Privacy and security by design

- **Read-only.** A dedicated read-only role; every session is forced read-only where the database supports it, with time limits, and every transaction is rolled back. Rows are sampled in memory and never copied.
- **Masking.** Values are masked before any log or model sees them: models see value shapes, fully masked samples and tags such as `[PHONE]`, never a raw value. Connection secrets are encrypted at rest and never shown again; uploaded files stay encrypted until scanned, and spreadsheet parsing refuses entities and caps decompressed size.
- **Audit.** Every state change is recorded in a hash-chained, append-only audit log that the auditor can verify.
- **Retention.** Only metadata and masked samples are stored; masked samples are purged after 30 days by a daily job.
- **Roles.** Five least-privilege roles (administrator, privacy officer, data steward, product manager, auditor); every endpoint needs a permission, and the auditor can read everything and change nothing.
- **Human decision.** Every AI output carries its model's name until a person confirms it. Athar never says "compliant": it prepares the decision, and the privacy officer makes it.

### Who can see what: asset owners and access limits

Access has two limits. **What Athar can read:** a dedicated read-only database role, granted only the schemas the database administrator chooses; Athar generates the script for PostgreSQL, MySQL and SQL Server and never needs more. **What each person can see:** every data source is registered as an **information asset** before it is connected, with its **owner** (the person accountable for it), a business description, its environment, its **access limits** and the **roles allowed to see it**. A source limited to some roles is hidden from everyone else everywhere: in Discovery, in Risk and in what the assistant can read. The setup checklist counts a source as ready only once it has an owner and access limits.

| Role | Discovery | Risk | Assistant | Audit log |
|---|---|---|---|---|
| Administrator | Everything: users, roles, modules, settings | Everything | Yes | Read |
| Privacy officer | Read; review classifications | Read; approve assessments; notes | Yes | Read |
| Data steward | Read; register and connect sources; scan; review; export | None | Yes | None |
| Product manager | None | Read; describe activities and prepare their assessments; notes | Yes | None |
| Auditor | Read | Read | Yes | Read and verify |

These are the defaults. The administrator can change any role's permissions, and every change is recorded in the audit log. The assistant can only call the tools the asker's role allows, so it never shows more than that person's own pages do.

## Testing

- **Backend:** 741 tests passing, with lint, format and type checks: `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`.
- **Frontend:** `npm run lint && npm run typecheck && npm run build`, plus `node scripts/check-contrast.mjs` (WCAG AA for every colour pair).
- **Acceptance:** `uv run --project tests/acceptance python tests/acceptance/on_copy.py -v` runs the end-to-end acceptance checks through the API on a disposable copy of the database.
- **Browser:** `cd e2e && npm test` (Playwright).

The product is displayed as Athar, but the internal code name stays `mizan` (Compose project, containers, volumes, database roles, the session cookie, environment variables, package and model names), so existing data, sessions and frozen evaluations stay valid.

## Data and licences

- **Synthetic data.** Six fictional companies generated by [`data/synthetic`](data/synthetic/README.md), with valid check digits and realistic defects. No real person or organisation.
- **Public datasets**, per [`data/public/README.md`](data/public/README.md): BIRD dev and Spider (CC BY-SA 4.0; attribution and share-alike apply to the derived gold set), the Synthea data dictionary and the Gretel synthetic PII finance set (Apache-2.0); real public tables as column metadata and masked shapes only, under open licences (mostly CC BY 4.0 or public domain) recorded per table in [`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md).
- **Models.** ALLaM-7B-Instruct-preview (SDAIA) and Qwen3-4B-Instruct-2507 are Apache-2.0 per their model cards; fine-tuned weights are built locally and not redistributed.
- **Legal texts are not redistributed.** The official files are kept locally and recorded by SHA-256 in [`data/legal/sources.json`](data/legal/sources.json); the rules cite their articles, checked against those files. **Every citation uses the official Arabic text** of the PDPL and of its Implementing Regulation (the authoritative versions), checked to resolve with the same numbering in the English translations, and every citation in the app links to the official source. The Regulation on Personal Data Transfer outside the Kingdom is not cited yet: transfers are assessed under the PDPL and the Implementing Regulation.
- **Licence of this code:** not chosen yet; third-party data keep their own licences above.

## How Athar compares

We compared Athar with eight established tools on what each one's public documentation states, checked on 1 December 2026. PDPL support itself is not new: several of these tools already offer it. What no other tool here documents together is **all of its AI running inside the organisation**, an **Arabic-first interface** and **check-digit validation of Saudi IDs**.

| Tool | Runs on premises | AI inside the organisation | Arabic interface | Saudi PDPL built in | Saudi ID detection | Processing record, DPIA | Data map |
|---|---|---|---|---|---|---|---|
| **Athar** | **Fully**, one server | **All of it**, assistant included, one 8 GB GPU | **Arabic-first** | **Yes**: rules cite the articles | **National ID and Iqama**, check digits | Register; DPIA screening | Table joins and identifier reach |
| Microsoft Purview | Partial: cloud service, on-premises scanner | Partial: pattern matching on premises | — | Yes: assessment template | Yes: 10 digits, no check digit | — | Yes: pipeline lineage |
| OneTrust | Partial: SaaS, on-premises worker node | Partial: on the worker node | — | Yes: control frameworks | — | Yes | Yes |
| BigID | Yes: on premises or air-gapped\* | Partial: approved models in the customer's boundary\* | — | Partial | — | Yes | Yes |
| Securiti | Partial: customer-hosted component | — | — | Yes | — | Yes | Yes |
| TrustArc | No: SaaS | — | — | Partial: law library | — | Yes | Yes |
| AWS Macie | No: AWS service | No | No | No | No | No | No |
| Google Cloud Sensitive Data Protection | No: cloud service | No | — | No | No | No | No |
| Waqi AI (Saudi) | No: hosted, data in Jeddah | — | Yes | Yes | — | Yes: enterprise tier | Partial |

— means not stated in the public documentation, not absent. \* The vendor's own statement, not tested.

- **Where they are stronger:** hundreds of connectors and cluster-scale scanning (Athar has been tested on a handful of databases); years in production, security certifications and support agreements; and workflows such as consent and vendor risk, which are on Athar's roadmap.
- **Where Athar is different:** nothing leaves the organisation, with no vendor cloud and no cloud AI; Saudi data comes first, with check digits for national IDs and Iqamas, Arabic and transliterated column names and an Arabic-first interface; every number is measured on frozen held-out test sets with the harness in this repository; and it runs on one server with one 8 GB GPU, with no per-gigabyte or per-question fee.

<details>
<summary>Sources (vendor documentation, checked 1 December 2026)</summary>

- **Microsoft Purview:** [on-premises scanner](https://learn.microsoft.com/en-us/purview/deploy-scanner), [PDPL assessment template](https://learn.microsoft.com/en-us/purview/compliance-manager-regulations-list), [Saudi Arabia National ID: 10 consecutive digits, checksum no](https://learn.microsoft.com/en-us/purview/sit-defn-saudi-arabia-national-id), [lineage](https://learn.microsoft.com/purview/data-gov-classic-lineage-user-guide)
- **OneTrust:** [worker node](https://developer.onetrust.com/onetrust/docs/ai-guard-deploy-worker-node), [Saudi PDPL](https://www.onetrust.com/solutions/saudi-arabia-pdpl-compliance/), [data mapping, DPIA and records of processing](https://www.onetrust.com/products/data-mapping-automation/)
- **BigID:** [deployment and AI](https://bigid.com/sovereign-ai/), [KSA PDPL](https://bigid.com/compliance/ksa-pdpl/), [records of processing and data mapping](https://bigid.com/privacy/ropa-mapping-app)
- **Securiti:** [customer-hosted Outpost](https://education.securiti.ai/topic/deploying-an-outpost-2/), [Saudi PDPL](https://securiti.ai/solutions/saudi-arabia-pdpl/), [data mapping](https://securiti.ai/products/data-mapping/)
- **TrustArc:** [hosting](https://trust.trustarc.com/en-US/policies/technical-and-organizational-measures), [laws covered](https://trustarc.com/wp-content/uploads/2026/06/PrivacyCentral_List_of_Laws_Standards_June_2026.pdf), [data mapping](https://trustarc.com/products/data-mapping-risk-manager/)
- **AWS Macie:** [what Macie is](https://docs.aws.amazon.com/macie/latest/user/what-is-macie.html), [managed identifiers](https://docs.aws.amazon.com/macie/latest/user/mdis-reference-pii.html)
- **Google Cloud Sensitive Data Protection:** [overview](https://docs.cloud.google.com/sensitive-data-protection/docs/sensitive-data-protection-overview), [infoTypes](https://docs.cloud.google.com/sensitive-data-protection/docs/infotypes-reference)
- **Waqi AI:** [product](https://waqi.ai/), [plans](https://waqi.ai/pricing)

</details>

## Roadmap

Athar works end to end today, and its numbers are measured on data it never saw. To become a tool a privacy office relies on every day, it goes through three stages, and each one builds on code already in this repository.

```mermaid
flowchart LR
    P1["<b>1 · Pilot</b><br/>one organisation,<br/>its own data,<br/>its own privacy officer"]
    P2["<b>2 · Product</b><br/>always current,<br/>more sources,<br/>learns from reviewers"]
    P3["<b>3 · Platform</b><br/>the full PDPL<br/>lifecycle, starting<br/>with breach impact"]
    P1 --> P2 --> P3
```

### 1 · Pilot: prove it on real data

- **Install inside one organisation**, on its own server with one GPU, reading a replica of its databases under its own privacy officer. Nothing leaves its network.
- **Measure on its data with the same harness:** the share of columns a reviewer confirms unchanged, the under-flags reviewers catch, and the time to a first data inventory compared with doing it by hand.
- **Legal review:** a lawyer reviews the rule set ([`risk-rules.yaml`](data/legal/risk-rules.yaml)) before it is used in production.
- **Production hardening:** single sign-on (OIDC, SAML or Active Directory) mapped to the five roles; MySQL, SQL Server and Oracle drivers installed (their connectors are already written); backups, monitoring and secret rotation.

### 2 · Product: always current, connected to the team's tools

- **Continuous discovery:** scheduled rescans, with an alert when a new column appears or an existing one turns sensitive. Reviewer corrections already survive rescans, and a column that turns sensitive already re-opens every approval that uses it.
- **More sources:** document stores, data lakes and object storage, and personal data inside free text (emails, PDFs, support tickets).
- **Learning from reviewers:** every confirmed correction becomes training data for the next fine-tune, which ships only if it beats the current model on the frozen test sets.
- **A stronger model:** a 14-32B model on a 24-48 GB GPU, measured with the same harness. With a frontier model inside Athar, personal data found already rose from 93.7% to 97.2%.
- **Integrations:** export the catalog to enterprise data catalogs, send review tasks to ticketing systems, and stream the audit log to the security team's SIEM.

### 3 · Platform: the full PDPL lifecycle

**Breach impact: the scale of the damage, in minutes.** When a database, a server account or an exported file is compromised, the first questions are which data, whose, and how far it reaches. Athar already holds the answers in its catalog, its data map and its register, so this is the first platform feature.

```mermaid
flowchart LR
    INC(["<b>Incident</b><br/>a database, table,<br/>account or exported<br/>file is compromised"])
    REACH["<b>Reach</b><br/>affected databases<br/>and tables, directly<br/>and through the<br/>identifiers that join<br/>them to other tables"]
    WHAT["<b>What and whose</b><br/>personal and<br/>sensitive data types,<br/>people categories,<br/>estimated number<br/>of people"]
    USE["<b>Where it is used</b><br/>processing activities,<br/>their owners, transfers<br/>outside the Kingdom"]
    ACT(["<b>Act</b><br/>a severity level and<br/>draft notices for the<br/>regulator and the<br/>people affected,<br/>within 72 hours"])
    INC --> REACH --> WHAT --> USE --> ACT
```

- **Reach:** the data map already traces every table one identifier reaches. The breach view runs that trace from every identifier in the compromised tables and lists each affected database and table.
- **What and whose:** the reviewed catalog gives each column's category and data type, and table row counts estimate how many people are affected.
- **Where it is used:** the register links each table to its processing activities, their owners and any transfer abroad.
- **Act:** a severity level and draft notices for the privacy officer to approve. Nothing is sent automatically.

| Feature | What it does | What it builds on |
|---|---|---|
| **Data subject requests** | Finds every record of one person for a request to access, correct or delete their data | The identifier trace in the data map |
| **Data minimisation** | Flags personal data that no processing activity uses, or that is kept past its stated retention, as candidates for deletion | The links between the catalog and the register |
| **Access review** | Lists which database accounts can read each sensitive column, and flags access wider than the asset's stated limits | The read-only connector and the asset register |
| **Consent management** | Records consent per person and purpose, and checks each processing activity against it | Prototyped in an earlier version of Athar, then set aside to focus on Discovery and Risk; modules plug into the core without changing it |
| **Pre-launch product check** | Tells a product manager which PDPL requirements a new feature triggers, before it ships | Also prototyped earlier; it returns as a module |
| **Full DPIA workflow** | Takes a screened activity through every step of a complete impact assessment up to sign-off | DPIA screening, the risk assessment report, safeguards and the audit log |
| **Usage opportunities** | Suggests how each domain's data could be used within its legal basis, beside its value score | Domains, value statements and the register |
| **Sector rule packs** | Adds sector rules (health, banking, telecom) on the same engine | Rules are data with legal citations, not code |

### How it reaches organisations

- **Who it is for:** every organisation that processes personal data in the Kingdom, starting with those that have many databases and a small privacy team: banks, telecoms, hospitals, universities and retailers.
- **How it is delivered:** one on-premises server with one GPU, installed with one command. Personal data stays inside the organisation's own environment, and the AI runs locally, so there is no per-question fee to a cloud provider.
- **Who decides:** the privacy officer. Athar prepares every decision with its reasons, and a person makes it.

## About

Athar is built by the team behind [Mizan](https://github.com/faisald2926/ndmo-data-governance), 1st place in an earlier data-governance challenge. The full report, with every protocol and result, is available from the team on request.

The challenge material is confidential and is not reproduced in this repository.

---

## العربية

<div dir="rtl">

### ما منصة أثر

**أثر · Athar** (واسمها الداخلي في الشيفرة `mizan`) منصة محلية ثنائية اللغة لحوكمة البيانات الشخصية وفق نظام حماية البيانات الشخصية السعودي. وهي تجيب عن الأسئلة الثلاثة التي يواجهها مكتب الخصوصية كل يوم:

- **الاكتشاف: ما البيانات الشخصية التي نحتفظ بها، وإلى أين تصل؟** تتصل المنصة بقواعد بيانات الشركة وملفاتها بصلاحية قراءة فقط، وتصنّف كل عمود بحسب معناه لا اسمه فقط، وترسم **خريطة بيانات** تبيّن كيف ترتبط الجداول وإلى أي مدى يصل معرّف واحد.
- **المخاطر: هل في كل استخدام لها خطر؟** سجل لأنشطة المعالجة مرتبط بالفهرس، وقواعد بمراجعها النظامية، وفحص الحاجة إلى تقييم الأثر، ومقارنة قبل وبعد لكل إجراء وقائي.
- **المساعد: ماذا تقول الأدلة؟** يجيب بالعربية أو الإنجليزية، ولا يقرأ إلا ما يحق للسائل رؤيته، ويذكر كل سجل استند إليه، ويحيل الاستنتاجات النظامية إلى مسؤول حماية البيانات.

تبدأ القواعد بالحكم، ثم تضيف نماذج محلية مدرَّبة رأيًا ثانيًا، ثم يُبقي حَكَم مكتوب بالشيفرة كل خطأ في الجانب الآمن، ويبقى القرار الأخير لإنسان. وتعمل المنصة كلها، بما فيها الذكاء الاصطناعي، داخل الجهة عبر Ollama، فلا تتصل بأي خدمة سحابية ولا تستخدم بيانات شخصية حقيقية.

### لمحة سريعة

| النتيجة | ماذا قسنا |
|---|---|
| **91.4%** من الأعمدة الحساسة اكتُشفت | **85 من 93** في **849** عمودًا معزولًا، بينما يكتشف نموذج سحابي متقدم وحده **82**، والقواعد وحدها **64** |
| <b dir="ltr">+19.1</b> **نقطة** في دقة الاكتشاف | من **53.8%** إلى **72.9%** في جولة تطوير واحدة على 849 عمودًا معزولًا، و<b dir="ltr">+32.0</b> **نقطة** على البيانات العامة الحقيقية |
| **91.3%** من الأخطاء المتبقية في الجانب الآمن | صُنّفت بحماية أعلى من اللازم ثم أزالها المراجع، ولم يُصنَّف دون فئته إلا **20 من 849** عمودًا |
| <b dir="ltr">+24.1</b> **نقطة** بفضل التدريب | ALLaM-7B من **60.6%** إلى **84.7%**، وQwen3-4B من **71.3%** إلى **83.2%** (<span dir="ltr">+11.9</span>)، للنموذج وحده على **411** عمودًا معزولًا |
| **0 من 849** عمود اختبار في التدريب | ويضيف التدريب <b dir="ltr">+7.9</b> **نقطة** <span dir="ltr">[+4.0, +12.5]</span> على أسماء أعمدة لم يرها قط، وقُرئ **13 من 17** اسمًا مبهمًا (مثل <code>col_04</code>) قراءة صحيحة من قيمها |
| **97.2%** من البيانات الشخصية مع نموذج أقوى | مقيس بنموذج متقدم داخل أثر بالقواعد والحَكَم نفسيهما: من **93.7%** إلى **97.2%**، وانخفضت الأعمدة الشخصية الفائتة من **20** إلى **9** |
| **71.4%** من إجابات المساعد صحيحة | على **84** سؤالًا جديدًا بنموذجنا المدرَّب Qwen3-4B، و**100%** من الاستشهادات صحيحة، ولم تُعرض أي قيمة من البيانات (**0**)، وأُحيلت **4 من 4** أسئلة نظامية إلى مسؤول حماية البيانات، وزمن الإجابة الوسيط **2.65** ثانية |
| <span dir="ltr">0.327 → 0.632</span> | مقياس F1 لاستخراج معلومات المخاطر (الإصدار الثاني، اختياري) على أوصاف حقيقية، أي قرابة الضعف، والشروح لا تستشهد إلا بالقواعد التي انطبقت فعلًا |
| **8 GB** | بطاقة رسوميات واحدة تشغّل المنصة كلها، بما فيها الذكاء الاصطناعي |

كل رقم مقيس على بيانات لم يرها النظام أثناء بنائه: مجموعات اختبار معزولة بحسب الشركة والمصدر، ومجمّدة ببصمات SHA-256 قبل استخدامها، وشُغّلت مرة واحدة، والفترات بثقة 95%. والتقدير الوحيد في هذا الملف موسوم بأنه تقدير.

### النتائج والتحليل

- **جولة تطوير واحدة:** ارتفعت دقة الفئة من 53.8% إلى 72.9% (<span dir="ltr">+19.1</span> نقطة) على 849 عمودًا معزولًا، وكان أكبر تحسن (<span dir="ltr">+32.0</span> نقطة) على الجداول العامة الحقيقية، وهي الأقرب إلى ما تحتفظ به الشركات فعلًا. اختيرت كل التغييرات على بيانات التطوير، ثم شُغّلت مجموعات الاختبار المجمّدة مرة واحدة.
- **البيانات الحساسة:** تكتشف أثر محليًا 85 من 93 عمودًا حساسًا، أكثر من نموذج سحابي متقدم يعمل وحده (82). فالعمود الحساس الفائت هو أغلى خطأ وفق النظام.
- **اتجاه الأخطاء:** 91.3% من الأخطاء المتبقية في الجانب الآمن، أي حماية زائدة يزيلها المراجع، ولم يُصنَّف دون فئته إلا 20 عمودًا من 849.
- **النموذج الأقوى يقوّي أثر:** قسنا داخل النظام نموذجًا متقدمًا مكان مصنِّفنا، بالقواعد والحَكَم وقاعدة الخفض نفسها: ارتفع اكتشاف البيانات الشخصية من 93.7% إلى 97.2% (<span dir="ltr">+3.5 [+1.2, +6.2]</span>)، وانخفضت الأعمدة الفائتة من 20 إلى 9، وارتفعت دقة نوع البيانات من 60.1% إلى 67.4% (<span dir="ltr">+7.3 [+3.9, +11.2]</span>)، ودقة الفئة من 72.9% إلى 75.4% (<span dir="ltr">+2.5 [+0.8, +4.4]</span>)، والأعمدة الحساسة المكتشفة من 85 إلى 87 من 93. فالتصميم يقوم بمعظم العمل والنموذج الأقوى يضيف إليه: ترتفع الدقة ارتفاعًا محدودًا لأن القواعد والحَكَم تحسم معظم التصنيفات، والمكسب الأكبر في الأعمدة الفائتة التي انخفضت إلى أقل من النصف. واستُخدمت في هذا القياس مجموعات التقييم المعزولة وحدها (بيانات مصطنعة وعامة)، والمنتج نفسه لا يتصل بأي خدمة سحابية.
- **التدريب على بطاقة 8 غيغابايت:** رفع التدريب ALLaM-7B من 60.6% إلى 84.7% وQwen3-4B من 71.3% إلى 83.2%، فأزال 61.1% و41.5% من أخطائهما. ويبلغ نموذج متقدم وحده دون تدريب 90.0% (مقيس). **وتقديرنا**، لا قياسنا، أنه لو دُرّب بطريقتنا لبلغ 95.1% <span dir="ltr">[91.1, 97.8]</span>، بتطبيق نسبة خفض الأخطاء التي قسناها على أخطائه.
- **تعلّم لا حفظ:** لا يرد أي عمود اختبار في التدريب (0 من 849)، ويضيف التدريب <span dir="ltr">+7.9</span> نقطة <span dir="ltr">[+4.0, +12.5]</span> على أسماء لم يرها النموذج قط، ويقرأ 13 من 17 اسمًا مبهمًا قراءة صحيحة من قيمها.

### كيف تعمل

مخططا البنية ومسار قرار الحَكَم، والرسوم البيانية ولقطات الشاشة، في القسم الإنجليزي أعلاه.

منصة أثر نواة واحدة ووحدات مستقلة (الاكتشاف، والمخاطر، والمساعد) لا تتبادل الحقائق إلا عبر عقود وأحداث محددة الأنواع: فإذا صار عمود حساسًا أُعيد تقييم كل نشاط معالجة يستخدمه وسقط اعتماده السابق. والوحدة الغائبة، أو النموذج الغائب، يظهر رماديًا مع السبب بدل أن يعطّل غيره.

**كيف يُحسم التصنيف: الحَكَم في الجانب الآمن.**

1. **القواعد أولًا.** تقرأ القيم لا الأسماء فقط: أرقام التحقق (الهوية الوطنية، والآيبان، وأرقام البطاقات)، وأنماط القيم، والبيانات الشخصية داخل النصوص، ومعجم ثنائي اللغة، وسياق الجدول. والدليل القاطع يضع حدًّا أدنى لا ينزل عنه شيء، وغياب الإشارة يعني الافتراض الآمن (شخصي) والمراجعة.
2. **المصنِّف المدرَّب** (Qwen3-4B) لا يُسأل إلا عن الأعمدة التي لم تحسمها القواعد، ولا يرى إلا الملامح المحجوبة: الأسماء والأنواع والإحصاءات وأشكال القيم، دون أي قيمة أصلية.
3. **الحَكَم شيفرة لا نموذج.** للنموذج أن **يرفع** التصنيف بحرية، ولا **يخفّضه** إلا إذا وافقه نموذج مدرَّب ثانٍ (ALLaM-7B)، ولم يشر دليل قاطع أو نمط في القيم إلى بيانات شخصية، ولم يوجد تصحيح سابق من مختص، وبقي العمود في قائمة المراجعة. و**لا يخفّض تصنيفًا حساسًا أبدًا**. وقد اختيرت هذه القاعدة على بيانات التطوير وحدها، وإذا غاب النموذج الثاني توقف الخفض واقتصر النموذج على الرفع.
4. **القرار للإنسان.** يراجع المختص العناصر غير المحسومة أولًا، مع درجة يقين معايَرة وأسبابها، ويُحفظ تصحيحه ويُطبَّق في كل فحص لاحق.

والمبدأ نفسه في المخاطر: المعلومة المجهولة تُحتسب قائمة، فلا تخفّض المعلومات الناقصة الخطر أبدًا.

### التدريب والبيانات

- **تدريب QLoRA على بطاقة RTX 3070 واحدة بذاكرة 8 غيغابايت** ([`ml/finetune/`](ml/finetune/)).
- **التقسيم بحسب الشركة والمصدر، لا بحسب العمود** ([`ml/finetune/splits.json`](ml/finetune/splits.json)): لا تدخل قاعدة اختبار أو مخطط أو بوابة اختبار في التدريب أبدًا.
- **توسيع بيانات التدريب وحدها** ([`ml/finetune/augment.py`](ml/finetune/augment.py)): يُعرض كل جدول تدريب مرة أخرى بأسماء مختصرة وعربية ومنقحرة ومبهمة ومضللة، مع ترتيب أعمدة مختلف وعينات قيم جديدة، والتصنيف ثابت لا يتغير.
- **تُختار الحقبة بخسارة بيانات التطوير**، وتُشغَّل كل مجموعة اختبار مجمّدة مرة واحدة.
- **التصدير إلى GGUF Q4_K_M** والتشغيل عبر Ollama ([`ml/finetune/export_gguf.sh`](ml/finetune/export_gguf.sh)).

| المصدر | ما يضيفه | الترخيص |
|---|---|---|
| ثلاث شركات مصطنعة (اتصالات، ومدارس، وتجزئة) بالعربية والإنجليزية | صياغات فحص كاملة: الأسماء والأنواع والإحصاءات وأشكال القيم وعينات محجوبة | من إنتاج الفريق |
| مخططات عامة: BIRD وSpider وقاموس Synthea | الأسماء والأنواع والأوصاف، دون قيم | CC BY-SA 4.0 وApache-2.0 |
| جداول عامة حقيقية: بوابة قطر للبيانات المفتوحة (بالعربية) وUCI و51 بوابة حكومية أمريكية | 3,813 عمودًا موسومًا | CC BY 4.0 وملكية عامة (ترخيص كل جدول في بطاقة بياناته) |
| نصوص Gretel الاصطناعية للبيانات الشخصية | إشارات المحتوى في الأعمدة النصية الحرة | Apache-2.0 |
| **معزولة، لم يُدرَّب عليها قط** | شركتان مصطنعتان أخريان ومخططات اختبار عامة وجداول اختبار حقيقية: 849 عمودًا | |

**لا تُستخدم أي بيانات شخصية حقيقية في أي مكان.** وبطاقات البيانات مذكورة في القسم الإنجليزي.

### منهجية التقييم

- **العزل بحسب الشركة والمصدر:** مجموعات الاختبار شركات ومخططات وبوابات كاملة لا تظهر في التدريب ولا في التطوير.
- **التجميد ثم التشغيل مرة واحدة:** تُجمَّد كل مجموعة اختبار ببصمات SHA-256 قبل تقييم أي تغيير في القواعد أو تدريب أي نموذج أو ضبط أي عتبة، وتُشغَّل مرة واحدة. وكل اختيار يتم على بيانات التطوير وحدها.
- **قواعد القرار أولًا:** تُكتب قبل كل تشغيل اختباري القاعدةُ التي تحدد ما يُعتمد وما يُعد تحسنًا.
- **الفترات والاختبارات المزدوجة:** فترات ثقة 95% بإعادة المعاينة (bootstrap) أو بطريقة Wilson، والمقارنات مزدوجة على العناصر نفسها باختبار bootstrap المزدوج واختبار McNemar.
- **وسم مزدوج مع قياس الاتفاق:** مجموعات الاختبار التي احتاجت إلى وسم (الجداول العامة الحقيقية، وأوصاف الأنشطة الحقيقية) وسمها واسمان مستقلان معزولان بمساعدة نماذج لغوية وفق دليل مكتوب، ويحسم ثالثٌ الخلاف بقاعدة مكتوبة، ويُقاس الاتفاق بمعامل كابا (κ).

**ماذا يقيس كل رقم**

| المقياس | ما يُحسب بالضبط | مجموعة الاختبار |
|---|---|---|
| **دقة الفئة** (أثر) | الأعمدة التي يطابق تصنيفها النهائي (غير شخصي، شخصي، حساس) التصنيفَ المرجعي: **619 من 849 = 72.9%** | كل الأعمدة المعزولة (849) |
| **الأعمدة الحساسة المكتشفة** | الأعمدة الحساسة مرجعيًا التي صنّفتها أثر حساسة: **85 من 93 = 91.4%** | 849 |
| **اكتشاف البيانات الشخصية** | الأعمدة التي تحوي بيانات شخصية (شخصية أو حساسة مرجعيًا) وصنّفتها أثر شخصية أو حساسة: **297 من 317 = 93.7%** | 849 |
| **الأعمدة الفائتة** | الأعمدة المصنّفة دون فئتها المرجعية: **20 من 849** | 849 |
| **نسبة الجانب الآمن** | من الأعمدة الخاطئة (230)، ما صُنّف بحماية أعلى من المرجع: **210 = 91.3%** | 849 |
| **دقة نوع البيانات** | الأعمدة التي يطابق نوعها التفصيلي (هوية وطنية، هاتف، آيبان...) المرجع: **510 من 849 = 60.1%** | 849 |
| **النموذج وحده** | تصنيف النموذج نفسه دون قواعد ولا حَكَم، لنتائج التدريب (ALLaM-7B من **60.6%** إلى **84.7%**) وللمرجع المتقدم (**90.0%**) | 411 عمودًا: المخططات العامة والشركتان المصطنعتان |
| **صحة إجابات المساعد** | الإجابة صحيحة إذا تضمنت كل المعلومات المتوقعة واستشهدت بكل السجلات المتوقعة، والسؤال النظامي إذا أُحيل إلى مسؤول حماية البيانات دون حكم، وطلب القيم الخام إذا رُفض، والسؤال الملتبس إذا ذُكرت كل الاحتمالات: **60 من 84 = 71.4%** | 84 سؤالًا جديدًا، الجولة الرابعة |
| **الاستشهادات الصحيحة** | السجلات المستشهد بها الموجودة فعلًا والداعمة للإجابة: **322 من 322** | الجولة الرابعة |
| **زمن الإجابة الوسيط** | الزمن الفعلي من السؤال إلى اكتمال الإجابة، القيمة الوسطى، على بطاقة RTX 3070 واحدة: **2.65 ثانية** بنموذجنا المدرَّب Qwen3-4B، و**3.13 ثانية** لـ Qwen3-8B على الأسئلة نفسها | الجولة الرابعة |
| **مقياس F1 للمخاطر** | المتوسط التوافقي للدقة والاستدعاء في المعلومات المستخرجة من وصف النشاط، مقارنةً بوسم مرجعي من واسمَين: <span dir="ltr">0.327 → 0.632</span> | 50 وصفًا حقيقيًا معزولًا، Qwen3-8B |

**قراءتها معًا:** 72.9% دقة النظام كله على 849 عمودًا تشمل الجداول الحقيقية، أما 83.2% و84.7% فدقة نموذج وحده على 411 عمودًا بلا جداول حقيقية، فهما مقياسان مختلفان على مجموعتين مختلفتين. وعلى الأعمدة الـ 411 نفسها يبلغ النظام كله **82.2%** مقابل **83.2%** لنموذجه وحده. وعلى الأعمدة الـ 849 كلها، بما فيها الجداول الحقيقية، يبلغ النموذج وحده **85.2%** والنظام **72.9%**: فحين يتردد النموذج يُبقي الحَكَم تصنيف القواعد الأكثر حماية. وهذه مقايضة مقصودة للدقة بالأمان: يكتشف النظام **85** عمودًا حساسًا من 93، والنموذج وحده **72**.

والتقرير الكامل، بكل طرق القياس والنتائج، متاح من الفريق عند الطلب.

### النماذج والتقنيات

| النموذج | دوره | اسمه في Ollama |
|---|---|---|
| Qwen3-4B-Instruct-2507 **مدرَّب** | مصنِّف الأعمدة في الاكتشاف | `mizan-qwen3-ft:4b-q4km` |
| ALLaM-7B-Instruct-preview (سدايا) **مدرَّب** | الرأي الثاني الذي يشترطه الخفض الآمن | `mizan-allam-ft:7b-q4km` |
| Qwen3-4B **مدرَّب للمساعد** | الافتراضي للمساعد (71.4% مقابل 61.9% لـ Qwen3-8B على الأسئلة الـ 84 نفسها، وأسرع) | `mizan-assistant-ft:4b-q4km` |
| Qwen3-8B | الافتراضي للمهام النصية (الملاحظات، ووصف المجالات، ومعلومات المخاطر وشرحها)، وبديل المساعد إن لم يُثبَّت النموذج المدرَّب | `qwen3:8b` |

الذكاء الاصطناعي اختياري: من دون نموذج تعمل كل الميزات بالقواعد والقوالب وتقول ذلك صراحة. **التقنيات:** Python 3.13 وFastAPI وSQLAlchemy وPostgreSQL 16، وReact 18 وTypeScript وTailwind وReact Flow وELK، وnginx وDocker Compose وOllama.

### البدء السريع

المتطلبات: Docker Desktop (أو Docker Engine مع Compose v2)، و[Ollama](https://ollama.com) اختياريًا للذكاء الاصطناعي المحلي.

<div dir="ltr">

```sh
scripts/setup.ps1       # Windows: writes .env with random secrets, then runs docker compose up
sh scripts/setup.sh     # Linux / macOS / Git Bash
docker compose exec api python -m app.cli seed-demo   # the fictional demo company, Rawabi Retail
```

</div>

ثم افتح **http://localhost:8080** واتبع **[TESTING.md](TESTING.md)**: حالات الاختبار الست وجولة قصيرة، لكلٍّ منها أين تنقر وماذا يجب أن ترى. ويكفي في المرات التالية الأمر `docker compose up -d`.

- يولّد سكربت الإعداد أسرارًا عشوائية في الملف `.env` (الذي يتجاهله git) ويعرض كلمتي مرور المسؤول والمستخدمين التجريبيين **مرة واحدة**، ولا توجد كلمات مرور افتراضية. المستخدمون التجريبيون: `admin` و`privacy_officer` و`data_steward` و`product_manager` و`auditor`.
- **الدخول للتجربة:** لكل تثبيت كلمات مرور خاصة به، لذا لا تُنشر هنا. ادخل باسم `privacy_officer` (يرى الاكتشاف والمخاطر والمساعد) بكلمة المرور `DEMO_PASSWORD`، أو باسم `admin` بكلمة المرور `ADMIN_PASSWORD`. ولعرضها لاحقًا استخدم الأمرين المذكورين في القسم الإنجليزي (Windows أو Linux وmacOS).
- **الذكاء الاصطناعي المحلي:** يخدم `ollama pull qwen3:8b` المساعدَ والمهام النصية. وتُبنى النماذج المدرَّبة على جهازك بأدوات [`ml/finetune/`](ml/finetune/) وتُضاف بالأمر `ollama create`، ولا يُعاد نشر أوزانها.

### الخصوصية والأمان في التصميم

- **القراءة فقط.** دور مخصص للقراءة فقط، وكل جلسة مقيّدة بالقراءة فقط حيث تدعم قاعدة البيانات ذلك ولها حدود زمنية، وتُلغى كل معاملة. وتُؤخذ العينات في الذاكرة ولا تُنسخ الصفوف أبدًا.
- **الحجب.** تُحجب القيم قبل أن يراها أي سجل تشغيل أو نموذج، فترى النماذج الأشكال والوسوم ولا ترى أي قيمة أصلية. وتُحفظ أسرار الاتصال مشفّرة ولا تُعرض مرة أخرى.
- **التدقيق.** يُدوَّن كل تغيير في سجل تدقيق إلحاقي مربوط بسلسلة تجزئة يستطيع المدقق التحقق منها.
- **الاحتفاظ.** لا يُحفظ إلا البيانات الوصفية والعينات المحجوبة، وتُحذف العينات المحجوبة بعد 30 يومًا بمهمة يومية.
- **الأدوار.** خمسة أدوار بأقل الصلاحيات، وكل نقطة وصول تتطلب صلاحية، والمدقق يطّلع على كل شيء دون أن يغيّر شيئًا.
- **القرار للإنسان.** يحمل كل ناتج من الذكاء الاصطناعي اسم نموذجه حتى يؤكده شخص. ولا تقول المنصة «ممتثل» أبدًا: فهي تُعِدّ القرار، ومسؤول حماية البيانات يتخذه.

**من يرى ماذا: مالك الأصل وحدود الوصول**

للوصول حدّان. **ما تستطيع أثر قراءته:** دور مخصص للقراءة فقط في قاعدة البيانات، لا يُمنح إلا المخططات التي يختارها مدير قاعدة البيانات، وتولّد أثر نصّه البرمجي لـ PostgreSQL وMySQL وSQL Server ولا تحتاج إلى أكثر منه. **وما يستطيع كل شخص رؤيته:** يُسجَّل كل مصدر بيانات **أصلًا معلوماتيًا** قبل ربطه، مع **مالكه** (الشخص المسؤول عنه) ووصفه وبيئته و**حدود الوصول** إليه و**الأدوار المسموح لها برؤيته**. والمصدر المقيّد بأدوار معينة يُخفى عن غيرها في كل مكان: في الاكتشاف والمخاطر وفيما يستطيع المساعد قراءته. ولا تعدّ قائمة الإعداد المصدرَ جاهزًا حتى يكون له مالك وحدود وصول.

| الدور | الاكتشاف | المخاطر | المساعد | سجل التدقيق |
|---|---|---|---|---|
| مدير المنصة | كل شيء: المستخدمون والأدوار والوحدات والإعدادات | كل شيء | نعم | اطلاع |
| مسؤول حماية البيانات | اطلاع، ومراجعة التصنيفات | اطلاع، واعتماد التقييمات، والملاحظات | نعم | اطلاع |
| أمين البيانات | اطلاع، وتسجيل المصادر وربطها، والفحص، والمراجعة، والتصدير | لا شيء | نعم | لا شيء |
| مدير المنتج | لا شيء | اطلاع، ووصف الأنشطة وإعداد تقييماتها، والملاحظات | نعم | لا شيء |
| المدقق | اطلاع | اطلاع | نعم | اطلاع وتحقق |

هذه هي الصلاحيات الافتراضية، ويستطيع مدير المنصة تعديل صلاحيات أي دور، ويُدوَّن كل تعديل في سجل التدقيق. ولا يستدعي المساعد إلا الأدوات التي يسمح بها دور السائل، فلا يعرض أكثر مما تعرضه صفحات ذلك الشخص.

### الاختبارات

741 اختبارًا ناجحًا للخادم مع فحوص التنسيق والأنواع، وفحوص الواجهة والتباين (WCAG AA)، ومجموعة قبول شاملة تعمل عبر الواجهة البرمجية على نسخة مؤقتة من قاعدة البيانات، وفحوص متصفح بـ Playwright. والأوامر في القسم الإنجليزي.

### البيانات والتراخيص

- **بيانات مصطنعة:** ست شركات وهمية بأرقام تحقق صحيحة وعيوب واقعية، ولا تمثّل أي شخص أو جهة حقيقية.
- **مجموعات بيانات عامة:** BIRD dev وSpider (CC BY-SA 4.0)، وقاموس بيانات Synthea ومجموعة Gretel الاصطناعية (Apache-2.0)، وجداول عامة حقيقية في صورة بيانات وصفية وأشكال محجوبة فقط، بتراخيص مفتوحة مسجّلة لكل جدول.
- **النماذج:** ALLaM-7B-Instruct-preview (سدايا) وQwen3-4B-Instruct-2507 مرخّصان بـ Apache-2.0 حسب بطاقتيهما، والأوزان المدرَّبة لا يُعاد نشرها.
- **النصوص النظامية لا يُعاد نشرها:** تُحفظ الملفات الرسمية محليًا وتُسجَّل بصماتها في [`data/legal/sources.json`](data/legal/sources.json). **وتستند كل الاستشهادات إلى النص العربي الرسمي** للنظام ولائحته التنفيذية، مع التحقق من تطابق الترقيم في الترجمتين الإنجليزيتين، ويفتح كل استشهاد في المنصة المصدر الرسمي.
- **ترخيص هذه الشيفرة:** لم يُحدَّد بعد، وتحتفظ بيانات الأطراف الأخرى بتراخيصها.

### المقارنة بالأدوات القائمة

قارنّا أثر بثماني أدوات قائمة وفق ما تذكره وثائقها العامة، بتاريخ 1 ديسمبر 2026. دعم نظام حماية البيانات الشخصية بحد ذاته ليس جديدًا، لكن لا تذكر أي أداة أخرى هنا اجتماع ثلاثة أمور: **تشغيل الذكاء الاصطناعي كله داخل الجهة**، و**واجهة عربية أولًا**، و**التحقق من أرقام الهوية السعودية بخانة التحقق**. والجدول التفصيلي ومصادره في القسم الإنجليزي.

- **أين تتفوق تلك الأدوات:** مئات الموصلات والفحص على نطاق واسع، وسنوات في الإنتاج وشهادات أمنية واتفاقيات دعم، ومسارات مثل إدارة الموافقات ومخاطر الموردين وهي في خطة تطوير أثر.
- **بمَ تختلف أثر:** لا يغادر شيء الجهة، فلا سحابة مورّد ولا ذكاء اصطناعي سحابي؛ والبيانات السعودية أولًا بخانة التحقق للهوية الوطنية والإقامة وأسماء الأعمدة العربية؛ وكل رقم مقيس على مجموعات اختبار معزولة ومجمّدة؛ وتعمل على خادم واحد ببطاقة 8 GB دون رسوم لكل غيغابايت أو لكل سؤال.

### خارطة الطريق

تعمل أثر اليوم من البداية إلى النهاية، وأرقامها مقيسة على بيانات لم ترها من قبل. ولتصبح أداة يعتمد عليها مكتب الخصوصية كل يوم، تمرّ بثلاث مراحل تبني كلٌّ منها على شيفرة موجودة في هذا المستودع.

**1 · التجربة الميدانية: إثباتها على بيانات حقيقية**

- **التثبيت داخل جهة واحدة** على خادمها الخاص ببطاقة رسوميات واحدة، تقرأ نسخة متماثلة من قواعد بياناتها تحت إشراف مسؤول حماية البيانات لديها، ولا يغادر شيء شبكتها.
- **القياس على بياناتها بالأداة نفسها:** نسبة الأعمدة التي يؤكدها المراجع دون تعديل، والأعمدة المصنّفة دون فئتها التي يكتشفها المراجعون، والوقت اللازم لأول جرد للبيانات مقارنةً بالعمل اليدوي.
- **مراجعة قانونية** لمجموعة القواعد قبل استخدامها في الإنتاج.
- **التجهيز للإنتاج:** الدخول الموحّد (OIDC أو SAML أو Active Directory) مربوطًا بالأدوار الخمسة، وتثبيت مشغّلات MySQL وSQL Server وOracle (موصلاتها مكتوبة بالفعل)، والنسخ الاحتياطي والمراقبة وتدوير الأسرار.

**2 · المنتج: محدَّثة دائمًا ومتصلة بأدوات الفريق**

- **اكتشاف مستمر:** إعادة فحص مجدولة، وتنبيه عند ظهور عمود جديد أو تحوّل عمود إلى حساس. وتُحفظ تصحيحات المراجعين عبر إعادة الفحص بالفعل، ويعيد تحوّلُ العمود إلى حساس فتحَ كل اعتماد يستخدمه.
- **مصادر أكثر:** مخازن المستندات وبحيرات البيانات والتخزين الكائني، والبيانات الشخصية داخل النصوص الحرة (الرسائل وملفات PDF وتذاكر الدعم).
- **التعلّم من المراجعين:** يصبح كل تصحيح مؤكَّد بيانات تدريب للنموذج التالي، ولا يُعتمد إلا إذا تفوّق على النموذج الحالي في مجموعات الاختبار المجمّدة.
- **نموذج أقوى:** نموذج بحجم <span dir="ltr">14-32B</span> على بطاقة بذاكرة <span dir="ltr">24-48 GB</span>، يُقاس بالأداة نفسها. ومع نموذج متقدم داخل أثر ارتفعت نسبة اكتشاف البيانات الشخصية من **93.7%** إلى **97.2%**.
- **التكامل:** تصدير الفهرس إلى فهارس البيانات المؤسسية، وإرسال مهام المراجعة إلى أنظمة التذاكر، وسجل التدقيق إلى نظام المراقبة الأمنية (SIEM).

**3 · المنصة: دورة حماية البيانات كاملة**

- **أثر التسرّب: حجم الضرر خلال دقائق.** عند اختراق قاعدة بيانات أو حساب خادم أو ملف مُصدَّر تعرض المنصة: قواعد البيانات والجداول المتأثرة مباشرةً وعبر المعرّفات التي تربطها بجداول أخرى (وخريطة البيانات تتتبّع ذلك بالفعل)، وأنواع البيانات الشخصية والحساسة وفئات الأشخاص وعددهم التقديري من عدد الصفوف، وأنشطة المعالجة ومالكيها وأي نقل خارج المملكة، ثم مستوى الخطورة ومسودات الإشعار للجهة المختصة وللأشخاص المتأثرين ضمن 72 ساعة. يعتمدها مسؤول حماية البيانات، ولا يُرسَل شيء تلقائيًا.
- **طلبات أصحاب البيانات:** العثور على كل سجلات الشخص لطلب الوصول أو التصحيح أو الحذف، انطلاقًا من تتبّع المعرّف في خريطة البيانات.
- **تقليل البيانات:** تنبيه على البيانات الشخصية التي لا يستخدمها أي نشاط معالجة، أو المحفوظة بعد مدة الاحتفاظ المعلنة، بوصفها مرشّحة للحذف.
- **مراجعة الصلاحيات:** حسابات قاعدة البيانات التي تستطيع قراءة كل عمود حساس، وتنبيه عند صلاحيات أوسع من حدود الوصول المعلنة للأصل.
- **إدارة الموافقات وفحص المنتج قبل الإطلاق:** نُفِّذ نموذج أولي لكلٍّ منهما في نسخة سابقة من أثر، ويعودان وحدتين مستقلتين دون تغيير النواة.
- **تقييم أثر كامل ووثائق جاهزة للجهة المختصة:** من الفحص الحالي حتى الاعتماد، مع سجل أنشطة المعالجة وتقارير تقييم الأثر بالعربية والإنجليزية، و**حزم قواعد قطاعية** (الصحة والبنوك والاتصالات) على المحرك نفسه.

**كيف تصل إلى الجهات:** لكل جهة تعالج بيانات شخصية في المملكة، بدءًا بالجهات ذات قواعد البيانات الكثيرة وفريق الخصوصية الصغير. خادم واحد داخل الجهة ببطاقة رسوميات واحدة يُثبَّت بأمر واحد، تبقى فيه البيانات الشخصية داخل بيئة الجهة، ويعمل الذكاء الاصطناعي محليًا دون رسوم لكل سؤال، ويبقى القرار لمسؤول حماية البيانات.

### عن المشروع

منصة أثر من تطوير الفريق الذي بنى [«ميزان»](https://github.com/faisald2926/ndmo-data-governance)، الحائز على المركز الأول في تحدٍّ سابق لحوكمة البيانات. والتقرير الكامل متاح من الفريق عند الطلب.

مواد التحدي سرية ولا يُعاد نشرها في هذا المستودع.

</div>
