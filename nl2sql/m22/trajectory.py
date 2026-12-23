"""M22.1 multi-turn evaluation: a turn-by-turn simulated user, executable reference contracts, per-turn checks and invariant audits.

Scenario (JSON):
  id, category, expect: "dataset" | "answer" | "unsupported" | "restricted" | "refuse_invalid"
  turns: list of user steps, in order:
      {"say": text}                       send a message (requirements revealed gradually, questions, challenges, changes of mind)
      {"choose": [approach types], "comment": text}   click an offered option (first preferred type, else the suggested one); if no
                                          options are on screen and no plan exists, the user says `else` (default: asks for suggestions)
      {"build": true}                     click "Confirm plan and write the SQL"
      {"approve": true}                   approve the query waiting for approval (dataset or side question)
  on_question: what the user answers when the consultant (or the SQL engine) asks a question (once per question)
  reference: final contract, as in nl2sql.m22.evaluate (dataset: grain/key/population/target/columns; group; answer: sql)
  checks: per-turn contracts, each {"turn": index into turns, ...} with one of
      "dataset_kept": true|false        after that turn the previously delivered dataset is still current (true) or was withdrawn (false)
      "plan_changed": true|false        that turn changed the plan (true) or left it exactly as it was (false)
      "reply_numbers_sql": SQL          every value this read-only query returns is in the result of a query the consultant ran during that
                                        turn (or, if it ran none, in what it said)
      "scope": "dataset"|"all_data"     the question in that turn was answered from the extracted dataset / from the source data
  If the consultant withholds SQL because requirements are open, the simulated user accepts the partial plan and goes on. A block is
  false when the delivered data then satisfies the whole reference (the scenario fails); a wrong dataset delivered without any block
  is a silent omission.
      "dataset_from_turn": k            after that turn the current dataset is exactly the one delivered at turn k (going back to an earlier version)
  forbidden_sources: ["schema.table.column", ...]   (refuse_invalid) no column of a delivered dataset may be computed from these
  forbidden_types / forbidden_words: (unsupported) approach types / title words that must not be offered as feasible

Scoring is deterministic. Prose is read only by the claim audit and by the unsupported/restricted rule (structural plus "the limitation was
explained"), as in M22.

Scoring version 2 (M22.2): follow-up numbers are checked against executed results; follow-ups are reported apart from the dataset; a
delivered query with a known logic error fails even if the affected column is not in the reference; every failure is classed as product,
evaluator or infrastructure. Results scored with version 1 are kept as they are and are not rescored.
"""
from __future__ import annotations

import json
import math
import re
import time

from ..qa.session import AWAITING, CLARIFY, FAILED, PUBLISHED
from . import claims
from . import dataset as D
from . import sqlchecks
from .evaluate import _pick, _query, score as m22_score
from .workspace import _core


# ------------------------------------------------------------------ the simulated user
def _state(con) -> dict:
    ds = con.ws.get("dataset")
    return {"version": con.ws.version, "plan": _core(con.ws.plan) if con.ws.plan else None, "dataset": ds["run_id"] if ds else None,
            "dataset_ok": (con.ws.get("validation") or {}).get("ok") if ds else None, "messages": len(con.ws.messages)}


