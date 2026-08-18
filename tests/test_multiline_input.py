from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kim_os.core import KimRuntime  # noqa: E402
from kim_os.engines.mock import MockAdapter  # noqa: E402
from kim_os.ui import ConsoleUI  # noqa: E402


REAL_DESCRIPTION = """Jag vill skapa ett system som automatiskt kan skapa en användbar och
måttmässigt korrekt 3D-modell av ett fräsverktyg och dess
verktygshållare från fotografier.

Arbetsidén är att jag bygger en fysisk fotograferingsfixtur där
verktyget placeras på ett definierat och reproducerbart sätt.

Jag kan svara på frågor om:
- hur verktyg och verktygshållare ser ut,
- hur fotograferingsfixturen kan byggas,
- vilka mått och geometrier som är viktiga,
- vilken noggrannhet som krävs,
- hur resultatet ska användas i Fusion.

Målet är så lite manuellt arbete som möjligt."""


class CapturingRuntime:
    class Settings:
        @staticmethod
        def load():
            return {
                "default-project-root": "/tmp",
                "default-engine": "mock",
            }

    class Runs:
        @staticmethod
        def list():
            return []

    settings = Settings()
    run_store = Runs()

    def __init__(self) -> None:
        self.intent = None

    def create_project_run(self, intent):
        self.intent = intent
        return {"run-id": "run-captured"}


class MultilineInputTests(unittest.TestCase):
    def ui(self, answers, output=None):
        return ConsoleUI(
            CapturingRuntime(),
            input_fn=lambda _: next(answers),
            output_fn=(output if output is not None else lambda _: None),
        )

    def test_real_multiline_description_is_one_intent_and_next_input_is_workspace(self):
        workspace = "/tmp/fräsverktyg åäö"
        answers = iter([*REAL_DESCRIPTION.split("\n"), "KLAR", workspace, "KLAR"])
        ui = self.ui(answers)
        ui._decision_loop = lambda *_: None

        ui.start_project()

        self.assertEqual(REAL_DESCRIPTION, ui.runtime.intent["project-purpose"])
        self.assertEqual(workspace, ui.runtime.intent["requested-workspace"])
        self.assertEqual([], ui.runtime.intent["constraints"])

    def test_terminator_is_case_insensitive_and_only_matches_a_whole_line(self):
        for terminator in ("KLAR", "klar", "KlAr"):
            with self.subTest(terminator=terminator):
                answers = iter([
                    'projektet är nästan klar men behöver "mer" åäö',
                    terminator,
                    "nästa",
                ])
                ui = self.ui(answers)
                self.assertEqual(
                    'projektet är nästan klar men behöver "mer" åäö',
                    ui._ask_multiline("Text"),
                )
                self.assertEqual("nästa", ui._ask_optional("Nästa"))

    def test_long_text_blank_lines_lists_unicode_and_whitespace_are_preserved(self):
        long_line = "lång åäö " * 1000
        lines = ["  indrag", "", "- punkt ett", "- punkt två  ", long_line, "klar"]
        ui = self.ui(iter(lines))
        self.assertEqual("\n".join(lines[:-1]), ui._ask_multiline("Text"))

    def test_optional_multiline_accepts_immediate_terminator(self):
        self.assertEqual("", self.ui(iter(["KLAR"]))._ask_multiline("Valfritt"))

    def test_empty_mandatory_description_is_rejected_clearly(self):
        ui = self.ui(iter(["KLAR"]))
        with self.assertRaisesRegex(ValueError, "Beskriv vad projektet ska åstadkomma"):
            ui.start_project()

    def test_keyboard_interrupt_during_multiline_has_no_traceback(self):
        output: list[str] = []

        def interrupted(_):
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as temp:
            repo = Path(__file__).resolve().parents[1]
            runtime = KimRuntime.create(
                repo,
                state_root=Path(temp) / "state",
                adapter=MockAdapter(),
            )
            ui = ConsoleUI(runtime, input_fn=interrupted, output_fn=output.append)
            self.assertEqual(130, ui.run())

        self.assertIn("Åtgärden avbröts. Ingen run skapades.", output)

    def test_project_paste_does_not_reach_main_menu(self):
        workspace = "/tmp/no-input-leak"
        answers = iter([
            "1",
            *REAL_DESCRIPTION.split("\n"),
            "KLAR",
            workspace,
            "KLAR",
            "0",
        ])
        output: list[str] = []
        ui = self.ui(answers, output.append)
        ui._decision_loop = lambda *_: None

        self.assertEqual(0, ui.run())
        self.assertNotIn("Ogiltigt val.", output)
        self.assertEqual(REAL_DESCRIPTION, ui.runtime.intent["project-purpose"])


if __name__ == "__main__":
    unittest.main()
