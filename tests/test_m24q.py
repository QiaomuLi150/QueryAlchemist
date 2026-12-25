"""M24-Q: the two independently reproduced execution and authorization findings (m24_q_independent/REPORT.md).

P0-A (M24-AUTH-01): application-supplied semantic context must be scoped to the principal before it reaches ANY model request. The wire tests grant a
PostgreSQL role exactly what the scenario says, run the real consultation (planner, requirement checker, governed SQL engine, dataset question, guidance,
source lookup) against a capturing model, and scan every captured request (messages and JSON schema) for relations and columns that PostgreSQL itself says
the role cannot read. What the user typed is never filtered (it is the user's own text); what the application wrote earlier is withheld whole when it names
data the principal can no longer read.

P0-B (M24-EXEC-01): the deferred population refusal of scope.of_plan referred to the cleared exception variable (NameError). It must raise OutOfScope with
its own diagnostic; in both execution lanes the approved statement runs once, every verification read is refused before it reaches PostgreSQL, the
mandatory check stays unestablished and nothing is published. Without the fault the same lanes verify and publish, and every verification statement
PostgreSQL receives is confined to the approved population."""
import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
import sqlglot
from psycopg.conninfo import make_conninfo

from nl2sql.consultant import consultant as C
from nl2sql.consultant import context as CX
from nl2sql.consultant import requirements as R
from nl2sql.consultant import scope as S
from nl2sql.consultant.data import LendingDB, semantics
from nl2sql.consultant.service import Consultation, default_engine
from nl2sql.consultant.workspace import Workspace
from tests.pg_monitor import Monitor
from tests.test_m22 import Script, col, make, need, plan
from tests.test_m22_4r2 import data_reads
from tests.test_m23 import REPLY


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    with LendingDB(tmp_path_factory.mktemp("m24q"), applicants=300, unlabeled=30) as d:
        yield d


# ---------------------------------------------------------------------------------------------------------------- P0-A: the scope test itself
def full_scope():
    return CX.Scope({t: set(cs) for t, cs in CX.documented_columns().items()})


def test_permits_requires_every_named_identifier():
    sc = CX.Scope({"hc.installments_payments": {"sk_id_prev", "sk_id_curr", "amt_payment"}, "hc.application": {"sk_id_curr", "target"}})
    assert CX.permits(sc, "count distinct (sk_id_prev) of hc.installments_payments")
    assert not CX.permits(sc, "prefer hc.instalment")                                     # an unreadable relation
    assert not CX.permits(sc, "hc.installments_payments has one row per payment; prefer hc.instalment")   # one readable relation does not admit the other
    assert not CX.permits(sc, "the past is months_balance <= -1")                         # a documented column readable nowhere
    assert not CX.permits(sc, "MONTHS_BALANCE is relative")                               # case does not hide it
    assert not CX.permits(sc, "see credit_card_balance")                                  # a bare relation name
    assert CX.permits(sc, "population_filter and when_no_rows")                           # words of the plan format
    assert not CX.permits(sc, "some unknown_word here")                                   # strict: cannot be established
    assert CX.permits(sc, "some unknown_word here", strict=False)                         # application text from the conversation: names it gave
    assert not CX.permits(sc, "x", requires=["hc.bureau.sk_id_bureau"])
    assert not CX.permits(sc, "key sk_id_prev", home="hc.previous_application")           # the home table's own column must be readable THERE
    assert CX.permits(sc, "key sk_id_prev", home="hc.installments_payments")
    assert not CX.permits(sc, "plan reads my_col", strict=False, known={"hc.secret.my_col"})   # a column a revoked catalog held


