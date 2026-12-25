## QueryAlchemist 1.3.0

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
