# Graph service evaluation (E13): deterministic relationship services

**Status: DRAFT, independent results PENDING.** Deterministic development observations are recorded because they are reproducible properties of the runtime; they are not held-out evidence and not outcomes of the study.

## 1. Question

The earlier comparisons varied inline foreign-key hints and a verbose relationship block *in the prompt* (ADR-03: 11/18 against 11/18, the block costing 37.4 percent more prompt tokens). That did not isolate the graph as a **deterministic system service**. This study separates its two services:

- **Discovery**: does the graph recover required tables that retrieval alone misses (bridge and neighbour tables), at what token cost and with how much irrelevant expansion?
- **Validation**: does relationship validation catch invalid joins, parallel-key ambiguity and fan-out that schema checks cannot, and does it falsely refuse legitimate joins?

It does **not** decide whether the verbose `JOINS`/`PATHS` text block should be removed (that needs a run with inline hints also removed; `strict_no_fk` was never run and is not run here), and it does not claim that a declared key guarantees a correct grain.

## 2. Configurations

| | neighbours | bridges and paths | expansion | meaning |
| --- | :-: | :-: | :-: | --- |
| G0 | off | off | off | schema retrieval without any graph-assisted step |
| G1 | on | off | off | graph-assisted missing-table discovery |
| G2 | on | on | on | G1 plus explicit relationship paths and bridge tables: **the published retrieval** |
| G3 | on | on | on, unconditional | historical reference only (not requested) |

Validation variants (filters on the runtime checker's findings, never a change to execution): V0 none · V1 schema · V2 everything except relationship · V3 schema and relationship · V4 the published set. See the [design](SUPPLEMENTARY_COMPARATOR_DESIGN.md) §5.

## 3. Measures

Discovery (paired against G0, per case): required tables recovered and lost, cases made complete or incomplete, recovery by role (bridge, neighbour, expanded), relevant-table recall, **irrelevant expansion share**, token overhead (mean, P95), relationships present as declared edges and as chosen paths, **parallel-key pairs listed**, gold tables connected, `unconnected` flagged, processing latency. Validation: detection per control kind and variant, **false rejection of legitimate joins**, fan-out advisory precision. Authorisation: hidden-table leaks (must be 0) and honest `unconnected`. Scale: graph build and connection time as the catalogue grows.

**Connectivity is not relevance.** A path joining two tables says nothing about whether the question needs them: the report keeps *connected*, *required table present* and *irrelevant expansion* in separate columns, and never reads a valid path as an appropriate join.

## 4. Primary comparisons

| # | comparison | primary outcome |
| --- | --- | --- |
| Q1 | G2 against G0 | complete required-table coverage; required tables recovered; token overhead; irrelevant expansion share |
| Q2 | G1 against G0 | whether adjacency discovery alone recovers anything |
| Q3 | V4 against V1 on the evaluator's A1 proposals | undeclared joins, cartesian joins and fan-out flagged that schema checks pass |
| Q4 | V4 on legitimate statements | false rejections (defects) and false advisories |

## 5. How a result would be read

- G2 recovers required tables over G0 in the independent population → the graph is justified **as a discovery service** in class C, with its token overhead and irrelevant share stated as the price. The register's "no relevance test on expansions" (ADR-10) is replaced by the measured share.
- G2 recovers little → the discovery claim is withdrawn; the graph stays justified as a **validation** service (class D) and for feasibility and path reporting.
- A high irrelevant share is a trade-off, not a defect, **unless** it displaces required tables under the 4,000-token budget; displacement is counted separately.
- Relationship validation flags statements the schema checks pass → class D evidence for the validation role; false rejections or false advisories are stated beside it.

## 6. Deterministic development observations (class D; exposed material; `graph-dev`)

550 exposed cases (350 development scenarios of Datasets B and C, 200 masked Dataset A questions, with gold joins), no model, no embedding. Run record: [development_runs](development_runs/README.md).

**Discovery.**

| | complete required tables | relevant-table recall | tokens mean | graph-added tables | irrelevant share of those | relationships as edges | as paths | gold connected |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G0 | 0.311 | 0.584 | 1,755 | 0.0 | none | 0.258 | 0.219 | 0.913 |
| G1 | 0.311 | 0.587 | 1,788 | 0.08 | 0.930 | 0.258 | 0.219 | 0.913 |
| G2 | 0.496 | 0.761 | 3,265 | 3.78 | 0.838 | 0.577 | 0.472 | 0.978 |
| G3 (reference) | 0.555 | 0.792 | 3,265 | 4.69 | 0.847 | 0.651 | 0.472 | 1.000 |

Paired against G0: G1 recovered 3 required tables (all neighbours) and lost none, at +34 tokens; **G2 recovered 335 required tables (331 as bridges, 3 as neighbours, 1 expanded), lost 9, made 104 cases complete and 2 incomplete, at +1,510 tokens on average (P95 +2,332)**. Parallel foreign keys: only 3 of the 550 cases involve a pair linked by several declared keys (G2 listed the right key in 1 of 3), too few to conclude anything.

**Validation** (170 controls: 60 legitimate gold statements, 19 legitimate single-join statements built from the declared graph, 33 cartesian and 35 undeclared-join mutants of gold SQL, 19 fully declared fan-out statements, 2 parallel-key and 2 key-mismatch statements):

| control | n | expected | V1 schema only | V2 all but relationship | V4 published |
| --- | ---: | --- | --- | --- | --- |
| undeclared join | 35 | defect | 0 | 0 | **35** |
| cartesian join | 33 | defect | 0 | 0 | **33** |
| fan-out across sibling children (fully declared) | 19 | advisory | 0 | 0 | **19 advisories** |
| parallel keys joined | 2 | advisory | 0 | 0 | 2 |
| key named by the specification differs from the key used | 2 | defect | 0 | 0 | **2** |
| legitimate (gold) | 60 | none | 0 | 0 | 0 defects, **5 advisories** |
| legitimate single join (from the graph) | 19 | none | 0 | 0 | 0 defects, **9 advisories** |

**What this shows, and what it does not.** Relationship validation catches every undeclared join, cartesian join, fan-out and key mismatch among the controls, and no schema-only variant sees any of them; the legitimate joins are never refused. **But the `fanout_risk` advisory has a precision problem:** it fired on 9 of 19 single-join statements that join a parent directly to its child, because both tables also share a grandparent (the advisory text says "separate child tables of one parent"). Nothing is blocked (it is an advisory), but a statement can be annotated as risky when it is not. This is a property of the published checker; it is reported, not fixed. Detection on constructed controls says nothing about the rate at which a model writes such statements; the evaluator's A1 proposals, replayed through V0 to V4, will.

**Authorisation-aware connectivity.** With `credit.credit_tradelines` removed from the catalogue, 150 cases whose reference needs it were run: 0 leaks of the hidden table into any pack text, table list, edge or path; 118 of 150 flagged `unconnected` honestly. With `income.income_records` removed: 41 cases, 0 leaks, 28 flagged.

**Scale (processing cost only).** On synthetic replications of the real structure: 100 tables, 140 edges: build 0.9 ms, connection P50 0.8 ms; 5,000 tables, 7,000 edges: build 114 ms, connection P50 4.4 ms. Copies do not connect to each other, so this is a lower bound.

## 7. Results on the independent population (PENDING)

Discovery table by configuration and category; paired G2 against G0; irrelevant share and displacement; relationship validation of the evaluator's A1 proposals through V0 to V4; scope probe on the evaluator's cases; the evaluator's relationship-critical subgroup shown separately.
