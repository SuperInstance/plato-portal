"""An agent with a memory, as a part."""

from __future__ import annotations

from typing import Any

from ..agent import Agent
from ..rig import REQUIRED, Part


class AskAgent(Part):
    """An agent with a memory: ``remember`` puts a fact in, ``question`` gets an answer."""

    optional = ("question", "remember")
    outputs = ("out",)
    settings = {"name": REQUIRED, "memory_dir": None, "model": "default"}
    background = True
    #: So that a fact that came earlier is not remembered again.
    fresh = True

    def start(self) -> None:
        self._agent = Agent(self.name, memory_dir=self.memory_dir, model=self.model)

    def step(self, question: Any = None, remember: Any = None) -> dict[str, str] | None:
        if remember is not None:
            self._agent.remember(str(remember))
        if question is None:
            return None
        return {"out": self._agent.ask(str(question))}
