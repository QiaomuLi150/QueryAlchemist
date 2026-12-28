# Repository restructuring plan (proposal for R2)

> **Status: a proposal.** R1 moved, renamed and removed nothing in the runtime. Every change below is a *candidate* for a separate assignment, **R2**, which needs the owner's approval. This page says exactly what R2 would change, what it would leave alone, what must be true before and after, and which decisions are the owner's.

Facts come from the [inventory](REPOSITORY_INVENTORY.md) and the [dependency map](RUNTIME_DEPENDENCY_MAP.md); the per-move importer counts below are computed from them.

## 1. Why restructure, and why carefully

**The cost of the present layout.** About half of `nl2sql/` (14.2k of 28.7k lines) is the v1.x consultant and experimental arms the v2.0.0 application never calls, a further 5.4k lines are imported at start-up without being called, and two mechanisms the default path depends on sit in packages named for milestones: the SQL statement gate in `diag/arms.py` and the retrieval engine in `m20/context.py`. A reader cannot find the architecture from the directory tree.

**The constraints that make a move risky.**
1. The qualified runtime `8c01879`, its pack `15a41e58…` and the release `v2.0.0` are identities that the evidence names. Any edit to `nl2sql/` creates a **new build** whose equivalence must be shown, not assumed.
2. `evaluation/supplementary/` is hash-verified (30 files) and imports 28 `nl2sql` modules by dotted path. It cannot be edited, so **every existing dotted path must keep importing the same objects.**
3. 103 test files, the v1.x harnesses and the documented commands (`python -m nl2sql.original_db.loader`, `python -m nl2sql.consultant.data`, `python scripts/build_knowledge.py`) name modules by path.
4. `pyproject.toml` keys package data by package name.

So the recommended technique is **move with identity-preserving compatibility, verified mechanically**, and the recommendation is to stop early (section 6).

## 2. What R2 would leave untouched

| Item | Why it stays |
|---|---|
| Behaviour of every module (R2 moves code verbatim; it does not rewrite it) | R2 is a layout change, not a redesign |
| `nl2sql/knowledge/data/` (the pack, manifest, corpus report) | pack identity `15a41e58…` |
| `evaluation/supplementary/**` | hash-verified frozen evaluator |
| `evaluation/receipts/**`, `evaluation/live/**` (with the pre-registrations), `evaluation/original_assets/**` | historical receipts and reproduction commands |
| `figures/**` existing files and `*.points.json`, `figures/FIGURE_VERIFICATION.json` | paths are recorded in verification receipts |
| `docs/evidence/FINAL_CLAIMS.*` (regenerated only by its tool), `docs/articles/EVIDENCE_TRACE*` | generated and traced |
| Public article addresses (`docs/articles/0N_*.md`, the blog pages and the notice pages of the 1.3 series) | published URLs |
| `LICENSE`, `RELEASE_IDENTITY.json`, `CHANGELOG.md` entries, release tags and releases | published records |
| `app/consultation_app.py` path and the launch command | the unambiguous demonstration command |
| CORR-01 | a documented limitation; fixing it is a separate qualified build |
| Retrieval defaults, the institutional knowledge, the frozen evaluator | no change |

## 3. The target layout (what a reader would see)

```
nl2sql/
  consultation/    controller, gateway, prompts, spec, progressive, export          the orchestration (unchanged)
  governance/      sqlcheck, contract, verify  (+ the statement gate)               SQL structure, output contract, verification
  retrieval/       context, docs, index, render, interfaces, trace, bm25f,
                   schema_index (was m20/context), budget (was consultant/budget)   schema RAG and context engineering
  graph/           relgraph                                                         relational graph services
  knowledge/       repository, service, reuse, xparam (was experience/xparam),
                   construct/                                                       the pack, reuse, offline construction
  state/           workspace (was consultant/workspace)                             versioned analytical state
  qa/              engine, session, authorization, config, charts, sqlguard         approval-bound execution (name kept)
  original_db/ pgtemp.py                                                            data identity and loading (unchanged)
  legacy/          consultant/, diag/ (arms), m20/ (arms), m21/, experience/ (service, xrepo),
                   retrieval arms, canon, m15ir                                     v1.x and experimental arms, marked as such
app/consultation_app.py                                                             unchanged; the other apps keep their paths
```

The proposal keeps `qa/` and `original_db/` where they are: renaming them would touch the most importers (41 and 16 test files) for the least gain.

## 4. Proposed changes, one by one

For each change: the importers (computed), dynamic or configuration dependencies, packaging, tests, the compatibility strategy, the reproducibility implication and the risk. **Compatibility strategy used throughout:** the old path keeps importing, and yields the *same module object* (`sys.modules` aliasing in a stub at the old path), so that attribute lookups, private names such as `workspace._core`, and `monkeypatch.setattr("old.path.name", …)` in tests behave identically.

### Tier A: documentation only (no runtime effect)

