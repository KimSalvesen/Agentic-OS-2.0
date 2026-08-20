"""Small deterministic helpers shared by the experimental runtime."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import ImmutableRecordError, WorkspaceBoundaryError


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# Windows: a console-less process (pythonw GUI, detached runner) that starts a
# console subprocess otherwise gets a visible black window per invocation.
# Every production subprocess call passes these flags.
NO_WINDOW_CREATIONFLAGS = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4()}"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def hash_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def contract_hash(record: dict[str, Any]) -> str:
    """Hash the immutable semantic revision material, including human change provenance."""

    return hash_json(
        {key: value for key, value in record.items() if key not in {"contract-hash", "record-hash"}}
    )


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    """Read one JSON object. A concurrent atomic replace of the same file can

    surface as a transient Windows sharing violation; readers retry briefly
    and then see either the old or the new complete document, never a mix."""

    last_error: PermissionError | None = None
    for attempt in range(20):
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            break
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.025)
    else:
        raise last_error  # type: ignore[misc]
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def write_json_immutable(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError as exc:
        raise ImmutableRecordError(f"Immutable record already exists: {path}") from exc


def write_json_projection(path: Path, value: dict[str, Any]) -> None:
    """Atomically replace a mutable projection; immutable facts live elsewhere.

    On Windows, os.replace fails with a sharing violation while an observer
    (Command Center polling, CLI inspection) holds the destination open for
    reading. Observation must never corrupt a write, so the replace retries
    briefly; the temp file keeps the write atomic in every outcome.
    """

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    with temporary.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    last_error: PermissionError | None = None
    for attempt in range(40):
        try:
            os.replace(temporary, path)
            return
        except PermissionError as exc:
            last_error = exc
            time.sleep(0.025)
    try:
        temporary.unlink()
    except OSError:
        pass
    raise last_error  # type: ignore[misc]


def normalize_path(raw: str) -> Path:
    if not raw or "\x00" in raw:
        raise WorkspaceBoundaryError("Workspace path is empty or invalid")
    expanded = os.path.expandvars(os.path.expanduser(raw.strip().strip('"')))
    return Path(expanded).resolve(strict=False)


def is_within(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except ValueError:
        return False


def safe_child(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or ".." in rel.parts:
        raise WorkspaceBoundaryError(f"Unsafe relative artifact path: {relative}")
    candidate = (root / rel).resolve(strict=False)
    if not is_within(root, candidate):
        raise WorkspaceBoundaryError(f"Artifact escapes project root: {relative}")
    return candidate


def extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fenced:
        parsed = json.loads(fenced.group(1))
        if isinstance(parsed, dict):
            return parsed

    decoder = json.JSONDecoder()
    for index, char in enumerate(stripped):
        if char != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(stripped[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Engine output did not contain a JSON object")
