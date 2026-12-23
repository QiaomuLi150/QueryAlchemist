"""M26-F: the grounded output contract. ONE typed record of what the dataset will deliver and why, kept in the plan itself (plan["columns"] is still the only list that is
built, checked and delivered; plan["output"] holds the contract around it), so every approval is bound to it through the plan hash.

Three kinds of information stay apart:
  1. the model's PROPOSAL: per column a `basis` (kind requested | added, and the user's words it rests on), the plan's `output_scope` (listed | open), the things the user asked
     for that no column provides (`unmet`) and the things the user asked to leave out (`excluded`), each with the user's own words;
  2. what is ESTABLISHED about each proposal, by code, from the user's actual words: a quote is accepted only if those words really occur in what the user typed (never invented
     evidence), a requirement the checker mapped to the column counts as a request too, and a decision the analyst took is final: status requested | added | unverified |
     confirmed | excluded;
  3. DETERMINISTIC implementation: which columns are delivered follows from the status and the scope by one rule (`settle`); nothing is removed because of how a column is
     used (as a filter, as an operand) or because of a word it shares with the request, and nothing is rewritten by a later heuristic.

A field's other roles (a filter, the operand of a derived column) are not roles in this contract: the compiler reads a column's `sources` and `filters`, so a column that is
also an operand or a filter is delivered exactly when it is a requested output, never because of how else it is used.
"""
from __future__ import annotations

import copy
import re

from . import consultant as C
from . import governance as G
from . import requirements as R
from . import temporal as T

SCOPES = ("listed", "open")
BASIS_KEYS = ("kind", "quote", "claimed", "status", "evidence")
DELIVER = {"requested", "confirmed"}


def proposal_of(d: dict) -> dict | None:
    """The model's declared grounding in a plan/revise action. None for other actions. `grounded` is False when the model supplied none of it (an ungrounded caller: the
    M25 vetting applies)."""
    a = d.get("action")
    src = d.get("plan") if a == "plan" else d.get("changes") if a == "revise" else None
    if not isinstance(src, dict):
        return None
    cols = src.get("columns", []) if a == "plan" else [*(src.get("change_columns") or []), *(src.get("add_columns") or [])]
    scope = src.get("output_scope")
    unmet = src.get("unmet")
    excluded = src.get("excluded")
    return {"grounded": scope in SCOPES or any(isinstance(c, dict) and "basis" in c for c in cols) or bool(unmet) or bool(excluded),
            "scope": scope if scope in SCOPES else None,
            "unmet": None if unmet is None else [str(x).strip() for x in unmet if str(x).strip()],
            "excluded": None if excluded is None else [{"what": e.get("what"), "quote": str(e.get("quote") or "").strip(), "column": str(e.get("column") or "").strip()} for e in excluded if isinstance(e, dict)],
            "proposed": {C.snake(c["name"]) for c in cols if isinstance(c, dict) and c.get("name")},
            "removed": {C.snake(n) for n in (src.get("remove_columns") or [])}}


def strip(d: dict) -> None:
    """The contract keys are not plan fields: they are read once (proposal_of) and kept as plan["output"]."""
    for key in ("plan", "changes"):
        if isinstance(d.get(key), dict):
            for k in ("output_scope", "unmet", "excluded"):
                d[key].pop(k, None)


def _mapped(items: list[dict], name: str) -> bool:
    """Whether an active requirement the checker could place (resolved or to confirm) points at this column as something the user asked FOR."""
    for r in items or []:
        if r.get("state") != "active" or r.get("kind") not in ("column", "rule") or r.get("status") not in ("resolved", "to_confirm"):
            continue
        if R._LEAVES_OUT.search(r.get("quote", "")) and not R._KEEPS.search(r.get("quote", "")):
            continue
        if f"column:{name}" in (r.get("elements") or []):
            return True
    return False


