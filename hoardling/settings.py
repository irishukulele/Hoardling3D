"""The Settings window (Edit > Settings): names, library folders, slicer, and thumbnail storage.

Changes take effect, and are saved, as they are made; there is no OK or Apply. Values live in QSettings:

* theme: "system", "light" or "dark"; chosen in View > Appearance
* use_titles, show_full_path, show_details: shared with the View menu, whose actions do the work
* slicer_models, slicer_gcode: path of the app that opens each kind of file; empty for the system's default
* thumbnail_dir: folder chosen for thumbnails; empty for the usual cache folder
* backup_dir: second location for backups; empty for none
* backup_name: this computer's folder there, kept so that turning copying off and on again goes on with the same one
"""

import os
import platform
import re
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hoardling import desktop
from hoardling.feedback import fade
from hoardling.gcode import GCODE_EXTS
from hoardling.library import SECOND_FOLDER

THEMES = {
    "system": ("Match the system", Qt.ColorScheme.Unknown),
    "light": ("Light", Qt.ColorScheme.Light),
    "dark": ("Dark", Qt.ColorScheme.Dark),
}
# The Mac's own tabs barely show which one is selected in dark mode.
TAB_STYLE = (
    "QTabBar::tab { padding: 5px 14px; margin: 2px; border-radius: 5px; }"
    "QTabBar::tab:selected { background: rgba(128, 128, 128, 90); }"
    "QTabBar::tab:hover:!selected { background: rgba(128, 128, 128, 40); }"
)
THUMBNAIL_FOLDER = "Hoardling3D thumbnails"  # made inside a chosen folder, so nothing else is ever mixed in


def theme():
    saved = QSettings().value("theme", "system")
    return saved if saved in THEMES else "system"


def set_theme(key):
    QSettings().setValue("theme", key)
    apply_theme()


def apply_theme():
    """Use the saved light or dark setting. Call once the application's name is set, and after a change."""
    QGuiApplication.styleHints().setColorScheme(THEMES[theme()][1])


def restyle():
    """Give everything with a style sheet of its own the colors it should have now. On Windows they otherwise keep the
    old ones when the window turns light or dark: black on black, or white on white."""
    for widget in QApplication.allWidgets():
        if sheet := widget.styleSheet():
            widget.setStyleSheet("")
            widget.setStyleSheet(sheet)


def slicer_for(ext):
    """The app chosen to open files with this extension (without the dot), or "" for the system's default."""
    return QSettings().value("slicer_gcode" if f".{ext}" in GCODE_EXTS else "slicer_models", "") or ""


def thumbnail_dir(default):
    """(folder to keep thumbnails in, whether the chosen one can't be used). Falls back to the usual folder
    when the chosen one is missing, e.g. on a drive that is not connected."""
    chosen = QSettings().value("thumbnail_dir", "") or ""
    if not chosen:
        return Path(default), False
    folder = Path(chosen) / THUMBNAIL_FOLDER
    try:
        if Path(chosen).is_dir():
            folder.mkdir(exist_ok=True)
            if os.access(folder, os.W_OK):
                return folder, False
    except OSError:
        pass
    return Path(default), True


def second_location():
    """(folder chosen for a second copy of the backups or "", the name of this computer's folder in it)"""
    return QSettings().value("backup_dir", "") or "", QSettings().value("backup_name", "") or ""


def set_second_location(folder):
    """Each computer gets a folder of its own, so that they don't replace each other's backups."""
    last, name = QSettings().value("backup_last_dir", "") or "", second_location()[1]
    if folder and (folder != last or not name):
        base = re.sub(r"[^\w \-]+", " ", platform.node().split(".")[0]).strip() or "My computer"
        name, n = base, 2
        while (Path(folder) / SECOND_FOLDER / name).exists():
            name, n = f"{base} {n}", n + 1
        QSettings().setValue("backup_name", name)
        QSettings().setValue("backup_last_dir", folder)
    QSettings().setValue("backup_dir", folder)


