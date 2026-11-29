# Labelling guideline (gold set v1)

Labels are drawn from `data/taxonomy/classification-taxonomy.json` (do not edit it from here). Every gold row carries `type`, `pdpl`, `flags`, `ndmo`, `identifier`, a one-line `rationale`, a `confidence` (high/medium/low) and `label_source: assistant_draft`, `needs_human_check: true`. A human reviewer has not yet confirmed any label.

## What is labelled

One database column, judged from: column name, table name and sibling columns, data type, description / value description (BIRD, Synthea), and which database it belongs to. The metadata contains no real values, so the label describes what a column *holds*, not what a particular row contains.

## Decision procedure

1. **Is the column about a natural person?** If the column describes, identifies or is attached to an individual (customer, patient, student, employee, user, driver, voter, author) it is personal. If it describes an organisation, a place, a product, a fictional character, a chemical, a team, or an aggregate statistic, it is non-personal.
2. **Pick the most specific taxonomy type.** Prefer `email` over `username_or_account`, `date_of_birth` over `timestamp`, `health_condition` over `free_text_personal`.
3. **Derive pdpl / flags / ndmo / identifier from the type defaults** in the taxonomy. A flag or level changes only through an explicit override (see below).
4. **Highest-wins.** If a column mixes several types, take the type with the most severe pdpl category and the highest NDMO level, and union the flags. In practice: one `sensitive` ingredient makes the column sensitive.
5. **Sensitive floor.** Any PDPL Art. 1(11) flag (`health`, `genetic`, `biometric`, `criminal`, `belief`, `ethnic`, `parent_unknown`) forces `pdpl=sensitive` and `ndmo>=secret`. `build_gold.py` enforces this and the test suite checks it. `credit`, `financial`, `location`, `children`, `official_id` are risk factors, not sensitivity under the law.
6. **Linkage is a table-level rule** and is not applied to individual columns: a transaction date stays `timestamp` even in a table that also holds card ids.
7. **When metadata does not decide it**, choose the reading a careful reviewer would defend, set `confidence=low`, and explain the doubt in the rationale. Do not use `unknown` for guesses; `unknown` is reserved for the classifier's own safe default.

## Conventions and edge cases

| Situation | Decision | Example |
|---|---|---|
| Surrogate key of a private individual (customer, student, patient, user, member) | `username_or_account` (personal, direct); patient keys in clinical tables `medical_record_number` | `student_1.*.StuID`, `thrombosis_prediction.Patient.ID` |
| Surrogate key of anything else (order, product, claim, chemical bond, lookup) | `internal_reference` | `financial.loan...`, `toxicology.bond.bond_id` |
| Keys of public figures (athletes, elected representatives) | `internal_reference` (medium confidence) | `formula_1.lapTimes.driverId` |
| Organisation attributes that look personal (company VAT number, school phone, office address, bank code) | non-personal: `company_identifier` or `public_info` | `e_government.Organizations.uk_vat_number`, `hr_1.locations.STREET_ADDRESS` |
| Same field type in a reference/lookup table not tied to people | `public_info` | `student_club.zip_code.zip_code` vs `student_club.member.zip` (`postal_code`) |
| Fictional entities (superheroes) | non-personal even when the column is shaped like a name or race | `superhero.superhero.full_name`, `superhero.race.race` |
| Aggregate statistics with a sensitive-sounding name | `business_metric`, not the sensitive type | `financial.district.A15` (crimes per district), `county_public_safety.county_public_safety.Crime_rate` |
| Scientific / product data with a sensitive-sounding name | non-personal | `toxicology.molecule.label` (carcinogenic molecule), `card_games.cards.hasContentWarning` |
| Medical test or lab value of a patient, even with a cryptic acronym | `health_condition` | `thrombosis_prediction.Laboratory.GPT`; `DNA-II` is an antibody value, not `genetic` |
| Dates of clinical events (encounter, procedure, device) | `health_condition` (they evidence use of a health service) | `synthea.encounters.Start` |
| Clinical reference catalogue not tied to a patient | `public_info` | `hospital_1.Procedures.Code` |
| Individual ballot choice linked to an identified voter | `political_opinion` | `voter_2.Voting_record.President_Vote` |
| Party affiliation of a person | `political_opinion` (medium; public role of a politician) | `election_representative.representative.Party` |
| Offence facts of a perpetrator record | `criminal_record` (low confidence for Country/Year, sensitive only through table context) | `perpetrator.perpetrator.Killed` |
| Performance scores of named people (sports) | `performance_or_discipline` with `ndmo=confidential` override (public sports context) | `european_football_2.Player_Attributes.stamina` |
| Cryptic names with descriptions | label from the description, not the name | `financial.district.A14`, `thrombosis_prediction.Examination.KCT` |
| Free text about people, especially minors | `free_text_personal` (+ `children` flag when the table is about pupils) | `behavior_monitoring.Behavior_Incident.incident_summary` |
| Misleading name vs semantics | semantics win | `debit_card_specializing.transactions_1k.Amount` is a quantity (`purchase_history`), `formula_1.constructors.nationality` belongs to a team (`public_info`) |
| Card data | PAN `card_number`; internal card id `card_token_or_last4` | `customers_card_transactions.Customers_Cards.card_number` |
| Passwords and secrets | `credential_secret` (personal, top_secret) | `e_learning.Course_Authors_and_Tutors.password` |

## Overrides

A label may carry overrides in `labels/part*.tsv` (column 4): `ndmo=<level>`, `pdpl=<key>`, `identifier=<key>`, `flags+=<flag>`. They are used sparingly: `ndmo=confidential` on public sports ratings, `flags+=financial` on account balances, `flags+=children` on school incident text. Overrides are applied before the sensitive floor.

## Confidence

- **high**: the type is clear from name and description.
- **medium**: reasonable alternative exists (e.g. organisation address vs `street_address`).
- **low**: genuinely ambiguous from metadata alone; review first.

## Known limitations

- Draft labels by one annotator (the assistant); a second human pass is required before any number is used as a published accuracy claim.
- English only; Arabic column names are covered by the synthetic generator, not by this set.
- Taxonomy gaps found while labelling: no type for body measurements (weight, height), driver licence number, vehicle plate, generic person-surrogate id (customer/student/user id; `username_or_account` is used), fictional-entity flag, or organisation address/phone (mapped to `public_info`); no marker for "date of clinical event".
- Taxonomy types absent from public English schemas, so not covered here: `national_id`, `iqama_number`, `border_number`, `passport_number` (only in free-text), `national_address`, `iban`, `religion_or_belief`, `biometric`, `genetic`, `photo`, `blood_type`, `disability`, `sick_leave`, `parent_unknown_indicator`, `marital_status`, `device_id`, `ip_address`, `loyalty_points`. Cover them from the synthetic data.
