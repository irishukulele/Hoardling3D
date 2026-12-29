"""Hoardling3D main window."""

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_API", "pyside6")

from PySide6.QtCore import QAbstractListModel, QModelIndex, QSettings, QSize, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from hoardling import __version__
from hoardling.library import SORTS, Library, ScanThread
from hoardling.loader import mesh_stats
from hoardling.thumbnails import ThumbnailManager
from hoardling.viewer import ModelViewer

APP_NAME = "Hoardling3D"
TYPE_FILTERS = {
    "All types": None,
    "STL": ["stl"],
    "3MF": ["3mf"],
    "OBJ": ["obj"],
    "STEP": ["step", "stp"],
    "Other": ["ply", "off", "glb", "gltf"],
}
ALL_MODELS, FAVORITES = "__all__", "__favorites__"
ICON_SIZE = 160


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def placeholder(text):
    pm = QPixmap(ICON_SIZE, ICON_SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(QColor("#8a8a92"))
    p.drawRoundedRect(8, 8, ICON_SIZE - 16, ICON_SIZE - 16, 12, 12)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pm


def reveal_in_file_manager(path):
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", path])
    elif sys.platform == "win32":
        subprocess.run(["explorer", "/select,", path])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


class ModelGrid(QAbstractListModel):
    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.rows = []
        self._index_of = {}
        self._loading = placeholder("Rendering…")
        self._broken = placeholder("No preview")

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self._index_of = {r["path"]: i for i, r in enumerate(rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row["name"]
        if role == Qt.ItemDataRole.DecorationRole:
            pm = self.thumbs.pixmap(row)
            if pm is not None:
                return pm
            return self._broken if self.thumbs.failed(row["path"]) else self._loading
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{row['name']}.{row['ext']}\n{row['path']}"
        if role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def refresh_path(self, path, **fields):
        i = self._index_of.get(path)
        if i is not None:
            self.rows[i].update(fields)
            idx = self.index(i)
            self.dataChanged.emit(idx, idx)

    def row_at(self, index):
        return self.rows[index.row()] if index.isValid() else None


class DetailsPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.row = None
        self.name = QLabel(wordWrap=True)
        self.name.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.kind, self.size, self.dims, self.tris = QLabel(), QLabel(), QLabel(), QLabel()
        self.folder = QLabel(wordWrap=True)
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.tags = QLineEdit(placeholderText="e.g. dragon, gift, PETG")
        self.favorite = QCheckBox("★ Favorite")
        self.reveal = QPushButton("Show in Finder" if sys.platform == "darwin" else "Show in folder")
        self.open = QPushButton("Open in slicer / default app")

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("Type", self.kind)
        form.addRow("File size", self.size)
        form.addRow("Dimensions", self.dims)
        form.addRow("Triangles", self.tris)
        form.addRow("Location", self.folder)
        form.addRow("Tags", self.tags)

        buttons = QHBoxLayout()
        buttons.addWidget(self.reveal)
        buttons.addWidget(self.open)

        layout = QVBoxLayout(self)
        layout.addWidget(self.name)
        layout.addLayout(form)
        layout.addWidget(self.favorite)
        layout.addLayout(buttons)
        layout.addStretch()
        self.show_row(None)

    def show_row(self, row):
        self.row = row
        for w in (self.tags, self.favorite, self.reveal, self.open):
            w.setEnabled(row is not None)
        if row is None:
            self.name.setText("No model selected")
            for w in (self.kind, self.size, self.dims, self.tris, self.folder):
                w.setText("—")
            self.tags.clear()
            self.favorite.setChecked(False)
            return
        self.name.setText(row["name"])
        self.kind.setText(row["ext"].upper())
        self.size.setText(human_size(row["size"]))
        if row.get("dx") is not None:
            self.dims.setText(f"{row['dx']:.1f} × {row['dy']:.1f} × {row['dz']:.1f} mm")
            self.tris.setText(f"{row['tris']:,}")
        else:
            self.dims.setText("…")
            self.tris.setText("…")
        self.folder.setText(str(Path(row["path"]).parent))
        self.tags.setText(row["tags"])
        self.favorite.blockSignals(True)
        self.favorite.setChecked(bool(row["favorite"]))
        self.favorite.blockSignals(False)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)

        data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
        cache_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))
        self.library = Library(data_dir / "library.sqlite3")
        self.thumbs = ThumbnailManager(cache_dir / "thumbnails", ICON_SIZE, self)
        self.thumbs.ready.connect(self._on_thumbnail)
        self.scan_thread = None
        self._scan_queue = []

        self._build_toolbar()
        self._build_body()
        self._build_status()

        self.search_timer = QTimer(self, singleShot=True, interval=200)
        self.search_timer.timeout.connect(self.refresh)
        self.status_timer = QTimer(self, interval=500)
        self.status_timer.timeout.connect(self._update_status)
        self.status_timer.start()

        settings = QSettings()
        if settings.value("geometry"):
            self.restoreGeometry(settings.value("geometry"))
        else:
            self.resize(1400, 860)

        self._reload_sidebar()
        self.refresh()
        if self.library.folders():
            self.rescan()

    # ---- layout ----

    def _build_toolbar(self):
        tb = QToolBar("Main", movable=False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)

        add = QAction("＋ Add Folder", self)
        add.triggered.connect(self.choose_folder)
        tb.addAction(add)
        rescan = QAction("⟳ Rescan", self)
        rescan.triggered.connect(self.rescan)
        tb.addAction(rescan)
        tb.addSeparator()

        self.search = QLineEdit(placeholderText="Search names, tags, folders…", clearButtonEnabled=True)
        self.search.setMinimumWidth(320)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        tb.addWidget(self.search)

        self.type_filter = QComboBox()
        self.type_filter.addItems(TYPE_FILTERS)
        self.type_filter.currentTextChanged.connect(self.refresh)
        tb.addWidget(self.type_filter)

        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.currentTextChanged.connect(self.refresh)
        tb.addWidget(self.sort)

    def _build_body(self):
        self.sidebar = QListWidget()
        self.sidebar.setMinimumWidth(180)
        self.sidebar.currentItemChanged.connect(lambda *_: self.refresh())
        self.sidebar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sidebar.customContextMenuRequested.connect(self._sidebar_menu)

        self.grid_model = ModelGrid(self.thumbs, self)
        self.grid = QListView()
        self.grid.setModel(self.grid_model)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.grid.setGridSize(QSize(ICON_SIZE + 30, ICON_SIZE + 44))
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        self.grid.selectionModel().currentChanged.connect(self._on_select)
        self.grid.doubleClicked.connect(self._open_current)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)

        self.empty = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.empty.setStyleSheet("font-size: 18px; color: #8a8a92; padding: 40px;")
        self.center = QStackedWidget()
        self.center.addWidget(self.grid)
        self.center.addWidget(self.empty)

        self.viewer = ModelViewer()
        self.viewer.meshLoaded.connect(self._on_mesh_loaded)
        self.details = DetailsPanel()
        self.details.tags.editingFinished.connect(self._save_tags)
        self.details.favorite.toggled.connect(self._save_favorite)
        self.details.reveal.clicked.connect(lambda: self.details.row and reveal_in_file_manager(self.details.row["path"]))
        self.details.open.clicked.connect(self._open_current)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.viewer)
        right.addWidget(self.details)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 1)

        main = QSplitter()
        main.addWidget(self.sidebar)
        main.addWidget(self.center)
        main.addWidget(right)
        main.setStretchFactor(1, 3)
        main.setStretchFactor(2, 2)
        main.setSizes([200, 700, 500])
        self.setCentralWidget(main)

    def _build_status(self):
        self.status_label = QLabel()
        self.statusBar().addWidget(self.status_label)
        self.statusBar().addPermanentWidget(QLabel(f"{APP_NAME} {__version__}"))

    def _reload_sidebar(self):
        current = self.sidebar.currentItem().data(Qt.ItemDataRole.UserRole) if self.sidebar.currentItem() else ALL_MODELS
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        for label, key in [("All models", ALL_MODELS), ("★ Favorites", FAVORITES)]:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.sidebar.addItem(item)
        for folder in self.library.folders():
            item = QListWidgetItem("📁 " + Path(folder).name)
            item.setToolTip(folder)
            item.setData(Qt.ItemDataRole.UserRole, folder)
            self.sidebar.addItem(item)
        for i in range(self.sidebar.count()):
            if self.sidebar.item(i).data(Qt.ItemDataRole.UserRole) == current:
                self.sidebar.setCurrentRow(i)
                break
        else:
            self.sidebar.setCurrentRow(0)
        self.sidebar.blockSignals(False)

    # ---- library ----

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of 3D models")
        if folder:
            self.add_folder(folder)

    def add_folder(self, folder):
        self.library.add_folder(folder)
        self._reload_sidebar()
        self.rescan([folder])

    def rescan(self, folders=None):
        for folder in folders or self.library.folders():
            if folder not in self._scan_queue:
                self._scan_queue.append(folder)
        if self.scan_thread and self.scan_thread.isRunning():
            return  # picked up when the current scan finishes
        self.scan_thread = ScanThread(self._scan_queue, self)
        self._scan_queue = []
        self.scan_thread.scanned.connect(self._on_scanned)
        self.scan_thread.finished.connect(self._on_scan_finished)
        self.scan_thread.start()

    def _on_scan_finished(self):
        self.refresh()
        if self._scan_queue:
            self.rescan(list(self._scan_queue))

    def _on_scanned(self, folder, files):
        if folder not in self.library.folders():
            return  # removed while scanning
        self.library.sync_folder(folder, files)
        self.refresh()

    def refresh(self):
        key = self.sidebar.currentItem().data(Qt.ItemDataRole.UserRole) if self.sidebar.currentItem() else ALL_MODELS
        rows = self.library.search(
            text=self.search.text(),
            ext=TYPE_FILTERS[self.type_filter.currentText()],
            folder=None if key in (ALL_MODELS, FAVORITES) else key,
            favorites=key == FAVORITES,
            sort=self.sort.currentText(),
        )
        selected = self.details.row["path"] if self.details.row else None
        self.grid_model.set_rows(rows)

        if rows:
            self.center.setCurrentWidget(self.grid)
        else:
            self.center.setCurrentWidget(self.empty)
            if not self.library.folders():
                self.empty.setText("🐉\n\nYour Hoardling is hungry.\n\nClick “＋ Add Folder” (or drag a folder here)\nto feed it your 3D models.")
            elif self.scan_thread and self.scan_thread.isRunning():
                self.empty.setText("🐉\n\nYour Hoardling is gathering treasure…")
            else:
                self.empty.setText("🐉\n\nNothing in the hoard matches that.")

        index = self.grid_model._index_of.get(selected)
        if index is not None:
            self.grid.setCurrentIndex(self.grid_model.index(index))
        else:
            self.details.show_row(None)
            self.viewer.clear()

    def _update_status(self):
        text = f"{len(self.grid_model.rows):,} shown · {self.library.count():,} in the hoard"
        if self.scan_thread and self.scan_thread.isRunning():
            text += " · scanning…"
        if self.thumbs.pending_count():
            text += f" · rendering {self.thumbs.pending_count()} previews"
        self.status_label.setText(text)

    # ---- selection & editing ----

    def _on_select(self, current, _previous):
        row = self.grid_model.row_at(current)
        self.details.show_row(row)
        if row:
            self.viewer.show_model(row["path"])

    def _on_thumbnail(self, path, stats):
        if stats:
            self.library.update(path, **stats)
            self.grid_model.refresh_path(path, **stats)
            if self.details.row and self.details.row["path"] == path:
                self.details.show_row(self.details.row)
        else:
            self.grid_model.refresh_path(path)

    def _on_mesh_loaded(self, path, verts, faces):
        if self.details.row and self.details.row["path"] == path and self.details.row.get("dx") is None:
            self._on_thumbnail(path, mesh_stats(verts, faces))

    def _save_tags(self):
        row = self.details.row
        if row is None:
            return
        tags = ", ".join(t.strip() for t in self.details.tags.text().split(",") if t.strip())
        if tags != row["tags"]:
            self.library.update(row["path"], tags=tags)
            self.grid_model.refresh_path(row["path"], tags=tags)

    def _save_favorite(self, checked):
        row = self.details.row
        if row is not None:
            self.library.update(row["path"], favorite=int(checked))
            self.grid_model.refresh_path(row["path"], favorite=int(checked))

    def _open_current(self, *_):
        row = self.details.row
        if row:
            QDesktopServices.openUrl(QUrl.fromLocalFile(row["path"]))

    # ---- context menus ----

    def _grid_menu(self, pos):
        row = self.grid_model.row_at(self.grid.indexAt(pos))
        if row is None:
            return
        menu = QMenu(self)
        menu.addAction("Open in slicer / default app", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(row["path"])))
        menu.addAction(self.details.reveal.text(), lambda: reveal_in_file_manager(row["path"]))
        menu.addAction("Remove from favorites" if row["favorite"] else "★ Add to favorites", lambda: self._toggle_favorite(row))
        menu.addAction("Regenerate preview", lambda: self._regenerate(row))
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _toggle_favorite(self, row):
        value = 0 if row["favorite"] else 1
        self.library.update(row["path"], favorite=value)
        self.grid_model.refresh_path(row["path"], favorite=value)
        if self.details.row is row:
            self.details.show_row(row)

    def _regenerate(self, row):
        self.thumbs.invalidate(row)
        self.grid_model.refresh_path(row["path"])

    def _sidebar_menu(self, pos):
        item = self.sidebar.itemAt(pos)
        folder = item.data(Qt.ItemDataRole.UserRole) if item else None
        if folder in (None, ALL_MODELS, FAVORITES):
            return
        menu = QMenu(self)
        menu.addAction(self.details.reveal.text(), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        menu.addAction("Rescan this folder", lambda: self.rescan([folder]))
        menu.addAction("Remove from library (files are not deleted)", lambda: self._remove_folder(folder))
        menu.exec(self.sidebar.viewport().mapToGlobal(pos))

    def _remove_folder(self, folder):
        self.library.remove_folder(folder)
        self._reload_sidebar()
        self.refresh()

    # ---- drag & drop folders ----

    def dragEnterEvent(self, event):
        if any(Path(u.toLocalFile()).is_dir() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if Path(url.toLocalFile()).is_dir():
                self.add_folder(url.toLocalFile())

    def closeEvent(self, event):
        QSettings().setValue("geometry", self.saveGeometry())
        if self.scan_thread:
            self.scan_thread.wait(2000)
        self.thumbs.pool.waitForDone(3000)
        self.viewer.shutdown()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Hoardling")
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "resources" / "icon.svg")))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
