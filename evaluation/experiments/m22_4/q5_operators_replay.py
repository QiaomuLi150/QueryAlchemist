"""The R5 Q5 replay (eval/m22_3_r5/q5_replay.py) with the product default: plans the reviewed operators cover are computed by them. Only the test helper's
default changes (tests.test_m22.make passes operators=False so that the deterministic suites exercise the model path); the scripted model SQL is then not requested.
usage: PYTHONPATH=<tree> python q5_operators_replay.py <reviewer dir> declared|unchanged"""
import runpy
import sys

import tests.test_m22 as T

_make = T.make


def make(db, tmp_path, **kw):
    kw.setdefault("operators", True)
    return _make(db, tmp_path, **kw)


T.make = make
sys.argv = ["q5_replay.py", *sys.argv[1:]]
runpy.run_path("eval/m22_3_r5/q5_replay.py", run_name="__main__")
