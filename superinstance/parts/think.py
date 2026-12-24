"""A language model as a part."""

from __future__ import annotations

from typing import Any

from ..models import find_model
from ..rig import Part, RigError


class AskModel(Part):
    """Puts each value into a prompt, and gives what the model answers.

    ``model`` is ``service/model``, or left out for the one that
    SUPERINSTANCE_MODEL names. See ``superinstance.models``.
    """

    inputs = ("value",)
    outputs = ("out",)
    background = True
    settings = {"prompt": "{value}", "system": "", "model": "default"}

    def setup(self) -> None:
        if "{value}" not in self.prompt:
            raise RigError("the prompt has no {value} in it")

    def start(self) -> None:
        self._model = find_model(self.model)
        if self._model is None:
            raise RigError("no model is set: name one here or in SUPERINSTANCE_MODEL")

    def step(self, value: Any) -> dict[str, str]:
        assert self._model is not None
        messages = [{"role": "system", "content": self.system}] if self.system else []
        # Replaced and not formatted: the value may have braces of its own.
        messages.append({"role": "user", "content": self.prompt.replace("{value}", str(value))})
        return {"out": self._model.chat(messages)}
