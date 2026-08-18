"""Append-only, per-run, SHA-256 hash-chained Event Ledger."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import LedgerIntegrityError
from .state import RuntimePaths
from .util import canonical_json, hash_json, new_id, utc_now


GENESIS = "GENESIS"


@dataclass(frozen=True)
class LedgerVerification:
    valid: bool
    sequence: int
    head_hash: str
    error: str | None = None


class EventLedger:
    def __init__(self, paths: RuntimePaths):
        self.paths = paths
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _path(self, run_id: str) -> Path:
        return self.paths.events / f"{run_id}.jsonl"

    def _lock(self, run_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(run_id, threading.Lock())

    def read(self, run_id: str, *, verify: bool = True) -> list[dict[str, Any]]:
        path = self._path(run_id)
        if not path.exists():
            return []
        records: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    raise LedgerIntegrityError(f"Blank ledger line at {line_number}")
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise LedgerIntegrityError(f"Invalid ledger JSON at line {line_number}") from exc
                if not isinstance(record, dict):
                    raise LedgerIntegrityError(f"Invalid ledger record at line {line_number}")
                records.append(record)
        if verify:
            result = self.verify_records(records)
            if not result.valid:
                raise LedgerIntegrityError(result.error or "Event chain is invalid")
        return records

    @staticmethod
    def verify_records(records: list[dict[str, Any]]) -> LedgerVerification:
        previous = GENESIS
        for expected_sequence, record in enumerate(records, start=1):
            if record.get("sequence") != expected_sequence:
                return LedgerVerification(
                    False,
                    expected_sequence - 1,
                    previous,
                    f"Sequence mismatch at {expected_sequence}",
                )
            if record.get("previous-event-hash") != previous:
                return LedgerVerification(
                    False,
                    expected_sequence - 1,
                    previous,
                    f"Previous hash mismatch at {expected_sequence}",
                )
            supplied = record.get("event-hash")
            material = {key: value for key, value in record.items() if key != "event-hash"}
            actual = hash_json(material)
            if supplied != actual:
                return LedgerVerification(
                    False,
                    expected_sequence - 1,
                    previous,
                    f"Event hash mismatch at {expected_sequence}",
                )
            previous = supplied
        return LedgerVerification(True, len(records), previous)

    def verify(self, run_id: str) -> LedgerVerification:
        try:
            return self.verify_records(self.read(run_id, verify=False))
        except LedgerIntegrityError as exc:
            return LedgerVerification(False, 0, GENESIS, str(exc))

    def append(
        self,
        *,
        run_id: str,
        intent_id: str,
        event_type: str,
        actor: dict[str, str],
        payload: dict[str, Any],
        causation_id: str | None = None,
        correlation_id: str | None = None,
        from_state: str | None = None,
        to_state: str | None = None,
        contract_revision_id: str | None = None,
        artifact_refs: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        with self._lock(run_id):
            existing = self.read(run_id, verify=True)
            verification = self.verify_records(existing)
            if not verification.valid:
                raise LedgerIntegrityError(verification.error or "Cannot append to corrupt ledger")
            timestamp = utc_now()
            event: dict[str, Any] = {
                "event-id": new_id("evt"),
                "event-type": event_type,
                "event-version": "1.0.0",
                "sequence": len(existing) + 1,
                "run-id": run_id,
                "intent-id": intent_id,
                "timestamp": timestamp,
                "occurred-at": timestamp,
                "recorded-at": timestamp,
                "actor": actor,
                "causation-id": causation_id,
                "correlation-id": correlation_id or intent_id,
                "from-state": from_state,
                "to-state": to_state,
                "contract-revision-id": contract_revision_id,
                "artifact-refs": artifact_refs or [],
                "payload": payload,
                "previous-event-hash": verification.head_hash,
            }
            event["event-hash"] = hash_json(event)
            path = self._path(run_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            try:
                os.write(descriptor, (canonical_json(event) + "\n").encode("utf-8"))
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            return event
