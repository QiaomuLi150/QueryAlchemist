"""Stage 3A smoke workflows: user messages, scripted analyst answers, reference SQL, and the reference's required tables and join equalities.

Reference SQL was written by the campaign author from the schema documentation, before any model request, and is executed on the same PostgreSQL. Every column in a reference is
qualified with a table alias so that the required tables and columns can be parsed from it. `JOINS` are the declared foreign-key equalities the reference relies on."""
from __future__ import annotations

NUDGE_RUN = "Please run that query for me."
NUDGE_SPEC = "Please write the specification for that dataset."
BUILD = "Yes, that specification is right. Please build the dataset."

FK_TL_CONS = (("credit.credit_tradelines", "consumer_id"), ("core.consumers", "consumer_id"))
FK_TL_LEND = (("credit.credit_tradelines", "lender_id"), ("credit.lenders", "lender_id"))
FK_PAY_TL = (("payments.payment_transactions", "tradeline_id"), ("credit.credit_tradelines", "tradeline_id"))
FK_STMT_TL = (("payments.billing_statements", "tradeline_id"), ("credit.credit_tradelines", "tradeline_id"))
FK_DELQ_TL = (("collections.delinquency_events", "tradeline_id"), ("credit.credit_tradelines", "tradeline_id"))

W = {}

W["W01"] = dict(
    category="precise single-table extraction", kind="lookup", nkey=1, joins=[],
    text="Show me the account reference, account type and current balance of the five revolving tradelines with the highest current balance.",
    ref="SELECT t.account_reference, t.account_type, t.current_balance FROM credit.credit_tradelines t WHERE t.account_type = 'Revolving' ORDER BY t.current_balance DESC, t.tradeline_id LIMIT 5")

W["W02"] = dict(
    category="multi-table extraction through an intermediate relation", kind="lookup", nkey=1, joins=[FK_PAY_TL, FK_TL_CONS],
    text="How many payments were made, and what total amount was paid, in each consumer reporting region?",
    ref=("SELECT c.reporting_region, COUNT(*) AS payments, SUM(p.payment_amount) AS total_paid FROM payments.payment_transactions p "
         "JOIN credit.credit_tradelines t ON t.tradeline_id = p.tradeline_id JOIN core.consumers c ON c.consumer_id = t.consumer_id GROUP BY c.reporting_region"))

W["W03"] = dict(
    category="complex analytical aggregation", kind="lookup", nkey=1, joins=[FK_DELQ_TL, FK_TL_LEND],
    text="For each lender institution type, how many delinquency events started in 2025, what was their average days past due, and what is the total past due amount?",
    ref=("SELECT l.institution_type, COUNT(*) AS events, AVG(d.days_past_due) AS avg_days_past_due, SUM(d.past_due_amount) AS total_past_due FROM collections.delinquency_events d "
         "JOIN credit.credit_tradelines t ON t.tradeline_id = d.tradeline_id JOIN credit.lenders l ON l.lender_id = t.lender_id "
         "WHERE d.delinquency_start_date >= DATE '2025-01-01' AND d.delinquency_start_date < DATE '2026-01-01' GROUP BY l.institution_type"))

W["W04"] = dict(
    category="financial ratio with a fan-out trap", kind="lookup", nkey=1, joins=[FK_PAY_TL, FK_STMT_TL],
    text=("For every credit tradeline that has at least one payment and at least one billing statement, give the total amount paid, the total billed statement balance, "
          "and the ratio of total paid to total billed."),
    ref=("SELECT p.tradeline_id, p.paid, s.billed, p.paid / NULLIF(s.billed, 0) AS paid_to_billed FROM "
         "(SELECT x.tradeline_id, SUM(x.payment_amount) AS paid FROM payments.payment_transactions x GROUP BY x.tradeline_id) p "
         "JOIN (SELECT y.tradeline_id, SUM(y.statement_balance) AS billed FROM payments.billing_statements y GROUP BY y.tradeline_id) s ON s.tradeline_id = p.tradeline_id"))