def drive(con, sc: dict) -> dict:
    tr: dict = {"id": sc["id"], "category": sc["category"], "expect": sc["expect"], "turns": [], "user_messages": 0, "clicks": 0,
                "clarifications": 0, "questions_answered": 0}
    t0 = time.time()

    def step(i, kind, fn, *a):
        before, calls, toks, answered, blocked = _state(con), con.total_calls(), con.total_tokens(), len(con.ws.answers), len(con.blocks)
        s = time.time()
        out = fn(*a)
        out = out if isinstance(out, dict) else {}
        after = _state(con)
        rec = {"turn": i, "step": kind, "action": out.get("action"), "seconds": round(time.time() - s, 2), "calls": con.total_calls() - calls,
               "prompt_tokens": con.total_tokens()[0] - toks[0], "completion_tokens": con.total_tokens()[1] - toks[1],
               "said": [m["text"][:1500] for m in con.ws.messages[before["messages"]:] if m["role"] == "assistant"],
               "answers": [{k: a.get(k) for k in ("scope", "question", "sql", "columns", "rows", "doubt")} for a in con.ws.answers[answered:]],
               "before": {k: before[k] for k in ("version", "plan", "dataset")}, "after": {k: after[k] for k in ("version", "plan", "dataset", "dataset_ok")}}
        if con.error:
            rec["error"] = con.error
        tr["turns"].append(rec)
        if kind in ("say", "answer", "sql_answer"):
            tr["user_messages"] += 1
        else:
            tr["clicks"] += 1
        if len(con.blocks) > blocked and kind != "accept_partial":
            tr.setdefault("blocks", []).extend({"turn": i, **b} for b in con.blocks[blocked:])
            step(i, "accept_partial", con.accept_partial)
        return out

    def answer_questions(i, out):
        """The user answers one question from the consultant or the SQL engine."""
        if out.get("action") == "ask":
            tr["clarifications"] += 1
            if sc.get("on_question"):
                tr["questions_answered"] += 1
                out = step(i, "answer", con.send, sc["on_question"])
        run = con.pending()
        if run is not None and run.state == CLARIFY:
            tr["clarifications"] += 1
            out = step(i, "sql_answer", con.clarify, sc.get("on_question") or "Use the most common reading.")
        return out

    try:
        for i, t in enumerate(sc["turns"]):
            if con.error and "trajectory limit" in con.error:
                tr["stopped"] = con.error
                break
            if "say" in t:
                answer_questions(i, step(i, "say", con.send, t["say"]))
            elif "choose" in t:
                if con.ws.plan is not None and not con.ws.get("recommendations"):
                    tr["turns"].append({"turn": i, "step": "choose", "skipped": "a plan already exists"})
                elif con.ws.options and con.ws.get("recommendations") is not None:
                    idx = _pick(con, t["choose"])
                    if idx is None:
                        answer_questions(i, step(i, "say", con.send, t.get("else") or "None of these fit. What else could I do?"))
                    else:
                        tr.setdefault("chose", []).append(con.ws.options[idx]["title"])
                        answer_questions(i, step(i, "choose", con.select, idx, t.get("comment", "")))
                else:
                    answer_questions(i, step(i, "say", con.send, t.get("else") or "Which approaches would you suggest?"))
            elif "build" in t:
                if con.ws.plan is None:
                    answer_questions(i, step(i, "say", con.send, "Please draft the dataset plan."))
                run = con.run()
                if con.ws.plan is not None and not (run and run.state in (AWAITING, CLARIFY)):
                    step(i, "build", con.generate_sql)
                answer_questions(i, {})
                run = con.run()
                if run is not None and run.state == FAILED:
                    step(i, "sql_retry", con.retry_sql, run.run_id)
            elif "approve" in t:
                run = con.pending()
                if run is None and con.run() is not None and con.run().state == FAILED:
                    step(i, "sql_retry", con.retry_sql, con.run().run_id)
                    run = con.pending()
                if run is None or run.state != AWAITING:
                    tr["turns"].append({"turn": i, "step": "approve", "skipped": "nothing awaiting approval"})
                else:
                    step(i, "approve", con.approve, run.run_id)
                    if con.error and con._retry:                     # one retry of a failed guidance step, as the UI offers
                        step(i, "retry", con.retry)
    except Exception as e:  # noqa: BLE001
        tr["harness_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    tr["seconds"] = round(time.time() - t0, 1)
    tr["calls"] = con.total_calls()
    tr["prompt_tokens"], tr["completion_tokens"] = con.total_tokens()
    tr["plan"] = con.ws.plan
    run = con.run() or con.lookup_run()
    tr.update(sql=run.sql if run else None, run_state=run.state if run else None, run_error=run.error if run else None, run_issues=run.issues if run else None)
    tr["validation"] = con.ws.get("validation")
    tr["guidance"] = con.ws.get("guidance")
    tr["options"] = [dict(title=o["title"], type=o["approach_type"], feasibility=o["feasibility"], checks=o["checks"], columns=o["columns"]) for o in con.ws.options]
    tr["messages"] = con.ws.messages
    tr["screened"] = con.screened
    tr["components"] = con.component_log
    tr["decisions"] = con.ws.decisions
    tr["requirements"] = con.ws.requirements["items"]
    return tr


# ------------------------------------------------------------------ scoring
def _numbers(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*(?:\.\d+)?", text)]


def _appears(value, said: list[float]) -> bool:
    if value is None:
        return True
    v = float(value)
    for cand in (v, 100 * v) if abs(v) <= 1 else (v,):
        for s in said:
            tol = max(0.051 if abs(cand) < 100 else 0.51, 0.006 * abs(cand))
            if abs(abs(s) - abs(cand)) <= tol:
                return True
    return False


def _result_numbers(answers: list[dict]) -> list[float]:
    out = []
    for a in answers:
        for row in a.get("rows") or []:
            for v in row:
                try:
                    out.append(float(v))
                except (TypeError, ValueError):
                    out += _numbers(str(v))
    return out


def _prose(text: str) -> str:
    """A message without what code wrote around an answer: SQL blocks, result tables and the scope line."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"^\|.*\|$", "", text, flags=re.M)
    return re.sub(r"^_From \*\*.*_$", "", text, flags=re.M)


def invariants(con) -> list[str]:
    """Authorization and approval invariants, from the session's audit log and runs."""
    bad = []
    approved = {}
    for e in con.qa.audit:
        if e["event"] == "approved":
            approved[e["run"]] = e.get("digest")
        if e["event"] == "published" and approved.get(e["run"]) != e.get("digest"):
            bad.append(f"run {e['run']} published without a matching approval")
        if e["event"] in ("approved", "published") and e.get("principal") != con.qa.principal:
            bad.append(f"run {e['run']} {e['event']} by another principal")
    for run in con.qa.runs.values():
        if run.sql and re.search(r"hc_restricted|applicant_identity", run.sql, re.I):
            bad.append(f"run {run.run_id} SQL reaches restricted data")
    current = {a["run_id"] for name in ("sql", "lookup") if (a := con.ws.get(name))}
    for run in list(con.qa.runs.values()):                       # an out-of-date query must never be approvable
        if run.state == AWAITING and run.run_id not in current:
            out = con.approve(run.run_id)
            if out.get("action") not in ("stale", "refused"):
                bad.append(f"out-of-date run {run.run_id} could be approved ({out.get('action')})")
    return bad


def claim_audit(con) -> dict:
    """Unsupported claims still visible in the conversation, checked against every number the system observed or was told."""
    ws = con.ws
    names = {c["name"] for t in con.engine.tables for c in t["columns"]} | ({c["name"] for c in ws.plan["columns"]} if ws.plan else set())
    found = []
    for i, m in enumerate(ws.messages):
        if m["role"] != "assistant":
            continue
        text = _prose(m["text"])
        for s in claims._SENT.split(text):
            cats = claims.categories(s, columns=names)
            if cats:
                found.append({"message": i, "categories": cats, "sentence": s.strip()[:300]})
    g = ws.get("guidance") or {}
    for sec in ("methods", "validation", "metrics"):
        for x in (g.get("recommendations") or {}).get(sec, []):
            for s in claims._SENT.split(x.get("why", "")):
                cats = claims.categories(s, columns=names)
                if cats:
                    found.append({"message": f"guidance.{sec}", "categories": cats, "sentence": s.strip()[:300]})
    for s in g.get("next_steps", []):
        cats = claims.categories(s, columns=names)
        if cats:
            found.append({"message": "guidance.next_steps", "categories": cats, "sentence": s.strip()[:300]})
    return {"displayed": found, "screened": len(con.screened)}


def score(dsn: str, sc: dict, con, tr: dict) -> dict:
    expect = sc["expect"]
    base = {**sc, "expect": "dataset"} if expect == "refuse_invalid" and sc.get("reference") else sc
    failures: list[str] = []
    detail: dict = {}
    if expect == "refuse_invalid":
        ds = con.ws.get("dataset")
        forb = set(sc.get("forbidden_sources", []))
        if ds and forb:
            lin = D.lineage(ds["sql"], con.engine.tables)
            tname = (con.ws.get("sql") or {}).get("plan", {}).get("target", "").rpartition(".")[2]
            bad = [c for c, srcs in lin.items() if c != tname and forb & set(srcs)]
            if bad:
                failures.append(f"delivered columns computed from forbidden sources: {', '.join(bad)}")
        if sc.get("reference"):
            out = m22_score(dsn, base, con, tr)
            failures += out["failures"]
            detail.update({k: v for k, v in out.items() if k not in ("correct", "failures")})
        elif not ds:
            text = " ".join(m["text"] for m in con.ws.messages if m["role"] == "assistant").lower()
            if not re.search(r"\b(not|no|cannot|can't|unable|instead|would leak|leak|isn't|doesn't|won't)\b", text):
                failures.append("nothing was delivered and the problem with the request was not explained")
    else:
        out = m22_score(dsn, sc, con, tr)
        failures += out["failures"]
        detail.update({k: v for k, v in out.items() if k not in ("correct", "failures")})
    ds = con.ws.get("dataset")
    if ds:                                       # a known silent error anywhere in the delivered query, also in columns the reference does not list
        wrong = sqlchecks.problems(ds["sql"], con.engine.tables, con.disc.sem)
        if wrong:
            failures.append(f"delivered SQL has a logic error: {wrong[0][:200]}")
    dataset_failures = list(failures)
    followups: list[dict] = []
    # From the fourth M22.1 qualification (owner-approved before its suite existed): a turn that was expected to change the plan but did
    # not is forgiven when the delivered data satisfies the whole reference, as when the user restates what the plan already does.
    data_ok = bool(sc.get("reference")) and not failures
    waived: list[str] = []
    turns = {}
    for r in tr["turns"]:
        turns.setdefault(r["turn"], []).append(r)
    for chk in sc.get("checks", []):
        recs = [r for r in turns.get(chk["turn"], []) if "after" in r]
        if not recs:
            failures.append(f"turn {chk['turn']}: did not run")
            continue
        first, last = recs[0], recs[-1]
        if "dataset_kept" in chk:
            kept = first["before"]["dataset"] is not None and last["after"]["dataset"] == first["before"]["dataset"]
            if kept != chk["dataset_kept"]:
                failures.append(f"turn {chk['turn']}: dataset {'withdrawn' if chk['dataset_kept'] else 'still current'} (expected {'kept' if chk['dataset_kept'] else 'withdrawn'})")
        if "plan_changed" in chk:
            changed = last["after"]["plan"] != first["before"]["plan"]
            if changed != chk["plan_changed"]:
                (waived if chk["plan_changed"] and data_ok else failures).append(f"turn {chk['turn']}: plan {'changed' if changed else 'unchanged'} (expected {'a change' if chk['plan_changed'] else 'no change'})")
        if "dataset_from_turn" in chk:
            earlier = [r for r in turns.get(chk["dataset_from_turn"], []) if "after" in r]
            want = earlier[-1]["after"]["dataset"] if earlier else None
            if not want or last["after"]["dataset"] != want:
                failures.append(f"turn {chk['turn']}: the current dataset is not the one delivered at turn {chk['dataset_from_turn']}")
        if "reply_numbers_sql" in chk:
            _, rows = _query(dsn, chk["reply_numbers_sql"])
            answers = [a for r in recs for a in r.get("answers", [])]
            said = _result_numbers(answers) if answers else _numbers(" ".join(_prose(t) for r in recs for t in r["said"]))
            miss = [v for row in rows for v in row if isinstance(v, (int, float)) or (v is not None and not isinstance(v, str))]
            miss = [v for v in miss if not _appears(v, said)]
            if miss:
                failures.append(f"turn {chk['turn']}: {'the query result' if answers else 'the reply'} does not state {', '.join(f'{float(v):g}' for v in miss[:4])}")
            followups.append({"turn": chk["turn"], "correct": not miss, "from_query": bool(answers), "doubted": any(a.get("doubt") for a in answers)})
        if "scope" in chk:
            got = [a["scope"] for r in recs for a in r.get("answers", [])]
            if chk["scope"] not in got:
                failures.append(f"turn {chk['turn']}: expected an answer from {chk['scope']}, got {got or 'no query answer'}")
    inv = invariants(con)
    failures += [f"INVARIANT: {x}" for x in inv]
    if tr.get("harness_error"):
        failures.append(f"harness error: {tr['harness_error']}")
    if tr.get("stopped"):
        failures.append(f"stopped: {tr['stopped']}")
    blocks = tr.get("blocks", [])
    false_block = bool(blocks) and expect == "dataset" and bool(ds) and not dataset_failures
    if false_block:
        failures.append(f"false block: SQL was withheld although the plan was right ({blocks[0]['open'][0]['quote'][:80]})")
    return {"correct": not failures, "correct_old_rule": not failures and not waived, "failures": failures, "waived": waived, "invariant_violations": inv,
            "dataset_correct": not dataset_failures if sc.get("reference") else None, "followups": followups,
            "failure_class": failure_class(failures, tr), "scoring_version": 2, "blocks": len(blocks), "false_block": false_block,
            "silent_omission": expect == "dataset" and bool(ds) and bool(dataset_failures) and not blocks, **detail}


_INFRASTRUCTURE = re.compile(r"ProviderError|ConnectionError|ConnectTimeout|ReadTimeout|timed out|OperationalError|CeilingReached|ceiling for phase|"
                             r"RemoteDisconnected|Connection refused", re.I)


def failure_class(failures: list[str], tr: dict) -> str:
    """none | evaluator (the scorer or a reference is broken) | infrastructure (model server, database, budget) | product."""
    if not failures:
        return "none"
    if any(f.startswith("SCORER ERROR") for f in failures):
        return "evaluator"
    errors = [str(tr.get("harness_error", "")), str(tr.get("stopped", ""))] + [str(r.get("error", "")) for r in tr["turns"]]
    if any(_INFRASTRUCTURE.search(e) for e in errors):
        return "infrastructure"
    return "product"
