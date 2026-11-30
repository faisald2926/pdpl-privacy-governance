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
  A local, bilingual privacy platform for the Saudi PDPL: it finds and classifies personal data in company databases, maps how it is connected, and assesses the privacy risk of every use of it, on one 8 GB GPU.
</p>

<p align="center">
  <a href="#english">English</a> · <a href="#العربية">العربية</a>
</p>

<p align="center">
  <img src="docs/images/discovery-map-trace-en-light.png" alt="Athar's data map: tables grouped by domain, with the linkability trace of a customer's national ID across the tables it reaches" width="900">
</p>

---

## English

### What Athar is

**Athar · أثر** is a local, bilingual (Arabic first, English) platform for personal data governance under the Saudi Personal Data Protection Law (PDPL). It answers the two questions a privacy office faces every day:

- **Discovery: what personal data do we hold?** Athar connects read-only to company databases and files, classifies every column by its meaning (not just its name), and draws a **data map** of how tables join and how far one identifier reaches.
- **Risk: is each use of it risky?** A register of processing activities linked to the catalog, PDPL rules with their legal citations, DPIA screening, and a before/after view of every safeguard.

An **AI assistant** answers questions about both in Arabic or English and cites every record it used. Rules decide first, fine-tuned local models add a second opinion, a code referee keeps every error on the safe side, and the privacy officer always makes the final call. Everything, including the AI, runs locally on one 8 GB GPU; no cloud service is called and no real personal data is used.

### Highlights

| Result | What was measured |
|---|---|
| **91.4%** | of sensitive columns found (**85 of 93**) across **849** held-out columns; a frontier cloud model alone finds **82** |
| **+19.1 pts** | of classification accuracy in one development round, on **849** held-out columns |
| **84.7%** | **ALLaM-7B fine-tuned**, alone on **411** held-out columns: **+24.1 points** from fine-tuning (from **60.6%**). **Qwen3-4B fine-tuned: 83.2%** |
| **0 of 849** | **Learned, not memorised:** no test column appears in training; fine-tuning adds **+7.9 points [+4.0, +12.5]** on column names never seen in training |
| **71.4%** | **Assistant:** of **84** fresh questions answered correctly with our fine-tuned Qwen3-4B; **100%** valid citations; **0** data values shown; every legal question handed to the privacy officer |
| **+1.7 pts** | **Design beats size:** inside Athar's design a frontier model adds only **+1.7 points**, within noise, over our local 4B model, and data never leaves the premises |
| **8 GB** | **Fully local** on one 8 GB GPU |

Every figure is measured on data the system never saw while it was built: test sets held out by company or source, frozen before use and run once; intervals are 95%.

### System design

