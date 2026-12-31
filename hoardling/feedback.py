"""Support links, and the window for reporting a bug or asking for a feature.

Reports go to the project's GitHub issues. The app has no GitHub account of its own to post with (and
GitHub's API cannot upload pictures), so the window gathers the report, then opens GitHub's "New issue"
page with it filled in and puts the screenshot on the clipboard, ready to paste into the page.
"""

import platform
from urllib.parse import urlencode

from PySide6.QtCore import Qt, QUrl, Signal, qVersion
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hoardling import __version__

GITHUB_REPO = "irishukulele/Hoardling3D"
REPO_URL = f"https://github.com/{GITHUB_REPO}"
NEW_ISSUE_URL = f"{REPO_URL}/issues/new"

VENMO_USERNAME = "irishukulele"
COFFEE_URL = f"https://venmo.com/u/{VENMO_USERNAME}"
COFFEE_TEXT = "☕ Buy Me a Coffee"

# What each kind of report is called, the label it gets on GitHub, and the prompt for its description.
KINDS = {
    "Bug report": ("bug", "Bug", "What happened, and what did you expect? Steps to make it happen again help a lot."),
    "Feature request": ("enhancement", "Feature", "What would you like Hoardling3D to do, and what would you use it for?"),
}
MAX_URL_BODY = 6000  # GitHub refuses very long links; the description is cut to fit
SCREENSHOT_NOTE = "<!-- Screenshot: click here and paste (Ctrl+V, or ⌘V on a Mac) -->"
PREVIEW_HEIGHT = 150  # the screenshot box; the picture is scaled to fit inside it
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)"


def system_info():
    return (
        f"Hoardling3D {__version__} · {platform.system()} {platform.release()} ({platform.machine()})"
        f" · Python {platform.python_version()} · Qt {qVersion()}"
    )


def issue_url(kind, title, description, include_system=True, has_screenshot=False):
    """GitHub's New issue page with the report filled in."""
    label, prefix, _prompt = KINDS[kind]
    description = description.strip()
    if len(description) > MAX_URL_BODY:
        description = description[:MAX_URL_BODY].rsplit(" ", 1)[0] + " …"
    parts = [description or "_No description given._"]
    if has_screenshot:
        parts.append(f"### Screenshot\n\n{SCREENSHOT_NOTE}\n")
    if include_system:
        parts.append(f"---\n{system_info()}")
    query = urlencode({"title": f"[{prefix}] {title.strip()}", "body": "\n\n".join(parts), "labels": label})
    return f"{NEW_ISSUE_URL}?{query}"


def _image_from_mime(mime):
    """A picture from the clipboard or a drop: image data, or an image file (e.g. dragged from Finder)."""
    if mime.hasImage():
        image = QImage(mime.imageData())
        if not image.isNull():
            return image
    for url in mime.urls() if mime.hasUrls() else []:
        if url.isLocalFile():
            image = QImage(url.toLocalFile())
            if not image.isNull():
                return image
    return None


class DescriptionEdit(QPlainTextEdit):
    """The description box. Pasting or dropping a picture here attaches it as the screenshot."""

    imagePasted = Signal(QImage)

    def canInsertFromMimeData(self, source):
        return _image_from_mime(source) is not None or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        image = _image_from_mime(source)
        if image is not None:
            self.imagePasted.emit(image)
        else:
            super().insertFromMimeData(source)


