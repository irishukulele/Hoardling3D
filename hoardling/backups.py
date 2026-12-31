"""The window that lists the library's backups and restores one (Edit > Restore Tags and Favorites from Backup), and the
same list at startup when the library file is damaged."""

from PySide6.QtCore import QDateTime, QLocale, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from hoardling.library import BACKUP_NAME, Library, describe_backups, find_backups, history_files, is_damaged, set_aside


def plural(n, what):
    return f"{n:,} {what}" + ("" if n == 1 else "s")


class RestoreDialog(QDialog):
    """`look_in` lists the backups in another folder. With `recovering`, there is no library to compare with."""

    def __init__(self, backups, look_in, parent=None, recovering=False):
        super().__init__(parent)
        self.backups, self.look_in, self.recovering = [], look_in, recovering
        self.start_empty = False
        self.setWindowTitle("Restore Tags and Favorites")
        self.setMinimumSize(660, 400)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Saved", "Why", "Tagged files", "Files changed since"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnHidden(3, recovering)
        self.show_backups(backups)
        self._build(recovering)

    def show_backups(self, backups):
        """Add backups to the list, newest first, leaving out any copies of ones already there."""
        known = {(b["when"], b["reason"], b["tagged"]) for b in self.backups}
        new = [b for b in backups if (b["when"], b["reason"], b["tagged"]) not in known]
        self.backups = sorted(self.backups + new, key=lambda b: b["when"], reverse=True)
        self.list.clear()
        for backup in self.backups:
            when = QLocale().toString(QDateTime.fromSecsSinceEpoch(int(backup["when"])), "ddd d MMM yyyy, HH:mm:ss")
            item = QTreeWidgetItem([when, backup["reason"], f"{backup['tagged']:,}", f"{len(backup['restored']) + len(backup['cleared']):,}"])
            for column in (2, 3):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setToolTip(0, str(backup["path"]))
            self.list.addTopLevelItem(item)
        if new:
            self.list.setCurrentItem(self.list.topLevelItem(self.backups.index(new[0])))
        return new

    def _build(self, recovering):
        header = self.list.header()
        header.setStretchLastSection(False)
        for column in range(4):
            stretch = QHeaderView.ResizeMode.Stretch if column == 1 else QHeaderView.ResizeMode.ResizeToContents
            header.setSectionResizeMode(column, stretch)
        self.exact = QCheckBox("Also remove tags and favorites added since then")
        self.exact.setChecked(True)
        self.exact.setVisible(not recovering)
        self.exact.setToolTip("On: go back to exactly how it was.\nOff: only bring back what was lost, and keep what was added.")
        self.effect = QLabel(wordWrap=True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.restore = buttons.addButton("Recover" if recovering else "Restore", QDialogButtonBox.ButtonRole.AcceptRole)
        self.look = buttons.addButton("Look in Another Folder…", QDialogButtonBox.ButtonRole.ResetRole)
        self.look.setToolTip("Find backups in a second location, or from another computer")
        self.look.clicked.connect(self._look)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        if recovering:
            self.setWindowTitle("Recover Your Library")
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Quit")
            self.empty = buttons.addButton("Start Empty", QDialogButtonBox.ButtonRole.ResetRole)
            self.empty.clicked.connect(self._start_empty)
            layout.addWidget(QLabel(
                "Your library file is damaged and can't be opened. Your model files are not affected.\n\nChoose a backup to get "
                "your folders, tags and favorites back; the models are then scanned again. The damaged file is kept.",
                wordWrap=True,
            ))
        for widget in (self.list, self.exact, self.effect, buttons):
            layout.addWidget(widget)
        self.list.currentItemChanged.connect(lambda *_: self._describe())
        self.exact.toggled.connect(lambda _on: self._describe())
        self._describe()

    def _look(self):
        folder = QFileDialog.getExistingDirectory(self, "Look for backups in")
        if folder and not self.show_backups(self.look_in(folder)):
            QMessageBox.information(self, "No other backups", f"There are no backups in that folder that aren't listed.\n\n{folder}")

    def _start_empty(self):
        self.start_empty = True
        self.accept()

    def chosen(self):
        index = self.list.indexOfTopLevelItem(self.list.currentItem()) if self.list.currentItem() else -1
        return self.backups[index] if index >= 0 else None

    def _describe(self):
        backup = self.chosen()
        if backup is None:
            self.restore.setEnabled(False)
            self.effect.setText("There are no backups here yet. If you kept some in a second location, look in that folder.")
            return
        if self.recovering:
            self.restore.setEnabled(True)
            self.effect.setText(f"{plural(len(backup['folders']), 'folder')} and {plural(backup['tagged'], 'tagged file')} will come back.")
            return
        effects = []
        if backup["restored"]:
            effects.append(f"{plural(len(backup['restored']), 'file')} will get back the tags and favorite they had")
        if backup["cleared"] and self.exact.isChecked():
            effects.append(f"{plural(len(backup['cleared']), 'file')} will lose the tags and favorite added since")
        if backup["folders_missing"]:
            effects.append(f"{plural(len(backup['folders_missing']), 'removed folder')} will be added again")
        self.restore.setEnabled(bool(effects))
        if effects:
            self.effect.setText("; ".join(effects) + ". Your library as it is now is backed up first, so you can undo this.")
        else:
            self.effect.setText("Nothing to restore: your library already matches this backup.")


def recover_if_damaged(db_path, thorough=False):
    """Before the library is opened: if it is damaged, offer to start a new one from a backup. Returns whether to go on
    and open it; False to quit, leaving everything as it is."""
    if not is_damaged(db_path, thorough):
        return True
    nothing = {"folders": [], "marks": {}}
    saved = describe_backups([*history_files(db_path.with_name("backups")), db_path.with_name(BACKUP_NAME)], nothing)
    dialog = RestoreDialog(saved, lambda folder: describe_backups(find_backups(folder), nothing), recovering=True)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    try:
        aside = set_aside(db_path)
    except OSError as e:
        QMessageBox.critical(None, "Couldn't recover", f"The damaged file couldn't be moved out of the way.\n\n{e}")
        return False
    if not dialog.start_empty:
        library = Library(db_path)
        restored = library.restore_from_backup(dialog.chosen()["path"], backup_first=False)
        library.conn.close()
        if restored is None:
            QMessageBox.warning(None, "Couldn't restore", "That backup can't be read any more. You can try another one with "
                                "Edit → Restore Tags and Favorites from Backup….")
    print(f"Hoardling: the damaged library is in {aside}")
    return True
