# QueryAlchemist 2.0.1

A maintenance release of 2.0.0. It corrects a known defect, makes requests for a table arrive as a governed dataset more reliably, and makes the application easier to install, identify and check. It is still a research prototype on an artificial database: not a deployed service, not a universal NL2SQL system.

The institutional pack is unchanged (SHA-256 `15a41e581e13bd4ea780c9236b5de4cd793cb103439e11a51949376ffae4e20d`). `v2.0.0` and its release are unchanged.

## What changed

- **No repeated key column (`CORR-01`).** When the row key was also requested as a feature, 2.0.0 asked for it twice. It is now one column.
- **Requests for a table are treated as dataset requests.** The model now states whether the analyst receives nothing, an answer or a dataset. Before, wording such as "List the accounts whose …" often produced a one-off answer without a specification or export.
- **No stray column when there is no target.** A target described as "none" no longer lets an unrequested column through.
- **Reproducible exports.** A dataset without a stated order is ordered by its key.
- **Model credential.** `NL2SQL_LLM_API_KEY` supplies a key. It is never logged, shown or exported.
- **Provenance.** Each export names the software version, code commit, pack, model and execution mode, so a scripted run cannot be taken for a live one.
- **Cleaner operation.** Temporary directories are removed on exit, state is kept per session, and a temporary path that is too long gives one clear error.
- **Checks.** `make check-install`, `make test-fast`, `make smoke-consultation` and an exact guard on skipped tests.
- **Documentation.** A rebuilt README and index, architecture diagrams, a design story, setup guides and a fifth article.

No setting has to change when upgrading from 2.0.0. The row order of an exported dataset may differ, for the reason above.

## What was tested with a model

One model (Qwen3.8-27B), small sets, a shared server. This is development qualification. It is not an independent evaluation of accuracy and is not pooled with the 2.0.0 results.

| Check | Code | Result |
|---|---|---|
| First live qualification | before the routing fix | **not qualified**: 4 of 6 requests correct (5 needed), and no clarifying question asked. Overlap, reuse, revision, authorization and browser checks passed |
| Second, fresh cases | same | **not qualified**: 4 of 6 again; clarification 3 of 4 |
| Third, 20 fresh cases | same | 16 of 20 correct (95% interval 58% to 92%), reported and not gated |
| Sealed 22-case comparison, written by the independent reviewer | before and after the routing fix | **failed as scored**: 8 of 9 gates |
| Repeat of overlap, profiling and browser session | after the fix | passed: 42 requests, all gates |

Please read these with three facts in mind:

- **The accuracy gate was changed after it failed twice.** For the third set it became a reported figure. That does not turn the failures into passes. The reviewer did not check the second and third runs beforehand, but audited all three afterwards.
- **The sealed comparison has two readings.** As scored it failed, because one clarifying reply counted 101 words against a limit of 100. After the result, the reviewer ruled that list numbers and dashes are not words; under that ruling all nine gates are met. Both readings stand on record.
- **The routing gain is promising, not proven.** Table requests delivered correctly as datasets went from 5 of 10 to 10 of 10, with none lost (exact McNemar p = 0.0625). In four of the five gains the old code had the right rows but returned them as an answer. It cost 8.5% more prompt tokens and 17.8% more completion tokens on that set.

**The release build itself was not run with a model.** The live runs of the final code used version `2.0.1.dev0`. The only difference in the application code is the version string:

| | Runtime code SHA-256 |
|---|---|
| Ran live (`2.0.1.dev0`) | `f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b` |
| This release (`2.0.1`) | `6c783d547805935169765d88bacf35fa8d3456f100d63305d24499d8e4e4c22d` |

A test puts the old string back and checks that the first hash results. The independent reviewer accepted the live evidence for this release on that condition.

## Known limitations

- Whether a dataset means what the analyst intended is never established; the analyst's approval is the control.
- For some vague requests the model recommends directions instead of asking. Clarifying replies became longer.
- Three behaviours have only offline tests on the final code: correcting a contradictory delivery decision, refusing reuse for a different question, and refusing an old approval after a revision. The last two passed live before the routing fix.
- 11 checks need evaluation files that are not redistributed. A public clone reports them as `NOT_VERIFIED`, not as passed.
- No authenticated identity and no durable jobs. One model, one database, one platform.

The reviews and scoring were automated and model-based, not human peer review. No legal clearance and no production-readiness claim is made.

More: [limitations](../LIMITATIONS_AND_BOUNDARIES.md), [evidence gaps](../design/EVIDENCE_GAPS.md), [qualification record](../r2/README.md), [release identity](RELEASE_IDENTITY_v2.0.1.json).
