# D4: a wrong dataset is withheld, not published

SCRIPTED model-written SQL (the governed model-SQL path, not the reviewed operators). The scripted SQL **omits the population rule** the plan promised (`target IS NOT NULL`).

```sql
SELECT a.sk_id_curr, a.target, a.amt_income_total, a.amt_credit, a.days_birth, a.ext_source_2, a.name_education_type FROM hc.application a WHERE a.name_contract_type = 'Cash loans'
```

**Application action after approval:** `unverified`; datasets published: 0

**What the user sees:**

> **How it is computed:** the reviewed operators do not cover computation by the reviewed operators is switched off. So the SQL below was **written by the model**; after it runs, every column is checked against its definition, and the result is withheld if any column cannot be.
> The query ran, but its result could not be delivered (failed validation). It failed these checks: population: 0 applicants of the population are missing and 279 rows are outside it; target: 291 positive of 2,988 rows (9.7%); 279 unknown outcomes. I have **withheld it entirely**: nothing from it was kept, shown, exported or delivered. No dataset is active.

**What you can do:**
- This result came from model-written SQL, which is checked against the definitions after it runs; a definition the reviewed operators compute is certified without that step
- Your plan is unchanged: tell me what to chan


