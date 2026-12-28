# Known limitations and boundaries (v2.0.0 and 2.0.1)

Candidate `7249200` (pack `3ca039c9…`) was independently evaluated; the **corrected candidate** (runtime commit `8c01879`, pack `15a41e58…`, [release correction record](evidence/RELEASE_CORRECTION.md)) is that candidate plus bounded corrections, checked on development material and tests and then independently confirmed in a separate campaign ([final evaluation report](evaluation/FINAL_EVALUATION_REPORT.md)). It is the build released as v2.0.0. Each limitation is disclosed. Those corrected in the corrected candidate are marked. Claim ids refer to [evidence/FINAL_CLAIMS.md](evidence/FINAL_CLAIMS.md).

## Correctness
1. **Semantic fidelity of arbitrary SQL is unestablished.** Every delivered dataset reports `semantic_fidelity: unestablished`. Execution success, the static checks and the per-property report are structural evidence, not evidence of meaning.
2. **Wrong populations evade structural checks.** A filter that selects the wrong population, a plausible but wrong measure, or a window the specification never stated can pass every check. Advisories keep the related property `unestablished`; the analyst's approval of the exact statement is the control.
3. **Conditional correctness is not completion.** "Correct among delivered" must always be read beside "delivered among attempted". For example, the reuse workload delivered 4 of 5 in each arm; the fifth was not delivered at all [F-L04].

## Institutional experience
4. **Irrelevant experience can misdirect.** A neighbouring topic's recipe can pass the offer rule (about 9% of uncovered-topic messages in our development harness [C-S03]). Its tables pass graph validation because they exist and connect, and they can displace a required table from the context (observed once in eight held-out runs [F-L03]). In the independent run, five of six off-domain requests received an irrelevant playbook through generic words [I-E6B]; the corrected selection removes that on our development material (0 of 12 [C-S02]), unconfirmed independently.
5. **No demonstrated benefit from references, so they are opt-in.** Out of coverage, references matched schema-only reasoning [F-L01, F-L02]. Independently, 3 of 8 covered-topic recipes were injected, calls were equal, and downstream improvement was not established [I-E6B]. Selection quality improved in the corrected candidate; benefit remains unmeasured.
6. **Narrow executable coverage.** 66 templates in 22 of 86 patterns. Wording is matched literally, so a paraphrase is never reused (0 of 19 [I-E6C-safety]). 75 of 10,000 construction statements equal a template up to literals; that is corpus membership, not a hit rate [F-K09, F-K10]. *Corrected:* in 7249200 only 51 of 66 templates were usable, because output aliases had been recorded as columns; all 66 are in the corrected candidate [C-T01].
7. **Verification is bounded.** Four data conditions and the tested parameter values; 62 of 283 applicable mutants were not detected [F-K08]. Timestamp columns are excluded, and the oracle parses 22 intents.
8. **Pack integrity is a hash chain, not a signature.** Authenticity rests on who can write the files.
9. **Playbook text is plain**, and some fields are raw field names from the scenario schema.

## Engineering
10. **No authenticated identity.** The principal is configuration; there is no TLS or session authentication.
11. **No durable distributed jobs.** Sessions, workspaces and approvals live in process memory, and approvals never survive a restart.
12. **Deadline semantics.**
    - The 240 s turn deadline abandons a model request at the deadline. The underlying HTTP request continues until its own bounded timeout (230 s on the Streamlit page, 90 s library default), and its reply is discarded.
    - A running database statement is not pre-empted by the turn clock. The database's own statement timeout (15,000 ms) cancels it.
    - Approval waiting is outside the turn.
13. **Raw `TimeoutError` handling (*corrected*).** In 7249200 a model client that raised a bare `TimeoutError`, rather than the application's `ProviderError`, escaped `Consultation.send()`. The corrected candidate translates it into a provider timeout (`model_unavailable`) with the session and agreed requirements intact [C-X02].
14. **Limits are defaults, not tuned values**: 240 s, 4 model calls, 6 retrieval operations, 1 repair, 900 reference tokens, 4,000 schema tokens; reference floors (recipe 18, playbook 10, pattern 18) and margin 1.4 were selected on exposed development material.
15. **Retrieval is the weak link.** A vague first message yields all required tables in about four scenarios in ten (0.41 in our harness, 0.43 independently) and 27% live, and the insufficiency flag is weak [R-03, R-04, R-06, I-E1]. In the independent 20-request run two of four non-executed cases were retrieval-insufficiency stops [I-E2]. The deterministic clause loop made recall worse and is off by default [C-R01].

