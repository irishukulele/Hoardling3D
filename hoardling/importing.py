"""What to take from a folder: the window for choosing types of file, shown when adding one and from the sidebar's menu,
and the one with the folders inside it to ignore."""

import os
import threading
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
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hoardling.activity import duration
from hoardling.indexer import DOC_EXTS
from hoardling.library import FolderUnavailable, ScanStopped, scan_folder, subfolders
from hoardling.loader import SUPPORTED_EXTS
from hoardling.settings import TAB_STYLE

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

    def __init__(self, folders, parent=None, ignored=()):
        super().__init__(parent)
        self.folders, self.searched = folders, 0
        self.missing = []
        self.started = time.time()
        self._lock = threading.Lock()  # for what follows, which the window reads and changes
        self._ignored, self._skipped = tuple(ignored), set()  # directories; the ones it stayed out of because of that
        self._counts = Counter()  # type -> files, without those in ignored directories
        self._types = {}  # directory -> Counter of the types directly in it
        self._below = Counter()  # directory -> files in and below it
        self._found = {}  # folder -> (files, unreadable), for the folders that are done

    def run(self):
        for folder in self.folders:
            try:
                files, _docs, unreadable = scan_folder(
                    folder, self.isInterruptionRequested, self._listed, skip=self._skip, every=True
                )
            except FolderUnavailable:
                self.missing.append(folder)
            except ScanStopped:
                return
            else:
                self._found[folder] = (files, unreadable)

    def _ignored_above(self, path):
        return next((i for i in self._ignored if path == i or path.startswith(os.path.join(i, ""))), None)

    def _skip(self, path):
        with self._lock:
            above = self._ignored_above(path)
            if above:
                self._skipped.add(above)
            return above is not None

    def _listed(self, path, files, _docs, _unreadable):
        types = Counter(os.path.splitext(f[0])[1].lower() for f in files)
        with self._lock:
            self.searched += 1
            self._types[path] = types
            if not self._ignored_above(path):
                self._counts.update(types)
            while files and path not in self.folders and path != os.path.dirname(path):
                self._below[path] += len(files)
                path = os.path.dirname(path)

    def set_ignored(self, paths):
        """Stay out of these directories from now on, and don't count what was found in them."""
        with self._lock:
            self._ignored = tuple(paths)
            self._counts = Counter()
            for path, types in self._types.items():
                if not self._ignored_above(path):
                    self._counts.update(types)

    def counts(self):
        with self._lock:
            return self._counts.copy()

    def below(self):
        with self._lock:
            return self._below.copy()

    def not_looked_in(self):
        """Directories it stayed out of that aren't ignored any more."""
        with self._lock:
            return [s for s in self._skipped if not self._ignored_above(s)]

    def found(self):
        missed = self.not_looked_in()
        return {f: what for f, what in self._found.items() if not any(m.startswith(os.path.join(f, "")) for m in missed)}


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


class FolderTree(QTreeWidget):
    """The folders inside some folders, with check boxes for leaving them out. Those in `counts` are known, so they show
    at once; the others are added when the drive has answered, which can take a while on a busy network drive."""

    answered = Signal(str, object)  # directory, the directories in it (None if it can't be read)
    looking = Signal(bool)  # whether an answer is being waited for
    changed = Signal()  # which ones are ticked

    def __init__(self, roots, ignored, counts, what, parent=None):
        """counts: {directory: files in and below it}, and `what` those files are."""
        super().__init__(parent)
        self.roots, self.ticked, self.counts = roots, set(ignored), {}
        self._inside = defaultdict(set)  # directory -> the directories in it that are known
        self._asked, self._waiting = set(), 0
        self._items = {}
        self.setHeaderLabels(["Folder", what])
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.answered.connect(self._on_answer)
        self.itemExpanded.connect(lambda item: self._open(item.data(0, TYPE)))
        self.itemChanged.connect(self._on_change)
        if len(roots) > 1:
            for root in roots:
                item = QTreeWidgetItem([os.path.basename(root) or root])
                item.setData(0, TYPE, root)
                self.addTopLevelItem(item)
                self._items[root] = item
        self._know([*counts, *ignored])
        self.set_counts(counts)

    def start(self):
        for root in self.roots:
            self._open(root)
            if root in self._items:
                self._items[root].setExpanded(True)
        for path in sorted(self.ticked):  # show the ones that are ignored already
            above = []
            while (path := os.path.dirname(path)) not in self.roots and path != os.path.dirname(path):
                above.append(path)
            for path in reversed(above):
                self._open(path)
                self._items[path].setExpanded(True)

    def ignored(self):
        """The ticked folders, without those inside another one."""
        inside = [os.path.join(p, "") for p in self.ticked]
        return sorted(p for p in self.ticked if not p.startswith(tuple(inside)))

    def set_counts(self, counts):
        new, self.counts = counts.keys() - self.counts.keys(), counts
        self._know(new)
        for path in self._asked:
            self._fill(path)
        self.blockSignals(True)
        for path, item in self._items.items():
            item.setText(1, f"{counts[path]:,}" if counts.get(path) else "")
        self.blockSignals(False)

    def _know(self, paths):
        """Remember the directories, and the ones they are in."""
        for path in paths:
            while path not in self.roots and path != (parent := os.path.dirname(path)) and path not in self._inside[parent]:
                self._inside[parent].add(path)
                path = parent

    def _open(self, path):
        self._fill(path)
        if path in self._asked:
            return
        self._asked.add(path)
        self._waiting += 1
        self.looking.emit(True)

        def ask():
            found = subfolders(path)
            try:
                self.answered.emit(path, found)
            except RuntimeError:
                pass  # the window was closed in the meantime

        threading.Thread(target=ask, daemon=True).start()  # not waited for: a dead network drive may never answer

    def _on_answer(self, path, found):
        self._waiting -= 1
        self._inside[path].update(found or ())
        self._fill(path)
        self.looking.emit(self._waiting > 0)

    def _fill(self, path):
        parent = self._items.get(path) or self.invisibleRootItem()
        new = [p for p in self._inside[path] if p not in self._items]
        self.blockSignals(True)
        for child in new:
            count = self.counts.get(child, 0)
            item = QTreeWidgetItem([os.path.basename(child), f"{count:,}" if count else ""])
            item.setData(0, TYPE, child)
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setCheckState(0, Qt.CheckState.Checked if child in self.ticked else Qt.CheckState.Unchecked)
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            self._items[child] = item
        if new:
            # Put among the others by name, without losing what is selected or open.
            old = [parent.child(i) for i in range(parent.childCount())]
            there = {id(item) for item in old}
            for n, item in enumerate(sorted([*old, *(self._items[p] for p in new)], key=lambda i: i.text(0).lower())):
                if id(item) not in there:
                    parent.insertChild(n, item)
        if path in self._asked and not self._inside[path] and path in self._items:
            parent.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
        self.blockSignals(False)
        self.viewport().update()

    def _on_change(self, item, column):
        if column == 0:
            change = self.ticked.add if item.checkState(0) == Qt.CheckState.Checked else self.ticked.discard
            change(item.data(0, TYPE))
            self.changed.emit()


