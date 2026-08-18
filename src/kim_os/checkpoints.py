"""Verifiable checkpoint creation and resume validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import CheckpointValidationError
from .events import EventLedger
from .stores import FileApprovalStore, FileCheckpointStore, FileRunStore
from .util import hash_file, hash_json, is_within, new_id, utc_now


class CheckpointManager:
    def __init__(
        self,
        run_store: FileRunStore,
        approval_store: FileApprovalStore,
        checkpoint_store: FileCheckpointStore,
        ledger: EventLedger,
    ) -> None:
        self.run_store = run_store
        self.approval_store = approval_store
        self.checkpoint_store = checkpoint_store
        self.ledger = ledger

    def create_verified(
        self,
        *,
        run: dict[str, Any],
        contract: dict[str, Any],
        artifacts: list[dict[str, Any]],
        verification_status: str,
    ) -> dict[str, Any]:
        chain = self.ledger.verify(run["run-id"])
        if not chain.valid:
            raise CheckpointValidationError(chain.error or "Cannot checkpoint an invalid event chain")
        checkpoint: dict[str, Any] = {
            "checkpoint-id": new_id("cp"),
            "checkpoint-version": "1.0.0-experimental",
            "run-id": run["run-id"],
            "intent-id": run["intent-id"],
            "skill-id": run["skill-id"],
            "skill-version": run["skill-version"],
            "contract-revision-id": contract["contract-revision-id"],
            "contract-hash": contract["contract-hash"],
            "current-state": run["current-state"],
            "event-sequence": chain.sequence,
            "event-hash": chain.head_hash,
            "adapter-identity": run["understanding-producer"],
            "artifact-hashes": artifacts,
            "approval-status": {
                "status": "EXPERIMENTAL_APPROVED",
                "action-id": run.get("experimental-approval-action-id"),
                "formal-authority": "NOT_IMPLEMENTED",
            },
            "verification-status": verification_status,
            "checkpoint-status": "VERIFIED",
            "created-at": utc_now(),
            "created-by": "core.checkpoint-manager.experimental.v1",
            "mode": "EXPERIMENTAL",
        }
        checkpoint["checkpoint-hash"] = hash_json(checkpoint)
        self._validate(checkpoint, allow_current_chain=True)
        self.checkpoint_store.create(checkpoint)
        return checkpoint

    def validate(self, run_id: str, checkpoint_id: str) -> dict[str, Any]:
        checkpoint = self.checkpoint_store.get(run_id, checkpoint_id)
        self._validate(checkpoint, allow_current_chain=True)
        return checkpoint

    def _validate(self, checkpoint: dict[str, Any], *, allow_current_chain: bool) -> None:
        if checkpoint.get("checkpoint-status") != "VERIFIED":
            raise CheckpointValidationError("Checkpoint was never verified")
        supplied = checkpoint.get("checkpoint-hash")
        material = {key: value for key, value in checkpoint.items() if key != "checkpoint-hash"}
        if supplied != hash_json(material):
            raise CheckpointValidationError("Checkpoint hash mismatch")
        run_id = checkpoint["run-id"]
        events = self.ledger.read(run_id, verify=True)
        cursor = checkpoint.get("event-sequence")
        if not isinstance(cursor, int) or cursor < 1 or cursor > len(events):
            raise CheckpointValidationError("Checkpoint event cursor is invalid")
        if events[cursor - 1]["event-hash"] != checkpoint.get("event-hash"):
            raise CheckpointValidationError("Checkpoint event head does not match ledger")
        contract = self.run_store.get_contract(run_id, checkpoint["contract-revision-id"])
        if contract["contract-hash"] != checkpoint.get("contract-hash"):
            raise CheckpointValidationError("Checkpoint contract hash mismatch")
        action_id = checkpoint.get("approval-status", {}).get("action-id")
        actions = self.approval_store.list_actions(run_id)
        approvals = [item for item in actions if item.get("action-id") == action_id]
        if not approvals or approvals[0].get("action") not in {"APPROVE", "APPROVE_AND_RUN"}:
            raise CheckpointValidationError("Experimental approval action is missing")
        approval = approvals[0]
        if approval.get("exact-hash") != checkpoint["contract-hash"]:
            raise CheckpointValidationError("Checkpoint approval does not bind the contract")
        run = self.run_store.get(run_id)
        for key in ("intent-id", "skill-id", "skill-version"):
            if checkpoint.get(key) != run.get(key):
                raise CheckpointValidationError(f"Checkpoint {key} mismatch")
        expected_adapter = run.get("understanding-producer", {})
        checkpoint_adapter = checkpoint.get("adapter-identity", {})
        for key in ("adapter-id", "adapter-version"):
            if checkpoint_adapter.get(key) != expected_adapter.get(key):
                raise CheckpointValidationError(f"Checkpoint adapter {key} mismatch")
        workspace = Path(run["project-workspace"]).resolve(strict=False)
        for artifact in checkpoint.get("artifact-hashes", []):
            path_value = artifact.get("absolute-path")
            if not path_value:
                continue
            path = Path(path_value).resolve(strict=False)
            if not is_within(workspace, path):
                raise CheckpointValidationError("Checkpoint artifact escapes workspace")
            if not path.is_file() or hash_file(path) != artifact.get("sha256"):
                raise CheckpointValidationError(f"Checkpoint artifact mismatch: {path}")
