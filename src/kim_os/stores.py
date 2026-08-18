"""Minimal file-backed store interfaces for EXPERIMENTAL_RUNTIME."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from .errors import MemoryElevationDisabled, RecordIntegrityError
from .state import RuntimePaths
from .util import contract_hash, hash_json, hash_text, read_json, write_json_immutable, write_json_projection


class RunStore(ABC):
    @abstractmethod
    def create(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def get(self, run_id: str) -> dict[str, Any]: ...

    @abstractmethod
    def save_projection(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def list(self) -> list[dict[str, Any]]: ...


class ApprovalStore(ABC):
    @abstractmethod
    def append_action(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def list_actions(self, run_id: str | None = None) -> list[dict[str, Any]]: ...


class ReceiptStore(ABC):
    @abstractmethod
    def issue(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def list(self, run_id: str | None = None) -> list[dict[str, Any]]: ...


class CheckpointStore(ABC):
    @abstractmethod
    def create(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def get(self, run_id: str, checkpoint_id: str) -> dict[str, Any]: ...


class MemoryStore(ABC):
    @abstractmethod
    def propose(self, record: dict[str, Any]) -> None: ...

    @abstractmethod
    def elevate(self, record: dict[str, Any]) -> None: ...


class FileRunStore(RunStore):
    def __init__(self, paths: RuntimePaths):
        self.paths = paths

    def _run_file(self, run_id: str) -> Path:
        return self.paths.run(run_id) / "run.json"

    def create(self, record: dict[str, Any]) -> None:
        write_json_immutable(self._run_file(record["run-id"]), record)

    def get(self, run_id: str) -> dict[str, Any]:
        return read_json(self._run_file(run_id))

    def save_projection(self, record: dict[str, Any]) -> None:
        write_json_projection(self._run_file(record["run-id"]), record)

    def list(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for path in sorted(self.paths.runs.glob("*/run.json")):
            try:
                records.append(read_json(path))
            except (OSError, ValueError):
                continue
        return records

    def save_intent(self, run_id: str, intent: dict[str, Any]) -> None:
        write_json_immutable(self.paths.run(run_id) / "intent.json", intent)

    def get_intent(self, run_id: str) -> dict[str, Any]:
        record = read_json(self.paths.run(run_id) / "intent.json")
        if record.get("content-hash") != hash_json(record.get("content")):
            raise RecordIntegrityError("Intent content hash mismatch")
        supplied = record.get("record-hash")
        material = {key: value for key, value in record.items() if key != "record-hash"}
        if supplied != hash_json(material):
            raise RecordIntegrityError("Intent record hash mismatch")
        return record

    def save_contract(self, run_id: str, record: dict[str, Any]) -> None:
        number = int(record["revision-number"])
        path = self.paths.run(run_id) / "contracts" / f"revision-{number:04d}.json"
        write_json_immutable(path, record)

    def get_contract(self, run_id: str, revision_id: str | None = None) -> dict[str, Any]:
        contracts = self.list_contracts(run_id)
        if revision_id is None:
            if not contracts:
                raise FileNotFoundError(f"No contract revision for {run_id}")
            return self._verify_contract(contracts[-1])
        for contract in contracts:
            if contract["contract-revision-id"] == revision_id:
                return self._verify_contract(contract)
        raise FileNotFoundError(f"Contract revision not found: {revision_id}")

    def list_contracts(self, run_id: str) -> list[dict[str, Any]]:
        folder = self.paths.run(run_id) / "contracts"
        return [self._verify_contract(read_json(path)) for path in sorted(folder.glob("revision-*.json"))]

    @staticmethod
    def _verify_contract(record: dict[str, Any]) -> dict[str, Any]:
        if record.get("contract-hash") != contract_hash(record):
            raise RecordIntegrityError("Contract revision hash mismatch")
        supplied = record.get("record-hash")
        material = {key: value for key, value in record.items() if key != "record-hash"}
        if supplied != hash_json(material):
            raise RecordIntegrityError("Contract record hash mismatch")
        return record

    def save_human_input(self, run_id: str, record: dict[str, Any]) -> None:
        write_json_immutable(
            self.paths.run(run_id) / "inputs" / f"{record['input-id']}.json", record
        )

    def get_human_input(self, run_id: str, input_id: str) -> dict[str, Any]:
        record = read_json(self.paths.run(run_id) / "inputs" / f"{input_id}.json")
        if record.get("run-id") != run_id or record.get("input-id") != input_id:
            raise RecordIntegrityError("Human input run/id binding mismatch")
        if record.get("content-hash") != hash_text(record.get("content", "")):
            raise RecordIntegrityError("Human input content hash mismatch")
        return record

    def save_invocation(self, run_id: str, record: dict[str, Any]) -> None:
        write_json_immutable(
            self.paths.run(run_id) / "invocations" / f"{record['invocation-id']}.json",
            record,
        )

    def save_execution_envelope(self, run_id: str, record: dict[str, Any]) -> None:
        write_json_immutable(
            self.paths.run(run_id) / "execution-envelopes" / f"{record['envelope-id']}.json",
            record,
        )

    def get_execution_envelope(self, run_id: str, envelope_id: str) -> dict[str, Any]:
        record = read_json(
            self.paths.run(run_id) / "execution-envelopes" / f"{envelope_id}.json"
        )
        supplied = record.get("record-hash")
        material = {key: value for key, value in record.items() if key != "record-hash"}
        if supplied != hash_json(material):
            raise RecordIntegrityError("Execution envelope record hash mismatch")
        return record


class FileApprovalStore(ApprovalStore):
    def __init__(self, paths: RuntimePaths):
        self.paths = paths

    def append_action(self, record: dict[str, Any]) -> None:
        path = self.paths.approvals / record["run-id"] / f"{record['action-id']}.json"
        write_json_immutable(path, record)

    def list_actions(self, run_id: str | None = None) -> list[dict[str, Any]]:
        pattern = f"{run_id}/*.json" if run_id else "*/*.json"
        records = [read_json(path) for path in sorted(self.paths.approvals.glob(pattern))]
        for record in records:
            supplied = record.get("record-hash")
            material = {key: value for key, value in record.items() if key != "record-hash"}
            if supplied != hash_json(material):
                raise RecordIntegrityError(f"Experimental owner action hash mismatch: {record.get('action-id')}")
        return records

    def latest_action(self, run_id: str, action: str) -> dict[str, Any] | None:
        matching = [item for item in self.list_actions(run_id) if item["action"] == action]
        return matching[-1] if matching else None


class FileReceiptStore(ReceiptStore):
    def __init__(self, paths: RuntimePaths):
        self.paths = paths

    def issue(self, record: dict[str, Any]) -> None:
        path = self.paths.receipts / record["run-id"] / f"{record['receipt-id']}.json"
        write_json_immutable(path, record)

    def list(self, run_id: str | None = None) -> list[dict[str, Any]]:
        pattern = f"{run_id}/*.json" if run_id else "*/*.json"
        records = [read_json(path) for path in sorted(self.paths.receipts.glob(pattern))]
        for record in records:
            supplied = record.get("integrity-hash")
            material = {key: value for key, value in record.items() if key != "integrity-hash"}
            if supplied != hash_json(material):
                raise RecordIntegrityError(f"Receipt integrity hash mismatch: {record.get('receipt-id')}")
        return records

    def latest(self, run_id: str) -> dict[str, Any] | None:
        records = self.list(run_id)
        return records[-1] if records else None


class FileCheckpointStore(CheckpointStore):
    def __init__(self, paths: RuntimePaths):
        self.paths = paths

    def create(self, record: dict[str, Any]) -> None:
        path = self.paths.checkpoints / record["run-id"] / f"{record['checkpoint-id']}.json"
        write_json_immutable(path, record)

    def get(self, run_id: str, checkpoint_id: str) -> dict[str, Any]:
        return read_json(self.paths.checkpoints / run_id / f"{checkpoint_id}.json")

    def list(self, run_id: str) -> list[dict[str, Any]]:
        folder = self.paths.checkpoints / run_id
        return [read_json(path) for path in sorted(folder.glob("*.json"))]

    def latest(self, run_id: str) -> dict[str, Any] | None:
        records = self.list(run_id)
        return records[-1] if records else None


class DisabledMemoryStore(MemoryStore):
    """No governing memory record can be created in v0.1."""

    def propose(self, record: dict[str, Any]) -> None:
        raise MemoryElevationDisabled(
            "Persistent memory proposals are not enabled in EXPERIMENTAL_RUNTIME v0.1"
        )

    def elevate(self, record: dict[str, Any]) -> None:
        raise MemoryElevationDisabled(
            "Persistent governing memory is DISABLED; OWNER_DECISION, PROJECT_FACT, "
            "STANDARD and APPROVED_LEARNING cannot be created"
        )
