"""Nothing goes through until a person says so."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from ..rig import REQUIRED, Part


class Approve(Part):
    """Holds each value as a proposal until a person has decided.

    A proposal is a small file in ``folder/waiting``. Move it to
    ``folder/approved`` or ``folder/refused``, by hand, with
    ``superinstance approve`` or ``refuse``, or from any program you like. What is approved
    goes on, once, as the value that was proposed: a file that was changed on
    the way is refused. Proposals outlive a restart.
    """

    inputs = ("value",)
    outputs = ("approved", "refused", "waiting")
    settings = {"folder": REQUIRED}
    always = True
    fresh = True

    def start(self) -> None:
        root = Path(self.folder)
        self._waiting, self._approved, self._refused, self._done = (
            root / name for name in ("waiting", "approved", "refused", "done")
        )
        for folder in (self._waiting, self._approved, self._refused, self._done):
            folder.mkdir(parents=True, exist_ok=True)
        self._ledger = root / "proposed.jsonl"
        self._proposed: dict[str, Any] = {}
        if self._ledger.exists():
            for line in self._ledger.read_text(encoding="utf-8").splitlines():
                entry = json.loads(line)
                self._proposed[entry["id"]] = entry["value"]

    def step(self, **new: Any) -> dict[str, Any] | None:
        said: dict[str, Any] = {}
        if "value" in new:
            entry = {"id": uuid.uuid4().hex[:12], "at": self.now, "value": new["value"]}
            line = json.dumps(entry, ensure_ascii=False)
            with open(self._ledger, "a", encoding="utf-8") as ledger:
                ledger.write(line + "\n")
            self._proposed[entry["id"]] = json.loads(line)["value"]
            (self._waiting / f"{entry['id']}.json").write_text(line, encoding="utf-8")
            said["waiting"] = entry["id"]
        # One decision a tick, so that none is lost on the wire.
        for folder, output in ((self._approved, "approved"), (self._refused, "refused")):
            for file in sorted(folder.glob("*.json"), key=lambda f: f.stat().st_mtime):
                spent = self._done / file.name
                if spent.exists() or file.stem not in self._proposed:
                    file.unlink()
                    raise ValueError(f"{file.stem} was never proposed, or was decided before")
                value = self._proposed[file.stem]
                same = json.loads(file.read_text(encoding="utf-8")).get("value") == value
                # Out of the way first: if this stops half way, it is not done twice.
                file.replace(spent)
                if not same and output == "approved":
                    output = "refused"
                return {**said, output: value}
        return said or None
