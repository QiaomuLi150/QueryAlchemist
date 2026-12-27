"""The evidence-to-claim matrix of the final candidate (and the versioned history it builds on), written as CSV, JSON and a Markdown table.

    python evaluation/tools/final_claims.py            # writes docs/evidence/FINAL_CLAIMS.{csv,json,md}
    python evaluation/tools/final_claims.py --check    # writes nothing; exits 1 if a recomputable value disagrees with its receipt or a public evidence path is missing

Every claim about the final candidate whose value can be recomputed from a shipped file (the knowledge pack, its corpus report, the aggregate live receipt, the retrieval
diagnostics) IS recomputed here, and the row records `recomputed: yes`. Historical rows (other versions, other data) are labelled with their version and are never evidence about
the final candidate. Pending rows are placeholders for the independent evaluation; they carry no value."""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "nl2sql/knowledge/data"
REC = ROOT / "evaluation/receipts/final_milestone"
OUT = ROOT / "docs/evidence"
FINAL = "7249200 (tree 97dee2f1; pack 3ca039c9)"
CORR = "corrected candidate (pack 15a41e58; development material and tests)"
IND = "7249200, independent evaluation (aggregates transcribed)"
RC = ROOT / "evaluation/receipts/release_correction"
INDR = ROOT / "evaluation/receipts/independent/independent_aggregates_7249200.json"
FIELDS = ["claim_id", "version", "experiment", "workload", "comparator", "metric", "value", "evidence", "reproduce", "limitation", "publication", "recomputed"]


def load():
    rep = json.loads((PACK / "CORPUS_REPORT.json").read_text())
    pack = json.loads((PACK / "institutional_pack.json").read_text())["entries"]
    man = json.loads((PACK / "MANIFEST.json").read_text())
    live = json.loads((REC / "live_qualification.json").read_text())
    diag = json.loads((REC / "experience_retrieval_diagnostics.json").read_text())
    return rep, pack, man, live, diag


def rj(name):
    return json.loads((RC / name).read_text())


