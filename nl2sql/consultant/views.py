"""Verified derived views for the three traps in this data. Definitions were checked against the records (docs/m22_2/VIEWS.md).

  hc.instalment             one row per instalment obligation (loan, calendar version, number), part payments aggregated
  hc.bureau_credit_history  one row per external credit with its monthly history summarised; unknown stays empty, not 0
  hc.applicant_history      one row per applicant: which histories exist, so "no history" is never read as "never happened"

They are ordinary views with security_barrier and security_invoker: a caller can read through them only what it can read directly, and
they are granted SELECT only. PostgreSQL gives views no primary key; the keys below are logical keys, declared in semantics.json and
verified against the data by `check_keys`.

    python -m nl2sql.consultant.views --admin-dsn DSN          # create or replace them in an existing database
"""
from __future__ import annotations

import argparse
import hashlib

import psycopg
import sqlglot
from sqlglot import expressions as exp

# What was KNOWN before the application: an instalment due on or after the application day is not history, and a payment made on or after it had not been made yet
# (an instalment whose payments all came later is, as of the application, one with no payment recorded). A payment that crosses the application date is counted
# only up to it. In the sample no row is dated on or after the application, so the figures are unchanged there.
# A payment can be recorded on several calendar versions of the same instalment number. In the sample, 5,635 of 5,658 such cases carry
# amounts due that add up exactly to that one payment: the versions are parts of one instalment. Each repeated payment record is therefore
# split across its versions in proportion to their amounts due, so that summing amt_paid counts every real payment once.
# Identical records within ONE version are separate payments and are all counted.
_INSTALMENT = """
WITH record AS (
    SELECT sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number, days_instalment, amt_instalment,
           CASE WHEN days_entry_payment < 0 THEN days_entry_payment END AS days_entry_payment,
           CASE WHEN days_entry_payment < 0 THEN amt_payment END AS amt_payment,
           row_number() OVER (PARTITION BY sk_id_curr, sk_id_prev, num_instalment_number, num_instalment_version, days_entry_payment, amt_payment) AS occurrence
    FROM hc.installments_payments
    WHERE days_instalment < 0
),
payment AS (
    SELECT sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number, days_instalment, amt_instalment, days_entry_payment,
           CASE WHEN count(*) OVER same = 1 THEN amt_payment
                ELSE amt_payment * COALESCE(amt_instalment / NULLIF(sum(amt_instalment) OVER same, 0), 1.0 / count(*) OVER same)
           END AS paid
    FROM record
    WINDOW same AS (PARTITION BY sk_id_curr, sk_id_prev, num_instalment_number, days_entry_payment, amt_payment, occurrence)
)
SELECT sk_id_curr,
       sk_id_prev,
       num_instalment_version,
       num_instalment_number,
       max(days_instalment) AS days_instalment,
       -max(days_instalment) AS due_days_before_application,
       max(amt_instalment) AS amt_due,
       COALESCE(sum(paid), 0) AS amt_paid,
       GREATEST(round((max(amt_instalment) - COALESCE(sum(paid), 0))::numeric, 2), 0)::double precision AS amt_outstanding,
       count(days_entry_payment)::integer AS n_payments,
       (count(days_entry_payment) > 0)::integer AS has_payment_record,
       min(days_entry_payment) AS first_payment_day,
       max(days_entry_payment) AS last_payment_day,
       max(days_entry_payment) - max(days_instalment) AS days_late,
       CASE WHEN count(days_entry_payment) = 0 THEN NULL
            ELSE (max(days_entry_payment) > max(days_instalment))::integer END AS is_late
FROM payment
GROUP BY sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number
"""

