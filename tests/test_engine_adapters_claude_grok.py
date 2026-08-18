from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.engines.claude import ClaudeAdapter
from kim_os.engines.grok import GrokAdapter
from kim_os.state import RuntimePaths


SMALL_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string"},
        "answer": {"type": "number"},
    },
    "required": ["status", "answer"],
}
SMALL_BODY = {"status": "ok", "answer": 42}

CLAUDE_HELP = """
Usage: claude [options]
  -p, --print                  Print response and exit (noninteractive)
  --output-format <format>     Output format (text, json)
"""

CLAUDE_HELP_MINIMAL = """
Usage: claude [options]
  -p                           Print response and exit
"""

GROK_HELP = """
Usage: grok [options]
  -p, --single PROMPT          Noninteractive prompt
  --prompt-file PATH           Read prompt from file
  --output-format FORMAT       plain, json, streaming-json
  --json-schema SCHEMA         Inline JSON schema (implies --output-format json)
  --max-turns N                Maximum turns
  --tools COMMA_LIST           Allowed tools
  --deny RULE                  Deny a tool
  --permission-mode MODE       default, acceptEdits, auto, dontAsk, bypassPermissions, plan
  --sandbox PROFILE            Sandbox profile
  --cwd DIR                    Working directory
  --disable-web-search         Disable web search
  --no-subagents               Disable subagents
  --verbatim                   Verbatim mode
"""

GROK_HELP_WITHOUT_JSON_SCHEMA = """
Usage: grok [options]
  -p, --single PROMPT          Noninteractive prompt
  --prompt-file PATH           Read prompt from file
  --output-format FORMAT       plain, json, streaming-json
  --max-turns N                Maximum turns
  --deny RULE                  Deny a tool
  --cwd DIR                    Working directory
  --disable-web-search         Disable web search
  --no-subagents               Disable subagents
"""


def _context(run_id: str = "run-test") -> dict[str, str]:
    return {
        "context-package-id": "ctx-test",
        "run-id": run_id,
        "intent-id": "intent-test",
        "package-hash": "abc",
    }


