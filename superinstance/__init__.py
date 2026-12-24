"""SuperInstance Python SDK.

Client library for persistent, multi-agent systems.
"""

from __future__ import annotations

from .agent import Agent
from .agent_cache import AgentCache, get_agent, get_cached_agent, get_default_cache
from .exceptions import AgentNotFoundError, FleetConnectionError, ModelError, SuperInstanceError
from .fleet import Fleet
from .memory import AgentMemory
from .models import FirstThatAnswers, Model

__version__ = "0.2.0"
__all__ = [
    "Agent",
    "Fleet",
    "AgentMemory",
    "Model",
    "FirstThatAnswers",
    "ModelError",
    "SuperInstanceError",
    "AgentNotFoundError",
    "FleetConnectionError",
    "AgentCache",
    "get_default_cache",
    "get_agent",
    "get_cached_agent",
]
