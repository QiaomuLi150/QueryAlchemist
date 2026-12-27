# Publication preparation and record: safety audit, release assembly, decisions and what was published

Prepared for owner approval and independent audit, then published on 2026-12-27 as `v2.0.0`, each outward step approved by the owner separately (section 7). **No legal publication clearance is claimed.** Sections 1 to 6 record the preparation; where the state has since changed, the text says so and section 7 gives the identities.

## 1. Identities

| Object | Identity |
| --- | --- |
| Evaluated candidate (independently evaluated, runtime frozen) | commit `7249200c966fbfa262d3ba97643790ae54513405`, tree `97dee2f1d464526bf29e07117d2fa2465663fd3c`, pack SHA-256 `3ca039c9e32c364e5a8113054176578841056498a2c7fce6979d8f63937b0abe` |
| **Corrected candidate (runtime frozen; released as v2.0.0)** | branch `release/correction`, commit `8c01879ce5311e6ede85e624da4b9d4c57e37b46`, tree `faa8cfb788b781cf6b41d182942b89073dcd46e7`, seven commits on `7249200`; pack SHA-256 `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d` (manifest `nl2sql/knowledge/data/MANIFEST.json`) |
| Runtime difference (evaluated against corrected) | 16 files under `nl2sql/` and `app/` (one new: `consultation/contract.py`) plus the pack and its manifest; nothing under `scripts/`, `requirements.txt`, `pyproject.toml` or `evaluation/original_assets/`; nine test files added or edited. See [../evidence/RELEASE_CORRECTION.md](../evidence/RELEASE_CORRECTION.md) |
| Original database fixture | `evaluation/original_assets/synthetic_credit_database_100_tables.json`, SHA-256 `69c9b2780c3a8d90cd2d518af5a294292dc9e6758f66beeffc076480cfd65df7` (unchanged) |
| Earlier publication preparation | `publication/final-docs`, `b4aa0a8`, and the local assembly `release/final-candidate-assembly`, `00607d41…`, both kept unchanged and superseded by what follows; never pushed |
| Documentation branch for the corrected candidate | `publication/correction-docs`: the corrected runtime commit merged with documentation, figures, receipts and tools; its identity is recorded in the hand-off report (a document cannot contain the hash of the commit that holds it) |
| Published history | at preparation, `origin/main` and existing tags were unchanged and nothing was force-pushed or pushed; what was published afterwards is in section 7. History is never rewritten |

**Relationship between the objects.** The corrected runtime commit is what the independent confirmation evaluated (it has been confirmed). The documentation branch adds no runtime change: `git diff --stat 8c01879 <documentation branch> -- nl2sql app scripts tests requirements.txt pyproject.toml evaluation/original_assets` must be empty. The pack digest ties the pack to the build (`python scripts/build_knowledge.py`, byte-identical on rebuild). The independent evidence for 7249200 is transcribed in `evaluation/receipts/independent/`; independent evidence for the corrected candidate arrived afterwards and is in the same folder (section 5). The release assembly was then rebuilt as a single squashed commit on the last fetched `origin/main` (section 7); the earlier assembly was not reused because its tree described the evaluated candidate.

Documentation changes are confined to documentation, `figures/final/`, `evaluation/receipts/{final_milestone,independent}/`, non-runtime tools (`final_claims.py`, `make_final_figures.py`, `experience_retrieval_diagnostics.py`, an article-path fix in `check_article_trace.py`, a fallback renderer in `make_covers.py`), `site/build.py`, the `Makefile` targets and `requirements-optional.txt`.

## 2. Publication-safety audit

