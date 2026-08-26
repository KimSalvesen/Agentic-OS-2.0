"""Command Center visual theme: palettes, tone colors and app stylesheet."""

from __future__ import annotations

DARK = {
    "bg": "#10151c",
    "surface": "#171e27",
    "card": "#1d2733",
    "card-hover": "#243040",
    "border": "#2b3646",
    "text": "#e9edf3",
    "dim": "#93a1b4",
    "accent": "#4f8cff",
    "accent-text": "#ffffff",
    "sidebar": "#0c1117",
    "sidebar-active": "#1d2733",
    "ok": "#2fae66",
    "working": "#4f8cff",
    "waiting": "#d9a62e",
    "error": "#e05548",
    "idle": "#5d6a7a",
    "chip-text": "#ffffff",
    "input": "#141b24",
}

LIGHT = {
    "bg": "#eef1f5",
    "surface": "#f7f9fb",
    "card": "#ffffff",
    "card-hover": "#f0f4fa",
    "border": "#d5dce5",
    "text": "#1a222d",
    "dim": "#5a6878",
    "accent": "#2f6fe0",
    "accent-text": "#ffffff",
    "sidebar": "#1a2230",
    "sidebar-active": "#2a3547",
    "ok": "#1e8a4c",
    "working": "#2f6fe0",
    "waiting": "#b07f10",
    "error": "#c73e32",
    "idle": "#8b96a3",
    "chip-text": "#ffffff",
    "input": "#ffffff",
}

TONE_KEYS = {"ok": "ok", "working": "working", "waiting": "waiting", "error": "error", "idle": "idle"}


def tone_color(palette: dict[str, str], tone: str) -> str:
    return palette.get(TONE_KEYS.get(tone, "idle"), palette["idle"])


