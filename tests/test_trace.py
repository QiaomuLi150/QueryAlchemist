"""The component trace lists only components whose code ships in this repository: every entry point it would wrap resolves to a callable."""
import importlib

import pytest

from nl2sql.consultant import trace


@pytest.mark.parametrize("component, module, attr", [(c, m, a) for c, points in trace.COMPONENTS.items() for m, a in points])
def test_every_traced_entry_point_exists(component, module, attr):
    owner = importlib.import_module(module)
    for part in attr.split("."):
        owner = getattr(owner, part, None)
        assert owner is not None, f"{component}: {module}.{attr} is not in this repository"
    assert callable(owner)
