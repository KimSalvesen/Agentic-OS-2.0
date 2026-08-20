"""Engine registry; UI and skills never depend on adapter implementations."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from .base import EngineAdapter, EngineCapability


class EngineRegistry:
    def __init__(self, adapters: dict[str, EngineAdapter]):
        self._adapters = dict(adapters)

    def get(self, engine_id: str) -> EngineAdapter:
        try:
            return self._adapters[engine_id]
        except KeyError as exc:
            raise KeyError(f"No implemented engine adapter: {engine_id}") from exc

    @staticmethod
    def _detect_future(engine_id: str, display_name: str, executable_name: str) -> EngineCapability:
        executable = shutil.which(executable_name)
        if not executable:
            return EngineCapability(
                engine_id, display_name, "UNAVAILABLE", "NOT_IMPLEMENTED", "NOT_AVAILABLE", None, ()
            )
        version = "UNKNOWN"
        try:
            result = subprocess.run(
                [executable, "--version"],
                text=True,
                encoding="utf-8",
                errors="strict",
                capture_output=True,
                timeout=10,
                check=False,
                creationflags=NO_WINDOW_CREATIONFLAGS,
            )
            version = (result.stdout or result.stderr).strip() or "UNKNOWN"
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
        return EngineCapability(
            engine_id,
            display_name,
            "AVAILABLE",
            "DETECTION_ONLY",
            version,
            executable,
            (),
            "CLI detected; no v0.1 adapter is implemented.",
        )

    def statuses(self) -> list[dict[str, Any]]:
        capabilities: list[EngineCapability] = []
        if "codex" in self._adapters:
            capabilities.append(self._adapters["codex"].detect())
        elif "mock" in self._adapters:
            capabilities.append(self._adapters["mock"].detect())
        capabilities.append(self._detect_future("claude", "Claude", "claude"))
        capabilities.append(
            EngineCapability(
                "grok", "Grok", "UNAVAILABLE", "NOT_IMPLEMENTED", "NOT_AVAILABLE", None, ()
            )
        )
        return [item.as_dict() for item in capabilities]
