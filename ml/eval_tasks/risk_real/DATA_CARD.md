# Data card: real processing descriptions (`risk.extract_facts`, Phase 8)

111 short verbatim excerpts of **real, published** texts in which a public body describes one
processing activity (privacy notices, privacy impact assessments, records of processing,
programme pages), 69 English and 42 Arabic, from 57 organisations in 8 jurisdictions (Saudi Arabia, Oman, Qatar, the UK, the US,
the EU, Australia, New Zealand). They test
the fact extraction on the kind of text a privacy team actually pastes, where the 30 synthetic
risk scenarios (`data/scenarios/risk/`) are one or two sentences.

| File | What |
|---|---|
| `descriptions.jsonl` | Every excerpt with its attribution: organisation, country, document title, URL, licence, licence URL, access date (2026-11-28), split |
| `real_descriptions_test.jsonl` | **`real_descriptions_test`**: 50 descriptions (22 Arabic = 44%, 24 organisations) with the adjudicated gold labels. Frozen (see `CHECKSUMS`) before any prompt work |
| `real_descriptions_traindev.jsonl` | 24 train (prompt examples are drawn only from here) + 37 dev descriptions (prompt and rule decisions), single-annotated |
| `labels/` | Both annotators' test labels, the adjudication decisions, the gold, the train/dev labels, `agreement.json` |
| `ANNOTATION.md` | The annotation guide |
| `short_dev.jsonl` | 20 synthetic one-sentence descriptions (10 Arabic) written for dev only (labelled by the package agent; after the first dev run, four labels gained `controller_type: private_entity` that the guide asks for, "the company" / "الشركة", and that had been missed) |
| `build_split.py`, `validate_labels.py`, `agreement.py`, `adjudicate.py`, `freeze.py` | How the files were made |

## Sources and licences

Only text whose licence or terms allow reuse; each row keeps its own URL and licence. No row holds
personal data of an individual (passages with names, e-mail addresses or phone numbers of people
were skipped, not edited). Raw downloads stay outside the repository
(`S:\mizan-ft-cache\public-raw\risk-*`, one directory per source).

| Licence / basis | Organisations (excerpts) |
|---|---|
| US federal works, public domain (17 U.S.C. 105): privacy impact assessments | DHS (TSA, CBP, FEMA, USCIS, ICE), DOJ (FBI, BOP), VA, Treasury–IRS, OPM, Labor, NASA, GSA, SSA, HHS–CMS, Interior–BIE (24) |
| Open Government Licence v3.0 (UK): gov.uk privacy notices and DPIA summaries, NHS and devolved governments (incl. their Arabic translations) | DVLA, DVSA, DWP, Home Office, HMRC, HMPPS, DfE, Ofsted, HMCTS, UKHSA, Cabinet Office, MHCLG, NHS England, DHSC (NHS COVID-19 app), National Records of Scotland, Welsh Government (29) |
| CC BY 4.0 / CC BY 3.0 AU (Australia, New Zealand), incl. Arabic translations | ABS, Services Australia, Home Affairs, DSS, NSW Health, NSW Education, NSW DCJ, AEC, Stats NZ, Inland Revenue NZ, Health NZ, MSD (27) |
| EU reuse policy (Commission Decision 2011/833/EU, CC BY 4.0) and the institutions' reuse notices ("reproduction authorised, source acknowledged") | European Commission (incl. Arabic EES/ETIAS pages), ECB, European Parliament, EMA, FRA, EUAA (13) |
| GASTAT website usage policy (clause 1.2.2: reuse with attribution) | GASTAT (3) |
| Official documents of government bodies, excluded from copyright protection (Saudi Copyright Law Art. 4; Oman Royal Decree 65/2008 Art. 4; Qatar Law 7/2002 Art. 4); short excerpts with attribution, from sites whose terms do not forbid copying | Saudi Ministry of Education, Ministry of Hajj and Umrah, Balady (Ministry of Municipalities and Housing), Ehsan; Oman Gov.om; Qatar Hukoomi (15) |

Caveats: most Saudi and Gulf government sites forbid copying in their terms and were skipped
(MOH/Sehhaty, HRSD, ZATCA, NCA, MOJ, SPL, Nafath, SDAIA, GOSI, Nusuk, u.ae and others), so
Saudi/GCC text is 18 of the 42 Arabic excerpts; the rest are official Arabic translations by
other governments. The Saudi Copyright Law's implementing regulation asks for approval before
publishing texts of laws and administrative decisions; privacy pages are neither, and only short
excerpts with attribution are kept. FRA's reuse terms were read from its legal notice as indexed
(the page was behind a verification check); the NHS COVID-19 app page is Crown copyright, for
which the OGL is the default licence. Collection was done by three LLM agents with the rules above
(verbatim only, never through a summarising fetcher; checked against the downloaded text).

## Split (by organisation)

`build_split.py`, seed 20261129: organisations (one organisation across languages, e.g. the Home
Office's English and Arabic pages) are shuffled and added to `test` while they fit the targets
(28 English, 9 Arabic from Saudi/GCC bodies, 13 other Arabic); the rest are split 40/60 into
`train` and `dev`, again by organisation. No organisation appears in two splits.

| Split | Descriptions | English | Arabic | Organisations |
|---|---|---|---|---|
| test | 50 | 28 | 22 | 24 |
| train | 24 | 17 | 7 | 13 |
| dev | 37 | 24 | 13 | 20 |

## Labels (LLM-assisted)

The facts of the Risk facts schema and the taxonomy's data types **that the excerpt states or
unambiguously implies** (`ANNOTATION.md`); everything else is left out, so an absent field means
"not stated". This differs from the 30 scenarios, whose expected facts also hold answers no text
states. Labels average 7.9 fields and data types per description.

- **Test, double-annotated**: annotator A (Claude Opus) and annotator B (Claude Sonnet), separate
  agents that could not see each other's labels, each validated against the schema and taxonomy.
- **Agreement** (`labels/agreement.json`): Cohen's kappa per scalar field 0.78–1.00 (purpose
  0.82, automated decisions 0.78, access scope 0.88, legal basis 0.94, retention 0.96; serious
  harm: never stated, kappa undefined); list fields: data types 0.93, subject categories 0.84,
  collection sources 0.78, recipient roles 0.77, transfer countries 1.00, recipient countries
  0.49 (few items). Unit F1 between annotators 0.90 (371 units both, 66 only A, 17 only B).
  Both annotators are LLMs, so this agreement is an upper bound on what two people would reach.
- **Adjudication rule** (`adjudicate.py`): what both labelled is gold; each of the 77
  disagreements (16 scalar values, 51 list items, 10 recipient lists, in 41 descriptions) went to
  a third independent agent (Claude Opus) that saw the excerpt, the guide and the competing
  answers in random order (not who gave them) and kept an answer only if the excerpt states or
  unambiguously implies it. It included 43 and excluded 8 items.
- **Train/dev**: annotator A only (a separate agent that never read the test rows).
- The agent that builds the prompts (package 8C) did not label or adjudicate any test row.

## Freeze

`CHECKSUMS` (SHA-256) was committed with the labels, before any prompt work or model run on the
set; the harness refuses a test file whose checksum differs.
