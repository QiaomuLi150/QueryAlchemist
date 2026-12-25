# Changelog

Each entry is the text of its GitHub release. The v1.3.0 text is also kept on its own in [`docs/release/RELEASE_NOTES_v1.3.0.md`](docs/release/RELEASE_NOTES_v1.3.0.md), ready to paste into the release page.

## 1.3.0 (2026-12-25)

[Release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.3.0) · tag `v1.3.0`

The first release since the V1.2.1 research prototype. It adds a head-to-head evaluation against direct SQL, a guard in the consultant, and a tidier repository.

### What changed

- **Head-to-head evaluation (308 cases, real model):** the consultant against the same model writing SQL directly, from the schema alone (B) and with the consultant's own context text (B+ctx). This used Qwen3.8-27B BF16 at temperature 0, with 86 development cases and 222 sealed ones. Results are in [`docs/evaluation/QUESTION_BANK_EVALUATION_V130.md`](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.3.0/docs/evaluation/QUESTION_BANK_EVALUATION_V130.md).
  - The consultant published fewer wrong datasets than direct SQL from the schema: 67 against 109, a gap of 13.6 points (95% interval 7.2 to 19.7). Against B+ctx the gap was 3.6 points (78 wrong), with an interval that includes zero.
  - It had fewer correct outcomes than either: 144 against 184 and 210. It stopped on 89 cases where a dataset was expected.
  - Adding the consultant's context text to direct SQL raised correct outcomes from 184 to 210 and cut wrong publications from 109 to 78. That holds on one question bank and one model.
- **Operator guard:** a plan column whose own words ask to divide one column by another is now stopped, instead of being given another operator.
- **Repository:**
  - The consultant package is now `nl2sql/consultant/` (it was `nl2sql/m22/`).
  - The milestone experiment modules moved from `eval/` to `evaluation/experiments/`.
  - `nl2sql/README.md` says what each folder does.
- **App:** the "You requested" list now words conditions and periods plainly. The app also has a light theme.
- **Docs:**
  - A README that leads with the result, plus a docs start-here path.
  - A project history page ([`docs/PROJECT_HISTORY.md`](https://github.com/QiaomuLi150/QueryAlchemist/blob/v1.3.0/docs/PROJECT_HISTORY.md)) and `CITATION.cff`.
  - The optional `transformers` pin was raised to 5.25.1 for GHSA-p9cj-vqc4-6qf6. The reported results used 5.16.1.

### Checks

The offline suite passes in CI: 1,890 tests collected, 1,887 passed and 3 skipped for documented reasons. It runs on embedded PostgreSQL with no model.

### Limits

- **Data and model:** all data is synthetic, and the head-to-head is one question bank with one model.
- **Re-run caveats:** the results page lists them, including the 33 consultant flows that were finished and scored after the first pass.
- **Screenshots:** the walkthrough images were retaken in the new theme; journey C's recorded receipt still counts 7 model requests, where the current application makes 6.
- **Frozen release:** V1.2.1 stays available as `v1.2.1-research-prototype`.

Licence: Apache-2.0.

## 1.2.1, research prototype (2026-12-23)

[Release](https://github.com/QiaomuLi150/QueryAlchemist/releases/tag/v1.2.1-research-prototype) · tag `v1.2.1-research-prototype`

A conversational AI data consultant for governed dataset engineering. This is a domain-specific research prototype, frozen at V1.2.1 and evaluated on synthetic consumer-credit-style relational data. It is not a general text-to-SQL system and has not been qualified for production.

### What the evaluation found

- **Against direct LLM-to-SQL** (same model, sealed workload of 24 consultations, 20 supported): the application delivered 14 of 20 supported cases correctly and the direct-SQL comparator 19 of 20; each published 1 incorrect dataset of 24. The difference is not statistically distinguishable at this size (exact p = 0.125). **No correctness advantage was established, and neither superiority nor equivalence is claimed.** The application used 2.71 times the model calls and about 19.8 times the completion tokens on the supported cases (2.25 and 15.6 times over all 24).
- **Data plane (offline, scripted plans):** 546 of 546 benchmark runs correct, on databases of up to 10,027,398 synthetic rows in aggregate across seven tables.
- **Application control plane (scripted model):** 552.6 correct scripted workflows per minute at 8 processes and 32 sessions. This is not real-model throughput.
- **Real-model concurrency (shared GPU, one run per level):** correct-dataset throughput 3.71 times higher at 8 concurrent consultations than sequentially; nothing above 8 was measured.

### How to read the evidence

The independent review and evaluation used automated, model-based procedures kept separate from the application's development: the workload, held-out references, comparator specification and scoring were sealed before execution, and the developers never saw the references. They were not human peer review and not independent third-party replication. The data is synthetic, the live results rest on small samples on one shared GPU, and a dataset that passes the application's checks can still be wrong for the request (see Article 4).

### Where to start

README, then `docs/demo/APPLICATION_WALKTHROUGH.md`, the four articles in `docs/articles/`, and `docs/evaluation/COMPREHENSIVE_EVALUATION_REPORT.md`. Known limitations: `docs/LIMITATIONS_AND_BOUNDARIES.md`. The held-out reference datasets are not distributed.

Licence: Apache-2.0.
