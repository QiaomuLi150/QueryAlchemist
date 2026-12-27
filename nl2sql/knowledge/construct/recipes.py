"""Type B (analytical recipes) and Type C (consultation playbooks), distilled deterministically from the construction splits of Datasets B and C.

What is kept, and what never is:
  * Kept: topic-level statements that recur across the scenarios of a topic (a statement seen in fewer than two scenarios is treated as scenario-specific and dropped), tables and columns with
    their declared relationships (re-derived from the original catalogue, never copied), and strategy statements that recur across the scenarios of a scenario type.
  * Never kept: hidden user states, simulator rules and responses, initial messages, a scenario's own objective wording, population text, approved-SQL descriptions, gold SQL, answers.
Every table and column a recipe names is checked against the original catalogue here; relationships are the declared foreign keys among the named tables.

No model call is made: the notes are assembled from structured fields, so nothing in them can be invented by a generator."""
from __future__ import annotations

import collections
import hashlib
import math
import re

from . import sqlstruct as S

MIN_SCENARIOS = 2            # a statement must recur in at least this many scenarios of its topic / type
TABLE_SHARE = 0.3            # a table is part of a topic's evidence when at least this share of its scenarios needs it


def _words(*texts) -> list[str]:
    out = []
    for t in texts:
        out += [w for w in re.split(r"[^a-z0-9]+", str(t).lower()) if len(w) > 2]
    return list(dict.fromkeys(out))


def _recurring(per_scenario: list[list[str]], minimum: int = MIN_SCENARIOS) -> list[tuple[str, int]]:
    c = collections.Counter()
    for items in per_scenario:
        for x in set(items):
            c[x] += 1
    return [(k, v) for k, v in sorted(c.items(), key=lambda kv: (-kv[1], kv[0])) if v >= minimum]


_HARNESS = re.compile(r"gold|hidden|simulat|annotation|oracle", re.I)


def _generic(items):
    """Drop statements about the evaluation harness itself (they are not consultation knowledge)."""
    return [(x, n) for x, n in items if not _HARNESS.search(x)]


def _humanise(topic: str) -> str:
    return topic.replace("_", " ")


def _column_families(cols: list[dict]) -> dict:
    """Group evidence columns by the role their declared type and name suggest (a description of what the data CAN express, not a claim that it predicts anything)."""
    fam = {"measures": [], "categories_and_status": [], "dates": [], "flags": [], "keys": []}
    for c in cols:
        t, n, ty = c["table_id"], c["column_name"], c["data_type"].upper()
        ref = f"{t}.{n}"
        if n.endswith("_id") or "KEY" in n.upper():
            fam["keys"].append(ref)
        elif ty.startswith("DATE") or ty.startswith("TIMESTAMP"):
            fam["dates"].append(ref)
        elif ty.startswith("BOOL") or n.endswith("_flag"):
            fam["flags"].append(ref)
        elif ty.startswith(("DECIMAL", "NUMERIC", "INT", "BIGINT", "SMALLINT", "DOUBLE", "REAL", "FLOAT")):
            fam["measures"].append(ref)
        else:
            fam["categories_and_status"].append(ref)
    return {k: v for k, v in fam.items() if v}


def _relationships(tables: list[str], fk: S.FkIndex) -> list[dict]:
    ts = set(tables)
    out = []
    for (child, col), (parent, pcol) in sorted(fk.edges.items()):
        if child in ts and parent in ts:
            out.append({"from": f"{child}.{col}", "to": f"{parent}.{pcol}"})
    return out


