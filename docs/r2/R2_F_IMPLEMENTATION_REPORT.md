# R2-F implementation report

Branch `r2/f-remediation`, from `e83c2e6`. Code commits `db36e60` (runtime, tooling) and `be09aa3` (test expectations). Remediation runtime `runtime_code_sha256` `f34108268bd112b43f460f00d44f387969b6ee1c8080f152b5e810349baf6f9b`; baseline `ca1dff408f4d4b9ed53dca96f07d414615095159e12fa116c8f242a486a36f05`. The institutional pack, authorization, approval, execution and the database are unchanged.

## Runtime changes

| Change | Root cause | File (`nl2sql/consultation/`) |
|---|---|---|
| `delivery` in the decision schema, before `action`; instructions separate records from answers | routing instructions | `prompts.py` |
| One bounded correction of `lookup` with `delivery = dataset` | no delivery semantics | `controller.py` `_settle_delivery` |
| A lookup is introduced as a one-off result, a profile as a data check | false "specification v1" label | `controller.py` `_submit` |
| A stated absence of a target is no target, in the contract and the feasibility note | contract defect | `spec.py` `declares_target`, `contract.py` |
| Grain-key order for specified datasets | unordered exports | `contract.py` `in_key_order` |
| "When the analyst names the columns wanted, the features are exactly those" | R2L-S2 | `prompts.py` |

## Impact and trade-offs

| Area | Expected effect |
|---|---|
| Model calls | none added for a consistent decision; one more for a contradictory one, inside the existing limit of four per turn |
| Tokens | about 190 more instruction tokens per decision, plus the short new field |
| Latency | a table request that moves from lookup to specification costs about 25 s more at Run 3 speeds, for the same two calls. Genuine lookups should not change |
| Quality | more table requests delivered with a key, contract and revision. **Not measured: only a live comparison can show it** |
| Statements | specified SQL gains a final `ORDER BY`; large exports pay for a sort |
| Compatibility | a decision without `delivery` behaves as before |

## New failure modes

| Failure | Bound |
|---|---|
| The model labels an answer as a dataset and writes a needless specification | measured as false extraction, gate G-F-3 |
| The model labels a dataset as an answer | not detectable by code; the lookup label tells the analyst |
| Correction uses the call a later SQL repair would need | only when the turn also searched the catalogue first; ends with the existing turn-limit message |
| An absent-target phrase outside the recognised set | behaves as in the baseline |
| A real target worded like an absence, without a source | narrow pattern with counter-examples in the tests; the statement would be sent for repair, not silently altered |
| The now effective extra-column check refuses a statement | one repair, then refusal; none of the 48 replayed statements is refused |

## Evaluation tooling

* `evaluation/qualification/paired_r2f.py` runs one arm and compares two, with its own scoring and gates.
* `live_runner.py`: the expected runtime hash is now a harness attribute. P5 scoring is untouched, and a live run of the P5 registrations is still refused on any runtime other than the one they were made for.

## Required requalification

The P5 result belongs to `ca1dff40…` and does not carry over. Before release this runtime needs the paired evaluation, whose cases also cover reuse, revision and authorization. Three P5 areas are not in it: the CORR-01 overlap probes, the browser session and profiling. They have offline coverage only on this runtime, and the owner should decide whether they need a short live repeat.
