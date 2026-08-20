"""Shared Command Center widgets: cards, chips, agent panel, timeline."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import texts
from .theme import tone_color
from .viewmodels import EngineVM, EventVM, WorkPackageVM


class StatusChip(QLabel):
    """Colored, rounded status label; text carries the meaning, color supports it."""

    def __init__(self, text: str = "", tone: str = "idle", palette: dict | None = None):
        super().__init__(text)
        self._palette = palette or {}
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(text, tone)

    def set_palette(self, palette: dict) -> None:
        self._palette = palette
        self.set_status(self.text(), self._tone)

    def set_status(self, text: str, tone: str) -> None:
        self._tone = tone
        self.setText(text)
        color = tone_color(self._palette, tone) if self._palette else "#5d6a7a"
        chip_text = self._palette.get("chip-text", "#ffffff") if self._palette else "#ffffff"
        self.setStyleSheet(
            f"background: {color}; color: {chip_text}; border-radius: 9px;"
            "padding: 3px 12px; font-weight: 600; font-size: 9pt;"
        )


class Card(QFrame):
    clicked = Signal()

    def __init__(self, *, clickable: bool = False):
        super().__init__()
        self.setObjectName("Card")
        self._clickable = clickable
        if clickable:
            self.setProperty("clickable", "true")
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 14, 16, 14)
        self.box.setSpacing(8)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class StatCard(Card):
    """Big number + label, used on the overview."""

    def __init__(self, title: str):
        super().__init__(clickable=True)
        self.value_label = QLabel("0")
        self.value_label.setObjectName("Big")
        self.title_label = QLabel(title)
        self.title_label.setObjectName("Dim")
        self.box.addWidget(self.value_label)
        self.box.addWidget(self.title_label)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_value(self, value: int) -> None:
        self.value_label.setText(str(value))


class KeyValueRow(QWidget):
    def __init__(self, key: str, value: str = "—"):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.key_label = QLabel(key)
        self.key_label.setObjectName("Dim")
        self.key_label.setMinimumWidth(170)
        self.value_label = QLabel(value)
        self.value_label.setWordWrap(True)
        self.value_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        row.addWidget(self.key_label, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.value_label, 1)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)


class Disclosure(QWidget):
    """'Visa detaljer'-style collapsible section; collapsed by default."""

    def __init__(self, title: str = "Visa tekniska detaljer"):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 4, 0, 0)
        self.toggle = QToolButton()
        self.toggle.setObjectName("Disclosure")
        self.toggle.setText("▸ " + title)
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._title = title
        self.content = QWidget()
        self.content.setVisible(False)
        self.content_box = QVBoxLayout(self.content)
        self.content_box.setContentsMargins(8, 4, 0, 0)
        box.addWidget(self.toggle)
        box.addWidget(self.content)
        self.toggle.toggled.connect(self._on_toggle)

    def _on_toggle(self, checked: bool) -> None:
        self.content.setVisible(checked)
        self.toggle.setText(("▾ " if checked else "▸ ") + self._title)


class WorkPackageList(QListWidget):
    """Symbols + goals; click opens details via callback."""

    def __init__(self, on_select: Callable[[WorkPackageVM], None] | None = None):
        super().__init__()
        self._on_select = on_select
        self._wps: list[WorkPackageVM] = []
        self.itemClicked.connect(self._clicked)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)

    def set_work_packages(self, wps: list[WorkPackageVM], palette: dict) -> None:
        self.clear()
        self._wps = list(wps)
        for wp in self._wps:
            goal = wp.goal or wp.state_label
            if len(goal) > 96:
                goal = goal[:93] + "…"
            engine = f"  ·  {wp.engine_name}" if wp.engine else ""
            repairs = f"  ·  {wp.repair_loops} reparation(er)" if wp.repair_loops else ""
            item = QListWidgetItem(f"{wp.symbol}  {wp.number}  {goal}{engine}{repairs}")
            item.setForeground(_qcolor(tone_color(palette, wp.tone)))
            self.addItem(item)

    def _clicked(self, item: QListWidgetItem) -> None:
        if self._on_select is None:
            return
        index = self.row(item)
        if 0 <= index < len(self._wps):
            self._on_select(self._wps[index])


class AgentPanel(QFrame):
    """The three engines with role, status and current work."""

    def __init__(self):
        super().__init__()
        self.setObjectName("Card")
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(6)
        title = QLabel("AGENTER")
        title.setObjectName("Dim")
        box.addWidget(title)
        self._rows: dict[str, tuple[QLabel, QLabel]] = {}
        for engine_id in ("claude", "codex", "grok"):
            name = QLabel(texts.ENGINE_NAMES[engine_id])
            name.setStyleSheet("font-weight: 650;")
            status = QLabel("—")
            status.setWordWrap(True)
            row = QHBoxLayout()
            row.addWidget(name, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(status, 1)
            name.setMinimumWidth(70)
            box.addLayout(row)
            self._rows[engine_id] = (name, status)

    def set_engines(self, engines: list[EngineVM], palette: dict) -> None:
        for engine in engines:
            labels = self._rows.get(engine.engine_id)
            if not labels:
                continue
            _, status = labels
            if engine.current_wp:
                text = f"● {engine.current_wp}"
            elif engine.status == "AVAILABLE":
                text = "○ Redo"
            elif engine.status == "PROBING":
                text = "… Söker"
            elif engine.status == "ERROR":
                text = "⚠ Fel — se Agenter"
            elif engine.status == "UNKNOWN":
                text = "—"
            else:
                text = "⊘ Ej tillgänglig"
            status.setText(text)
            status.setStyleSheet(f"color: {tone_color(palette, engine.tone)};")


class Timeline(QListWidget):
    def set_events(self, events: list[EventVM], *, limit: int = 200) -> None:
        self.clear()
        for event in list(events)[-limit:]:
            line = f"{event.clock}  {event.label}"
            if event.detail:
                line += f" — {event.detail}"
            self.addItem(QListWidgetItem(line))
        self.scrollToBottom()


def _qcolor(color: str):
    from PySide6.QtGui import QColor

    return QColor(color)


def selectable(label: QLabel) -> QLabel:
    """Owner-facing text must be selectable and copyable with the mouse."""

    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


def vbox(widget: QWidget, margin: int = 0, spacing: int = 10) -> QVBoxLayout:
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


def hbox(widget: QWidget | None = None, margin: int = 0, spacing: int = 10) -> QHBoxLayout:
    layout = QHBoxLayout(widget) if widget else QHBoxLayout()
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout
