# Graph service evaluation (E13): deterministic relationship services

**Status: RESULTS RECORDED (§7).** §6 holds deterministic development observations on exposed material (class D; not held-out). §7 holds the independent evaluator's results on held-out cases. Campaign, budget and limits: [SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION](SUPPLEMENTARY_SYSTEM_DESIGN_EVALUATION.md) §7.

## 1. Question

The earlier comparisons varied inline foreign-key hints and a verbose relationship block *in the prompt* (ADR-03: 11/18 against 11/18, the block costing 37.4 percent more prompt tokens). That did not isolate the graph as a **deterministic system service**. This study separates its two services:

- **Discovery**: does the graph recover required tables that retrieval alone misses (bridge and neighbour tables), at what token cost and with how much irrelevant expansion?
- **Validation**: does relationship validation catch invalid joins, parallel-key ambiguity and fan-out that schema checks cannot, and does it falsely refuse legitimate joins?

It does **not** decide whether the verbose `JOINS`/`PATHS` text block should be removed (the first campaign's ablation removed only that block with inline foreign-key hints kept: 11/18 against 11/18; the confirmation campaign ran one strict diagnostic with no foreign-key text on 6 relationship-critical cases, 1/6 in every variant, 8,928 against 9,439 against 12,795 prompt tokens [I-CONF-D1]. That diagnostic varied **prompt text only**, with one arm run on the corrected build and two reused from the first campaign, and is not an ablation of the deterministic graph services; this study does not repeat it), and it does not claim that a declared key guarantees a correct grain.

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

(In the table, *defect* is a blocking finding and *advisory* a nonblocking one; §7.2 lists the finding kinds.) **What this shows, and what it does not.** Relationship validation catches every undeclared join, cartesian join, fan-out and key mismatch among the controls, and no schema-only variant sees any of them; the legitimate joins are never refused. **But the `fanout_risk` advisory has a precision problem:** it fired on 9 of 19 single-join statements that join a parent directly to its child, because both tables also share a grandparent (the advisory text says "separate child tables of one parent"). Nothing is blocked (it is an advisory), but a statement can be annotated as risky when it is not. This is a property of the published checker; it is reported, not fixed. Detection on constructed controls says nothing about the rate at which a model writes such statements; the evaluator's A1 proposals, replayed through V0 to V4, will.

**Authorisation-aware connectivity.** With `credit.credit_tradelines` removed from the catalogue, 150 cases whose reference needs it were run: 0 leaks of the hidden table into any pack text, table list, edge or path; 118 of 150 flagged `unconnected` honestly. With `income.income_records` removed: 41 cases, 0 leaks, 28 flagged.

**Scale (processing cost only).** On synthetic replications of the real structure: 100 tables, 140 edges: build 0.9 ms, connection P50 0.8 ms; 5,000 tables, 7,000 edges: build 114 ms, connection P50 4.4 ms. Copies do not connect to each other, so this is a lower bound.

## 7. Results on the independent population

### 7.1 Discovery (class C, no model call): 60 held-out cases (40 extraction and 20 relationship-critical)

| | complete required tables | relevant-table recall | tokens mean | graph-added tables | irrelevant share of those | gold tables connected | flagged `unconnected` | P50 / P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G0 | 0.767 (46/60) | 0.906 | 1,804 | 0.00 | none | 0.883 | 0.667 | 5.4 / 7.0 |
| G1 | 0.817 (49/60) | 0.921 | 1,853 (+49.5) | 0.10 | 0.500 | 0.917 | 0.650 | 5.4 / 7.3 |
| **G2 (published)** | **0.967 (58/60)** | **0.990** | **2,756 (+952.1)** | **2.10** | **0.889** | **0.983** | **0.033** | 6.6 / 24.9 |

Paired against G0: G1 recovered 3 required tables (all neighbours), lost none, made 3 cases complete (P95 +543 tokens). **G2 recovered 14 required tables (13 as bridges, 1 as a neighbour), lost 1, made 12 cases complete and none incomplete** (P95 +2,149 tokens). The evaluator's own implementation of the same comparison (BM25F anchors) agrees in direction: 49/60 to 57/60 complete; relationship-critical cases 15/20 to 20/20, bridge subtype 4/6 to 6/6.

**Authorisation.** With one referenced table removed from the principal's scope (5 informative cases): **0 dangling edges, 0 leaks** of the hidden name in connection, descriptions or pack text; cases that needed it were flagged `unconnected` honestly. In a separate offline authorisation probe on 2 cases, 2 of 2 statements naming the hidden table were blocked as `unknown_table` defects.

**Connectivity is not relevance.** 89% of the tables the graph added were not required: 126 tables were added over the 60 cases (2.10 each), of which 14 were required. The price of recovery is +952 mean context tokens.

### 7.2 Validation (class D): the checker on valid statements, mutants and probes

| set | n | blocking defect | advisory | findings |
| --- | ---: | ---: | ---: | --- |
| **valid statements** (reference statements validated on PostgreSQL 16.2) | 59 | **0** | 6 (10.2%) | `fanout_risk` 4, `parallel_fk` 3 |
| **semantic mutants** (wrong filter, window, aggregation, key, grain) | 75 | 1 (1.3%) | 20 (26.7%) | `integer_division` 1; `fanout_risk` 29, `parallel_fk` 3 |
| **structural probes** | 10 | 10 of 10 as expected | | undeclared join, cartesian join, unknown table, unknown column, integer division, unguarded denominator, parallel keys (advisory and mismatch), fan-out through a parent aggregate and through two children |

**Blocking defects and advisories are different things.** *Blocking defects* stop a statement before approval and are the checker's claims of structural invalidity: `undeclared_join`, `cartesian_join`, `unknown_table`, `unknown_column`, `integer_division` and `parallel_fk_mismatch` (the key used differs from the one the specification names). *Advisories* never block: `parallel_fk` (tables joined by several declared keys: an expected ambiguity warning, on 3 of 59 valid statements and in 2 findings on the 64 live statements), `fanout_risk` (a heuristic warning that a parent-to-child join may multiply rows: 4 of 59 valid statements, 14 findings live) and `unguarded_denominator`. A count of advisories is not a count of errors; the blocking counts are 0 of 59 valid statements, 1 of 75 mutants and 0 of 64 live statements.

So the checker **never blocked a valid statement**, caught every structural probe, and is **structural, not semantic**: 74 of 75 business-logic mutants passed with no blocking defect and 54 of 75 with no finding at all. The advisories on valid statements: 3 on the schema's real parallel-key pair, 3 on multi-table joins that were safe by grain. **This corroborates the development finding that `fanout_risk` annotates some valid statements (§6: 5 of 60 gold statements carry an advisory; here 4 of 59 carry `fanout_risk`).** Nothing is blocked by an advisory.

### 7.3 Variants V0 to V4 on the 64 statements the model proposed live (40 extraction and 24 from §7.4)

| variant | statements with a blocking defect | statements with an advisory | findings |
| --- | ---: | ---: | --- |
| V0 none, V1 schema | 0 | 0 | none |
| V2 all but relationship | 0 | 1 | `unguarded_denominator` 1 |
| V3 schema and relationship | 0 | 13 | `fanout_risk` 14, `parallel_fk` 2 |
| **V4 published** | **0** | **14** | `fanout_risk` 14, `unguarded_denominator` 1, `parallel_fk` 2 |

On real model output no variant found a **blocking** defect; the relationship checks raised **14 advisories that the schema checks cannot raise**. The evaluator did not adjudicate how many of those 14 were warranted, so the precision of the live advisories is **unknown**; the share of valid statements that carry an advisory (about 8 to 10 percent, §7.2) bounds the false-alarm side only roughly.

### 7.4 Downstream effect on 8 relationship-critical cases (live, G0, G1, G2; 24 requests)

| arm | published | strict | **computational** | row-count match | prompt tokens mean | wall per case |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G0 | 8/8 | 1/8 | 4/8 | 6/8 | 2,115 | 20.5 s |
| G1 | 8/8 | 1/8 | 4/8 | 6/8 | 2,115 | 18.6 s |
| G2 | 8/8 | 1/8 | 3/8 | **8/8** | 2,627 | 17.9 s |

G2 against G0: computational match 0:1 (p = 1.0), prompt tokens **+512** [+119, +923]. Too small to conclude anything about correctness: G2 repaired both row-count misses but the remaining errors were semantic (the parallel-key cases 0 of 2 and the fan-out cases 0 of 2 were still wrong).

### 7.5 Reading against §5

- *G2 recovers required tables over G0 in the independent population*: **occurred** (46/60 to 58/60; 14 recovered, 1 lost). The graph is justified **as a discovery service in class C** (retrieval coverage of the pack: held-out, paired, no model call; not downstream correctness), with +952 mean tokens and an irrelevant share of 0.89 as the stated price; **displacement** is 1 required table lost against 14 recovered. The register's "no relevance test on expansions" (ADR-10) is replaced by the measured share.
- *Relationship validation flags statements the schema checks pass*: **occurred** (probes and 14 live advisories), with no blocking defect on valid or live statements; about 8 to 10 percent of valid statements carry an advisory, mostly `fanout_risk` (development 5 of 60, held-out 6 of 59).
- *Discovery's effect on final correctness* is **not shown** (8 cases). A declared key does not guarantee a correct grain, and the checker does not replace semantic verification.
