"""Start the KIM OS Command Center: python -m kim_os.gui [--state-root PATH]."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KIM OS Command Center")
    parser.add_argument("--state-root", type=Path, default=None)
    args = parser.parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from .app import MainWindow
    from .services import CommandCenter

    repo_root = Path(__file__).resolve().parents[3]
    services = CommandCenter(repo_root, state_root=args.state_root)
    services.ensure_gui_defaults()

    app = QApplication(sys.argv[:1])
    app.setApplicationName("KIM OS Command Center")
    icon_path = repo_root / "assets" / "kim-os.ico"
    if icon_path.is_file():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow(services)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
