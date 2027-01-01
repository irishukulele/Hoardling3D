"""The window for choosing which types of file to take from a folder: shown when adding one, and from the sidebar's menu."""

import os
import time
from collections import Counter, defaultdict
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from hoardling.activity import duration
from hoardling.indexer import DOC_EXTS
from hoardling.library import FolderUnavailable, ScanStopped, scan_folder
from hoardling.loader import SUPPORTED_EXTS

# Made for printing, but not something the app can draw.
PRINT_ONLY = {
    ".chitubox": "Chitubox project",
    ".ctb": "Sliced for a resin printer",
    ".cbddlp": "Sliced for a resin printer",
    ".photon": "Sliced for a resin printer",
    ".photons": "Sliced for a resin printer",
    ".pws": "Sliced for a resin printer",
    ".pwmo": "Sliced for a resin printer",
    ".pwmx": "Sliced for a resin printer",
    ".phz": "Sliced for a resin printer",
    ".goo": "Sliced for a resin printer",
    ".sl1": "Sliced for a resin printer",
    ".sl1s": "Sliced for a resin printer",
    ".lys": "Lychee project",
    ".lyt": "Lychee project",
    ".form": "PreForm project",
    ".amf": "AMF model",
    ".gco": "G-code",
    ".x3g": "Sliced for a MakerBot",
    ".makerbot": "Sliced for a MakerBot",
    ".ufp": "Sliced for an UltiMaker",
}
WHAT = PRINT_ONLY | {
    ".stl": "3D model",
    ".3mf": "3D model or print project",
    ".obj": "3D model",
    ".ply": "3D model",
    ".off": "3D model",
    ".glb": "3D model",
    ".gltf": "3D model",
    ".step": "CAD model",
    ".stp": "CAD model",
    ".gcode": "Sliced, ready to print",
    ".bgcode": "Sliced, ready to print",
    ".f3d": "Fusion design",
    ".blend": "Blender file",
    ".scad": "OpenSCAD script",
    ".fcstd": "FreeCAD design",
    ".skp": "SketchUp model",
    ".3dm": "Rhino model",
    ".sldprt": "SolidWorks part",
    ".dxf": "Drawing",
    ".svg": "Drawing",
    ".jpg": "Picture",
    ".jpeg": "Picture",
    ".png": "Picture",
    ".gif": "Picture",
    ".webp": "Picture",
    ".zip": "Archive",
    ".rar": "Archive",
    ".7z": "Archive",
    ".mp4": "Video",
    ".mov": "Video",
    "": "No file type",
}
PRINTABLE = SUPPORTED_EXTS | PRINT_ONLY.keys()
TYPE = Qt.ItemDataRole.UserRole


def describe(ext):
    return "Document, used for search" if ext in DOC_EXTS else WHAT.get(ext, "")


class ListThread(QThread):
    """Looks for every kind of file in the folders. What it finds can be imported without looking again."""

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = folders
        self.counts, self.searched = Counter(), 0
        self.found = {}  # folder -> (files, unreadable), for the folders that are done
        self.missing = []
        self.started = time.time()

    def run(self):
        for folder in self.folders:
            try:
                files, _docs, unreadable = scan_folder(folder, self.isInterruptionRequested, self._listed, every=True)
            except FolderUnavailable:
                self.missing.append(folder)
            except ScanStopped:
                return
            else:
                self.found[folder] = (files, unreadable)

    def _listed(self, _path, files, _docs, _unreadable):
        self.searched += 1
        self.counts.update([os.path.splitext(f[0])[1].lower() for f in files])


