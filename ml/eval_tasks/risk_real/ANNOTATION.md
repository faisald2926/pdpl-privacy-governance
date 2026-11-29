# Annotation guide: facts stated in a real processing description

Used for `real_descriptions_test` and the train/dev labels of `risk.extract_facts`
(`descriptions.jsonl`). One label per description: the facts of the Risk module's facts schema
(`backend/app/modules/risk/data/risk-facts.schema.json`, form fields of `FactsIn`) and the data
types of the classification taxonomy (`data/taxonomy/classification-taxonomy.json`) **that the
excerpt itself states or unambiguously implies**.

## The one principle

Label what a careful reader can point to in the excerpt. Do not use outside knowledge about the
organisation or the programme, do not complete what is "usually" true, and leave out every field
the excerpt does not settle. An absent field means "not stated" (the engine then treats it as
unknown). A negative answer (`false`, `"none"`, an empty list, `need_to_know`) is a statement too
and needs words that say it ("is not shared", "no automated decisions", "only authorised staff
who need it").

The metadata (organisation, document title) tells you who wrote the text; use it only to read the
excerpt correctly (e.g. what "we" or "the Department" refers to), not to add facts.

## Label format (one JSON object per line)

```json
{"id": "en1-001", "facts": {"purpose_category": "security_fraud_prevention", "data_subject_categories": ["customers"], "new_technology": true}, "data_types": ["photo", "biometric", "passport_number"], "note": "optional, short: what was hard"}
```

`facts` holds only fields that are stated. Values use the codes below exactly.

## Fields

| Field | Values | Rules |
|---|---|---|
| `purpose_category` | `service_delivery`, `account_management`, `marketing`, `advertising_awareness`, `analytics`, `profiling_personalisation`, `research_statistics`, `security_fraud_prevention`, `legal_compliance`, `employment_hr`, `health_care`, `other` | The one category that best fits the main purpose of the activity described. Delivering a service, benefit, licence, permit, visa, booking or payment the person asked for or receives: `service_delivery`. Running user accounts/sign-in: `account_management`. Statistics, census, surveys, research: `research_statistics`. Fraud detection, identity checks against fraud, physical or information security, CCTV, screening for threats, law-enforcement investigation: `security_fraud_prevention`. Meeting a legal duty (tax compliance, regulatory reporting, audit, enforcement of a statutory obligation): `legal_compliance`. Staff, recruitment, payroll: `employment_hr`. Diagnosis, treatment, care, screening programmes, public-health case management: `health_care`. Public information campaigns: `advertising_awareness`. Label it whenever the purpose is stated (almost always). |
| `legal_basis` | `consent`, `previous_agreement` (contract), `another_law` (a legal obligation or a statute that requires/authorises it), `actual_interest`, `vital_interest`, `public_entity_security_judicial` (national security, law enforcement, judicial), `public_interest` (public task / official authority / public interest), `legitimate_interest`, `undetermined` | Only when the excerpt names the basis or the authority. "Under section X of the Y Act" / "authorised by 5 U.S.C. 301" / "required by law" / "statutory duty": `another_law`. UK "public task" / "official authority": `public_interest`. "With your consent": `consent`. |
| `controller_type` | `private_entity`, `public_entity`, `natural_person` | Only when the excerpt itself shows who the controller is (it names a ministry, department, agency, authority or "government"; "we" alone is not enough). |
| `data_subject_categories` | list of `customers`, `employees`, `job_applicants`, `patients`, `students`, `minors`, `website_visitors`, `business_contacts`, `public`, `other` | People who use or apply for the organisation's service, benefit, licence, visa, travel or programme (claimants, taxpayers, travellers, applicants, pilgrims, donors, users of an app): `customers`. The population at large, census respondents, people passing a camera: `public`. Staff, officers, contractors working for the organisation: `employees`. Pupils/learners: `students`; children or people under 18 named as such: also `minors`. Website visitors only when the activity is about using the website: `website_visitors`. Suppliers' contacts: `business_contacts`. Anyone else named (offenders, family members, witnesses, beneficiaries' relatives): `other`. Include every category the excerpt names. |
| `data_subjects_count` | integer | Only a stated number of people ("3,000 drivers", "about 2 million households"). |
| `large_scale` | `true` / `false` | `true` when the excerpt says large-scale, covers a whole national population (every person or household in the country, all taxpayers), or states 100,000 people or more. `false` only when it says small scale. |
| `collection_sources` | list of `data_subject`, `legal_guardian`, `third_party`, `publicly_available`, `other_internal_system` | Where the data comes from: the person ("you provide", forms, applications, interviews): `data_subject`; parents or guardians for a child: `legal_guardian`; other organisations or agencies, employers, banks, other governments: `third_party`; public sources: `publicly_available`; the organisation's own other systems or records: `other_internal_system`. |
| `recipients` | list of `{"name", "role", "country"}`; `[]` when the excerpt says the data is not shared | Each organisation (or kind of organisation) the excerpt says receives or can access the data, outside the controller's own staff. `role`: `processor` (contractor, vendor, service provider acting for the controller), `sub_processor`, `independent_controller` (another non-government organisation using it for its own purposes: banks, insurers, employers, airlines, charities), `public_entity` (another government body, police, courts, regulators, foreign governments), `other`. `country`: ISO 3166-1 alpha-2 only when stated, else `null`. `name`: a short English description ("other federal agencies", "IT contractor"). |
| `transfers_outside_ksa` | `true` / `false` | Read "the Kingdom" as **the organisation's own country** (for a Saudi body: Saudi Arabia; for the UK Home Office: the UK). `true` when the excerpt says the data is sent, stored or accessed outside that country (including "outside the UK/EEA", foreign governments receiving it); `false` only when it says the data stays inside it. |
| `transfer_countries` | list of ISO 3166-1 alpha-2 codes | Named destination countries outside the organisation's country (US, GB, IN, AE...). Regions ("the EEA", "other countries") get no code. |
| `retention_period` | ISO 8601 duration (`P30D`, `P6M`, `P7Y`), `indefinite`, `until_purpose_ends` | The period stated for the main records of this activity (if several, the longest that applies to the main records; "6 years after the case closes" → `P6Y`; "75 years" → `P75Y`). "As long as necessary for the purpose": `until_purpose_ends`; "permanently", "indefinitely", "no end date": `indefinite`. |
| `automated_decisions` | `none`, `assistive`, `solely_automated` | `solely_automated` when decisions about people are made by automated means without a person; `assistive` when a system scores, matches, flags or recommends and a person decides or reviews; `none` only when the excerpt says no automated decision-making. |
| `profiling` | `true` / `false` | `true` when individuals are profiled, risk-scored, segmented or shown personalised content; `false` only when the excerpt says so. |
| `continuous_monitoring` | `true` / `false` | `true` for ongoing tracking or monitoring of people: CCTV, location tracking, continuous vetting, monitoring of staff systems use, ongoing surveillance; `false` only when stated. |
| `new_technology` | `true` / `false` | `true` for AI/machine learning, facial recognition or other biometric matching, or a technology the excerpt presents as new/novel/pilot of a new technology; `false` only when stated. |
| `links_datasets_from_different_sources` | `true` / `false` | `true` when the excerpt describes matching, linking, combining or cross-checking datasets from different sources (data matching with other agencies' records, linking survey data with administrative data). |
| `access_scope` | `need_to_know`, `team`, `organisation_wide` | `need_to_know` when access is restricted to authorised staff who need it / role-based; `team` when one named team or unit has access; `organisation_wide` when everyone in the organisation can open it. |
| `serious_harm_likely` | `true` / `false` | Only when the excerpt says serious harm is likely (or explicitly unlikely). |

## Data types (`data_types`)

Taxonomy keys for each kind of personal data the excerpt names. Use the most specific key; list
each key once; do not use `unknown`. Mapping notes for non-Saudi texts:

- Name → `full_name`; postal or home address → `street_address` (a Saudi national address →
  `national_address`); town/region only → `city_region`; postcode → `postal_code`.
- National identifiers of any country (SSN, National Insurance number, tax file/IRD number,
  national ID number) → `national_id`; residence permit (iqama) → `iqama_number`; passport or
  travel document number → `passport_number`. Driving licence numbers, vehicle registrations
  and case or reference numbers have no fitting type: leave them out (a known taxonomy gap).
- Face image, photograph → `photo`; fingerprints, face templates, facial/biometric matching →
  `biometric` (plus `photo` when images are named).
- Health, disability, medical history, test results → `health_condition` (`disability` when
  disability is named; `medication`, `sick_leave`, `medical_record_number` when named).
- Criminal records, convictions, offences, arrests → `criminal_record`.
- Bank account details → `iban`; card number → `card_number`; income, salary, earnings, benefits
  amounts → `salary_income`; credit history → `credit_info`; payments/amounts → `transaction_amount`.
- Employment details, job title, employer → `job_info`; staff number → `employee_id`;
  qualifications, education history, school records → `education`; performance/disciplinary →
  `performance_or_discipline`.
- Date of birth → `date_of_birth`; age → `age`; sex/gender → `gender`; nationality, citizenship,
  country of birth → `nationality`; marital status; dependants, family members, household members
  → `family_member`; religion → `religion_or_belief`; ethnicity, cultural background →
  `tribe_or_ethnicity`.
- E-mail → `email`; phone → `phone`; IP address → `ip_address`; device identifiers →
  `device_id`; cookies, browsing, usage analytics → `online_behavior`; user name/account →
  `username_or_account`; passwords → `credential_secret`; location data, GPS → `geolocation`;
  free-text case notes or correspondence about the person → `free_text_personal`; preferences or
  consent choices → `consent_or_preference`.

## Hard cases

- A list of rights, contact details or a complaint procedure states no fact: ignore it.
- "May share with" counts as a recipient. "Will not sell" is not `recipients: []`.
- When the excerpt describes a programme of several activities, label the activity the excerpt is
  mainly about.
- Arabic and English excerpts are labelled the same way; codes stay in English.
- When unsure whether something is stated, leave it out and say why in `note`.
