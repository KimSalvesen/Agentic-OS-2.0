"""Safe execution preferences; authority and policy settings do not exist here."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .state import RuntimePaths
from .util import normalize_path, read_json, write_json_projection


DEFAULTS: dict[str, Any] = {
    "default-engine": "codex",
    "default-project-root": str(Path.home() / "Documents"),
    "verbosity": "normal",
    "auto-open-result": False,
    # Autonomous execution takeover after a PASS bootstrap. Off by default so
    # tests and mock flows never start real engine processes implicitly; the
    # owner launcher enables it explicitly.
    "autonomous-execution": False,
    # Autopilot: an advisory engine answers the owner's part of every pending
    # decision so prototype runs blow through without stopping. Off by default;
    # every autopilot answer is logged as AUTOPILOT, never as the owner.
    "autopilot": False,
    "mode": "EXPERIMENTAL",
}

SAFE_KEYS = {
    "default-engine",
    "default-project-root",
    "verbosity",
    "auto-open-result",
    "autonomous-execution",
    "autopilot",
}


class SettingsStore:
    def __init__(self, paths: RuntimePaths):
        self.path = paths.config / "settings.json"

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return dict(DEFAULTS)
        result = dict(DEFAULTS)
        result.update({key: value for key, value in read_json(self.path).items() if key in SAFE_KEYS})
        result["mode"] = "EXPERIMENTAL"
        return result

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        forbidden = set(changes) - SAFE_KEYS
        if forbidden:
            raise ValueError(f"Unsafe or unknown settings: {', '.join(sorted(forbidden))}")
        current = self.load()
        if "default-engine" in changes and changes["default-engine"] != "codex":
            raise ValueError("Only codex can be selected as the v0.1 default engine")
        if "default-project-root" in changes:
            changes = dict(changes)
            changes["default-project-root"] = str(normalize_path(str(changes["default-project-root"])))
        if "verbosity" in changes and changes["verbosity"] not in {"quiet", "normal", "verbose"}:
            raise ValueError("verbosity must be quiet, normal or verbose")
        if "auto-open-result" in changes and not isinstance(changes["auto-open-result"], bool):
            raise ValueError("auto-open-result must be boolean")
        if "autonomous-execution" in changes and not isinstance(
            changes["autonomous-execution"], bool
        ):
            raise ValueError("autonomous-execution must be boolean")
        if "autopilot" in changes and not isinstance(changes["autopilot"], bool):
            raise ValueError("autopilot must be boolean")
        current.update(changes)
        current["mode"] = "EXPERIMENTAL"
        write_json_projection(self.path, current)
        return current
