"""Consumer-lending PostgreSQL for the consultant: the Home Credit CSVs (seeded applicant sample) or a fully synthetic stand-in with the same schema.

Layout: schema `hc` (7 granted tables) plus `hc_restricted.applicant_identity` (synthetic, NEVER granted). The reader role gets SELECT on `hc` only
and defaults to read-only transactions. The server data directory is persistent: loading happens once per directory.

    python -m nl2sql.consultant.data --pgdata DIR (--csv-dir DIR | --synthetic) [--applicants 20000] [--unlabeled 2000]
"""
from __future__ import annotations

import argparse
import io
import json
import random
from pathlib import Path

import psycopg
from psycopg.conninfo import make_conninfo

from . import views

HERE = Path(__file__).resolve().parent
SEMANTICS = HERE / "semantics.json"
DBNAME, READER, SEED = "lending", "qa_reader", 22

_INT = {"sk_id_curr", "sk_id_bureau", "sk_id_prev", "target", "months_balance", "num_instalment_number", "cnt_children"}
_TEXT = {"name_contract_type", "code_gender", "flag_own_car", "flag_own_realty", "name_income_type", "name_education_type", "name_family_status",
         "name_housing_type", "occupation_type", "organization_type", "credit_active", "credit_currency", "credit_type", "status",
         "name_cash_loan_purpose", "name_contract_status", "code_reject_reason", "name_client_type"}


def semantics() -> dict:
    return json.loads(SEMANTICS.read_text())


def column_type(name: str) -> str:
    if name in _TEXT:
        return "text"
    return "integer" if name in _INT else "double precision"


_CSV = {"hc.application": ("application_train.csv", "application_test.csv"), "hc.bureau": ("bureau.csv",), "hc.bureau_balance": ("bureau_balance.csv",),
        "hc.previous_application": ("previous_application.csv",), "hc.installments_payments": ("installments_payments.csv",),
        "hc.credit_card_balance": ("credit_card_balance.csv",), "hc.pos_cash_balance": ("POS_CASH_balance.csv",)}
_LOAD_ORDER = ["hc.application", "hc.bureau", "hc.bureau_balance", "hc.previous_application", "hc.installments_payments",
               "hc.credit_card_balance", "hc.pos_cash_balance"]


def _frames_from_csv(csv_dir: Path, applicants: int, unlabeled: int):
    """Yield (table, DataFrame chunk) for a seeded sample of applicants and every row belonging to them."""
    import pandas as pd
    sem = semantics()["tables"]
    rng = random.Random(SEED)
    ids: set[int] = set()
    parts = []
    for fname, n in zip(_CSV["hc.application"], (applicants, unlabeled)):
        df = pd.read_csv(csv_dir / fname)
        df.columns = [c.lower() for c in df.columns]
        if "target" not in df.columns:
            df["target"] = None
        keep = set(rng.sample(sorted(df["sk_id_curr"].tolist()), min(n, len(df))))
        ids |= keep
        parts.append(df[df["sk_id_curr"].isin(keep)][list(sem["hc.application"]["columns"])])
    yield "hc.application", pd.concat(parts, ignore_index=True)
    bureau_ids: set[int] = set()
    for table in _LOAD_ORDER[1:]:
        cols = list(sem[table]["columns"])
        for chunk in pd.read_csv(csv_dir / _CSV[table][0], chunksize=500_000):
            chunk.columns = [c.lower() for c in chunk.columns]
            key, wanted = ("sk_id_bureau", bureau_ids) if table == "hc.bureau_balance" else ("sk_id_curr", ids)
            chunk = chunk[chunk[key].isin(wanted)]
            if table == "hc.bureau":
                bureau_ids |= set(chunk["sk_id_bureau"].tolist())
            if len(chunk):
                yield table, chunk[cols]