| Area | Finding | Status |
| --- | --- | --- |
| Secrets, credentials | pattern scan of the tree (API keys, tokens, passwords, private keys, cloud keys): none | clear |
| Internal absolute paths | scan for host paths and user names: none in the tree, none in the unpublished commits | clear |
| Personal data | no personal e-mail in the tree; commits use the account's no-reply address | clear |
| Reviewer and partner identity | none in the candidate tree. **Published `main` still contains a reviewer's code name in five comments of `nl2sql/canon.py`** (published history, not rewritten); the candidate tree removed them | owner decision: accept as published history |
| Sealed evaluation references | none in the candidate tree. **Two unpublished commits of the recovery branch (an early knowledge-pack manifest and the commit that replaced it) contain labels of sealed evaluation assets.** The proposed release assembly squashes the branch, so these commits are not published | resolved by the assembly; do not push the recovery branch itself |
| Evaluation datasets | the four evaluation files (Datasets A, B, C, split manifest) are not in the repository; only hashes. The knowledge pack contains derived material: 66 Dataset A question wordings with their reference SQL; 86 abstract skeletons; 228 representative question ids; recipes and playbooks assembled from statements that recur in the development and validation scenarios of B and C, with scenario ids as provenance. **Measured: 445 of 585 prose strings of the recipes and 122 of 182 of the playbooks are verbatim copies of the scenarios' evaluation-guidance fields** (clarification oracle, acceptable directions, modelling considerations, prohibited claims and behaviours, acceptable next steps); patterns and templates copy none, but the 66 templates carry verbatim Dataset A questions and reference SQL. No reserved (`final_test`) scenario, hidden user state or simulator rule is included. The five files were first committed to the maintainer's project repository on 2026-11-22; how they were produced is not recorded in this repository | disclosed; **owner to state provenance and confirm redistribution of the derived material** |
| Original database | the 100-table fixture (10,000 rows) is distributed; its values were fabricated or altered so that no record corresponds to a real person, account or organisation (statement of the maintainer; the generator was not recovered) | disclosed; generator not recovered (see 4); owner resolves redistribution rights separately |
| Third-party data | no Home Credit data; the v1.x schema mirrors names of a public dataset (attribution in `DATA_PROVENANCE.md`) | unchanged from v1.3.0 |
| Live receipts | aggregate only: no prompts, model replies, SQL text of model replies, gold table lists or dataset text | clear |
| Licence | Apache-2.0; runtime dependencies are permissive (see `requirements.txt`); `cairosvg`, `cairocffi` (optional, figures) are LGPL/MIT-CMU and not required | unchanged; no legal review performed |
| AI-assistance disclosure | the README paragraph on AI coding assistants was removed after the release (pull request 37, merged by the maintainer). The statements that the independent review and evaluation were automated and model-based, and are not human review or third-party replication, remain in the evaluation reports, the limitations page and the changelog | maintainer decision |
| Endorsement | no institution is named or implied | clear |
| Generated artifacts and size | tree about 27 MB, `.git` about 25 MB; largest files: the fixture (3.0 MB), the pack (0.66 MB), the new figures (1.8 MB with SVGs). `_site/` and caches are ignored | acceptable; dropping the SVGs would save 0.7 MB |
| Obsolete documentation | v1.x pages carry a "Historical (v1.x)" banner; stage records carry superseded-settings notes; the v1.3.0 articles moved to `docs/articles/v1_3_edition/` with links repaired | done |

## 3. Documentation consistency (corrections made)

