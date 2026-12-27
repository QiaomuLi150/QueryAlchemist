"""Importable doubles for the command-line tests: a chat factory that answers every SQL request with a good statement, and a scorer that calls that statement correct."""
from evaluation.supplementary.doubles import SQL_GOOD, Script, sql_answer


def chat_factory():
    s = Script()
    for _ in range(20):
        s.push("sql", sql_answer(SQL_GOOD))
    return s


class Scorer:
    def score(self, case_id, arm, publication):
        return {"correct": publication["sql"].strip() == SQL_GOOD.strip()}