def _evaluate(c: dict, said: dict[int, str], items: list[dict]) -> dict:
    if c.get("definition") == "the applicant the row belongs to":            # the system's own convenience column on a history table (open requests only): never a claim of the user's
        return {"kind": "added", "status": "added", "evidence": ""}
    b = c.get("basis") if isinstance(c.get("basis"), dict) else {}
    kind = b.get("kind") if b.get("kind") in ("requested", "added") else ""
    quote = str(b.get("quote") or "").strip()
    found = bool(quote) and R.find_quote(quote, said) is not None
    if kind == "requested" and found:
        status, evidence = "requested", "words"
    elif _mapped(items, c["name"]):
        status, evidence = "requested", "checker"
    elif kind == "added":
        status, evidence = "added", ""
    else:
        status, evidence = "unverified", ""
    out = {"kind": kind, "status": status, "evidence": evidence}
    if found:
        out["quote"] = quote
    elif quote:
        out["claimed"] = quote                          # what the model claimed the user said, kept visibly NOT as the user's words
    return out


def _clean(b) -> dict:
    return {k: str(v) for k, v in (b or {}).items() if k in BASIS_KEYS and isinstance(v, (str, int, float))}


def settle(cols: list[dict], scope: str) -> tuple[list[dict], list[dict], list[str]]:
    """(delivered, left out, pending names): the one rule. A column is delivered when it is a requested output or the analyst confirmed it; the assistant's own additions and
    the claims the user's words do not support are delivered only when the request is open; an analyst's exclusion always stands; a listed request with an unsupported claim
    waits for the analyst's decision (pending) and is not delivered meanwhile."""
    delivered, left, pending = [], [], []
    for c in cols:
        st = (c.get("basis") or {}).get("status", "unverified")
        if st in DELIVER or (scope == "open" and st in ("added", "unverified")):
            delivered.append(c)
        else:
            left.append(c)
            if scope == "listed" and st == "unverified":
                pending.append(c["name"])
    return delivered, left, pending


def _assemble(plan: dict, cols: list[dict], scope: str, by: str, unmet: list[str], excluded: list[dict]) -> dict:
    delivered, left, pending = settle(cols, scope)
    p = copy.deepcopy(plan)
    p["columns"] = delivered
    p["output"] = {"mode": "exact" if scope == "listed" else "open", "by": by, "left_out": left, "dropped": [c["name"] for c in left], "pending": pending,
                   "unmet": unmet, "excluded": excluded}
    return p


def _scope_by_words(scope: str, said: dict[int, str], cols: list[dict]) -> tuple[str, bool]:
    """A listed request stays listed unless the user's own words leave the choice open ("and any other useful columns") in the message that states a requested field (or, with
    none, the latest message). The user's words beat the model's reading of them; the analyst can still choose either."""
    if scope != "listed":
        return scope, False
    at = {R.find_quote(c["basis"]["quote"], said) for c in cols if (c.get("basis") or {}).get("quote")} - {None}
    texts = [said[i] for i in sorted(at)] or ([said[max(said)]] if said else [])
    if any(R._OPEN.search(t) for t in texts):
        return "open", True
    return scope, False


