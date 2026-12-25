"""The locker the parts are kept in.

Looking a part up by name imports the one file it lives in. Nothing else is
loaded, so a rig that averages a number knows nothing of the web or of
language models.

To offer parts of your own from another package, name them in its
``pyproject.toml``::

    [project.entry-points."superinstance.parts"]
    lidar = "my_package.lidar:Lidar"
"""

from __future__ import annotations

import importlib
from importlib.metadata import EntryPoint, entry_points

from ..rig import Part, RigError

GROUP = "superinstance.parts"

BUILT_IN = {
    "value": "superinstance.parts.signal:Value",
    "wave": "superinstance.parts.signal:Wave",
    "mean": "superinstance.parts.signal:Mean",
    "threshold": "superinstance.parts.signal:Threshold",
    "pid": "superinstance.parts.signal:Pid",
    "fetch": "superinstance.parts.web:Fetch",
    "send": "superinstance.parts.web:Send",
    "log": "superinstance.parts.files:Log",
    "model": "superinstance.parts.think:AskModel",
    "agent": "superinstance.parts.recall:AskAgent",
    "approve": "superinstance.parts.gate:Approve",
    "midi": "superinstance.parts.midi:MidiFile",
}


def installed() -> dict[str, EntryPoint]:
    """Parts that other installed packages offer."""
    return {point.name: point for point in entry_points(group=GROUP)}


def find(name: str) -> type[Part]:
    """The class behind a name, or behind ``module:Class``."""
    where = BUILT_IN.get(name)
    if where is None and ":" in name:
        where = name
    if where is None:
        point = installed().get(name)
        if point is None:
            known = ", ".join(sorted({*BUILT_IN, *installed()}))
            raise RigError(f"no part is called {name!r} (there are: {known})")
        where = point.value
    module, _, attribute = where.partition(":")
    try:
        found = getattr(importlib.import_module(module), attribute)
    except (ImportError, AttributeError) as error:
        raise RigError(f"{name} could not be loaded: {error}") from None
    if not (isinstance(found, type) and issubclass(found, Part)):
        raise RigError(f"{name} is not a Part")
    return found
