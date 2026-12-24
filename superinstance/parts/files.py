"""Keep what goes by."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..rig import REQUIRED, Part


class Log(Part):
    """Writes each value as a line of JSON, with its time."""

    inputs = ("value",)
    settings = {"path": REQUIRED}

    def start(self) -> None:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "a", encoding="utf-8")  # noqa: SIM115

    def step(self, value: Any) -> None:
        self._file.write(json.dumps({"at": self.now, "value": value}, ensure_ascii=False) + "\n")
        self._file.flush()

    def stop(self) -> None:
        self._file.close()
