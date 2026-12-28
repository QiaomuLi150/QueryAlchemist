# R2 offline implementation report

> Scope: the offline phases P1, P2, P3, P4 and P7 of the R2 plan, implemented on isolated branches and integrated on `r2/offline-candidate` after the protocol amendment R2-PA-1. No live inference, no embedding request, no P8 restructuring, no new mechanism, no push, merge, release or tag change. The qualified code commit is `1e49111eaf4181dc58780effdc02964f4adab664`; results are in the [offline qualification report](R2_OFFLINE_QUALIFICATION_REPORT.md).

## 1. Branches

All commits are authored as the repository's account, with no attribution trailers. Branch tips (the candidate branch also carries the documents and receipts committed after the qualified code commit):

| Branch | Tip | Subject of the tip commit |
|---|---|---|
| `r2/protocol-amendment` | `9439afb28305` | docs: R2 protocol amendment R2-PA-1 (reconciles independent protocol review R2-V0 with the P0 revision) |
| `r2/base` | `5f4395aa6444` | merge: corrected R1 candidate 5228cfa into the R2 amended protocol (base of the R2 offline work) |
| `r2/p4-corr01` | `0d37d3031eb0` | test(p4): lookups and profiles never pass through the projection contract (G-P4-5) |
| `r2/p2-metadata-provenance` | `9e22ac71fc03` | test(p2): fix the title check of the metadata test |
| `r2/p1-release-engineering` | `f6a0553ed7f0` | feat(p1): exact skip guard, served-process smoke, install check, honest CI labels, test-fast, v2 setup guides |
| `r2/p3-scripted-qualification` | `f3253baae9ae` | feat(p3): scripted operational qualification (T0 to T2): scenario tests, oracle self-tests, failure injection with recov |
| `r2/p7-documentation` | `61643c9c497a` | docs(p7): workload applicability, non-functional requirements, release architecture and alternatives, evidence gaps; COR |
| `r2/p5-readiness-tooling` | `8639bf058128` | tooling: metering proxy for the live tier (wire-attempt ceiling), tested offline against the scripted endpoint |
| `r2/offline-candidate` | `1e49111eaf41` | docs: related-work page marked not refreshed (G-P7-3); sources of two figures; two gate criteria made precise |

The branches were cut so that each phase can be reviewed alone: `r2/p4-corr01` and `r2/p2-metadata-provenance` from the common base (`r2/base`: the corrected R1 candidate merged with the amended protocol); `r2/p1-release-engineering`, `r2/p3-scripted-qualification` and `r2/p7-documentation` from the candidate that already held the phases they depend on. `r2/p5-readiness-tooling` holds the live-tier ledger proxy and is **not** part of the qualified candidate.

## 2. What each phase changed

**P4, CORR-01 maintenance correction** (`nl2sql/consultation/contract.py` and one test file; AST: nothing else in the runtime changed). A grain key that is also a feature is one output column. `established` is now decided on the specification as written, before de-duplication; features that name a key (case-insensitively) are the key column; repeats are removed case-insensitively, keeping the first spelling; an output column that repeats an agreed column is a `projection_extra` defect and can no longer pass as the one allowed target column (`SELECT k, k` with the target omitted); the delivered-column report says how many written features were the key. Preserved: the order check, the target allowance, the star behaviour, the unestablished-projection behaviour. 24 tests: contract level, 14 synthetic specification and statement pairs, end to end through the controller with the exported bytes read back (raw CSV header uniqueness, shape), and lookups and profiles shown not to pass through the contract. On the unpatched code 13 of them fail (qualification report, section 4).

**P2, metadata, model configuration and provenance.** Version 2.0.1.dev0 in `pyproject.toml`, `nl2sql/__init__.py` and `CITATION.cff` with descriptions that say what the product is; the `v2.0.0` tag and `RELEASE_IDENTITY.json` untouched. `NL2SQL_LLM_API_KEY` supplies the credential (unset or empty sends the constant as before); the client's representation and provider errors never show it, and the chained cause is dropped from provider errors. Delivered provenance gains `software_version`, `runtime_commit`, `runtime_code_sha256`, `pack_digest`, `model_id`, `execution_mode` (T1 in process, T2 scripted endpoint, T3 live) and `mode_label` from a new module `nl2sql/consultation/identity.py` (the endpoint address and the credential are never included); the page caption states the mode. A temporary directory too long for the PostgreSQL socket ends in one actionable error before anything is created. The throwaway database directory and the application's work directory are removed on every exit path; each page session gets its own saved-state directory. Negative secret-leak tests cover logs, exceptions, exports, ledger, saved state and rendered page state.

