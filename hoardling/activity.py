"""What the app is doing in the background: the bar above the status bar, and the Activity window (View > Activity)."""

import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

SHOWN = 500  # lines kept in the Activity window


def duration(seconds):
    seconds = max(0, round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


def time_left(done, total, seconds):
    """Roughly, or "" while it is too early to say."""
    if not done or seconds < 10:
        return ""
    left = seconds * (total - done) / done
    return "less than a minute left" if left < 60 else f"about {duration(round(left / 60) * 60).removesuffix(' 0 s')} left"


class Log:
    """The latest things done, added to by any thread."""

    def __init__(self):
        self.lines = deque(maxlen=SHOWN)  # (number, time, what, file)
        self.count = 0

    def add(self, what, file=""):
        self.count += 1
        self.lines.append((self.count, time.time(), what, str(file)))


class ActivityBar(QWidget):
    """A moving bar and a line saying what is going on. Hidden when nothing is."""

    details = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bar = QProgressBar(textVisible=False)
        self.bar.setFixedWidth(180)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setMinimumWidth(1)  # so that a long path doesn't widen the window
        button = QPushButton("Details…")
        button.setToolTip("See which files are being found and read, and how long it takes")
        button.clicked.connect(self.details)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.addWidget(self.bar)
        layout.addWidget(self.text, 1)
        layout.addWidget(button)
        self.hide()

    def show_state(self, text, done=0, total=0):
        """total=0: there's no telling how much is left, so the bar just moves."""
        if (self.bar.maximum(), self.bar.value()) != (total, done):
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        self.text.setText(text)


class ActivityDialog(QDialog):
    def __init__(self, log, state, parent=None):
        """state() returns the lines to show at the top."""
        super().__init__(parent)
        self.setWindowTitle("Activity")
        self.resize(820, 480)
        self.log, self.state = log, state
        self.seen = 0
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Time", "What", "Where"])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setAlternatingRowColors(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setColumnWidth(0, 90)
        self.list.setColumnWidth(1, 190)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self.list, 1)
        layout.addWidget(buttons)
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.update_now)

    def showEvent(self, event):
        super().showEvent(event)
        self.update_now()
        self.timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.timer.stop()

    def update_now(self):
        self.summary.setText("\n".join(self.state()))
        new = [line for line in list(self.log.lines) if line[0] > self.seen]
        if not new:
            return
        self.seen = new[-1][0]
        follow = self.list.verticalScrollBar().value() == 0  # unless scrolled down to read something
        items = []
        for _number, when, what, file in reversed(new):  # the newest at the top
            item = QTreeWidgetItem([time.strftime("%H:%M:%S", time.localtime(when)), what, file])
            item.setToolTip(2, file)
            items.append(item)
        self.list.insertTopLevelItems(0, items)
        while self.list.topLevelItemCount() > SHOWN:
            self.list.takeTopLevelItem(SHOWN)
        if follow:
            self.list.scrollToTop()


def scan_text(scan):
    """A ScanThread's progress in a line."""
    seconds = time.time() - scan.started
    text = f"Scanning {Path(scan.folder).name or scan.folder}: {scan.models:,} models found in {scan.searched:,} folders · {duration(seconds)}"
    current = scan.current.removeprefix(scan.folder).strip("/\\")  # the start of the path is known, and would hide the rest
    return f"{text} · {current}" if current else text


def index_text(indexer):
    """An IndexThread's progress in a line."""
    parts = [f"Reading files for search: {indexer.done:,} of {indexer.total:,}"]
    left = time_left(indexer.done, indexer.total, time.time() - indexer.started)
    return " · ".join(parts + [p for p in (left, Path(indexer.current).name) if p])
