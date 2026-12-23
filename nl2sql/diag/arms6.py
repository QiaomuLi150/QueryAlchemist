"""Arm registry: D0..D5 unchanged plus the D6 family (nl2sql/diag/d6.py)."""
from .arms4 import *  # noqa: F401,F403
from .arms4 import ARMS as _BASE
from .d6 import d6, d6a, d6b, d6s

ARMS = {**_BASE, "D6": d6, "D6A": d6a, "D6S": d6s, "D6B": d6b}