| # | Change | Notes |
|---|---|---|
| A1 | Replace `nl2sql/README.md` with the v2.0.0 map (the table of the [inventory](REPOSITORY_INVENTORY.md#2-the-nl2sql-package-in-numbers)) | the present file describes the v1.x defaults (finding F4). It is under `nl2sql/`, so it was **not** touched in R1 |
| A2 | Refresh `scripts/README.md`, `evaluation/README.md`, `tests/README.md`, `demo/README.md`, `figures/README.md`, `MANIFEST.md` for v2.0.0 | READMEs only |
| A3 | No relocation of historical documents | the index and banners (R1) already separate them; moving them would break external links for little gain |

### Tier B: non-runtime code

| # | Current to target | Importers | Dynamic or config | Packaging | Compatibility | Risk |
|---|---|---|---|---|---|---|
| B1 | `evaluation/{experiments,ep1,harness,l1_harness_v3,l2_harness_v2,live_runners,workload}` to a `evaluation/legacy_v1/` folder | tests and each other; 17 files of `experiments` import `consultant` | the v1.x receipts and registers record these paths | not packaged | **not recommended**: leave in place and mark in `evaluation/README.md` | high for no gain |
| B2 | `demo/` (v1.x) to `legacy/demo/` | documentation links only (`docs/demo/*`, READMEs) | `python demo/run_demos.py` is documented | not packaged | leave; its README already states v1.x | low value |

### Tier C: runtime-affecting (each needs the gates of section 5)

| # | Current path | Target path | Active importers (computed) | Dynamic or config dependencies | Packaging | Tests | Compatibility | Reproducibility | Risk |
|---|---|---|---|---|---|---|---|---|---|
| C1 | `nl2sql/consultant/workspace.py` | `nl2sql/state/workspace.py` | app 1, `evaluation/experiments` 1, **`evaluation/supplementary` 1 (frozen; imports `Workspace` and the private `_core`)**, `consultant` 3, `consultation` 1, scripts 1, tests 9 | none (state is JSON on disk, no module path in it) | none | 9 files | alias stub at the old path | the frozen evaluator keeps working because the alias returns the same module; saved states stay readable | low |
| C2 | `nl2sql/consultant/budget.py` | `nl2sql/retrieval/budget.py` | `evaluation/{ep1,l1_harness_v3,l2_harness_v2,live_runners}` 12, `consultant` 2, **`qa` 1, `retrieval` 1 (default path)**, tests 3 | `QA_TOKENIZER_DIR` selects the exact tokenizer | none | 3 files | alias stub | token counts must be byte-identical before and after (same function, same environment) | low |
| C3 | `nl2sql/retrieval/relgraph.py` | `nl2sql/graph/relgraph.py` | **`evaluation/supplementary` 2 (frozen)**, `evaluation/tools` 1, `consultation` 2, `retrieval` 2, tests 6 | none | none | 6 files | alias stub | none | low |
| C4 | `nl2sql/m20/context.py` | `nl2sql/retrieval/schema_index.py` | **`evaluation/supplementary` 3 (frozen)**, `evaluation/tools` 2, `m20` 2 (its `__init__` re-exports from it), `m21` 1, `retrieval` 3 (default path), tests 3 | `m20.enabled()` and environment switches read in the module | none | 3 files plus every retrieval test | alias stub; keep `nl2sql.m20` re-exporting the same names | retrieval output (context packs, token counts, rankings) must be identical on the whole development set | medium: it is the retrieval engine |
| C5 | `nl2sql/consultation/{sqlcheck,contract,verify}.py` | `nl2sql/governance/{sqlcheck,contract,verify}.py` | **`evaluation/supplementary` 6 (frozen)**, `evaluation/live` 1, `evaluation/tools` 1, several `consultation` modules, tests 7 | none | none | 7 files | alias stubs | the 10,033-statement reader check [C-J01] and the projection checks must pass unchanged | medium |
| C6 | `nl2sql/experience/xparam.py` | `nl2sql/knowledge/xparam.py` | `knowledge` 2 (incl. the offline verifier), `experience` 1, tests 2 | none | none | 2 files | alias stub | the pack rebuild must stay byte-identical (`15a41e58…`), because the offline verifier uses it | low |
| C7 | the function `check_sql` in `nl2sql/diag/arms.py` | `nl2sql/governance/statement_gate.py`, re-exported from `diag.arms` | `qa/engine.py`, `qa/authorization.py`, `m20/verify.py` and 15 test files import `diag.arms` | none | none | 15 files | the old name stays, bound to the same function object | a security-relevant function moves; verify by identical AST and by the statement-gate tests | **medium-high**; optional, do last |
| C8 | `qa/engine.py` module-level `from ..diag.arms6 import ARMS` and `qa/authorization.py` imports of `diag.d4` and `m20.verify` made lazy | in place | the whole default path | `QA_ARM`, `QA_ARM_REGISTRY` | none | 41 + 10 test files | behaviour-preserving edit of two runtime files | the only way to stop **loading** the arms at start-up; the registry selection must behave identically for every `QA_ARM_REGISTRY` value | medium; prerequisite of C10 |
| C9 | `nl2sql/consultant/` (37 modules) | `nl2sql/legacy/consultant/` physically, **logical path unchanged** (`nl2sql/consultant/__init__.py` sets `__path__` to the new folder) | 53 test files, 36 evaluation files, app 1, demo 1, scripts 3 | `python -m nl2sql.consultant.data`; `sandbox_worker.py` is started by `Path(__file__).with_name(...)`, so it moves with its package | **`pyproject.toml` package data for `nl2sql.consultant` (`*.json`) must be edited**, and `legacy` needs an `__init__` to be found by `setuptools` | 53 files | the `__path__` technique keeps every dotted path and every module `__name__` | v1.x receipts reproduce through the same names | medium-high |
| C10 | `diag/{d4,d6,d7,arms4,arms6,arms7}`, `m20/{adaptive,registry,verify}`, `m21/{intent,intent_arm,repair_arms,registry,context_arms}`, `experience/{service,xrepo}`, `retrieval/{arms,registry}`, `canon`, `m15ir`, `qa/db` | `nl2sql/legacy/arms/…`, same `__path__` technique | 16 + 9 + 5 test files, the arms' mutual imports, the harnesses | `QA_ARM_REGISTRY` lazy imports | package data none | 30 files | `__path__` aliasing per package; requires C8 first | the single-question application and v1.x harnesses must keep their results | high |

## 5. Gates: what must be true before and after

Every Tier C change is accepted only if all of these hold, measured in the **pinned environment** (Python 3.12.3, `requirements-dev.txt`), before and after, with the results recorded in a verification note:

1. **Full offline suite** identical: 2,186 passed, 3 skipped, 1 expected failure [C-M01], same test ids.
2. **Import-surface test** (new, added in R2): the set of every dotted path importable at `5fd97bb` (from the dependency-map tool) still imports, and for every moved module the old path returns the same module object (`old is new`).
3. **Verbatim-move check** (new): for each moved module, the AST with import statements normalised is identical to the original, so that "no behaviour change" is shown mechanically and not argued.
4. **Frozen evaluator:** `python -m evaluation.supplementary verify` reports 30 files unchanged, and the 109 evaluator tests pass (two invocations; one needs `QA_ORIGINAL_ASSETS_DIR`).
5. **Pack:** the pack rebuilt from the evaluation assets is byte-identical to `15a41e58…` (needs the restricted assets).
6. **Evidence tools:** `final_claims.py --check`, `check_docs.py`, `make_architecture_diagrams.py --check` and `runtime_dependency_map.py --check` (regenerated and reviewed, since the map changes by design).
7. **Retrieval equivalence** for C4: identical context packs on the 350 development scenarios.
8. **Statement-gate equivalence** for C7: identical accept and reject decisions on the 10,033 reference statements and the negative controls.

A step that cannot be verified in the available environment is **not done**; the R2 report says which.

## 6. Recommendation, sequencing and what it buys

| Phase | Content | Runtime edits? | Recommended |
|---|---|:-:|:-:|
| **R2-A** | Tier A: `nl2sql/README.md` and the other READMEs | no (one README under `nl2sql/`) | **yes** |
| **R2-B** | C1, C2, C3, C6 (leaf modules, low fan-out) | file moves with alias stubs | **yes, if the owner wants the architecture visible in the tree** |
| **R2-C** | C4, C5 | file moves with alias stubs | optional |
| **R2-D** | C8, C9, C10 (quarantine of the v1.x consultant and arms) | two runtime files edited | **defer**: largest benefit for readers, largest risk |
| not proposed | C7; renaming `qa/` or `original_db/`; B1; any behaviour change | | |

**Honest expectation.** R2-A plus R2-B makes the tree say what the architecture is (`state/`, `graph/`, `retrieval/` containing its own engine) at a cost of four stub files and no behaviour change. It does not shrink the repository, it does not remove the v1.x code, and it creates a new build identity whose equivalence rests on gates 1 to 8. If the goal is only a legible portfolio, **R1 already delivers most of that without touching the runtime**, and the right answer may be to stop there.

## 7. Decisions that are the owner's

| # | Decision | Options |
|---|---|---|
| D1 | Do R2 at all? | no (R1 is enough); A only; A and B; A to D |
| D2 | How to name the resulting build | keep `v2.0.0` as the reference and publish R2 as a patch release with the equivalence evidence; or do not publish a new release and keep R2 on `main` only |
| D3 | The version label `1.3.0` in `pyproject.toml`, `nl2sql/__init__.py` and `CITATION.cff` (finding F7) | leave; or set to 2.0.0 in a runtime-touching R2 step (the provenance test requires the first two to agree) |
| D4 | CI additions: evaluator tests, `check_docs.py`, diagram and dependency-map checks | add to `.github/workflows/ci.yml` (protected in R1) or not |
| D5 | Capture v2.0.0 screenshots and a transcript of the scripted session (needs the pinned environment and a browser; no model) | authorize or not |
| D6 | Extend the scripted demo model (`nl2sql/consultation/demo_model.py`) to cover profiling, reuse and revision offline | a runtime change; authorize or not |
| D7 | Where the AI-assistance disclosure sits | the maintainer removed it from the README in PR 37; R1 states it in the README's last section and in the evaluation overview, as the R1 brief asks. Keep, move or remove |
