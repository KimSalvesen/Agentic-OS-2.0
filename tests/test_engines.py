from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.engines.base import EngineCapability
from kim_os.engines.codex import CodexAdapter
from kim_os.state import RuntimePaths
from kim_os.util import hash_json


class CodexAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.paths = RuntimePaths.create(Path(self.temp.name) / "state")
        self.repo = Path(__file__).resolve().parents[1]

    def tearDown(self):
        self.temp.cleanup()

    def test_engine_capability_detection_uses_local_help(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        probes = [
            subprocess.CompletedProcess([], 0, stdout="codex-cli 9.9.9\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="Commands:\n exec\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="--output-schema --sandbox --ephemeral\n", stderr=""),
        ]
        with patch.object(adapter, "_run_probe", side_effect=probes):
            capability = adapter.detect()
        self.assertEqual("AVAILABLE", capability.status)
        self.assertIn("UNDERSTANDING", capability.supported_roles)
        self.assertTrue(adapter.supports_flag("--output-schema"))
        self.assertFalse(adapter.supports_flag("--not-supported"))

    def test_normalized_adapter_failure(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        adapter._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE",
            "EXPERIMENTAL",
            "codex-cli 9.9.9",
            "codex-test",
            ("UNDERSTANDING", "VERIFICATION"),
        )
        adapter._exec_help = "--ephemeral --sandbox --color --json --output-schema --output-last-message --cd"
        context = {
            "context-package-id": "ctx-test",
            "run-id": "run-test",
            "intent-id": "intent-test",
            "package-hash": "abc",
        }
        (self.paths.run("run-test") / "invocations").mkdir(parents=True, exist_ok=True)
        failed = subprocess.CompletedProcess([], 7, stdout="captured stdout", stderr="captured stderr")
        with patch("kim_os.engines.codex.subprocess.run", return_value=failed):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=context,
                output_schema={"type": "object"},
                instruction="test",
            )
        self.assertFalse(result.ok)
        self.assertEqual(7, result.exit_code)
        self.assertEqual("ENGINE_NONZERO_EXIT", result.failure["failure-code"])
        self.assertIn("captured stdout", result.stdout)
        self.assertIn("captured stderr", result.stderr)

    def test_invalid_utf8_stdin_error_is_classified(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        adapter._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE",
            "EXPERIMENTAL",
            "codex-cli 9.9.9",
            "codex-test",
            ("UNDERSTANDING", "VERIFICATION"),
        )
        adapter._exec_help = "--json --cd"
        context = {
            "context-package-id": "ctx-invalid-utf8",
            "run-id": "run-invalid-utf8",
            "intent-id": "intent-invalid-utf8",
            "package-hash": "abc",
        }
        (self.paths.run("run-invalid-utf8") / "invocations").mkdir(
            parents=True, exist_ok=True
        )
        failed = subprocess.CompletedProcess(
            [],
            1,
            stdout="",
            stderr="Failed to read prompt from stdin: input is not valid UTF-8",
        )
        with patch("kim_os.engines.codex.subprocess.run", return_value=failed):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=context,
                output_schema={"type": "object"},
                instruction="test",
            )
        self.assertEqual("ENGINE_STDIN_NOT_UTF8", result.failure["failure-code"])

    def test_adapter_subprocess_sends_explicit_utf8_bytes(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        adapter._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE",
            "EXPERIMENTAL",
            "codex-cli 9.9.9",
            "codex-test",
            ("UNDERSTANDING", "VERIFICATION"),
        )
        adapter._exec_help = "--json --cd"
        context = {
            "context-package-id": "ctx-utf8",
            "run-id": "run-utf8",
            "intent-id": "intent-utf8",
            "package-hash": "abc",
        }
        (self.paths.run("run-utf8") / "invocations").mkdir(parents=True, exist_ok=True)
        completed = subprocess.CompletedProcess([], 1, stdout="", stderr="fake failure")
        with patch("kim_os.engines.codex.subprocess.run", return_value=completed) as run:
            adapter.invoke(
                role="UNDERSTANDING",
                context_package=context,
                output_schema={"type": "object"},
                instruction="å ä ö Å Ä Ö förståelse begränsningar Verifiering — klar Kim ",
            )
        stdin = run.call_args.kwargs["input"]
        self.assertIsInstance(stdin, bytes)
        decoded = stdin.decode("utf-8", errors="strict")
        self.assertIn("å ä ö Å Ä Ö", decoded)
        self.assertIn("förståelse begränsningar", decoded)
        self.assertIn("Verifiering — klar", decoded)
        self.assertIn("Kim ", decoded)

    def test_assistant_image_is_passed_with_observed_image_flag(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        adapter._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE",
            "EXPERIMENTAL",
            "codex-cli 9.9.9",
            "codex-test",
            ("UNDERSTANDING", "VERIFICATION"),
        )
        adapter._exec_help = "--json --cd --image"
        image_path = self.paths.assistant_attachments / "marked.png"
        image_path.write_bytes(b"local-image")
        context = {
            "context-package-id": "ctx-image",
            "run-id": "run-image",
            "intent-id": "intent-image",
            "package-hash": "abc",
            "attachments": [{"type": "image", "path": str(image_path)}],
        }
        completed = subprocess.CompletedProcess([], 1, stdout="", stderr="fake failure")
        with patch("kim_os.engines.codex.subprocess.run", return_value=completed) as run:
            adapter.invoke(
                role="UNDERSTANDING",
                context_package=context,
                output_schema={"type": "object"},
                instruction="Förklara bilden",
            )
        command = run.call_args.args[0]
        self.assertIn("--image", command)
        self.assertIn(str(image_path), command)

    def test_assistant_image_outside_state_root_is_refused(self):
        adapter = CodexAdapter(self.paths, self.repo, executable="codex-test")
        adapter._capability = EngineCapability(
            "codex",
            "Codex",
            "AVAILABLE",
            "EXPERIMENTAL",
            "codex-cli 9.9.9",
            "codex-test",
            ("UNDERSTANDING", "VERIFICATION"),
        )
        adapter._exec_help = "--image"
        outside = Path(self.temp.name) / "outside.png"
        outside.write_bytes(b"not-approved")
        context = {
            "context-package-id": "ctx-outside-image",
            "run-id": "run-outside-image",
            "intent-id": "intent-outside-image",
            "package-hash": "abc",
            "attachments": [{"type": "image", "path": str(outside)}],
        }
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=context,
            output_schema={"type": "object"},
            instruction="Förklara bilden",
        )
        self.assertEqual(
            "ATTACHMENT_OUTSIDE_STATE_ROOT", result.failure["failure-code"]
        )

    def test_fake_codex_process_round_trips_utf8_stdin_stdout_and_stderr(self):
        fake = Path(self.temp.name) / "fake_codex.py"
        fake.write_text(
            """from __future__ import annotations

import json
import sys


def emit(stream, value: str) -> None:
    stream.buffer.write(value.encode("utf-8", errors="strict"))


args = sys.argv[1:]
if args == ["--version"]:
    emit(sys.stdout, "codex-cli fake-utf8-1.0\\n")
elif args == ["--help"]:
    emit(sys.stdout, "Commands:\\n  exec\\n")
elif args == ["exec", "--help"]:
    emit(sys.stdout, "--ephemeral --sandbox read-only --color --json --cd --skip-git-repo-check\\n")
elif args and args[0] == "exec":
    prompt_bytes = sys.stdin.buffer.read()
    prompt = prompt_bytes.decode("utf-8", errors="strict")
    normalized = {"echo": prompt, "status": "Verifiering — klar"}
    event = {
        "type": "item.completed",
        "item": {
            "type": "agent_message",
            "text": json.dumps(normalized, ensure_ascii=False),
        },
    }
    emit(sys.stdout, json.dumps(event, ensure_ascii=False) + "\\n")
    emit(sys.stderr, "fake stderr: å ä ö Å Ä Ö — förståelse och begränsningar — Kim \\n")
else:
    emit(sys.stderr, "unexpected arguments\\n")
    raise SystemExit(2)
""",
            encoding="utf-8",
            errors="strict",
            newline="\n",
        )
        adapter = CodexAdapter(
            self.paths,
            self.repo,
            executable=(sys.executable, str(fake)),
        )
        self.assertEqual("AVAILABLE", adapter.detect().status)
        unicode_text = 'å ä ö Å Ä Ö "förståelse" "begränsningar" "Verifiering — klar" "Kim "'
        context = {
            "context-package-id": "ctx-fake-utf8",
            "context-role": "UNDERSTANDING",
            "run-id": "run-fake-utf8",
            "intent-id": "intent-fake-utf8",
            "payload": unicode_text,
        }
        context["package-hash"] = hash_json(context)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=context,
            output_schema={"type": "object"},
            instruction=unicode_text,
        )
        expected_prompt = (
            f"{unicode_text}\n\n"
            "Return only data matching the supplied JSON schema. Do not use tools, modify files, "
            "access the network, or infer authority. The following JSON object is the complete "
            "canonical context package for this invocation; there is no conversational history:\n"
            + json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True)
        )
        self.assertTrue(result.ok, result.stderr)
        self.assertEqual(expected_prompt, result.normalized["echo"])
        self.assertEqual("Verifiering — klar", result.normalized["status"])
        self.assertIn("å ä ö Å Ä Ö", result.stdout)
        self.assertIn("förståelse och begränsningar", result.stderr)
        invocation_path = next(
            (self.paths.run("run-fake-utf8") / "invocations").glob("*/invocation.json")
        )
        invocation_text = invocation_path.read_bytes().decode("utf-8", errors="strict")
        self.assertIn("Verifiering — klar", invocation_text)
        self.assertNotIn("\\u00e5", invocation_text)