def claims():
    rep, pack, man, live, diag = load()
    t = [e for e in pack if e["kind"] == "template"]
    ctl = (sum(e["executable"]["verification"]["controls"]["detected"] for e in t), sum(e["executable"]["verification"]["controls"]["applicable"] for e in t))
    kinds = rep["retained"]["by_type_kind"]
    ex = rep["executable"]
    st = rep["structure"]
    qa = live["phase_q_by_arm"]
    ra = live["phase_r_by_arm"]
    g = {(r["floor"], r["margin"]): r for r in diag["offer_rule_grid"]}
    sel, base = g[(18, 1.4)], g[(12, 1.0)]
    misdirected = [r for r in live["phase_q_rows"] if r["arm"] == "D1" and any(x.startswith("KE-B-") for x in r["references"])]
    sm = live["smoke"]
    tot = live["requests_total"]
    build = "QA_ORIGINAL_ASSETS_DIR=... python scripts/build_knowledge.py --out DIR"
    live_cmd = "python evaluation/live/final_campaign.py --out DIR --url URL (needs a model endpoint; see evaluation/live/PREREGISTRATION_FINAL.md)"
    diag_cmd = "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/experience_retrieval_diagnostics.py --out FILE"
    R = []

    def add(cid, version, experiment, workload, comparator, metric, value, evidence, reproduce, limitation, publication, recomputed="yes"):
        R.append(dict(zip(FIELDS, [cid, version, experiment, workload, comparator, metric, value, evidence, reproduce, limitation, publication, recomputed])))

    # ---------------------------------------------------------------- final candidate: offline knowledge construction
    pk = "nl2sql/knowledge/data/CORPUS_REPORT.json"
    add("F-K01", CORR, "knowledge construction", "Dataset A + B/C construction splits", "none", "cases read / reserved not read",
        f"A {rep['corpus']['dataset_a_cases']}; B {rep['corpus']['dataset_b_construction_scenarios']} (reserved {rep['corpus']['dataset_b_reserved_not_read']}); C {rep['corpus']['dataset_c_construction_scenarios']} (reserved {rep['corpus']['dataset_c_reserved_not_read']})",
        pk, build, "all construction cases are construction-covered, never unseen", "eligible")
    add("F-K02", CORR, "reference SQL execution", "Dataset A", "none", "executed / invalid / empty", f"{rep['reference_statements']['executed']} / {rep['reference_statements']['invalid']} / {rep['reference_statements']['empty_result']}",
        pk, build, "execution success is not semantic correctness", "eligible")
    add("F-K03", CORR, "structural analysis", "Dataset A", "none", "distinct exact / concrete / abstract signatures", f"{st['distinct_exact_signatures']} / {st['distinct_concrete_signatures']} / {st['distinct_abstract_signatures']}",
        pk, build, "structural similarity is not semantic equivalence", "eligible")
    add("F-K04", CORR, "structural analysis", "Dataset A", "none", "parameter-variant groups (cases)", f"{st['parameter_variant_groups']} ({st['cases_in_parameter_variant_groups']})", pk, build, "", "eligible")
    add("F-K05", CORR, "pattern discovery", "Dataset A", "none", "intents / patterns / representatives", f"{st['distinct_analytical_families_by_intent']} / {st['distinct_patterns']} / {rep['selection']['representatives']}",
        pk, build, "pattern = intent + coarse shape; a few pattern pairs are near-duplicates", "eligible")
    add("F-K06", CORR, "knowledge distillation", "all construction material", "raw question-answer pairs (10,490 cases)", "retained entries (pattern/template/recipe/playbook), bytes",
        f"{rep['retained']['entries']} ({kinds['A/pattern']}/{kinds['A/template']}/{kinds['B/recipe']}/{kinds['C/playbook']}), {rep['retained']['index_bytes']} bytes", pk, build,
        "entry-count compression only; says nothing about usefulness", "eligible")
    add("F-K07", CORR, "independent template verification", "verification candidates", "none", "verified / accepted (parameterised, exact-only) / rejected",
        f"{ex['attempted']} / {ex['accepted']} ({ex['parameterised']}, {ex['exact_only']}) / {ex['rejected']}", pk, build, "all rejections: timestamp columns (time-zone-dependent date literals)", "eligible")
    add("F-K08", CORR, "independent template verification", "66 accepted templates", "SQL mutants of each template", "mutants detected / applicable", f"{ctl[0]} / {ctl[1]}",
        "nl2sql/knowledge/data/institutional_pack.json (executable.verification.controls)", build, "not all mutants detected; detection is on four data conditions only", "eligible")
    add("F-K09", CORR, "coverage", "Dataset A", "none", "statements equal to an accepted template up to literals", f"{rep['coverage']['cases_equal_to_an_accepted_template_by_concrete_signature']} / 10000",
        pk, build, "construction-corpus membership, NOT a natural-workload hit rate", "eligible")
    add("F-K10", CORR, "coverage", "86 patterns", "none", "patterns with an executable template", f"{rep['coverage']['patterns_with_executable_template']} / {st['distinct_patterns']}", pk, build,
        "the rest are reference-only", "eligible")
    add("F-K11", CORR, "construction cost and determinism", "full build", "a second build", "seconds; model calls; pack identity",
        f"about {round(rep['elapsed_s'])} s (shared host); {man['model_calls']} model calls; pack SHA-256 {man['pack_sha256'][:12]}... identical on rebuild (frozen pack 3ca039c9... likewise)", pk + "; docs/REPRODUCE.md", build,
        "elapsed time measured on a shared host", "eligible")
    # ---------------------------------------------------------------- final candidate: retrieval of references (offline diagnostics)
    dr = "evaluation/receipts/final_milestone/experience_retrieval_diagnostics.json"
    add("F-R01", FINAL, "recipe retrieval, in-sample", "490 construction first messages", "none", "own-topic recipe is the top hit", f"{diag['recipe_top1_is_own_topic_in_sample']} / {diag['messages']}", dr, diag_cmd,
        "in-sample: the recipes were built from these topics; a retrieval figure, not a quality result", "eligible")
    add("F-R02", FINAL, "recipe offer rule", "410 messages of non-hold-out topics; 80 of 4 calibration topics", "floor 12 without margin",
        "own-topic offered; neighbour offered when own recipe removed", f"selected (18, 1.4): {sel['own_topic_offered']}/{sel['messages']} and {sel['neighbour_offered_when_own_absent']}/{sel['calibration_messages']}; baseline (12, 1.0): {base['own_topic_offered']}/{base['messages']} and {base['neighbour_offered_when_own_absent']}/{base['calibration_messages']}",
        dr, diag_cmd, "the rule was chosen on the pre-rebuild pack (87% and 2%); values here are for the shipped pack", "eligible")
    add("F-R03", FINAL, "playbook retrieval", "490 first messages, two-fold hold-out by topic", "chance 1/12", "scenario-type accuracy of cue words",
        f"{diag['playbook_type_accuracy_topic_holdout']['correct']} / {diag['playbook_type_accuracy_topic_holdout']['messages']}", dr, diag_cmd, "first message only", "eligible")
    # ---------------------------------------------------------------- final candidate: live development qualification
    lr = "evaluation/receipts/final_milestone/live_qualification.json"
    add("F-L01", "a3b4081 code, qualification pack (4 topics held out)", "D0 vs D1 consultation", "8 held-out scenarios (exposed development)", "D0 (schema RAG + graph only)",
        "all required tables in context (first and last decision)", f"D0 {qa['D0']['tables_all_found']}/8; D1 {qa['D1']['tables_all_found']}/8 (same at the last decision)", lr, live_cmd,
        "out-of-coverage robustness only; 8 scenarios, one run each", "eligible (descriptive)")
    ld = live["phase_q_last_decision_by_arm"]
    add("F-L02", "a3b4081 code, qualification pack", "D0 vs D1 consultation", "8 held-out scenarios", "D0", "required tables found (context of the first decision / of the last decision of the turn)",
        f"first: D0 {qa['D0']['found_tables']}/{qa['D0']['required_tables']}, D1 {qa['D1']['found_tables']}/{qa['D1']['required_tables']}; last: D0 {ld['D0']['found']}/{ld['D0']['required']}, D1 {ld['D1']['found']}/{ld['D1']['required']}",
        lr, live_cmd, "no demonstrated improvement; the two measures differ only where the model asked to retrieve (one D1 run)", "eligible (descriptive)")
    b31 = next(r for r in live["phase_q_rows"] if r["scenario"] == "B-0031" and r["arm"] == "D1")["coverage_by_decision"]
    b31d0 = next(r for r in live["phase_q_rows"] if r["scenario"] == "B-0031" and r["arm"] == "D0")["coverage_by_decision"]
    add("F-L03", "a3b4081 code, qualification pack", "D0 vs D1 consultation", "8 held-out scenarios", "D0", "D1 runs offered a neighbouring topic's recipe; effect on the affected run",
        f"{len(misdirected)} / 8; in B-0031 the accepted expansion displaced a required table at the first decision ({b31['first_decision']['found']}/{b31['required']} vs D0 {b31d0['first_decision']['found']}/{b31d0['required']}); "
        f"after a model-directed retrieval the last decision saw {b31['last_decision']['found']}/{b31['required']}", lr, live_cmd,
        "graph validation does not test relevance; the displacement was transient in this run", "eligible (descriptive)")
    add("F-L04", "a3b4081 code, qualification pack", "D1 vs D2 reuse", "5 template questions (exact, number, category, near miss, repeat)", "D1 (references, no reuse)",
        "delivered correct vs independent oracle / attempts", f"D1 {ra['D1']['correct']}/{ra['D1']['questions']}; D2 {ra['D2']['correct']}/{ra['D2']['questions']} (repeat not delivered in either)", lr, live_cmd,
        "conditional correctness differs from all-attempt completion", "eligible (descriptive)")
    add("F-L05", "a3b4081 code, qualification pack", "D1 vs D2 reuse", "5 template questions", "D1", "model calls; tokens", f"D1 {ra['D1']['model_calls']} vs D2 {ra['D2']['model_calls']}; {ra['D1']['tokens']} vs {ra['D2']['tokens']}",
        lr, live_cmd, "latency not claimed (shared-server contention)", "eligible (descriptive)")
    add("F-L06", "a3b4081 code, qualification pack", "D1 vs D2 reuse", "5 template questions", "none", "verified reuse hits; false reuse", f"{ra['D2']['reused']} hits; {ra['D2']['false_reuse']} false reuse",
        lr, live_cmd, "small workload; zero observed is not a rate", "eligible (descriptive)")
    r4 = live["phase_r_shipped_pack_confirmation"]
    add("F-L07", "29a4675 (shipped pack)", "reuse confirmation", "same 5 questions, D2 only", "none", "levels reached / correct",
        "; ".join(f"{x['kind']}: {x['level'] or 'miss'}" for x in r4) + f"; correct {sum(1 for x in r4 if x['agrees_with_independent_reference'])}/{len(r4)}", lr, live_cmd, "one run", "eligible (descriptive)")
    add("F-L08", "a3b4081 code", "smoke: fully specified request", "1 written request", "independent reference SQL", "clarifications; model calls; strict equality",
        f"{int(sm['S1_fully_specified']['asked_clarification'])}; {sm['S1_fully_specified']['model_calls']}; {sm['S1_fully_specified']['comparison']['correct_strict']} ({sm['S1_fully_specified']['comparison']['got_rows']} rows)",
        lr, live_cmd, "one request; a second (Streamlit) run produced only a specification", "eligible (descriptive)")
    add("F-L09", "a3b4081 code", "smoke: governed profiling", "1 request", "none", "model wrote SQL; approved and run; established vs not-established wording",
        f"no; {sm['S3_profile']['approved_and_run']}; {sm['S3_profile']['reply_states_not_established']}", lr, live_cmd, "one table per approval", "eligible (descriptive)")
    add("F-L10", "a3b4081 code", "smoke: revision", "1 dialogue", "none", "earlier approval refused after revision", str(sm["S4_revision"]["old_approval_refused"]), lr, "python evaluation/live/final_s4.py --out DIR",
        "", "eligible (descriptive)")
    add("F-L11", "a3b4081 code", "smoke: deadline", "1 turn, deadline 12 s", "none", "failure; wall seconds; session usable; reported as clarification",
        f"{sm['S5_deadline']['failure']}; {sm['S5_deadline']['wall_s']}; {sm['S5_deadline']['session_usable']}; {sm['S5_deadline']['reported_as_clarification']}", lr, live_cmd,
        "the abandoned HTTP request runs to its own bounded timeout", "eligible (descriptive)")
    add("F-L12", "a3b4081 code", "Streamlit with the deployed model", "2 requests", "none", "exceptions; reuse events", f"{sm['streamlit']['exceptions']}; {[e['level'] for e in sm['streamlit']['reuse_events']]}",
        lr, "python evaluation/live/run_streamlit_final.py --out DIR", "one run", "eligible (descriptive)")
    add("F-L13", "final campaign", "inference budget", "all live runs of the milestone", "pre-registered cap 120", "recorded requests / failed; prompt and completion tokens",
        f"{tot['requests']} / {tot['failed']}; {tot['prompt_tokens']} and {tot['completion_tokens']} (at most {live['unrecorded_inflight_requests_at_most']} unrecorded in-flight)", lr, "",
        "phase R exceeded its phase cap (re-runs); total cap held", "eligible")
    # ---------------------------------------------------------------- final candidate: mechanisms and regression
    add("F-M01", FINAL, "test suite", "offline suite (embedded PostgreSQL, scripted model)", "Stage 3A candidate (2,080 passed)", "passed / skipped / expected failure",
        "2134 / 3 / 1", "private run log (developer-run on the candidate code)", "make test (with QA_ORIGINAL_ASSETS_DIR for the asset tests)", "developer-run; CI not yet run on this tree", "eligible", "no")
    add("F-M02", FINAL, "admission policy", "tests", "none", "ordinary users cannot admit; confirmation is intent only; wrong-population SQL never reused",
        "established (tests)", "tests/test_knowledge_controller.py; tests/test_stage3a_controls.py", "python -m pytest tests/test_knowledge_controller.py tests/test_stage3a_controls.py", "mechanism, not a rate", "eligible", "no")
    add("F-M03", FINAL, "verification negative controls", "tests", "none", "wrong operator, wrong count, capped count (equal on original only), unparsable question all rejected",
        "established (tests)", "tests/test_knowledge_verification.py", "python -m pytest tests/test_knowledge_verification.py", "", "eligible", "no")
    add("F-M04", FINAL, "reliability controls (approval ownership, staleness, column redaction, CTE fan-out, integer division, negative literals, tamper)", "8 controls", "Stage 2 candidate (2 of 8)",
        "controls passed", "8 / 8 (runner adapted to the read-only admission policy)", "private", "independent runner", "the original runner assumes user-confirmed admission and cannot run unadapted",
        "confirmed independently on 7249200 (I-E10, adapted controls 8/8); published in v2.0.0", "no")
    # ---------------------------------------------------------------- recovery stages on the original database (historical versions of this system)
    add("R-01", "Stage 1 (92f43b2), original database", "schema retrieval", "Dataset A as written (names its tables)", "plain BM25", "table recall (BM25F / BM25)", "99.93% / 99.91%",
        "docs/RETRIEVAL_FIRST_CONTEXT.md", "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/retrieval_diagnostics.py", "questions name their tables: shows grounding, not discovery", "eligible as summary; raw receipts private", "no")
    add("R-02", "Stage 1 (92f43b2)", "schema retrieval", "Dataset A single-table, names removed (4,911)", "plain BM25", "table recall (BM25F / BM25)", "90.1% / 93.8%", "docs/RETRIEVAL_FIRST_CONTEXT.md",
        "python evaluation/tools/retrieval_diagnostics.py", "BM25F not better on this catalogue", "eligible as summary; raw receipts private", "no")
    add("R-03", "Stage 1 (92f43b2)", "schema retrieval", "350 B/C development first messages", "none", "all required tables / share of required tables", "41.4% / 74.7%", "docs/RETRIEVAL_FIRST_CONTEXT.md",
        "python evaluation/tools/retrieval_diagnostics.py", "first message only", "eligible as summary; raw receipts private", "no")
    add("R-04", "Stage 2 (8378677)", "progressive retrieval and the insufficiency flag", "350 development scenarios", "single retrieval", "flag precision / recall; all tables found (loop vs single)",
        "55.6% / 52.9%; 40.0% vs 41.1%", "docs/CONSULTATION.md", "python evaluation/tools/retrieval_diagnostics.py", "the deterministic loop adds no recall", "eligible as summary; raw receipts private", "no")
    add("R-05", "Stage 1 (92f43b2)", "context cost", "100-table catalogue", "full catalogue", "tokens (catalogue part)", "4,000 budget vs 26,660 for the whole catalogue in the same format",
        "docs/RETRIEVAL_FIRST_CONTEXT.md", "python evaluation/tools/retrieval_diagnostics.py", "token estimator over-counts by about 20%", "eligible", "no")
    add("R-06", "Stage 3A (c5a41ff), live", "progressive and model-directed retrieval", "22 development scenarios answered", "deterministic loop", "all required tables (single / loop / model-directed); model chose to retrieve",
        "27% / 27% / 27%; 1 of 22", "docs/LIVE_QUALIFICATION_STAGE3A.md", "", "8 of 30 timed out; one model", "eligible as summary; raw receipts private", "no")
    add("R-07", "Stage 3A (c5a41ff), live", "inference behaviour", "Stage 3A campaign", "none", "requests; timeouts at 180 s", "121; 13", "docs/LIVE_QUALIFICATION_STAGE3A.md", "", "shared server, about 8 tokens/s", "eligible as summary", "no")
    # ---------------------------------------------------------------- earlier versions on other data (design history only)
    hv = "v1.2.1 / v1.3.0 (seven-table consultant on a Home Credit-style synthetic sample)"
    add("H-01", hv, "E-P1 paired evaluation", "24 sealed consultations (20 supported)", "same model writing SQL directly", "correct supported datasets", "14/20 vs 19/20 (exact p 0.125)",
        "evaluation/evidence/live/ep1; docs/evidence/EVALUATION_REGISTER.md", "evaluation/live_runners/", "different system and data: never evidence about the final candidate", "eligible (historical)", "no")
    add("H-02", "v1.3.0 (same)", "308-case question bank", "308 cases", "direct SQL from schema / with context", "correct datasets; wrong datasets published", "99 vs 132 vs 158; 67 vs 109 vs 78",
        "docs/evaluation/QUESTION_BANK_EVALUATION_V130.md", "", "different system and data", "eligible (historical)", "no")
    add("H-03", "v1.2.1 (same)", "E-P2 data plane", "546 governed runs, up to 10,027,398 aggregate rows over 7 tables", "direct reference", "digests equal to an independent oracle; governed/direct latency at the largest tier",
        "546/546; 5.1 to 10.8 times", "evaluation/reports/EP2_SCALABILITY_REPORT.md; evaluation/evidence/ep2", "bash evaluation/harness/run_ep2.sh", "different system and data; not the 100-table database", "eligible (historical)", "no")
    add("H-04", "v1.2.1 (same)", "E-P3-A control plane", "5,663 scripted workflows", "none", "correct; isolation violations; double approval -> one execution", "5663/5663; 0; 96/96",
        "evaluation/reports/EP3A_CONCURRENCY_REPORT.md; evaluation/evidence/ep3a", "bash evaluation/harness/run_ep3a.sh", "scripted model; different system", "eligible (historical)", "no")
    add("H-05", "v1.2.1 (same)", "E-P3-C complete-workflow concurrency", "20 consultations at concurrency 1, 4, 8", "concurrency 1", "correct datasets per minute; incorrect publications",
        "0.34 / 0.96 / 1.28; 1 at each level", "evaluation/evidence/live/ep3c; docs/evidence/EVALUATION_REGISTER.md", "evaluation/live_runners/", "different system and data", "eligible (historical)", "no")
    add("H-06", "private development history (M3-M21)", "dense hybrid retrieval, BM25F on 100-5,000-table metadata catalogues, typed orchestration vs ReAct, M8-B cache qualification",
        "various", "various", "various", "maintainer-reported values in docs/PROJECT_HISTORY.md", "docs/PROJECT_HISTORY.md", "", "records not in this repository; not re-verified; design evolution only", "not eligible as evidence", "no")
    # ---------------------------------------------------------------- the independent evaluation of the frozen candidate (transcribed)
    I = json.loads(INDR.read_text())
    ir = "evaluation/receipts/independent/independent_aggregates_7249200.json"
    icmd = "none: aggregates transcribed from the independent evaluation's reports; the evaluation's own harness and sealed cases are not part of this repository"
    ilim = "independent aggregate of 7249200; not a measurement of the corrected candidate"
    ipub = "published in v2.0.0"

    def iadd(cid, exp, workload, comparator, metric, value, limit=""):
        add(cid, IND, exp, workload, comparator, metric, value, ir, icmd, (limit + "; " if limit else "") + ilim, ipub, "transcribed")
    e2, e3, e4, e5, e1 = I["I-E2"], I["I-E3"], I["I-E4"], I["I-E5"], I["I-E1"]
    res = I["resources"]
    iadd("I-R01", "inference accounting", "all independent live waves", "pre-registered cap 800 calls", "requests ok / timeouts / errors / unknown usage; prompt and completion tokens",
         f"{res['live_calls_used']} of {res['live_calls_cap']} ok {res['ok']} / {res['timeouts']} / {res['errors']} / {res['unknown_usage_calls']}; {res['prompt_tokens']} and {res['completion_tokens']}; latency median {res['latency_s']['p50']} s, P95 {res['latency_s']['p95']} s, max {res['latency_s']['max']} s")
    iadd("I-O1", "wave 0b gate, unseen sealed cases", "7 paired SQL cases; 11 SQL cases", "direct SQL", "correct (full system vs direct); full system on 11", f"{I['I-O1']['full_system_correct']}/{I['I-O1']['paired_sql_n']} vs {I['I-O1']['direct_sql_correct']}/{I['I-O1']['paired_sql_n']}; {I['I-O1']['full_system_correct_all']}/{I['I-O1']['all_sql_n']}", "small n")
    iadd("I-E1", "retrieval, fixed ranker", "350 development scenarios of B and C", "single-shot against deterministic clause loop", "complete-context recall (BM25 single / loop; BM25F single / loop); P95 ms single / loop",
         f"{e1['bm25']['single_complete_recall']} / {e1['bm25']['progressive_complete_recall']}; {e1['bm25f']['single_complete_recall']} / {e1['bm25f']['progressive_complete_recall']}; {e1['bm25']['single_ms_p50_p95'][1]} / {e1['bm25']['progressive_ms_p95']} (BM25)", "exposed development scenarios")
    iadd("I-E1M", "retrieval on name-masked questions", "1,000 Dataset A questions, table names removed", "BM25 against BM25F", "complete-context recall; mean tokens", f"{e1['masked_dataset_a_n1000']['bm25']} vs {e1['masked_dataset_a_n1000']['bm25f']}; {e1['masked_dataset_a_n1000']['tokens_bm25'][0]} vs {e1['masked_dataset_a_n1000']['tokens_bm25f'][0]}", "Dataset A is historically exposed")
    iadd("I-E2", "SQL extraction, unseen", "20 requests", "direct SQL by the same model", "correct / wrong published / calls / prompt tokens",
         f"full {e2['full_system']['correct']}/20, {e2['full_system']['wrong_published']}, {e2['full_system']['calls']}, {e2['full_system']['prompt_tokens']}; direct {e2['direct_sql']['correct']}/20, {e2['direct_sql']['wrong_published']}, {e2['direct_sql']['calls']}, {e2['direct_sql']['prompt_tokens']}; McNemar p {e2['mcnemar_p']}", "no accuracy difference; fewer wrong publications at 2.1x the calls; n = 20")
    iadd("I-E3", "partially specified requests, unseen", "10 requests: 5 non-SQL, 5 SQL-eligible", "a chat baseline", "forced SQL on non-SQL (full / chat); strict SQL match (full / chat)",
         f"{e3['forced_sql_full_system']} / {e3['forced_sql_chat_baseline']}; {e3['strict_sql_match_full_system']} / {e3['strict_sql_match_chat_baseline']}; calls {e3['calls']['full_system']} vs {e3['calls']['chat_baseline']}", "misses were extra or omitted columns and a parallel-key advisory; n = 10")
    iadd("I-E4", "exploratory consultation, unseen", "10 requests, blinded rubric out of 32", "a chat baseline", "mean score full / chat; difference and 95% interval; completion tokens",
         f"{e4['full_system']} / {e4['chat_baseline']}; {e4['difference']} [{e4['bootstrap_ci_95'][0]}, {e4['bootstrap_ci_95'][1]}]; {e4['completion_tokens']['full_system']} vs {e4['completion_tokens']['chat_baseline']}", "uncertain; rubric scored by an agent, not a human")
    iadd("I-E5", "relationship text block, matched pairs", "18 pairs", "inline foreign-key hints only", "correct with / without block; discordant pairs; prompt tokens",
         f"{e5['with_block_correct']}/18 vs {e5['without_block_correct']}/18; {e5['discordant'][0]} vs {e5['discordant'][1]}; +{e5['prompt_token_increase_pct']}%", "no accuracy change at n = 18 (no discordant pair), inline foreign-key hints kept; a strict no-foreign-key-text variant was not run in this campaign (the confirmation campaign ran one on 6 cases, prompt text only: I-CONF-D1)")
    a6, b6 = I["I-E6A"], I["I-E6B"]
    iadd("I-E6A", "compact pack against raw Q&A", "80 queries", "10,490-entry raw index", "entries; bytes; median ms; family diversity", f"{a6['entries']['compact']} vs {a6['entries']['raw']}; {a6['bytes']['compact']} vs {a6['bytes']['raw']}; {a6['ms_median_p95']['compact'][0]} vs {a6['ms_median_p95']['raw'][0]}; {a6['family_diversity']['compact']} vs {a6['family_diversity']['raw']}")
    iadd("I-E6B", "reference ablation, executable reuse off", "24 matched pairs", "references off", "covered recipes injected; uncovered requests with an irrelevant playbook; calls; action changes",
         f"{b6['covered_recipe']['injected']}/{b6['covered_recipe']['n']}; {b6['uncovered']['irrelevant_playbooks']}/{b6['uncovered']['n']}; {b6['calls']['with']} vs {b6['calls']['without']}; {b6['action_changes']}", "downstream benefit not established")
    off, lv = I["I-E6C_offline"], I["I-E6C_live"]
    iadd("I-E6C-off", "template eligibility, offline", "66 shipped templates", "none", "eligible for exact reuse; families blocked", f"{off['l1_exact_eligible']}/{off['templates']}; {', '.join(off['broken_families'])}", "defect: output aliases recorded as physical columns (corrected in v2.0.0: see C-T01)")
    iadd("I-E6C-safety", "reuse safety, offline", "66 templates", "none", "out-of-domain rejected; near misses; semantic changes; paraphrases reused", f"{off['domain_violations_rejected']}; {off['near_misses_rejected']}; {off['semantic_changes_rejected']}; {off['paraphrases_reused']}")
    iadd("I-E6C-live", "executable reuse, live", "6 matched pairs (4 eligible, 2 negative)", "reuse off", "hits; false reuse; call / prompt-token / completion-token / wall reduction on hits",
         f"{lv['hits']}/{lv['eligible']}; {lv['false_reuse']}; {lv['reductions_pct']['calls']}% / {lv['reductions_pct']['prompt_tokens']}% / {lv['reductions_pct']['completion_tokens']}% / {lv['reductions_pct']['wall']}%", "4 eligible questions")
    p7 = I["I-E7"]["points"]
    iadd("I-E7", "metadata scale, metadata-only", "60 tasks; 100 to 5,000 tables", "none", "median ms; median tokens; complete-table recall",
         "; ".join(f"{x['tables']}t {x['ms_p50_p95'][0]} ms, {x['tokens_p50_p95'][0]}, {x['all_required']}" for x in p7), "metadata only; the extra tables are not real data")
    p8 = I["I-E8"]["points"]
    iadd("I-E8", "governed execution against direct, populated PostgreSQL", "10,000 / 100,000 / 1,000,000 rows", "direct execution", "median ms direct / governed; verification P95 ms",
         "; ".join(f"{x['rows']}: {x['direct_ms_p50_p95'][0]} / {x['governed_ms_p50_p95'][0]}; {x['verify_ms_p50_p95'][1]}" for x in p8), "per-scale oracle matched at every scale")
    p9 = I["I-E9_infra"]["points"]
    iadd("I-E9i", "application concurrency, scripted model", "1 to 16 concurrent sessions", "none", "sessions per second", "; ".join(f"{x['c']}: {x['sessions_per_s']}" for x in p9), "measures the application, not a model")
    p9l = I["I-E9_live"]["points"]
    iadd("I-E9L", "live concurrency, full system", "1, 2, 4 sessions on the shared server", "concurrency 1", "sessions per second; speed-up", "; ".join(f"{x['c']}: {x['sessions_per_s']}" for x in p9l) + "; 2.53x at 4", "three points; preliminary; GPU-bound; no capacity claim")
    m = I["I-E10"]["mutants"]
    iadd("I-E10", "reliability controls and deadlines", "adapted control set; deadline controls", "none", "controls passed; deadline abort; bare TimeoutError", f"{I['I-E10']['adapted_controls']}; {I['I-E10']['deadline_abort_s']} s with the late reply discarded; one escape (corrected in v2.0.0: see C-X02)")
    iadd("I-E10M", "mutation controls of the template verification", "66 accepted templates", "none", "mutants detected / applicable; undetected", f"{m['detected']} / {m['applicable']} ({m['detected_pct']}%); {m['undetected']}", "the denominator is 283 (an earlier summary said 279)")
    iadd("I-W05", "historical exposure", "Dataset A; B and C final-test splits", "none", "status", f"{I['I-W05']['dataset_a']}; {I['I-W05']['bc_final_test']}", "none of these is held-out evidence for the system")
    # ---------------------------------------------------------------- the release corrections (corrected candidate; development material and tests)
    pdiff, el, elb = rj("pack_difference.json"), rj("template_eligibility_after.json"), rj("template_eligibility_before_7249200_pack.json")
    prog, sel, sw, pin, ext = rj("progressive_retrieval_bm25.json"), rj("reference_selection.json"), rj("reference_selection_sweeps.json"), rj("required_table_pinning.json"), rj("projection_extractor.json")
    rcm = "evaluation/receipts/release_correction/"
    build = "QA_ORIGINAL_ASSETS_DIR=... python scripts/build_knowledge.py --out DIR"

    def cadd(cid, exp, workload, comparator, metric, value, evidence, reproduce, limit="", pub="eligible (development evidence)", recomputed="yes"):
        add(cid, CORR, exp, workload, comparator, metric, value, evidence, reproduce, limit, pub, recomputed)
    cadd("C-P01", "pack difference", "192 entries", "frozen pack 3ca039c9", "entries changed / byte-identical / added or removed; pack bytes",
         f"{pdiff['entries_changed']} / {pdiff['entries_byte_identical']} / 0; {pdiff['frozen']['bytes']} -> {pdiff['corrected']['bytes']}; changed fields: {', '.join(pdiff['changed_fields'])}", rcm + "pack_difference.json", build,
         "the corrected pack is a different artefact: digest 15a41e58 replaces 3ca039c9")
    cadd("C-P02", "pack determinism", "two consecutive builds", "none", "pack and manifest byte-identical", f"{pdiff['rebuild']['pack_byte_identical']}; {pdiff['rebuild']['manifest_byte_identical']}", rcm + "pack_difference.json", build, "the corpus report differs only in elapsed seconds")
    cadd("C-T01", "template eligibility", "66 shipped templates, real consultation path, original database", "the frozen pack", "eligible for exact reuse (frozen / corrected)",
         f"{elb['eligible']}/{elb['templates']} / {el['eligible']}/{el['templates']}; families blocked before: {sum(1 for v in elb['by_family'].values() if v == '0/3')}, after: {sum(1 for v in el['by_family'].values() if v != '3/3')}",
         rcm + "template_eligibility_after.json; " + rcm + "template_eligibility_before_7249200_pack.json", "python evaluation/tools/check_template_eligibility.py --pack DIR", "no model; fresh approval required for each")
    cadd("C-T02", "template results", "66 templates run after approval", "independent pandas reference", "statements equal to the reference; delivered after approval",
         f"{el['result_matches_reference']}/{el['templates']}; {el['delivered_after_approval']}/{el['templates']}", rcm + "template_eligibility_after.json", "python evaluation/tools/check_template_eligibility.py", "the original database only")
    cadd("C-R01", "progressive retrieval, own run", "350 development scenarios of B and C", "single-shot", "complete-context recall; P95 ms (single / clause loop / corrected default)",
         f"{prog['single']['all_required_found']} / {prog['progressive_clause_loop']['all_required_found']} / {prog['progressive_default']['all_required_found']}; {prog['single']['ms_p95']} / {prog['progressive_clause_loop']['ms_p95']} / {prog['progressive_default']['ms_p95']}",
         rcm + "progressive_retrieval_bm25.json", "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/retrieval_diagnostics.py --insufficiency --out FILE", "exposed development scenarios; the harness defines recall differently from the independent one")
    fr, sl = sel["results"][0], sel["results"][1]
    cadd("C-S01", "reference selection: playbooks", "490 construction first messages, two-fold hold-out by topic", "frozen rule", "precision when offered; coverage; abstention (frozen / corrected)",
         f"{fr['playbook']['precision_when_offered']} / {sl['playbook']['precision_when_offered']}; {fr['playbook']['coverage']} / {sl['playbook']['coverage']}; {fr['playbook']['abstention_rate']} / {sl['playbook']['abstention_rate']}",
         rcm + "reference_selection.json", "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/reference_selection_eval.py --out FILE", "labels from the assets; selected and measured on the same exposed material")
    cadd("C-S02", "reference selection: off-domain requests", "12 requests written for this evaluation", "frozen rule", "requests that received any reference (frozen / corrected)",
         f"{fr['off_domain_controls']['with_any_offer']}/12 / {sl['off_domain_controls']['with_any_offer']}/12 (playbooks {fr['off_domain_controls']['with_playbook']} / {sl['off_domain_controls']['with_playbook']})", rcm + "reference_selection.json",
         "python evaluation/tools/reference_selection_eval.py", "the 12 requests informed the choice of floors, so they are a development control, not a test")
    cadd("C-S03", "reference selection: recipes", "20 covered-topic requests in new wording; 245 half-split messages", "frozen rule", "own recipe offered (paraphrase); uncovered-topic false offers (half-split) (frozen / corrected)",
         f"{fr['recipe_paraphrase']['offered_own']}/20 / {sl['recipe_paraphrase']['offered_own']}/20; {fr['recipe']['uncovered_false_offer_rate']} / {sl['recipe']['uncovered_false_offer_rate']}", rcm + "reference_selection.json",
         "python evaluation/tools/reference_selection_eval.py", "recipe floor 18 and margin 1.4 kept; uncovered-topic offers remain about 9%")
    cadd("C-S04", "reference selection: patterns", "765 held-out Dataset A questions", "frozen rule", "precision; coverage (frozen / corrected)",
         f"{fr['pattern']['precision_when_offered']} / {sl['pattern']['precision_when_offered']}; {fr['pattern']['coverage']} / {sl['pattern']['coverage']}", rcm + "reference_selection.json", "python evaluation/tools/reference_selection_eval.py", "")
    cadd("C-S05", "reference selection sweeps", "playbook, recipe and pattern grids", "none", "settings evaluated",
         f"playbook {len(sw['playbook'])}; recipe {len(sw['recipe'])}; pattern {len(sw['pattern'])}", rcm + "reference_selection_sweeps.json", "python evaluation/tools/reference_selection_eval.py --sweeps FILE", "no recipe floor/margin beat 18 and 1.4 without a disproportionate rise in uncovered-topic offers")
    cadd("C-X01", "required-table pinning", "350 development scenarios of B and C, required tables as must_include", "the frozen inclusion order", "scenarios with a required table missing; packs over 4,000 tokens; maximum tokens (frozen / corrected)",
         f"{pin['legacy']['with_a_required_table_missing']} / {pin['current']['with_a_required_table_missing']}; {pin['legacy']['packs_over_the_nominal_budget']} / {pin['current']['packs_over_the_nominal_budget']}; {pin['legacy']['tokens_max']} / {pin['current']['tokens_max']}",
         rcm + "required_table_pinning.json", "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/required_table_pinning_check.py --out FILE", "the 13,384-token request limit is unchanged")
    cadd("C-X02", "bare TimeoutError", "regression controls", "frozen candidate", "turn outcome", "model_unavailable, session and agreed specification intact; the controls fail without the fix", "tests/test_release_correction_timeout.py",
         "python -m pytest tests/test_release_correction_timeout.py", "", "eligible (tests)", "no")
    cadd("C-J01", "output-name reader", "10,033 reference statements (Dataset A; development and validation B/C)", "PostgreSQL result description", "reader agrees; declines",
         f"{ext['by_source'].get('A:agree', 0) + ext['by_source'].get('B:agree', 0) + ext['by_source'].get('C:agree', 0)} / {ext['statements']}; {ext['reader_declines_to_name_columns']}", rcm + "projection_extractor.json", "QA_ORIGINAL_ASSETS_DIR=... python evaluation/tools/projection_extractor_check.py --out FILE", "validates the machinery, not model compliance")
    mu = ext["mutation_control"]
    cadd("C-J02", "output contract mutation control", "contracts derived from the statements' own columns", "none", "own statement passes; dropped feature flagged; extra column flagged",
         f"{mu['own_statement_passes']}/{mu['contracts']}; {mu['missing_feature_flagged']}/{mu['missing_feature_tried']}; {mu['extra_column_flagged']}/{mu['extra_column_tried']}", rcm + "projection_extractor.json", "python evaluation/tools/projection_extractor_check.py", "whether a real model keeps the contract is unmeasured")
    sm2 = rj("live_smoke.json")
    ptot = sm2["requests_attempted"]
    ok_proj = sum(1 for r in sm2["P"] if r.get("contract_status") == "no_defect")
    t_ok = [r for r in sm2["T"] if r["reuse_level"] == "L1" and r["model_sql_calls"] == 0 and r["agrees_with_independent_reference"]]
    cadd("C-L01", "live smoke, release defaults", "3 projection requests (one a revision) and 3 restored template families", "none", "model requests ok / failed; projection no_defect; restored templates reused at L1 with 0 model SQL calls and equal to the reference",
         f"{ptot['ok']} / {ptot['failed']} (of the 20 allowed); {ok_proj}/{len(sm2['P'])}; {len(t_ok)}/{len(sm2['T'])}", rcm + "live_smoke.json", "python evaluation/live/correction_smoke.py --out FILE (needs a model endpoint)",
         "a smoke, not an evaluation: the model kept the contract on every first attempt, so the repair path was not exercised; one delivered dataset restricted the population because the model's own specification did (not caught by design)", "eligible (descriptive)")
    cadd("C-M01", "offline test suite", "full suite on the corrected candidate, asset tests enabled", "7249200 (2,134 passed)", "passed / skipped / expected failure", "2186 / 3 / 1 (983 s)",
         "private run log (developer-run)", "make test (with QA_ORIGINAL_ASSETS_DIR)", "developer-run; CI not yet run on this tree", "eligible", "no")
    # ---------------------------------------------------------------- independent confirmation of the corrected candidate (rows exist once its aggregates file does)
    CONF = ROOT / "evaluation/receipts/independent/independent_aggregates_8c01879.json"
    conf = json.loads(CONF.read_text()) if CONF.exists() else None
    cver = "corrected candidate 8c01879 (pack 15a41e58), independent confirmation (aggregates transcribed)"
    cr = "evaluation/receipts/independent/independent_aggregates_8c01879.json"
    cnone = "none: aggregates transcribed from the independent evaluation's hand-off; its harness and sealed cases are not part of this repository"
    cpub = "published in v2.0.0"
    cnote = "independent aggregate of the corrected candidate only, never pooled with the 7249200 campaign; no default or threshold was tuned on it"
    if conf is None:
        for k, name in [("A", "template eligibility and reuse"), ("B", "references enabled against disabled"), ("C", "extraction, projection and consultation"), ("D", "retrieval and strict relationship diagnostic"), ("E", "reliability")]:
            add(f"P-CONF-{k}", CORR, f"independent confirmation {k}: {name}", "new sealed cases (not accessed)", "per the independent protocol", "pending", "PENDING", "to be supplied by the independent evaluator", "", "no default or threshold is tuned on these results", "pending", "no")
    else:
        def cadd2(cid, exp, workload, comparator, metric, value, limit=""):
            add(cid, cver, exp, workload, comparator, metric, value, cr, cnone, (limit + "; " if limit else "") + cnote, cpub, "transcribed")
        rs, mA, mB, mC, mD, mE = conf["resources"], conf["P-CONF-A"]["metrics"], conf["P-CONF-B"]["metrics"], conf["P-CONF-C"]["metrics"], conf["P-CONF-D"]["metrics"], conf["P-CONF-E"]["metrics"]
        cadd2("I-CONF-R01", "inference accounting", "all confirmation waves", f"cap {rs['cap_calls']} calls", "requests ok / timeouts / errors / unknown usage; prompt and completion tokens; latency",
              f"{rs['calls']} of {rs['cap_calls']}: {rs['ok']} / {rs['timeouts']} / {rs['errors']} / {rs['unknown_usage']}; {rs['prompt_tokens']} and {rs['completion_tokens']}; median {rs['latency_s']['p50']} s, P95 {rs['latency_s']['p95']} s, max {rs['latency_s']['max']} s")
        cadd2("I-CONF-A1", "template eligibility, offline", "66 shipped templates (corrected pack)", "7249200: 51/66 [I-E6C-off]", "eligible / executed on PostgreSQL / restored families / byte-identical rebuild",
              f"{mA['offline_eligible']} / {mA['offline_pg_ok']} / {mA['restored_after_template_metadata_defect']} / {mA['byte_identical_rebuild']}")
        cadd2("I-CONF-A2", "reuse safety, offline", "66 templates", "none", "numeric L2; categorical L2; out-of-domain rejected; near misses rejected; paraphrase hits; revoked or stale digests rejected; write admission blocked",
              f"{mA['l2_numeric']}; {mA['l2_categorical']}; {mA['domain_rejected']}; {mA['near_miss_rejected']}; {mA['paraphrase_hits']}; {mA['revoked_table_col_stale_digests_rejected']}; {mA['admission_write_blocked']}")
        cadd2("I-CONF-A3", "reuse, live", "5 restored template families, 1 numeric L2, 1 near miss", "none", "hits; calls per hit; false reuse; natural cold reuse on unseen extraction cases",
              f"{mA['live_5_restored_families']}; {mA['live_l2_num']}; {mA['live_near_miss']}; {mA['cold_unseen_f2_reuse_hits']}", "7 live cases")
        cadd2("I-CONF-B1", "references enabled against disabled, live", "12 new cases (6 recipe, 2 pattern, 2 novel combination, 2 misleading), executable reuse off", "references off",
              "off-domain leaks (offline / live misleading / live novel); relevant recipe retrieved; calls; prompt tokens; downstream SQL match",
              f"{mB['offline_uncovered_leaks']}; {mB['live_misleading_irrelevant_leaks']}; {mB['live_novel_combo_recipe_leaks']}; {mB['live_relevant_recipe_retrieved']}; {mB['calls_b3r_vs_b3er']}; {mB['prompt_tokens_b3r_vs_b3er']}; {mB['downstream_sql_match']}",
              "downstream SQL match 0/2 in both arms: no benefit shown; references stay opt-in")
        r, c = "exp_d_rawqa_vs_compact_n6.rawqa.", "exp_d_rawqa_vs_compact_n6.compact."
        cadd2("I-CONF-B2", "compact pack against raw Q&A, live", "6 new cases", "raw Q&A index of Dataset A", "calls; prompt tokens; SQL match; off-domain noise (raw / compact)",
              f"{mB[r+'calls']} / {mB[c+'calls']}; {mB[r+'prompt_tokens']} / {mB[c+'prompt_tokens']}; {mB[r+'sql_match']} / {mB[c+'sql_match']}; {mB[r+'off_domain_noise']} / {mB[c+'off_domain_noise']}", "n = 6")
        a1, b4 = "exp_a_f2_16_b1_vs_b4r.B1.", "exp_a_f2_16_b1_vs_b4r.B4-R."
        cadd2("I-CONF-C1", "extraction, release defaults against direct SQL", "16 new unseen SQL requests", "direct SQL by the same model", "strict match; delivered; wrong published; calls; prompt tokens (direct / system); paired McNemar",
              f"{mC[a1+'match']} / {mC[b4+'match']}; {mC[a1+'delivered']} / {mC[b4+'delivered']}; {mC[a1+'wrong_pub']} / {mC[b4+'wrong_pub']}; {mC[a1+'calls']} / {mC[b4+'calls']}; {mC[a1+'prompt_tokens']} / {mC[b4+'prompt_tokens']}; "
              f"{mC['exp_a_f2_16_b1_vs_b4r.paired_mcnemar.B4R_only']} vs {mC['exp_a_f2_16_b1_vs_b4r.paired_mcnemar.B1_only']} discordant, p = {mC['exp_a_f2_16_b1_vs_b4r.paired_mcnemar.exact_p']}",
              "tie on strict match; conditional correctness of delivered 11/14; one cause of a miss is CORR-01")
        p2 = "exp_b_p2_8_b1chat_vs_b3r."
        cadd2("I-CONF-C2", "multi-turn consultation, structured against chat", "8 new cases (4 SQL-eligible, 4 not)", "a chat baseline", "SQL-eligible strict match; forced SQL; governed profiling on degenerate-data traps; revision invalidation; calls; prompt tokens (chat / structured)",
              f"{mC[p2+'sql_eligible_4.B1-CHAT']} / {mC[p2+'sql_eligible_4.B3-R']}; {mC[p2+'forced_sql_on_4_non_sql.B1-CHAT']} / {mC[p2+'forced_sql_on_4_non_sql.B3-R']}; {mC[p2+'governed_profiling_on_2_degenerate_traps.B1-CHAT']} / {mC[p2+'governed_profiling_on_2_degenerate_traps.B3-R']}; {mC[p2+'revision_invalidation.B3-R']}; {mC[p2+'calls_b1c_vs_b3r']}; {mC[p2+'prompt_tokens_b1c_vs_b3r']}",
              "n = 8; one structured-arm miss chose a wrong grain while keeping its own output contract: the contract does not check the request-to-specification step")
        cadd2("I-CONF-C3", "finding CORR-01 (minor)", "live confirmation", "none", "observed; effect", f"{conf['finding_corr_01']['summary']}; {conf['finding_corr_01']['observed']}",
              "not fixed, by the owner's decision: the proposed one-line fix would change the confirmed runtime and needs separate qualification")
        e = "exp_e_strict_kg_n6."
        cadd2("I-CONF-D1", "strict relationship diagnostic", "6 relationship-critical cases", "inline hints plus text block (the first candidate's full pack)", "correct; prompt tokens (no foreign-key text on the corrected build / block removed / full pack)",
              f"{mD[e+'G0_strict_no_fk_8c01879c.match']} / {mD[e+'G1_block_only_7249200c.match']} / {mD[e+'G2_full_pack_7249200c.match']}; {mD[e+'G0_strict_no_fk_8c01879c.prompt_tokens']} / {mD[e+'G1_block_only_7249200c.prompt_tokens']} / {mD[e+'G2_full_pack_7249200c.prompt_tokens']}",
              "only the first arm was run on the corrected build; the other two were reused from the 7249200 campaign (context verified byte-identical); n = 6; measures prompt text, not the deterministic graph")
        cadd2("I-CONF-D2", "retrieval defaults and pinning", "release defaults; a case previously refused for context budget", "7249200", "clause loop default; the previously refused case", f"{mD['clause_decomposition_default']}; {mD['pinning_regression_previously_refused_case']}")
        cadd2("I-CONF-E1", "reliability", "bare timeout, deadline, authorization probe, targeted tests, full suite", "7249200: one bare-timeout escape", "bare TimeoutError handled; deadline abort; late reply discarded; authorization probe; targeted tests; full suite",
              f"{mE['bare_TimeoutError_handled']}; {mE['deadline_0_35s_abort_s']} s; {mE['late_reply_discarded']}; {mE['authorization_probe_check']}; {mE['targeted_pytest_8c01879c']}; {mE['full_suite_receipt_8c01879c']}")
    # ---------------------------------------------------------------- the supplementary system-design study (E11 to E16), independent evaluation (transcribed)
    SUP = ROOT / "evaluation/receipts/independent/independent_aggregates_supplementary_788524a.json"
    if SUP.exists():
        S = json.loads(SUP.read_text())
        sr = "evaluation/receipts/independent/independent_aggregates_supplementary_788524a.json"
        sver = "v2.0.0 (runtime 8c01879, pack 15a41e58) with supplementary harness 788524a, independent evaluation (aggregates transcribed)"
        sver_standalone = "v2.0.0 (runtime 8c01879, pack 15a41e58); the independent evaluator's standalone offline scripts, not harness 788524a code paths (aggregates transcribed)"
        scmd = "none: aggregates transcribed from the independent evaluation's hand-off; its harness runs are documented in docs/supplementary/SUPPLEMENTARY_COMPARATOR_DESIGN.md and its cases are not part of this repository"
        spool = "independent aggregate of the supplementary study only, never pooled with the 7249200 or 8c01879 campaigns or with the development observations"
        snotes = {"live": spool + "; one model, one run per case and arm; 4 to 40 cases per slice",
                  "nomodel": spool + "; no generative model call, so the one-model caveat does not apply; ranking or coverage, not downstream correctness; slice sizes as stated",
                  "analytic": spool + "; an analytical projection or arithmetic on the receipt's values, not a measurement"}
        skind = {"I-SUP-E12a": "nomodel", "I-SUP-E12b": "nomodel", "I-SUP-E12c": "nomodel", "I-SUP-E13a": "nomodel", "I-SUP-E13b": "nomodel", "I-SUP-E14a": "nomodel", "I-SUP-E14c": "analytic", "I-SUP-E14d": "analytic"}
        sstandalone = {"I-SUP-E12c", "I-SUP-E14a"}

        def sadd(cid, exp, workload, comparator, metric, value, limit=""):
            add(cid, sver_standalone if cid in sstandalone else sver, exp, workload, comparator, metric, value, sr, scmd, (limit + "; " if limit else "") + snotes[skind.get(cid, "live")], "published in the supplementary study documents and the decision register", "transcribed")
        b, lat = S["budget"], S["budget"]["latency_s"]
        sadd("I-SUP-R01", "inference accounting", "E11, E13, E14, E15 live waves; E12 without a generative call", f"pre-registered cap {b['cap_calls']} calls", "requests ok / failed / unknown usage; prompt and completion tokens; latency; held-out embedding requests",
             f"{b['settled_wire_attempts']} of {b['cap_calls']}: {b['ok_requests']} / {b['failed_requests']} / {b['unknown_usage_requests']}; {b['prompt_tokens']} and {b['completion_tokens']}; P50 {lat['p50']} s, P95 {lat['p95']} s, max {lat['max']} s; {b['heldout_embedding_requests_qwen2b']} held-out embedding requests (the {b['claude_dev_embedding_requests_separate']}-request development run is separate)",
             "transport retries 0 (the shipped client retries twice); shared GPUs 37 to 100 percent utilised")
        e11 = S["E11_aggregates"]; a1, a3, pr, rp = e11["A1"], e11["A3_eq_A4_cold"], e11["paired_A3_vs_A1"], e11["matched_replay_S0_S1_S2"]
        sadd("I-SUP-E11a", "incremental architecture: direct validated SQL against the typed consultation", f"{e11['n']} fully specified extraction requests (all attempts in every denominator)", "A1 direct validated SQL (A3 is A4 here: no template applied to any request, so the code paths are the same apart from the template lookup)",
             "published; strict match; relaxed computational match (discordant, exact McNemar p); computational match counting duplicated key columns (CORR-01) as failures; wrong values; not published; calls; prompt tokens; wall seconds (A1 / A3)",
             f"{a1['published']} / {a3['published']}; {a1['strict_correct']} / {a3['strict_correct']}; {a1['comp_match_incl_corr01']} / {a3['comp_match_incl_corr01']} (discordant {pr['comp_incl_corr01_discordant']}, p = {pr['mcnemar_p']}); {a1['comp_match_excl_dup']} / {a3['comp_match_excl_dup']}; {a1['wrong_values']} / {a3['wrong_values']}; 0 / {a3['non_pub']}; {a1['calls']} / {a3['calls']}; {a1['prompt_tokens']} / {a3['prompt_tokens']}; {a1['wall_s']} / {a3['wall_s']}",
             "the three correctness tiers are not interchangeable; equal observed counts under the relaxed tier are not distinguishable at this resolution and are not evidence of equivalence; the strict tier understates both arms (output names were not prescribed); the CORR-01 tier was not tested for significance; the typed path's lower wrong-value rate among its deliveries is a conditional rate, not tested")
        sadd("I-SUP-E11b", "governance by matched replay (A0, A1, A2)", f"{rp['n']} statements proposed live by A1", "identical statements, three governance settings", "blocking defects fired; wrong avoided; false rejections; gateway rejections",
             f"{rp['blocking_defects_fired']}; {rp['wrong_avoided']}; {rp['false_rejections']}; {rp['gateway_rejections']}", "deterministic replay (class D) of 40 statements one model proposed live: nothing fired, so the three settings coincide here; says nothing about weaker models; every wrong result was semantic and passed the checks")
        sadd("I-SUP-E11c", "known limitation CORR-01, frequency", "40 extraction requests, live", "direct path (A1)", "typed deliveries / direct deliveries with duplicated key columns", f"{a3['corr01_dup_col']} of {a3['published']} / {a1['corr01_dup_col']} of {a1['published']}",
             "reproduces the documented limitation [I-CONF-C3]; not fixed in v2.0.0 (owner decision)")
        e12 = S["E12_aggregates_qwen2b_heldout_n88"]; pm = e12["paired_mcnemar_pipe_complete"]
        sadd("I-SUP-E12a", "retrieval alternatives, held-out, live embedder (frozen parameters, digest " + S["frozen_e12_parameters_digest"] + ")", f"{e12['n']} initial-visible requests ({e12['explicit_n']} explicit, {e12['implicit_n']} implicit wording)", "R0 BM25 without graph; R0+G is the shipped pipeline",
             "pipeline-complete coverage: R0 / R0+G / R1 / R1+G / R2 / R2+G / R3 / R4",
             f"{e12['R0']['pipe_complete']} / {e12['R0+G_shipped']['pipe_complete']} / {e12['R1']['pipe_complete']} / {e12['R1+G']['pipe_complete']} / {e12['R2']['pipe_complete']} / {e12['R2+G']['pipe_complete']} / {e12['R3']['pipe_complete']} / {e12['R4']['pipe_complete']}",
             "no generative call; parameters were frozen on development material and not re-selected; absolute levels are not comparable with the development numbers")
        sadd("I-SUP-E12b", "retrieval alternatives, paired tests and cost", f"{e12['n']} initial-visible requests", "shipped pipeline R0+G", "paired exact McNemar on pipeline-complete (discordant, p); mean context tokens R0+G / R1+G / R2+G / R4",
             f"R0+G vs R0 {pm['R0+G_vs_R0']}; R3 vs R0 {pm['R3_vs_R0']}; R4 vs R0+G {pm['R4_vs_R0+G']}; R2+G vs R0+G {pm['R2+G_vs_R0+G']}; R1+G vs R0+G {pm['R1+G_vs_R0+G']}; tokens {e12['R0+G_shipped']['tokens_mean']} / {e12['R1+G']['tokens_mean']} / {e12['R2+G']['tokens_mean']} / {e12['R4']['tokens_mean']}",
             "graph assistance and a hybrid ranker each raise coverage over BM25 alone; hybrid on top of the graph is not distinguishable at +15.7 percent tokens; which tables each configuration recovered was not recorded, so their overlap is unknown")
        off = S["E12_offline_bge_base_separate_not_pooled"]
        sadd("I-SUP-E12c", "retrieval alternatives, local encoder on exposed material", "350 development scenarios; 126 masked multi-hop questions", "BM25F", "complete required tables at eight tables (BC_dev: R1 / R1+G / R2 / R3 / R4; stripped multi-hop: R1 / R1+G / R4)",
             f"{off['BC_dev_n350']['R1_comp@8']} / {off['BC_dev_n350']['R1g_comp@8']} / {off['BC_dev_n350']['R2_comp@8']} / {off['BC_dev_n350']['R3_comp@8']} / {off['BC_dev_n350']['R4_comp@8']}; {off['A_stripped_n126']['R1_comp@8']} / {off['A_stripped_n126']['R1g_comp@8']} / {off['A_stripped_n126']['R4_comp@8']}",
             "exposed development material and a different (CPU) encoder: not held-out evidence and never pooled with the live-embedder run")
        e13 = S["E13_aggregates"]; gd, sq, v, lv = e13["graphlab_discovery_n60"], e13["sqlcheck_offline"], e13["V0_to_V4_on_64_live_A1_proposals"], e13["live_subset_n8"]
        sadd("I-SUP-E13a", "graph discovery service", "60 held-out requests (extraction and relationship-critical), no model", "G0 without graph assistance", "complete required tables G0 / G1 / G2; G2 against G0 recovered / lost / made complete; mean token overhead; irrelevant expansion share; scope-probe leaks",
             f"{gd['G0_complete']} / {gd['G1_complete']} / {gd['G2_complete']}; {gd['G2_vs_G0_recovered']} / {gd['G2_vs_G0_lost']} / {gd['made_complete']}; +{gd['token_overhead_mean']}; {gd['irrelevant_expansion_share']}; {gd['scope_probe_leaks']} of {gd['scope_probe_informative']} informative probes",
             "retrieval-level coverage, not end-to-end correctness; connectivity is not relevance")
        sadd("I-SUP-E13b", "relationship validation, checker properties", "10 structural probes; 59 valid statements; 75 semantic mutants", "none", "probes as expected; valid with a blocking defect / with an advisory; mutants with a blocking defect / with an advisory",
             f"{sq['structural_probes']}; {sq['valid_oracles_defect']} / {sq['valid_oracles_advisory']}; {sq['semantic_mutants_defect']} / {sq['semantic_mutants_advisory']}", "the checker is structural, not semantic: most business-logic mutants pass; advisories fire on some valid statements")
        sadd("I-SUP-E13c", "validation variants on live proposals", "64 statements proposed by the model (E11 and E13 live)", "V0 none, V1 schema only", "statements with a blocking defect / an advisory, V0 to V4", "; ".join(f"{k.split('_')[0]} {x}" for k, x in v.items()),
             "the precision of the live advisories was not adjudicated")
        sadd("I-SUP-E13d", "graph discovery, live downstream", "8 relationship-critical requests", "G0", "computational match; row-count match; prompt tokens (G0 / G1 / G2); paired G2 vs G0",
             f"{lv['G0']['comp']} / {lv['G1']['comp']} / {lv['G2']['comp']}; {lv['G0']['row_match']} / {lv['G1']['row_match']} / {lv['G2']['row_match']}; {lv['G0']['pt']} / {lv['G1']['pt']} / {lv['G2']['pt']}; {lv['paired_G2_vs_G0']}", "n = 8: not distinguishable")
        e14 = S["E14_aggregates"]; o14, l14 = e14["offline_66_templates"], e14["live_10_cases"]
        sadd("I-SUP-E14a", "executable reuse, offline gates", "66 shipped templates against the live catalogue", "none", "exact matches; schema / documentation / column-revocation changes refused; invalid categorical value refused; match mean / max ms",
             f"{o14['exact_l1']}; {o14['schema_tamper_blocked']} / {o14['docs_tamper_blocked']} / {o14['col_revoke_blocked']}; {o14['invalid_cat_param_blocked']}; {o14['match_mean_ms']} / {o14['match_max_ms']}", "")
        h = l14["A4_vs_A3_on_4_hits"]
        sadd("I-SUP-E14b", "executable reuse, live", "10 recurring-request controls (4 eligible, 6 not)", "A3 (reuse off) on the same 4 eligible requests", "eligible hits; strict correct; false reuse; calls / prompt tokens / completion tokens / wall seconds (A4 vs A3)",
             f"{l14['eligible_hits']}; {l14['eligible_strict_correct']}; {l14['false_reuse']}; {h['calls']}; {h['prompt_tokens']}; {h['completion_tokens']}; {h['wall_s']}", "four hits on a shared host: descriptive; natural recurrence rate unknown")
        sadd("I-SUP-E14c", "workload mixture projection", "analytical, anchored to the live per-hit and per-miss costs", "reuse off", "percent calls saved at 0 / 10 / 25 / 50 / 75 / 100 percent eligible", "; ".join(f"{k}: {x}" for k, x in e14["analytical_mixture_live_anchored_pct_call_savings"].items()),
             "a projection, NOT a measurement and not a natural recurrence rate", )
        _m = re.match(r"([\d.]+) vs ([\d.]+)", h["wall_s"]); t_hit, t_cold = float(_m.group(1)), float(_m.group(2)); dt = t_cold - t_hit
        pstar = lambda ms: 100 * (ms / 1000) / dt
        sadd("I-SUP-E14d", "reuse break-even, arithmetic on the receipt's values", "the live saving per hit (4 eligible requests) and the matcher time over the 66 templates (offline)", "reuse off",
             "break-even eligible share p = t_match / (t_cold - t_hit): model calls and tokens; wall time at the mean and maximum match time",
             f"calls and tokens: 0 (the matcher makes no model call); wall time: {pstar(o14['match_mean_ms']):.4f} percent at the mean match time ({o14['match_mean_ms']} ms) and {pstar(o14['match_max_ms']):.4f} percent at the maximum ({o14['match_max_ms']} ms), with t_cold - t_hit = {dt:.2f} s",
             "recomputed arithmetic, not a new measurement; assumes every eligible request hits; the matcher is paid by every lookup; an extrapolation to more templates is not a measurement")
        e15 = S["E15_aggregates"]; x2, xn, x3 = e15["X2_sql_10"], e15["X2_nonsql_10"], e15["X3_exploratory_10"]
        sadd("I-SUP-E15a", "structured consultation against a tool-equipped conversation, answerable partial requests", "10 SQL-eligible partial requests", "C1 conversation: one governed SQL statement per turn, one-table governed profiling, no repair loop", "published; computational match; strict; wrong values; profiling; calls (C1 / C3); paired comp",
             f"{x2['C1']['published']} / {x2['C3']['published']}; {x2['C1']['comp']} / {x2['C3']['comp']}; {x2['C1']['strict']} / {x2['C3']['strict']}; {x2['C1']['wrong_values']} / {x2['C3']['wrong_values']}; {x2['C1']['profiling']} / {x2['C3']['profiling']}; {x2['C1']['calls']} / {x2['C3']['calls']}; {x2['paired_comp']}", "not distinguishable")
        pn = lambda arm: xn[arm]["governed_profiling"] + x3[arm]["governed_profiling"]
        pp = lambda arm: (x2[arm]["profiling"] + xn[arm]["governed_profiling"])
        fz = lambda arm: xn[arm]["true_forced_dataset_sql"] + x3[arm]["true_forced_dataset_sql"]
        sadd("I-SUP-E15b", "behaviour on requests that call for no dataset query", "10 partial and 10 exploratory requests (20 that call for no dataset query; 30 consultation cases in all)", "C1 conversation: one governed SQL statement per turn, one-table governed profiling, no repair loop",
             "forced dataset SQL; governed profiling over the 20 that call for none, over all 20 partial, over all 30 consultation cases; calls (partial: C1 / C3; exploratory: C1 / C3); C0 without tools",
             f"{fz('C1')} / {fz('C3')} of 20; {pn('C1')}/20 vs {pn('C3')}/20; {pp('C1')}/20 vs {pp('C3')}/20; {pp('C1') + x3['C1']['governed_profiling']}/30 vs {pp('C3') + x3['C3']['governed_profiling']}/30; {xn['C1']['calls']} and {x3['C1']['calls']} / {xn['C3']['calls']} and {x3['C3']['calls']}; C0 without tools: {e15['C0_vs_C1_subset_4']['C0_profiling']} profiling of 4 against C1 {e15['C0_vs_C1_subset_4']['C1_profiling']}",
             "behaviour counts only: whether profiling was appropriate and the quality of the replies were NOT graded (" + e15["x3_blinded_full_text_rubric"] + ")")
        c2 = e15["C2_vs_C3_revision_4"]
        sadd("I-SUP-E15c", "versioned state against history-only state", "4 revision cases (live) and the scripted state-replay scenarios", "C2 history-only state behind the same outer boundary", "stale artifacts presented as current (live events C2 / C3; replay C2 vs C3); stale statements executed",
             f"{c2['C2_stale_artifacts_live_events']} / {c2['C3_stale_artifacts_live_events']}; {c2['state_replay_stale_artifacts']}; {c2['stale_executed']}", "four live cases; nothing stale executed in any arm")
        sadd("I-SUP-L01", "disclosures of the independent evaluation", "all supplementary waves", "none", "disclosures", " | ".join(S["disclosures"]), "no human peer review, legal clearance or production-readiness claim is made")
    return R


