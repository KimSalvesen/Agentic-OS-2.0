from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.engines.codex import CodexAdapter
from kim_os.state import RuntimePaths
from kim_os.util import hash_json


@unittest.skipUnless(
    os.environ.get("KIM_RUN_CODEX_SMOKE") == "1",
    "Set KIM_RUN_CODEX_SMOKE=1 to spend one small real Codex invocation",
)
class RealCodexSmokeTest(unittest.TestCase):
    def test_real_codex_structured_read_only_invocation(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = RuntimePaths.create(Path(temporary) / "state")
            adapter = CodexAdapter(paths, Path(__file__).resolve().parents[1], timeout_seconds=180)
            self.assertEqual("AVAILABLE", adapter.detect().status)
            context = {
                "context-package-id": "ctx-smoke",
                "context-role": "UNDERSTANDING",
                "run-id": "run-smoke",
                "intent-id": "intent-smoke",
                "skill-id": "project.bootstrap.v1",
                "skill-version": "1.0.0",
                "mode": "EXPERIMENTAL",
                "allowed-capabilities": ["structured-generate"],
                "forbidden-actions": ["all tool calls", "all writes", "network"],
            }
            context["package-hash"] = hash_json(context)
            result = adapter.invoke(
                role="UNDERSTANDING",
                context_package=context,
                output_schema={
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {"status": {"type": "string", "enum": ["OK"]}},
                    "required": ["status"],
                    "additionalProperties": False,
                },
                instruction=(
                    "Sammanfatta detta på svenska: åäö — förståelse och begränsningar. "
                    "Returnera endast status OK och anropa inga verktyg."
                ),
            )
            self.assertTrue(result.ok, result.stderr)
            self.assertEqual({"status": "OK"}, result.normalized)


if __name__ == "__main__":
    unittest.main()
