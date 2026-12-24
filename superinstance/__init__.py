"""SuperInstance: agents with a memory, and small parts to rig them with.

Names are loaded when they are first used, so a program that needs only the
rig never reads the code for agents, and the other way round.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .agent import Agent, AgentConfig
    from .agent_cache import AgentCache, get_agent, get_cached_agent, get_default_cache
    from .exceptions import (
        AgentNotFoundError,
        FleetConnectionError,
        ModelError,
        SuperInstanceError,
    )
    from .fleet import Fleet
    from .memory import AgentMemory
    from .models import FirstThatAnswers, Model
    from .rig import Part, Rig, RigError

__version__ = "0.2.0"

_WHERE = {
    "Agent": "agent",
    "AgentConfig": "agent",
    "AgentCache": "agent_cache",
    "get_agent": "agent_cache",
    "get_cached_agent": "agent_cache",
    "get_default_cache": "agent_cache",
    "AgentNotFoundError": "exceptions",
    "FleetConnectionError": "exceptions",
    "ModelError": "exceptions",
    "SuperInstanceError": "exceptions",
    "Fleet": "fleet",
    "AgentMemory": "memory",
    "FirstThatAnswers": "models",
    "Model": "models",
    "Part": "rig",
    "Rig": "rig",
    "RigError": "rig",
}

__all__ = [
    "Agent",
    "AgentCache",
    "AgentConfig",
    "AgentMemory",
    "AgentNotFoundError",
    "FirstThatAnswers",
    "Fleet",
    "FleetConnectionError",
    "Model",
    "ModelError",
    "Part",
    "Rig",
    "RigError",
    "SuperInstanceError",
    "get_agent",
    "get_cached_agent",
    "get_default_cache",
]


def __getattr__(name: str) -> Any:
    if name not in _WHERE:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{_WHERE[name]}", __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