def resolve(plan: dict, proposal: dict, prev: dict | None, said: dict[int, str], items: list[dict], introduced: set[str], disc=None) -> tuple[dict, list[str]]:
    """The plan with its contract settled, and notes for the user (what was left out and why, what needs a decision). `prev` is the plan before this action (None for a
    first plan); decisions already taken stay unless the model proposes the column again."""
    old_out = (prev or {}).get("output") or {}
    keep = {}
    if prev:                                                 # earlier statuses, delivered or left out
        for c in [*prev.get("columns", []), *old_out.get("left_out", [])]:
            keep[c["name"]] = c
    cols = []
    names = {c["name"] for c in plan["columns"]}
    for c in plan["columns"]:
        c = copy.deepcopy(c)
        if c["name"] in keep and c["name"] not in introduced and c["name"] not in proposal["proposed"] and (keep[c["name"]].get("basis") or {}).get("status"):
            c["basis"] = _clean(keep[c["name"]]["basis"])
        else:
            c["basis"] = _clean(_evaluate(c, said, items))
        cols.append(c)
    if prev:                                                 # left-out columns the plan still carries (not re-proposed, not removed)
        for n, c in keep.items():
            if n not in names and n in {x["name"] for x in old_out.get("left_out", [])} and n not in proposal["removed"]:
                cols.append(copy.deepcopy(c))
    scope = proposal["scope"] or ("listed" if old_out.get("mode") == "exact" else "open")
    by = "model" if proposal["scope"] else old_out.get("by", "model")
    scope, overridden = _scope_by_words(scope, said, cols)
    if overridden:
        by = "user_words"
    unmet = [q for q in (proposal["unmet"] if proposal["unmet"] is not None else old_out.get("unmet", [])) if R.find_quote(q, said) is not None]
    # V1.2 (A): an exclusion is accepted only when its words bind it to a referent (outcome, key or a catalog column); a failed binding is kept as `unresolved` / `ambiguous`,
    # never dropped and never accepted for the label the model chose. Leave-out statements about a catalog column are also read from the words themselves, so a model reading that
    # contradicts them cannot overwrite them.
    proposed_ex = proposal["excluded"] if proposal["excluded"] is not None else old_out.get("excluded", [])
    if disc is not None:
        excluded = [g for g in (G.ground_exclusion(e, said, disc) if e.get("status") is None else e for e in proposed_ex) if g["status"] != "rejected"]
        excluded += G.detect_exclusions(said, disc, excluded)
    else:                                                       # no catalog (tests of the contract alone): the earlier rule, quote present and label valid
        excluded = [{**e, "referent": e.get("what"), "status": "bound"} for e in proposed_ex if e.get("what") in ("outcome", "key") and R.find_quote(e.get("quote", ""), said) is not None]
    delivered_quotes = {R._plain(c["basis"].get("quote", "")) for c in cols if c["basis"].get("status") in DELIVER and c["basis"].get("quote")}
    unmet = [q for q in unmet if R._plain(q) not in delivered_quotes]
    out = _assemble(plan, cols, scope, by, unmet, excluded)
    if scope == "listed" and (found := R.requested_outputs(items, said, out)).get("order"):          # "in this order": the words' order, not the model's
        rank = {n: i for i, n in enumerate(found["order"])}
        out["columns"] = sorted(out["columns"], key=lambda c: rank.get(c["name"], len(rank)))
    notes: list[str] = []
    o = out["output"]
    if scope == "listed":
        added = [c["name"] for c in o["left_out"] if c["basis"].get("status") == "added"]
        if added:
            notes.append("**Output columns:** you listed the columns you want, so the dataset has exactly those" + (" and the row key" if out["grain"] != "group" else "")
                         + (" and the outcome" if out.get("target") else "") + ". I left out " + ", ".join(f"`{n}`" for n in added) + " (my own additions, not in your list). Say so if you want one of them.")
        if o["pending"]:
            notes.append("**Please decide:** " + ", ".join(f"`{n}`" for n in o["pending"]) + " rest" + ("s" if len(o["pending"]) == 1 else "") + " on words I could not find in your messages. "
                         "Deliver or leave out each in the output contract; the dataset is not built until you do.")
    if overridden:
        notes.append("**Output columns:** your words leave the choice of extra columns to me, so the columns I proposed stand.")
    return out, notes


def carry_edit(submitted: dict, prior: dict) -> dict:
    """The plan an analyst's direct edit describes, with the contract carried: each submitted column keeps the grounding it had (a request stays a request), a column that was
    only the assistant's or unsupported is confirmed by being in the analyst's list, and proposed columns the editor does not show stay where they were. What the analyst
    lists is the projection (listed, by the analyst)."""
    out = prior.get("output") or {}
    old = {c["name"]: c for c in [*prior["columns"], *out.get("left_out", [])]}
    cols = []
    for c in submitted["columns"]:
        c = copy.deepcopy(c)
        b = _clean((old.get(c["name"]) or {}).get("basis"))
        c["basis"] = b if b.get("status") in DELIVER else {**b, "status": "confirmed", "evidence": "analyst"}
        cols.append(c)
    names = {c["name"] for c in cols}
    cols += [copy.deepcopy(c) for c in out.get("left_out", []) if c["name"] not in names]
    return _assemble(submitted, cols, "listed", "analyst", out.get("unmet", []), out.get("excluded", []))