def _help_tokens(help_text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in help_text.replace(",", " ").replace("=", " ").split():
        tokens.add(raw)
    return tokens


def _command_flags(command: list[str]) -> list[str]:
    return [item for item in command[1:] if isinstance(item, str) and item.startswith("-")]


class _AdapterContractMixin:
    adapter_cls: type
    patch_target: str
    executable_name: str
    provider: str
    engine_family: str
    adapter_id: str
    adapter_version: str
    help_text: str
    version_stdout: str
    success_stdout: str
    expected_roles: tuple[str, ...]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.paths = RuntimePaths.create(Path(self.temp.name) / "state")
        self.repo = Path(__file__).resolve().parents[1]
        self.invoke_commands: list[list[str]] = []

    def tearDown(self):
        self.temp.cleanup()

    def _adapter(self, executable: str | tuple[str, ...] | None = None):
        if executable is None:
            executable = self.executable_name
        return self.adapter_cls(self.paths, self.repo, executable=executable)

    def _fake_run(
        self,
        *,
        help_text: str | None = None,
        invoke_result: subprocess.CompletedProcess[str] | None = None,
        invoke_error: BaseException | None = None,
    ):
        help_body = self.help_text if help_text is None else help_text

        def fake_run(command, **_kwargs):
            args = [str(item) for item in command]
            if "--version" in args:
                return subprocess.CompletedProcess(args, 0, stdout=self.version_stdout, stderr="")
            if "--help" in args:
                return subprocess.CompletedProcess(args, 0, stdout=help_body, stderr="")
            self.invoke_commands.append(args)
            if invoke_error is not None:
                raise invoke_error
            assert invoke_result is not None
            return invoke_result

        return fake_run

    def _assert_flags_observed(self, command: list[str], help_text: str) -> None:
        tokens = _help_tokens(help_text)
        for flag in _command_flags(command):
            self.assertIn(
                flag,
                tokens,
                f"{flag} was added to the command but is absent from help tokens",
            )

    def test_missing_executable_is_unavailable_and_invoke_fails(self):
        adapter = self._adapter(executable="")
        capability = adapter.detect()
        self.assertEqual("UNAVAILABLE", capability.status)
        self.assertEqual((), capability.supported_roles)
        result = adapter.invoke(
            role="UNDERSTANDING",
            context_package=_context(),
            output_schema=SMALL_SCHEMA,
            instruction="test",
        )
        self.assertFalse(result.ok)
        self.assertEqual("CAPABILITY_UNSUPPORTED", result.failure["failure-code"])
        self.assertEqual("CAPABILITY", result.failure["failure-class"])
        self.assertEqual("NON_RETRYABLE", result.failure["retryability"])

    def test_probe_then_invocation_success_normalizes_json_and_provenance(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess([], 0, stdout=self.success_stdout, stderr="")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=completed)):
            capability = adapter.detect()
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context(),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertEqual("AVAILABLE", capability.status)
        for role in self.expected_roles:
            self.assertIn(role, capability.supported_roles)
        self.assertTrue(result.ok)
        self.assertEqual(SMALL_BODY, result.normalized)
        self.assertEqual(self.adapter_id, result.provenance["adapter-id"])
        self.assertEqual(self.adapter_version, result.provenance["adapter-version"])
        self.assertEqual(self.provider, result.provenance["provider"])
        self.assertEqual(self.engine_family, result.provenance["engine-family"])
        self.assertIn("model-id", result.provenance)
        self.assertIn("model-version", result.provenance)
        self.assertEqual(self.version_stdout.strip(), result.provenance["client-version"])
        self.assertIn("latency-ms", result.provenance)
        self.assertEqual("NOT_AVAILABLE", result.provenance["usage"])
        self.assertEqual("NOT_AVAILABLE", result.provenance["cost"])
        self.assertEqual(1, len(self.invoke_commands))
        self._assert_flags_observed(self.invoke_commands[0], self.help_text)
        invocation_path = next(
            (self.paths.run("run-test") / "invocations").glob("*/invocation.json")
        )
        record = json.loads(invocation_path.read_text(encoding="utf-8"))
        self.assertIn("command-shape", record)
        self.assertIn("stdout", record)
        self.assertIn("stderr", record)
        self.assertIn("exit-code", record)
        self.assertIn("normalized-result", record)
        self.assertIn("provenance", record)
        self.assertEqual(SMALL_BODY, record["normalized-result"])
        self.assertEqual(self.provider, record["provenance"]["provider"])
        self.assertEqual(self.engine_family, record["provenance"]["engine-family"])

    def test_nonzero_exit_is_engine_failure(self):
        adapter = self._adapter()
        failed = subprocess.CompletedProcess([], 7, stdout="captured stdout", stderr="captured stderr")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=failed)):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-nonzero"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertFalse(result.ok)
        self.assertEqual(7, result.exit_code)
        self.assertEqual("ENGINE_NONZERO_EXIT", result.failure["failure-code"])
        self.assertEqual("ENGINE", result.failure["failure-class"])
        self.assertEqual("RETRYABLE", result.failure["retryability"])
        self.assertIn("captured stdout", result.stdout)
        self.assertIn("captured stderr", result.stderr)

    def test_timeout_is_retryable(self):
        adapter = self._adapter()
        timeout = subprocess.TimeoutExpired(cmd=[self.executable_name], timeout=300, output=b"", stderr=b"")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_error=timeout)):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-timeout"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertFalse(result.ok)
        self.assertEqual("ENGINE_TIMEOUT", result.failure["failure-code"])
        self.assertEqual("TIMEOUT", result.failure["failure-class"])
        self.assertEqual("RETRYABLE", result.failure["retryability"])

    def test_invalid_json_is_normalization_failure(self):
        adapter = self._adapter()
        invalid = subprocess.CompletedProcess([], 0, stdout="this is not json {{", stderr="")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=invalid)):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-invalid-json"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertFalse(result.ok)
        self.assertEqual("RESULT_NORMALIZATION_FAILED", result.failure["failure-code"])
        self.assertEqual("NORMALIZATION", result.failure["failure-class"])
        self.assertEqual("NON_RETRYABLE", result.failure["retryability"])


