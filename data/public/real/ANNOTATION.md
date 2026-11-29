# Annotation guide: real public columns (Phase 8)

Labels follow `data/taxonomy/classification-taxonomy.json` and the gold guideline
(`data/gold/LABELING.md`); this page adds what real tables need. One label per column:
`type` (a taxonomy key), `pdpl` (`non_personal`, `personal`, `sensitive`), `flags` and a
`confidence` (high, medium, low). `ndmo` follows the type's default (the build applies it).

## What you see

Per column: the dataset title and publisher, the table and its other columns, the column name
(original header, often Arabic), the declared comment (data-dictionary description), the
inferred data type, statistics (rows, nulls, distinct share), value shapes (`A`/`a` Latin
letter, `ع` Arabic letter, `9` digit, `{n}` repeated), shape-masked samples or tagged excerpts,
and, for columns with few distinct values only, up to six category values.

## Decision procedure

1. **What is one row?** Decide first whether a row of the table is (a) one natural person or
   one event of one person (a patient, an employee, a licence holder, an arrest, a crash
   report, a survey respondent, a research subject), (b) an organisation, place, product,
   asset or thing, or (c) an aggregate (counts, totals, rates, averages per year, region,
   category or group).
2. **Aggregates are non-personal.** In an aggregate table every column is `non_personal`:
   dimensions such as nationality, gender, age group, marital status, disease, disability or
   religion are `public_info` (the label of a group), and the measures are `business_metric`.
   A year or period is `timestamp`. This holds in Arabic too (`الجنس`, `الجنسية`, `الفئة
   العمرية`, `نوع الإعاقة` in a table of counts are group labels).
3. **Rows about a person.** A column that describes, identifies or is attached to that person
   is personal (pick the most specific type: `full_name`, `age`, `gender`, `date_of_birth`,
   `nationality`, `marital_status`, `education`, `job_info`, `salary_income`, `street_address`,
   `postal_code`, `city_region`, `geolocation`, `phone`, `email`, `employee_id`,
   `username_or_account` for a person's record key...). De-identified research records (UCI)
   are still about individuals: age, sex and income of a respondent are personal.
4. **Sensitive (PDPL Art. 1(11)).** Health (diagnoses, symptoms, lab and clinical
   measurements, test results, medications, disability, pregnancy, mental health) of a
   person: `health_condition` (or `medication`, `disability`, `blood_type`, `genetic`) with
   the `health` flag; offences, arrests, charges, convictions, sentences, inmate status of a
   person: `criminal_record` (`criminal`); race, ethnicity or tribe of a person:
   `tribe_or_ethnicity` (`ethnic`); religion: `religion_or_belief` (`belief`); political
   opinion or party of a person: `political_opinion`. Sensitive always means a natural
   person's own record; the same word in an aggregate or a reference list is non-personal.
5. **Organisations, places, things.** Business names, licence numbers of businesses, facility
   addresses, inspection results of a restaurant, asset tags, budget lines, sensor readings,
   chemical or physical measurements: non-personal (`company_identifier`, `public_info`,
   `product_catalog`, `business_metric`, `internal_reference`, `timestamp`). A column that
   names a natural person inside such a table (owner, inspector, contact person, officer
   name) is personal (`full_name`), and a person's direct phone or e-mail is personal.
6. **Keys and codes.** Surrogate keys of records about people: `username_or_account` (or
   `employee_id` for staff, `medical_record_number` for patients); keys of anything else and
   status codes, categories, flags: `internal_reference`. Case or report numbers of events of
   one person (an arrest or crash report number): `internal_reference` unless the table is
   clinical (then `medical_record_number`) or criminal (then `criminal_record` is reserved for
   the offence facts, the number stays `internal_reference`).
7. **Locations of personal events.** The address or coordinates of a person's home, or of an
   event in a person's record (an arrest, a crash, a 911 call), are personal
   (`street_address`, `geolocation`, `city_region`, `postal_code`); a district or region used
   only as a grouping of an aggregate is `public_info`. Business and facility addresses are
   `public_info`.
8. **Dates.** Birth dates are `date_of_birth`; dates of a person's clinical event are
   `health_condition`; other dates are `timestamp` (non-personal).
9. **Free text.** Text about people (complaints, case narratives, notes) is
   `free_text_personal` (personal), sensitive when it carries health or criminal content.
   Descriptions of things are non-personal.
10. **When unsure**, choose the reading a careful privacy reviewer would defend from the
    evidence shown, set `confidence=low`, and do not use `unknown`.

## Output

One line per input row, tab-separated: `id`, `type`, `pdpl`, `flags` (comma-separated or
empty), `confidence`, `note` (a few words, optional). `pdpl` must agree with the type: a
personal type is personal unless it carries a sensitive flag; a sensitive type is sensitive;
a non-personal type is non-personal.
