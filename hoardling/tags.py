"""The tag manager (Edit > Manage Tags): rename, merge and delete tags across the whole library, and put the tags of
files that were moved or renamed back on them. Every change backs the library up first, so Restore can undo it."""

import os
from pathlib import Path

from PySide6.QtCore import QEvent, QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTreeView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from hoardling.feedback import fade
from hoardling.library import tag_query
from hoardling.loader import SUPPORTED_EXTS
from hoardling.settings import TAB_STYLE

UNDO = "Edit → Restore Tags and Favorites from Backup… can undo this."
PATH = Qt.ItemDataRole.UserRole


def plural(n, what):
    return f"{n:,} {what}" + ("" if n == 1 else "s")


def _buttons(layout, *buttons):
    """A row of buttons at the left, none of them pressed by Enter."""
    row, made = QHBoxLayout(), []
    for text, slot in buttons:
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False, slot=slot: slot())
        row.addWidget(button)
        made.append(button)
    row.addStretch()
    layout.addLayout(row)
    return made


def _note(text):
    label = QLabel(text, wordWrap=True)
    fade(label)
    return label


class TagManagerDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window_, self.library = window, window.library
        self.setWindowTitle("Manage Tags")
        self.setMinimumSize(640, 460)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(TAB_STYLE)
        self.tabs.addTab(self._tags_tab(), "Tags")
        self.tabs.addTab(self._missing_tab(), "Missing Files")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)
        self.reload()
        window.scanFinished.connect(self.reload)

    def reload(self):
        self._fill_tags()
        self._fill_missing()

    def _changed(self):
        self.window_.tags_changed()
        self.reload()

    def event(self, event):
        # A scan may have found or lost files while another window was in front.
        if event.type() == QEvent.Type.WindowActivate and not self._selected() and not self.missing.selectedItems():
            self.reload()
        return super().event(event)

    def _confirm(self, title, text):
        return QMessageBox.question(
            self, title, f"{text}\n\n{UNDO}", QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Ok,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Ok

    # ---- Tags ----

    def _tags_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.filter = QLineEdit(placeholderText="Find a tag…", clearButtonEnabled=True)
        self.model = QStandardItemModel(0, 2)
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        self.view = QTreeView()
        self.view.setModel(self.proxy)
        self.view.setRootIsDecorated(False)
        self.view.setUniformRowHeights(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.view.doubleClicked.connect(lambda _index: self.rename())
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_tag_buttons())
        layout.addWidget(self.filter)
        layout.addWidget(self.view)
        self.rename_button, self.merge_button, self.delete_button, self.show_button = _buttons(
            layout, ("Rename…", self.rename), ("Merge…", self.merge), ("Delete…", self.delete), ("Show Models", self.show_models)
        )
        layout.addWidget(_note("To merge tags, select two or more (⌘-click or Ctrl-click)."))
        return page

    def _fill_tags(self):
        self.model.clear()
        self.model.setHorizontalHeaderLabels(["Tag", "Models"])
        for tag, count in self.library.tag_counts():
            number = QStandardItem()
            number.setData(count, Qt.ItemDataRole.DisplayRole)  # a number, so it sorts as one
            number.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.model.appendRow([QStandardItem(tag), number])
        header = self.view.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._update_tag_buttons()

    def _selected(self):
        """[(tag, models)] selected"""
        return [(i.data(), i.siblingAtColumn(1).data()) for i in self.view.selectionModel().selectedRows(0)]

    def _update_tag_buttons(self):
        n = len(self._selected())
        self.rename_button.setEnabled(n == 1)
        self.merge_button.setEnabled(n > 1)
        self.delete_button.setEnabled(n > 0)
        self.show_button.setEnabled(n == 1)
        one = "" if n == 1 else "Select one tag first"
        self.rename_button.setToolTip(one or "Change this tag's name on every model")
        self.merge_button.setToolTip("Combine the selected tags into one" if n > 1 else "Select two or more tags to merge")
        self.delete_button.setToolTip(
            "Remove the selected tags from every model. The files aren't touched." if n else "Select a tag first"
        )
        self.show_button.setToolTip(one or "Close this window and show the models with exactly this tag")

    def rename(self):
        if len(self._selected()) != 1:
            return
        old = self._selected()[0][0]
        new, ok = QInputDialog.getText(self, "Rename tag", f"New name for “{old}”:", text=old)
        new = new.strip()
        if not ok or not new or new == old:
            return
        if "," in new:
            QMessageBox.warning(self, "Can't use that name", "A tag can't contain a comma, because commas separate tags.")
            return
        taken = next((t for t, _n in self.library.tag_counts() if t.lower() == new.lower() != old.lower()), None)
        if taken:
            if not self._confirm("Merge tags?", f"There is already a tag “{taken}”. Merge “{old}” into it?"):
                return
            new = taken
        self.library.replace_tags([old], new)
        self._changed()

    def merge(self):
        tags = [t for t, _n in sorted(self._selected(), key=lambda s: -s[1])]  # the most used first, as the likely one
        if len(tags) < 2:
            return
        keep, ok = QInputDialog.getItem(self, "Merge tags", f"Combine {len(tags)} tags into:", tags, 0, False)
        if ok:
            self.library.replace_tags(tags, keep)
            self._changed()

    def delete(self):
        tags = [t for t, _n in self._selected()]
        if not tags:
            return
        what = f"the tag “{tags[0]}”" if len(tags) == 1 else f"{len(tags)} tags"
        n = self.library.count_tagged(tags)
        if self._confirm("Delete tags?", f"Remove {what} from {plural(n, 'model')}? The files themselves are not touched."):
            self.library.replace_tags(tags, None)
            self._changed()

    def show_models(self):
        if len(self._selected()) == 1:
            self.window_.show_search(tag_query(self._selected()[0][0]))
            self.accept()

    # ---- Missing files ----

    def _missing_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_note(
            "Files with tags or a favorite that are no longer where they were. If one was moved or renamed, relink it to "
            "put its tags on the file in its new place. If a file comes back to its old place, that happens by itself."
        ))
        self.missing = QTreeWidget()
        self.missing.setHeaderLabels(["File", "Tags", "Probably now at"])
        self.missing.setRootIsDecorated(False)
        self.missing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.missing.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.missing.setColumnWidth(0, 190)
        self.missing.setColumnWidth(1, 130)
        self.missing.itemSelectionChanged.connect(self._update_missing_buttons)
        self.missing.itemDoubleClicked.connect(lambda *_: self.relink())
        layout.addWidget(self.missing)
        self.relink_all_button, self.relink_button, self.forget_button = _buttons(
            layout, ("Relink All Found", self.relink_all), ("Relink…", self.relink), ("Forget…", self.forget)
        )
        return page

    def _fill_missing(self):
        self.missing.clear()
        self._found = []
        for row in self.library.missing():
            tags = ("★ " if row["favorite"] else "") + row["tags"]
            item = QTreeWidgetItem([os.path.basename(row["path"]), tags, row["match"] or "Not found"])
            item.setData(0, PATH, row["path"])
            item.setToolTip(0, f"Was at {row['path']}")
            item.setToolTip(1, tags)
            item.setToolTip(2, row["match"] or "")
            self.missing.addTopLevelItem(item)
            if row["match"]:
                self._found.append((row["path"], row["match"]))
        n = self.missing.topLevelItemCount()
        self.tabs.setTabText(1, f"Missing Files ({n:,})" if n else "Missing Files")
        self._update_missing_buttons()

    def _update_missing_buttons(self):
        n = len(self.missing.selectedItems())
        self.relink_all_button.setEnabled(bool(self._found))
        self.relink_button.setEnabled(n == 1)
        self.forget_button.setEnabled(n > 0)
        self.relink_all_button.setToolTip(
            "Put the tags back on all the files shown under “Probably now at”" if self._found
            else "None of these files has been found somewhere else"
        )
        self.relink_button.setToolTip("Choose where this file is now" if n == 1 else "Select one file first")
        self.forget_button.setToolTip(
            "Discard the tags and favorites saved for the selected files" if n else "Select a file first"
        )

    def relink_all(self):
        n = len(self._found)
        if n and self._confirm("Relink files?", f"Put the tags of {plural(n, 'missing file')} on the files shown under "
                                                "“Probably now at”?"):
            self.library.relink(self._found)
            self._changed()

    def relink(self):
        items = self.missing.selectedItems()
        if len(items) != 1:
            return
        old = items[0].data(0, PATH)
        name, folder = os.path.basename(old), os.path.dirname(old)
        types = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTS))
        new = QFileDialog.getOpenFileName(
            self, f"Where is {name} now?", folder if os.path.isdir(folder) else "", f"3D printing files ({types})"
        )[0]
        if new:
            self.relink_to(old, new)

    def relink_to(self, old, new):
        """Give the missing file's tags to the file `new`, wherever it is; if needed, add its folder to the library."""
        if Path(new).suffix.lower() not in SUPPORTED_EXTS | {Path(old).suffix.lower()}:
            QMessageBox.warning(self, "Can't use that file", f"{os.path.basename(new)} isn't a type of file the library keeps.")
            return
        new, folder = self.library.locate(new)
        old_name, new_name = os.path.basename(old), os.path.basename(new)
        if old_name.lower() != new_name.lower() and not self._confirm(
            "Use a file with another name?", f"The missing file is “{old_name}”, but you chose “{new_name}”. Put its tags on that file?"
        ):
            return
        add = None
        if folder is None:
            add = os.path.dirname(new)
            if not self._confirm(
                "Add its folder to the library?",
                f"“{new_name}” isn't in one of your library folders. To keep tags on it, add the folder it is in?\n\n{add}\n\n"
                "Every model in that folder and its subfolders will be added. If you'd rather not, cancel, move the file into a "
                "library folder, and relink it there.",
            ):
                return
        if self.library.get(new):
            self.library.relink([(old, new)])
            self._changed()
        else:  # its tags are put on it when the scan finds it
            self.library.relink_unscanned(old, new, add)
            self._changed()
            self.window_.folder_added(add or folder)

    def forget(self):
        paths = [i.data(0, PATH) for i in self.missing.selectedItems()]
        if paths and self._confirm("Forget these files?", f"Forget the tags and favorites of {plural(len(paths), 'missing file')}?"):
            self.library.forget_missing(paths)
            self._changed()