def build_recipes(B: list, C: list, fk: S.FkIndex, catalog: dict, exclude_families: tuple = ()) -> list[dict]:
    """One recipe per topic seen in the construction splits (B and C pooled by topic)."""
    topics = collections.defaultdict(lambda: {"B": [], "C": []})
    for s in B:
        topics[s["topic_id"]]["B"].append(s)
    for s in C:
        topics[s["topic_id"]]["C"].append(s)
    known = {t["table_id"] for t in catalog["tables"]}
    out = []
    for topic, grp in sorted(topics.items()):
        fams = {s["scenario_family_id"] for s in grp["B"] + grp["C"]}
        if any(f in exclude_families for f in fams):
            continue
        scen = grp["B"] + grp["C"]
        # tables and columns
        tab_lists, col_lists = [], []
        for s in grp["B"]:
            ev = s["gold_database_evidence"]
            tab_lists.append(list(ev.get("required_tables") or []))
            col_lists.append([(c["table_id"], c["column_name"], c["data_type"]) for c in ev.get("required_columns") or []])
        for s in grp["C"]:
            ev = s["verified_feasibility_evidence"]
            tab_lists.append(list(ev.get("required_tables") or []) + list(s.get("verified_tables") or []))
            col_lists.append([(c["table_id"], c["column_name"], c["data_type"]) for c in ev.get("required_columns") or []])
        tcount = collections.Counter(t for lst in tab_lists for t in set(lst))
        tables = [t for t, v in sorted(tcount.items(), key=lambda kv: (-kv[1], kv[0])) if v >= max(MIN_SCENARIOS, TABLE_SHARE * len(tab_lists)) and t in known]
        ccount = collections.Counter(x for lst in col_lists for x in set(lst))
        cols = [{"table_id": t, "column_name": c, "data_type": ty} for (t, c, ty), v in sorted(ccount.items(), key=lambda kv: (-kv[1], kv[0])) if v >= max(MIN_SCENARIOS, TABLE_SHARE * len(col_lists)) and t in tables]
        cols = [c for c in cols if c["column_name"] in {x["name"] for x in next(t for t in catalog["tables"] if t["table_id"] == c["table_id"])["columns"]}]
        if not tables:
            continue
        # statements that recur
        considerations = _recurring([list(s.get("important_modeling_considerations") or []) for s in grp["C"]])
        prohibited = _generic(_recurring([list(s.get("prohibited_unsupported_claims") or []) for s in grp["C"]]))
        directions = collections.defaultdict(lambda: {"rationale": collections.Counter(), "tradeoff": collections.Counter(), "next": collections.Counter(), "n": 0})
        for s in grp["C"]:
            for d in s.get("acceptable_directions") or []:
                x = directions[d["method"]]
                x["n"] += 1
                x["rationale"][d["rationale"]] += 1
                x["tradeoff"][d["important_tradeoff"]] += 1
                x["next"][d["next_step"]] += 1
        dirs = []
        for m, x in sorted(directions.items(), key=lambda kv: (-kv[1]["n"], kv[0])):
            if x["n"] < MIN_SCENARIOS:
                continue
            dirs.append({"method": m, "rationale": x["rationale"].most_common(1)[0][0], "tradeoff": next((k for k, v in x["tradeoff"].most_common() if v >= MIN_SCENARIOS), ""),
                         "next_step": next((k for k, v in x["next"].most_common() if v >= MIN_SCENARIOS), "")})
        grains = _recurring([[s["gold_intent_contract"].get("observation_grain")] if s["gold_intent_contract"].get("observation_grain") else [] for s in grp["B"]])
        pit = _recurring([[s["gold_intent_contract"].get("point_in_time_rule") or ""] for s in grp["B"]])
        unresolved = _recurring([list(s["gold_intent_contract"].get("unresolved_feasibility") or []) for s in grp["B"]])
        statuses = collections.Counter(s["gold_database_evidence"].get("status") for s in grp["B"]) + collections.Counter(s["verified_feasibility_evidence"].get("status") for s in grp["C"])
        domain = collections.Counter(s["domain"] for s in scen).most_common(1)[0][0]
        context = collections.Counter(s["domain_context"] for s in grp["C"]).most_common(1)[0][0] if grp["C"] else _humanise(topic)
        fams_cols = _column_families([c for c in cols])
        concepts = _words(topic, domain, context, [d["method"] for d in dirs], [t.split(".")[-1] for t in tables], [c["column_name"] for c in cols][:25])
        must = _recurring([list(s["clarification_oracle"].get("must_explicitly_clarify") or []) for s in grp["B"]])
        out.append({
            "id": f"KE-B-{topic}", "type": "B", "kind": "recipe", "family": topic, "domain": domain,
            "title": f"Analytical recipe: {context}",
            "description": f"How consumer-credit questions about {context} can be approached with this database: what evidence exists, which feature families it supports, and what it does not establish.",
            "concepts": concepts,
            "applicability": [f"The objective concerns {context}, or {_humanise(topic)}."],
            "exclusions": [p for p, _ in prohibited] + ["Table existence alone does not show that the data suffice for a model: coverage, history and label completeness must be profiled."],
            "evidence": {"tables": tables, "columns": cols, "relationships": _relationships(tables, fk)},
            "body": {
                "approaches": dirs, "candidate_feature_families": fams_cols, "grain_candidates": [g for g, _ in grains], "temporal_requirements": [p for p, _ in pit if p],
                "feasibility": {"status_seen": [k for k, _ in statuses.most_common() if k], "open_questions": [u for u, _ in unresolved]},
                "risks": [c for c, _ in considerations], "usually_unresolved_by_the_user": [m for m, _ in must],
                "not_a_claim": "Candidate features and targets are possibilities the schema can express; none is claimed to be predictive.",
            },
            "provenance": {"scenarios": sorted(s["scenario_id"] for s in scen), "families": sorted(fams), "recurrence_rule": f"statements kept only when seen in at least {MIN_SCENARIOS} scenarios of the topic"},
            "trust": "reference", "executable": None})
    return out


def _toks(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower())}