class ScreenshotBox(QLabel):
    """Shows the attached screenshot, or how to add one. Accepts dropped pictures."""

    imageDropped = Signal(QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # No word wrap: a wrapping label sizes itself by its text even while it shows a picture.
        self.setFixedHeight(PREVIEW_HEIGHT)
        self.setAcceptDrops(True)
        self.setStyleSheet("QLabel { border: 2px dashed #b8bcc6; border-radius: 8px; padding: 8px; }")

    def dragEnterEvent(self, event):
        if _image_from_mime(event.mimeData()) is not None:
            event.acceptProposedAction()

    def dropEvent(self, event):
        image = _image_from_mime(event.mimeData())
        if image is not None:
            self.imageDropped.emit(image)
            event.acceptProposedAction()


def fade(label):
    """Make a label's text secondary: its usual colour, partly see-through, so it's readable in light and dark."""
    effect = QGraphicsOpacityEffect(label)
    effect.setOpacity(0.7)
    label.setGraphicsEffect(effect)


class FeedbackDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Report a Bug or Request a Feature")
        self.setMinimumWidth(560)
        self.screenshot = None  # QImage

        self.kind = QComboBox()
        self.kind.addItems(KINDS)
        self.title = QLineEdit(placeholderText="A short summary")
        self.description = DescriptionEdit()
        self.description.setMinimumHeight(140)
        self.description.imagePasted.connect(self.set_screenshot)

        paste_key = QKeySequence(QKeySequence.StandardKey.Paste).toString(QKeySequence.SequenceFormat.NativeText)
        self._empty_text = f"Paste a screenshot ({paste_key}), drag a picture here, or choose a file."
        self.preview = ScreenshotBox()
        self.preview.imageDropped.connect(self.set_screenshot)
        self.paste_button = QPushButton("Paste Screenshot")
        self.paste_button.clicked.connect(self.paste_screenshot)
        self.choose_button = QPushButton("Choose File…")
        self.choose_button.clicked.connect(self.choose_screenshot)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(lambda: self.set_screenshot(None))
        shot_buttons = QHBoxLayout()
        for button in (self.paste_button, self.choose_button, self.remove_button):
            shot_buttons.addWidget(button)
        shot_buttons.addStretch()
        shot_area = QWidget()  # the box with its buttons underneath
        shot = QVBoxLayout(shot_area)
        shot.setContentsMargins(0, 0, 0, 0)
        shot.setSpacing(8)
        shot.addWidget(self.preview)
        shot.addLayout(shot_buttons)
        # Paste anywhere in the window attaches a copied screenshot. The text boxes keep their own
        # paste (they claim the key first); pasting a picture into the description attaches it too.
        QShortcut(
            QKeySequence.StandardKey.Paste, self, self.paste_screenshot,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )

        self.include_system = QCheckBox("Include app version and system details")
        self.include_system.setChecked(True)
        details = QLabel(system_info())
        details.setWordWrap(True)
        details.setStyleSheet("font-size: 11px; margin-left: 22px;")
        fade(details)
        self.include_system.toggled.connect(details.setEnabled)

        form = QFormLayout()
        form.addRow("Type", self.kind)
        form.addRow("Title", self.title)
        form.addRow("Description", self.description)
        form.addRow("Screenshot", shot_area)

        note = QLabel(
            "Continue opens GitHub in your browser with this filled in. You'll need a free GitHub account to "
            "submit it. A screenshot is copied to the clipboard: paste it into the page."
        )
        note.setWordWrap(True)
        fade(note)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.submit = self.buttons.addButton("Continue on GitHub", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.send)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.include_system)
        layout.addWidget(details)
        layout.addWidget(note)
        layout.addWidget(self.buttons)

        self.kind.currentTextChanged.connect(self._update)
        self.title.textChanged.connect(self._update)
        self.set_screenshot(None)
        self._update()

    def showEvent(self, event):
        # Qt works out a window's minimum height without the wrapped text lines at its real width,
        # which let a small screen squeeze the window until the buttons covered the screenshot box.
        self.setMinimumHeight(self.layout().totalHeightForWidth(self.width()))
        super().showEvent(event)

    def _update(self):
        self.description.setPlaceholderText(KINDS[self.kind.currentText()][2])
        self.submit.setEnabled(bool(self.title.text().strip()))

    def set_screenshot(self, image):
        self.screenshot = image if image is not None and not image.isNull() else None
        if self.screenshot is None:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(self._empty_text)
        else:
            pm = QPixmap.fromImage(self.screenshot)
            ratio = self.devicePixelRatioF()
            inside = PREVIEW_HEIGHT - 24  # less the border and padding
            pm = pm.scaled(
                round(inside * 3 * ratio), round(inside * ratio),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            pm.setDevicePixelRatio(ratio)
            self.preview.setPixmap(pm)
        self.remove_button.setEnabled(self.screenshot is not None)

    def paste_screenshot(self):
        image = _image_from_mime(QGuiApplication.clipboard().mimeData())
        if image is None:
            self._tell("No Screenshot", "There's no picture on the clipboard. Copy a screenshot first.")
            return
        self.set_screenshot(image)

    def choose_screenshot(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a Screenshot", "", IMAGE_FILTER)
        if path:
            self.set_screenshot(QImage(path))

    def _tell(self, title, text):
        box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok, self)
        box.exec()

    def url(self):
        return issue_url(
            self.kind.currentText(),
            self.title.text(),
            self.description.toPlainText(),
            include_system=self.include_system.isChecked(),
            has_screenshot=self.screenshot is not None,
        )

    def send(self):
        if not self.title.text().strip():
            return
        if self.screenshot is not None:
            QGuiApplication.clipboard().setImage(self.screenshot)
        QDesktopServices.openUrl(QUrl(self.url()))
        if self.screenshot is not None:
            self._tell(
                "Paste Your Screenshot",
                "GitHub is opening in your browser. Your screenshot is on the clipboard: click in the "
                "description where it says \u201cScreenshot\u201d and paste it, then click Create.",
            )
        self.accept()


def open_source_page():
    QDesktopServices.openUrl(QUrl(REPO_URL))


def buy_coffee():
    QDesktopServices.openUrl(QUrl(COFFEE_URL))