_BUREAU_CREDIT_HISTORY = """
SELECT b.sk_id_bureau,
       b.sk_id_curr,
       b.credit_type,
       b.credit_active,
       b.days_credit,
       b.days_credit_update,
       (b.days_credit_update >= 0)::integer AS updated_on_or_after_application,
       (m.sk_id_bureau IS NOT NULL)::integer AS has_monthly_history,
       COALESCE(m.n_months, 0) AS n_months,
       m.earliest_month,
       m.latest_month,
       (m.latest_month = 0)::integer AS includes_application_month,
       m.n_months_past_due,
       m.n_months_no_dpd,
       m.n_months_closed,
       m.n_months_unknown,
       CASE WHEN m.n_months_past_due > 0 THEN 1 WHEN m.n_months_no_dpd > 0 THEN 0 END AS ever_past_due,
       m.worst_status
FROM hc.bureau b
LEFT JOIN (
    SELECT sk_id_bureau,
           count(*)::integer AS n_months,
           min(months_balance) AS earliest_month,
           max(months_balance) AS latest_month,
           count(*) FILTER (WHERE status IN ('1','2','3','4','5'))::integer AS n_months_past_due,
           count(*) FILTER (WHERE status = '0')::integer AS n_months_no_dpd,
           count(*) FILTER (WHERE status = 'C')::integer AS n_months_closed,
           count(*) FILTER (WHERE status = 'X')::integer AS n_months_unknown,
           max(status::integer) FILTER (WHERE status IN ('0','1','2','3','4','5')) AS worst_status
    FROM hc.bureau_balance
    GROUP BY sk_id_bureau
) m ON m.sk_id_bureau = b.sk_id_bureau
"""

_APPLICANT_HISTORY = """
SELECT a.sk_id_curr,
       (b.sk_id_curr IS NOT NULL)::integer AS has_bureau_credits,
       COALESCE(b.n, 0) AS n_bureau_credits,
       b.latest_days_credit_update,
       EXISTS (SELECT 1 FROM hc.bureau x JOIN hc.bureau_balance y ON y.sk_id_bureau = x.sk_id_bureau
               WHERE x.sk_id_curr = a.sk_id_curr)::integer AS has_bureau_monthly_history,
       (p.sk_id_curr IS NOT NULL)::integer AS has_previous_applications,
       COALESCE(p.n, 0) AS n_previous_applications,
       (i.sk_id_curr IS NOT NULL)::integer AS has_instalment_history,
       i.n AS n_instalments,
       i.n_late AS n_instalments_late,
       i.latest_due_day AS latest_instalment_day,
       EXISTS (SELECT 1 FROM hc.credit_card_balance c WHERE c.sk_id_curr = a.sk_id_curr)::integer AS has_card_history,
       EXISTS (SELECT 1 FROM hc.pos_cash_balance s WHERE s.sk_id_curr = a.sk_id_curr)::integer AS has_pos_cash_history
FROM hc.application a
LEFT JOIN (SELECT sk_id_curr, count(*)::integer AS n, max(days_credit_update) AS latest_days_credit_update
           FROM hc.bureau GROUP BY sk_id_curr) b ON b.sk_id_curr = a.sk_id_curr
LEFT JOIN (SELECT sk_id_curr, count(*)::integer AS n FROM hc.previous_application GROUP BY sk_id_curr) p ON p.sk_id_curr = a.sk_id_curr
LEFT JOIN (SELECT sk_id_curr, count(*)::integer AS n, count(*) FILTER (WHERE late)::integer AS n_late, max(due_day) AS latest_due_day
           FROM (SELECT sk_id_curr, bool_or(days_entry_payment < 0 AND days_entry_payment > days_instalment) AS late, max(days_instalment) AS due_day
                 FROM hc.installments_payments
                 WHERE days_instalment < 0
                 GROUP BY sk_id_curr, sk_id_prev, num_instalment_version, num_instalment_number) one
           GROUP BY sk_id_curr) i ON i.sk_id_curr = a.sk_id_curr
"""

VIEWS = {"hc.instalment": _INSTALMENT, "hc.bureau_credit_history": _BUREAU_CREDIT_HISTORY, "hc.applicant_history": _APPLICANT_HISTORY}
# which base tables each view reads: authorization, timing and coverage are always judged on these
BASES = {"hc.instalment": ["hc.installments_payments"], "hc.bureau_credit_history": ["hc.bureau", "hc.bureau_balance"],
         "hc.applicant_history": ["hc.application", "hc.bureau", "hc.bureau_balance", "hc.previous_application", "hc.installments_payments",
                                  "hc.credit_card_balance", "hc.pos_cash_balance"]}
