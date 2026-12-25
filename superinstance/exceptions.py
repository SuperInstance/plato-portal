"""Exceptions for the SuperInstance SDK."""


class SuperInstanceError(Exception):
    """Base exception."""

    pass


class AgentNotFoundError(SuperInstanceError):
    """Raised when an agent is not found."""


class FleetConnectionError(SuperInstanceError):
    """Raised when fleet connection fails."""

    pass


class MemoryError(SuperInstanceError):
    """Raised when memory operation fails."""

    pass


class ModelError(SuperInstanceError):
    """Raised when a model is set up wrongly or does not answer."""