| Item | Final candidate | Where corrected |
| --- | --- | --- |
| Model calls per turn | 4 (historical stages: 6) | `CONSULTATION.md`, `SYSTEM_DESIGN.md`; the Stage 3A record carries a superseded-settings note |
| Turn deadline | 240 s; approval waiting excluded | `SYSTEM_DESIGN.md` 4.11, `REPRODUCE.md` |
| Model-client timeout | 230 s on the page (`NL2SQL_LLM_TIMEOUT`); library default 90 s | `REPRODUCE.md`, `LIMITATIONS_AND_BOUNDARIES.md` 12; v1.x install pages carry a banner |
| HTTP completion versus turn abandonment | the turn abandons the request; the HTTP request runs to its own bounded timeout; a late reply is never read | `SYSTEM_DESIGN.md` 4.11, limitation 12 |
| Statement timeout versus cancellation | 15,000 ms database statement timeout cancels a running statement; the turn clock does not pre-empt it | same |
| Institutional admission | offline only; online repository read-only | `KNOWLEDGE.md`, `CONSULTATION.md`; Stage 3A note |
| Analyst confirmation | intent only | same |
| 66 templates against 75 matching statements | 66 accepted templates; 75 of 10,000 construction statements equal one up to literals (corpus membership, not a hit rate) | everywhere it appears |
| Mutant detection | 221 of 283 on the shipped pack (an earlier summary said 221 of 279, which was the pack before the template-selection change) | articles, matrix |
| Held-out coverage | 24/30 vs 25/30 (last decision); 24/30 vs 23/30 (first decision); earlier text reported only the first, with a detail from an abandoned run | `LIVE_QUALIFICATION_FINAL.md` (correction note), matrix |
| Historical exposure versus construction exclusion | Dataset A and the B/C construction splits are construction-covered; the four development hold-out topics were excluded from the qualification pack but are exposed material | `FINAL_EVALUATION_REPORT.md` rules, `LIMITATIONS_AND_BOUNDARIES.md` 20 |
| All-attempt versus conditional correctness | both always reported | `FINAL_EVALUATION_REPORT.md` rule 1, limitation 3 |
| Structural validity versus semantic fidelity | kept apart everywhere; semantic fidelity always unestablished | limitations 1-2 |
| Pack digest and size | 7249200: `3ca039c9…`, 675,777 bytes; corrected: `15a41e58…`, 672,593 bytes | README, REPRODUCE, SYSTEM_DESIGN, KNOWLEDGE, MANIFEST, matrix |
| Template eligibility | 51/66 independently on 7249200 (defect); 66/66 in the corrected candidate | evaluation report, ADR-15/23, limitations 6, matrix `I-E6C-off`, `C-T01` |
| Experience references default | off (opt-in) in the corrected candidate; on in 7249200 | README, KNOWLEDGE, ADR-07, SYSTEM_DESIGN 4.4 |
| Deterministic clause loop | off by default in the corrected candidate; on in 7249200 | CONSULTATION, SYSTEM_DESIGN 4.2, ADR-04 |
| Bare `TimeoutError` | escaped the turn in 7249200 (independent finding); handled in the corrected candidate | SYSTEM_DESIGN 4.11, ADR-21, limitations 13 |
| Calls per turn | 4 model calls (an earlier stage allowed 6) | SYSTEM_DESIGN, ADR-12/21 |
| Historical exposure (independent wording) | Dataset A included in this pack's construction; B/C final-test splits excluded from it, but both historically exposed | evaluation report rule 3, limitations 20 |
| Number of decisions | 23 (ADR-22 output contract, ADR-23 source-column resolution added) | README, docs index |


## 4. Release decisions (owner) and their outcomes

1. **Version and tag.** Proposed `2.0.0`. **Outcome:** released as `v2.0.0` on 2026-12-27 (section 7). The README does not carry a version badge.
2. **Release assembly.** Whether to publish the squashed assembly (recommended: it keeps the unpublished recovery history, including the sealed-asset labels, out of the public repository) or a sanitised replay of the individual commits. **Outcome:** the squashed assembly was published (section 7).
3. **Derived evaluation material.** Whether the pack's derived content of Datasets A to C (section 2) may be redistributed. **Outcome:** resolved by the owner outside this repository; no legal clearance is claimed.
4. **Generator.** The original database generator has not been recovered and verified (registered SHA-256 `72dc1e6d…`). Proposed: publish with this limitation disclosed (`REPRODUCE.md` section 2) rather than wait. **Outcome:** published with the limitation disclosed.
5. **Published reviewer code name** in `nl2sql/canon.py` on published `main` (five comments). It is removed in the release tree. Rewriting published history is not proposed. **Outcome:** published history was not rewritten; the released tree has none of these comments.
6. **Independent evidence.** The aggregates of the independent evaluation of 7249200 are transcribed in the evaluation report, the matrix and the figures. Approve the wording and that they may be published, and whether the reliability-control result (F-M04, I-E10) may be cited. The unfavourable results are kept. **Outcome:** published, unfavourable results included.
7. **Pages site.** Rebuilding the article site replaces the v1.3.0 articles at the same URLs for Part 1. Parts 2 to 4 get new URLs, and the old Part 2 to 4 URLs did not resolve after the release. **Outcome (closure change):** those three URLs now show a short notice page that links the archived v1.3 article and the new series (`LEGACY` in `site/build.py`).
8. **SVG figures.** Keep, or drop to save 0.7 MB. **Outcome:** kept.
9. **Reference default.** The corrected candidate ships with experience references off (opt-in) and executable reuse on. Recommended: keep it until an independent comparison shows a benefit on the intended workload. **Outcome:** kept; the independent confirmation again showed no downstream benefit.
10. **Which candidate is published.** The corrected candidate `8c01879`, now independently confirmed. (The evaluated `7249200` has the template defect and is not proposed.) **Outcome:** the runtime of `8c01879` is the one released as `v2.0.0`.
11. **`CORR-01`. DECIDED (owner): leave as a documented limitation.** The published candidate is therefore exactly the independently confirmed `8c01879`. The evaluator's one-line fix (`feats = tuple(f for f in feats if f not in keys)` in `consultation/contract.py`) is not applied; it remains available as a future, separately qualified build.