class TypeList(QTreeWidget):
    """One of the two columns. Types dragged onto it are handed over by name; the window moves them."""

    dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderLabels(["Type", "What it is", "Files"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

    def chosen(self):
        return [i.data(0, TYPE) for i in self.selectedItems()]

    def _from_other(self, event):
        source = event.source()
        return isinstance(source, TypeList) and source is not self and source.window() is self.window()

    def dragEnterEvent(self, event):
        event.setAccepted(self._from_other(event))

    def dragMoveEvent(self, event):
        event.setAccepted(self._from_other(event))

    def dropEvent(self, event):
        if self._from_other(event):
            # As a copy: the window moves the types itself, so the list they came from mustn't delete anything.
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.dropped.emit(event.source().chosen())

    def show_types(self, counts, keep):
        """The types with their numbers of files, most first, with those in `keep` selected."""
        top = self.verticalScrollBar().value()
        self.clear()
        for ext, count in sorted(counts.items(), key=lambda c: (-c[1], c[0])):
            item = QTreeWidgetItem([ext or "(none)", describe(ext), f"{count:,}"])
            item.setData(0, TYPE, ext)
            item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setToolTip(1, describe(ext))
            self.addTopLevelItem(item)
            if ext in keep:
                index = self.indexFromItem(item)
                flags = QItemSelectionModel.SelectionFlag
                self.selectionModel().select(index, flags.Select | flags.Rows)
        self.verticalScrollBar().setValue(top)


class ImportDialog(QDialog):
    """`before` is what was chosen for the folder earlier: {type: whether it is taken}."""

    def __init__(self, folders, before=None, parent=None):
        super().__init__(parent)
        self.again = before is not None
        what = f"“{Path(folders[0]).name or folders[0]}”" if len(folders) == 1 else f"{len(folders)} folders"
        self.setWindowTitle(f"File types in {what}" if self.again else f"Import {what}")
        self.resize(900, 520)
        # A folder that was added before keeps what it has; for a new one, take everything made for printing.
        self._usual = SUPPORTED_EXTS if self.again else PRINTABLE
        self.take = dict(before or {})
        self._shown = None

        intro = QLabel(
            "Choose which types of file go into your library. Move them with the arrows, drag them across, or "
            "double-click. Your files stay where they are."
        )
        intro.setWordWrap(True)
        self.left, self.right = TypeList(), TypeList()
        self.to_right, self.to_left = self._arrow("→", "Add to the library"), self._arrow("←", "Leave out")
        arrows = QVBoxLayout()
        arrows.addStretch()
        arrows.addWidget(self.to_right)
        arrows.addWidget(self.to_left)
        arrows.addStretch()
        columns = QGridLayout()
        columns.addWidget(QLabel("<b>Leave out</b> – probably not printable"), 0, 0)
        columns.addWidget(QLabel("<b>Add to the library</b> – printable"), 0, 2)
        columns.addWidget(self.left, 1, 0)
        columns.addLayout(arrows, 1, 1)
        columns.addWidget(self.right, 1, 2)
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(2, 1)

        for this, other, button, add in ((self.left, self.right, self.to_right, True), (self.right, self.left, self.to_left, False)):
            button.clicked.connect(lambda _=False, t=this, a=add: self.move_types(t.chosen(), a))
            this.itemDoubleClicked.connect(lambda item, _column, a=add: self.move_types([item.data(0, TYPE)], a))
            this.itemSelectionChanged.connect(lambda t=this, b=button: b.setEnabled(bool(t.selectedItems())))
            other.dropped.connect(lambda types, a=add: self.move_types(types, a))
            button.setEnabled(False)

        self.bar = QProgressBar(textVisible=False)
        self.bar.setRange(0, 0)
        self.bar.setFixedWidth(120)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        progress = QHBoxLayout()
        progress.addWidget(self.bar)
        progress.addWidget(self.status, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.addButton("Save" if self.again else "Import", QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(columns, 1)
        layout.addLayout(progress)
        layout.addWidget(buttons)

        self.thread_ = ListThread(folders, self)
        self.timer = QTimer(self, interval=400)
        self.timer.timeout.connect(self.update_now)
        self.thread_.finished.connect(self.update_now)
        self.finished.connect(self._stop)
        self.thread_.start()
        self.timer.start()
        self.update_now()

    def _arrow(self, text, tip):
        button = QToolButton(text=text, toolTip=tip)
        button.setAccessibleName(tip)
        button.setFixedSize(40, 32)
        return button

    def takes(self, ext):
        return self.take.get(ext, ext in self._usual)

    def move_types(self, types, add):
        for ext in types:
            self.take[ext] = add
        self._shown = None
        self.update_now(keep=types)

    def choices(self):
        """{type: whether to take it}, for every type found, known or moved."""
        return {ext: self.takes(ext) for ext in PRINTABLE | self.take.keys() | self.thread_.counts.copy().keys()}

    def found(self):
        """folder -> (files, unreadable), for the folders it got all the way through."""
        return dict(self.thread_.found)

    def update_now(self, keep=()):
        thread = self.thread_
        counts, done = thread.counts.copy(), thread.isFinished()
        if counts != self._shown:
            self._shown = counts
            sides = defaultdict(dict)
            for ext, count in counts.items():
                sides[self.takes(ext)][ext] = count
            self.left.show_types(sides[False], set(keep) or set(self.left.chosen()))
            self.right.show_types(sides[True], set(keep) or set(self.right.chosen()))
        number = f"{sum(counts.values()):,} files in {thread.searched:,} folders"
        if not done:
            self.status.setText(
                f"Looking through it: {number} · {duration(time.time() - thread.started)}. You don't have to wait: types "
                "found later go on the side where they usually belong."
            )
            return
        self.timer.stop()
        self.bar.hide()
        text = f"Found {number}." if counts else "No files found."
        if thread.missing:
            text += " Empty or can't be read: " + ", ".join(Path(f).name or f for f in thread.missing) + "."
        self.status.setText(text)

    def _stop(self):
        self.timer.stop()
        self.thread_.requestInterruption()
        self.thread_.wait()
