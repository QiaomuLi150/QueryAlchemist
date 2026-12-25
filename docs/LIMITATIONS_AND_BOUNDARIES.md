# Limitations and boundaries of the frozen V1.2.1

This page holds the detailed statements that the README summarizes: the case that shaped the design, the ten known limitations of the frozen application, and the precise wording of the authorization boundary. They are disclosed, not fixed, because the application is frozen at the evaluated commit. The application's own list of limitations is in [`guide/LIMITATIONS.md`](guide/LIMITATIONS.md); security-specific limits are in [`guide/SECURITY.md`](guide/SECURITY.md).

## The case that shaped the design: verified, and still wrong

A user asked for a column "as amt_annuity divided by amt_income_total (ratio, using division)". The application's plan recorded that quote and a definition that says "divided by", but set the operator to *product*; its own requirement check marked the request implemented; the application then reported "Extracted 3,994 rows. It is the whole result. 13 of 13 checks passed. Verification: 2 computed by reviewed operators from the definitions in the plan (tested against an independent reference, not recomputed now). Those definitions are what you confirmed; the checks do not show that they match what you meant." and published the dataset of 3,994 rows. The plan vocabulary of this version has no per-row quotient, and the verifier checks computation against the plan, never the plan against the words. The same defect appeared in an earlier independent workload and again in both concurrency replays. It is disclosed, not fixed, because the application is frozen. [Article 4](https://qiaomuli150.github.io/QueryAlchemist/04-versioned-intent-contracts.html) analyses it.

## Known limitations of the frozen V1.2.1 (disclosed, not fixed)

1. A derived-column operator is not checked against its definition, and there is no row-level quotient: a ratio was published as a difference (V2F-02) and as a product (EP1-D02).
2. A clarification about "recent" could deadlock (two grounded answers did not match the slot's lexical patterns).
3. A signed divisor on a past-time column is negated twice, so a correct age or tenure column is withheld by the sign check.
4. A validator crashed on a descriptive plan with no target (the dataset was withheld).
5. A population rule that mentions the outcome could be read as an instruction to leave the outcome out.
6. After options are shown, a prose reply is discarded and replaced by a generic limitation.
7. The capability and ambiguity gates are lexical; some phrasings are missed.
8. There is no service-wide admission control: overload appears as latency, not as rejection. A per-engine limiter on database statements exists (default 4 slots, a 30 s wait, then a "busy" error); it does not bound whole consultations, model calls, probe reads, queue depth or other processes, adds no rate limiting or backpressure, and was not binding in the recorded tests ([details](PRODUCTION_READINESS.md#21-the-local-concurrency-limiter-exactly)).
9. The planner receives every authorized table; an earlier version crossed its character budget at 40 to 70 tables (not re-measured here).
10. Session start performs about 47 bounded value-sampling reads per session, outside the approval gate.

Observed in the sealed evaluation: three plan-validation rejections with no repair path in an unassisted run, a requirement check that misread a negated phrase, and generic refusals for unsupported requests.

## Authorization boundary (precise wording)

The user's dataset query runs once, as the exact statement approved, by a read-only role; the application's verification reads follow. Outside that gate the application documents catalogue introspection, plan-only checks and the bounded distinct-value sampling at session start. In every recorded audit there were zero unauthorized analytical reads after session start. The concurrency audit reconciles reads wave by wave (pooled), so it does not show per-principal isolation. This is mediation inside the application backed by the database role, not a sandbox.

## What "independent" means in the evaluation

The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, the held-out references, the comparator specification and the scoring were authored and sealed before execution, and the application's developers never saw the references. They are not human peer review, and they are not independent third-party replication of the experiments. The full methodology, uncertainty, unsuccessful attempts and threats to validity are in [`evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`](evaluation/COMPREHENSIVE_EVALUATION_REPORT.md).

## Update (v1.3.0, 2026-12-23)

This page describes the frozen V1.2.1 and is unchanged. Since then the first limitation has been narrowed, not removed: `check_plan` (`nl2sql/consultant/consultant.py`) now stops a row-level column of two or more sources whose own quoted words contain a strong division word (divided by, divide, division, quotient, ratio, " / ") unless the divisor is a numeric constant, instead of letting the model substitute another operator. There is still no row-level quotient, and the other operators are still not checked against their words. The regression tests (`tests/test_operator_guard.py`) replay the recorded EP1-D02 column; the V2F-02 test is a labelled reconstruction, because that case's receipt is not shipped. Pull request: [https://github.com/QiaomuLi150/QueryAlchemist/pull/5](https://github.com/QiaomuLi150/QueryAlchemist/pull/5).

In the 308-case question-bank run on v1.3.0 (as first scored) the consultant stopped on 20 of 25 division-word cases and was correct in 1, against 15 and 17 for direct SQL: most of those stops came from the compiler and the plan check rather than the guard, and the missing quotient operator is the largest single source of missed answers ([question-bank evaluation](evaluation/QUESTION_BANK_EVALUATION_V130.md)).
