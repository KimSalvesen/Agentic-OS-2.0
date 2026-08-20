"""Fönsterfri start av KIM OS Command Center — dubbelklicka denna fil.

.pyw körs av pythonw: inget konsolfönster skapas någonsin, och alla
underprocesser (motorer, tester) körs fönsterlöst via runtime-flaggorna.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "src"))

from kim_os.gui.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
