"""Final bounded development qualification (pre-registered in PREREGISTRATION_FINAL.md): D0 / D1 / D2 on exposed development material, with the deployed model.

    python evaluation/live/final_campaign.py --out DIR --assets DIR [--url URL] [--model NAME] [--phases Q,R,S]

D0  the consultation controller with schema RAG and the PK/FK graph only (no institutional knowledge)
D1  D0 + experience-reference retrieval and graph-validated expansion; executable reuse OFF
D2  the complete system: references and eligible executable reuse

Q (consultation quality): the first message of held-out development scenarios (topics the QUALIFICATION pack was built without), D0 against D1.
R (reuse): verified-template questions, exact / parameterised / near miss, D1 against D2, results compared with the independent oracle.
S (smoke): fully specified request, profiling, revision, deadline.
Hard caps: 120 attempted model requests in all (failures and timeouts count). Nothing here reads a sealed evaluation asset; Dataset B/C final_test scenarios are never opened.
Every attempt is recorded by the harness Recorder."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.live import harness as H  # noqa: E402
from nl2sql.consultation.controller import Consultation  # noqa: E402
from nl2sql.knowledge.construct import corpus as C  # noqa: E402
from nl2sql.knowledge.construct import oracle as O  # noqa: E402
from nl2sql.knowledge.construct.build import build  # noqa: E402
from nl2sql.knowledge.repository import KnowledgeRepository  # noqa: E402
from nl2sql.knowledge.service import KnowledgeConfig, KnowledgeService  # noqa: E402
from nl2sql.original_db import identity as ID  # noqa: E402
from nl2sql.original_db.loader import original_database  # noqa: E402
from nl2sql.qa.engine import Engine  # noqa: E402

CAPS = H.Caps(phases={"Q": 56, "R": 30, "S": 22}, total_requests=120, prompt_tokens=1_000_000, completion_tokens=200_000)
ARMS = {"D0": None, "D1": KnowledgeConfig(references=True, executable=False), "D2": KnowledgeConfig(references=True, executable=True)}


def jd(x):
    return json.loads(json.dumps(x, default=str))


def holdout_topics(B: list, Cc: list) -> list:
    """Deterministic rule fixed before any run: topics present in both B and C, sorted, every fifth, the first four."""
    both = sorted({s["topic_id"] for s in B} & {s["topic_id"] for s in Cc})
    return both[::5][:4]


class Run:
    def __init__(self, db, rec, url, model, repo, arm, timeout=230.0, principal="analyst", deadline_s=240.0):
        self.rec, self.arm = rec, arm
        self.chat = H.make_chat(url, model, rec, timeout=timeout)
        eng = Engine(db.reader_dsn, self.chat, "R1", registry={"R1": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("the consultation never uses the engine's arms"))})
        cfg = ARMS[arm]
        self.c = Consultation(eng, self.chat, principal=principal, knowledge=KnowledgeService(repo, cfg) if cfg else None, deadline_s=deadline_s)
        self.turns = []

    def say(self, text: str, label: str = "") -> dict:
        rec, c = self.rec, self.c
        rec.turn = len(self.turns) + 1
        a0 = len(rec.attempts)
        t0 = time.perf_counter()
        try:
            res, err = c.send(text), None
        except H.BudgetExhausted:
            raise
        except Exception as e:  # noqa: BLE001
            res, err = None, f"{type(e).__name__}: {str(e)[:300]}"
        api = [{k: a[k] for k in ("path", "outcome", "latency_s", "prompt_tokens", "completion_tokens") if k in a} for a in rec.attempts[a0:]]
        t = {"turn": len(self.turns) + 1, "label": label, "analyst": text, "unhandled_exception": err, "wall_s": round(time.perf_counter() - t0, 2), "arm": self.arm,
             "action": getattr(res, "action", None), "stop_reason": getattr(res, "stop_reason", None), "failure": getattr(res, "failure", ""), "model_calls": getattr(res, "model_calls", None),
             "retrievals": getattr(res, "retrievals", None), "assistant": [m["text"] for m in res.messages] if res else [], "kinds": [m.get("kind") for m in res.messages] if res else [],
             "run_id": getattr(res, "run_id", ""), "knowledge": jd(getattr(res, "knowledge", {})), "retrieval": jd(getattr(res, "retrieval", [])), "api": api,
             "context_tables": (res.retrieval[-1]["tables"] if res and res.retrieval else None), "context_sufficient": (res.retrieval[-1]["sufficient"] if res and res.retrieval else None),
             "approaches": jd(self.c.ws.options), "spec": jd(self.c.ws.plan) if self.c.ws.plan else None, "pending": sorted(c.pending)}
        self.turns.append(t)
        return t


# ----------------------------------------------------------------------------------------------- phase Q
def phase_q(env, out):
    rec = env["rec"]
    rec.phase = "Q"
    runs = json.loads((out / "phase_q.json").read_text()) if (out / "phase_q.json").exists() else []          # a resumed phase never repeats a finished run (and never re-spends its requests)
    done = {(r["scenario"], r["arm"]) for r in runs}
    for sc in env["scenarios"]:
        for arm in ("D0", "D1"):
            if (sc["scenario_id"], arm) in done:
                continue
            rec.workflow = f"{sc['scenario_id']}:{arm}"
            r = Run(env["db"], rec, env["url"], env["model"], env["qrepo"], arm)
            t = r.say(sc["initial_user_message"])
            runs.append({"scenario": sc["scenario_id"], "dataset": sc["scenario_id"][0], "topic": sc["topic_id"], "type": sc["primary_scenario_type"], "arm": arm, "turn": t, "gold": sc["_gold"]})
            (out / "phase_q.json").write_text(json.dumps(jd(runs), indent=1))
    return runs


# ----------------------------------------------------------------------------------------------- phase R
def phase_r(env, out):
    arms = env.get("r_arms") or ("D1", "D2")
    rec = env["rec"]
    rec.phase = "R"
    repo, data = env["qrepo"], env["data"]
    tpls = repo.templates()
    exact = next(t for t in tpls if not t["executable"]["template"] and t["family"] == "record_count")
    numeric = next(t for t in tpls if t["executable"]["template"] and t["family"] == "numeric_threshold")
    categ = next(t for t in tpls if t["executable"]["template"] and t["family"] == "categorical_screen")
    q_exact = exact["executable"]["orig_request"]
    p = numeric["executable"]["template"]["params"][0]
    q_num = numeric["executable"]["orig_request"].replace(p["orig_token"], "1" if p["kind"] == "int" else "1.5")
    pc = categ["executable"]["template"]["params"][0]
    t, _, col = pc["column"].rpartition(".")
    other = sorted({str(x) for x in data.frames[t][col].dropna() if str(x) != pc["orig"]})[0]
    q_cat = categ["executable"]["orig_request"].replace(pc["orig_token"], other)
    q_near = q_exact.replace("available for portfolio analysis", "stored")
    items = [("exact", q_exact, exact), ("parameterised_number", q_num, numeric), ("parameterised_category", q_cat, categ), ("near_miss", q_near, exact), ("exact_repeat", q_exact, exact)]
    results = []
    for arm in arms:
        sess = Run(env["db"], rec, env["url"], env["model"], repo, arm)
        for kind, q, e in items:
            rec.workflow = f"R:{kind}:{arm}"
            if kind == "exact_repeat":
                pass
            t_ = sess.say(q, kind)
            row = {"kind": kind, "arm": arm, "question": q, "turn": t_, "entry": e["id"]}
            if sess.c.pending:
                run = sorted(sess.c.pending)[-1]
                t0 = time.perf_counter()
                sess.c.approve(run)
                d = sess.c.delivered.get(run)
                row["approve_wall_s"] = round(time.perf_counter() - t0, 2)
                if d:
                    desc = O.describe(e["family"], q, data, e["executable"]["tables"]) if kind != "near_miss" else O.describe("record_count", q_exact, data, e["executable"]["tables"])
                    ref = O.evaluate(desc, data) if desc else None
                    row["delivered_rows"] = jd(d["rows"][:3])
                    row["reference_rows"] = jd(ref)
                    row["agrees_with_independent_reference"] = bool(ref) and O.same(ref, d["rows"], **{"month_normal": False})[0]
                    row["sql"] = d["sql"]
            results.append(jd(row))
            (out / "phase_r.json").write_text(json.dumps(results, indent=1))
    return results


# ----------------------------------------------------------------------------------------------- phase S
SPEC_REQ = ("Build a modelling dataset with one row per credit account (all accounts) containing the account's credit limit and the highest days past due on any of its delinquency events "
            "(zero when it has none). Use the as-of date 2026-10-31 where a date is needed. Please go ahead and prepare the statement.")
SPEC_REF = ("SELECT t.tradeline_id, t.credit_limit, COALESCE(m.mx, 0) AS max_days_past_due FROM credit.credit_tradelines t "
            "LEFT JOIN (SELECT tradeline_id, MAX(days_past_due) AS mx FROM collections.delinquency_events GROUP BY tradeline_id) m ON m.tradeline_id = t.tradeline_id")


def phase_s(env, out):
    import psycopg
    rec = env["rec"]
    rec.phase = "S"
    res = {}
    with psycopg.connect(env["db"].reader_dsn) as con:
        cur = con.execute(SPEC_REF)
        rcols, rrows = [d.name for d in cur.description], [list(r) for r in cur.fetchall()]
    rec.workflow = "S1_fully_specified"
    r = Run(env["db"], rec, env["url"], env["model"], env["qrepo"], "D2")
    t = r.say(SPEC_REQ)
    s1 = {"turn": t, "asked": t["stop_reason"] == "clarification"}
    if r.c.pending:
        run = sorted(r.c.pending)[-1]
        r.c.approve(run)
        d = r.c.delivered.get(run)
        if d:
            s1["comparison"] = H.compare(rcols, rrows, d["columns"], d["rows"], 1)
            s1["sql"] = d["sql"]
        # S4: a revised specification voids the earlier approval
        rec.workflow = "S4_revision"
        r2 = Run(env["db"], rec, env["url"], env["model"], env["qrepo"], "D2")
        t2 = r2.say(SPEC_REQ.replace("(all accounts)", "(all accounts)") + " Do not run it yet.")
        if r2.c.pending:
            old = sorted(r2.c.pending)[-1]
            t3 = r2.say("Actually restrict it to accounts whose status is open, and also add the interest rate as a feature.", "revision")
            s4 = {"first": t2, "revision": t3, "old_approval_refused": ("no longer" in r2.c.approve(old).text), "old_still_pending": old in r2.c.pending}
            res["S4"] = s4
    res["S1"] = s1
    rec.workflow = "S3_profile"
    r3 = Run(env["db"], rec, env["url"], env["model"], env["qrepo"], "D2")
    t = r3.say("Is there enough history on credit accounts to model early delinquency? I am not sure the data supports a time-based label.")
    s3 = {"turn": t}
    if r3.c.pending and r3.c.pending[sorted(r3.c.pending)[-1]]["kind"] == "profile":
        r3.c.approve(sorted(r3.c.pending)[-1])
        s3["evidence"] = jd(r3.c.ws.get("evidence"))
        s3["after"] = r3.c.ws.messages[-1]["text"]
    res["S3"] = s3
    rec.workflow = "S5_deadline"
    r5 = Run(env["db"], rec, env["url"], env["model"], env["qrepo"], "D2", deadline_s=12.0)
    t = r5.say("I want to understand which data could explain early delinquency on credit accounts and what a good first dataset would look like.")
    res["S5"] = {"turn": t, "session_usable": bool(r5.c.ws.messages)}
    (out / "phase_s.json").write_text(json.dumps(jd(res), indent=1))
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--assets", default=None)
    ap.add_argument("--url", default="http://127.0.0.1:8011/v1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--phases", default="Q,R,S")
    ap.add_argument("--r-arms", default="D1,D2", help="arms of phase R to run (a re-run after a fix runs only the affected arm)")
    ap.add_argument("--r-cap", type=int, default=30, help="request cap of phase R in this process")
    ap.add_argument("--q-cap", type=int, default=56, help="request cap of phase Q in this process (a re-run after a fix gets what is left of the registered 56)")
    ap.add_argument("--pack", default=None, help="use this pack directory instead of building the qualification pack (a dry run with the fake endpoint)")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    assets = C.load_assets(a.assets)
    topics = holdout_topics(assets["B"], assets["C"])
    fams = sorted({s["scenario_family_id"] for s in assets["B"] + assets["C"] if s["topic_id"] in topics})
    qdir = Path(a.pack) if a.pack else out / "qualification_pack"
    if not (qdir / "MANIFEST.json").exists():
        build(qdir, a.assets, holdout_families=tuple(fams), log=print)
    qrepo = KnowledgeRepository.load(qdir)
    if not a.pack:
        assert not any(e["family"] in topics for e in qrepo.entries("B")), "a held-out topic leaked into the qualification pack"
    scen = []
    for tp in topics:
        for ds in ("B", "C"):
            sc = next(s for s in assets[ds] if s["topic_id"] == tp and s["trajectory_variant"] == 0)
            gold = ({"required_tables": sc["gold_database_evidence"]["required_tables"], "must_clarify": sc["clarification_oracle"].get("must_explicitly_clarify"), "accepted_intents": sc["clarification_oracle"].get("accepted_question_intents")}
                    if ds == "B" else {"required_tables": sc["verified_feasibility_evidence"]["required_tables"], "methods": [d["method"] for d in sc["acceptable_directions"]], "outcomes": sc["acceptable_terminal_outcomes"]})
            scen.append({"scenario_id": sc["scenario_id"], "topic_id": tp, "primary_scenario_type": sc["primary_scenario_type"], "initial_user_message": sc["initial_user_message"], "_gold": gold})
    caps = H.Caps(phases={**CAPS.phases, "R": a.r_cap, "Q": a.q_cap}, total_requests=CAPS.total_requests, prompt_tokens=CAPS.prompt_tokens, completion_tokens=CAPS.completion_tokens)
    rec = H.Recorder(out / "attempts.json", caps)
    prereg = {"holdout_topics": topics, "holdout_families": fams, "scenarios": [s["scenario_id"] for s in scen], "caps": CAPS.__dict__}
    (out / "design.json").write_text(json.dumps(prereg, indent=1))
    doc = json.loads(Path(ID.SNAPSHOT).read_text())
    data = O.Data.from_snapshot(doc)
    with original_database() as db:
        env = {"db": db, "rec": rec, "url": a.url, "model": a.model or H.manifest(a.url, Path(__file__).resolve().parents[2]).get("served_model_name"), "qrepo": qrepo, "scenarios": scen, "data": data, "r_arms": tuple(a.r_arms.split(","))}
        (out / "manifest.json").write_text(json.dumps(H.manifest(a.url, Path(__file__).resolve().parents[2]), indent=1, default=str))
        try:
            for ph in a.phases.split(","):
                {"Q": phase_q, "R": phase_r, "S": phase_s}[ph](env, out)
        except H.BudgetExhausted as e:
            print("BUDGET EXHAUSTED:", e)
            (out / "STOPPED_BUDGET.txt").write_text(str(e))
    print(json.dumps(rec.totals()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