class ImportDialog(QDialog):
    """`before` is what was chosen for the folder earlier: {type: whether it is taken}."""

    def __init__(self, folders, before=None, parent=None, ignored=()):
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
        self.ok = buttons.addButton("Apply" if self.again else "Import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        types = QWidget()
        page = QVBoxLayout(types)
        page.addWidget(intro)
        page.addLayout(columns, 1)
        layout = QVBoxLayout(self)
        self.tree = self.tabs = None
        if self.again:  # the folders have a window of their own
            page.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(types, 1)
        else:
            self.tree = FolderTree(folders, ignored, {}, "Files")
            self.tree.changed.connect(self._on_folders)
            about = QLabel(
                "Tick the folders to leave out, such as a backup of a computer. They aren't looked through, which makes "
                "importing faster too. The insides of Mac apps are always left out."
            )
            about.setWordWrap(True)
            inside = QWidget()
            page = QVBoxLayout(inside)
            page.addWidget(about)
            page.addWidget(self.tree, 1)
            self.tabs = QTabWidget()
            self.tabs.setStyleSheet(TAB_STYLE)
            self.tabs.addTab(types, "File Types")
            self.tabs.addTab(inside, "Folders")
            self.tabs.currentChanged.connect(lambda _: self._show_folders())
            layout.addWidget(self.tabs, 1)
        layout.addLayout(progress)
        layout.addWidget(buttons)
        self.ok.setDefault(True)  # only works once it is in the window: before, Cancel became the default

        self.thread_ = ListThread(folders, self, ignored)
        self.timer = QTimer(self, interval=400)
        self.timer.timeout.connect(self.update_now)
        self.thread_.finished.connect(self.update_now)
        self.finished.connect(self._stop)
        self.thread_.start()
        self.timer.start()
        if self.tree:
            self.tree.start()
        self.update_now()

    def _on_folders(self):
        ignored = self.tree.ignored()
        self.thread_.set_ignored(ignored)
        self.tabs.setTabText(1, f"Folders ({len(ignored)} left out)" if ignored else "Folders")
        self.update_now()

    def _show_folders(self):
        if self.tree and self.tree.isVisible():
            self.tree.set_counts(self.thread_.below())

    def ignored(self, folder):
        """The folders inside this one that were ticked."""
        return [p for p in self.tree.ignored() if p.startswith(os.path.join(folder, ""))] if self.tree else []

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
        return {ext: self.takes(ext) for ext in PRINTABLE | self.take.keys() | self.thread_.counts().keys()}

    def found(self):
        """folder -> (files, unreadable), for the folders it got all the way through."""
        return self.thread_.found()

    def update_now(self, keep=()):
        thread = self.thread_
        counts, done = thread.counts(), thread.isFinished()
        self._show_folders()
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
        if thread.not_looked_in():
            text += " The folders you put back are looked through when you import."
        if thread.missing:
            text += " Empty or can't be read: " + ", ".join(Path(f).name or f for f in thread.missing) + "."
        self.status.setText(text)

    def _stop(self):
        self.timer.stop()
        self.thread_.requestInterruption()
        self.thread_.wait()


class IgnoredDialog(QDialog):
    """Tick the folders inside a library folder to leave out."""

    def __init__(self, folder, ignored, counts, parent=None):
        """counts: {directory: models in and below it}"""
        super().__init__(parent)
        self.setWindowTitle(f"Ignored folders in “{Path(folder).name or folder}”")
        self.resize(640, 520)
        intro = QLabel(
            "Tick the folders to ignore. Nothing in them is added to your library. The files themselves aren't touched, and "
            "tags come back if you stop ignoring a folder. The insides of Mac apps are always left out."
        )
        intro.setWordWrap(True)
        self.tree = FolderTree([folder], ignored, counts, "Models")
        self.ignored = self.tree.ignored
        self.status = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.status)
        layout.addWidget(buttons)
        self.ok.setDefault(True)  # once it is in the window, as above
        self.tree.looking.connect(lambda on: self.status.setText("Looking for folders without models…" if on else ""))
        self.tree.start()
