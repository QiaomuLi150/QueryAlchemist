# D1: one consultation to a verified, exported modeling dataset

SCRIPTED model; synthetic 3,300-applicant fixture; frozen V1.2.1. The proposal below is fixed; what is shown is the application's own plan check, SQL compilation, approval gate, verification and export.

**User request:** Build me a modeling dataset for cash-loan applicants with a known outcome: income plus how many bureau credits and previous applications each has, how many were approved, and how many instalments are on file.

## 1. Typed plan accepted by the application

| column | aggregation | sources |
|---|---|---|
| amt_income_total | other | hc.application.amt_income_total |
| bureau_credits | count | hc.bureau.sk_id_bureau |
| bureau_total | sum | hc.bureau.amt_credit_sum |
| prev_apps | count | hc.previous_application.sk_id_prev |
| prev_approved | count | hc.previous_application.sk_id_prev |
| instalments | count | hc.installments_payments.num_instalment_number |

Population: `name_contract_type = 'Cash loans' AND target IS NOT NULL`; grain: applicant; target: `hc.application.target`

## 2. SQL the user is asked to approve (state before approval: `awaiting_approval`; no rows of the dataset have been read yet; only catalogue introspection, plan-only checks and the documented session-start value sampling have run)

```sql
SELECT a.sk_id_curr, a.target, a.amt_income_total AS amt_income_total, CASE WHEN f1.present IS NULL THEN 0 ELSE f1.v END AS bureau_credits, CASE WHEN f2.present IS NULL THEN NULL ELSE f2.v END AS bureau_total, CASE WHEN f3.present IS NULL THEN 0 ELSE f3.v END AS prev_apps, CASE WHEN f4.present IS NULL THEN 0 ELSE f4.v END AS prev_approved, CASE WHEN f5.present IS NULL THEN 0 ELSE f5.v END AS instalments FROM (SELECT * FROM hc.application WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) AS a LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_bureau) AS v FROM hc.bureau AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) GROUP BY x.sk_id_curr) AS f1 ON f1.k = a.sk_id_curr LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, sum(x.amt_credit_sum) AS v FROM hc.bureau AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) GROUP BY x.sk_id_curr) AS f2 ON f2.k = a.sk_id_curr LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_prev) AS v FROM hc.previous_application AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) GROUP BY x.sk_id_curr) AS f3 ON f3.k = a.sk_id_curr LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.sk_id_prev) AS v FROM hc.previous_application AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) AND x.name_contract_status = 'Approved' GROUP BY x.sk_id_curr) AS f4 ON f4.k = a.sk_id_curr LEFT JOIN (SELECT x.sk_id_curr AS k, 1 AS present, count(x.num_instalment_number) AS v FROM hc.installments_payments AS x WHERE x.sk_id_curr IN (SELECT a.sk_id_curr FROM hc.application AS a WHERE name_contract_type = 'Cash loans' AND target IS NOT NULL) GROUP BY x.sk_id_curr) AS f5 ON f5.k = a.sk_id_curr
```

## 3. After approval (result: `published`)

Verification: ok = True, computation = reviewed_operators

| check | status |
|---|---|
| complete_result | pass |
| required_columns | pass |
| entity_grain | pass |
| population | pass |
| sample_size | pass |
| missing_values | pass |
| target | pass |
| source_values | pass |
| target_derivation | pass |
| timing | warn |
| feature_lineage | pass |
| value_ranges | pass |
| reviewed_operator | pass |
| sql_logic | pass |

## 4. Delivered dataset: 2709 rows x 8 columns

| sk_id_curr | target | amt_income_total | bureau_credits | bureau_total | prev_apps | prev_approved | instalments |
|---|---|---|---|---|---|---|---|
| 100000 | 0 | 111600.0 | 2 | 283600.0 | 1 | 0 | 0 |
| 100001 | 0 | 240800.0 | 0 | None | 3 | 3 | 14 |
| 100002 | 0 | 130400.0 | 7 | 994100.0 | 1 | 1 | 4 |
| 100003 | 0 | 169800.0 | 7 | 932900.0 | 1 | 0 | 0 |
| 100004 | 0 | 148700.0 | 7 | 2022400.0 | 3 | 1 | 4 |

## 5. Export contents

- `dataset.csv` (94,772 bytes)
- `query.sql` (2,010 bytes)
- `specification.json` (about 31,000 bytes; the exact size varies by a few bytes between runs because the file records timestamps and stage timings)

Model calls in this scripted run: 3 (all scripted).
