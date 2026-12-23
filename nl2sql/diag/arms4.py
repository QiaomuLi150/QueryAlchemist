"""Arm registry for the D4 comparison: D0..D2 exactly as in arms.py (unchanged, frozen at 42725c1) plus D4 (nl2sql/diag/d4.py)."""
from .arms import *  # noqa: F401,F403
from .arms import ARMS as _BASE
from .d4 import d4

ARMS = {**_BASE, "D4": d4, "D5": d4}        # D5 = the revised D4 function (same entry point)
