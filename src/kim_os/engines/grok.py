"""Real Grok CLI adapter with runtime capability/flag inspection."""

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

_SUPPORTED_ROLES = ("UNDERSTANDING", "VERIFICATION", "REVIEW", "FALSIFICATION", "TEST")


class GrokAdapter(EngineAdapter):
    adapter_id = "adapter.grok.experimental.v1"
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
        if executable is None:
            resolved: str | Sequence[str] | None = shutil.which("grok")
        else:
            resolved = executable
        if isinstance(resolved, str):
            self._command_prefix = (resolved,) if resolved else ()
        else:
            self._command_prefix = tuple(resolved or ())
        self.executable = self._command_prefix[0] if self._command_prefix else None
        self.timeout_seconds = timeout_seconds
        self._capability: EngineCapability | None = None
        self._help = ""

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
                "grok", "Grok", "UNAVAILABLE", "NOT_IMPLEMENTED", "NOT_AVAILABLE", None, ()
            )
            return self._capability
        try:
            version_result = self._run_probe([*self._command_prefix, "--version"])
            help_result = self._run_probe([*self._command_prefix, "--help"])
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            self._capability = EngineCapability(
                "grok",
                "Grok",
                "UNAVAILABLE",
                "EXPERIMENTAL",
                "UNKNOWN",
                self.executable,
                (),
                str(exc),
            )
            return self._capability
        version = (version_result.stdout or version_result.stderr).strip() or "UNKNOWN"
        self._help = f"{help_result.stdout}\n{help_result.stderr}"
        has_prompt = help_result.returncode == 0 and (
            "--prompt-file" in self._help or "-p" in self._help or "--single" in self._help
        )
        roles = _SUPPORTED_ROLES if has_prompt else ()
        self._capability = EngineCapability(
            "grok",
            "Grok",
            "AVAILABLE" if has_prompt else "UNAVAILABLE",
            "EXPERIMENTAL" if has_prompt else "NOT_IMPLEMENTED",
            version,
            self.executable,
            roles,
            "Flags are selected only from the locally observed `grok --help` output.",
        )
        return self._capability

    def supports_flag(self, flag: str) -> bool:
        self.detect()
        return flag in self._help

    @staticmethod
    def _runtime_model(stdout: str) -> tuple[str, str]:
        model_id = "UNKNOWN"
        model_version = "UNKNOWN"
        candidates: list[dict[str, Any]] = []
        stripped = stdout.strip()
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                candidates.append(parsed)
        except json.JSONDecodeError:
            for line in stdout.splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    candidates.append(event)
        for event in candidates:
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
                "provider": "xAI",
                "engine-family": "grok",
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
                message=f"Grok role is unavailable: {role}",
                started_at=started_at,
            )

        run_id = str(context_package["run-id"])
        invocation_dir = self.paths.run(run_id) / "invocations" / invocation_id
        invocation_dir.mkdir(parents=True, exist_ok=False)
        prompt_path = invocation_dir / "prompt.txt"

        prompt = (
            f"{instruction}\n\n"
            "Return only data matching the supplied JSON schema. Do not use tools, modify files, "
            "access the network, or infer authority. The following JSON object is the complete "
            "canonical context package for this invocation; there is no conversational history:\n"
            + json.dumps(context_package, ensure_ascii=False, indent=2, sort_keys=True)
        )
        prompt_path.write_text(prompt, encoding="utf-8")

        command = [*self._command_prefix]
        if self.supports_flag("--prompt-file"):
            command.extend(["--prompt-file", str(prompt_path)])
        elif self.supports_flag("-p"):
            command.extend(["-p", prompt])
        elif self.supports_flag("--single"):
            command.extend(["--single", prompt])
        if self.supports_flag("--output-format"):
            command.extend(["--output-format", "json"])
        if self.supports_flag("--json-schema"):
            command.extend(
                [
                    "--json-schema",
                    json.dumps(output_schema, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                ]
            )
        if self.supports_flag("--max-turns"):
            command.extend(["--max-turns", "8"])
        if self.supports_flag("--disable-web-search"):
            command.append("--disable-web-search")
        if self.supports_flag("--no-subagents"):
            command.append("--no-subagents")
        if self.supports_flag("--cwd"):
            command.extend(["--cwd", str(invocation_dir)])
        if self.supports_flag("--deny"):
            command.extend(["--deny", "Write", "--deny", "Edit"])

        monotonic_start = time.monotonic()
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
                cwd=invocation_dir,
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
                    message=f"Grok adapter UTF-8 transcoding failed: {encoding_exc}",
                    started_at=started_at,
                )
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="ENGINE_TIMEOUT",
                failure_class="TIMEOUT",
                message=f"Grok invocation exceeded {self.timeout_seconds} seconds",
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
                message=f"Grok adapter UTF-8 transcoding failed: {exc}",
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

        if completed.returncode != 0:
            return self._failure(
                role=role,
                invocation_id=invocation_id,
                context_id=context_id,
                code="ENGINE_NONZERO_EXIT",
                failure_class="ENGINE",
                message="Grok CLI returned a non-zero exit code",
                stdout=stdout,
                stderr=stderr,
                exit_code=completed.returncode,
                started_at=started_at,
            )
        try:
            normalized = extract_json_object(stdout)
            # Grok's headless JSON envelope wraps the schema-constrained result
            # in `structuredOutput`; the schema payload is the canonical result.
            if isinstance(normalized, dict) and isinstance(
                normalized.get("structuredOutput"), dict
            ):
                normalized = normalized["structuredOutput"]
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
            "provider": "xAI",
            "engine-family": "grok",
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
            "command-shape": [Path(command[0]).name, *command[1:]],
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
