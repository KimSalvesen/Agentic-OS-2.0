"""Engine adapters and registry."""

from .base import EngineAdapter, EngineCapability, EngineResult
from .codex import CodexAdapter
from .mock import MockAdapter
from .registry import EngineRegistry

__all__ = [
    "CodexAdapter",
    "EngineAdapter",
    "EngineCapability",
    "EngineRegistry",
    "EngineResult",
    "MockAdapter",
]
