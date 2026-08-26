"""Runtime-state location and directory layout."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def default_state_root() -> Path:
    override = os.environ.get("KIM_OS_STATE_ROOT")
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override))).resolve(strict=False)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data)
    else:
        base = Path.home() / ".local" / "share"
    return (base / "KIM-CADCAM-Agentic-OS" / "experimental-v0.1").resolve(strict=False)


@dataclass(frozen=True)
class RuntimePaths:
    root: Path

    @classmethod
    def create(cls, root: Path | None = None) -> "RuntimePaths":
        instance = cls((root or default_state_root()).resolve(strict=False))
        for path in (
            instance.runs,
            instance.events,
            instance.approvals,
            instance.receipts,
            instance.checkpoints,
            instance.assistant_attachments,
            instance.config,
            instance.logs,
        ):
            path.mkdir(parents=True, exist_ok=True)
        return instance

    @property
    def runs(self) -> Path:
        return self.root / "runs"

    @property
    def events(self) -> Path:
        return self.root / "events"

    @property
    def approvals(self) -> Path:
        return self.root / "approvals"

    @property
    def receipts(self) -> Path:
        return self.root / "receipts"

    @property
    def checkpoints(self) -> Path:
        return self.root / "checkpoints"

    @property
    def assistant_attachments(self) -> Path:
        """Owner-supplied local images used by the advisory assistant."""

        return self.root / "assistant-attachments"

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def run(self, run_id: str) -> Path:
        return self.runs / run_id
