"""Dockad KIM-assistent med systemkontext, bilder och ägarens markeringar.

Assistenten är strikt rådgivande. Den kan läsa kanonisk state och lokala bilder
som ägaren uttryckligen bifogar, men den kan inte utföra, godkänna eller skicka
något. Alla authority-bärande åtgärder stannar i Command Centers vanliga vyer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...util import new_id
from ..widgets import selectable, vbox


class AssistantInput(QPlainTextEdit):
    """Multiline input that turns pasted or dropped image data into an attachment."""

    image_received = Signal(object, str)
    send_requested = Signal()

    def canInsertFromMimeData(self, source) -> bool:  # noqa: N802 (Qt naming)
        if source.hasImage():
            return True
        if any(url.isLocalFile() for url in source.urls()):
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source) -> None:  # noqa: N802 (Qt naming)
        image, name = self._image_from_mime(source)
        if image is not None:
            self.image_received.emit(image, name)
            return
        super().insertFromMimeData(source)

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if (
            event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.send_requested.emit()
            return
        super().keyPressEvent(event)

    @staticmethod
    def _image_from_mime(source) -> tuple[QImage | None, str]:
        if source.hasImage():
            data = source.imageData()
            if isinstance(data, QImage) and not data.isNull():
                return data, "inklistrad-bild.png"
            if isinstance(data, QPixmap) and not data.isNull():
                return data.toImage(), "inklistrad-bild.png"
        for url in source.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            image = QImage(str(path))
            if not image.isNull():
                return image, path.name
        return None, ""


class AnnotationCanvas(QWidget):
    """Image preview that stores numbered pointer positions as normalized data."""

    markers_changed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("AnnotationCanvas")
        self.setMinimumHeight(190)
        self._image = QImage()
        self._pixmap = QPixmap()
        self._name = ""
        self._markers: list[QPointF] = []
        self._marking = False

    def has_image(self) -> bool:
        return not self._image.isNull()

    def image_name(self) -> str:
        return self._name

    def set_image(self, image: QImage, name: str) -> None:
        self._image = image.convertToFormat(QImage.Format.Format_ARGB32)
        self._pixmap = QPixmap.fromImage(self._image)
        self._name = name or "bild.png"
        self._markers = []
        self.markers_changed.emit(0)
        self.update()

    def clear(self) -> None:
        self._image = QImage()
        self._pixmap = QPixmap()
        self._name = ""
        self._markers = []
        self._marking = False
        self.markers_changed.emit(0)
        self.update()

    def set_marking(self, enabled: bool) -> None:
        self._marking = bool(enabled and self.has_image())
        self.setCursor(
            Qt.CursorShape.CrossCursor if self._marking else Qt.CursorShape.ArrowCursor
        )
        self.update()

    def clear_markers(self) -> None:
        self._markers = []
        self.markers_changed.emit(0)
        self.update()

    def marker_metadata(self) -> list[dict[str, Any]]:
        return [
            {
                "number": index,
                "x-percent": round(point.x() * 100, 2),
                "y-percent": round(point.y() * 100, 2),
            }
            for index, point in enumerate(self._markers, start=1)
        ]

    def annotated_image(self) -> QImage:
        result = self._image.copy()
        if result.isNull() or not self._markers:
            return result
        painter = QPainter(result)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = max(16.0, min(result.width(), result.height()) * 0.035)
        for index, point in enumerate(self._markers, start=1):
            center = QPointF(point.x() * result.width(), point.y() * result.height())
            painter.setPen(QPen(QColor("#fffdf8"), max(2.0, radius * 0.16)))
            painter.setBrush(QColor("#d58f45"))
            painter.drawEllipse(center, radius, radius)
            font = painter.font()
            font.setBold(True)
            font.setPixelSize(max(12, int(radius)))
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(
                QRectF(
                    center.x() - radius,
                    center.y() - radius,
                    radius * 2,
                    radius * 2,
                ),
                Qt.AlignmentFlag.AlignCenter,
                str(index),
            )
        painter.end()
        return result

    def _image_rect(self) -> QRectF:
        if self._pixmap.isNull():
            return QRectF()
        size = self._pixmap.size()
        size.scale(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF(
            (self.width() - size.width()) / 2,
            (self.height() - size.height()) / 2,
            size.width(),
            size.height(),
        )

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(event.rect(), self.palette().base())
        image_rect = self._image_rect()
        if image_rect.isNull():
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Klistra in, dra in eller välj en bild",
            )
            return
        painter.drawPixmap(image_rect.toRect(), self._pixmap)
        if self._marking:
            painter.setPen(QPen(QColor("#d58f45"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(image_rect.adjusted(1, 1, -1, -1))
        radius = 15.0
        for index, point in enumerate(self._markers, start=1):
            center = QPointF(
                image_rect.left() + point.x() * image_rect.width(),
                image_rect.top() + point.y() * image_rect.height(),
            )
            painter.setPen(QPen(QColor("#fffdf8"), 3))
            painter.setBrush(QColor("#d58f45"))
            painter.drawEllipse(center, radius, radius)
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(
                QRectF(center.x() - radius, center.y() - radius, 30, 30),
                Qt.AlignmentFlag.AlignCenter,
                str(index),
            )

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if (
            not self._marking
            or event.button() != Qt.MouseButton.LeftButton
            or len(self._markers) >= 9
        ):
            return super().mousePressEvent(event)
        image_rect = self._image_rect()
        if not image_rect.contains(event.position()):
            return
        self._markers.append(
            QPointF(
                (event.position().x() - image_rect.left()) / image_rect.width(),
                (event.position().y() - image_rect.top()) / image_rect.height(),
            )
        )
        self.markers_changed.emit(len(self._markers))
        self.update()


class AssistantPanel(QWidget):
    """Persistent advisory conversation shown in the main window's right dock."""

    ACTION_LABELS = {
        "OPEN_RUN": "VISA KÖRNINGEN",
        "OPEN_DECISIONS": "VISA BESLUT",
        "OPEN_RESULTS": "VISA RESULTAT",
        "OPEN_ENGINES": "VISA AGENTER",
        "OPEN_SETTINGS": "VISA INSTÄLLNINGAR",
    }

    def __init__(self, app) -> None:
        super().__init__(app)
        self.app = app
        self.conversation: list[dict[str, str]] = []
        self._busy = False
        self._run_id: str | None = None
        self._thinking_card: QWidget | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(9)

        title_row = QHBoxLayout()
        title = QLabel("KIM-ASSISTENT")
        title.setObjectName("AssistantTitle")
        self.new_chat = QPushButton("NYTT SAMTAL")
        self.new_chat.setObjectName("Ghost")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self.new_chat)
        outer.addLayout(title_row)

        self.context_label = QLabel("")
        self.context_label.setObjectName("Dim")
        self.context_label.setWordWrap(True)
        self.context_label.setMinimumWidth(0)
        self.context_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        outer.addWidget(self.context_label)

        note = QLabel(
            "Rådgivande: assistenten förklarar och pekar på rätt vy, men "
            "utför eller godkänner aldrig något åt dig."
        )
        note.setObjectName("AssistantNotice")
        note.setWordWrap(True)
        note.setMinimumWidth(0)
        note.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        outer.addWidget(note)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.thread_host = QWidget()
        self.thread_host.setMinimumWidth(0)
        self.thread_host.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.thread_box = vbox(self.thread_host, margin=4, spacing=9)
        self.thread_box.addStretch(1)
        self.scroll.setWidget(self.thread_host)
        outer.addWidget(self.scroll, 1)

        self.attachment_frame = QFrame()
        self.attachment_frame.setObjectName("AssistantAttachment")
        attachment_box = QVBoxLayout(self.attachment_frame)
        attachment_box.setContentsMargins(8, 8, 8, 8)
        attachment_box.setSpacing(7)
        self.canvas = AnnotationCanvas()
        attachment_box.addWidget(self.canvas)
        attachment_controls = QGridLayout()
        attachment_controls.setContentsMargins(0, 0, 0, 0)
        attachment_controls.setHorizontalSpacing(7)
        attachment_controls.setVerticalSpacing(7)
        self.attachment_name = QLabel("")
        self.attachment_name.setObjectName("Dim")
        self.attachment_name.setWordWrap(True)
        self.attachment_name.setMinimumWidth(0)
        self.mark = QPushButton("MARKERA")
        self.mark.setCheckable(True)
        self.clear_marks = QPushButton("RENSA MARKERINGAR")
        self.remove_image = QPushButton("TA BORT BILD")
        for button in (self.mark, self.clear_marks, self.remove_image):
            button.setObjectName("AssistantCompactAction")
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
        attachment_controls.addWidget(self.attachment_name, 0, 0, 1, 2)
        attachment_controls.addWidget(self.mark, 1, 0)
        attachment_controls.addWidget(self.clear_marks, 1, 1)
        attachment_controls.addWidget(self.remove_image, 2, 0, 1, 2)
        attachment_controls.setColumnStretch(0, 1)
        attachment_controls.setColumnStretch(1, 1)
        attachment_box.addLayout(attachment_controls)
        self.attachment_frame.setVisible(False)
        outer.addWidget(self.attachment_frame)

        self.input = AssistantInput()
        self.input.setPlaceholderText(
            "Skriv eller klistra in en fråga. Du kan också klistra in eller dra in en bild …"
        )
        self.input.setMinimumHeight(82)
        self.input.setMaximumHeight(150)
        outer.addWidget(self.input)

        input_row = QGridLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setHorizontalSpacing(8)
        input_row.setVerticalSpacing(3)
        self.add_image = QPushButton("LÄGG TILL BILD")
        self.add_image.setObjectName("Ghost")
        self.ask = QPushButton("SKICKA")
        self.ask.setObjectName("Primary")
        input_hint = QLabel("Ctrl + Enter skickar")
        input_hint.setObjectName("Dim")
        input_row.addWidget(self.add_image, 0, 0)
        input_row.setColumnStretch(1, 1)
        input_row.addWidget(self.ask, 0, 2)
        input_row.addWidget(
            input_hint,
            1,
            0,
            1,
            3,
            Qt.AlignmentFlag.AlignRight,
        )
        outer.addLayout(input_row)

        self.ask.clicked.connect(self._send)
        self.input.send_requested.connect(self._send)
        self.input.image_received.connect(self._accept_image)
        self.add_image.clicked.connect(self._choose_image)
        self.mark.toggled.connect(self._toggle_marking)
        self.clear_marks.clicked.connect(self.canvas.clear_markers)
        self.remove_image.clicked.connect(self._remove_image)
        self.canvas.markers_changed.connect(self._markers_changed)
        self.new_chat.clicked.connect(self._clear_conversation)

    # ------------------------------------------------------------------ public

    def refresh_context(self) -> None:
        run_id, label = self.app.assistant_context()
        self._run_id = run_id
        self.context_label.setText(f"Kontext: {label}")

    def open_for_context(self, prefill: str = "") -> None:
        self.refresh_context()
        if prefill:
            self.input.setPlainText(prefill)
            cursor = self.input.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.input.setTextCursor(cursor)
        self.input.setFocus()

    # -------------------------------------------------------------- attachments

    def _choose_image(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Välj en bild",
            "",
            "Bilder (*.png *.jpg *.jpeg *.webp *.bmp);;Alla filer (*)",
        )
        if not path:
            return
        image = QImage(path)
        if image.isNull():
            self.app.toast("Filen kunde inte läsas som en bild.")
            return
        self._accept_image(image, Path(path).name)

    def _accept_image(self, image: QImage, name: str) -> None:
        if image.isNull():
            self.app.toast("Bilden kunde inte läsas.")
            return
        if image.width() * image.height() > 50_000_000:
            self.app.toast("Bilden är för stor. Välj en bild under 50 megapixlar.")
            return
        self.canvas.set_image(image, name)
        self.attachment_frame.setVisible(True)
        self.attachment_name.setText(f"{name} · redo att skickas")
        self.mark.setChecked(False)
        self.clear_marks.setEnabled(False)
        self.app.toast("Bilden är tillagd. Välj MARKERA för att peka ut en detalj.")

    def _toggle_marking(self, checked: bool) -> None:
        self.canvas.set_marking(checked)
        self.mark.setText("MARKERAR …" if checked else "MARKERA")
        if checked:
            self.app.toast("Klicka i bilden för att placera en numrerad markering.")

    def _markers_changed(self, count: int) -> None:
        self.clear_marks.setEnabled(count > 0)
        suffix = f" · {count} markering" + ("ar" if count != 1 else "") if count else ""
        self.attachment_name.setText(f"{self.canvas.image_name()} · redo att skickas{suffix}")

    def _remove_image(self) -> None:
        had_image = self.canvas.has_image()
        self.canvas.clear()
        self.mark.setChecked(False)
        self.attachment_frame.setVisible(False)
        if had_image:
            self.app.toast("Bilden togs bort från frågan.")

    def _export_attachment(self) -> tuple[dict[str, Any], QImage] | None:
        if not self.canvas.has_image():
            return None
        image = self.canvas.annotated_image()
        target = self.app.services.paths.assistant_attachments / f"{new_id('img')}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        if not image.save(str(target), "PNG"):
            raise OSError("KIM OS kunde inte spara den lokala bildbilagan.")
        return (
            {
                "type": "image",
                "path": str(target),
                "source-name": self.canvas.image_name(),
                "markers": self.canvas.marker_metadata(),
            },
            image,
        )

    # --------------------------------------------------------------- messages

    @staticmethod
    def _wrapping_label(text: str, object_name: str = "") -> QLabel:
        label = selectable(QLabel(text))
        if object_name:
            label.setObjectName(object_name)
        label.setWordWrap(True)
        label.setMinimumWidth(0)
        label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        return label

    def _message_card(self, who: str, text: str, *, tone: str = "assistant"):
        card = QFrame()
        card.setObjectName(
            {
                "user": "AssistantUserMessage",
                "error": "AssistantErrorMessage",
                "thinking": "AssistantThinkingMessage",
            }.get(tone, "AssistantBotMessage")
        )
        card.setMinimumWidth(0)
        card.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        box = QVBoxLayout(card)
        box.setContentsMargins(11, 9, 11, 9)
        box.setSpacing(6)
        role = QLabel(who.upper())
        role.setObjectName("AssistantRole")
        box.addWidget(role)
        body = self._wrapping_label(text, "AssistantMessageBody")
        box.addWidget(body)
        self.thread_box.insertWidget(self.thread_box.count() - 1, card)
        self._scroll_to_bottom()
        return card, box

    def _append_user(self, message: str, preview: QImage | None, marker_count: int) -> None:
        _card, box = self._message_card("Du", message, tone="user")
        if preview is not None:
            image_label = QLabel()
            image_label.setMinimumWidth(0)
            image_label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
            )
            pixmap = QPixmap.fromImage(preview)
            image_label.setPixmap(
                pixmap.scaled(
                    320,
                    190,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            image_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
            box.addWidget(image_label)
            detail = QLabel(
                "Bild bifogad"
                + (
                    f" · {marker_count} markering" + ("ar" if marker_count != 1 else "")
                    if marker_count
                    else ""
                )
            )
            detail.setObjectName("Dim")
            box.addWidget(detail)

    def _append_assistant(self, engine: str, result: dict[str, Any]) -> None:
        answer = str(result.get("answer", "")).strip()
        _card, box = self._message_card(f"KIM-assistent · {engine}", answer)
        steps = [str(item).strip() for item in result.get("steps", []) or [] if str(item).strip()]
        if steps:
            steps_title = QLabel("FÖRESLAGNA STEG")
            steps_title.setObjectName("AssistantRole")
            box.addWidget(steps_title)
            for index, step in enumerate(steps, start=1):
                line = self._wrapping_label(
                    f"{index}. {step}", "AssistantStep"
                )
                box.addWidget(line)

        actions = QGridLayout()
        actions.setObjectName("AssistantResponseActions")
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setHorizontalSpacing(6)
        actions.setVerticalSpacing(6)
        simpler = QPushButton("FÖRKLARA ENKLARE")
        simpler.clicked.connect(
            lambda: self._prefill("Förklara ditt senaste svar enklare och kortare.")
        )
        show_steps = QPushButton("VISA STEG")
        show_steps.clicked.connect(
            lambda: self._prefill("Visa exakt ett steg i taget och börja med steg 1.")
        )
        copy = QPushButton("KOPIERA")
        copy.clicked.connect(
            lambda: QApplication.clipboard().setText(
                answer
                + ("\n\n" + "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1)) if steps else "")
            )
        )
        for button in (simpler, show_steps, copy):
            button.setObjectName("AssistantCompactAction")
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
        actions.addWidget(simpler, 0, 0)
        actions.addWidget(show_steps, 0, 1)
        actions.addWidget(copy, 1, 0, 1, 2)
        actions.setColumnStretch(0, 1)
        actions.setColumnStretch(1, 1)
        box.addLayout(actions)

        navigation_actions = QGridLayout()
        navigation_actions.setObjectName("AssistantNavigationActions")
        navigation_actions.setContentsMargins(0, 0, 0, 0)
        navigation_actions.setHorizontalSpacing(6)
        navigation_actions.setVerticalSpacing(6)
        navigation_buttons: list[QPushButton] = []
        for action in result.get("suggested-actions", []) or []:
            action_id = str(action)
            label = self.ACTION_LABELS.get(action_id)
            if not label or (action_id == "OPEN_RUN" and not self._run_id):
                continue
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, value=action_id: self._navigate_action(value))
            navigation_buttons.append(button)
        if self._run_id and not navigation_buttons:
            show_run = QPushButton("VISA KÖRNINGEN")
            show_run.clicked.connect(lambda: self._navigate_action("OPEN_RUN"))
            navigation_buttons.append(show_run)
        if navigation_buttons:
            for index, button in enumerate(navigation_buttons):
                button.setObjectName("AssistantCompactAction")
                button.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
                )
                navigation_actions.addWidget(button, index // 2, index % 2)
            navigation_actions.setColumnStretch(0, 1)
            navigation_actions.setColumnStretch(1, 1)
            box.addLayout(navigation_actions)

    def _append_error(self, text: str) -> None:
        self._message_card("Kunde inte svara", text, tone="error")

    def _append_thinking(self) -> None:
        card, _box = self._message_card("KIM-assistent", "Arbetar med svaret …", tone="thinking")
        self._thinking_card = card

    def _remove_thinking(self) -> None:
        if self._thinking_card is None:
            return
        self.thread_box.removeWidget(self._thinking_card)
        self._thinking_card.deleteLater()
        self._thinking_card = None

    def _scroll_to_bottom(self) -> None:
        bar = self.scroll.verticalScrollBar()
        from PySide6.QtCore import QTimer

        QTimer.singleShot(30, lambda: bar.setValue(bar.maximum()))

    def _prefill(self, text: str) -> None:
        self.input.setPlainText(text)
        self.input.setFocus()
        cursor = self.input.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.input.setTextCursor(cursor)

    def _navigate_action(self, action: str) -> None:
        if action == "OPEN_RUN" and self._run_id:
            self.app.show_run(self._run_id)
            return
        target = {
            "OPEN_DECISIONS": "decisions",
            "OPEN_RESULTS": "results",
            "OPEN_ENGINES": "engines",
            "OPEN_SETTINGS": "settings",
        }.get(action)
        if target:
            self.app.navigate(target)

    def _clear_conversation(self) -> None:
        self.conversation = []
        self._remove_thinking()
        while self.thread_box.count() > 1:
            item = self.thread_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.input.clear()
        self._remove_image()
        self.input.setFocus()

    # ---------------------------------------------------------------- sending

    def _send(self) -> None:
        if self._busy:
            return
        message = self.input.toPlainText().strip()
        if not message and self.canvas.has_image():
            message = "Hjälp mig förstå det jag visar i bilden."
        if not message:
            self.app.toast("Skriv en fråga eller lägg till en bild.")
            self.input.setFocus()
            return

        try:
            exported = self._export_attachment()
        except OSError as exc:
            self._append_error(str(exc))
            return
        attachment = exported[0] if exported else None
        preview = exported[1] if exported else None
        marker_count = len(attachment["markers"]) if attachment else 0
        attachments = [attachment] if attachment else []

        self.input.clear()
        self._append_user(message, preview, marker_count)
        self._remove_image()
        self._busy = True
        self.ask.setEnabled(False)
        self.add_image.setEnabled(False)
        self._append_thinking()
        services = self.app.services
        run_id = self._run_id
        conversation = list(self.conversation)

        def finish() -> None:
            self._remove_thinking()
            self._busy = False
            self.ask.setEnabled(True)
            self.add_image.setEnabled(True)
            self.input.setFocus()

        def done(result: dict[str, Any]) -> None:
            finish()
            engine = str(result.get("engine-id", "assistent")).capitalize()
            answer = str(result.get("answer", "")).strip()
            self.conversation.append({"owner": message, "assistant": answer})
            self._append_assistant(engine, result)

        def failed(error_text: str, _technical: str) -> None:
            finish()
            self._append_error(f"Assistenten kunde inte svara: {error_text}")

        self.app.invoker.run(
            lambda: services.ask_bot(
                run_id,
                conversation,
                message,
                attachments=attachments,
            ),
            on_done=done,
            on_error=failed,
        )


# Transitional import name for any local extension that used the earlier dialog.
AssistantDialog = AssistantPanel
