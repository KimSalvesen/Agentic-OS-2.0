"""Inställningar: ofarliga execution preferences + GUI-preferenser.

Inga kontroller som försvagar säkerhetsgränser exponeras här; core-settings
går genom SettingsStore som bara accepterar sina safe keys.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from ..widgets import Card, KeyValueRow, hbox, vbox


class SettingsView(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        outer = vbox(self, margin=0, spacing=0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        box = vbox(inner, margin=24, spacing=12)

        core = Card()
        core_title = QLabel("KÖRNING")
        core_title.setObjectName("H2")
        core.box.addWidget(core_title)

        root_label = QLabel("Standard projektrot")
        root_label.setObjectName("Dim")
        core.box.addWidget(root_label)
        root_row = hbox(spacing=8)
        self.project_root = QLineEdit()
        browse = QPushButton("Bläddra …")
        browse.clicked.connect(self._browse_root)
        root_row.addWidget(self.project_root, 1)
        root_row.addWidget(browse)
        core.box.addLayout(root_row)

        engine_label = QLabel("Motorpolicy")
        engine_label.setObjectName("Dim")
        core.box.addWidget(engine_label)
        policy = QLabel(
            "AUTO — KIM OS väljer motor per uppgift (Claude planerar/granskar, "
            "Codex implementerar, Grok falsifierar). Routing visas under diagnostik."
        )
        policy.setWordWrap(True)
        core.box.addWidget(policy)

        self.autonomous = QCheckBox(
            "Autonom exekvering efter GODKÄNN OCH KÖR (rekommenderat)"
        )
        core.box.addWidget(self.autonomous)
        autonomous_note = QLabel(
            "Avstängd betyder att godkännande bara bygger bootstrap-paketet. "
            "Säkerhetsgränserna (ingen push, deploy, CAD/CAM-write) påverkas aldrig av detta."
        )
        autonomous_note.setObjectName("Dim")
        autonomous_note.setWordWrap(True)
        core.box.addWidget(autonomous_note)

        self.autopilot = QCheckBox(
            "Autopilot: en AI svarar i ditt ställe på alla väntande beslut (prototyp)"
        )
        core.box.addWidget(self.autopilot)
        autopilot_note = QLabel(
            "Prototyp-läge för att blåsa igenom utan stopp: kontraktsgodkännanden, "
            "avgörande frågor, resultattest och blockeringar besvaras av en AI. "
            "Varje svar loggas som AUTOPILOT, aldrig som du, och efter 5 "
            "ingripanden per körning väntar körningen på dig igen. "
            "Säkerhetsgränserna (ingen push, deploy, CAD/CAM-write) påverkas aldrig."
        )
        autopilot_note.setObjectName("Dim")
        autopilot_note.setWordWrap(True)
        core.box.addWidget(autopilot_note)

        verbosity_row = hbox(spacing=8)
        verbosity_label = QLabel("Detaljnivå (verbosity)")
        verbosity_label.setObjectName("Dim")
        self.verbosity = QComboBox()
        self.verbosity.addItems(["quiet", "normal", "verbose"])
        verbosity_row.addWidget(verbosity_label)
        verbosity_row.addWidget(self.verbosity)
        verbosity_row.addStretch(1)
        core.box.addLayout(verbosity_row)

        self.auto_open = QCheckBox("Öppna resultatmappen automatiskt efter bootstrap")
        core.box.addWidget(self.auto_open)

        save = QPushButton("SPARA")
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        core.box.addWidget(save)
        box.addWidget(core)

        gui = Card()
        gui_title = QLabel("UTSEENDE OCH DIAGNOSTIK")
        gui_title.setObjectName("H2")
        gui.box.addWidget(gui_title)
        theme_row = hbox(spacing=8)
        theme_label = QLabel("Tema")
        theme_label.setObjectName("Dim")
        self.theme = QComboBox()
        self.theme.addItems(["Mörkt", "Ljust"])
        self.theme.currentIndexChanged.connect(self._theme_changed)
        theme_row.addWidget(theme_label)
        theme_row.addWidget(self.theme)
        theme_row.addStretch(1)
        gui.box.addLayout(theme_row)
        self.show_technical = QCheckBox("Visa tekniska detaljer som standard")
        self.show_technical.toggled.connect(self._technical_changed)
        gui.box.addWidget(self.show_technical)
        logs = QPushButton("VISA LOGG")
        logs.clicked.connect(self._open_logs)
        gui.box.addWidget(logs)
        box.addWidget(gui)

        info = Card()
        info_title = QLabel("SYSTEM")
        info_title.setObjectName("H2")
        info.box.addWidget(info_title)
        self.info_state_root = KeyValueRow("State root")
        self.info_mode = KeyValueRow("Läge", "EXPERIMENTAL")
        info.box.addWidget(self.info_state_root)
        info.box.addWidget(self.info_mode)
        box.addWidget(info)
        box.addStretch(1)
        self._loading = False
        self.reload()

    def reload(self) -> None:
        self._loading = True
        try:
            settings = self.app.services.load_settings()
            self.project_root.setText(str(settings["default-project-root"]))
            self.autonomous.setChecked(settings.get("autonomous-execution") is True)
            self.autopilot.setChecked(settings.get("autopilot") is True)
            self.verbosity.setCurrentText(str(settings.get("verbosity", "normal")))
            self.auto_open.setChecked(settings.get("auto-open-result") is True)
            self.theme.setCurrentIndex(0 if self.app.theme_name == "dark" else 1)
            self.show_technical.setChecked(self.app.show_technical)
            self.info_state_root.set_value(str(self.app.services.paths.root))
        finally:
            self._loading = False

    def refresh(self, _snapshot) -> None:
        pass

    def _browse_root(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Välj standard projektrot", self.project_root.text()
        )
        if chosen:
            self.project_root.setText(chosen)

    def _save(self) -> None:
        changes = {
            "default-project-root": self.project_root.text().strip(),
            "autonomous-execution": self.autonomous.isChecked(),
            "autopilot": self.autopilot.isChecked(),
            "verbosity": self.verbosity.currentText(),
            "auto-open-result": self.auto_open.isChecked(),
        }
        try:
            self.app.services.update_settings(changes)
            self.app.toast("Inställningarna sparades.")
        except Exception as exc:
            self.app.show_error("Inställningen kunde inte sparas", str(exc))
        self.reload()

    def _theme_changed(self) -> None:
        if self._loading:
            return
        self.app.set_theme("dark" if self.theme.currentIndex() == 0 else "light")

    def _technical_changed(self, checked: bool) -> None:
        if self._loading:
            return
        self.app.set_show_technical(checked)

    def _open_logs(self) -> None:
        try:
            self.app.services.open_folder(str(self.app.services.paths.logs))
        except Exception as exc:
            self.app.show_error("Loggmappen kunde inte öppnas", str(exc))