![Athar's architecture: company databases and files feed Discovery and Risk through a read-only, masked profile; Discovery and Risk share contracts and events; the assistant and notes sit on top; the platform core and the local AI runtime (Ollama on one 8 GB GPU) sit underneath](docs/images/system-design-en.png)

Athar is one core with independent modules (Discovery, Risk, Assistant) that share facts only through typed contracts and events: when a column becomes sensitive, every processing activity that uses it is re-assessed and its approval goes stale. A missing module, or a missing AI model, is shown greyed out with its reason instead of breaking the rest.

**How a classification is decided: the safe-side referee.**

1. **Rules** read the values, not only the names: check digits (national ID, IBAN, card numbers), value patterns, a bilingual lexicon and table context. Hard evidence decides alone.
2. **The fine-tuned local model** reads the masked profile of the columns the rules are unsure about. It sees names, types and value shapes, never a raw value.
3. **The referee** is code, not a model. AI may **raise** a label freely. It may **lower** one only when a second fine-tuned model agrees, no hard evidence says otherwise, and the item stays in the review queue. It **never lowers a sensitive label**. No signal means a safe default and review.
4. **The specialist** reviews uncertain items first, with a calibrated certainty and the reasons; a correction is remembered on every rescan.

In Risk the same principle holds: an unknown fact counts as present, so missing information never lowers a risk.

### Results

<p align="center">
  <img src="docs/images/charts/before-after-en.png" alt="Discovery accuracy before and after one development round on each held-out test set" width="860"><br>
  <sub>Discovery accuracy before → after one development round, on each held-out test set and on all 849 held-out columns, with the paired difference and its 95% interval.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/frontier-safety-en.png" alt="Sensitive columns found among the 849 held-out columns, by setup" width="860"><br>
  <sub>Sensitive columns found among the 849 held-out columns: Athar as shipped, fully local, finds 85 of 93; a frontier cloud model alone finds 82.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/scaling-en.png" alt="Accuracy against model size for off-the-shelf and fine-tuned local models, with an illustrative projection" width="860"><br>
  <sub>Accuracy of each model alone on 411 held-out columns, against model size. The shaded band is an <b>illustrative projection</b> for larger fine-tuned local models, <b>not a measurement</b>.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/learned-not-memorised-en.png" alt="Model accuracy on column names seen in training versus names never seen" width="860"><br>
  <sub>Model alone, by whether a column's name appeared in training: accuracy is higher on names it never saw, and fine-tuning adds +7.9 points there. It learned the task, not the answers.</sub>
</p>

### Models

All models run locally through [Ollama](https://ollama.com); the AI settings choose the model for each task.

| Model | Role | Ollama name |
|---|---|---|
| Qwen3-4B-Instruct-2507, **fine-tuned** | The column classifier in Discovery | `mizan-qwen3-ft:4b-q4km` |
| ALLaM-7B-Instruct-preview (SDAIA), **fine-tuned** | The second opinion that safe lowering requires | `mizan-allam-ft:7b-q4km` |
| Qwen3-8B | Default for the assistant and text tasks (notes, domain descriptions, risk facts and explanations) | `qwen3:8b` |
| Qwen3-4B, **fine-tuned for the assistant** | An option in the AI settings | `mizan-assistant-ft:4b-q4km` |

AI is optional: without a model every feature works on rules and templates and says so.

### Fine-tuning and data

**Process**

- **QLoRA on one 8 GB GPU** ([`ml/finetune/`](ml/finetune/)).
- **Split by company and source, never by column** ([`ml/finetune/splits.json`](ml/finetune/splits.json)): no test database or portal is ever in training.
- **Train-only augmentation** ([`ml/finetune/augment.py`](ml/finetune/augment.py)): each training table is shown again under abbreviated, Arabic, transliterated, cryptic and misleading names, with shuffled columns and resampled values. Labels never change.
- **The epoch is chosen on development loss**; each frozen test set is run once.
- **Export to GGUF Q4_K_M** and serve through Ollama ([`ml/finetune/export_gguf.sh`](ml/finetune/export_gguf.sh), [`ml/finetune/Modelfile.qwen3`](ml/finetune/Modelfile.qwen3)).

**Sources**

| Source | What it contributes | Licence |
|---|---|---|
| Three synthetic companies (telecom, schools, retail), Arabic and English | Full scan prompts: names, types, value shapes, masked samples | Generated by the team |
| Public schemas: BIRD, Spider, Synthea dictionary | Names, types and descriptions | CC BY-SA 4.0, Apache-2.0 |
| Real public tables: Qatar Open Data (Arabic), UCI, 51 US open-government portals | 3,813 labelled columns | CC BY 4.0, public domain (each table's licence in its data card) |
| Gretel synthetic PII text | Content signals in free-text columns | Apache-2.0 |
| **Held out, never trained on** | Two more synthetic companies, public test schemas and real test portals: 849 columns | |

**No real personal data is used anywhere.** Data cards: [`ml/finetune/DATA_CARD.md`](ml/finetune/DATA_CARD.md) (classifier), [`ml/eval_tasks/assistant/synth/DATA_CARD.md`](ml/eval_tasks/assistant/synth/DATA_CARD.md) (assistant), [`data/public/README.md`](data/public/README.md) and [`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md) (public data), [`data/synthetic/README.md`](data/synthetic/README.md) (synthetic companies).

### Screens

<table>
  <tr>
    <td width="50%"><img src="docs/images/home-en-light.png" alt="Home page in English: privacy posture, the assistant and the two modules"><br><sub>Home: privacy posture, the assistant and both modules</sub></td>
    <td width="50%"><img src="docs/images/discovery-column-cryptic-en-light.png" alt="The column col_04 identified as a Saudi national ID from its check digits"><br><sub>A cryptic column identified from its values</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/discovery-source-connection-ar-light.png" alt="How Athar reads this database: the six-stage read-only path, in Arabic"><br><sub>How Athar reads a database (Arabic UI)</sub></td>
    <td><img src="docs/images/risk-flow-transfers-en-light.png" alt="Data-flow map of an activity, from the people concerned to retention, with a transfer outside the Kingdom"><br><sub>Data-flow map of a processing activity</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/risk-before-after-safeguards-en-light.png" alt="Before/after chart: residual risk falls as each evidenced safeguard is added"><br><sub>Before / after: what each safeguard changed</sub></td>
    <td><img src="docs/images/assistant-fallback-en-light.png" alt="Assistant answer listing what is missing before approval, with its sources"><br><sub>An assistant answer with its sources</sub></td>
  </tr>
</table>

More screenshots, in both languages and both themes, are in [docs/images](docs/images/).

### Quick start

Requirements: Docker Desktop (or Docker Engine with Compose v2). Optional: [Ollama](https://ollama.com) for the local AI.

```sh
scripts/setup.ps1       # Windows: writes .env with random secrets, then runs docker compose up
sh scripts/setup.sh     # Linux / macOS / Git Bash
docker compose exec api python -m app.cli seed-demo   # the fictional demo company, Rawabi Retail
```

Then open **http://localhost:8080**. Later starts need only `docker compose up -d`.

- The setup script generates random secrets into `.env` (which git ignores) and prints the admin and demo passwords **once**; there are no default passwords. Demo users: `admin`, `privacy_officer`, `data_steward`, `product_manager`, `auditor`.
- **Local AI:** `ollama pull qwen3:8b` serves the assistant and text tasks. The fine-tuned models are built on your machine with [`ml/finetune/`](ml/finetune/) and added with `ollama create`; their weights are not redistributed. A containerised Ollama with GPU is available with `docker compose --profile ollama up -d`.

### Privacy by design

- **Read-only.** A dedicated read-only role; every session is forced read-only, with time limits. Rows are sampled in memory and never copied.
- **Masking.** Values are masked before any log or model sees them: models see shapes and tags (`9_digits·checksum_ok`), never a raw value. Connection secrets are encrypted at rest and never shown again.
- **Audit.** Every state change is recorded in a hash-chained audit log that the auditor can verify.
- **Retention.** Only metadata and masked samples are stored, for 30 days; a daily job enforces retention.
- **Roles.** Five least-privilege roles (administrator, privacy officer, data steward, product manager, auditor); every endpoint needs a permission, and the auditor can read everything and change nothing.
- **Human decision.** Every AI output carries its model's name until a person confirms it. Athar never says "compliant": it prepares the decision, the privacy officer makes it.

### For developers

- **Stack:** Python 3.13, FastAPI, SQLAlchemy, PostgreSQL 16; React 18, TypeScript, Tailwind, React Flow and ELK; nginx; Docker Compose; Ollama.
- **Tests:** backend `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`; frontend `npm run lint && npm run typecheck && npm run build`, plus `node scripts/check-contrast.mjs` (WCAG AA for every colour pair); acceptance `uv run --project tests/acceptance python tests/acceptance/on_copy.py -v`; browser checks `cd e2e && npm test`.
- **Internal code name.** The product is displayed as Athar, but the internal code name stays `mizan` (Compose project, containers, volumes, database roles, the session cookie, environment variables, package and model names), so existing data, sessions and frozen evaluations stay valid.

```
backend/            FastAPI: core (auth, roles, audit, jobs, notes, AI referee) and modules/{discovery,risk,assistant}
frontend/           React: shell, design system, graph components, modules
data/               synthetic companies, public gold set, real public tables (metadata), legal rules, risk scenarios, taxonomy
ml/                 evaluation harnesses, fine-tuning (ml/finetune), assistant training data (ml/eval_tasks/assistant/synth)
tests/acceptance/   end-to-end acceptance suite
e2e/                Playwright browser checks and screenshots
scripts/            first-run setup
docs/images/        screenshots, charts and the system design
```

### Data and licences

- **Synthetic data.** Six fictional companies generated by [`data/synthetic`](data/synthetic/README.md), with valid check digits and realistic defects. No real person or organisation.
- **Public datasets**, per [`data/public/README.md`](data/public/README.md): BIRD dev and Spider (CC BY-SA 4.0; attribution and share-alike apply to the derived gold set), the Synthea data dictionary and the Gretel synthetic PII finance set (Apache-2.0); real public tables as column metadata and masked shapes only, under open licences (mostly CC BY 4.0 or public domain) recorded per table in [`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md).
- **Models.** ALLaM-7B-Instruct-preview (SDAIA) and Qwen3-4B-Instruct-2507 are Apache-2.0 per their model cards; fine-tuned weights are built locally and not redistributed.
- **Legal texts are not redistributed.** The official files are downloaded locally and recorded by SHA-256 in [`data/legal/sources.json`](data/legal/sources.json); the rules cite their articles, checked against those files.
- **Licence of this code:** not chosen yet; third-party data keep their own licences above.

### About

Athar is built by the team behind [Mizan](https://github.com/faisald2926/ndmo-data-governance), 1st place in an earlier data-governance challenge. The full report, with every protocol and result, is available from the team on request.

The challenge material is confidential and is not reproduced in this repository.

---

## العربية

<div dir="rtl">

### ما منصة أثر

**أثر · Athar** منصة محلية ثنائية اللغة (العربية أولًا ثم الإنجليزية) لحوكمة البيانات الشخصية وفق نظام حماية البيانات الشخصية السعودي. وهي تجيب عن السؤالين اللذين يواجههما مكتب الخصوصية كل يوم:

- **الاكتشاف: ما البيانات الشخصية التي نحتفظ بها؟** تتصل المنصة بقواعد بيانات الشركة وملفاتها بصلاحية قراءة فقط، وتصنّف كل عمود بحسب معناه لا اسمه فقط، وترسم **خريطة بيانات** تبيّن كيف ترتبط الجداول وإلى أي مدى يصل معرّف واحد.
- **المخاطر: هل في كل استخدام لها خطر؟** سجل لأنشطة المعالجة مرتبط بالفهرس، وقواعد بمراجعها النظامية، وفحص الحاجة إلى تقييم الأثر، ومقارنة قبل وبعد لكل إجراء وقائي.

ويجيب **مساعد ذكي** عن الأسئلة حول الوحدتين بالعربية أو الإنجليزية، ويذكر كل سجل استند إليه. تبدأ القواعد بالحكم، ثم تضيف نماذج محلية مدرَّبة رأيًا ثانيًا، ثم يُبقي حَكَم برمجي كل خطأ في الجانب الآمن، ويبقى القرار الأخير دائمًا لمسؤول حماية البيانات. وتعمل المنصة كلها، بما فيها الذكاء الاصطناعي، محليًا على بطاقة رسوميات واحدة بذاكرة 8 غيغابايت، فلا تتصل بأي خدمة سحابية ولا تستخدم بيانات شخصية حقيقية.

### أبرز النتائج

| النتيجة | ماذا قسنا |
|---|---|
| **91.4%** | من الأعمدة الحساسة اكتُشفت (**85 من 93**) في **849** عمودًا معزولًا لم يرها النظام، بينما يكتشف نموذج سحابي متقدم وحده **82** منها |
| <b dir="ltr">+19.1</b> **نقطة** | في دقة التصنيف خلال جولة تطوير واحدة، على **849** عمودًا معزولًا |
| **84.7%** | دقة نموذج **ALLaM-7B المدرَّب** وحده على **411** عمودًا معزولًا، بزيادة <b dir="ltr">+24.1</b> **نقطة** بفضل التدريب (من **60.6%**)، ودقة **Qwen3-4B المدرَّب 83.2%** |
| **0 من 849** | **تعلّم لا حفظ:** لا يرد أي عمود اختبار في بيانات التدريب، ويضيف التدريب <b dir="ltr">+7.9</b> **نقطة** <span dir="ltr">[+4.0, +12.5]</span> على أسماء أعمدة لم يرها قط |
| **71.4%** | **المساعد:** من **84** سؤالًا جديدًا أُجيب عنها إجابة صحيحة بنموذجنا المدرَّب Qwen3-4B، و**100%** من الاستشهادات صحيحة، ولم تُعرض أي قيمة من البيانات (**0**)، وكل سؤال نظامي أُحيل إلى مسؤول حماية البيانات |
| <b dir="ltr">+1.7</b> **نقطة** | **التصميم يتفوّق على الحجم:** داخل تصميم أثر لا يضيف نموذج متقدم إلا <span dir="ltr">+1.7</span> نقطة، ضمن هامش الصدفة، فوق نموذجنا المحلي 4B، والبيانات لا تغادر الجهة |
| **8 GB** | **محلي بالكامل** على بطاقة رسوميات واحدة بذاكرة 8 غيغابايت |

كل رقم مقيس على بيانات لم يرها النظام أثناء بنائه: مجموعات اختبار معزولة بحسب الشركة أو المصدر، ومجمّدة قبل استخدامها، وشُغّلت مرة واحدة، والفترات بثقة 95%.

### تصميم النظام

![بنية منصة أثر: قواعد بيانات الشركة وملفاتها تغذي الاكتشاف والمخاطر عبر تحليل للقراءة فقط مع حجب القيم، والوحدتان تتبادلان العقود والأحداث، والمساعد والملاحظات فوقهما، ونواة المنصة وتشغيل الذكاء الاصطناعي المحلي تحتهما](docs/images/system-design-ar.png)

منصة أثر نواة واحدة ووحدات مستقلة (الاكتشاف، والمخاطر، والمساعد) لا تتبادل الحقائق إلا عبر عقود وأحداث محددة الأنواع: فإذا صار عمود حساسًا أُعيد تقييم كل نشاط معالجة يستخدمه وسقط اعتماده. والوحدة الغائبة، أو النموذج الغائب، يظهر رماديًا مع السبب بدل أن يعطّل غيره.

**كيف يُحسم التصنيف: الحَكَم في الجانب الآمن.**

1. **القواعد** تقرأ القيم لا الأسماء فقط: أرقام التحقق (الهوية الوطنية، والآيبان، وأرقام البطاقات)، وأنماط القيم، ومعجم ثنائي اللغة، وسياق الجدول. والدليل القاطع يحسم وحده.
2. **النموذج المحلي المدرَّب** يقرأ الملامح المحجوبة للأعمدة التي لم تحسمها القواعد، فيرى الأسماء والأنواع وأشكال القيم، ولا يرى أي قيمة أصلية.
3. **الحَكَم** شيفرة برمجية لا نموذج. للذكاء الاصطناعي أن **يرفع** التصنيف بحرية، ولا **يخفّضه** إلا إذا وافقه نموذج مدرَّب ثانٍ، ولم يناقضه دليل قاطع، وبقي العنصر في قائمة المراجعة. و**لا يخفّض تصنيفًا حساسًا أبدًا**. وغياب الإشارة يعني افتراضًا آمنًا ومراجعة.
4. **المختص** يراجع العناصر غير المحسومة أولًا، مع درجة يقين معايَرة وأسبابها، ويُحفظ تصحيحه ويُطبَّق في كل فحص لاحق.

والمبدأ نفسه في المخاطر: المعلومة المجهولة تُحتسب قائمة، فلا تخفّض المعلومات الناقصة الخطر أبدًا.

### النتائج

<p align="center">
  <img src="docs/images/charts/before-after-ar.png" alt="دقة الاكتشاف قبل جولة تطوير واحدة وبعدها على كل مجموعة اختبار معزولة" width="860"><br>
  <sub>دقة الاكتشاف قبل جولة تطوير واحدة وبعدها، على كل مجموعة اختبار معزولة وعلى كل الأعمدة المعزولة (849)، مع الفرق المزدوج ومجال ثقته 95%.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/frontier-safety-ar.png" alt="الأعمدة الحساسة المكتشفة بين 849 عمودًا معزولًا بحسب الإعداد" width="860"><br>
  <sub>الأعمدة الحساسة المكتشفة بين 849 عمودًا معزولًا: أثر كما يُسلَّم، محليًا بالكامل، يكتشف 85 من 93، ونموذج سحابي متقدم وحده يكتشف 82.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/scaling-ar.png" alt="الدقة مقابل حجم النموذج للنماذج الجاهزة والمدرَّبة، مع إسقاط توضيحي" width="860"><br>
  <sub>دقة كل نموذج وحده على 411 عمودًا معزولًا مقابل حجمه. الشريط المظلل <b>إسقاط توضيحي</b> للنماذج المحلية المدرَّبة الأكبر، و<b>ليس قياسًا</b>.</sub>
</p>

<p align="center">
  <img src="docs/images/charts/learned-not-memorised-ar.png" alt="دقة النموذج على أسماء أعمدة وردت في التدريب وأسماء لم يرها قط" width="860"><br>
  <sub>النموذج وحده بحسب ورود اسم العمود في التدريب: الدقة أعلى على الأسماء التي لم يرها قط، ويضيف التدريب عليها 7.9 نقطة، فقد تعلّم المهمة لا الإجابات.</sub>
</p>

### النماذج

تعمل كل النماذج محليًا عبر [Ollama](https://ollama.com)، وتحدد إعدادات الذكاء الاصطناعي النموذج لكل مهمة.

| النموذج | دوره | اسمه في Ollama |
|---|---|---|
| Qwen3-4B-Instruct-2507 **مدرَّب** | مصنِّف الأعمدة في الاكتشاف | `mizan-qwen3-ft:4b-q4km` |
| ALLaM-7B-Instruct-preview (سدايا) **مدرَّب** | الرأي الثاني الذي يشترطه الخفض الآمن | `mizan-allam-ft:7b-q4km` |
| Qwen3-8B | الافتراضي للمساعد والمهام النصية (الملاحظات، ووصف المجالات، ومعلومات المخاطر وشرحها) | `qwen3:8b` |
| Qwen3-4B **مدرَّب للمساعد** | خيار في إعدادات الذكاء الاصطناعي | `mizan-assistant-ft:4b-q4km` |

الذكاء الاصطناعي اختياري: من دون نموذج تعمل كل الميزات بالقواعد والقوالب وتقول ذلك صراحة.

### التدريب والبيانات

**طريقة التدريب**

- **تدريب QLoRA على بطاقة رسوميات واحدة بذاكرة 8 غيغابايت** ([`ml/finetune/`](ml/finetune/)).
- **التقسيم بحسب الشركة والمصدر، لا بحسب العمود** ([`ml/finetune/splits.json`](ml/finetune/splits.json)): لا تدخل قاعدة اختبار أو بوابة اختبار في التدريب أبدًا.
- **توسيع بيانات التدريب وحدها** ([`ml/finetune/augment.py`](ml/finetune/augment.py)): يُعرض كل جدول تدريب مرة أخرى بأسماء مختصرة وعربية ومنقحرة ومبهمة ومضللة، مع ترتيب أعمدة مختلف وعينات قيم جديدة، والتصنيف ثابت لا يتغير.
- **تُختار الحقبة بخسارة بيانات التطوير**، وتُشغَّل كل مجموعة اختبار مجمّدة مرة واحدة.
- **التصدير إلى GGUF Q4_K_M** والتشغيل عبر Ollama ([`ml/finetune/export_gguf.sh`](ml/finetune/export_gguf.sh)، [`ml/finetune/Modelfile.qwen3`](ml/finetune/Modelfile.qwen3)).

**المصادر**

| المصدر | ما يضيفه | الترخيص |
|---|---|---|
| ثلاث شركات مصطنعة (اتصالات، ومدارس، وتجزئة) بالعربية والإنجليزية | صياغات فحص كاملة: الأسماء والأنواع وأشكال القيم وعينات محجوبة | من إنتاج الفريق |
| مخططات عامة: BIRD وSpider وقاموس Synthea | الأسماء والأنواع والأوصاف | CC BY-SA 4.0 وApache-2.0 |
| جداول عامة حقيقية: بوابة قطر للبيانات المفتوحة (بالعربية) وUCI و51 بوابة حكومية أمريكية | 3,813 عمودًا موسومًا | CC BY 4.0 وملكية عامة (ترخيص كل جدول في بطاقة بياناته) |
| نصوص Gretel الاصطناعية للبيانات الشخصية | إشارات المحتوى في الأعمدة النصية الحرة | Apache-2.0 |
| **معزولة، لم يُدرَّب عليها قط** | شركتان مصطنعتان أخريان ومخططات اختبار عامة وبوابات اختبار حقيقية: 849 عمودًا | |

**لا تُستخدم أي بيانات شخصية حقيقية في أي مكان.** بطاقات البيانات: [`ml/finetune/DATA_CARD.md`](ml/finetune/DATA_CARD.md) (المصنِّف)، و[`ml/eval_tasks/assistant/synth/DATA_CARD.md`](ml/eval_tasks/assistant/synth/DATA_CARD.md) (المساعد)، و[`data/public/README.md`](data/public/README.md) و[`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md) (البيانات العامة)، و[`data/synthetic/README.md`](data/synthetic/README.md) (الشركات المصطنعة).

### الشاشات

<table>
  <tr>
    <td width="50%"><img src="docs/images/home-ar-light.png" alt="الصفحة الرئيسية بالعربية: وضع الخصوصية والمساعد والوحدتان"><br><sub>الصفحة الرئيسية: وضع الخصوصية والمساعد والوحدتان</sub></td>
    <td width="50%"><img src="docs/images/discovery-column-misleading-ar-light.png" alt="العمود ref_code يُعرف أنه رقم هوية وطنية من قيمه"><br><sub>عمود باسم مضلل يُعرف من قيمه</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/discovery-source-connection-ar-light.png" alt="كيف تقرأ منصة أثر قاعدة البيانات هذه: مسار القراءة فقط في ست مراحل"><br><sub>كيف تقرأ منصة أثر قاعدة البيانات</sub></td>
    <td><img src="docs/images/risk-flow-missing-facts-ar-light.png" alt="خريطة تدفق البيانات لنشاط معالجة، والحقائق المجهولة عقد متقطعة"><br><sub>خريطة تدفق البيانات لنشاط معالجة</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/risk-steps-ar-light.png" alt="مخطط قبل وبعد: ينخفض الخطر المتبقي مع كل إجراء وقائي موثّق"><br><sub>قبل وبعد: ما غيّره كل إجراء وقائي</sub></td>
    <td><img src="docs/images/assistant-answer-ar-light.png" alt="إجابة المساعد عن أماكن حفظ أرقام الهوية الوطنية مع مصادرها"><br><sub>إجابة المساعد مع مصادرها</sub></td>
  </tr>
</table>

مزيد من لقطات الشاشة، باللغتين وبالوضعين الفاتح والداكن، في [docs/images](docs/images/).

### البدء السريع

المتطلبات: Docker Desktop (أو Docker Engine مع Compose v2)، و[Ollama](https://ollama.com) اختياريًا للذكاء الاصطناعي المحلي.

<div dir="ltr">

```sh
scripts/setup.ps1       # Windows: writes .env with random secrets, then runs docker compose up
sh scripts/setup.sh     # Linux / macOS / Git Bash
docker compose exec api python -m app.cli seed-demo   # the fictional demo company, Rawabi Retail
```

</div>

ثم افتح **http://localhost:8080**. ويكفي في المرات التالية الأمر `docker compose up -d`.

- يولّد سكربت الإعداد أسرارًا عشوائية في الملف `.env` (الذي يتجاهله git) ويعرض كلمتي مرور المسؤول والمستخدمين التجريبيين **مرة واحدة**، ولا توجد كلمات مرور افتراضية. المستخدمون التجريبيون: `admin` و`privacy_officer` و`data_steward` و`product_manager` و`auditor`.
- **الذكاء الاصطناعي المحلي:** يخدم `ollama pull qwen3:8b` المساعدَ والمهام النصية. وتُبنى النماذج المدرَّبة على جهازك بأدوات [`ml/finetune/`](ml/finetune/) وتُضاف بالأمر `ollama create`، ولا يُعاد نشر أوزانها. ويتوفر Ollama في حاوية مع بطاقة الرسوميات بالأمر `docker compose --profile ollama up -d`.

### الخصوصية في التصميم

- **القراءة فقط.** دور مخصص للقراءة فقط، وكل جلسة مقيّدة بالقراءة فقط ولها حدود زمنية. وتُؤخذ العينات في الذاكرة ولا تُنسخ الصفوف أبدًا.
- **الحجب.** تُحجب القيم قبل أن يراها أي سجل تشغيل أو نموذج: ترى النماذج الأشكال والوسوم (`9_digits·checksum_ok`) ولا ترى أي قيمة أصلية. وتُحفظ أسرار الاتصال مشفّرة ولا تُعرض مرة أخرى.
- **التدقيق.** يُدوَّن كل تغيير في سجل تدقيق مربوط بسلسلة تجزئة يستطيع المدقق التحقق منها.
- **الاحتفاظ.** لا يُحفظ إلا البيانات الوصفية والعينات المحجوبة لمدة 30 يومًا، وتطبّق مهمة يومية مدد الاحتفاظ.
- **الأدوار.** خمسة أدوار بأقل الصلاحيات (المشرف، ومسؤول حماية البيانات، وأمين البيانات، ومدير المنتج، والمدقق)، وكل نقطة وصول تتطلب صلاحية، والمدقق يطّلع على كل شيء دون أن يغيّر شيئًا.
- **القرار للإنسان.** يحمل كل ناتج من الذكاء الاصطناعي اسم نموذجه حتى يؤكده شخص. ولا تقول المنصة «ممتثل» أبدًا: فهي تُعِدّ القرار، ومسؤول حماية البيانات يتخذه.

### للمطورين

- **التقنيات:** Python 3.13 وFastAPI وSQLAlchemy وPostgreSQL 16، وReact 18 وTypeScript وTailwind وReact Flow وELK، وnginx وDocker Compose وOllama.
- **الاختبارات:** الخادم `uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q`، والواجهة `npm run lint && npm run typecheck && npm run build` مع `node scripts/check-contrast.mjs` (تباين WCAG AA لكل زوج ألوان)، والقبول `uv run --project tests/acceptance python tests/acceptance/on_copy.py -v`، وفحوص المتصفح `cd e2e && npm test`.
- **الاسم الداخلي.** يظهر المنتج باسم أثر، لكن اسمه الداخلي في الشيفرة يبقى `mizan` (مشروع Compose والحاويات والمجلدات وأدوار قاعدة البيانات وملف تعريف الجلسة ومتغيرات البيئة وأسماء الحزم والنماذج)، حتى تبقى البيانات والجلسات والتقييمات المجمّدة صالحة.

<div dir="ltr">

```
backend/            FastAPI: core (auth, roles, audit, jobs, notes, AI referee) and modules/{discovery,risk,assistant}
frontend/           React: shell, design system, graph components, modules
data/               synthetic companies, public gold set, real public tables (metadata), legal rules, risk scenarios, taxonomy
ml/                 evaluation harnesses, fine-tuning (ml/finetune), assistant training data (ml/eval_tasks/assistant/synth)
tests/acceptance/   end-to-end acceptance suite
e2e/                Playwright browser checks and screenshots
scripts/            first-run setup
docs/images/        screenshots, charts and the system design
```

</div>

### البيانات والتراخيص

- **بيانات مصطنعة.** ست شركات وهمية يولّدها [`data/synthetic`](data/synthetic/README.md) بأرقام تحقق صحيحة وعيوب واقعية، ولا تمثّل أي شخص أو جهة حقيقية.
- **مجموعات بيانات عامة** وفق [`data/public/README.md`](data/public/README.md): BIRD dev وSpider (CC BY-SA 4.0، وينطبق شرطا النسبة والمشاركة بالمثل على المجموعة المعيارية المشتقة منهما)، وقاموس بيانات Synthea، ومجموعة Gretel الاصطناعية للبيانات المالية (Apache-2.0)، وجداول عامة حقيقية في صورة بيانات وصفية للأعمدة وأشكال محجوبة فقط، بتراخيص مفتوحة (أغلبها CC BY 4.0 أو ملكية عامة) مسجّلة لكل جدول في [`data/public/real/DATA_CARD.md`](data/public/real/DATA_CARD.md).
- **النماذج.** ALLaM-7B-Instruct-preview (سدايا) وQwen3-4B-Instruct-2507 مرخّصان بـ Apache-2.0 حسب بطاقتيهما، والأوزان المدرَّبة تُبنى محليًا ولا يُعاد نشرها.
- **النصوص النظامية لا يُعاد نشرها.** تُنزَّل الملفات الرسمية محليًا وتُسجَّل بصماتها (SHA-256) في [`data/legal/sources.json`](data/legal/sources.json)، وتستشهد القواعد بموادها بعد التحقق منها في تلك الملفات.
- **ترخيص هذه الشيفرة:** لم يُحدَّد بعد، وتحتفظ بيانات الأطراف الأخرى بتراخيصها المذكورة أعلاه.

### عن المشروع

منصة أثر من تطوير الفريق الذي بنى [«ميزان»](https://github.com/faisald2926/ndmo-data-governance)، الحائز على المركز الأول في تحدٍّ سابق لحوكمة البيانات. والتقرير الكامل، بكل طرق القياس والنتائج، متاح من الفريق عند الطلب.

مواد التحدي سرية ولا يُعاد نشرها في هذا المستودع.

</div>
