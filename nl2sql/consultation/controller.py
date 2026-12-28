"""The consultation controller: one conversational application over the original database.

A turn: refresh the authorised catalogue (a changed grant or schema voids everything built on the old one) -> gather context by bounded progressive retrieval -> ONE typed model
decision (reply, ask, retrieve, recommend, specify, extract, lookup, guide) -> code carries it out. The model proposes; code grounds, checks and records:
  * recommendations and specifications are grounded against the catalogue and the PK/FK graph (missing identifiers, unconnected tables, feasibility are computed, not claimed);
  * SQL is written by the model from a retrieved context pack, checked statically (identifiers, declared joins, arithmetic, time), repaired at most once, then submitted to the
    governed session: approval bound to the SQL, schema, principal, session and specification digest; read-only execution under that grant;
  * a delivered dataset gets a per-property verification report (nothing is rolled up into "verified"), an export, provenance, and guidance that says it is model-written.
State is the existing versioned Workspace: changing the objective or specification invalidates the SQL, dataset, validation and guidance built on the old one.
Every model request goes through ModelGateway (window, context-names-only-the-pack, calls per turn)."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..consultant.workspace import Workspace
from ..qa import authorization as AUTH
from ..qa.engine import BG
from ..qa.session import ApprovalError, ProviderError, PUBLISHED, QASession
from ..retrieval.context import ContextPolicy, ContextService
from ..retrieval.docs import CatalogDocs
from . import prompts as P
from . import sqlcheck as SC
from . import spec as SP
from .export import export_zip
from .gateway import (ContextBudgetExceeded, DeadlineExceeded, FullCataloguePrevented, ModelGateway, ModelOutputError, RetrievalBudgetExceeded, TurnBudgetExceeded)
from . import contract as CT
from . import identity as IDENT
from .progressive import Outcome, ProgressiveRetriever, RetrievalBudget
from .verify import verify_dataset

AS_OF = "2026-10-31"                                   # the original database's as-of date (its documentation); a deployment passes its own


@dataclass
class TurnResult:
    messages: list = field(default_factory=list)       # what the assistant said this turn
    action: str = ""
    run_id: str = ""                                   # a statement awaiting approval
    stop_reason: str = ""                              # why the turn ended: done | clarification | decide_budget | turn_budget | context_budget | model_output | refused
    retrieval: list = field(default_factory=list)      # the progressive retrieval outcome of each gather
    feasibility: dict | None = None
    model_calls: int = 0
    failure: str = ""                                  # the actual reason a turn did not complete (deadline, model_unavailable, ...): a timeout is never reported as a clarification
    elapsed_s: float = 0.0
    retrievals: int = 0                                # retrieval operations spent this turn (schema gathers and experience retrievals)
    knowledge: dict = field(default_factory=dict)      # experience references retrieved, expansion candidates accepted/rejected, executable reuse decision

    @property
    def text(self) -> str:
        return "\n\n".join(m["text"] for m in self.messages)


class Consultation:
    def __init__(self, engine, chat, *, docs: CatalogDocs | None = None, policy: ContextPolicy | None = None, principal: str = "analyst", workspace: Workspace | None = None,
                 as_of: str = AS_OF, retrieval_budget: RetrievalBudget = RetrievalBudget(), state_dir: str | Path | None = None, max_decides: int = 3,
                 allow_unverified: bool = False, experience=None, max_calls_per_turn: int = 4, deny_columns=(), knowledge=None, deadline_s: float | None = 240.0,
                 max_retrievals: int = 6):
        self.engine, self.chat, self.docs = engine, chat, docs or CatalogDocs.from_metadata()
        self.policy, self.principal, self.as_of = policy or ContextPolicy(), principal, as_of
        self.retrieval_budget, self.max_decides, self.allow_unverified = retrieval_budget, max_decides, allow_unverified
        self.max_calls_per_turn = max_calls_per_turn
        self.deny_columns = tuple(deny_columns)             # "schema.table.column" hidden from this principal's scope though the table is readable (a column-level policy)
        self.ws = workspace or Workspace()
        self.state_dir = Path(state_dir) if state_dir else None
        self.session = QASession(engine, principal, review_reads="scoped")
        self.feas: SP.Feasibility | None = None
        self.pending: dict = {}                        # run_id -> {kind, question, spec, spec_digest, findings, pack_fingerprint, version}
        self.delivered: dict = {}                      # run_id -> {columns, rows, sql, spec, report, provenance, truncated}
        self.experience = experience                   # legacy specification-keyed repository: READ-ONLY here (nothing a user does admits anything)
        self.knowledge = knowledge                     # institutional knowledge (experience RAG + verified templates): READ-ONLY
        self.deadline_s, self.max_retrievals = deadline_s, max_retrievals
        self._retrievals = 0
        self._turn_refs = None
        self._expanded = False
        self._delivery_corrected = False               # one correction of a contradictory delivery per turn
        self._reuse_miss = ""                          # the analyst's words already matched against the verified templates this turn, without a hit
        self.events: list = []
        self._objective_from_lookup = False            # the session's objective came from a lookup question: a later modelling request replaces it (found live)
        self._build()

    # ------------------------------------------------------------------ catalogue and authorisation
    def _build(self) -> None:
        self.service = ContextService.from_engine(self.engine, docs=self.docs, policy=self.policy, deny_columns=self.deny_columns)
        self.gateway = ModelGateway(self.chat, self.service.scope.known_ids | self.service.scope.tables, counter=self.service.counter, max_calls_per_turn=self.max_calls_per_turn)
        self.retriever = ProgressiveRetriever(self.service, self.retrieval_budget, frozenset(self.service.scope.columns))
        self.meta = {t["table_id"]: t for t in self.service.tables}
        self._refresh_denied()

    def _refresh_denied(self) -> None:
        sc = self.service.scope
        permitted = {c for cs in sc.columns.values() for c in cs}
        denied = {c for t, cs in sc.columns.items() for c in (self.docs.tables.get(t) or {}).get("columns", {}) if c not in cs}
        bare = sorted((denied - permitted), key=len, reverse=True)
        names = [n for n in bare if "_" in n and len(n) >= 6]
        self._denied_bare = re.compile(r"\b(" + "|".join(re.escape(n) for n in names) + r")\b") if names else None

    def _ensure_current(self, res: TurnResult) -> None:
        """A changed grant or schema invalidates every artifact built on the old catalogue and every pending approval (the approval digest also binds the schema fingerprint)."""
        if self.engine.schema_fingerprint() == self.service.catalog_fp:
            return
        self.engine.refresh()
        self._build()
        hit = self.ws.invalidate("access", "the authorised catalogue changed")
        self.pending.clear()
        self.feas = None
        if self.experience:
            self.experience.on_catalogue_change(self)
        self._event("catalogue_changed", invalidated=hit)
        self._say(res, "Your access or the database schema changed since the last step, so I rebuilt what I can see" + (f" and set aside: {', '.join(hit)}." if hit else "."), "limitation")

    def _event(self, kind: str, **kw) -> None:
        self.events.append({"t": round(time.time(), 2), "kind": kind, **kw})

    def _say(self, res: TurnResult, text: str, kind: str = "") -> None:
        self.ws.say("assistant", text, kind)
        res.messages.append({"text": text, "kind": kind})

    # ------------------------------------------------------------------ one turn
    def send(self, text: str) -> TurnResult:
        res = TurnResult()
        t_start = time.monotonic()
        self.gateway.new_turn(self.deadline_s)
        self._retrievals, self._turn_refs, self._expanded = 0, None, False
        self._delivery_corrected, self._reuse_miss = False, ""
        self._ensure_current(res)
        self.ws.say("user", text)
        first = not self.ws.objective
        if first:
            self.ws.set_objective(text)
        hints: dict = {"tables": (), "queries": ()}
        try:
            for _ in range(self.max_decides):
                self.gateway.clock and self.gateway.clock.check("the next step")
                outcome = self._gather(text, hints, res)
                res.retrieval.append(outcome.as_dict())
                d = self._decide(text, outcome)
                if d["action"] == "lookup" and d.get("delivery") == "dataset":
                    d = self._settle_delivery(d, text, outcome, res)
                res.action = d["action"]
                if d["action"] in ("recommend", "specify") and self._objective_from_lookup:
                    self.ws.set_objective(text)                # a modelling request after a mere question starts the modelling objective (before the plan is written)
                    self._objective_from_lookup = False
                if d["action"] == "retrieve":
                    new = self._valid_hints(d.get("retrieve") or {})
                    if not new["tables"] and not new["queries"]:
                        self._say(res, d.get("message") or "I could not find anything further to look for.", "limitation")
                        res.stop_reason = "no_more_retrieval"
                        break
                    hints = new
                    continue
                self._act(d, outcome, text, res)
                if first and d["action"] == "lookup":
                    self._objective_from_lookup = True
                res.stop_reason = res.stop_reason or "done"
                break
            else:
                self._say(res, "I searched the catalogue several times without settling on a next step. Tell me more about the population, the outcome or the data you expect, and I will search again.", "limitation")
                res.stop_reason = "decide_budget"
        except TurnBudgetExceeded as e:
            self._say(res, f"I stopped: {e}.", "limitation"); res.stop_reason = "turn_budget"
        except (ContextBudgetExceeded, FullCataloguePrevented) as e:
            self._say(res, f"I stopped because a model request would not fit its context rules: {e}", "limitation"); res.stop_reason = "context_budget"
        except ModelOutputError as e:
            self._say(res, f"The model's answer could not be used ({e}). Nothing was changed.", "limitation"); res.stop_reason = "model_output"
        except DeadlineExceeded as e:
            self._say(res, f"I ran out of processing time ({e}). Your messages and everything already agreed are kept; nothing was changed or run. Send the request again, or a narrower one.", "limitation")
            res.stop_reason, res.failure = "deadline", "deadline"
            self._event("deadline", elapsed=round(time.monotonic() - t_start, 1))
        except RetrievalBudgetExceeded as e:
            self._say(res, f"I stopped searching the catalogue: {e}. Tell me more about the data you expect and I will search again.", "limitation")
            res.stop_reason, res.failure = "retrieval_budget", "retrieval_budget"
        except (ProviderError, BG.ContextBudgetExceeded) as e:       # the model did not answer (timeout, connection, server error) or the sender refused an oversize request: a clear message, the session intact
            self._say(res, f"The language model did not answer this step ({str(e)[:200]}). Nothing was changed; you can send the message again.", "limitation"); res.stop_reason = "model_unavailable"
            res.failure = "model_unavailable"
            self._event("model_unavailable", error=type(e).__name__)
        res.model_calls = self.gateway.calls_this_turn
        res.retrievals, res.elapsed_s = self._retrievals, round(time.monotonic() - t_start, 2)
        if self.state_dir:
            self.ws.save(self.state_dir)
        return res

    def _valid_hints(self, r: dict) -> dict:
        scope = self.service.scope.columns
        return {"tables": tuple(t for t in dict.fromkeys(r.get("tables") or []) if t in scope), "queries": tuple(q for q in dict.fromkeys(r.get("queries") or []) if q.strip())[:4]}

    def _op(self, what: str) -> None:
        """One retrieval operation (a schema gather or an experience retrieval) against the per-turn budget."""
        if self._retrievals >= self.max_retrievals:
            raise RetrievalBudgetExceeded(f"{self.max_retrievals} retrieval operations already used this turn ({what})")
        if self.gateway.clock:
            self.gateway.clock.check(what)
        self._retrievals += 1

    def _spec_words(self) -> str:
        p = self.ws.plan or {}
        return " ".join([str(p.get("title", "")), str(p.get("population", "")), str(p.get("grain", "")), (p.get("target") or {}).get("description", "")] + [f.get("name", "") + " " + f.get("definition", "") for f in p.get("features") or []])

    def _gather(self, text: str, hints: dict, res: TurnResult | None = None) -> Outcome:
        q = text if text.strip() == self.ws.objective else f"{self.ws.objective}. {text}"
        keep = tuple(self.ws.plan.get("tables", ())) if self.ws.plan else ()
        self._op("schema retrieval")
        out = self.retriever.gather(q, must_include=keep, hint_tables=hints["tables"], hint_queries=hints["queries"])
        self._outcome = out
        kn = self.knowledge
        if kn is not None and not kn.config.references and res is not None:
            res.knowledge.setdefault("references", {"enabled": False})
        if kn is not None and kn.config.references and self._turn_refs is None:
            self._op("experience retrieval")
            self._turn_refs = kn.retrieve(f"{q} {self._spec_words()}", self.service.scope, self.service.graph, self.service.counter)
            if res is not None:
                res.knowledge["references"] = self._turn_refs.trace
            if self._turn_refs.hits:
                self.ws.put("references", {"ids": self._turn_refs.ids})
        refs = self._turn_refs
        if res is not None:
            res.knowledge["context"] = {"schema_tokens": out.pack.tokens, "schema_budget": out.pack.budget, "reference_tokens": refs.tokens if refs else 0, "stop_reason": out.stop_reason}
        if refs is not None and refs.hits and not self._expanded:
            exp = kn.expansion(refs, self.service.scope, self.service.graph, out.pack.tables, [t for t in out.pack.tables if out.pack.roles.get(t) in ("anchor", "pinned")])
            self._expanded = True
            if res is not None:
                res.knowledge["initial_schema"] = list(out.pack.tables)
                res.knowledge["expansion"] = exp
            new = [a["table"] for a in exp["accepted"]]
            if new:
                self._op("schema retrieval for experience-derived tables")
                out2 = self.retriever.gather(q, must_include=keep, hint_tables=tuple(dict.fromkeys([*hints["tables"], *new])), hint_queries=hints["queries"])
                landed = [t for t in new if t in out2.pack.tables]
                if res is not None:
                    res.knowledge["expansion"]["landed"] = landed
                    res.knowledge["expansion"]["dropped_by_budget"] = [t for t in new if t not in landed]
                    res.knowledge["final_schema"] = list(out2.pack.tables)
                self._outcome = out = out2
        return out

    # ------------------------------------------------------------------ the model's decision
    _REF = re.compile(r"\b([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)(?:\.([a-z_][a-z0-9_]*))?\b")

    def _clean(self, text: str) -> str:
        """Identifiers this principal cannot read are never shown to the model again (named in an earlier model proposal, or before a grant changed): a table outside the scope, a column of
        an allowed table that the scope does not permit (as schema.table.column), and the bare name of a denied column that no readable table has (when it is identifier-like)."""
        scope = self.service.scope

        def mask(m):
            t, c = f"{m.group(1)}.{m.group(2)}", m.group(3)
            if t in scope.known_ids:
                if t not in scope.columns:
                    return "[unavailable]"
                if c and c not in scope.columns[t] and c in (self.docs.tables.get(t) or {}).get("columns", {}):
                    return "[unavailable]"
            return m.group(0)
        out = self._REF.sub(mask, text)
        return self._denied_bare.sub("[unavailable]", out) if self._denied_bare else out

    def _state_text(self) -> str:
        w = self.ws
        recent = [f"{m['role'].upper()}: {m['text'][:280]}" for m in w.messages[-6:-1]]
        parts = [f"OBJECTIVE: {w.objective}", f"SPECIFICATION v{w.version}:\n" + SP.summarize(w.plan, self.service.counter, 700)]
        if self.feas:
            parts.append(f"FEASIBILITY: {self.feas.status}; " + "; ".join(self.feas.reasons)[:400])
        parts.append("DELIVERED DATASETS: " + str(len(w.deliveries)))
        if recent:
            parts.append("RECENT CONVERSATION:\n" + "\n".join(recent))
        return self._clean("\n".join(parts))

    def _allowed(self, pack) -> set:
        """What a request built from `pack` may name: its tables, and the tables its foreign keys point to (the pack marks those "not in this context", which tells the model what it could ask for)."""
        out = set(pack.tables)
        for t in pack.tables:
            out |= {fk["references_table"] for fk in (self.meta.get(t) or {}).get("foreign_keys", [])}
        return out

    def _conversation_tables(self) -> set:
        """Tables the application itself has already named in this conversation (the specification, offered options, its own earlier messages): legitimate in the state text."""
        blob = " ".join(m["text"] for m in self.ws.messages[-6:] if m["role"] == "assistant") + json.dumps(self.ws.plan or {}) + json.dumps(self.ws.options or [])
        return {t for t in re.findall(r"[a-z_]+\.[a-z_]+", blob) if t in self.service.scope.columns}

    def _decide(self, text: str, outcome: Outcome, correction: str = "") -> dict:
        pack = outcome.pack
        note = f"RETRIEVAL: stop reason {outcome.stop_reason}; " + ("sufficient" if pack.sufficient else "possibly incomplete: " + "; ".join(pack.insufficiency)[:300])
        refs = self._turn_refs
        ctx = f"CONTEXT\n{pack.text}\n\n{note}\n\n" + (f"INSTITUTIONAL REFERENCES (experience; not authority for the database)\n{refs.text}\n\n" if refs and refs.text else "") + self._state_text() + (f"\n\n{correction}" if correction else "")
        allowed = self._allowed(pack) | self._conversation_tables() | {t for t in re.findall(r"[a-z_]+\.[a-z_]+", note) if t in self.service.scope.columns} | set(refs.tables if refs else ())
        d = self.gateway.call("decide", P.DECIDE_SYSTEM, ctx, "", P.DECIDE_SCHEMA, free_text=f"ANALYST: {text}", allowed=allowed, pack_fingerprint=pack.fingerprint(), mode=pack.mode)
        if d.get("action") not in P.ACTIONS:
            raise ModelOutputError(f"unknown action {d.get('action')!r}")
        return d

    def _settle_delivery(self, d: dict, text: str, outcome: Outcome, res: TurnResult) -> dict:
        """The decision contradicts itself: it says the analyst receives a dataset and sends the request to the lookup path, which has no specification, output contract or revision. It is sent back
        once, on the same context, if the turn can still pay for the correction and the statement after it. A verified template that matches the analyst's own words is offered instead of asking
        again. A second lookup is carried out and labelled as what it is (see `_submit`): it is never passed off as the specified dataset."""
        g = self._reuse_verified(text, res)
        if g is not None:
            return {**d, "reuse": g}
        self._reuse_miss = text
        if self._delivery_corrected or self.gateway.calls_this_turn + 2 > self.gateway.max_calls_per_turn:       # the corrected decision and one statement
            self._event("delivery_conflict", outcome="already_corrected" if self._delivery_corrected else "no_budget")
            return d
        self._delivery_corrected = True
        d2 = self._decide(text, outcome, P.DELIVERY_CONFLICT)
        self._event("delivery_conflict", outcome=d2["action"])
        return d2

    def _act(self, d: dict, outcome: Outcome, text: str, res: TurnResult) -> None:
        a = d["action"]
        if a in ("reply", "ask"):
            self._say(res, d.get("message") or "", "question" if a == "ask" else "")
            if a == "ask":
                res.stop_reason = "clarification"
        elif a == "recommend":
            self._recommend(d, res)
        elif a == "specify":
            self._specify(d, res)
        elif a == "extract":
            self._extract(res)
        elif a == "lookup":
            self._lookup(d.get("lookup_question") or text, res, analyst_text=text, reuse=d.get("reuse"))
        elif a == "guide":
            self.guide(res)
        elif a == "profile":
            self._profile(d.get("profile") or {}, d.get("message") or "", outcome, res)

    # ------------------------------------------------------------------ recommendations
    def _recommend(self, d: dict, res: TurnResult) -> None:
        scope = self.service.scope.columns
        opts, lines = [], []
        for ap in d.get("approaches") or []:
            tabs = [t for t in dict.fromkeys(ap.get("tables") or []) if t in scope]
            unknown = [t for t in (ap.get("tables") or []) if t not in scope]
            conn = self.service.graph.connect(tabs) if len(tabs) > 1 else {"paths": [], "bridge_tables": [], "unconnected": []}
            ok = not conn["unconnected"] and bool(tabs)
            status = "feasible with the tables found" if ok else "not established: " + ("no table it names exists in your catalogue" if not tabs else "no declared key path connects " + ", ".join(conn["unconnected"]))
            opts.append({"name": ap.get("name", ""), "rationale": ap.get("rationale", ""), "features": ap.get("features") or [], "tables": tabs, "bridge_tables": conn["bridge_tables"],
                         "dropped_unknown_tables": unknown, "status": status})
            lines.append(f"**{len(opts)}. {ap.get('name', '')}**: {ap.get('rationale', '')}\n   Candidate features: {', '.join(ap.get('features') or []) or 'to be decided'}\n   "
                         f"Tables: {', '.join(tabs) or 'none confirmed'}" + (f" (+ connecting: {', '.join(conn['bridge_tables'])})" if conn["bridge_tables"] else "") + f"\n   Data check: {status}"
                         + (f"\n   Not in your catalogue, left out: {', '.join(unknown)}" if unknown else ""))
        self.ws.options = opts
        self.ws.put("recommendations", opts)
        self._say(res, (d.get("message") or "Here are approaches the data can support.") + "\n\n" + ("\n\n".join(lines) if lines else "I could not ground any approach in the catalogue; tell me more about the objective."), "proposal")

    # ------------------------------------------------------------------ specification
    def _specify(self, d: dict, res: TurnResult) -> None:
        spec = d.get("spec")
        if not isinstance(spec, dict):
            self._say(res, "I could not write a specification from that. " + (d.get("message") or ""), "limitation")
            return
        feas = SP.assess(spec, self.service.scope, self.service.graph, self.meta)
        spec = {**spec, "tables": list(dict.fromkeys([*feas.tables, *feas.bridge_tables]))}
        hit = self.ws.set_plan(spec, d.get("message") or "specification written")
        self.feas = feas
        self.ws.put("feasibility", feas.as_dict())                       # what the catalogue and the graph establish about this version of the specification (stale when it changes)
        res.feasibility = feas.as_dict()
        marks = {"feasible": "feasible", "conditional": "feasible with conditions", "unsupported": "not supported by the data as it stands"}
        s = (f"**Specification v{self.ws.version}: {spec.get('title', '')}**\nPopulation: {spec.get('population', '')}\nOne row per: {spec.get('grain', '')} (key: {', '.join(spec.get('grain_key') or []) or 'not stated'})\n"
             f"Target: {(spec.get('target') or {}).get('description') or 'none'}" + (f" ← {spec['target']['source']}" if (spec.get('target') or {}).get('source') else "") + "\nFeatures:\n"
             + "\n".join(f"  - {f.get('name')}: {f.get('definition')} ← {', '.join(f.get('sources') or [])}" for f in spec.get("features") or [])
             + (f"\nFilters: {'; '.join(spec['filters'])}" if spec.get("filters") else "") + (f"\nTime: {'; '.join(spec['time_constraints'])}" if spec.get("time_constraints") else "")
             + f"\n\nData feasibility (computed from the catalogue, not by the model): **{marks[feas.status]}**")
        if feas.reasons:
            s += "\n  - " + "\n  - ".join(feas.reasons)
        if feas.paths:
            s += "\nJoin paths from declared foreign keys:\n" + "\n".join("  - " + " → ".join(p["tables"]) for p in feas.paths)
        if hit:
            s += f"\n\nThis replaces the earlier specification; I set aside what was built on it: {', '.join(hit)}."
        proceed = bool(d.get("proceed")) and feas.status in ("feasible", "conditional")
        if feas.status != "unsupported":
            s += ("\n\nYou asked for the dataset, and the request is fully specified, so I go on to write the statement for your approval." if proceed
                  else "\n\nSay *extract* to build the dataset, or tell me what to change.")
        else:
            s += "\n\nI will not build this: it needs data that is not available to you. Tell me how to change it, or which other source to use."
        self._say(res, s, "proposal")
        if proceed:
            self._extract(res)

    # ------------------------------------------------------------------ SQL generation
    def _generate(self, question: str, spec: dict | None, tables_needed: list[str], res: TurnResult) -> dict | None:
        """The model writes the SQL from a retrieved pack that contains the tables the specification needs and the keys between them; one repair for static defects."""
        qtext = question if not spec else f"{question}. " + "; ".join(f"{f.get('name')}: {f.get('definition')}" for f in spec.get("features") or [])
        self._op("schema retrieval for the statement")
        out = self.retriever.gather(qtext, must_include=tuple(tables_needed))
        res.retrieval.append(out.as_dict())
        pack = out.pack
        absent = [t for t in tables_needed if t not in pack.tables]
        if absent:
            self._say(res, f"The context budget could not hold every table this needs ({', '.join(absent)}), so I will not guess a statement. Narrow the specification (fewer features or tables) and ask again.", "limitation")
            res.stop_reason = "context_budget"
            return None
        contract = CT.from_spec(spec)
        payload = {"as_of_date": self.as_of, "specification": spec}
        if contract is not None:
            payload["output_contract"] = contract.as_payload()                                                          # derived by code from the agreed specification
        user = self._clean(json.dumps(payload, separators=(",", ":")))                                               # application-assembled: scope-checked by the gateway
        ask = f"REQUEST: {question}"                                                                                  # the analyst's own words: exempt
        refs = self._turn_refs
        patterns = [h for h in (refs.hits if refs else []) if h.entry["kind"] == "pattern"]
        sql_refs = ("\n\nREFERENCE COMPUTATION PATTERNS (shapes of correct statements; use the real identifiers from the CONTEXT only)\n" + "\n".join(
            f"- {h.entry['title']}: {h.entry['body'].get('skeleton', '')} | " + " ".join(h.entry["body"].get("invariants", [])[:3]) for h in patterns[:2])) if patterns else ""
        allowed = self._allowed(pack) | self._conversation_tables()
        d = self.gateway.call("sql", P.SQL_SYSTEM, f"CONTEXT\n{pack.text}{sql_refs}", user, P.SQL_SCHEMA, allowed, pack_fingerprint=pack.fingerprint(), mode=pack.mode, free_text=ask)
        sql = CT.in_key_order((d.get("sql") or "").strip().rstrip(";"), spec)
        findings = self._static(sql, spec)
        repaired = False
        if SC.defects(findings):
            extra = [t for f in SC.defects(findings) for t in re.findall(r"[a-z_]+\.[a-z_]+", f.detail) if t in self.service.scope.columns and t not in pack.tables]
            if extra and self._retrievals < self.max_retrievals:
                self._op("schema retrieval for the repair")
                pack = self.retriever.gather(qtext, must_include=tuple(dict.fromkeys([*tables_needed, *extra]))).pack
                allowed = self._allowed(pack) | self._conversation_tables()
            problems = "; ".join(f"{f.code}: {f.detail}" for f in SC.defects(findings))
            d2 = self.gateway.call("sql_repair", P.SQL_SYSTEM, f"CONTEXT\n{pack.text}", user, P.SQL_SCHEMA, allowed, pack_fingerprint=pack.fingerprint(), mode=pack.mode,
                                   free_text=ask + "\n" + self._clean(f"Your previous statement:\n{sql}\nIt has these problems: {problems}. Return a corrected statement."))
            sql, repaired = CT.in_key_order((d2.get("sql") or "").strip().rstrip(";"), spec), True
            findings = self._static(sql, spec)
        left = SC.defects(findings)
        if left and not self.allow_unverified:
            self._say(res, "I could not produce a statement that passes the schema and relationship checks, so I am not offering it for approval. Problems: " + "; ".join(f"{f.code}: {f.detail}" for f in left)
                      + f"\n\nThe last statement was:\n```sql\n{sql}\n```", "limitation")
            res.stop_reason = "checks_failed"
            return None
        return {"sql": sql, "findings": findings, "repaired": repaired, "notes": d.get("notes", ""), "pack": pack}

    def _static(self, sql: str, spec: dict | None = None) -> list[SC.Finding]:
        out = SC.check(sql, self.meta, self.service.graph, self.as_of, spec)
        why = None if SC.defects(out) else self.engine.validate_sql(sql)
        if why:
            out.append(SC.Finding("gateway", "defect", why))
        return out

    def _submit(self, kind: str, question: str, spec: dict | None, g: dict, res: TurnResult) -> None:
        sd = SP.digest(spec) if spec else SP.digest({"lookup": question})
        run = self.session.submit(question, g["sql"], context=f"{kind}:{sd}", arm="consultation", path="governed-llm", origin=AUTH.MODEL_SQL, review=False)
        if run.state != "awaiting_approval":
            self._say(res, f"The statement was rejected by the gateway before approval: {run.error or run.reason}", "limitation")
            res.stop_reason = "rejected"
            return
        self.pending[run.run_id] = {"kind": kind, "question": question, "spec": spec, "spec_digest": sd, "findings": g["findings"], "version": self.ws.version, "sql": g["sql"], "pack": g["pack"].fingerprint()}
        if g.get("notes"):
            self.ws.put("assumptions", {"statement": run.run_id, "notes": g["notes"], "origin": "reuse" if g.get("reuse") else "model" if kind != "profile" else "application"})
        if kind == "dataset":
            self.ws.put("sql", {"run_id": run.run_id, "sql": g["sql"]})
        res.run_id = run.run_id
        adv = [f for f in g["findings"] if f.severity == "advisory"]
        purpose = {"dataset": f"for specification v{self.ws.version}", "lookup": "to answer your question (a one-off result, not a specified dataset: no output columns or row key were agreed)"}
        msg = (f"Here is the statement I propose {purpose.get(kind, 'for this data check')}" + (" (after one repair)" if g["repaired"] else "") + f":\n```sql\n{g['sql']}\n```\n"
               + (f"Assumptions: {g['notes']}\n" if g["notes"] else "") + ("Advisories: " + "; ".join(f.detail for f in adv) + "\n" if adv else "")
               + "It passed the static schema and relationship checks and the gateway's dry run. It has **not** run. Approving runs exactly this statement, read-only, once.")
        self._say(res, msg, "proposal")

    def _extract(self, res: TurnResult) -> None:
        if not self.ws.plan:
            self._say(res, "There is no specification to build yet. Describe the dataset you need (or ask for recommendations first) and I will write one for you to confirm.", "limitation")
            return
        feas = SP.assess(self.ws.plan, self.service.scope, self.service.graph, self.meta)
        self.feas, res.feasibility = feas, feas.as_dict()
        if feas.status == "unsupported":
            self._say(res, "I will not build this specification: " + "; ".join(feas.reasons), "limitation")
            res.stop_reason = "unsupported"
            return
        self.ws.plan_confirmed = True
        self.ws.decide("user", "asked for the dataset to be built")
        hit = self.experience.lookup(self, self.ws.plan) if self.experience else None
        if hit:
            g = hit
            res.retrieval.append({"stop_reason": "experience_reuse", "tables": g["pack"].tables})
        else:
            g = self._generate(self.ws.plan.get("objective") or self.ws.objective, self.ws.plan, list(dict.fromkeys([*feas.tables, *feas.bridge_tables])), res)
        if g:
            self._submit("dataset", self.ws.objective, self.ws.plan, g, res)

    def _lookup(self, question: str, res: TurnResult, analyst_text: str = "", reuse: dict | None = None) -> None:
        # Executable reuse is matched against what the ANALYST wrote, never against the model's rewording of it (found live: a model restates the question, and a restatement is the model's
        # interpretation, not the verified wording). The model's `lookup_question` is only used when it has to write the statement.
        words = analyst_text or question
        g = reuse or (self._reuse_verified(words, res) if words != self._reuse_miss else None)
        if g is None:
            g = self._generate(question, None, [], res)
        if g:
            self._submit("lookup", question, None, g, res)

    def _reuse_verified(self, question: str, res: TurnResult) -> dict | None:
        """L1/L2: an independently verified template whose wording matches this question as a whole. The statement becomes a CANDIDATE only: it is re-checked against the current catalogue,
        dry-run, offered for a NEW approval, executed under the current grant and verified again. Returns None (a recorded miss) when anything differs."""
        kn = self.knowledge
        if kn is None or not kn.config.executable:
            res.knowledge["reuse"] = {"enabled": False}
            return None
        self._op("executable reuse match")
        dec = kn.executable(question, self)
        res.knowledge["reuse"] = dec.as_dict() | {"enabled": True}
        if dec is None or not dec.hit:
            self._event("reuse_miss", reasons=(dec.reasons[:3] if dec else []))
            return None
        findings = self._static(dec.sql)
        if SC.defects(findings) or any(t not in self.service.scope.columns for t in _sql_tables(dec.sql)):
            self._event("reuse_rejected_on_recheck", entry=dec.entry_id, defects=[f.detail for f in SC.defects(findings)][:3])
            res.knowledge["reuse"]["rejected_on_recheck"] = [f.detail for f in SC.defects(findings)][:3]
            return None
        entry = kn.repo.get(dec.entry_id) or {}
        pack = self.retriever.gather(question, must_include=tuple(entry.get("evidence", {}).get("tables", ()))).pack
        self._event("reuse_hit", entry=dec.entry_id, level=dec.level)
        basis = (f"reused independently verified template {dec.entry_id} ({dec.level}: {'exact wording' if dec.level == 'L1' else 'same wording, typed parameter values differ'}). Its statement was compared with an independent "
                 "reference on four data conditions when it was admitted. Nothing from any earlier run (approval, rows) is reused: this is a candidate for a new approval")
        return {"sql": dec.sql, "findings": findings, "repaired": False, "notes": basis, "pack": pack, "reuse": {"id": dec.entry_id, "level": dec.level, "trust": "independently_verified"}}

    def _profile(self, p: dict, why: str, outcome: Outcome, res: TurnResult) -> None:
        """Governed profiling of one table: row count, date coverage, missing and distinct counts for named columns. The statement is built by the application from the catalogue (never by the
        model), goes through the same static checks and the same approval as any statement, and runs read-only under the principal's grant."""
        scope, table = self.service.scope, (p.get("table") or "").strip()
        if table not in scope.columns:
            self._say(res, "I can only profile a table that exists in your catalogue: " + (f"{table!r} does not." if table else "none was named.") + " Tell me which data you want checked.", "limitation")
            res.stop_reason = "clarification"
            return
        meta = self.meta[table]
        types = {c["name"]: c.get("data_type", "") for c in meta["columns"]}
        cols = [c for c in dict.fromkeys(p.get("columns") or []) if c in scope.columns[table]][:6]
        date_col = p.get("date_column") or ""
        if date_col and (date_col not in scope.columns[table] or not types.get(date_col, "").upper().startswith(("DATE", "TIMESTAMP"))):
            date_col = ""
        parts = ["COUNT(*) AS row_count"]
        if date_col:
            parts += [f'MIN("{date_col}") AS earliest', f'MAX("{date_col}") AS latest', f'COUNT("{date_col}") AS dated_rows']
        for c in cols:
            parts += [f'COUNT(*) - COUNT("{c}") AS "missing__{c}"', f'COUNT(DISTINCT "{c}") AS "distinct__{c}"']
        sch, _, rel = table.partition(".")
        sql = f'SELECT {", ".join(parts)} FROM "{sch}"."{rel}"'
        findings = self._static(sql)
        if SC.defects(findings):
            self._say(res, "I could not build a valid profiling statement: " + "; ".join(f.detail for f in SC.defects(findings)), "limitation")
            res.stop_reason = "checks_failed"
            return
        g = {"sql": sql, "findings": findings, "repaired": False, "notes": "a profiling statement built by the application from the catalogue (row count" + (", date coverage" if date_col else "") + ", missing and distinct counts): no model wrote it",
             "pack": outcome.pack}
        self._submit("profile", f"profile {table}", None, g, res)
        if res.run_id and why:
            self._say(res, f"Why I propose this check: {why}", "proposal")

    # ------------------------------------------------------------------ approval, execution, verification
    def approve(self, run_id: str, principal: str | None = None) -> TurnResult:
        res = TurnResult()
        self._ensure_current(res)                        # a changed grant or schema sets everything pending aside before anything runs (the approval digest binds the schema too)
        info = self.pending.get(run_id)
        if info is None:
            self._say(res, "That statement is no longer waiting for approval (the catalogue or the specification changed, or it was already run).", "limitation")
            return res
        if info["kind"] == "dataset" and (info["version"] != self.ws.version or not self.ws.get("sql") or self.ws.get("sql")["run_id"] != run_id):
            self.pending.pop(run_id, None)
            self._say(res, "The specification changed after this statement was written, so the approval no longer applies. Ask me to extract again.", "limitation")
            return res
        try:
            run = self.session.approve(run_id, principal=principal)
        except ApprovalError as e:
            r = self.session.runs.get(run_id)
            if not (r is not None and r.state == "awaiting_approval"):        # keep what the session keeps: someone else's click, or an unreachable database, does not consume the owner's approval
                self.pending.pop(run_id, None)
            self._say(res, f"The approval could not be used ({e.reason}): {e}" + (" The statement is still waiting for its owner's approval." if r is not None and r.state == "awaiting_approval" else ""), "limitation")
            return res
        self.pending.pop(run_id, None)
        if run.state != PUBLISHED:
            self._say(res, f"The statement did not run to a result ({run.state}): {(run.error or {}).get('message', run.reason)}", "limitation")
            return res
        pub = run.publication
        if info["kind"] == "profile":
            return self._profiled(info, run_id, pub, res)
        report = verify_dataset(info["spec"], pub.sql, pub.columns, pub.rows, info["findings"], truncated=pub.truncated, approval=pub.provenance, as_of=self.as_of)
        prov = {**pub.provenance, "specification_digest": info["spec_digest"], "specification_version": info["version"], "context_pack": info["pack"], "as_of_date": self.as_of,
                "model_calls_for_statement": self.gateway.summary(), "catalogue_fingerprint": self.service.catalog_fp, "scope_digest": self.service.scope.digest(), "graph_fingerprint": self.service.graph.fingerprint(),
                **IDENT.build(self.chat, self.knowledge)}
        self.delivered[run_id] = {"columns": pub.columns, "rows": pub.rows, "sql": pub.sql, "spec": info["spec"], "report": report.as_dict(), "provenance": prov, "truncated": pub.truncated}
        if info["kind"] == "dataset":
            self.ws.put("dataset", {"run_id": run_id, "rows": len(pub.rows), "columns": pub.columns})
            self.ws.put("validation", report.as_dict())
            self.ws.deliveries.append({"id": f"D{len(self.ws.deliveries) + 1}", "run_id": run_id, "version": info["version"], "approval": pub.provenance.get("approval_digest"), "rows": len(pub.rows)})
            if self.experience is not None and not self.experience.read_only:        # the OFFLINE curation mechanism (it needs the evaluation authority to exist): the delivery becomes a candidate awaiting verification
                self.experience.consider(self, info, run_id, report)
            else:
                self._event("delivery_not_admitted", run=run_id, why="ordinary users cannot admit institutional experience; only the offline verification authority can")
        else:
            self.ws.put("lookup", {"run_id": run_id, "question": info["question"], "rows": len(pub.rows)})
        sample = "\n".join("  " + " | ".join(str(v) for v in r) for r in pub.rows[:5])
        props = "\n".join(f"  - {p.name}: **{p.status}**" + (f" — {p.detail}" if p.detail else "") for p in report.properties)
        self._say(res, f"The statement ran: {len(pub.rows)} row(s), {len(pub.columns)} column(s)" + (" (truncated by the row limit)" if pub.truncated else "") + f".\n\nColumns: {', '.join(pub.columns)}\nFirst rows:\n{sample}\n\n"
                  f"What has and has not been established:\n{props}\n\nYou can export the dataset with its SQL, specification and provenance.", "finding")
        return res

    def confirm_definition(self, run_id: str) -> TurnResult:
        """The analyst states that the delivered dataset's DEFINITION is what they meant. This records analytical INTENT in the conversation; it admits nothing to institutional experience
        (only the offline verification authority does that) and it says nothing about whether the statement computes the definition correctly."""
        res = TurnResult()
        self._ensure_current(res)
        if run_id not in self.delivered:
            self._say(res, "There is nothing to confirm for that delivery.", "limitation")
            return res
        self.ws.decide("user", f"confirmed the definition of delivery {run_id}")
        self._event("intent_confirmed", run=run_id)
        self._say(res, "Thank you. I recorded that this definition is what you meant. That records your intent only: it does not make the statement reusable by others, and nothing independently verified what it computes.", "finding")
        return res

    def _profiled(self, info: dict, run_id: str, pub, res: TurnResult) -> TurnResult:
        row = dict(zip(pub.columns, pub.rows[0])) if pub.rows else {}
        table = info["question"].replace("profile ", "", 1)
        n = row.get("row_count")
        miss = {k[9:]: v for k, v in row.items() if k.startswith("missing__")}
        dist = {k[10:]: v for k, v in row.items() if k.startswith("distinct__")}
        ev = {"table": table, "rows": n, "earliest": str(row.get("earliest")) if row.get("earliest") is not None else None, "latest": str(row.get("latest")) if row.get("latest") is not None else None,
              "dated_rows": row.get("dated_rows"), "missing": miss, "distinct": dist, "run_id": run_id, "approval": pub.provenance.get("approval_digest")}
        prev = self.ws.get("evidence") or []
        self.ws.put("evidence", [*prev, ev])
        lines = [f"Profile of {table} (read-only, approved, run once): {n} row(s)."]
        if ev["earliest"]:
            lines.append(f"Dates run from {ev['earliest']} to {ev['latest']} ({row.get('dated_rows')} dated rows).")
        if miss:
            lines.append("Missing values: " + ", ".join(f"{k}: {v}" for k, v in miss.items()) + ".")
        lines.append("Established: these counts for this table now. NOT established: that the data suffice for a model (history length per entity, label completeness, population coverage across tables, point-in-time correctness).")
        self._say(res, "\n".join(lines), "finding")
        return res

    def export(self, run_id: str) -> bytes:
        d = self.delivered[run_id]
        return export_zip(d["columns"], d["rows"], d["sql"], d["spec"], d["report"], d["provenance"])

    # ------------------------------------------------------------------ guidance
    def guide(self, res: TurnResult | None = None) -> TurnResult:
        if res is None:                                   # called directly (not from a turn): a fresh call budget and a current catalogue, like every other entry point
            res = TurnResult()
            self.gateway.new_turn()
            self._ensure_current(res)
        art = self.ws.get("dataset")
        if not art:
            self._say(res, "There is no delivered dataset to advise on yet.", "limitation")
            return res
        dv = self.delivered[art["run_id"]]
        profile = {"specification": dv["spec"], "profile": dv["report"]["profile"], "verification": {p["name"]: p["status"] for p in dv["report"]["properties"]}, "truncated": dv["truncated"]}
        ctx = self._clean("DATASET PROFILE\n" + json.dumps(profile, separators=(",", ":"), default=str)[:6000])
        d = self.gateway.call("guidance", P.GUIDE_SYSTEM, ctx, "Advise on modelling with this dataset.", P.GUIDE_SCHEMA, allowed=(dv["spec"] or {}).get("tables", []), mode="profile")
        txt = "\n".join(f"- **{g['topic']}**: {g['text']}" for g in d.get("guidance") or [])
        lim = "\n".join(f"- {x}" for x in d.get("limitations") or [])
        self.ws.put("guidance", d)
        self._say(res, "Modelling guidance (written by the model from the dataset profile; not verified):\n" + txt + (f"\n\nLimits it names:\n{lim}" if lim else "")
                  + "\n\nWhat the checks established is listed with the dataset.", "proposal")
        return res


def _sql_tables(sql: str) -> set:
    from ..experience.service import _tables
    return _tables(sql)