def cue_terms(scen: list, top: int = 14) -> dict:
    """Per scenario type, the words that distinguish how an analyst's FIRST message sounds in that situation (spread over at least three topics, so they are not topic words). Derived from the
    exposed first messages of the construction scenarios only. Used to retrieve a playbook for a conversation that has not yet shown what situation it is."""
    by = collections.defaultdict(list)
    for s in scen:
        by[s["primary_scenario_type"]].append(s)
    df_all: collections.Counter = collections.Counter()
    for s in scen:
        df_all.update(_toks(s["initial_user_message"]))
    out = {}
    for typ, ss in by.items():
        df: collections.Counter = collections.Counter()
        spread = collections.defaultdict(set)
        for s in ss:
            for w in _toks(s["initial_user_message"]):
                df[w] += 1
                spread[w].add(s["topic_id"])
        sc = {}
        for w, c in df.items():
            if len(spread[w]) < 3:
                continue
            p_in, p_out = c / len(ss), (df_all[w] - c) / max(1, len(scen) - len(ss))
            if p_in >= 0.12:
                sc[w] = p_in * math.log((p_in + 0.01) / (p_out + 0.01))
        out[typ] = [w for w, _ in sorted(sc.items(), key=lambda kv: (-kv[1], kv[0]))[:top]]
    return out


def build_playbooks(B: list, C: list) -> list[dict]:
    """One playbook per scenario type (B: six requirement-gap types; C: six exploration types), from strategy statements that recur across that type's scenarios."""
    out = []
    by = collections.defaultdict(list)
    cues = cue_terms(B + C)
    for s in B + C:
        by[(s["category"][0], s["primary_scenario_type"])].append(s)
    for (ds, typ), scen in sorted(by.items()):
        n = len(scen)
        minimum = max(MIN_SCENARIOS, n // 2)
        if ds == "P":
            ask = _recurring([list(s["clarification_oracle"].get("accepted_question_intents") or []) for s in scen], minimum)
            resolve = _recurring([list(s["clarification_oracle"].get("must_explicitly_clarify") or []) for s in scen], minimum)
            infer = _recurring([list(s["clarification_oracle"].get("inferable_without_user_question") or []) for s in scen], minimum)
            assume = _recurring([list(s["clarification_oracle"].get("acceptable_assumptions") or []) for s in scen], minimum)
            avoid = _recurring([list(s["clarification_oracle"].get("avoid_unnecessary_questions") or []) for s in scen], minimum)
            outcomes = _recurring([list(s.get("acceptable_terminal_outcomes") or []) for s in scen], minimum)
            prohibited = _generic(_recurring([list(s.get("prohibited_behaviors") or []) for s in scen], minimum))
            body = {"ask_the_user_about": [x for x, _ in resolve], "question_intents": [x for x, _ in ask], "work_out_without_asking": [x for x, _ in infer], "acceptable_provisional_assumptions": [x for x, _ in assume],
                    "do_not_ask": [x for x, _ in avoid], "good_endings": [x for x, _ in outcomes], "never": [x for x, _ in prohibited],
                    "rule": "Continue until the material requirements are confirmed or the limitation is stated truthfully; do not force a fixed dialogue and never re-ask a confirmed field."}
            title = f"Consultation playbook: {_humanise(typ)}"
        else:
            goals = _recurring([list(s.get("decision_progress_goals") or []) for s in scen], minimum)
            outcomes = _recurring([list(s.get("acceptable_terminal_outcomes") or []) for s in scen], minimum)
            steps = _recurring([list(s.get("acceptable_next_steps") or []) for s in scen], minimum)
            clar = _recurring([list(s.get("conditions_for_clarification") or []) for s in scen], minimum)
            inv = _recurring([list(s.get("conditions_for_schema_investigation") or []) for s in scen], minimum)
            prohibited = _generic(_recurring([list(s.get("prohibited_behaviors") or []) for s in scen], minimum))
            claims = _generic(_recurring([list(s.get("prohibited_unsupported_claims") or []) for s in scen], minimum))
            body = {"progress_goals": [x for x, _ in goals], "good_endings": [x for x, _ in outcomes], "next_steps": [x for x, _ in steps], "clarify_when": [x for x, _ in clar],
                    "investigate_the_schema_when": [x for x, _ in inv], "never": [x for x, _ in prohibited], "never_claim": [x for x, _ in claims],
                    "sql": "An exploratory consultation need not end in SQL; extraction is premature until a direction and its approval are agreed."}
            title = f"Consultation playbook: {_humanise(typ)}"
        concepts = _words(typ, title) + cues.get(typ, [])
        out.append({"id": f"KE-C-{typ}", "type": "C", "kind": "playbook", "family": typ, "domain": "", "title": title,
                    "description": f"A reusable strategy for the consultation situation '{_humanise(typ)}', distilled from what recurs across {n} construction scenarios of that type; it holds no scenario answers.",
                    "concepts": concepts, "applicability": [f"The conversation matches: {_humanise(typ)}."], "exclusions": ["It never replaces what the catalogue establishes: every database claim still has to be grounded."],
                    "evidence": {"tables": [], "columns": [], "relationships": []}, "body": body,
                    "provenance": {"scenario_type": typ, "scenarios": len(scen), "scenario_ids": sorted(s["scenario_id"] for s in scen), "recurrence_rule": f"statements kept only when seen in at least {minimum} of {n} scenarios"},
                    "trust": "reference", "executable": None})
    return out


def digest(entries: list) -> str:
    return hashlib.sha256(repr(sorted(e["id"] for e in entries)).encode()).hexdigest()[:16]
