"""Filesystem-based persistent memory for agents."""

from __future__ import annotations

import logging
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .exceptions import ModelError
from .models import Model, find_embedder

log = logging.getLogger(__name__)


class AgentMemory:
    """Persistent memory stored as markdown files.

    Directory structure:
        {base_dir}/{agent_name}/
            SOUL.md      - identity
            USER.md      - user context
            MEMORY.md    - long-term facts
            diary/       - session logs
    """

    def __init__(
        self,
        agent_name: str,
        base_dir: str | Path | None = None,
        embedder: Model | str | None = None,
    ):
        # The name becomes a folder, so it must not lead out of base_dir.
        if not agent_name or re.search(r"[/\\\0]", agent_name) or agent_name in (".", ".."):
            raise ValueError(f"not a name for an agent: {agent_name!r}")
        self.embedder = embedder
        self.agent_name = agent_name
        self.base_dir = Path(base_dir) if base_dir else Path.home() / ".superinstance" / "agents"
        self.agent_dir = self.base_dir / agent_name
        self.agent_dir.mkdir(parents=True, exist_ok=True)

        self._files = {
            "SOUL.md": self.agent_dir / "SOUL.md",
            "USER.md": self.agent_dir / "USER.md",
            "MEMORY.md": self.agent_dir / "MEMORY.md",
        }
        self.diary_dir = self.agent_dir / "diary"
        self.diary_dir.mkdir(exist_ok=True)
        self._ensure_files()

    def _ensure_files(self) -> None:
        """Create default files if missing."""
        now = datetime.now().isoformat()
        defaults = {
            "SOUL.md": f"# {self.agent_name}\n\nCreated: {now}\n",
            "USER.md": "# User Profile\n\n",
            "MEMORY.md": "# Long-Term Memory\n\n",
        }
        for key, path in self._files.items():
            if not path.exists():
                path.write_text(defaults[key], encoding="utf-8")

    def remember(self, fact: str, category: str = "general") -> None:
        """Store a fact. It is kept on one line, whatever it holds."""
        fact = " ".join(fact.splitlines())
        timestamp = datetime.now().isoformat()
        entry = f"- [{timestamp}] [{category}] {fact}\n"

        with open(self._files["MEMORY.md"], "a", encoding="utf-8") as f:
            f.write(entry)

        today = datetime.now().strftime("%Y-%m-%d")
        with open(self.diary_dir / f"{today}.md", "a", encoding="utf-8") as f:
            f.write(f"- [{timestamp}] {fact}\n")

    def recall(self, query: str | None = None) -> str:
        """Retrieve memories."""
        text = self._files["MEMORY.md"].read_text(encoding="utf-8")
        lines = [line for line in text.split("\n") if line.strip().startswith("- [")]

        if not query:
            return "\n".join(lines) if lines else "No memories yet."

        matching = [line for line in lines if query.lower() in line.lower()]
        return "\n".join(matching) if matching else "No memories match."

    def read_soul(self) -> str:
        return self._files["SOUL.md"].read_text(encoding="utf-8")

    def read_user(self) -> str:
        return self._files["USER.md"].read_text(encoding="utf-8")

    def stats(self) -> dict[str, Any]:
        text = self._files["MEMORY.md"].read_text(encoding="utf-8")
        entries = len([line for line in text.split("\n") if line.strip().startswith("- [")])
        return {
            "entries": entries,
            "diary_days": len(list(self.diary_dir.iterdir())),
            "agent_dir": str(self.agent_dir),
            "files": {k: str(v) for k, v in self._files.items()},
        }

    def store(self, key: str, value: str) -> None:
        """Store a key-value pair."""
        self.remember(f"key:{key} → {value}", "kvstore")

    def retrieve(self, key: str) -> str | None:
        """Retrieve the value last stored under a key."""
        text = self._files["MEMORY.md"].read_text(encoding="utf-8")
        prefix = f"key:{key} → "
        for line in reversed(text.split("\n")):
            if prefix in line:
                return line.split(prefix, 1)[1].strip()
        return None

    def search(self, query: str, semantic: bool = True) -> list[str]:
        """Search the memories, best first.

        With ``semantic=True`` and an embedding model (this memory's own, or
        the one SUPERINSTANCE_EMBED_MODEL names), every memory comes back in
        order of likeness in meaning. Otherwise, or when the model does not
        answer, those that contain the text do.
        """
        text = self._files["MEMORY.md"].read_text(encoding="utf-8")
        lines = [line.strip() for line in text.split("\n") if line.strip().startswith("- [")]
        if not lines:
            return []
        if semantic:
            try:
                embedder = find_embedder(self.embedder)
                if embedder is not None:
                    return _by_likeness(embedder, query, lines)
            except ModelError as error:
                log.warning("searching %s by text alone: %s", self.agent_name, error)
        return [line for line in lines if query.lower() in line.lower()]

    def clear(self) -> None:
        """Clear all memories."""
        self._files["MEMORY.md"].write_text("# Long-Term Memory\n\n", encoding="utf-8")
        for f in self.diary_dir.iterdir():
            f.unlink()

    def __repr__(self) -> str:
        return f"AgentMemory({self.agent_name!r}, entries={self.stats()['entries']})"


def _by_likeness(embedder: Model, query: str, lines: list[str]) -> list[str]:
    # Only the fact counts, not the "[time] [category]" before it.
    facts = [line.split("] ", 2)[-1].strip() or line for line in lines]
    wanted, *vectors = embedder.embed([query, *facts])
    size = math.hypot(*wanted)

    def likeness(vector: list[float]) -> float:
        length = size * math.hypot(*vector)
        return sum(x * y for x, y in zip(wanted, vector, strict=True)) / length if length else 0.0

    scored = sorted(zip(map(likeness, vectors), lines, strict=True), key=lambda pair: -pair[0])
    return [line for _, line in scored]