def _frames_synthetic(applicants: int, unlabeled: int):
    """Same schema, invented values. Outcome depends weakly on external score, utilization-like and lateness signals so analyses are not pure noise."""
    import pandas as pd
    r = random.Random(SEED)
    pick = r.choice
    apps, bureau, bbal, prev, inst, card, pos = [], [], [], [], [], [], []
    bid, pid = 5_000_000, 1_000_000
    for i in range(applicants + unlabeled):
        a = 100_000 + i
        ext2, late_p = r.random(), r.betavariate(1, 12)
        income = round(r.lognormvariate(11.9, 0.45), -2)
        credit = round(income * r.uniform(1.0, 7.0), -2)
        employed = 365243 if r.random() < 0.17 else -r.randint(30, 9000)
        risk = min(0.6, max(0.01, 0.17 - 0.2 * ext2 + 0.45 * late_p + (0.02 if employed > -700 else 0)))
        apps.append(dict(sk_id_curr=a, target=(int(r.random() < risk) if i < applicants else None),
                         name_contract_type=pick(["Cash loans"] * 9 + ["Revolving loans"]), code_gender=pick(["F", "F", "M"]),
                         flag_own_car=pick(["Y", "N", "N"]), flag_own_realty=pick(["Y", "Y", "N"]), cnt_children=pick([0, 0, 0, 1, 2]),
                         amt_income_total=income, amt_credit=credit, amt_annuity=round(credit / r.uniform(10, 30)), amt_goods_price=round(credit * 0.9, -2),
                         name_income_type="Pensioner" if employed == 365243 else pick(["Working", "Working", "Commercial associate", "State servant"]),
                         name_education_type=pick(["Secondary / secondary special", "Secondary / secondary special", "Higher education", "Incomplete higher"]),
                         name_family_status=pick(["Married", "Married", "Single / not married", "Civil marriage", "Widow"]),
                         name_housing_type=pick(["House / apartment"] * 7 + ["With parents", "Rented apartment"]),
                         region_population_relative=round(r.uniform(0.001, 0.07), 6), days_birth=-r.randint(7700, 25000), days_employed=employed,
                         days_registration=-r.randint(0, 15000), own_car_age=r.randint(0, 30) if r.random() < 0.33 else None,
                         occupation_type=None if r.random() < 0.31 else pick(["Laborers", "Sales staff", "Core staff", "Managers", "Drivers"]),
                         cnt_fam_members=pick([1, 2, 2, 3, 4]), region_rating_client=pick([1, 2, 2, 2, 3]),
                         organization_type=pick(["Business Entity Type 3", "Self-employed", "Medicine", "Government", "School"]),
                         ext_source_1=None if r.random() < 0.55 else round(r.random(), 6), ext_source_2=round(ext2, 6),
                         ext_source_3=None if r.random() < 0.2 else round(r.random(), 6), def_30_cnt_social_circle=pick([0] * 9 + [1]),
                         days_last_phone_change=-r.randint(0, 3000), amt_req_credit_bureau_year=None if r.random() < 0.13 else r.randint(0, 6)))
        for _ in range(pick([0, 1, 2, 3, 5, 7])):
            bid += 1
            amt = round(r.lognormvariate(11.8, 1.0), -2)
            active = pick(["Active", "Closed", "Closed"])
            bureau.append(dict(sk_id_curr=a, sk_id_bureau=bid, credit_active=active, credit_currency="currency 1", days_credit=-r.randint(10, 2900),
                               credit_day_overdue=r.randint(1, 90) if r.random() < late_p * 0.2 else 0, days_credit_enddate=r.randint(-2000, 1500),
                               days_enddate_fact=-r.randint(1, 2000) if active == "Closed" else None, amt_credit_max_overdue=0.0, cnt_credit_prolong=0,
                               amt_credit_sum=amt, amt_credit_sum_debt=round(amt * r.random()) if active == "Active" else 0.0, amt_credit_sum_limit=0.0,
                               amt_credit_sum_overdue=0.0, credit_type=pick(["Consumer credit", "Consumer credit", "Credit card", "Car loan"]),
                               days_credit_update=-r.randint(1, 900), amt_annuity=None))
            for m in range(pick([0, 3, 6, 12])):
                bbal.append(dict(sk_id_bureau=bid, months_balance=-m, status="1" if r.random() < late_p * 0.5 else pick(["0", "C", "X"])))
        for _ in range(pick([0, 1, 1, 2, 3])):
            pid += 1
            ask = round(r.lognormvariate(11.2, 0.9), -2)
            status = pick(["Approved"] * 6 + ["Refused", "Refused", "Canceled"])
            prev.append(dict(sk_id_prev=pid, sk_id_curr=a, name_contract_type=pick(["Cash loans", "Consumer loans", "Revolving loans"]),
                             amt_annuity=round(ask / 15), amt_application=ask, amt_credit=ask if status == "Approved" else 0.0, amt_down_payment=None,
                             name_cash_loan_purpose="XAP", name_contract_status=status, days_decision=-r.randint(5, 2900),
                             code_reject_reason="XAP" if status == "Approved" else "HC", name_client_type=pick(["Repeater", "New"]), cnt_payment=pick([6, 12, 24])))
            if status != "Approved":
                continue
            for n in range(1, pick([4, 6, 12]) + 1):
                due = -30 * n - 5
                late = r.random() < late_p
                inst.append(dict(sk_id_prev=pid, sk_id_curr=a, num_instalment_version=1.0, num_instalment_number=n, days_instalment=float(due),
                                 days_entry_payment=float(due + (r.randint(1, 40) if late else -r.randint(0, 20))), amt_instalment=round(ask / 12),
                                 amt_payment=round(ask / 12 * (r.uniform(0.2, 0.9) if late and r.random() < 0.4 else 1.0))))
                pos.append(dict(sk_id_prev=pid, sk_id_curr=a, months_balance=-n, cnt_instalment=12.0, cnt_instalment_future=float(max(0, 12 - n)),
                                name_contract_status="Active", sk_dpd=float(r.randint(1, 30) if late else 0), sk_dpd_def=0.0))
        if r.random() < 0.28:
            pid += 1
            limit = float(pick([45000, 90000, 180000, 270000]))
            use = min(1.1, max(0.0, r.betavariate(2, 3) + late_p))
            for m in range(1, pick([6, 12, 24]) + 1):
                bal = round(limit * min(1.2, max(0.0, use + r.uniform(-0.15, 0.15))), 2)
                card.append(dict(sk_id_prev=pid, sk_id_curr=a, months_balance=-m, amt_balance=bal, amt_credit_limit_actual=limit,
                                 amt_drawings_current=round(bal * r.random() * 0.3, 2), amt_drawings_atm_current=0.0,
                                 amt_inst_min_regularity=round(bal * 0.05, 2), amt_payment_total_current=round(bal * r.uniform(0.02, 0.4), 2),
                                 cnt_drawings_current=float(r.randint(0, 8)), name_contract_status="Active",
                                 sk_dpd=float(r.randint(1, 30) if r.random() < late_p * 0.3 else 0), sk_dpd_def=0.0))
    sem = semantics()["tables"]
    for table, rows in zip(_LOAD_ORDER, (apps, bureau, bbal, prev, inst, card, pos)):
        yield table, pd.DataFrame(rows, columns=list(sem[table]["columns"]))


