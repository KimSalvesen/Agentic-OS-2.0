"""Start the KIM OS Command Center: python -m kim_os.gui [--state-root PATH]."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _install_excepthook(log_path: Path) -> None:
    """A window-less process has no stderr: no error may ever vanish silently.

    Unhandled exceptions land in the log and, when possible, in a dialog."""

    import traceback

    def hook(exc_type, exc_value, exc_traceback):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        try:
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"\n=== {__import__('datetime').datetime.now()} ===\n{text}")
        except OSError:
            pass
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox

            if QApplication.instance() is not None:
                box = QMessageBox()
                box.setIcon(QMessageBox.Icon.Critical)
                box.setWindowTitle("KIM OS — oväntat fel")
                box.setText(
                    "Ett oväntat fel inträffade i gränssnittet. KIM OS-körningar "
                    "påverkas inte. Detaljer har sparats i loggen."
                )
                box.setDetailedText(text)
                box.exec()
        except Exception:
            pass

    sys.excepthook = hook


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
    _install_excepthook(services.paths.logs / "gui-errors.log")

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
