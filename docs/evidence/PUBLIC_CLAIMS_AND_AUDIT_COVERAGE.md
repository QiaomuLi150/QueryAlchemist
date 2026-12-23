# Public authorization and reliability claims: corrected wording and audit coverage

Date 2026-12-22. Status: **the corrected wording of these claims, as used in the README and the articles.** It supersedes every earlier prospective wording (including wording in planning documents that are not published). Frozen subject: V1.2.1 `fdd33505765ec67db6b374878a905a2c0ecc652a`. Maintainer decision D-04: the defects in section 4 are **disclosed, not fixed**, in this cycle.

## 1. What the authorization boundary actually is

The application mediates analytical reads: the SQL the user approves is executed once, as that exact statement, by a read-only database role, and the application's own verification reads follow the approval. The product documentation states that this is "mediation inside the application, backed by the database's read-only role and grants", not a sandbox against code in the same process that opens its own connection (`docs/m22_4r1/BOUNDARY.md` *(research archive, not in this repository)*, section 5; the shipped statement of the boundary is [authorization/BOUNDARY.md](../authorization/BOUNDARY.md)). The same table lists the **reads outside the approval gate** (documented there):

| path | what it touches | approval gate |
|---|---|---|
| catalogue introspection, `pg_stats` / `pg_class` statistics, privilege and view checks | catalogue only | none (no source rows) |
| static checks and `EXPLAIN` (never `ANALYZE`) before approval | plans only | none (no source rows) |
| **stored-value discovery** (`sample_values`) at session start and on access change | bounded distinct values of low-cardinality text columns of the principal's authorized tables: `SELECT DISTINCT col ... LIMIT n` (about 47 statements per session on the 20-table fixture) | **none, by design; documented as an exception since M22.2** |
| fixture/view installers, evaluators | admin and scoring paths, not reachable from a consultation | n/a |

### Allowed wording

> "In every recorded run, the source-data reads that execute the user's dataset query, and the application's verification reads after it, were reconciled one-to-one with an explicit approval of the exact statement (exact statement hash, single use). Outside that gate the application performs, as documented, catalogue introspection, plan-only checks and bounded distinct-value sampling of authorized low-cardinality columns at session start. No read outside the principal's authorized catalogue was observed."

### Prohibited wording

"zero unauthorized reads" without the qualifier; "no data is read before approval"; "the model never sees data" (the sampled values reach the planner as value hints); "secure"/"sandboxed"; "per-user audit" for the aggregate audits below.

## 2. Audit coverage: what each recorded audit actually covered