def decide(plan: dict, deliver: dict[str, bool] | None = None, scope: str | None = None, waive: list[str] | None = None) -> tuple[dict, list[str]]:
    """The analyst's structured resolution (no model): `deliver` {column: True/False} for any proposed column, `scope` listed | open. Returns (plan, unknown names). Decided
    columns are final (confirmed / excluded) until the model proposes them again."""
    out = copy.deepcopy(plan.get("output") or {})
    cols = [copy.deepcopy(c) for c in [*plan["columns"], *out.get("left_out", [])]]
    by_name = {c["name"]: c for c in cols}
    unknown = [n for n in (deliver or {}) if n not in by_name]
    for n, want in (deliver or {}).items():
        if n in by_name:
            by_name[n]["basis"] = {**_clean(by_name[n].get("basis")), "status": "confirmed" if want else "excluded", "evidence": "analyst"}
    use = scope if scope in SCOPES else ("listed" if out.get("mode") == "exact" else "open")
    by = "analyst" if (deliver or scope or waive) else out.get("by", "model")
    gone = {R._plain(q) for q in waive or []}
    return _assemble(plan, cols, use, by, [q for q in out.get("unmet", []) if R._plain(q) not in gone], out.get("excluded", [])), unknown


def model_view(plan: dict) -> dict:
    """The plan as the planning model is shown it (CURRENT PLAN): the contract compacted to what it needs to revise correctly (each column's kind, status and the user's words; the names and
    statuses of the columns left out; what is pending, unmet, excluded). The left-out columns' full definitions, the evidence fields and the model's own claimed quotes are not repeated:
    the prompt has a character budget (PROMPT_CHARS), and a call that exceeds it is built again with the compact catalogue (no example plans)."""
    out = copy.deepcopy(plan)
    for c in out.get("columns", []):
        if isinstance(c.get("basis"), dict):
            c["basis"] = {k: v for k, v in c["basis"].items() if k in ("kind", "status", "quote")}
    if isinstance(out.get("output"), dict) and "left_out" in out["output"]:
        o = out["output"]
        out["output"] = {"mode": o.get("mode"), "left_out": [{"name": c["name"], "status": (c.get("basis") or {}).get("status", "")} for c in o["left_out"]],
                         **{k: o[k] for k in ("pending", "unmet", "excluded") if o.get(k)}}
    return out


def contract_of(plan: dict) -> dict | None:
    out = plan.get("output")
    return out if isinstance(out, dict) and ("left_out" in out or "pending" in out) else None


def basis_text(c: dict) -> str:
    b = c.get("basis") or {}
    st = b.get("status", "")
    if st == "requested":
        return (f"requested: “{b['quote']}”" if b.get("quote") else "requested (the automatic check tied it to your words)")
    if st == "confirmed":
        return "confirmed by you"
    if st == "excluded":
        return "left out by you"
    if st == "added":
        return "my own addition (not in your words)"
    return "not tied to your words"


def _excluded_text(e: dict, plan: dict) -> str:
    st = G.exclusion_state(e, plan)
    what = {"outcome": "the outcome", "key": "the row key"}.get(e.get("referent"), f"`{e['referent']}`" if e.get("referent") else "something I could not tie to a column")
    return f"{what} (“{e['quote']}”): " + {"satisfied": "verified, the plan does not deliver it", "violated": "**the plan still delivers it**",
                                          "ambiguous": "**which column you mean is not clear** (" + ", ".join(f"`{c}`" for c in e.get("candidates", [])) + ")",
                                          "unresolved": "**I could not tie this to a column of the data**"}.get(st, st)


