from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.engines.base import EngineAdapter, EngineCapability, EngineResult  # noqa: E402
from kim_os.engines.router import EngineRouter, ROLE_PREFERENCES  # noqa: E402
from kim_os.errors import EngineInvocationError  # noqa: E402


class FakeAdapter(EngineAdapter):
    adapter_version = "0.0.1"

    def __init__(self, engine_id: str, roles: tuple[str, ...], status: str = "AVAILABLE"):
        self.adapter_id = f"adapter.{engine_id}.fake"
        self._capability = EngineCapability(
            engine_id, engine_id.title(), status, "TEST_ONLY", "1.0", None, roles
        )

    def detect(self) -> EngineCapability:
        return self._capability

    def invoke(self, **kwargs) -> EngineResult:  # pragma: no cover - not routed here
        raise NotImplementedError


ALL_ROLES = (
    "PLANNING",
    "UNDERSTANDING",
    "EXECUTION",
    "TEST",
    "REVIEW",
    "FALSIFICATION",
    "VERIFICATION",
)


class EngineRouterTests(unittest.TestCase):
    def adapters(self, **status_overrides):
        entries = {}
        for engine in ("claude", "codex", "grok"):
            entries[engine] = FakeAdapter(
                engine, ALL_ROLES, status_overrides.get(engine, "AVAILABLE")
            )
        return entries

    def test_deterministic_defaults_route_to_preferred_engine(self):
        router = EngineRouter(self.adapters())
        self.assertEqual("claude", router.route(role="PLANNING").engine_id)
        self.assertEqual("codex", router.route(role="EXECUTION").engine_id)
        self.assertEqual("grok", router.route(role="FALSIFICATION").engine_id)

    def test_repair_role_aliases_to_execution_adapter_role(self):
        router = EngineRouter(self.adapters())
        decision = router.route(role="REPAIR")
        self.assertEqual("codex", decision.engine_id)
        self.assertEqual("EXECUTION", decision.adapter_role)

    def test_unavailable_preferred_engine_falls_back_in_order(self):
        router = EngineRouter(self.adapters(codex="UNAVAILABLE"))
        decision = router.route(role="EXECUTION")
        self.assertEqual("claude", decision.engine_id)
        outcomes = {item["engine-id"]: item["outcome"] for item in decision.considered}
        self.assertEqual("UNAVAILABLE", outcomes["codex"])

    def test_role_unsupported_engine_is_skipped(self):
        adapters = self.adapters()
        adapters["codex"] = FakeAdapter("codex", ("UNDERSTANDING",))
        router = EngineRouter(adapters)
        decision = router.route(role="EXECUTION")
        self.assertEqual("claude", decision.engine_id)

    def test_no_capable_engine_fails_closed(self):
        adapters = {
            "codex": FakeAdapter("codex", ("UNDERSTANDING",)),
            "claude": FakeAdapter("claude", ALL_ROLES, status="UNAVAILABLE"),
        }
        router = EngineRouter(adapters)
        with self.assertRaises(EngineInvocationError):
            router.route(role="EXECUTION")

    def test_unknown_role_is_refused(self):
        router = EngineRouter(self.adapters())
        with self.assertRaises(EngineInvocationError):
            router.route(role="OWNER_APPROVAL")

    def test_verification_prefers_a_different_engine_level_2(self):
        router = EngineRouter(self.adapters())
        decision = router.route_verification(executor_engine_id="grok")
        self.assertNotEqual("grok", decision.engine_id)
        self.assertEqual("INDEPENDENCE_LEVEL_2", decision.independence_level)

    def test_verification_degrades_honestly_to_level_1(self):
        adapters = {"codex": FakeAdapter("codex", ALL_ROLES)}
        router = EngineRouter(adapters)
        decision = router.route_verification(executor_engine_id="codex")
        self.assertEqual("codex", decision.engine_id)
        self.assertEqual("INDEPENDENCE_LEVEL_1", decision.independence_level)

    def test_event_payload_is_complete_execution_metadata(self):
        router = EngineRouter(self.adapters())
        payload = router.route(role="TEST").as_event_payload()
        for key in (
            "selection-role",
            "adapter-role",
            "engine-id",
            "adapter-id",
            "adapter-version",
            "independence-level",
            "reason",
            "considered",
        ):
            self.assertIn(key, payload)

    def test_every_preference_table_role_is_routable_with_full_fleet(self):
        router = EngineRouter(self.adapters())
        for role in ROLE_PREFERENCES:
            with self.subTest(role=role):
                self.assertIsNotNone(router.route(role=role))


if __name__ == "__main__":
    unittest.main()
