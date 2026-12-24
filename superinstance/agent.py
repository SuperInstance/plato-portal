"""Agent with persistent memory and fleet capabilities."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from .exceptions import ModelError
from .memory import AgentMemory
from .models import Chat, Model, ModelLike, find_model

log = logging.getLogger(__name__)

#: How much memory goes into a prompt. The newest is kept.
MEMORY_IN_PROMPT = 20_000


@dataclass
class AgentConfig:
    """Configuration for an agent."""

    name: str
    #: "service/model", a models.Model, or a function. "default" is whatever
    #: SUPERINSTANCE_MODEL names.
    model: ModelLike = "default"
    #: Sent to the model when set.
    temperature: float | None = None
    max_tokens: int | None = None
    tools: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


class Agent:
    """An agent with persistent memory.

    Memory is stored as markdown files in ~/.superinstance/agents/{name}/

    Example:
        >>> agent = Agent("researcher")
        >>> agent.remember("User prefers Python examples")
        >>> agent.recall("Python")
        'User prefers Python examples'
    """

    def __init__(
        self,
        name: str | AgentConfig | None = None,
        memory_dir: str | Path | None = None,
        config: AgentConfig | None = None,
        model: ModelLike = None,
    ):
        # Accept Agent(config) style: if name is an AgentConfig, treat as config
        if isinstance(name, AgentConfig):
            config = name
            name = config.name
        if config is None:
            if not name:
                raise ValueError("an agent needs a name")
            config = AgentConfig(name=name)
        if model is not None:
            config = replace(config, model=model)
        self.config = config
        #: Why the last ``ask`` could not use a model, if it could not.
        self.model_error: ModelError | None = None
        self.name = config.name
        self.memory = AgentMemory(self.name, base_dir=memory_dir)
        self._spawned: list[Agent] = []
        self._created_at = datetime.now().isoformat()

    def send(self, message: str) -> str:
        """Send a message to the agent (memory-based response)."""
        self.remember(f"Received message: {message}", "inbox")
        return f"Agent {self.name} processed: {message}"

    def remember(self, fact: str, category: str = "general") -> None:
        """Store a fact in long-term memory."""
        self.memory.remember(fact, category)

    def recall(self, query: str | None = None) -> str:
        """Retrieve memories matching a query."""
        return self.memory.recall(query)

    def ask(self, question: str) -> str:
        """Answer from memory, with a model if there is one.

        The model is the agent's own, or the one SUPERINSTANCE_MODEL names;
        see ``superinstance.models``. Without one, or when it does not answer,
        the agent searches its memory for the words of the question. A model
        that fails is logged as a warning and kept in ``model_error``.
        """
        self.model_error = None
        memories = self.memory.recall()
        if memories != "No memories yet.":
            try:
                model = find_model(self.config.model)
                if model is not None:
                    return self._ask_model(model, question, memories)
            except ModelError as error:
                self.model_error = error
                log.warning("%s answers from memory alone: %s", self.name, error)

        # Fallback: keyword search
        stop_words = {
            "what",
            "does",
            "the",
            "user",
            "is",
            "are",
            "how",
            "why",
            "when",
            "where",
            "who",
            "a",
            "an",
            "do",
            "you",
            "have",
            "about",
            "that",
            "yet",
        }
        words = [
            w.lower()
            for w in question.replace("?", "").replace(".", "").split()
            if w.lower() not in stop_words and len(w) > 2
        ]

        for word in words:
            match = self.memory.recall(word)
            if match and match != "No memories match.":
                return f"Based on my memory: {match.strip()}"
        return "I don't have any memories about that yet."

    def _ask_model(self, model: Chat, question: str, memories: str) -> str:
        if len(memories) > MEMORY_IN_PROMPT:
            memories = memories[-MEMORY_IN_PROMPT:].partition("\n")[2]
        settings = {
            k: v
            for k in ("temperature", "max_tokens")
            if (v := getattr(self.config, k)) is not None
        }
        if settings and isinstance(model, Model):
            model = model.but(**settings)
        return model.chat(
            [
                {
                    "role": "system",
                    "content": f"You are {self.name}, an agent with persistent memory. "
                    "Answer concisely, from the memories below. If none of them helps, say so.\n\n"
                    f"Memories:\n{memories.strip()}",
                },
                {"role": "user", "content": question},
            ]
        )

    def spawn(self, task: str, name: str | None = None) -> Agent:
        """Spawn a subagent for a specific task."""
        sub_name = name or f"{self.name}_sub_{len(self._spawned)}"
        subagent = Agent(sub_name, memory_dir=self.memory.base_dir, model=self.config.model)
        subagent.memory._files["SOUL.md"] = self.memory._files["SOUL.md"]
        subagent.remember(f"Spawned from {self.name} for task: {task}", "system")
        self._spawned.append(subagent)
        return subagent

    def status(self) -> dict[str, Any]:
        """Return agent status."""
        return {
            "name": self.name,
            "created_at": self._created_at,
            "memory": self.memory.stats(),
            "spawned_count": len(self._spawned),
            "spawned": [s.name for s in self._spawned],
            "config": {
                "model": self.config.model
                if isinstance(self.config.model, str)
                else repr(self.config.model),
                "temperature": self.config.temperature,
                "tools": self.config.tools,
                "tags": self.config.tags,
            },
        }

    def __repr__(self) -> str:
        return f"Agent(name={self.name!r}, memories={self.memory.stats()['entries']})"
