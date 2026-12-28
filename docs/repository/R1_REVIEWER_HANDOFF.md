# R1 reviewer handoff: the corrected candidate

For the independent reviewer of R1. Everything needed to re-verify the corrections is here, with the exact command or place to look for each. Nothing in this file is a verdict.

## 1. What you are being handed

| | |
|---|---|
| Candidate you reviewed | `d9e5d56f84ad13b6cfcaf718ca8527693efbdd37`, tree `5ba0cc3366d80b1726b3482b00e18e18a78c78c4` (branch `docs/r1-repository-overhaul`, unchanged) |
| Corrected candidate | tip of `docs/r1-correction`, one commit whose parent is the candidate above; identities in the hand-over message (`git rev-parse docs/r1-correction`, `git rev-parse docs/r1-correction^{tree}`) |
| Base | `5fd97bbd222ba05d70118902711a68f305c59881` |
| Frozen | runtime `8c01879…`, `v2.0.0` → `ca4fb3b…`, pack `15a41e58…`, evaluator `788524a…`: unchanged |
| Your findings | `R1-F01` to `R1-F08` (4 P2, 4 P3); the files you returned were verified against your checksums before use |

Nothing is pushed, merged or tagged. The correction branch is local.

## 2. Reproduce the scope

```bash
git diff --stat d9e5d56f84ad13b6cfcaf718ca8527693efbdd37 docs/r1-correction          # what changed since your review
git diff docs/r1-correction 5fd97bbd222ba05d70118902711a68f305c59881 --stat -- \
  nl2sql app scripts tests .github Makefile requirements.txt requirements-dev.txt requirements-optional.txt pyproject.toml LICENSE RELEASE_IDENTITY.json \
  evaluation/supplementary evaluation/receipts evaluation/live docs/evidence nl2sql/knowledge/data                                  # protected paths: expect no output
```

Files changed since the reviewed candidate: `README.md`; `docs/README.md`; `docs/REPRODUCE.md`; `docs/evaluation/EVALUATION_OVERVIEW.md`; `docs/design/DESIGN_STORY.md`; articles 2 to 5 and the articles index (`docs/articles/`); `docs/repository/R1_OVERHAUL_REPORT.md` (a pointer) and two new files, `R1_CORRECTION_REPORT.md` and this one; `evaluation/tools/make_architecture_diagrams.py` and `check_docs.py`; `figures/architecture/` (diagrams 1 and 2, the manifest and the README). No file outside documentation, figures and documentation tooling.

## 3. Where to check each finding

| Finding | Look at | What should be true |
|---|---|---|
| R1-F01 | `README.md`, the results table, the rows from "Fully specified extraction" to "Overhead" | the profiling row names **C1** and **C3**, attributes 24 of 30, 19/20 and 15/20 and the lower cost to C1, and 2 of 30, 2/20 and 1/20 to C3. The extraction and overhead rows name A1 and A3 in the same order as the matrix (arm order of I-SUP-E11a: A1 first) |
| R1-F02 | `figures/architecture/arch_01_system_overview.png` | the arrow label says `specify` is conditional on proceed and feasibility; the offline lane has two parallel tracks and the distillation box says it is not verified by the oracle. Compare `controller.py` lines 325 to 356 and `arch_03` |
| R1-F03 | `README.md` last two table rows; `docs/evaluation/EVALUATION_OVERVIEW.md` "Also:" paragraph; article 4 evidence note and results table | development host 2,186 / 3 / 1 [C-M01, I-CONF-E1]; public CI 2,178 / 11 / 1 (run 52162354870); v2-specific coverage with its limits; whole-package label. **Your count (155) and mine (187) differ**: see the correction report; the definition is stated in the README so it can be reproduced |
| R1-F04 | `figures/architecture/arch_02_online_sequence.png` | step 11 is Analyst → Controller; step 12 is Controller → Governed execution (re-check, `QASession.approve()`, read-only execution); step 13 returns rows to the Controller. Compare `controller.py` 519 to 555 and `session.py` 377 |
| R1-F05 | `docs/design/DESIGN_STORY.md`, mechanism card 1, evidence | I-E1 is labelled as development, not held-out |
| R1-F06 | `README.md` reuse row; `EVALUATION_OVERVIEW.md` matcher row; `DESIGN_STORY.md` card 4; article 5 reuse paragraph | 4 eligible hits (2 exact, 2 typed-parameter); break-even 0.0056% mean to 0.0315% maximum; recurrence unknown (README) |
| R1-F07 | `README.md` contribution 1 | "pipeline-complete coverage of the retrieved pack" |
| R1-F08 | `docs/REPRODUCE.md` diagram row; `figures/architecture/README.md`; `R1_OVERHAUL_REPORT.md` top note | matplotlib and markdown-it-py are stated as not in the CI requirements; the 11 pre-existing broken links are untouched |
| OG-26 (ours) | headings of `docs/articles/0[1-5]_*.md`; `docs/articles/README.md` | each article has requirements, alternatives and limitations headings; the new sections cite only existing claim ids and decisions; no number is new. `python evaluation/tools/check_docs.py` now enforces the headings |

## 4. Deterministic checks to re-run

```bash
python evaluation/tools/final_claims.py --check                   # 111 rows
python evaluation/tools/check_article_trace.py                    # 503 values, 1,013 checks
python evaluation/tools/runtime_dependency_map.py --check         # 112 modules, 367 Python files
python evaluation/tools/check_docs.py                             # R1 documents: 0 problems; repository: the same 11 pre-existing
python -m evaluation.supplementary verify                         # 30 files, 0 changed
python evaluation/tools/make_architecture_diagrams.py --check     # needs matplotlib >= 3.5 (not in requirements-dev.txt)
python site/build.py                                              # needs markdown-it-py (not in requirements-dev.txt)
```

The two that need extra packages are the ones your environment could not run last time; the diagrams are also checked by reading the six PNGs.

## 5. Judgement calls you may want to challenge

1. **Articles 3 and 4 were extended rather than the index weakened,** because the register and the matrix already held the requirements and the rejected alternatives. The index sentence was also rewritten to say only what is true.
2. **The v2-specific test figure is a count of top-level test functions in a named set of 17 files.** It is a coverage indicator, not an executed-test count.
3. **Diagram 1 shows the analyst approval as a stage of governed execution,** while diagram 2 shows the path through `Controller.approve()`. The overview is a stage map; the sequence is the call path.
4. **The AI-assistance disclosure** in the README's last section is unchanged from the reviewed candidate (the maintainer had removed an earlier README paragraph; the R1 brief asked for the disclosure to be retained). It remains an owner decision.

## 6. Not done

The offline suite and the evaluator tests were not re-run for this correction (no tested file changed); the separate R2-P0 workstream runs the suite on the unchanged runtime in a pinned environment. Nothing was pushed, merged, released or tagged.