def render(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    md = ["# Evidence-to-claim matrix (v2.0.0)", "", "Generated by `evaluation/tools/final_claims.py` (`--check` verifies it). `recomputed: yes` means the value was recomputed from a shipped file when this file was written.",
          "Historical rows describe other versions or other data and are never evidence about version 2.0.0.", "",
          "| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    md += ["| " + " | ".join(str(r[f]).replace("|", "/") for f in FIELDS) + " |" for r in rows]
    return buf.getvalue(), json.dumps(rows, indent=1) + "\n", "\n".join(md) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    rows = claims()
    missing = []
    for r in rows:
        for part in r["evidence"].split(";"):
            p = part.strip().split(" (")[0]
            if p and "/" in p and not p.startswith(("private", "to be")) and not (ROOT / p).exists():
                missing.append((r["claim_id"], p))
    csv_t, json_t, md_t = render(rows)
    if a.check:
        bad = [n for n, t in (("FINAL_CLAIMS.csv", csv_t), ("FINAL_CLAIMS.json", json_t), ("FINAL_CLAIMS.md", md_t)) if not (OUT / n).exists() or (OUT / n).read_text() != t]
        print(json.dumps({"rows": len(rows), "missing_evidence_paths": missing, "stale_outputs": bad}))
        return 1 if missing or bad else 0
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "FINAL_CLAIMS.csv").write_text(csv_t)
    (OUT / "FINAL_CLAIMS.json").write_text(json_t)
    (OUT / "FINAL_CLAIMS.md").write_text(md_t)
    print(f"{len(rows)} claims written; missing evidence paths: {missing}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