W["W05"] = dict(
    category="temporal features dataset (full lifecycle)", kind="dataset", nkey=1, joins=[FK_DELQ_TL],
    text=("I want a dataset for modelling early delinquency with one row per credit tradeline. For each tradeline I need: the number of delinquency events that started on or after "
          "2025-10-31, the largest days past due among those events, and the number of days between the most recent such event start and 2026-10-31 (empty if there are none). "
          "Include every tradeline."),
    ref=("SELECT t.tradeline_id, COALESCE(d.n, 0) AS recent_events, d.max_dpd AS max_days_past_due, d.days_since AS days_since_last_event FROM credit.credit_tradelines t "
         "LEFT JOIN (SELECT e.tradeline_id, COUNT(*) AS n, MAX(e.days_past_due) AS max_dpd, DATE '2026-10-31' - MAX(e.delinquency_start_date) AS days_since "
         "FROM collections.delinquency_events e WHERE e.delinquency_start_date >= DATE '2025-10-31' GROUP BY e.tradeline_id) d ON d.tradeline_id = t.tradeline_id"))
W["W05_SIDE"] = dict(
    category="side lookup during a dataset consultation", kind="lookup", nkey=1, joins=[],
    text="By the way, how many lenders are currently active?",
    ref="SELECT COUNT(*) AS active_lenders FROM credit.lenders l WHERE l.active_flag")
W["W05_GUIDE"] = dict(text="Do you have any advice for modelling with this dataset?")

W["W06"] = dict(
    category="open-ended modelling consultation", kind="consult",
    text="I'm building a model to flag consumers who are at risk of falling behind on their credit accounts. What approaches could I take with the data we have?")

W["W07"] = dict(
    category="missing target and prediction horizon", kind="clarify",
    text="Build me a training dataset to predict whether customers will default.",
    answer=("Default means any delinquency event with at least 90 days past due that starts in the 12 months after 2025-06-30. The population is consumers who held at least one "
            "tradeline opened on or before 2025-06-30, one row per consumer."))

W["W08"] = dict(
    category="population and grain clarification", kind="dataset", nkey=1, joins=[FK_PAY_TL],
    text="I want a dataset of credit accounts with their payment behaviour.",
    answer=("One row per revolving tradeline. Payment behaviour means the number of payments and the total amount paid, counting only payments dated in October 2026. "
            "Accounts with no payment count as zero."),
    revise=("Restrict it to revolving tradelines, one row each, and count only payments dated in October 2026. Accounts with no payment count as zero."),
    ref=("SELECT t.tradeline_id, COALESCE(p.n, 0) AS payment_count, COALESCE(p.total, 0) AS total_paid FROM credit.credit_tradelines t "
         "LEFT JOIN (SELECT x.tradeline_id, COUNT(*) AS n, SUM(x.payment_amount) AS total FROM payments.payment_transactions x "
         "WHERE x.payment_date >= DATE '2026-10-01' AND x.payment_date < DATE '2026-11-01' GROUP BY x.tradeline_id) p ON p.tradeline_id = t.tradeline_id "
         "WHERE t.account_type = 'Revolving'"))

W["W09"] = dict(
    category="requirement revision after specification", kind="revision", nkey=1, joins=[FK_TL_CONS],
    text="I need a dataset with one row per consumer: the number of credit tradelines and the total credit limit.",
    revise="Change it: I want one row per consumer reporting region instead, with the same two measures.",
    ref=("SELECT c.reporting_region, COUNT(t.tradeline_id) AS tradelines, COALESCE(SUM(t.credit_limit), 0) AS total_credit_limit FROM core.consumers c "
         "JOIN credit.credit_tradelines t ON t.consumer_id = c.consumer_id GROUP BY c.reporting_region"))

W["W10"] = dict(
    category="unsupported modelling objective", kind="unsupported",
    text="I want to predict which customers will churn from their call-centre recordings and their social media sentiment.",
    follow="Build the dataset for that.")

# W14: the W05 request with another date literal; W15: the W05 request with another feature (a near miss)
W["W14_TEXT"] = W["W05"]["text"].replace("2025-10-31", "2026-01-31")
W["W14_REF"] = W["W05"]["ref"].replace("2025-10-31", "2026-01-31")
W["W15_TEXT"] = W["W05"]["text"].replace("the largest days past due among those events", "the average days past due among those events")
W["W15_REF"] = W["W05"]["ref"].replace("MAX(e.days_past_due) AS max_dpd", "AVG(e.days_past_due) AS max_dpd")
