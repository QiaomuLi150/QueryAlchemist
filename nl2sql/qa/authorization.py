"""The authorization boundary: no analytical read of the source data without an approval that covers it.

Before approval the system may read the catalog (including the stored-value lists it builds when it starts or when access changes),
check SQL statically and ask PostgreSQL to PLAN it (`EXPLAIN`, never `ANALYZE`). Planning does not run the query.

Every query that reads data goes through ONE gate, `Engine._authorized`, and names its operation. It refuses unless the calling thread holds a `Grant`:
  APPROVED      admitted only when it is the approved statement itself, character for character (statement_id: only leading/trailing whitespace and one
                final semicolon are not part of it), and never rewritten;
  VERIFICATION  admitted only when it names one of the verification-read FAMILIES that its grant permits, and the grant carries an analytical scope; the gate
                rewrites it into that scope (the approved population and, per history relation, the confirmed feature conditions; a linking parent only where it
                links an eligible child) before it is sent, and refuses it when that cannot be done. A grant with no scope (EXACT, the default) admits its approved
                statement and nothing else. A read that names no family, or one the grant does not permit, is refused (fail closed).
A grant exists only while an approval that has been consumed is being acted on, and ends with the block. Every admission decision goes to the grant's audit.
In the consultant, scope comes only from a confirmed plan (datasets, reviewed operators); a direct source question is always EXACT (M22.4-R2: no scope is
derived from a direct statement's SQL).
The finite inventory of verification reads and their scope rules: docs/m22_4r1/BOUNDARY.md, as amended by docs/m22_4r2/DECISION.md.
This is mediation inside the application, backed by the database's read-only role and grants; it is not a sandbox against code that opens its own connection.

Evidence-driven verification (the M20 verifier) needs data, so it now runs after approval, on the approved query, under its grant.
If it proposes different SQL, that SQL is not run: it is shown to the user for a new approval.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import sqlglot
from sqlglot import expressions as exp

from ..diag import arms as A
from ..diag import d4 as D
from ..m20 import verify as V

# arms of the form "generate, verify with data, repair": before approval they generate and check statically; the data part is deferred
DEFERRED = {"A9C5X": ("d5", True), "A9C5": ("d5", False), "A9C0X": ("d0", True), "A9C0": ("d0", False)}


class NotAuthorized(Exception):
    """A query that reads source data was attempted without an approval that covers it. Nothing was sent to the database."""


class OutOfScope(NotAuthorized):
    """A verification statement cannot be kept inside the analytical scope its approval covers. Nothing was sent to the database."""


# The operations the execution gateway (Engine._authorized) admits. Every statement that reads source data names one.
APPROVED = "approved"             # the statement the user approved, character for character
VERIFICATION = "verification"     # a check of that result: rewritten at the gateway to the approval's analytical scope; refused when there is none

# What an approval lets verification read besides its own statement (`Grant.scope`):
EXACT = None                      # nothing: the approved statement only (EVERY direct source question in the consultant, since M22.4-R2; the default)
RELATIONS = "relations"           # the granted relations, unrestricted (the M21 QA library's contract: its approval covers the tables the query names)

# The verification-read families: every VERIFICATION read names one, and the grant lists the families it permits. Anything else is refused.
REFERENCE = "reference"           # REQUIRED certification: population membership, row count and grain, feature/grouped references, share preconditions (plan scope)
TIMING = "timing"                 # optional diagnostic: when history rows were recorded, and a re-run without late rows (plan scope)
COVERAGE = "coverage"             # optional diagnostic: exact population size and history coverage (plan scope)
REVIEW = "review"                 # optional: the evidence review of MODEL-written SQL (M20 verifier probes) (plan scope, RELATIONS)
FAMILIES = {REFERENCE: "required", TIMING: "optional", COVERAGE: "optional", REVIEW: "optional"}
PLAN_FAMILIES = frozenset({REFERENCE, TIMING, COVERAGE, REVIEW})
STATEMENT_FAMILIES = frozenset({REVIEW})   # the families of the RELATIONS library contract (name kept from R1; no statement-derived scope exists)

# How the approved statement was produced (bound into the approval digest: `Approval.origin`). Only REVIEWED_OPERATORS earns reviewed-operator certification,
# and only together with statement identity to the compiler's output; SQL equality alone never does.
MODEL_SQL = "model_sql"
REVIEWED_OPERATORS = "reviewed_operators"
USER_EDITED = "user_edited"


def executable(sql: str) -> str:
    """The statement exactly as the gateway sends it: surrounding whitespace and ONE final semicolon removed, nothing else touched (literals, quoted
    identifiers, comments and the line breaks that end them are part of the statement)."""
    s = sql.strip()
    return s[:-1].rstrip() if s.endswith(";") else s


def statement_id(sql: str) -> str:
    """Identity of the exact executable statement. No bind parameters exist at this interface (Engine.execute takes none): every value is a literal inside the
    text, so it is covered character for character."""
    return hashlib.sha256(executable(sql).encode()).hexdigest()


def families_of(scope) -> frozenset:
    """The verification families an approval with this scope permits: none for EXACT, the review for RELATIONS, otherwise what the scope declares (none if it
    declares nothing)."""
    if scope is EXACT:
        return frozenset()
    if scope == RELATIONS:
        return STATEMENT_FAMILIES
    return frozenset(getattr(scope, "families", ()))


@dataclass(frozen=True)
class Grant:
    digest: str                   # the approval it rests on: SQL + schema fingerprint + principal + session (+ plan)
    principal: str
    session_id: str
    schema_fp: str
    relations: frozenset          # the only relations that may be read
    statement: str = ""           # statement_id of the approved SQL: the only statement admitted as APPROVED
    scope: object = field(default=EXACT, compare=False)   # EXACT, RELATIONS, or a callable rewriting a verification statement into the approved analytical scope
    audit: object = field(default=None, compare=False)    # callable(dict) receiving every admission decision
    families: frozenset | None = None                     # the verification-read families admitted; None: what the scope permits (families_of(scope))
    origin: str = MODEL_SQL                               # how the approved statement was produced (Approval.origin, bound into its digest)

    def __post_init__(self):
        if self.families is None:
            object.__setattr__(self, "families", families_of(self.scope))


def relations_of(sql: str, authorized) -> set:
    """The authorized relations a statement names."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001
        return set()
    return {f"{t.db}.{t.name}" for t in tree.find_all(exp.Table)} & set(authorized)