def test_the_full_grant_changes_nothing():
    """Under the full grant (the evaluation fixture's) every item is permitted, so every rendering is the frozen candidate's byte for byte."""
    sc, sem, k = full_scope(), semantics(), CX.concepts()
    assert all(CX.permits(sc, n) for n in sem["global_notes"])
    for t, m in {**sem["tables"], **sem["views"]}.items():
        texts = [m.get("title", ""), m.get("grain", ""), *m.get("columns", {}).values(), *m.get("notes", []), *m.get("joins", []), (m.get("time") or {}).get("note", "")]
        assert all(CX.permits(sc, x, t) for x in texts), t
    assert all(CX.level_permitted(lv, sc) for lv in k["levels"]) and all(CX.example_permitted(x, sc) for x in k["contrasts"])
    assert all(CX.permits(sc, r) for r in k["rules"])
    assert C.system_prompt(sc) == C.SYSTEM and CX.scoped(R.SYSTEM, R.SYSTEM_EXAMPLES, sc) == R.SYSTEM
    assert "one payment record (an instalment can have several); prefer hc.instalment;" in CX.render(sc)       # the M24 wording, unchanged


def test_static_metadata_names_only_documented_identifiers():
    """The strict test is only as good as the vocabulary: every snake_case word of the static metadata and prompts must be a documented identifier or a
    plan-format word, so nothing is admitted because the scan did not recognise it."""
    rels, short, cols = CX.documented()
    sem, k = semantics(), CX.concepts()
    texts = [*sem["global_notes"], *k["rules"], C.SYSTEM, R.SYSTEM, *(f"{x['request']} {x['not']}" for x in k["contrasts"]),
             *(f"{lv['one_row']} {lv['reach']}" for lv in k["levels"])]
    for m in {**sem["tables"], **sem["views"]}.values():
        texts += [m.get("title", ""), m.get("grain", ""), *m.get("columns", {}).values(), *m.get("notes", []), *m.get("joins", [])]
    unknown = {w for x in texts for w in re.findall(r"(?<![a-z0-9_.])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![a-z0-9_])", re.sub(r"\b[a-z_]+\.[a-z_]+(?:\.[a-z_]+)?", " ", x.lower()))}
    assert unknown <= cols | short | CX.format_words(), sorted(unknown - cols - short - CX.format_words())
    named = {m for x in texts for m in re.findall(r"\bhc\.[a-z_]+", x.lower())}
    assert named <= rels, named - rels


def test_each_level_declares_its_structure():
    for lv in CX.concepts()["levels"]:
        req = set(lv["requires"])
        assert {f"{lv['table']}.{k}" for k in lv["key"]} <= req | {lv["table"]}, lv["level"]
        assert lv["table"] == "hc.application" or "hc.application.sk_id_curr" in req, lv["level"]          # it reaches the applicant
    bb = next(lv for lv in CX.concepts()["levels"] if lv["table"] == "hc.bureau_balance")
    assert "hc.bureau.sk_id_bureau" in bb["requires"]                                    # reached through the bureau credit


def test_independent_partial_key_probe():
    """Codex's unit probe: previous_application readable only through amt_application must not render its key."""
    assert "key sk_id_prev" not in CX.render({"hc.previous_application"}, lambda ref: ref.endswith(".amt_application"))
    assert "hc.previous_application" not in CX.render({"hc.previous_application"}, lambda ref: ref.endswith(".amt_application"))


def test_neutral_system_prompts_name_no_data():
    empty = CX.Scope({})
    for text in (C.system_prompt(empty), CX.scoped(R.SYSTEM, R.SYSTEM_EXAMPLES, empty)):
        assert all(CX.permits(empty, s) for s in re.split(r"(?<=[.;:])\s+|\n", text))
        assert "hc." not in text


# ---------------------------------------------------------------------------------------------------------------- P0-A: the wire
class Capture(Script):
    def __init__(self):
        super().__init__()
        self.requests = []

    def __call__(self, messages, schema=None):
        self.requests.append("\n".join(m["content"] for m in messages) + "\n" + json.dumps(schema or {}))
        return super().__call__(messages, schema)