class EncodingBoundaryAuditTests(unittest.TestCase):
    def test_all_production_text_subprocesses_are_strict_utf8(self):
        source_root = Path(__file__).resolve().parents[1] / "src"
        for path in source_root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8", errors="strict"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                owner = node.func.value
                if not (
                    isinstance(owner, ast.Name)
                    and owner.id == "subprocess"
                    and node.func.attr in {"run", "Popen", "check_call", "check_output"}
                ):
                    continue
                keywords = {item.arg: item.value for item in node.keywords if item.arg}
                text_mode = keywords.get("text")
                if not (isinstance(text_mode, ast.Constant) and text_mode.value is True):
                    continue
                encoding = keywords.get("encoding")
                errors = keywords.get("errors")
                self.assertIsInstance(encoding, ast.Constant, f"{path}:{node.lineno}")
                self.assertEqual("utf-8", encoding.value, f"{path}:{node.lineno}")
                self.assertIsInstance(errors, ast.Constant, f"{path}:{node.lineno}")
                self.assertEqual("strict", errors.value, f"{path}:{node.lineno}")

    def test_all_production_path_text_io_declares_utf8(self):
        source_root = Path(__file__).resolve().parents[1] / "src"
        for path in source_root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8", errors="strict"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                method = node.func.attr
                if method not in {"open", "read_text", "write_text"}:
                    continue
                if (
                    method == "open"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os"
                ):
                    continue
                keywords = {item.arg: item.value for item in node.keywords if item.arg}
                if method == "open":
                    mode_node = node.args[0] if node.args else keywords.get("mode")
                    mode = mode_node.value if isinstance(mode_node, ast.Constant) else "r"
                    if isinstance(mode, str) and "b" in mode:
                        continue
                encoding = keywords.get("encoding")
                self.assertIsInstance(encoding, ast.Constant, f"{path}:{node.lineno}")
                self.assertEqual("utf-8", encoding.value, f"{path}:{node.lineno}")

    def test_windows_launcher_enables_process_local_utf8(self):
        launcher = (Path(__file__).resolve().parents[1] / "kim-os.ps1").read_text(
            encoding="utf-8", errors="strict"
        )
        self.assertIn("$env:PYTHONUTF8 = '1'", launcher)
        self.assertIn("$env:PYTHONIOENCODING = 'utf-8:strict'", launcher)
        self.assertIn("[Console]::InputEncoding = $utf8", launcher)
        self.assertIn("[Console]::OutputEncoding = $utf8", launcher)


if __name__ == "__main__":
    unittest.main()


class SubprocessWindowAuditTests(unittest.TestCase):
    """No production subprocess may open a console window on Windows.

    The GUI and the detached runner are console-less processes; a subprocess
    started without creationflags pops a visible black window per invocation.
    """

    def test_all_production_subprocess_calls_declare_creationflags(self) -> None:
        source_root = Path(__file__).resolve().parents[1] / "src" / "kim_os"
        offenders: list[str] = []
        for path in source_root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if (
                    isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"
                    and func.attr in {"run", "Popen"}
                ):
                    keywords = {keyword.arg for keyword in node.keywords}
                    if "creationflags" not in keywords:
                        offenders.append(f"{path}:{node.lineno}")
        self.assertEqual([], offenders)
