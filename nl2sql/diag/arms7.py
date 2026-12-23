"""Arm registry: D0..D6 family unchanged plus the baselines D7 (agent) and D1F (flat retrieval, no graph expansion)."""
from .arms6 import *  # noqa: F401,F403
from .arms6 import ARMS as _BASE
from .d7 import d1f, d7

ARMS = {**_BASE, "D7": d7, "D1F": d1f}