def universe(db) -> dict[str, list[str]]:
    with psycopg.connect(db.admin_dsn) as c:
        rows = c.execute("SELECT n.nspname || '.' || c.relname, a.attname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a "
                         "ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped WHERE c.relkind IN ('r','v','p','m') AND n.nspname IN ('hc','hc_restricted')").fetchall()
    out: dict[str, list[str]] = {}
    for rel, c_ in rows:
        out.setdefault(rel, []).append(c_)
    return out


def readable(dsn, uni) -> dict[str, set]:
    """What PostgreSQL lets the role read: per column, its privilege and that a query of it can be planned (security_invoker views)."""
    out = {}
    with psycopg.connect(dsn, autocommit=True) as c:
        for rel, cols in uni.items():
            if not c.execute("SELECT has_schema_privilege(%s, 'USAGE')", (rel.partition(".")[0],)).fetchone()[0]:
                continue
            ok = set()
            for x in cols:
                if c.execute("SELECT has_column_privilege(%s, %s, 'SELECT')", (rel, x)).fetchone()[0]:
                    try:
                        c.execute(f'EXPLAIN SELECT "{x}" FROM {rel}')
                        ok.add(x)
                    except psycopg.Error:
                        pass
            if ok:
                out[rel] = ok
    return out


def ungranted(text, uni, can) -> set[str]:
    low, names, hits = text.lower(), {c for cs in can.values() for c in cs}, set()
    for rel, cols in uni.items():
        name = rel.partition(".")[2]
        if rel not in can and (re.search(rf"(?<![a-z0-9_]){re.escape(rel)}(?![a-z0-9_])", low)
                               or "_" in name and re.search(rf"(?<![a-z0-9_.]){re.escape(name)}(?![a-z0-9_])", low)):
            hits.add(rel)
        for x in cols:
            if x not in can.get(rel, set()) and (re.search(rf"(?<![a-z0-9_]){re.escape(rel)}\.{re.escape(x)}(?![a-z0-9_])", low)
                                                  or "_" in x and x not in names and re.search(rf"(?<![a-z0-9_.]){re.escape(x)}(?![a-z0-9_])", low)):
                hits.add(f"{rel}.{x}")
    return hits