def stylesheet(palette: dict[str, str]) -> str:
    p = palette
    return f"""
QMainWindow, QDialog, QWidget#Root {{ background: {p['bg']}; }}
QWidget {{ color: {p['text']}; font-family: 'Segoe UI'; font-size: 10.5pt; }}
QLabel {{ background: transparent; }}

QFrame#Sidebar {{ background: {p['sidebar']}; border: none; }}
QLabel#AppTitle {{ color: #ffffff; font-size: 12pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#AppSubtitle {{ color: #8fa0b8; font-size: 8pt; letter-spacing: 1px; }}
QListWidget#Nav {{ background: transparent; border: none; color: #c7d1de; font-size: 10.5pt; outline: none; }}
QListWidget#Nav::item {{ padding: 9px 14px; border-radius: 7px; margin: 2px 8px; }}
QListWidget#Nav::item:disabled {{
  color: {p['dim']}; background: transparent; padding: 13px 14px 3px 14px;
  margin: 4px 8px 0 8px; font-size: 8pt; font-weight: 700;
}}
QListWidget#Nav::item:selected {{ background: {p['sidebar-active']}; color: #ffffff; }}
QListWidget#Nav::item:hover {{ background: {p['sidebar-active']}; }}

QFrame#TopBar {{ background: {p['surface']}; border-bottom: 1px solid {p['border']}; }}
QLabel#ViewTitle {{ font-size: 15pt; font-weight: 650; }}
QLabel#H1 {{ font-size: 15pt; font-weight: 650; }}
QLabel#H2 {{ font-size: 12pt; font-weight: 600; }}
QLabel#Dim {{ color: {p['dim']}; }}
QLabel#Big {{ font-size: 20pt; font-weight: 700; }}
QLabel#WorkingTitle {{ color: {p['accent']}; font-weight: 650; }}
QLabel#WorkPackageTitle {{ font-size: 18pt; font-weight: 700; }}
QLabel#WorkPackageBlocker {{ color: {p['waiting']}; font-weight: 650; }}
QLabel#WorkPackageCheckpoint {{
  background: {p['surface']}; border: 1px solid {p['border']};
  border-radius: 7px; padding: 8px 10px;
}}

QFrame#Card {{ background: {p['card']}; border: 1px solid {p['border']}; border-radius: 10px; }}
QFrame#Card[clickable="true"]:hover {{ background: {p['card-hover']}; }}
QFrame#BlockedCard {{ background: {p['card']}; border: 1px solid {p['waiting']}; border-radius: 10px; }}

QPushButton {{
  background: {p['card']}; color: {p['text']}; border: 1px solid {p['border']};
  border-radius: 7px; padding: 7px 16px; font-weight: 550;
}}
QPushButton:hover {{ background: {p['card-hover']}; }}
QPushButton:pressed {{ background: {p['border']}; }}
QPushButton:disabled {{ background: {p['surface']}; color: {p['idle']}; border: 1px solid {p['border']}; }}
QPushButton#Primary {{ background: {p['accent']}; color: {p['accent-text']}; border: none; font-size: 11pt; padding: 10px 22px; }}
QPushButton#Primary:hover {{ background: {p['working']}; }}
QPushButton#Primary:pressed {{ background: {p['sidebar-active']}; }}
QPushButton#Primary:disabled {{ background: {p['surface']}; color: {p['idle']}; border: 1px solid {p['border']}; }}
QPushButton#Success {{ background: {p['ok']}; color: #ffffff; border: none; font-size: 11pt; padding: 10px 22px; }}
QPushButton#Success:pressed {{ background: {p['sidebar-active']}; }}
QPushButton#Success:disabled {{ background: {p['surface']}; color: {p['idle']}; border: 1px solid {p['border']}; }}
QPushButton#Danger {{ background: {p['error']}; color: #ffffff; border: none; }}
QPushButton#Danger:pressed {{ background: {p['sidebar-active']}; }}
QPushButton#Danger:disabled {{ background: {p['surface']}; color: {p['idle']}; border: 1px solid {p['border']}; }}
QPushButton#Warn {{ background: transparent; color: {p['waiting']}; border: 1px solid {p['waiting']}; }}
QPushButton#Warn:disabled {{ color: {p['idle']}; border: 1px solid {p['border']}; }}
QPushButton#Ghost {{ background: transparent; border: 1px solid {p['border']}; }}
QPushButton#Ghost:checked {{ background: {p['card-hover']}; border: 1px solid {p['accent']}; }}
QPushButton#AssistantCompactAction {{ padding: 6px 8px; font-size: 8.5pt; }}

QDockWidget#AssistantDock {{ color: {p['text']}; font-weight: 650; }}
QDockWidget#AssistantDock::title {{
  background: {p['surface']}; border-bottom: 1px solid {p['border']};
  padding: 8px 10px; text-align: left;
}}
QLabel#AssistantTitle {{ color: {p['text']}; font-size: 12pt; font-weight: 700; }}
QLabel#AssistantRole {{ color: {p['dim']}; font-size: 8pt; font-weight: 700; }}
QLabel#AssistantStep {{
  background: {p['surface']}; border: 1px solid {p['border']};
  border-radius: 7px; padding: 7px 8px;
}}
QLabel#AssistantNotice {{
  color: {p['dim']}; background: {p['surface']}; border: 1px solid {p['border']};
  border-radius: 7px; padding: 7px;
}}
QFrame#AssistantBotMessage {{
  background: {p['card']}; border: 1px solid {p['border']}; border-radius: 9px;
}}
QFrame#AssistantUserMessage {{
  background: {p['card-hover']}; border: 1px solid {p['accent']}; border-radius: 9px;
}}
QFrame#AssistantErrorMessage {{
  background: {p['card']}; border: 1px solid {p['error']}; border-radius: 9px;
}}
QFrame#AssistantThinkingMessage {{
  background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 9px;
}}
QFrame#AssistantAttachment {{
  background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 9px;
}}
QWidget#AnnotationCanvas {{
  background: {p['input']}; border: 1px solid {p['border']}; border-radius: 7px;
}}

QPlainTextEdit, QLineEdit, QTextEdit {{
  background: {p['input']}; border: 1px solid {p['border']}; border-radius: 7px;
  padding: 7px; selection-background-color: {p['accent']};
}}
QPlainTextEdit:focus, QLineEdit:focus {{ border: 1px solid {p['accent']}; }}
QComboBox {{ background: {p['input']}; border: 1px solid {p['border']}; border-radius: 7px; padding: 5px 10px; }}
QComboBox QAbstractItemView {{ background: {p['card']}; border: 1px solid {p['border']}; }}
QCheckBox::indicator {{ width: 17px; height: 17px; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {p['border']}; border-radius: 5px; }}

QListWidget, QTreeWidget, QTableWidget {{
  background: {p['card']}; border: 1px solid {p['border']}; border-radius: 8px;
  outline: none;
}}
QListWidget::item {{ padding: 6px 8px; }}
QListWidget::item:selected {{ background: {p['card-hover']}; color: {p['text']}; }}
QHeaderView::section {{ background: {p['surface']}; border: none; border-bottom: 1px solid {p['border']}; padding: 6px; font-weight: 600; }}
QTableWidget {{ gridline-color: {p['border']}; }}

QToolButton#Disclosure {{ background: transparent; border: none; color: {p['dim']}; font-weight: 600; }}
QToolButton#Disclosure:hover {{ color: {p['text']}; }}

QMessageBox {{ background: {p['card']}; }}
QStatusBar {{ background: {p['surface']}; color: {p['dim']}; border-top: 1px solid {p['border']}; }}
QProgressBar {{ background: {p['input']}; border: 1px solid {p['border']}; border-radius: 6px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {p['accent']}; border-radius: 5px; }}
"""