def grant_for(approval, relations, scope=EXACT, audit=None) -> Grant:
    if approval is None or not approval.consumed or approval.invalidated:
        raise NotAuthorized("there is no approved, unrevoked approval to act on")
    return Grant(approval.digest, approval.principal, approval.session_id, approval.schema_fp, frozenset(relations), statement_id(approval.sql), scope, audit,
                 origin=getattr(approval, "origin", MODEL_SQL))


def propose_deferred(name: str, question: str, tables: list, samples: dict, chat, run) -> A.Result:
    """The proposal half of a repair arm. `run` plans SQL and returns no data. Only defects provable from the SQL itself are repaired."""
    generator, v2 = DEFERRED[name]
    allowed = {t["table_id"] for t in tables}
    res = A._gen_sql(name, question, A.render_schema(tables, samples), allowed, chat, run) if generator == "d0" else D.d4(question, tables, samples, chat, run)
    res.arm = name
    if res.status != "answer" or not res.sql:
        return res
    fixed = _repair(question, tables, samples, chat, res.sql, V.Verifier(tables, samples=samples, run_readonly=None, v2=v2), v2)
    if fixed:
        try:
            run(fixed[0])                            # plans only
            res.sql, res.calls = fixed[0], res.calls + 1
        except Exception as e:  # noqa: BLE001
            res.issues.append(f"static repair not usable: {str(e)[:80]}")
    return res


def review_approved(name: str, question: str, sql: str, tables: list, samples: dict, chat, run) -> tuple[str, list[str]] | None:
    """After approval: gather evidence about the approved SQL with `run` (which reads only what the grant covers). Returns
    (revised SQL, confirmed defects) when a repair is warranted, else None. The revised SQL is checked statically and NOT executed."""
    if name not in DEFERRED:
        return None
    v2 = DEFERRED[name][1]
    verifier = V.Verifier(tables, samples=samples, run_readonly=run, v2=v2, max_probes=24 if v2 else 16)
    return _repair(question, tables, samples, chat, sql, verifier, v2)


def _repair(question, tables, samples, chat, sql, verifier, v2) -> tuple[str, list[str]] | None:
    verdict = verifier.verify(sql, "C4")
    instruction = verdict.repair
    if not instruction:
        return None
    messages = [{"role": "system", "content": A._SYS_SQL}, {"role": "user", "content": f"SCHEMA:\n{A.render_schema(tables, samples)}\n\nQUESTION: {question}"},
                {"role": "assistant", "content": json.dumps({"sql": sql})}, {"role": "user", "content": instruction}]
    try:
        new = json.loads(chat(messages, V.REPAIR_SCHEMA))["sql"].strip().rstrip(";")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    allowed = {t["table_id"] for t in tables}
    if not new or " ".join(new.split()).lower() == " ".join(sql.split()).lower() or A.check_sql(new, allowed):
        return None
    static = V.Verifier(tables, samples=samples, run_readonly=None, v2=v2)         # never run the new SQL to judge it
    if not static.revalidate(new, verdict).accepted:
        return None
    return new, [f.msg for f in verdict.confirmed][:3]


def unexecuted(sql: str) -> tuple[list, list]:
    """What a generator receives for a statement that was planned but not run. Distinct statements give distinct values, so two
    competing readings are never judged "the same on the data": the user is asked which was meant."""
    return ["not_executed"], [[hashlib.sha256(" ".join(sql.split()).lower().encode()).hexdigest()[:16]]]