## 5. Independent confirmation of the corrected candidate: received and imported

The independent evaluator confirmed the corrected runtime `8c01879…` (verdict: pass with one minor contract bug; no new safety, authorization, cache-integrity or state-integrity violation). Its publication-safe aggregates were converted from the evaluator's hand-off (schema `p-conf-aggregates-v1`, file SHA-256 `4180a0b7…`) and are in `evaluation/receipts/independent/independent_aggregates_8c01879.json`. They fill the matrix rows `I-CONF-R01`, `A1` to `A3`, `B1`, `B2`, `C1` to `C3`, `D1`, `D2` and `E1`, the evaluation and scalability reports, two figures (`fig_f13`, `fig_f14`), the README, the decision register, the guide, the limitations and the articles. Campaign 1 (7249200: 297 requests) and campaign 2 (8c01879: 134 requests) are reported side by side and never pooled. No default or threshold was tuned on the confirmation.

| Evaluator finding | Status here |
| --- | --- |
| `CORR-01` (minor): the output contract asks for a key column twice when the model lists it among the features | documented in the limitations, the register and the guide; reproduced offline; **not fixed, by the owner's decision** (it would change the confirmed runtime) |
| the contract does not catch a wrong grain at the specification step | documented (limitation 27) |
| one of three offline covered paraphrases returned no recipe (cost of the tighter floor) | documented in ADR-08 and the report |
| recommendation: keep the frozen defaults | kept |

**Receipt format for figures** (unchanged): one JSON per figure in `evaluation/receipts/independent/<figure name>.json`: `{"title", "xlabel", "ylabel", "kind": "bar"|"line", "series": [{"label", "x", "y"}], "source", "yscale": "log" (optional)}`.

## 6. What remained at the time of preparation (completed; see section 7)

1. The remaining owner decisions (section 4); decision 11 (`CORR-01`) was settled first.
2. The release assembly: `assemble_release.sh --docs-branch <branch> --scrub-labels --reword-provenance`, one squashed commit on the last fetched `origin/main`, with the sealed-label audit and the runtime byte-identity check against `8c01879`.
3. An independent audit of that assembly, then the owner approved each outward step separately.

## 7. Publication record

Each outward step was approved by the owner separately on 2026-12-27 (UTC).

| Step | Identity |
| --- | --- |
| Release assembly (independently audited before publication) | one commit `ca8e61ca7601d61a968f3c842fbbdd3125bbed18`, tree `618882e80211516367692af5aaccd5b6fec9d1df`, on the previous `main` (`d5bfffa`) |
| Pull request 36 | merged; merge commit `ca4fb3bac25c3001281a0290181ba8701949cebb`, whose tree is identical to the audited tree |
| Tag and release | annotated tag `v2.0.0` (tag object `9e2e3780a55957876ef3c89569227d4f35b036db`) on that merge commit, and a GitHub release of the same name. The tag is not moved |
| Continuous integration on the merge commit | the test, audit and Pages workflows and the dependency-graph update all succeeded |
| Runtime identity | `nl2sql/`, `app/`, `scripts/`, `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`, the database fixture and the institutional pack (SHA-256 `15a41e58…`) are byte-identical to the frozen runtime commit `8c01879`. The other differences from that commit are documentation, figures, receipts and tools; `requirements-optional.txt` (pins of optional tooling); one test docstring in which a sealed-evaluation label was replaced; and the provenance wording of `evaluation/original_assets/README.md` |
| After the tag | documentation-only changes on `main`: the README paragraph on AI coding assistants was removed (pull request 37), and the closure edits of the change that added this section. They do not alter the tagged tree or the runtime |
| Dependency alerts (checked 2026-12-27) | the alert on `transformers` (GHSA-p9cj-vqc4-6qf6) is fixed by the pin in `requirements-optional.txt`. One alert is open, on the optional package `pillow` (GHSA-rr9w-vmjp-9cg9, moderate: `ImageMath` integer division and modulo by `-1` on a crafted mode-`I` image; no patched release was listed). Pillow is installed with Streamlit (a runtime requirement) and is pinned in `requirements-optional.txt` for the figure tools. The application has no image-input path, nothing in `nl2sql/`, `app/` or `scripts/` imports `PIL`, the figure tools open only images they render themselves, and `ImageMath` is not called anywhere, so the flaw is not reachable here. No dependency was changed |
