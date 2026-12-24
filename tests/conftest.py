"""No test may reach a real service because of what is set on this machine."""

import os

import pytest


@pytest.fixture(autouse=True)
def no_model_from_outside(monkeypatch):
    for name in list(os.environ):
        if (
            name.startswith("SUPERINSTANCE_")
            or name.endswith("_API_KEY")
            or name == "DEEPINFRA_KEY"
        ):
            monkeypatch.delenv(name)
