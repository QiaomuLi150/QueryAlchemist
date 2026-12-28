# v2.0.1 release assembly plan (a plan only; nothing in it has been done)

> **Superseded on 2026-12-28.** This plan was written before the routing fix and names the earlier runtime. The release was assembled from the later work as one set of commits on public `main`; see the [index](README.md) and the [release notes](../release/RELEASE_NOTES_v2.0.1.md).

**Nothing here is authorized.** Every step that leaves this machine or changes a public ref (push, pull request, merge, tag, release) needs your separate approval, named in plain words, at the time. This plan is for review.

## Preconditions the owner should settle first

1. **Independent review of the later amendments.** Runs 2 and 3 and amendments R2-PA-2 and R2-PA-3 were not reviewed by the independent reviewer (you waived that gate twice). Recommended: have them review both amendments and the run reports before release text claims "qualified under amendment".
2. **The version string.** The candidate carries `2.0.1.dev0` in `nl2sql/__init__.py` and `pyproject.toml` (a test keeps them equal). Releasing as 2.0.1 means changing that one line, which changes the runtime code hash from the qualified `ca1dff40…`. Options: (a) accept a one-line version bump as outside the qualified behaviour and say so in the release notes (recommended, with an AST comparison showing only that literal changed); (b) release as a pre-release name. The final hash and the provenance of the released build differ either way.
3. **Whether the live tooling ships.** `ledger_proxy.py`, `live_runner.py`, the three case files and their authoring scripts, and `scripts/capture_live.py` are evaluation tooling. Recommended: ship them (they are how the claim can be re-examined), under `evaluation/qualification/`, with the receipts in `docs/r2/`.
4. **The AI-assistance disclosure placement** (open since R1), and whether any release text names the reviewer, which the standing rule says it must not.

## What goes into the release

* **Runtime:** candidate `1e49111` (CORR-01 fix; per-session state and temporary-directory handling; provenance metadata; client credential handling), plus the version line.
* **Release engineering and documentation:** P1 (Makefile targets, skip guard, install check, CI jobs), P7 guides and design notes.
* **Tests:** the 96 new offline tests (suite 2274 passed, 11 skipped, 1 xfailed at the candidate) and the scripted qualification tier.
* **Evidence:** offline qualification report, the live reports for the three runs, the accounting and matrix files, the freeze manifests, and the public receipts. Private raw replies, session state, screenshots and transcripts stay out.
* **Not included:** private reference material, the independent reviewer's sealed material, and any sealed-case labels.

## Assembly steps (all local until approved)

1. Create `release/v2.0.1` from `main` at `5fd97bb` locally.
2. Merge, in order: `r2/offline-candidate` (which contains the P-branches and the candidate documents), then the live-results branches (`r2/p5-live-results`, `r2/p5-amendment-2`, `r2/p5-amendment-3`, which already contain the tooling) so that history shows both failed runs. Resolve any matrix conflicts in favour of the generated matrix builder; do not hand-edit receipts.
3. Apply the version change (one commit), then run the AST confinement check against `1e49111` and expect exactly that literal changed.
4. Rebuild the generated documents and run `docs/r2/validate_r2_planning.py`.
5. In a fresh clone and clean pinned environment: `make check-install`, `make test` (expect 2274 passed at least), `make check-skips`, `make smoke-consultation`.
6. Update the README and `docs/` index with the measured accuracy, the interval, the failed original gate, the "List …" finding, the not-verified items, and the statement that two runs and two amendments were not reviewed.
7. Prepare the release notes and the changelog entry from those same facts; no claim stronger than the verdict wording.

## Approvals needed, each separately

* Push the release branch to the public repository.
* Open a pull request against `main` (CI runs on it; the CI jobs are still NOT_VERIFIED until then).
* Merge the pull request.
* Create the tag `v2.0.1` (the tag `v2.0.0` and its release stay untouched).
* Publish the GitHub release.

## Risks

* CI has not run the new jobs; a failure there would block the pull request.
* The released runtime hash will not equal the qualified one (the version line); the plan discloses this instead of hiding it.
* The measured accuracy interval is wide (58.4% to 91.9%) and the "List …" lookup finding is a product behaviour worth documenting; both appear in the notes.
* The two waived reviews are the largest credibility risk; step 1 above removes it.