def role(db, name, *grants) -> str:
    with psycopg.connect(db.admin_dsn, autocommit=True) as a:
        a.execute(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{name}') THEN CREATE ROLE {name} LOGIN; END IF; END $$")
        a.execute(f"GRANT USAGE ON SCHEMA hc TO {name}")
        a.execute(f"REVOKE SELECT ON ALL TABLES IN SCHEMA hc FROM {name}")
        for g in grants:
            a.execute(g.format(role=name))
    return make_conninfo(db.reader_dsn, user=name)


HISTORY = [("hc.installments_payments", "sk_id_prev", "payment records"), ("hc.bureau", "sk_id_bureau", "bureau credits"),
           ("hc.previous_application", "sk_id_prev", "previous applications")]


def consult(c, s, can) -> list[str]:
    """Every model-facing step the grant supports."""
    steps = []
    hist = next((h for h in HISTORY if h[0] in can and {h[1], "sk_id_curr"} <= can[h[0]]), None)
    if "hc.application" in can and hist:
        t, k, words = hist
        p = plan(title="Income and history", approach_type="descriptive", target="", population="all applicants", population_filter="",
                 columns=[col("amt_income_total", "income", "hc.application.amt_income_total"),
                          col("n_history", f"number of {words}, 0 if none", f"{t}.{k}", aggregation="count", when_no_rows="zero")])
        s.actions.append({"action": "plan", "reply": "here", "plan": p})
        s.checks.append([need(f"the number of {words}", ["column:n_history"])])
        c.send(f"One row per applicant with income and the number of {words}.")
        assert c.ws.plan, c.ws.messages[-1]
        s.sql.append(f"SELECT a.sk_id_curr, a.amt_income_total, COALESCE(h.n, 0) AS n_history FROM hc.application a LEFT JOIN "
                     f"(SELECT sk_id_curr, count({k}) AS n FROM {t} GROUP BY sk_id_curr) h ON h.sk_id_curr = a.sk_id_curr")
        c.generate_sql()
        out = c.approve(c.run().run_id)
        assert out["action"] == "published", out
        s.actions.append({"action": "question", "scope": "dataset", "question": "average income"})
        s.dataset_sql.append("SELECT avg(amt_income_total) AS v FROM dataset")
        c.send("What is the average income in my dataset?")
        c.advise()
        steps += ["plan", "requirements", "governed_sql", "approve", "dataset_question", "guidance"]
    if hist:
        t, _, words = hist
        s.actions.append({"action": "question", "scope": "all_data", "question": f"How many {words} are there?"})
        s.sql.append(f"SELECT count(*) FROM {t}")
        c.send(f"How many {words} are there in total?")
        steps.append("source_lookup")
    s.actions.append(REPLY)
    c.send("Describe the data I can use.")
    return steps + ["reply"]


GRANTS = {
    "codex_auth01": ["GRANT SELECT ON hc.installments_payments TO {role}", "GRANT SELECT (amt_application) ON hc.previous_application TO {role}"],
    "no_instalment_view": ["GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}", "REVOKE SELECT ON hc.instalment FROM {role}"],
    "no_bureau": ["GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}", "REVOKE SELECT ON hc.bureau FROM {role}"],
    "no_application": ["GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}", "REVOKE SELECT ON hc.application FROM {role}"],
    "application_installments": ["GRANT SELECT ON hc.application, hc.installments_payments TO {role}"],
    "column_grants": ["GRANT SELECT ON hc.application TO {role}", "GRANT SELECT (sk_id_curr, amt_credit_sum) ON hc.bureau TO {role}",
                      "GRANT SELECT (sk_id_curr, amt_payment) ON hc.installments_payments TO {role}"],
    "full": ["GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}"],
}


@pytest.mark.parametrize("name", list(GRANTS))
def test_no_model_request_names_ungranted_data(db, tmp_path, name):
    uni = universe(db)
    dsn = role(db, f"qa_q_{name}"[:30], *GRANTS[name])
    can = readable(dsn, uni)
    s = Capture()
    c = Consultation(default_engine(dsn, s), state_dir=tmp_path, operators=False)
    steps = consult(c, s, can)
    assert s.requests
    found = [(i, sorted(ungranted(r, uni, can))) for i, r in enumerate(s.requests) if ungranted(r, uni, can)]
    assert not found, (steps, found)
    if name == "codex_auth01":                       # the exact independent witness: the authorized table is described, the denied view is not named
        assert "hc.installments_payments" in s.requests[-1] and "hc.instalment" not in s.requests[-1].replace("hc.instalment_", "")
        assert not any("hc.previous_application" in r for r in s.requests)
    if name in ("no_instalment_view", "full"):
        assert steps[0] == "plan"
    if name == "full":
        assert all("hc.instalment" in r for r in s.requests[:1])          # the full grant still sees everything


def test_revocation_reaches_the_next_request(db, tmp_path):
    """A plan on hc.bureau, then SELECT on hc.bureau is revoked: the next requests (turns, fix, rebuild) name neither the table nor its columns, though the
    plan stays in the workspace (the user sees it) and what the user typed is sent unchanged."""
    uni = universe(db)
    dsn = role(db, "qa_q_revoke", "GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}")
    s = Capture()
    c = Consultation(default_engine(dsn, s), state_dir=tmp_path, operators=False)
    s.actions.append({"action": "plan", "reply": "here", "plan": plan(approach_type="descriptive", target="", population="all applicants", population_filter="")})
    s.checks.append([need("bureau credits", ["column:bureau_credits"])])
    c.send("One row per applicant with income and the number of bureau credits from hc.bureau.")
    assert c.ws.plan and any("hc.bureau" in r for r in s.requests)
    n = len(s.requests)
    role(db, "qa_q_revoke", "GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}", "REVOKE SELECT ON hc.bureau FROM {role}")
    can = readable(dsn, uni)
    s.actions += [REPLY, REPLY]
    c.send("Let's continue.")
    if hasattr(c, "fix"):                                    # the explicit fix exists from M24 B3 on; this file also runs on the B1 and B2 variants
        c.fix()
    c.generate_sql()
    c.send("What can I still analyse?")
    after = s.requests[n:]
    # M24-Q-R1 (was: the plan stayed and was withheld by name): the access change replaced the workspace, so no plan and nothing to withhold remain
    assert after and not c.ws.plan
    # the user's own earlier words are theirs: they may name the table; nothing the application supplies may
    stripped = [r.replace("One row per applicant with income and the number of bureau credits from hc.bureau.", "") for r in after]
    assert not [(i, ungranted(r, uni, can)) for i, r in enumerate(stripped) if ungranted(r, uni, can)]
    assert any("One row per applicant with income and the number of bureau credits from hc.bureau." in r for r in after)


def test_another_principal_and_a_restored_workspace(db, tmp_path):
    """Two principals in one process share no context; a workspace saved under the full grant and restored by a principal without hc.bureau sends none
    of the plan's ungranted identifiers (Discovery is built fresh for the restored session, so no access-change signal exists to rely on)."""
    uni = universe(db)
    a = role(db, "qa_q_a", "GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {role}")
    b = role(db, "qa_q_b", "GRANT SELECT ON hc.application, hc.installments_payments TO {role}")
    can_b = readable(b, uni)
    sa, sb = Capture(), Capture()
    ca = Consultation(default_engine(a, sa), state_dir=tmp_path / "a", operators=False)
    cb = Consultation(default_engine(b, sb), state_dir=tmp_path / "b", operators=False)
    sa.actions.append({"action": "plan", "reply": "here", "plan": plan(approach_type="descriptive", target="", population="all applicants", population_filter="")})
    sa.checks.append([need("bureau credits", ["column:bureau_credits"])])
    ca.send("One row per applicant with income and the number of bureau credits.")
    for c_, s_ in ((cb, sb), (ca, sa), (cb, sb)):
        s_.actions.append(REPLY)
        c_.send("Describe the data I can use.")
    assert any("hc.bureau.sk_id_bureau" in r for r in sa.requests)
    restored = Workspace.restore(next((tmp_path / "a").glob("*.json")))
    sr = Capture()
    cr = Consultation(default_engine(b, sr), workspace=restored, state_dir=tmp_path / "r", operators=False)
    sr.actions.append(REPLY)
    cr.send("Continue where we left off.")
    assert cr.ws is not restored and not cr.ws.plan                                   # M24-Q-R1 (was: the restored plan was kept, only not sent): not opened
    for r in sb.requests + sr.requests:
        assert not ungranted(r, uni, can_b), ungranted(r, uni, can_b)


def test_model_echo_is_not_application_metadata(db, tmp_path):
    """Control: if the MODEL names an ungranted column (possible only without the server's constrained decoding), the repair request repeats its words
    and calls the identifier unknown exactly as for a column that does not exist: the application adds nothing."""
    dsn = role(db, "qa_q_echo", "GRANT SELECT ON hc.application TO {role}")
    texts = []
    for src in ("hc.bureau.sk_id_bureau", "hc.application.no_such_column"):
        bad = plan(approach_type="descriptive", target="", population="all applicants", population_filter="")
        bad["columns"][1]["sources"] = [src]
        s = Capture()
        c = Consultation(default_engine(dsn, s), state_dir=tmp_path / src, operators=False)
        s.actions += [{"action": "plan", "reply": "here", "plan": bad}] * 2 + [REPLY, REPLY]
        c.send("One row per applicant with income and the number of bureau credits.")
        texts.append([r.replace(src, "<ID>") for r in s.requests if "is not valid against the data" in r])
    assert texts[0] and texts[0] == texts[1]


# ---------------------------------------------------------------------------------------------------------------- P0-B
def current_plan(population=""):
    return plan(title="Applicant income", approach_type="descriptive", target="", population="all applicants", population_filter=population,
                columns=[col("income", "current applicant income", "hc.application.amt_income_total", aggregation="none")])


def test_the_deferred_refusal_raises_its_own_diagnostic(db, tmp_path):
    c, _ = make(db, tmp_path, operators=True)
    refuse = S.of_plan(current_plan("'plain' IS NFC NORMALIZED"), c.disc)                # PostgreSQL accepts it; sqlglot does not
    with pytest.raises(S.OutOfScope, match="the approved population cannot be read from the plan") as e:
        refuse("SELECT 1 FROM hc.application")
    assert isinstance(e.value.__cause__, sqlglot.errors.ParseError)
    assert refuse.key.startswith("unreadable|")


VALID = "amt_income_total >= 0"
REASON = "the approved population cannot be read from the plan"


def _parse_fails_at_scope(statement, **kw):
    if statement == "SELECT 1 WHERE " + VALID:
        raise sqlglot.errors.ParseError("injected verification parser failure")
    return _ORIGINAL(statement, **kw)


_ORIGINAL = sqlglot.parse_one


def _approved(db, tmp_path, operators):
    c, s = make(db, tmp_path, operators=operators)
    s.actions.append({"action": "plan", "plan": current_plan(VALID)})
    s.sql.append("SELECT sk_id_curr, amt_income_total AS income FROM hc.application WHERE " + VALID)
    c.send("One row per applicant with their income, restricted to nonnegative income.")
    assert c.generate_sql()["action"] == "extract"
    return c


@pytest.mark.parametrize("operators", [True, False], ids=["reviewed_operators", "governed"])
def test_a_scope_fault_after_approval_withholds_with_its_diagnostic(db, tmp_path, operators):
    c = _approved(db, tmp_path, operators)
    run = c.run()
    monitor = Monitor(db)
    with patch.object(S, "sqlglot", SimpleNamespace(parse_one=_parse_fails_at_scope)):
        out = c.approve(run.run_id)
    reads = [x for x in data_reads(monitor.statements()) if x.startswith(("SELECT ", "DECLARE ", "WITH "))]
    denials = [a for a in c.qa.audit if a.get("operation") == "verification" and a.get("disposition") == "denied"]
    assert out["action"] == "unverified" and not c.ws.deliveries and c.ws.get("dataset") is None
    assert len(reads) == 1 and run.sql.split(" WHERE ")[0] in reads[0]                # the approved statement, once; no verification read reached PostgreSQL
    assert denials and all(d["reason"] == REASON for d in denials), denials            # the scope diagnostic, not a NameError
    assert "population" in c.last_withheld["unestablished"]
    assert not any("free variable" in json.dumps(x) for x in (denials, c.last_withheld))


@pytest.mark.parametrize("operators", [True, False], ids=["reviewed_operators", "governed"])
def test_without_the_fault_required_verification_runs_inside_the_approved_population(db, tmp_path, operators):
    c = _approved(db, tmp_path, operators)
    run = c.run()
    monitor = Monitor(db)
    out = c.approve(run.run_id)
    reads = [x for x in data_reads(monitor.statements()) if x.startswith(("SELECT ", "DECLARE ", "WITH "))]
    assert out["action"] == "published", out
    checks = {x["id"]: x["status"] for x in c.ws.get("validation")["checks"]}
    assert checks["population"] == "pass"
    verification = reads[1:]
    assert verification, reads
    for x in verification:                                                              # every hc relation a verification read names is the scoped population
        tree = sqlglot.parse_one(x, read="postgres")
        assert all(f"{t.db}.{t.name}" == "hc.application" for t in tree.find_all(sqlglot.exp.Table) if t.db), x
        assert "amt_income_total >= 0" in x, x
    assert not [a for a in c.qa.audit if a.get("operation") == "verification" and a.get("disposition") == "denied"]