## Environment and evidence
16. **Shared-server inference is slow**: about 8 tokens per second per stream, and decision calls of 15 to 225 s. Development latencies are not comparable across arms or runs.
17. **Small samples.** Development evidence: one model, one run per cell, eight held-out scenarios and five reuse questions. Independent evidence: n = 20, 10, 10, 18 and 24 matched cases, so most differences are not distinguishable from chance (the exploratory comparison's interval includes zero).
18. **Synthetic data**: 100 rows per table, and no real distributions, skew or fan-out. Scale was measured independently on 7249200 only: metadata-only catalogues to 5,000 tables, row volumes to 1,000,000, live concurrency at three points on a shared server (no capacity claim) [I-E7, I-E8, I-E9L]; the corrected candidate was not re-measured at scale, and v1.x measurements do not transfer.
19. **The original generator** that produced the fixture has not been recovered and verified; the fixture is the reproduction basis.
20. **Exposure**: Dataset A and the B/C final-test splits were excluded from this pack's construction (Dataset A was included in it; the final-test splits were not) **but were historically exposed** in earlier stages; the construction splits and the four development hold-out topics are construction-covered or exposed. None is unseen evidence; the independent evaluation's 56 sealed cases are the only unseen evidence [I-W05].

## Added by the release correction
21. **The corrected candidate's confirmation is small.** An independent campaign (134 live requests, 36 new cases, none failed) confirmed it with one minor finding (item 26). Samples are 16, 8, 12 and 6 cases, so most differences are not distinguishable from chance. The reference policy and the defaults were fixed before the confirmation cases and were not tuned on them [I-CONF-R01].
22. **The output contract's live effect is modest and small-sample.** Independently it tied direct SQL on strict match (11/16 each) and improved the 4 SQL-eligible multi-turn cases (3/4 against 2/4) [I-CONF-C1, I-CONF-C2]. Its machinery is validated deterministically (the reader names columns as PostgreSQL does on 10,033 of 10,033 statements). It refuses a statement with a helpful extra column (the analyst revises the specification), allows one extra column for a declared target whose name the specification does not fix, cannot read a star projection statically, and never decides whether the columns *mean* what was agreed.
23. **A pinned context can exceed its nominal budget.** Required tables are pinned in place, so 7 of 350 development packs exceed the 4,000-token pack budget (at most 4,450 tokens). The 13,384-token request limit is unchanged and still enforced [C-X01].
24. **The relationship text block is redundant for accuracy and costs 37% more prompt tokens** [I-E5]; it is retained unchanged because a compact format was not designed or tested. The graph services themselves are retained.
25. **Template verification misses some wrong statements**: 62 of 283 mutants are undetected, mostly where fixtures lack NULL-heavy or boundary rows.
26. **`CORR-01` (minor; v2.0.0 only, corrected in 2.0.1).** `OutputContract.from_spec` de-duplicates keys and features separately, so when the model lists the grain key among the features the SQL step is asked to return that column twice; observed twice live, each failing a strict shape comparison [I-CONF-C3]. **The owner decided to leave it unfixed in v2.0.0**: the proposed one-line fix would change the independently confirmed runtime, and a patched build would need its own qualification. Workaround in v2.0.0: revise the specification so that the grain key is not also a feature before extracting. **In 2.0.1** a key that is also a feature is one output column, and a repeated column can no longer pass as the target column; 8 of 8 live overlap cases were delivered without a repeated column. The figures here describe v2.0.0.
27. **The contract does not catch a wrong grain chosen at the specification step.** One live multi-turn case kept its own contract but returned 45 rows instead of 3. Specification-to-SQL consistency is not request-to-specification correctness.

## Specific to 2.0.1
28. **Accuracy was not shown to meet its original bar.** The original live gate (5 of 6 requests correct) failed twice at 4 of 6. A later set gave 16 of 20 (95% interval 58% to 92%), as a reported figure and not as a gate. All three ran before the routing fix.
29. **Clarification is not reliable.** For some vague requests the model recommends directions instead of asking. In the sealed comparison the final code asked an acceptable question in 1 of 3 cases as scored, 2 of 3 under the reviewer's later ruling; its replies were longer than before.
30. **The routing gain is not statistically conclusive** (5 of 10 to 10 of 10, p = 0.0625), and the new instructions cost tokens: 8.5% more prompt and 17.8% more completion tokens on that set.

## What "independent" means
The independent evaluation of the final candidate is automated and model-based, and is kept separate from development: its workloads and references were not available to development. It is not human peer review, not third-party replication, and not an institutional endorsement.

---

## History: limitations of the frozen V1.2.1 (earlier seven-table system)

This section describes the earlier version and is kept unchanged below for the record.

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
