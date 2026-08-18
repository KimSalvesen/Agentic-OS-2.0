from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