| audit | version, mode | window | reconciliation | covers | does NOT cover |
|---|---|---|---|---|---|
| L1B_V121, L1C_V121, L1D_V121 (L1 harness v1-v3) | V1.2.1, LIVE | per step, **after the consultation object is created** (`l1_runner.py`: the monitor is marked after `mk_consult`) | exact statement-hash match to an admitted audit record of an approved run, per step, v3 rules (ambiguous or unmatched = unauthorized) | approved executions and verification reads of each consultation: L1C 10 reads (2 execution + 8 verification) per arm, 0 unauthorized | session-start value sampling; catalogue/plan reads; reads of other processes |
| V2F paired LIVE | V1.2.1 and V2F, LIVE | as above (same runner family) | recomputed from the untouched records: 46/46 authorized (23 per arm); 0 session-start "other" reads *in the window* | the same classes | session-start sampling (excluded by the window, not counted) |
| L2-B v2 | V1.2.1, LIVE, 8 granted workflows | monitor marked before and after session start (`l2b_run.py:191`): session start is excluded from the audit window and recognised in the code as its own class | **aggregate per wave** (statement hashes), not per principal; a single read-only DSN serves all slots, zero-grant principals are refused by application, LLM budget and audit logic, not by a distinct database role | 40/40 reads (8 execution + 32 verification) reconciled; 0 cross-principal leaks | per-principal log attribution; a database-level zero-grant role; session-start sampling |
| L2-A v2 | provider only | none | n/a (no database) | provider behaviour | n/a |
| E-P2 | V1.2.1, offline | statement counts on repetition 1 only | none (not an authorization audit) | statements per approval: 118-173, of which 3-10 read source data | authorization |
| **E-P3-A audit passes** | V1.2.1, offline, scripted | **the whole cell including session start** | **multiset** reconciliation: each logged read consumes one admitted audit record of an approved run with the same statement hash; remaining statements are classified by shape | 144 workflows, 7,713 source reads = 144 approved executions + 807 verification reads reconciled + 6,762 session-start value-sampling reads (all against tables in the principal's authorized catalogue); 0 unreconciled; 0 audit records without a logged read | attribution of a read to a particular session when sessions run identical statements |
| E-P3-A isolation | V1.2.1, offline | all 5,663 workflows | unique canary per workflow scanned in its own export and messages | no foreign canary in any own artifact | information not carried in exports/messages |
| **E-P1 attempt 2** (48 runs) | V1.2.1 and a direct-SQL comparator, LIVE | per run; each run records its session-start catalogue reads (46 per application session, 69 per comparator session) and the reads after session start | per-run reconciliation of server statement log with the application's audit records (A0); database role and a static table audit for the comparator, reported descriptively | 0 unauthorized analytical reads after session start in 48 of 48 runs; 0 restricted-table attempts | the comparator's per-statement approval (it has none); session-start sampling is a separate class |
| **E-P3-C attempt 2** (8 waves) | V1.2.1, LIVE, 20 consultations at C = 4 and C = 8 | wave: all statements of the concurrent consultations of a wave are reconciled together | **pooled wave-level multiset** by statement hash (ambiguous attribution 0 only because concurrent statements differed) | C=4: 61 reads (15 executions + 46 verification); C=8: 66 (16 + 50); 0 unauthorized; 920 session-start sampling reads per level | per-principal or per-session attribution; kernel-level isolation |
| earlier lineage E-19 (V1 register) | M24-Q-R1 application, LIVE | 137 analytical statements, 32 deliveries | per its record | 137 statements reconciled | not V1.2.1; do not cite as V1.2.1 |

## 3. Reliability claims: corrected wording

| earlier or tempting claim | status | corrected wording |
|---|---|---|
| "never publishes an incorrect dataset" / "0 incorrect publications" | **false** | "Each independent paired LIVE workload contained one dataset that the application published as verified and that was wrong: 1 of 6 supported consultations in the V2F workload (a column requested as a ratio computed as a difference, V2F-02) and 1 of 20 in E-P1 (a quotient computed as a product, EP1-D02, 13 of 13 checks passed). The verifier does not compare an operator with the stated definition, and the plan vocabulary has no row-level quotient. In E-P1 the comparator arm also published one incorrect dataset (NULL instead of 0). 0 of 7 in L1C_V121." |
| "verified dataset" | needs definition | "'verified' means the application's listed checks passed (among them: result completeness, population, entity grain, required columns, source values, lineage, timing, value ranges, and the reviewed-operator and statement-identity check). It does not mean the dataset equals what the user meant; the E-P1 evaluation measures that against sealed references." |
| "completes consultations reliably" | **not supported** | "Unassisted, on the sealed independent workload (E-P1, n = 20 supported consultations, one run each) the application delivered a correct dataset in 14 of 20 (exact 95% interval 0.46 to 0.88) and published nothing in 5 more; the same model asked to write SQL directly delivered 19 of 20 (0.75 to 1.00). The difference is not statistically distinguishable from none at this n (discordant 6 against 1, exact p = 0.125); neither superiority nor equivalence is claimed. Earlier diagnostics (2/7, 4/6, assisted 0/4) are other workloads and are not pooled." |
| "fails closed" | supported with scope | "Under injected database-backend termination (227 workflows, scripted), every failure ended without a published dataset and none was incorrect; a session's next workflow succeeded at the base rate." |
| "scales to 10 million rows" | scope required | "With deterministic preapproved plans on synthetic data, the governed path delivered correct datasets from a database of 10.0 M rows **in aggregate over seven tables (largest table 4.07 M rows)** in 0.6-12 s (5-11x direct execution), scaling sub-linearly in source volume; verification is the largest component for feature plans. The operating-system page cache was not dropped." |
| "handles 32 concurrent users" | scope required | "32 concurrent scripted sessions in one process completed correct workflows with median latency 24.7 s and 74 workflows/min; 8 processes 3.0 s and 552.6/min (control-plane capacity). No real model was in the loop. With a real model, 8 concurrent consultations delivered 1.28 correct datasets/min (3.71x the sequential rate) on a shared GPU." |
| "seconds per correct dataset" | **ambiguous: two quantities** | "Mean wall seconds conditional on successful delivery: application 133.8, comparator 23.4. Total supported-workload wall time per correct delivery: application 174.5, comparator 24.7." Never use the bare phrase |
| cost ratios against the comparator | **needs a denominator** | "Supported-20: 2.71x calls, 2.25x prompt tokens, 19.80x completion tokens, 11.71x inference time, 5.21x wall time. All-24: 2.25x, 2.01x, 15.57x, 9.40x, 4.47x." |
| "high throughput" | do not use | quote the measured numbers with their mode |
| "exact token accounting" | supported | "Local exact tokenizer counts equalled provider usage on all 195 LIVE chat calls recorded in the L1C, L1D, L2 v2 and V2F runs (one model, one tokenizer)." |
| "session isolation" | supported with scope | "0 cross-session leaks in 5,663 scripted workflows (canary scan) and in L2-B (8 workflows)" |
| "double-click safe" | supported | "An approval is single-use: with three simultaneous approvers, exactly one execution occurred in 96 of 96 runs" |
| "independent evaluation" / "independently verified" / "reviewed" | **needs its meaning stated** | "The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, the held-out references, the comparator specification and the scoring were authored and sealed before execution, and the application's developers never saw the references. They are not human peer review and not independent third-party replication of the experiments." |
| "better than the baseline" / "outperforms" | **not shown; the measured direction is the opposite** | "In the sealed paired evaluation the direct-SQL comparator delivered more correct datasets than the application (19 against 14 of 20) at lower cost; the difference is not statistically distinguishable from none at n = 20." Never write superiority, equivalence or 'matches' |
| "production ready" / "guaranteed correct" / "secure" | **never** | not measured; the evidence is a research prototype on synthetic data |
| "zero unauthorized reads" / "authorization guaranteed" | **false as written** | "Zero unauthorized analytical reads after session start in every recorded audit; session-start catalogue sampling (about 47 bounded reads per session) is a separate application-initiated class outside the approval gate; the E-P3-C audit is a pooled wave-level reconciliation, not per-principal isolation." |
| any quantified saving of data-preparation time or effort | **never** | not measured, not measurable here without a user study; not claimed |

## 4. Known limitations of the frozen V1.2.1 (owner decision D-04: disclosed, not fixed)

Each is reproducible from the public traces named; the README carries this list verbatim.

1. **Derived-column operator not checked against its definition, and no row-level quotient.** A ratio was published as a difference and marked verified (V2F-02, shared by V1.2.1 and V2F) and a quotient as a product (EP1-D02, in E-P1 and again in both E-P3-C replays). The plan's `combine` field accepts difference, sum or product only, and the verifier never parses the free-text definition.
2. **`period:recent` clarification can deadlock.** Two grounded user answers (`days_instalment >= -180`, "180-day late instalment count") did not resolve the slot (V2F-05).
3. **Signed-divisor sign clash.** An explicit negative divisor on a past-time column is negated again by an implicit name-based rule, so a correct age column is withheld by the sign verifier (J1, L1B_V121). Safe (withheld) but unhelpful.
4. **Validator crash on a descriptive plan with `target = None`**: the dataset is safely withheld (L1D D1/D3).
5. **Outcome-exclusion misbinding.** A population rule that mentions the outcome ("only applicants whose outcome is known") can be taken as an exclusion of the outcome column, blocking the build (L1C C1/C4/C5).
6. **After options are shown, a prose reply is discarded** and replaced by a generic limitation, so the consultation does not progress (C6, D4).
7. **Lexical gates.** The capability and ambiguity gates are lexical; the reviewer recorded ND-10/11/12 (numeric or uncertain mentions that clear an open ambiguity) and a C7 gate miss (a calendar-cohort forecast phrased without the gate's cue words).
8. **No admission control.** Offered load beyond one process's capacity (about 1.1-1.5 workflows/s) appears as latency, not as rejection.
9. **Catalogue size.** The planner receives every authorized table; V1 data (not re-measured on V1.2.1) crossed the character budget at 40-70 tables.
10. **Session start performs about 47 value-sampling reads** per session (documented exception), which lengthens session start under load (0.13 s alone, 4.4 s at 32 sessions in one process).