def render(plan: dict, disc=None) -> str:
    """The contract in plain words, written by code from the typed plan: what a row is, the delivered columns in order and what each rests on, what the system always adds, what is
    left out, the time conditions as stored, and what is unresolved. No model sentence. Markdown: one paragraph or list per section."""
    out = contract_of(plan)
    keys = ", ".join(C.keys_of(plan, disc)) if disc is not None else ("sk_id_curr" if plan.get("grain") == "applicant" else "the record key")
    sections = []
    if plan.get("grain") == "group":
        sections.append(f"**One row per** combination of {', '.join(plan.get('group_by') or [])}.")
    else:
        sections.append(f"**One row per** {'applicant' if plan.get('grain') == 'applicant' else plan.get('unit_table', '') + ' record'}.")
    sections.append("**Delivered columns, in order:**\n" + "\n".join(f"- `{c['name']}` — {basis_text(c) if out else 'proposed'}" for c in plan["columns"]))
    system = ([] if plan.get("grain") == "group" else [f"the row key ({keys}), which identifies each row and lets every value be checked against the source"]) \
        + ([f"the outcome ({plan['target']})"] if plan.get("target") and plan.get("grain") != "group" else [])
    if system:
        sections.append("**Always included by the system:** " + "; ".join(system) + ". These cannot be left out of a dataset that is verified row by row.")
    if out and out.get("left_out"):
        sections.append("**Not delivered:**\n" + "\n".join(f"- `{c['name']}` — {basis_text(c)}" + (" **(needs your decision)**" if c["name"] in out.get("pending", []) else "") for c in out["left_out"]))
    if out and out.get("unmet"):
        sections.append("**You asked for, and no column provides:** " + "; ".join(f"“{q}”" for q in out["unmet"]))
    if out and out.get("excluded"):
        sections.append("**You asked to leave out:** " + "; ".join(_excluded_text(e, plan) for e in out["excluded"]))
    timed = [(c["name"], R.interval_of(c)) for c in [*plan["columns"], *((out or {}).get("left_out") or [])] if R.interval_of(c) is not None]
    if timed:
        sections.append("**Time conditions, as stored:**\n" + "\n".join(f"- `{n}`: {T.describe(iv)}" for n, iv in timed))
    return "\n\n".join(sections)


def compile_period(c: dict, field: str, relation: str, a: str, b: str = "", a_incl: bool = True, b_incl: bool = True) -> dict:
    """The column with its period on `field` replaced by the typed period given: relation between (a and b before the application), older (more than / at least a before it),
    newer (less than / at most a before it) or none (no period on that time column); exact decimal text; whether each end counts. Only the inequality conditions on that time column are replaced; every other condition
    stays, and a window is cleared (a column has one period). The operators and signs are written here, never by the caller."""
    from decimal import Decimal
    x = Decimal(str(a or 0))
    y = Decimal(str(b)) if str(b).strip() else None
    ge = lambda v, incl: {"column": field, "op": ">=" if incl else ">", "values": [str(-v)]}
    le = lambda v, incl: {"column": field, "op": "<=" if incl else "<", "values": [str(-v)]}
    if relation == "between":
        if y is None or x == y:
            raise ValueError("a period between two distances needs two different numbers")
        far, near = (x, y) if x > y else (y, x)
        far_i, near_i = (a_incl, b_incl) if x > y else (b_incl, a_incl)
        new = [ge(far, far_i), le(near, near_i)]
    elif relation == "older":
        new = [le(x, a_incl)]
    elif relation == "newer":
        new = [ge(x, a_incl)]
    elif relation == "none":
        new = []
    else:
        raise ValueError(f"unknown relation {relation!r}")
    p = copy.deepcopy(c)
    name = field.rpartition(".")[2]
    p["filters"] = [f for f in p.get("filters") or [] if not (f.get("column", "").rpartition(".")[2] == name and f.get("op") in (">", ">=", "<", "<="))] + new
    p["window"] = None
    return p