def load(admin_dsn: str, frames) -> dict:
    """Create the schema, COPY the frames, add keys/indexes, the restricted table and the grants. Returns row counts."""
    sem = semantics()["tables"]
    counts: dict[str, int] = {t: 0 for t in sem}
    with psycopg.connect(admin_dsn) as c:
        c.execute("DROP SCHEMA IF EXISTS hc CASCADE; DROP SCHEMA IF EXISTS hc_restricted CASCADE")
        c.execute("CREATE SCHEMA hc; CREATE SCHEMA hc_restricted")
        for table, meta in sem.items():
            c.execute(f"CREATE TABLE {table} ({', '.join(f'{n} {column_type(n)}' for n in meta['columns'])})")
        for table, df in frames:
            df = df.copy()
            for col in df.columns:
                if column_type(col) == "integer":
                    df[col] = df[col].astype("Int64")
            buf = io.StringIO()
            df.to_csv(buf, index=False, header=False, na_rep="\\N")
            with c.cursor() as cur, cur.copy(f"COPY {table} ({', '.join(df.columns)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp:
                cp.write(buf.getvalue())
            counts[table] += len(df)
        c.execute("ALTER TABLE hc.application ADD PRIMARY KEY (sk_id_curr)")
        c.execute("ALTER TABLE hc.bureau ADD PRIMARY KEY (sk_id_bureau)")
        c.execute("ALTER TABLE hc.previous_application ADD PRIMARY KEY (sk_id_prev)")
        for table in ("hc.bureau", "hc.previous_application", "hc.installments_payments", "hc.credit_card_balance", "hc.pos_cash_balance"):
            c.execute(f"ALTER TABLE {table} ADD FOREIGN KEY (sk_id_curr) REFERENCES hc.application (sk_id_curr)")
            c.execute(f"CREATE INDEX ON {table} (sk_id_curr)")
        c.execute("ALTER TABLE hc.bureau_balance ADD FOREIGN KEY (sk_id_bureau) REFERENCES hc.bureau (sk_id_bureau)")
        c.execute("CREATE INDEX ON hc.bureau_balance (sk_id_bureau)")
        c.execute("CREATE TABLE hc_restricted.applicant_identity (sk_id_curr integer PRIMARY KEY, full_name text, national_id text, phone text)")
        c.execute("INSERT INTO hc_restricted.applicant_identity SELECT sk_id_curr, 'Synthetic Person ' || sk_id_curr, 'XX-' || lpad(sk_id_curr::text, 9, '0'), "
                  "'555-' || lpad((sk_id_curr % 10000)::text, 4, '0') FROM hc.application")
        c.execute(f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{READER}') THEN CREATE ROLE {READER} LOGIN; END IF; END $$")
        c.execute(f"ALTER ROLE {READER} SET default_transaction_read_only = on")
        c.execute(f"GRANT USAGE ON SCHEMA hc TO {READER}")
        c.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA hc TO {READER}")
        c.commit()
    with psycopg.connect(admin_dsn, autocommit=True) as c:
        c.execute("ANALYZE")
    return counts


class LendingDB:
    """Embedded PostgreSQL over a persistent directory. `start()` loads only when the directory holds no loaded database."""

    def __init__(self, pgdata: str | Path, csv_dir: str | Path | None = None, applicants: int = 20000, unlabeled: int = 2000):
        self.pgdata = Path(pgdata)
        self.csv_dir = Path(csv_dir) if csv_dir else None
        self.applicants, self.unlabeled = applicants, unlabeled
        self._server = None
        self.admin_dsn = self.reader_dsn = ""
        self.source = ""

    def start(self) -> "LendingDB":
        import pgserver
        self.pgdata.mkdir(parents=True, exist_ok=True)
        self._server = pgserver.get_server(str(self.pgdata), cleanup_mode="stop")
        base = self._server.get_uri()
        with psycopg.connect(base, autocommit=True) as c:
            if not c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (DBNAME,)).fetchone():
                c.execute(f"CREATE DATABASE {DBNAME}")
        self.admin_dsn = make_conninfo(base, dbname=DBNAME)
        with psycopg.connect(self.admin_dsn) as c:
            loaded = c.execute("SELECT to_regclass('public.load_info') IS NOT NULL").fetchone()[0]
            if loaded:
                self.source = c.execute("SELECT source FROM public.load_info").fetchone()[0]
        if not loaded:
            self.source = "home_credit_sample" if self.csv_dir else "synthetic"
            frames = (_frames_from_csv(self.csv_dir, self.applicants, self.unlabeled) if self.csv_dir
                      else _frames_synthetic(self.applicants, self.unlabeled))
            counts = load(self.admin_dsn, frames)
            with psycopg.connect(self.admin_dsn) as c:
                c.execute("CREATE TABLE public.load_info (source text, counts text)")
                c.execute("INSERT INTO public.load_info VALUES (%s, %s)", (self.source, json.dumps(counts)))
                c.execute("REVOKE ALL ON public.load_info FROM PUBLIC")
        if views.outdated(self.admin_dsn):                       # also for a database loaded before the views existed
            views.create(self.admin_dsn, READER)
        self.reader_dsn = make_conninfo(base, dbname=DBNAME, user=READER)
        return self

    def close(self):
        if self._server is not None:
            try:
                self._server.cleanup()
            except Exception:  # noqa: BLE001
                pass
            self._server = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pgdata", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--csv-dir")
    g.add_argument("--synthetic", action="store_true")
    ap.add_argument("--applicants", type=int, default=20000)
    ap.add_argument("--unlabeled", type=int, default=2000)
    a = ap.parse_args()
    with LendingDB(a.pgdata, a.csv_dir, a.applicants, a.unlabeled) as db, psycopg.connect(db.admin_dsn) as c:
        print(c.execute("SELECT source, counts FROM public.load_info").fetchone())


if __name__ == "__main__":
    main()