def _note(text):
    label = QLabel(text, wordWrap=True)
    fade(label)
    return label


class _MeasureThread(QThread):
    """Adds up the thumbnails off the main thread; there can be tens of thousands."""

    measured = Signal(int, object)  # files, bytes (an object, as it can be over 2 GB)

    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs

    def run(self):
        files, size = self.thumbs.usage()
        self.measured.emit(files, size)


class SettingsDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("Settings")
        self.setMinimumSize(620, 420)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(TAB_STYLE)
        self.tabs.addTab(self._general_tab(), "General")
        self.tabs.addTab(self._folders_tab(), "Folders")
        self.tabs.addTab(self._slicer_tab(), "Slicer")
        self.tabs.addTab(self._storage_tab(), "Storage")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

        # Counts and connections change while a scan runs.
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._fill_folders)
        self._timer.timeout.connect(self._show_second)
        self._timer.start()

    def done(self, result):
        self._timer.stop()
        if self._measuring:
            self._measuring.wait()
        super().done(result)

    # ---- General ----

    def _general_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self.titles = self._mirror(self.window_.titles_action, "Use internal names")
        self.titles.setToolTip("Show a model's own name when its file has one. Off: always show file names.")
        form.addRow("Names", self.titles)
        self.full_path = self._mirror(self.window_.full_path_action, "Full path on hover")
        self.full_path.setToolTip("Add the file's whole path to the text shown when you point at a model")
        form.addRow("", self.full_path)
        self.details = self._mirror(self.window_.details_action, "Model details on hover")
        self.details.setToolTip("Add its size, dimensions and tags, and for G-code the print time and filament")
        form.addRow("", self.details)
        return page

    @staticmethod
    def _mirror(action, text):
        """A checkbox that stays in step with a View menu item, which saves and applies the setting."""
        box = QCheckBox(text)
        box.setChecked(action.isChecked())
        box.toggled.connect(action.setChecked)
        action.toggled.connect(box.setChecked)
        return box

    # ---- Folders ----

    def _folders_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.folders = QTreeWidget()
        self.folders.setHeaderLabels(["Folder", "Models", "Status"])
        self.folders.setRootIsDecorated(False)
        self.folders.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.folders.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header = self.folders.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.folders.itemSelectionChanged.connect(self._update_folder_buttons)
        layout.addWidget(self.folders)

        row = QHBoxLayout()
        add = QPushButton("Add…")
        add.clicked.connect(self._add_folder)
        self.rescan_button = QPushButton("Rescan")
        self.rescan_button.clicked.connect(lambda: self.window_.rescan(self._selected_folders()))
        self.remove_button = QPushButton("Remove…")
        self.remove_button.clicked.connect(self._remove_folders)
        for button in (add, self.rescan_button, self.remove_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self._fill_folders()
        self._update_folder_buttons()
        return page

    def _fill_folders(self):
        folders, counts = self.window_.library.folders(), self.window_.library.folder_counts()
        shown = [self.folders.topLevelItem(i).text(0) for i in range(self.folders.topLevelItemCount())]
        if shown != folders:
            self.folders.clear()
            for folder in folders:
                item = QTreeWidgetItem([folder])
                item.setToolTip(0, folder)
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.folders.addTopLevelItem(item)
        for i, folder in enumerate(folders):
            item = self.folders.topLevelItem(i)
            item.setText(1, f"{counts.get(folder, 0):,}")
            item.setText(2, "Not connected" if folder in self.window_.unavailable else "Connected")

    def _selected_folders(self):
        return [item.text(0) for item in self.folders.selectedItems()]

    def _update_folder_buttons(self):
        for button in (self.rescan_button, self.remove_button):
            button.setEnabled(bool(self.folders.selectedItems()))
        chosen = bool(self.folders.selectedItems())
        self.rescan_button.setToolTip("Look for new, moved and deleted files in the selected folders" if chosen else "Select a folder first")
        self.remove_button.setToolTip(
            "Take the selected folders out of the library.\nThe files stay where they are, but their tags are removed."
            if chosen else "Select a folder first"
        )

    def _add_folder(self):
        self.window_.choose_folder()
        self._fill_folders()

    def _remove_folders(self):
        folders = self._selected_folders()
        what = f"“{folders[0]}”" if len(folders) == 1 else f"{len(folders)} folders"
        answer = QMessageBox.question(
            self,
            "Remove from the library?",
            f"Remove {what} from the library?\n\nThe files themselves are not deleted, but the tags and favorites on "
            "these models are removed.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Ok:
            self.window_.remove_folders(folders)
            self._fill_folders()

    # ---- Slicer ----

    def _slicer_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        found = desktop.find_slicers()
        self.slicers = {}
        for key, label in [("slicer_models", "Open models in"), ("slicer_gcode", "Open G-code in")]:
            self.slicers[key] = self._app_picker(key, found)
            form.addRow(label, self.slicers[key])
        form.addRow(_note("Used by Open in Slicer and by double-clicking a model. G-code is for .gcode and .bgcode files."))
        return page

    def _app_picker(self, key, found):
        combo = QComboBox()
        combo.addItem("System default app", "")
        for app in found:
            combo.addItem(desktop.app_name(app), app)
        combo.insertSeparator(combo.count())
        combo.addItem("Choose another app…", None)
        self._select_app(combo, QSettings().value(key, "") or "")
        combo.activated.connect(lambda _i: self._app_chosen(key, combo))
        return combo

    @staticmethod
    def _select_app(combo, app):
        if combo.findData(app) < 0:
            missing = "" if os.path.exists(app) else " (not found)"
            combo.insertItem(1, desktop.app_name(app) + missing, app)
        combo.setCurrentIndex(combo.findData(app))
        combo.setToolTip(app)

    def _app_chosen(self, key, combo):
        app = combo.currentData()
        if app is None:
            start, pattern = desktop.app_chooser()
            app = QFileDialog.getOpenFileName(self, "Choose an app", start, pattern)[0].rstrip("/")
            if not app:
                app = QSettings().value(key, "") or ""  # cancelled: back to what it was
        self._select_app(combo, app)
        QSettings().setValue(key, app)
        self.window_.update_open_labels()

    # ---- Storage ----

    def _storage_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._measuring = None
        self.usage = QLabel()
        self.clear_button = QPushButton("Clear…")
        self.clear_button.clicked.connect(self._clear_thumbnails)
        row = QHBoxLayout()
        row.addWidget(self.usage, 1)
        row.addWidget(self.clear_button)
        form.addRow("Thumbnails", row)

        self.location = QLabel(wordWrap=True)
        self.location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Kept in", self.location)
        change = QPushButton("Change…")
        change.clicked.connect(self._change_location)
        self.reset_button = QPushButton("Use Default")
        self.reset_button.clicked.connect(lambda: self.move_thumbnails(""))
        row = QHBoxLayout()
        row.addWidget(change)
        row.addWidget(self.reset_button)
        row.addStretch()
        form.addRow("", row)
        for button in (self.clear_button, change, self.reset_button):
            button.setAutoDefault(False)
        form.addRow(_note("Thumbnails are small pictures of your models, made once and kept so the library opens quickly. "
                          "A fast disk in this computer works best, even when the models are on a network drive."))

        self.second = QCheckBox("Also keep backups in a second location")
        self.second.setChecked(bool(second_location()[0]))
        self.second.clicked.connect(self._toggle_second)
        form.addRow("Backups", self.second)
        self.second_path = QLabel(wordWrap=True)
        self.second_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.second_change = QPushButton("Change…")
        self.second_change.setAutoDefault(False)
        self.second_change.clicked.connect(self._choose_second)
        form.addRow("", self.second_path)
        self.second_state = QLabel()
        row = QHBoxLayout()
        row.addWidget(self.second_change)
        row.addWidget(self.second_state, 1)
        form.addRow("", row)
        form.addRow(_note("Backups of your tags, favorites and folder list are kept on this computer. A copy on another drive, a "
                          "network drive or a synced folder is there if this computer's disk fails."))
        self._show_storage()
        self._show_second()
        return page

    def _toggle_second(self, on):
        if on:
            self._choose_second()
        else:
            set_second_location("")
        self._show_second()

    def _choose_second(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a second location for backups", second_location()[0])
        if folder:
            set_second_location(folder)
            self.window_.backups_copied = None
            self.window_.copy_backups()
        self._show_second()

    def _show_second(self):
        folder, name = second_location()
        self.second.setChecked(bool(folder))
        self.second_change.setVisible(bool(folder))
        self.second_path.setVisible(bool(folder))
        self.second_state.setVisible(bool(folder))
        if folder:
            state = {None: "Copying…", True: "Up to date.", False: "Not available right now. Backups are copied when it is."}
            self.second_path.setText(str(Path(folder) / SECOND_FOLDER / name))
            self.second_state.setText(state[self.window_.backups_copied])

    def _show_storage(self):
        text = str(self.window_.thumbs.cache_dir)
        if self.window_.thumbs_fallback:
            text += f"\n\n{QSettings().value('thumbnail_dir')} is not available, so the default folder is being used for now."
        self.location.setText(text)
        self.reset_button.setEnabled(bool(QSettings().value("thumbnail_dir", "")))
        self.usage.setText("Measuring…")
        if self._measuring:
            self._measuring.wait()
        self._measuring = _MeasureThread(self.window_.thumbs, self)
        self._measuring.measured.connect(self._show_usage)
        self._measuring.start()

    def _show_usage(self, files, size):
        from hoardling.app import human_size

        self.usage.setText(f"{files:,} using {human_size(size)}" if files else "None yet")
        self.clear_button.setEnabled(files > 0)

    def _clear_thumbnails(self):
        answer = QMessageBox.question(
            self,
            "Clear thumbnails?",
            "Delete all the saved thumbnails? Your models are not touched. Thumbnails are made again as you browse, "
            "which can take a while for a large library.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Ok:
            self.window_.thumbs.clear()
            self.window_.grid.viewport().update()
            self.window_.list.viewport().update()
            self._show_storage()

    def _change_location(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose where to keep thumbnails")
        if folder:
            self.move_thumbnails(folder)

    def move_thumbnails(self, chosen):
        """Keep thumbnails in `chosen` ("" for the default folder), taking the existing ones along."""
        thumbs, previous = self.window_.thumbs, QSettings().value("thumbnail_dir", "") or ""
        QSettings().setValue("thumbnail_dir", chosen)
        target, unusable = thumbnail_dir(self.window_.default_thumbnail_dir)
        if not unusable and target != thumbs.cache_dir:
            progress = QProgressDialog("Moving thumbnails…", "Cancel", 0, 0, self)
            progress.setWindowModality(Qt.WindowModality.WindowModal)

            def step(done, total):
                progress.setMaximum(total)
                progress.setValue(done)
                return not progress.wasCanceled()

            try:
                moved = thumbs.move_to(target, step)
            except OSError as e:
                moved, unusable = False, e
            progress.close()
            if not moved:
                QSettings().setValue("thumbnail_dir", previous)
        elif unusable:
            QSettings().setValue("thumbnail_dir", previous)
        if unusable:
            QMessageBox.warning(self, "Can't use that folder", f"Thumbnails can't be saved in {chosen or target}, so they stay where they are.")
        else:
            self.window_.thumbs_fallback = thumbnail_dir(self.window_.default_thumbnail_dir)[1]
        self._show_storage()