class ClaudeAdapterTests(_AdapterContractMixin, unittest.TestCase):
    adapter_cls = ClaudeAdapter
    patch_target = "kim_os.engines.claude.subprocess.run"
    executable_name = "claude-test"
    provider = "Anthropic"
    engine_family = "claude"
    adapter_id = "adapter.claude.experimental.v1"
    adapter_version = "0.1.0"
    help_text = CLAUDE_HELP
    version_stdout = "claude 2.1.226\n"
    success_stdout = json.dumps(
        {
            "type": "result",
            "result": json.dumps(SMALL_BODY, ensure_ascii=False),
            "model": "claude-test-model",
        },
        ensure_ascii=False,
    )
    expected_roles = ("UNDERSTANDING", "VERIFICATION", "REVIEW", "PLANNING")

    def test_command_uses_stdin_and_only_observed_flags(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess([], 0, stdout=self.success_stdout, stderr="")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=completed)) as run:
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-claude-flags"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertTrue(result.ok)
        command = self.invoke_commands[0]
        self.assertEqual("-p", command[1])
        self.assertIn("--output-format", command)
        self.assertEqual("json", command[command.index("--output-format") + 1])
        self.assertNotIn("--bare", command)
        self.assertNotIn("--allowedTools", command)
        self.assertNotIn("--add-dir", command)
        self.assertNotIn("--append-system-prompt", command)
        self._assert_flags_observed(command, CLAUDE_HELP)
        self.assertIsInstance(run.call_args.kwargs["input"], bytes)
        self.assertIn(b"Do not use tools", run.call_args.kwargs["input"])

    def test_absent_output_format_is_not_added(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess([], 0, stdout=self.success_stdout, stderr="")
        with patch(
            self.patch_target,
            side_effect=self._fake_run(help_text=CLAUDE_HELP_MINIMAL, invoke_result=completed),
        ):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-claude-minimal"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertTrue(result.ok)
        command = self.invoke_commands[0]
        self.assertNotIn("--output-format", command)
        self._assert_flags_observed(command, CLAUDE_HELP_MINIMAL)

    def test_raw_stdout_fallback_when_envelope_absent(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(SMALL_BODY, ensure_ascii=False), stderr=""
        )
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=completed)):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-claude-raw"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertTrue(result.ok)
        self.assertEqual(SMALL_BODY, result.normalized)

    def test_identity_constants(self):
        self.assertEqual("adapter.claude.experimental.v1", ClaudeAdapter.adapter_id)
        self.assertEqual("0.1.0", ClaudeAdapter.adapter_version)
        self.assertTrue(issubclass(ClaudeAdapter, ClaudeAdapter.__mro__[1]))


class GrokAdapterTests(_AdapterContractMixin, unittest.TestCase):
    adapter_cls = GrokAdapter
    patch_target = "kim_os.engines.grok.subprocess.run"
    executable_name = "grok-test"
    provider = "xAI"
    engine_family = "grok"
    adapter_id = "adapter.grok.experimental.v1"
    adapter_version = "0.1.0"
    help_text = GROK_HELP
    version_stdout = "grok 1.0.5\n"
    success_stdout = json.dumps(SMALL_BODY, ensure_ascii=False)
    expected_roles = ("UNDERSTANDING", "VERIFICATION", "REVIEW", "FALSIFICATION", "TEST")

    def test_command_uses_prompt_file_and_read_only_flags(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess([], 0, stdout=self.success_stdout, stderr="")
        with patch(self.patch_target, side_effect=self._fake_run(invoke_result=completed)):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-grok-flags"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertTrue(result.ok)
        command = self.invoke_commands[0]
        self.assertIn("--prompt-file", command)
        prompt_file = Path(command[command.index("--prompt-file") + 1])
        self.assertEqual("prompt.txt", prompt_file.name)
        prompt_text = prompt_file.read_text(encoding="utf-8")
        self.assertIn("Do not use tools", prompt_text)
        self.assertIn("--output-format", command)
        self.assertEqual("json", command[command.index("--output-format") + 1])
        self.assertIn("--json-schema", command)
        self.assertEqual(
            json.dumps(SMALL_SCHEMA, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
            command[command.index("--json-schema") + 1],
        )
        self.assertIn("--max-turns", command)
        self.assertEqual("8", command[command.index("--max-turns") + 1])
        self.assertIn("--disable-web-search", command)
        self.assertIn("--no-subagents", command)
        self.assertIn("--cwd", command)
        self.assertIn("--deny", command)
        deny_values = [
            command[index + 1]
            for index, item in enumerate(command)
            if item == "--deny" and index + 1 < len(command)
        ]
        self.assertIn("Write", deny_values)
        self.assertIn("Edit", deny_values)
        self.assertNotIn("--tools", command)
        self.assertNotIn("--sandbox", command)
        self.assertNotIn("--permission-mode", command)
        self.assertNotIn("--verbatim", command)
        self._assert_flags_observed(command, GROK_HELP)

    def test_json_schema_absent_from_help_is_not_on_command_line(self):
        adapter = self._adapter()
        completed = subprocess.CompletedProcess([], 0, stdout=self.success_stdout, stderr="")
        with patch(
            self.patch_target,
            side_effect=self._fake_run(
                help_text=GROK_HELP_WITHOUT_JSON_SCHEMA, invoke_result=completed
            ),
        ):
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=_context("run-grok-no-schema"),
                output_schema=SMALL_SCHEMA,
                instruction="test",
            )
        self.assertTrue(result.ok)
        command = self.invoke_commands[0]
        self.assertNotIn("--json-schema", command)
        self.assertNotIn("--tools", command)
        self.assertNotIn("--sandbox", command)
        self._assert_flags_observed(command, GROK_HELP_WITHOUT_JSON_SCHEMA)

    def test_identity_constants(self):
        self.assertEqual("adapter.grok.experimental.v1", GrokAdapter.adapter_id)
        self.assertEqual("0.1.0", GrokAdapter.adapter_version)


if __name__ == "__main__":
    unittest.main()
