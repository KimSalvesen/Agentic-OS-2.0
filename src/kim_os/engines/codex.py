"""Real Codex CLI adapter with runtime capability/flag inspection."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..errors import NormalizedFailure
from ..state import RuntimePaths
from ..util import NO_WINDOW_CREATIONFLAGS, extract_json_object, hash_json, new_id, utc_now, write_json_immutable
from .base import EngineAdapter, EngineCapability, EngineResult


class CodexAdapter(EngineAdapter):
    adapter_id = "adapter.codex.experimental.v1"
    adapter_version = "0.1.0"

    def __init__(
        self,
        paths: RuntimePaths,
        repo_root: Path,
        *,
        executable: str | Sequence[str] | None = None,
        timeout_seconds: int = 300,
    ) -> None:
        self.paths = paths
        self.repo_root = repo_root.resolve(strict=False)
        resolved = executable or shutil.which("codex")
        if isinstance(resolved, str):
            self._command_prefix = (resolved,)
        else:
            self._command_prefix = tuple(resolved or ())
        self.executable = self._command_prefix[0] if self._command_prefix else None
        self.timeout_seconds = timeout_seconds
        self._capability: EngineCapability | None = None
        self._exec_help = ""

    @staticmethod
    def _run_probe(command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            text=True,
            encoding="utf-8",
            errors="strict",
            capture_output=True,
            timeout=15,
            check=False,
            creationflags=NO_WINDOW_CREATIONFLAGS,
        )

    def detect(self) -> EngineCapability:
        if self._capability is not None:
            return self._capability
        if not self.executable:
            self._capability = EngineCapability(
                "codex", "Codex", "UNAVAILABLE", "NOT_IMPLEMENTED", "NOT_AVAILABLE", None, ()
            )
            return self._capability
        try:
            version_result = self._run_probe([*self._command_prefix, "--version"])
            root_help = self._run_probe([*self._command_prefix, "--help"])
            exec_help = self._run_probe([*self._command_prefix, "exec", "--help"])
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            self._capability = EngineCapability(
                "codex",
                "Codex",
                "UNAVAILABLE",
                "EXPERIMENTAL",
                "UNKNOWN",
                self.executable,
                (),
                str(exc),
            )
            return self._capability
        version = (version_result.stdout or version_result.stderr).strip() or "UNKNOWN"
        self._exec_help = f"{exec_help.stdout}\n{exec_help.stderr}"
        has_exec = root_help.returncode == 0 and "exec" in root_help.stdout and exec_help.returncode == 0
        has_workspace_write = has_exec and "workspace-write" in self._exec_help
        roles: tuple[str, ...] = ()
        if has_exec:
            roles = ("UNDERSTANDING", "VERIFICATION")
            if has_workspace_write:
                roles = (*roles, "EXECUTION")
        self._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE" if has_exec else "UNAVAILABLE",
            "EXPERIMENTAL" if has_exec else "NOT_IMPLEMENTED",
            version,
            self.executable,
            roles,
            "Flags are selected only from the locally observed `codex exec --help` output.",
        )
        return self._capability

    def supports_flag(self, flag: str) -> bool:
        self.detect()
        return flag in self._exec_help

    @staticmethod
    def _jsonl_final_message(stdout: str) -> str:
        candidates: list[str] = []
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") in {"agent_message", "message"}:
                for key in ("text", "content", "message"):
                    if isinstance(item.get(key), str):
                        candidates.append(item[key])
            if event.get("type") in {"message", "agent_message"}:
                for key in ("text", "content", "message"):
                    if isinstance(event.get(key), str):
                        candidates.append(event[key])
        return candidates[-1] if candidates else stdout

    @staticmethod
    def _runtime_model(stdout: str) -> tuple[str, str]:
        model_id = "UNKNOWN"
        model_version = "UNKNOWN"
        for line in stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            for key in ("model", "model_id", "model-id"):
                if isinstance(event.get(key), str):
                    model_id = event[key]
            for key in ("model_version", "model-version"):
                if isinstance(event.get(key), str):
                    model_version = event[key]
        return model_id, model_version

    @staticmethod
    def _decode_utf8(value: bytes | str | None) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="strict")
        return value

    def _failure(
        self,
        *,
        role: str,
        invocation_id: str,
        context_id: str,
        code: str,
        failure_class: str,
        message: str,
        stdout: str = "",
        stderr: str = "",
        exit_code: int | None = None,
        started_at: str,
    ) -> EngineResult:
        capability = self.detect()
        failure = NormalizedFailure(
            failure_id=new_id("fail"),
            failure_class=failure_class,
            failure_code=code,
            retryability="RETRYABLE" if failure_class in {"ENGINE", "TIMEOUT"} else "NON_RETRYABLE",
            source_error_reference=hash_json({"message": message, "stderr": stderr}),
            affected_artifacts=(),
            safe_state="UNDERSTANDING" if role == "UNDERSTANDING" else "BLOCKED",
            occurred_at=utc_now(),
            adapter_id=self.adapter_id,
            adapter_version=self.adapter_version,
            engine_identity={
                "provider": "OpenAI",
                "engine-family": "codex",
                "model-id": "UNKNOWN",
                "model-version": "UNKNOWN",
                "client-version": capability.client_version,
            },
        ).as_dict()
        return EngineResult(
            False,
            role,
            invocation_id,
            context_id,
            None,
            stdout,
            f"{message}\n{stderr}".strip(),
            exit_code,
            failure,
            {
                "adapter-id": self.adapter_id,
                "adapter-version": self.adapter_version,
                "client-version": capability.client_version,
                "model-id": "UNKNOWN",
                "model-version": "UNKNOWN",
                "started-at": started_at,
                "completed-at": utc_now(),
            },
        )

    def invoke(
        self,
        *,
        role: str,
        context_package: dict[str, Any],
        output_schema: dict[str, Any],
        instruction: str,
    ) -> EngineResult:
        capability = self.detect()
        invocation_id = new_id("inv")
        context_id = str(context_package["context-package-id"])
        started_at = utc_now()
        if capability.status != "AVAILABLE" or role not in capability.supported_roles:
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="CAPABILITY_UNSUPPORTED",
                failure_class="CAPABILITY",
                message=f"Codex role is unavailable: {role}",
                started_at=started_at,
            )

        run_id = str(context_package["run-id"])
        invocation_dir = self.paths.run(run_id) / "invocations" / invocation_id
        invocation_dir.mkdir(parents=True, exist_ok=False)
        schema_path = invocation_dir / "output-schema.json"
        result_path = invocation_dir / "last-message.json"
        write_json_immutable(schema_path, output_schema)

        # EXECUTION writes inside the approved workspace; every other role is
        # read-only and confined to the invocation directory.
        execution_role = role == "EXECUTION"
        working_dir = invocation_dir
        if execution_role:
            workspace = context_package.get("workspace-root")
            if not workspace:
                return self._failure(
                    role=role,
                    invocation_id=invocation_id,
                    context_id=context_id,
                    code="EXECUTION_WORKSPACE_MISSING",
                    failure_class="INPUT",
                    message="EXECUTION invocation requires workspace-root in the context package",
                    started_at=started_at,
                )
            working_dir = Path(workspace)

        command = [*self._command_prefix, "exec"]
        image_paths: list[Path] = []
        if not execution_role:
            attachment_root = self.paths.assistant_attachments.resolve(strict=False)
            for attachment in context_package.get("attachments", []) or []:
                if not isinstance(attachment, dict) or attachment.get("type") != "image":
                    continue
                raw_path = attachment.get("path")
                if not isinstance(raw_path, str) or not raw_path.strip():
                    continue
                image_path = Path(raw_path).resolve(strict=False)
                try:
                    image_path.relative_to(attachment_root)
                except ValueError:
                    return self._failure(
                        role=role,
                        invocation_id=invocation_id,
                        context_id=context_id,
                        code="ATTACHMENT_OUTSIDE_STATE_ROOT",
                        failure_class="INPUT",
                        message="Assistant image is outside the local attachment root",
                        started_at=started_at,
                    )
                if not image_path.is_file():
                    return self._failure(
                        role=role,
                        invocation_id=invocation_id,
                        context_id=context_id,
                        code="ATTACHMENT_MISSING",
                        failure_class="INPUT",
                        message=f"Assistant image is missing: {image_path.name}",
                        started_at=started_at,
                    )
                image_paths.append(image_path)
            if image_paths and not self.supports_flag("--image"):
                return self._failure(
                    role=role,
                    invocation_id=invocation_id,
                    context_id=context_id,
                    code="IMAGE_INPUT_UNSUPPORTED",
                    failure_class="CAPABILITY",
                    message="The local Codex CLI does not support image input",
                    started_at=started_at,
                )
        if not execution_role and self.supports_flag("--ephemeral"):
            command.append("--ephemeral")
        if self.supports_flag("--sandbox"):
            if execution_role and "workspace-write" in self._exec_help:
                command.extend(["--sandbox", "workspace-write"])
            elif not execution_role and "read-only" in self._exec_help:
                command.extend(["--sandbox", "read-only"])
        if self.supports_flag("--color"):
            command.extend(["--color", "never"])
        if self.supports_flag("--json"):
            command.append("--json")
        if self.supports_flag("--output-schema"):
            command.extend(["--output-schema", str(schema_path)])
        if self.supports_flag("--output-last-message"):
            command.extend(["--output-last-message", str(result_path)])
        if self.supports_flag("--skip-git-repo-check"):
            command.append("--skip-git-repo-check")
        if self.supports_flag("--cd") or self.supports_flag("-C"):
            command.extend(["--cd", str(working_dir)])
        for image_path in image_paths:
            command.extend(["--image", str(image_path)])
        command.append("-")

        if execution_role:
            prompt_boundary = (
                "Perform the work package inside the approved workspace only. "
                "Write only within the allowed-paths listed in the context package; "
                "never touch forbidden paths, remote systems, credentials or authority "
                "records, and finish by returning only data matching the supplied JSON schema."
            )
        else:
            prompt_boundary = (
                "Return only data matching the supplied JSON schema. Do not use tools, "
                "modify files, access the network, or infer authority."
            )
        prompt = (
            f"{instruction}\n\n"
            f"{prompt_boundary} The following JSON object is the complete "
            "canonical context package for this invocation; there is no conversational history:\n"
            + json.dumps(context_package, ensure_ascii=False, indent=2, sort_keys=True)
        )
        monotonic_start = time.monotonic()
        try:
            completed = subprocess.run(
                command,
                input=prompt.encode("utf-8", errors="strict"),
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
                cwd=working_dir,
                creationflags=NO_WINDOW_CREATIONFLAGS,
            )
            stdout = self._decode_utf8(completed.stdout)
            stderr = self._decode_utf8(completed.stderr)
        except subprocess.TimeoutExpired as exc:
            try:
                timeout_stdout = self._decode_utf8(exc.stdout)
                timeout_stderr = self._decode_utf8(exc.stderr)
            except UnicodeError as encoding_exc:
                return self._failure(
                    role=role,
                    invocation_id=invocation_id,
                    context_id=context_id,
                    code="ENGINE_UTF8_TRANSCODE_FAILED",
                    failure_class="ENGINE",
                    message=f"Codex adapter UTF-8 transcoding failed: {encoding_exc}",
                    started_at=started_at,
                )
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="ENGINE_TIMEOUT",
                failure_class="TIMEOUT",
                message=f"Codex invocation exceeded {self.timeout_seconds} seconds",
                stdout=timeout_stdout,
                stderr=timeout_stderr,
                started_at=started_at,
            )
        except UnicodeError as exc:
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="ENGINE_UTF8_TRANSCODE_FAILED",
                failure_class="ENGINE",
                message=f"Codex adapter UTF-8 transcoding failed: {exc}",
                started_at=started_at,
            )
        except OSError as exc:
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="ENGINE_LAUNCH_FAILED",
                failure_class="ENGINE",
                message=str(exc),
                started_at=started_at,
            )

        raw_message = ""
        if result_path.exists():
            raw_message = result_path.read_text(encoding="utf-8")
        if not raw_message:
            raw_message = self._jsonl_final_message(stdout)
        if completed.returncode != 0:
            stdin_utf8_rejected = "input is not valid UTF-8" in stderr
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code=(
                    "ENGINE_STDIN_NOT_UTF8" if stdin_utf8_rejected else "ENGINE_NONZERO_EXIT"
                ),
                failure_class="ENGINE",
                message=(
                    "Codex CLI rejected prompt stdin as invalid UTF-8"
                    if stdin_utf8_rejected
                    else "Codex CLI returned a non-zero exit code"
                ),
                stdout=stdout,
                stderr=stderr,
                exit_code=completed.returncode,
                started_at=started_at,
            )
        try:
            normalized = extract_json_object(raw_message)
        except (ValueError, json.JSONDecodeError) as exc:
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="RESULT_NORMALIZATION_FAILED",
                failure_class="NORMALIZATION",
                message=str(exc),
                stdout=stdout,
                stderr=stderr,
                exit_code=completed.returncode,
                started_at=started_at,
            )

        model_id, model_version = self._runtime_model(stdout)
        provenance = {
            "adapter-id": self.adapter_id,
            "adapter-version": self.adapter_version,
            "provider": "OpenAI",
            "engine-family": "codex",
            "model-id": model_id,
            "model-version": model_version,
            "client-version": capability.client_version,
            "invocation-id": invocation_id,
            "context-package-id": context_id,
            "context-package-hash": context_package["package-hash"],
            "started-at": started_at,
            "completed-at": utc_now(),
            "latency-ms": int((time.monotonic() - monotonic_start) * 1000),
            "usage": "NOT_AVAILABLE",
            "cost": "NOT_AVAILABLE",
        }
        invocation_record = {
            "invocation-id": invocation_id,
            "run-id": run_id,
            "intent-id": context_package["intent-id"],
            "role": role,
            "command-shape": [Path(command[0]).name, *command[1:-1], "<STDIN>"],
            "stdout": stdout,
            "stderr": stderr,
            "exit-code": completed.returncode,
            "normalized-result": normalized,
            "provenance": provenance,
        }
        write_json_immutable(invocation_dir / "invocation.json", invocation_record)
        return EngineResult(
            True,
            role,
            invocation_id,
            context_id,
            normalized,
            stdout,
            stderr,
            completed.returncode,
            None,
            provenance,
        )
