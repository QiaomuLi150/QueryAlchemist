"""Engine arm registry for the recovered architecture: every M21 arm unchanged, plus the retrieval-first arms. Select with QA_ARM_REGISTRY=recovery (and QA_ARM=R1) or pass
`registry=ARMS` to the engine."""
from __future__ import annotations

from ..m21.registry import ARMS as _M21
from .arms import ARMS_NEW

ARMS = {**_M21, **ARMS_NEW}
