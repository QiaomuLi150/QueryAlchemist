# Supplementary system-design study (E11 to E16)

An evaluator-engineering deliverable. **It changes nothing in the published system** (v2.0.0: runtime commit `8c01879`, pack `15a41e58…`); the evaluator lives in `evaluation/supplementary/` and the independent evaluator runs every live comparison. The independent evaluator has run the frozen harness (commit `788524a`) and returned aggregate receipts: the five study documents below now hold the results (274 of 450 live requests, all returned; not pooled with earlier campaigns). The decision register, the interview guide and the claims matrix (`I-SUP-*` rows) have been updated. A final independent audit of the merged tree accepted the study with documentation corrections only; they are applied here and logged below.

| document | what it is |
| --- | --- |
| [SUPPLEMENTARY_COMPARATOR_DESIGN.md](SUPPLEMENTARY_COMPARATOR_DESIGN.md) | the frozen design: every configuration, what is held constant, what is derived, applicability, interface instructions, commands, resources, isolation limitations |
| [SUPPLEMENTARY_COMPARATOR_MANIFEST.json](SUPPLEMENTARY_COMPARATOR_MANIFEST.json) | machine-readable: identity, configuration digests, evaluator file hashes, commands, applicability matrix, limitations |
| [SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md](SUPPLEMENTARY_COMPARATOR_TEST_REPORT.md) | the harness's own tests, smoke run, defects found while building it, what is not covered |
| [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) | evidence structure (chain, classes, decision map, complexity, rules fixed in advance), the campaign, the headline results, the limits and a reading per decision |
| [INCREMENTAL_ARCHITECTURE_ANALYSIS.md](INCREMENTAL_ARCHITECTURE_ANALYSIS.md) | E11 and E15, with results |
| [RETRIEVAL_ALTERNATIVES.md](RETRIEVAL_ALTERNATIVES.md) | E12, with held-out results |
| [GRAPH_SERVICE_EVALUATION.md](GRAPH_SERVICE_EVALUATION.md) | E13, with independent results and the earlier deterministic observations |
| [WORKLOAD_EFFICIENCY_REPORT.md](WORKLOAD_EFFICIENCY_REPORT.md) | E14, with independent results and the deterministic replay |
| [development_runs/](development_runs/README.md) | the recorded deterministic runs the drafts cite |

Run `python -m evaluation.supplementary --help` from the repository root. The harness never reaches a model on its own: the only live command refuses without `--authorized-by`.

## Identity

| | |
|---|---|
| frozen evaluator (executed by the independent evaluator) | commit `788524af81f4760a175293203a3fd6d776378564`, tree `e0aa49fced7ae2652b2aa7ff8f7674c4add951f1`; it supersedes the first freeze `cf4345a3673dad194aef85e55bd7ced21062c8c0` (tree `89a4ee58cdb76f13ac7475252ab75b382191860d`), replaced because the retrieval development command did not save its embedding cache |
| manifest | [SUPPLEMENTARY_COMPARATOR_MANIFEST.json](SUPPLEMENTARY_COMPARATOR_MANIFEST.json) was generated before the `788524a` commit existed, so its `checkout_head` and `checkout_tree` fields record the checkout it was generated in (`cf4345a`, `89a4ee58…`): a file cannot contain the id of its own commit. Its 30 evaluator file hashes are those of `788524a`, and `python -m evaluation.supplementary verify` passes. The fields are left as generated, as historical provenance. |
| merged | pull request 41, merge commit `610618e73e975a97b000ce68da8919d82d9c1dbc` (tree `4570ae87f6cae6916f3b4dd904207eca115cf53e`) onto `6a765a9`; the runtime (`8c01879`), the pack (`15a41e58…`) and the `v2.0.0` tag are unchanged |

## Corrections after the final independent audit

Documentation only: no runtime, evaluator, pack, receipt or test file changed, and no new measurement was made.

| area | correction |
|---|---|
| E11 scoring | the three correctness tiers (strict, relaxed computational, computational counting CORR-01 as a failure) are reported together, with all 40 attempts in every denominator and value errors, projection defects and non-deliveries counted separately |
| statistical wording | "equal observed counts", "not distinguishable at this resolution" and "identical by construction" are kept apart; no equivalence is claimed from a non-significant difference |
| retrieval | the statement that the graph and a hybrid ranker recover the same tables is removed (case-level overlap was not recorded); coverage of the retrieved pack is kept apart from downstream correctness; `R3+G` and `R4` naming unified |
| relationship text block | historical `strict_no_fk` descriptions reconciled with the confirmation campaign's 6-case diagnostic (prompt text only) |
| structural validation | blocking defects, expected ambiguity advisories (`parallel_fk`) and heuristic advisories (`fanout_risk`) are distinguished; live advisory precision is stated as not adjudicated |
| reuse | the reversed 66-template refusal count corrected; the offline and live invalidation labels reconciled; the break-even stated as `t_match / (t_cold − t_hit)`, separately for calls and tokens (0) and for processing time (nonzero, negligible) |
| consultation | the profiling denominators named (19/20 and 2/20; 15/20 and 1/20; 24/30 and 2/30); C1's tools and its missing repair loop stated; the missing full-text quality grading kept |
| tests | the `QA_ORIGINAL_ASSETS_DIR` requirement documented; the independent rerun recorded as 108 passed plus one environment-dependent failure in a bare invocation, with that test passing when the variable is set; duration descriptions reconciled |
| status, identity, classes | stale status notices, the manifest identity fields, evidence-class labels and the matrix's shared notes corrected |