**P1, release engineering and onboarding.** `scripts/check_skips.py` with `tests/skip_allowlist.json`: the exact (nodeid, reason) allowlist, NOT_VERIFIED reporting, infrastructure skips and silent PostgreSQL loss caught, minimum passes per mandatory file. `scripts/consultation_smoke.py`: serves the application on a short temporary directory, loads real page sessions over the websocket, requires rendered verified content and no exception element, stops it by SIGTERM and checks orphans and leftovers. `scripts/check_install.py`: `pip check`, exact pins, runtime imports without pytest or ruff. Makefile targets `test` (with the guard), `test-fast`, `check-skips`, `check-install`, `smoke-consultation`; the old smoke target is labelled as the single-question application. CI: install check, guarded tests, served smoke, a runtime-only install job. Guides: `docs/guide/GETTING_STARTED.md`, `MODEL_REQUIREMENTS.md`, `TROUBLESHOOTING.md`.

**P3, scripted operational qualification.** `evaluation/qualification/`: a scripted OpenAI-compatible endpoint with request-shape and credential checks, fault injection and a wire ledger; independent oracles (execution, canonical row hash, three correctness tiers, raw CSV checks, denied-name scan, an export verifier); a manifest checker; the pre-registered case file (R2-T2-CASES-2, which supersedes -1, both kept) with an authoring script. `scripts/capture_demo.py` (browser capture, manifest, publication-safety scan). `tests/test_r2_p3_scripted_qualification.py` runs Q02 to Q10 as described in the qualification report.

**P7, documentation.** Four design pages (workload applicability, non-functional requirements, release architecture with alternatives, evidence gaps), the three setup guides, the CORR-01 status in the README, the register's ADR-22, the limitations page and the evaluation overview (v2.0.0 measurements stay attributed to v2.0.0), a not-refreshed banner on the related-work page, the regenerated dependency map.

## 3. New tests

| File | Tests |
|---|---:|
| `tests/test_corr01_output_contract.py` | 24 |
| `tests/test_r2_p1_release_engineering.py` | 15 |
| `tests/test_r2_p2_operational.py` | 15 |
| `tests/test_r2_p2_metadata.py` | 3 |
| `tests/test_r2_p3_scripted_qualification.py` | 39 |

## 4. Choices a reviewer should check

1. **`execution_mode` rules.** A chat client without an endpoint is T1; a client with an endpoint is T3 unless `QA_EXECUTION_MODE=T2` declares a scripted endpoint (an invalid value is an error; the variable cannot relabel a client without an endpoint). T0 is not produced by the consultation.
2. **`runtime_commit`** is `git rev-parse HEAD` of the checkout when git is available and `unknown` otherwise; `runtime_code_sha256` (the same definition the v1.x provenance used) identifies the code even without git.
3. **No automatic fallback for a long `TMPDIR`**: the application refuses with an actionable error instead of choosing another directory behind the user's back.
4. **A SIGKILL cannot be handled**, so it still leaves the temporary directories; the guides say so.
5. **The served smoke depends on Streamlit's websocket and protobuf messages** (Streamlit 1.67.0 is pinned); a Streamlit upgrade needs the smoke re-checked.
6. **The CORR-01 repeat rule** treats an unmatched output column named like an agreed column, or reading the same source column as an agreed key, as a repeat. A bare second reference to a key's source column under another name is a repeat; a computed expression is not.
7. **Provider errors lose their chained cause** (`from None`), so the exception text cannot carry the credential.
8. **A test file name list** in `make test-fast` is explicit; a new consultation test file must be added to it.

## 5. Findings of the implementation

Two defects were found by integration and fixed (an import-boundary violation; a receipt left out of a commit by an ignore rule) and the first case registration was superseded; all are in the qualification report, section 7 and 9. A star projection is not refused by the static gate (recorded in the evidence gaps).

## 6. Unchanged

`v2.0.0` and its release; the institutional pack; the frozen evaluator; the sealed evaluation material (never opened); the evidence matrix rows; the P0 and P1 receipts.
