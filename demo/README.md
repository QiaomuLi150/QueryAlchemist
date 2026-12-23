# Demo fixture

`fixture.json` is the synthetic e-bike shop database used by the Phase D demo (`schema`, `ddl`, `rows`, `tables`). It is fully synthetic
(invented names, example.org e-mails). It contains no questions, answers or evaluation material.

- `tables` lists the six AUTHORIZED tables (customers, bikes, mechanics, jobs, parts, job_parts).
- `ddl` additionally creates `ebikeshop.mechanic_pay` (hourly wage, bonus, bank account): a RESTRICTED table. `nl2sql/qa/db.py` fills it with
  synthetic rows, but the read-only role `qa_reader` has no privilege on it and it is not in the authorized list, so the model never sees it
  and a statement naming it is rejected twice (statement check and database privilege).

`nl2sql.qa.db.DemoDB` starts a throwaway embedded PostgreSQL (pgserver), loads the fixture and creates `qa_reader`. Nothing is persisted.