# applicant_history combines seven tables; which of them matter depends on the columns a query takes from it
_I, _B = ["hc.installments_payments"], ["hc.bureau"]
COLUMN_BASES = {"hc.applicant_history": {
    "has_bureau_credits": _B, "n_bureau_credits": _B, "latest_days_credit_update": _B, "has_bureau_monthly_history": ["hc.bureau", "hc.bureau_balance"],
    "has_previous_applications": ["hc.previous_application"], "n_previous_applications": ["hc.previous_application"],
    "has_instalment_history": _I, "n_instalments": _I, "n_instalments_late": _I, "latest_instalment_day": _I,
    "has_card_history": ["hc.credit_card_balance"], "has_pos_cash_history": ["hc.pos_cash_balance"], "sk_id_curr": ["hc.application"]}}
KEYS = {"hc.instalment": ["sk_id_prev", "num_instalment_version", "num_instalment_number"], "hc.bureau_credit_history": ["sk_id_bureau"],
        "hc.applicant_history": ["sk_id_curr"]}


def _stamp(body: str) -> str:
    return "qa-view:" + hashlib.sha256(body.encode()).hexdigest()[:16]


def create(admin_dsn: str, reader: str) -> None:
    with psycopg.connect(admin_dsn) as c:
        for name, body in VIEWS.items():
            c.execute(f"DROP VIEW IF EXISTS {name}")
            c.execute(f"CREATE VIEW {name} WITH (security_barrier = true, security_invoker = true) AS {body}")
            c.execute(f"COMMENT ON VIEW {name} IS '{_stamp(body)}'")
            c.execute(f"REVOKE ALL ON {name} FROM PUBLIC")
            c.execute(f"GRANT SELECT ON {name} TO {reader}")


def outdated(admin_dsn: str) -> list[str]:
    """Views that are missing or were created from an older definition."""
    with psycopg.connect(admin_dsn) as c:
        return [n for n, body in VIEWS.items()
                if c.execute("SELECT obj_description(to_regclass(%s), 'pg_class')", (n,)).fetchone()[0] != _stamp(body)]


def bases_needed(sql: str) -> set[str] | None:
    """The base tables the result of this query can depend on, or None if it cannot be parsed. Over-includes rather than misses: any
    column name that matches counts, and `SELECT *` takes everything."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return None
    names = {c.name.lower() for c in tree.find_all(exp.Column)}
    star = any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
               for s in tree.find_all(exp.Select) for e in s.expressions)
    out: set[str] = set()
    for t in tree.find_all(exp.Table):
        name = f"{t.db}.{t.name}"
        if not t.db:
            continue
        if name in COLUMN_BASES and not star:
            out |= {"hc.application"} | {b for col, bases in COLUMN_BASES[name].items() if col in names for b in bases}
        elif name in VIEWS:
            out |= set(BASES[name])
        else:
            out.add(name)
    return out


def expand(sql: str) -> str:
    """The same query with each of these views replaced by its definition, so that lineage, leakage and timing checks see the base
    tables and columns the query really reads. Returns the SQL unchanged when it uses no view or cannot be parsed."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return sql
    hits = [t for t in tree.find_all(exp.Table) if f"{t.db}.{t.name}" in VIEWS]
    for t in hits:
        body = sqlglot.parse_one(VIEWS[f"{t.db}.{t.name}"], read="postgres")
        t.replace(exp.Subquery(this=body, alias=exp.TableAlias(this=exp.to_identifier(t.alias or t.name))))
    return tree.sql(dialect="postgres") if hits else sql


def check_keys(dsn: str) -> dict[str, tuple[int, int]]:
    """{view: (rows, distinct logical keys)}. A logical key holds only if the two are equal."""
    out = {}
    with psycopg.connect(dsn, options="-c default_transaction_read_only=on") as c:
        for name, key in KEYS.items():
            out[name] = tuple(c.execute(f"SELECT count(*), count(DISTINCT ({', '.join(key)})) FROM {name}").fetchone())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--admin-dsn", required=True)
    ap.add_argument("--reader", default="qa_reader")
    a = ap.parse_args()
    create(a.admin_dsn, a.reader)
    print(check_keys(a.admin_dsn))


if __name__ == "__main__":
    main()
