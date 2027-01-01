"""Hoardling3D main window."""

import html
import math
import os
import re
import sys
import textwrap
import time
from pathlib import Path

os.environ.setdefault("QT_API", "pyside6")

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QThread,
    QDateTime,
    QFileSystemWatcher,
    QItemSelection,
    QItemSelectionModel,
    QItemSelectionRange,
    QLocale,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSize,
    QStandardPaths,
    QStringListModel,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QDesktopServices,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QShortcut,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolBar,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from hoardling import __version__, activity, backups, desktop, feedback, importing, settings, tags
from hoardling.gcode import GCODE_EXTS, bgcode_available
from hoardling.indexer import IndexThread
from hoardling.library import SORTS, AvailabilityThread, CopyBackupsThread, Library, ScanThread, SearchThread, normalize_folder, split_tags
from hoardling.loader import mesh_stats
from hoardling.thumbnails import THUMB_SIZE, ThumbnailManager
from hoardling.viewer import ModelViewer

APP_NAME = "Hoardling3D"
TYPE_FILTERS = {
    "STL": ["stl"],
    "3MF": ["3mf"],
    "OBJ": ["obj"],
    "STEP": ["step", "stp"],
    "G-code": ["gcode", "bgcode"],
    "Other": [],  # everything else
}
NO_FOLDER, ALL_MODELS, FAVORITES = "__none__", "__all__", "__favorites__"
ICON_DIR = Path(__file__).parent / "resources"
# Thumbnail edge length (points) for each grid size. Thumbnails are rendered at THUMB_SIZE pixels and scaled down.
GRID_SIZES = {"small": 96, "medium": 160, "large": 256}
# Lines of the name shown under each thumbnail: narrower cells need more, so long G-code names fit.
NAME_LINES = {"small": 5, "medium": 3, "large": 2}
VIEW_MODES = ["list", "small", "medium", "large"]
LIST_ICON_SIZE = 28
COLUMNS = ["Name", "Dimensions", "Size", "Kind", "Date Modified", "Tags"]
NAME, DIMS, SIZE, KIND, MODIFIED, TAGS = range(len(COLUMNS))
UNAVAILABLE_GREY = QColor("#9a9aa2")
# The file type shown on each thumbnail in the grid.
BADGE_FILL, BADGE_BORDER, BADGE_TEXT = QColor("#e6e6e9"), QColor("#a0a0a6"), QColor("#4a4a50")
BADGE_FONT = 11  # pixels
MANY_MODELS = 10_000  # with more than this in the library, find the ones to show in the background
LAYOUT_BATCH = 5_000  # thumbnails placed in the grid at a time
AVAILABILITY_CHECK_MS = 15_000  # how often to look for folders coming and going (network shares, drives)


DRIVE_POLL_MS = 2_000  # Windows: how often to look at the drive letters (cheap: no disk access)


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def placeholder(text):
    pm = QPixmap(THUMB_SIZE, THUMB_SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QColor("#8a8a92"))
    p.drawRoundedRect(12, 12, THUMB_SIZE - 24, THUMB_SIZE - 24, 18, 18)
    font = p.font()
    font.setPixelSize(THUMB_SIZE // 9)
    p.setFont(font)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pm


def toolbar_icon(draw):
    """A crisp 20pt monochrome toolbar icon, drawn in the palette's text colour."""
    pm = QPixmap(40, 40)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QApplication.palette().color(QPalette.ColorRole.WindowText))
    draw(p)
    p.end()
    return QIcon(pm)


def _draw_list(p):
    for y in (4.5, 9, 13.5):
        p.drawRoundedRect(QRectF(2, y, 3, 2.4), 0.8, 0.8)
        p.drawRoundedRect(QRectF(7, y, 11, 2.4), 0.8, 0.8)


def _draw_square(side):
    def draw(p):
        p.drawRoundedRect(QRectF((20 - side) / 2, (20 - side) / 2, side, side), 1.6, 1.6)

    return draw


VIEW_ICONS = {"list": _draw_list, "small": _draw_square(7), "medium": _draw_square(11), "large": _draw_square(16)}

# Marks the current view in light and dark; the Mac's own marking can't be seen in dark mode.
VIEW_BUTTON_STYLE = (
    "QToolButton { border: none; border-radius: 4px; padding: 4px; margin: 1px; }"
    "QToolButton:hover { background: rgba(128, 128, 128, 40); }"
    "QToolButton:checked { background: rgba(128, 128, 128, 90); }"
)


def display_name(row, titles=True):
    """A model's own name from inside its file when it has a distinct one (and titles are on), else its file name."""
    return row["shown_name"] if titles else row["name"]


def breakable(name):
    """The name with invisible break points after _ - and +, so long file names without spaces can wrap."""
    return re.sub(r"([_\-+]+)(?=\w)", "\\1\u200b", name)


def tip(text, keys):
    """Hover text with a keyboard shortcut, written the way this system does: ⌘F on a Mac, Ctrl+F elsewhere."""
    return f"{text}  ({QKeySequence(keys).toString(QKeySequence.SequenceFormat.NativeText)})"


def hover_details(row):
    """Lines about a model for its hover text: size, dimensions, print time and filament, and tags."""
    lines = [human_size(row["size"]) + ("" if row.get("dx") is None else f" · {format_dims(row)}")]
    if f".{row['ext']}" in GCODE_EXTS:
        facts = [f for f in (row.get("meta") or "").split(" · ") if f.startswith(("Print time: ", "Filament: "))]
        lines += [" · ".join(facts)] if facts else []
    if row["tags"]:
        lines.append(textwrap.fill(f"Tags: {row['tags']}", 60))
    return "\n".join(lines)


def wrap_path(path):
    """The path in lines of at most 60 characters, split after a folder if possible, else after a space, _ or -."""
    return "\n".join(re.findall(r"(?s).{1,60}\Z|.{30,59}[/\\]|.{30,59}[ _\-]|.{1,60}", path))


class NameLabel(QLabel):
    """A label for file names and paths: long ones wrap, and copying leaves out the invisible break points."""

    def __init__(self):
        super().__init__(wordWrap=True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._text = ""

    def setText(self, text):
        self._text = text
        super().setText(breakable(text))

    def text(self):
        return self._text

    def select_all(self):
        self.setSelection(0, len(super().text()))

    def copy(self):
        QApplication.clipboard().setText(self.selectedText().replace("\u200b", ""))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy) and self.hasSelectedText():
            self.copy()
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        if not self.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse:
            return super().contextMenuEvent(event)
        menu = QMenu(self)
        menu.addAction("Copy", self.copy).setEnabled(self.hasSelectedText())
        menu.addAction("Select All", self.select_all)
        menu.exec(event.globalPos())


class GridDelegate(QStyledItemDelegate):
    """Draws grid items with names that wrap at underscores and dashes, all in cells of the same size, and
    the file type in a small box at the lower right of each thumbnail."""

    cell = QSize()

    @staticmethod
    def room_below(style):
        """Empty space below the name of a selected model. Windows highlights the thumbnail and the name together, in
        one box, which would otherwise end right at the letters."""
        return 6 if style.name().lower().startswith("windows") else 0

    def name_rect(self, item, style):
        """The full width of the name's area, but only as many lines as the name takes."""
        area = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, item, item.widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, item, item.widget) + 1
        layout = QTextLayout(item.text, item.font)
        layout.setTextOption(QTextOption(Qt.AlignmentFlag.AlignHCenter))  # wraps as the style does
        height = 0
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(area.width() - 2 * margin)
            height += line.height()
        layout.endLayout()
        area.setHeight(min(area.height(), math.ceil(height)))
        return area

    def paint(self, painter, option, index):
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        style = option.widget.style() if option.widget else QApplication.style()
        shown = QStyleOptionViewItem(option)
        if item.state & QStyle.StateFlag.State_Selected and not item.showDecorationSelected:
            # Only the name is highlighted, not the empty lines that are kept below it for longer ones.
            bottom = self.name_rect(item, style).bottom() + self.room_below(style)
            shown.rect.setBottom(min(option.rect.bottom(), bottom))
        super().paint(painter, shown, index)
        icon = style.subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration, item, option.widget)
        ext = index.data(Qt.ItemDataRole.UserRole)["ext"]
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPixelSize(BADGE_FONT)
        if not ext:
            return
        text = QFontMetrics(font).size(0, ext)
        box = QRectF(0, 0, text.width() + 8, text.height() + 2)
        box.moveBottomRight(QPointF(icon.right() - 1.5, icon.bottom() - 1.5))  # on half points, so the line is crisp
        painter.save()
        painter.setFont(font)
        painter.setPen(QPen(BADGE_BORDER, 1))
        painter.setBrush(BADGE_FILL)
        painter.drawRect(box)
        painter.setPen(BADGE_TEXT)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, ext)
        painter.restore()

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.text = breakable(option.text)
        option.displayAlignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop

    def sizeHint(self, option, index):
        return self.cell


def format_dims(row):
    if row.get("dx") is None:
        return "…"
    return f"{row['dx']:.1f} × {row['dy']:.1f} × {row['dz']:.1f} mm"



class ModelTable(QAbstractTableModel):
    """The models being shown. The icon grid uses the Name column; the list view shows every column."""

    SORT_KEYS = {
        NAME: lambda r: r["name"].lower(),  # replaced per table by the shown name; see _sorted
        DIMS: lambda r: -1 if r.get("dx") is None else r["dx"] * r["dy"] * r["dz"],
        SIZE: lambda r: r["size"],
        KIND: lambda r: r["ext"],
        MODIFIED: lambda r: r["mtime"],
        TAGS: lambda r: r["tags"].lower(),
    }

    def __init__(self, thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.rows = []
        self._library_order = []  # rows as the library returned them (the Sort menu's order)
        self._sort = (-1, Qt.SortOrder.AscendingOrder)  # list-view column sort; -1 = library order
        self._index_of = {}
        self.unavailable = set()  # library folders that are not connected; shared with the window
        self.show_full_path = False  # tooltips show the full path (View > Full Path on Hover)
        self.show_details = False  # tooltips show size, dimensions, tags... (View > Model Details on Hover)
        self.use_titles = True  # show names from inside the files (View > Use Internal Names)
        self._loading = QIcon(placeholder("Rendering…"))
        self._broken = QIcon(placeholder("No preview"))

    refreshed = Signal()  # some of the rows shown have new contents. Cheaper than dataChanged for very many

    def set_rows(self, rows):
        old_paths = [r["path"] for r in self.rows]
        self._library_order = rows
        if [r["path"] for r in self._sorted(rows)] == old_paths:
            # Same models in the same order (e.g. a refresh while indexing): update in place,
            # so the view keeps its scroll position and selection.
            self._apply_sort()
            self.refreshed.emit()
            return
        self.beginResetModel()
        self._apply_sort()
        self.endResetModel()

    def _sorted(self, rows):
        column, order = self._sort
        if column < 0:
            return list(rows)
        key = self.SORT_KEYS[column]
        if column == NAME:
            key = lambda r: (display_name(r, self.use_titles).lower(), r["name"].lower())  # noqa: E731
        return sorted(rows, key=key, reverse=order == Qt.SortOrder.DescendingOrder)

    def _apply_sort(self):
        self.rows = self._sorted(self._library_order)
        self._index_of = {r["path"]: i for i, r in enumerate(self.rows)}

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        """Called by the list view's header. Keeps the selection on the same models."""
        self._sort = (column, order)
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        paths = [self.rows[i.row()]["path"] for i in old]
        self._apply_sort()
        self.changePersistentIndexList(old, [self.index(self._index_of[p], i.column()) for p, i in zip(paths, old)])
        self.layoutChanged.emit()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return COLUMNS[section]
            if role == Qt.ItemDataRole.TextAlignmentRole and section == SIZE:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.rows[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if column == NAME:
                return display_name(row, self.use_titles)
            if column == DIMS:
                return format_dims(row)
            if column == SIZE:
                return human_size(row["size"])
            if column == KIND:
                return row["ext"].upper()
            if column == MODIFIED:
                return QLocale().toString(
                    QDateTime.fromSecsSinceEpoch(int(row["mtime"])), QLocale.FormatType.ShortFormat
                )
            if column == TAGS:
                return row["tags"]
        if role == Qt.ItemDataRole.DecorationRole and column == NAME:
            # An icon, not a pixmap: views draw a pixmap at its own size but scale an icon to their icon size.
            pm = self.thumbs.pixmap(row)
            if pm is not None:
                return QIcon(pm)
            return self._broken if self.thumbs.failed(row) else self._loading
        if role == Qt.ItemDataRole.TextAlignmentRole and column == SIZE:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.ForegroundRole and row["folder"] in self.unavailable:
            return UNAVAILABLE_GREY
        if role == Qt.ItemDataRole.ToolTipRole:
            text = f"{row['name']}.{row['ext']}"
            shown = display_name(row, self.use_titles)
            if shown != row["name"]:
                text = f"{shown}\n{text}"
            if self.show_details:
                text += "\n" + hover_details(row)
            if self.show_full_path:
                text += "\n" + wrap_path(row["path"])
            if row["folder"] in self.unavailable:
                text += "\nNot connected"
            return text
        if role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def refresh_path(self, path, **fields):
        i = self._index_of.get(path)
        if i is not None:
            self.rows[i].update(fields)
            self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLUMNS) - 1))

    def update_rows(self, rows, **fields):
        """Change fields of several rows, with one repaint."""
        for row in rows:
            row.update({name: value(row) if callable(value) else value for name, value in fields.items()})
        self.refreshed.emit()

    def row_at(self, index):
        return self.rows[index.row()] if index.isValid() else None


def shared_tags(rows):
    """(tags every row has, [(tag, rows)] that only some have, most used first)"""
    counts, spelling = {}, {}
    for row in rows:
        for tag in split_tags(row["tags"]):
            counts[tag.lower()] = counts.get(tag.lower(), 0) + 1
            spelling.setdefault(tag.lower(), tag)
    some = sorted((k for k in counts if counts[k] < len(rows)), key=lambda k: (-counts[k], k))
    return [spelling[k] for k in counts if counts[k] == len(rows)], [(spelling[k], counts[k]) for k in some]


class FlowLayout(QLayout):
    """Lays widgets out left to right, wrapping onto new lines, like words in a paragraph."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), move=False)

    def setGeometry(self, rect):
        height_before = self.minimumSize().height()
        super().setGeometry(rect)
        self._arrange(rect, move=True)
        if self.minimumSize().height() != height_before:
            self.invalidate()  # the wrap changed with the width: ask the parent for a new height

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        # As tall as the wrapped lines need at the current width, so parent layouts make room for them.
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.sizeHint())
        width = max(self.geometry().width(), size.width())
        return QSize(size.width(), self._arrange(QRect(0, 0, width, 0), move=False))

    def _arrange(self, rect, move):
        x, y, line_height = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_height:
                x, y = rect.x(), y + line_height + self._spacing
                line_height = 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y()


class TagChip(QFrame):
    """One tag as a rounded pill: click the name to search for it, click × to remove it."""

    clicked = Signal(str)
    removed = Signal(str)
    HEIGHT = 24

    def __init__(self, tag, parent=None):
        super().__init__(parent)
        self.tag = tag
        self.setObjectName("chip")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(self.HEIGHT)
        self.setStyleSheet(
            f"#chip {{ background: rgba(66, 120, 220, 0.16); border-radius: {self.HEIGHT // 2}px; }}"
            "#chip:hover { background: rgba(66, 120, 220, 0.26); }"
        )
        name = QLabel(f'<a href="search" style="text-decoration: none; color: palette(text);">{html.escape(tag)}</a>')
        name.setToolTip(f"Search for “{tag}”")
        name.linkActivated.connect(lambda _: self.clicked.emit(tag))
        remove = QLabel('<a href="remove" style="text-decoration: none; color: #7a7a85; font-weight: 600;">×</a>')
        remove.setToolTip(f"Remove the tag “{tag}”")
        remove.linkActivated.connect(lambda _: self.removed.emit(tag))
        for label in (name, remove):
            label.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 8, 0)
        layout.setSpacing(6)
        layout.addWidget(name)
        layout.addWidget(remove)


class TagEditor(QWidget):
    """The selected model's tags as chips, with a field and an Add Tag button for new ones. For several models, the
    chips are the tags they all have, and a line below names those that only some have."""

    tagsChanged = Signal(str)  # comma-separated, as stored
    tagClicked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tags = []
        self.chips = QWidget()
        self.flow = FlowLayout(self.chips)
        self.empty = QLabel("No tags yet")
        self.empty.setStyleSheet("color: #8a8a92;")
        # Same height as a chip, so the "Tags" label lines up with the first line either way.
        self.empty.setFixedHeight(TagChip.HEIGHT)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.some = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        feedback.fade(self.some)
        self.input = QLineEdit(placeholderText="New tag, e.g. PETG")
        self.input.setToolTip("Type a tag and press Enter. Separate several with commas.")
        self.input.returnPressed.connect(self.add_from_input)
        self.add_button = QPushButton("Add Tag")
        self.add_button.setToolTip("Add what you typed as a tag")
        self.add_button.clicked.connect(self.add_from_input)
        self.add_button.setEnabled(False)
        self.input.textChanged.connect(lambda text: self.add_button.setEnabled(bool(split_tags(text))))
        self.completions = QStringListModel(self)
        completer = QCompleter(self.completions, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.input.setCompleter(completer)

        entry = QHBoxLayout()
        entry.setContentsMargins(0, 0, 0, 0)
        entry.addWidget(self.input, 1)
        entry.addWidget(self.add_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.empty)
        layout.addWidget(self.chips)
        layout.addWidget(self.some)
        layout.addLayout(entry)

    def set_tags(self, text, on_some=(), models=1):
        """The tags to show; for several models, also [(tag, models)] of those only some have."""
        self._tags = split_tags(text)
        self.some.setText("On some: " + ", ".join(f"{tag} ({n:,})" for tag, n in on_some))
        self.some.setVisible(bool(on_some))
        self.empty.setText("No tags yet" if models == 1 else "No tags that all of them have")
        while self.flow.count():
            self.flow.takeAt(0).widget().deleteLater()
        for tag in self._tags:
            chip = TagChip(tag)
            chip.clicked.connect(self.tagClicked)
            chip.removed.connect(self.remove)
            self.flow.addWidget(chip)
        self.empty.setVisible(not self._tags)
        self.chips.setVisible(bool(self._tags))
        self.chips.updateGeometry()

    def set_completions(self, tags):
        self.completions.setStringList(tags)

    def add_from_input(self):
        have = {t.lower() for t in self._tags}
        new = [t for t in split_tags(self.input.text()) if t.lower() not in have]
        self.input.clear()
        if new:
            self._changed(self._tags + new)

    def remove(self, tag):
        self._changed([t for t in self._tags if t != tag])

    def _changed(self, tags):
        self.tagsChanged.emit(", ".join(tags))  # the window saves them and shows the result


class TypeFilter(QComboBox):
    """Which types of file to show: a drop-down of check boxes. None ticked, or all of them, is all types."""

    changed = Signal()
    ALL = "All types"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.types = []  # those ticked, in the menu's order; empty for all types
        self.addItem(self.ALL)  # the only item: the text shown on the closed drop-down
        self.setMinimumContentsLength(10)
        self.menu = QMenu("File &Type", self)
        self.all_box = self._add_box(self.ALL, lambda: self.set_types([]))
        self.menu.addSeparator()
        self.boxes = {}
        for name in TYPE_FILTERS:
            label = "Other types" if name == "Other" else name
            self.boxes[name] = self._add_box(label, self._ticked)
        self.set_types([])

    def _add_box(self, label, slot):
        """A real check box: the menu stays open while it is clicked, and a Mac shows the unticked ones too."""
        box = QCheckBox(label)
        box.setStyleSheet("QCheckBox { padding: 4px 14px; }")
        box.clicked.connect(slot)
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(box)
        self.menu.addAction(action)
        return box

    def _ticked(self):
        self.set_types([name for name, box in self.boxes.items() if box.isChecked()])

    def set_types(self, types):
        types = [name for name in TYPE_FILTERS if name in types]
        if len(types) == len(TYPE_FILTERS):
            types = []
        self.all_box.setChecked(not types)
        for name, box in self.boxes.items():
            box.setChecked(name in types)
        self.setItemText(0, ", ".join(types) if len(types) < 3 else f"{len(types)} types")
        if not types:
            self.setItemText(0, self.ALL)
        if types != self.types:
            self.types = types
            self.changed.emit()

    def exts(self):
        """The file extensions to show, or None for all of them, other than those in not_exts()."""
        return None if "Other" in self.types else [ext for name in self.types for ext in TYPE_FILTERS[name]] or None

    def not_exts(self):
        """With Other ticked: the file extensions to leave out, as any others are shown."""
        if "Other" not in self.types:
            return None
        return [ext for name, exts in TYPE_FILTERS.items() if name not in self.types for ext in exts]

    def showPopup(self):
        self.menu.setMinimumWidth(self.width())
        self.menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
        self.hidePopup()


class ShowingBar(QWidget):
    """The line above the models that says which ones are being shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setMinimumWidth(1)  # so that a long folder name doesn't widen the window
        self.all_types = QPushButton("Show All Types")
        self.all_types.setToolTip("Stop showing only some types of file")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.addWidget(self.text, 1)
        layout.addWidget(self.all_types)
        sort_label = QLabel("Sort by:")
        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.setToolTip("Choose the order. In the list view, you can also click a column header.")
        sort_label.setBuddy(self.sort)
        layout.addWidget(sort_label)
        layout.addWidget(self.sort)
        self.setFixedHeight(max(self.all_types.sizeHint().height(), self.sort.sizeHint().height()) + 8)  # the same with and without the button

    def show_loading(self):
        self.text.setText("Loading…")

    def show_what(self, place, types, search, count):
        parts = [place, ", ".join(types) + " only" if types else "All file types"]
        if search:
            parts.append(f"“{search if len(search) <= 40 else search[:39] + '…'}”")
        parts.append(f"{count:,} model{'' if count == 1 else 's'}")
        self.text.setText("Showing:  " + "  ·  ".join(parts))
        self.all_types.setVisible(bool(types))


class EmptyPage(QWidget):
    """Shown when no folder is selected, or there are no models to show: the logo's dragon and a message."""

    DRAGON = 220  # points high, or less in a small window

    def __init__(self, parent=None):
        super().__init__(parent)
        self.picture = QPixmap(str(ICON_DIR / "dragon.png"))
        self.dragon = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.dragon.setMinimumSize(1, 1)  # so that it can shrink
        self.text = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.text.setStyleSheet("font-size: 18px; color: #8a8a92; padding: 20px 40px;")
        layout = QVBoxLayout(self)
        layout.addStretch()
        layout.addWidget(self.dragon)
        layout.addWidget(self.text)
        layout.addStretch()
        self._render()

    def setText(self, text):
        self.text.setText(text)
        self._render()

    def _render(self):
        ratio = self.devicePixelRatioF()
        height = max(60, min(self.DRAGON, self.height() - self.text.heightForWidth(self.width()) - 30))
        pm = self.picture.scaledToHeight(round(height * ratio), Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(ratio)
        self.dragon.setPixmap(pm)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._render()


class SidebarLogo(QWidget):
    """The app's logo at the top of the sidebar. The − button folds it down to a slim row with a
    small icon and the app name; + (or clicking the small icon) brings it back."""

    LARGE = 128
    SMALL = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        self.icon = QIcon(str(ICON_DIR / "icon.png"))

        self.large = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.large.setToolTip(APP_NAME)
        self.small = QLabel()
        self.small.setCursor(Qt.CursorShape.PointingHandCursor)
        self.small.setToolTip("Show the logo")
        self.small.mousePressEvent = lambda _event: self.set_minimized(False)
        self.title = QLabel(APP_NAME)
        self.title.setStyleSheet("font-weight: 600;")
        self.button = QToolButton(autoRaise=True)
        self.button.setFixedSize(20, 20)
        self.button.setStyleSheet("QToolButton { font-size: 14px; font-weight: 600; padding: 0; }")
        self.button.clicked.connect(lambda: self.set_minimized(not self.minimized))

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        top.addWidget(self.small)
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(self.button, alignment=Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 6, 6)
        layout.setSpacing(0)
        layout.addLayout(top)
        layout.addWidget(self.large)

        self.minimized = False
        self.set_minimized(QSettings().value("logo_minimized", False, type=bool))

    def set_minimized(self, minimized):
        self.minimized = minimized
        self.large.setVisible(not minimized)
        self.small.setVisible(minimized)
        self.title.setVisible(minimized)
        self.button.setText("+" if minimized else "−")
        self.button.setToolTip("Show the logo" if minimized else "Minimize the logo")
        self._render()
        QSettings().setValue("logo_minimized", minimized)

    def _render(self):
        # Rendered at the screen's pixel density, so the logo stays sharp on Retina displays.
        ratio = self.devicePixelRatioF()
        for label, size in ((self.large, self.LARGE), (self.small, self.SMALL)):
            pm = self.icon.pixmap(QSize(size, size), ratio)
            label.setPixmap(pm)
            label.setFixedHeight(size)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self._render()


def library_path():
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)) / "library.sqlite3"


class DetailsPanel(QWidget):
    MAX_META_SHOWN = 400

    def __init__(self, docs_for, unavailable, parent=None):
        super().__init__(parent)
        self.row = None
        self.use_titles = True  # head the panel with the name from inside the file
        self.docs_for = docs_for  # path -> document paths that describe the model
        self.unavailable = unavailable  # library folders that are not connected
        self.selected = lambda: []  # every selected row; set by the window
        self.name = NameLabel()
        self.name.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.kind, self.size, self.dims, self.tris = QLabel(), QLabel(), QLabel(), QLabel()
        self.file = NameLabel()
        self.file.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.folder = NameLabel()
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.docs = QLabel(wordWrap=True)
        self.docs.setTextFormat(Qt.TextFormat.RichText)
        self.docs.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.meta = QLabel(wordWrap=True)
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        feedback.fade(self.meta)
        self.tags = TagEditor()
        self.favorite = QCheckBox("★ Favorite")
        self.favorite.setToolTip(tip("Add to or remove from Favorites", "Ctrl+D"))
        self.reveal = QPushButton(f"Show in {desktop.FILE_MANAGER}")
        self.open = QPushButton("Open in slicer / default app")

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("File", self.file)
        form.addRow("Type", self.kind)
        form.addRow("File size", self.size)
        form.addRow("Dimensions", self.dims)
        form.addRow("Triangles", self.tris)
        form.addRow("Location", self.folder)
        form.addRow("Documents", self.docs)
        form.addRow("In the file", self.meta)
        # Line the label up with the first line of the tags, not the middle of the whole tag area.
        tags_label = QLabel("Tags")
        tags_label.setFixedHeight(TagChip.HEIGHT)
        tags_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.addRow(tags_label, self.tags)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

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
        previous, self.row = self.row, row
        for w in (self.tags, self.favorite, self.reveal, self.open):
            w.setEnabled(row is not None)
        if row is None:
            self.name.setText("No model selected")
            for w in (self.file, self.kind, self.size, self.dims, self.tris, self.folder, self.docs, self.meta):
                w.setText("—")
            self.tags.set_tags("")
            self.tags.input.clear()
            self.favorite.setChecked(False)
            self._explain_buttons("Select a model first")
            return
        connected = row["folder"] not in self.unavailable
        self.reveal.setEnabled(connected)
        self.open.setEnabled(connected)
        self._explain_buttons("" if connected else "This file's drive or folder isn't connected")
        self.name.setText(display_name(row, self.use_titles))
        self.file.setText(f"{row['name']}.{row['ext']}")
        self.kind.setText(row["ext"].upper())
        self.size.setText(human_size(row["size"]))
        self.dims.setText(format_dims(row))
        if f".{row['ext']}" in GCODE_EXTS:
            self.tris.setText("—")  # printed lines, not a mesh
        else:
            self.tris.setText("…" if row.get("tris") is None else f"{row['tris']:,}")
        self.folder.setText(str(Path(row["path"]).parent) + ("" if connected else "  (not connected)"))
        docs = self.docs_for(row["path"])
        self.docs.setText(
            "<br>".join(
                f'<a href="{html.escape(QUrl.fromLocalFile(d).toString())}">{html.escape(Path(d).name)}</a>' for d in docs
            )
            or "—"
        )
        self.docs.setToolTip("\n".join(docs))
        meta = row.get("meta") or ""
        if len(meta) > self.MAX_META_SHOWN:
            meta = meta[: self.MAX_META_SHOWN].rsplit(" ", 1)[0] + " …"
        self.meta.setText(meta or "—")
        same_model = previous is not None and previous["path"] == row["path"]
        self.tags.set_tags(row["tags"])
        if not same_model:
            self.tags.input.clear()  # a half-typed tag belongs to the model it was typed for
        self.favorite.blockSignals(True)
        self.favorite.setChecked(bool(row["favorite"]))
        self.favorite.setText("★ Favorite")
        rows = self.selected()
        if len(rows) > 1:
            self._show_several(rows)
        self.favorite.blockSignals(False)

    def _show_several(self, rows):
        """Several models are selected: what they share, and their tags and favorite, which are changed together."""
        self.name.setText(f"{len(rows):,} models selected")
        for w in (self.file, self.dims, self.tris, self.docs, self.meta):
            w.setText("—")
        self.docs.setToolTip("")
        self.kind.setText(", ".join(sorted({r["ext"].upper() for r in rows})))
        self.size.setText(human_size(sum(r["size"] for r in rows)) + " in all")
        folders = {os.path.dirname(r["path"]) for r in rows}
        self.folder.setText(folders.pop() if len(folders) == 1 else f"{len(folders):,} folders")
        on_all, on_some = shared_tags(rows)
        self.tags.set_tags(", ".join(on_all), on_some, len(rows))
        favorites = sum(bool(r["favorite"]) for r in rows)
        self.favorite.setChecked(favorites == len(rows))
        if 0 < favorites < len(rows):
            self.favorite.setText(f"★ Favorite ({favorites:,} of {len(rows):,})")
        self.reveal.setEnabled(False)
        self.open.setEnabled(False)
        self._explain_buttons("Select just one model to use this")

    def _explain_buttons(self, why_not=""):
        """Hover text for the two buttons: what they do, or why they can't be used."""
        self.reveal.setToolTip(why_not or tip("Show the file in its folder", "Ctrl+Shift+R"))
        self.open.setToolTip(why_not or tip("Choose the app in Edit → Settings… → Slicer", "Ctrl+Return"))


class MainWindow(QMainWindow):
    scanFinished = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setAcceptDrops(True)

        cache_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))
        self.library = Library(library_path())
        self._copy_thread = None
        self._copy_again = False  # the second location wasn't reachable, or there has been another backup since
        self.backups_copied = None  # whether the last copy to the second location worked; None before the first
        self.library.history_saved = self.copy_backups
        self.library.save_history("App opened")
        self.default_thumbnail_dir = cache_dir / "thumbnails"
        thumbnail_dir, self.thumbs_fallback = settings.thumbnail_dir(self.default_thumbnail_dir)
        self.thumbs = ThumbnailManager(thumbnail_dir, THUMB_SIZE, self)
        self.indexer = IndexThread(self.library.db_path, self)
        self._index_again = False  # asked for while it was running
        self._looking = None  # the import window's thread, while it is open
        self.keep_awake = desktop.KeepAwake()
        self._just_found = {}  # folder -> what the import window found in it, for the next scan
        self.indexer.batchSaved.connect(self._on_index_batch)
        self.indexer.finished.connect(self._on_index_finished)
        self._closing = False
        self.thumbs.ready.connect(self._on_thumbnail)
        self.activity_log = activity.Log()
        self.activity_dialog = None
        self.scan_history = {}  # folder -> how its latest scan went, for the Activity window
        self.indexer.log = self.activity_log.add
        self.scan_thread = None
        self._scan_queue = []
        self._search = None  # the SearchThread whose models are to be shown; it waits for the one running
        self._search_running = None
        self._query_shown = None
        self._model_count = 0
        self._found_stats = {}  # dimensions saved since that search began
        self._stats_changes = 0
        self._indexed_any = self._indexed_names = False  # since the models were last refreshed
        self.unavailable = set()  # library folders that are missing, e.g. on a drive that is not connected
        self._availability_thread = None
        self.view_mode = "medium"
        self._previewing = False

        self._build_toolbar()
        self._build_body()
        self._build_status()
        self._build_menus()

        self._search_seconds = 0  # how long the latest one took
        self.search_timer = QTimer(self, singleShot=True, interval=200)
        self.search_timer.timeout.connect(self._on_search)
        # While indexing, refresh search results now and then, so newly indexed matches appear.
        self.index_refresh_timer = QTimer(self, singleShot=True, interval=1500)
        self.index_refresh_timer.timeout.connect(self._on_index_progress)
        self.status_timer = QTimer(self, interval=500)
        self.status_timer.timeout.connect(self._update_status)
        self.status_timer.start()

        # Notice drives and shares connecting and disconnecting, and rescan folders that come back.
        self.mount_watcher = QFileSystemWatcher([p for p in desktop.mount_roots() if os.path.isdir(p)], self)
        self.mount_settle_timer = QTimer(self, singleShot=True, interval=2000)  # give a new drive time to mount
        self.mount_watcher.directoryChanged.connect(lambda *_: self.mount_settle_timer.start())
        self.mount_settle_timer.timeout.connect(self.check_folders)
        self.availability_timer = QTimer(self, interval=AVAILABILITY_CHECK_MS)
        self.availability_timer.timeout.connect(self.check_folders)
        self.availability_timer.start()
        # Windows: drive letters appearing or disappearing (USB drives, mapped network drives).
        self._drives = desktop.drives_signature()
        self.drive_poll_timer = QTimer(self, interval=DRIVE_POLL_MS)
        self.drive_poll_timer.timeout.connect(self._poll_drives)
        if self._drives is not None:
            self.drive_poll_timer.start()

        saved = QSettings()
        if saved.value("geometry"):
            self.restoreGeometry(saved.value("geometry"))
        else:
            self.resize(1400, 860)
        if saved.value("list_header"):
            self.list.header().restoreState(saved.value("list_header"))
        self.set_view_mode(saved.value("view_mode", "medium"))
        self.update_open_labels()

        self._reload_sidebar()
        self.refresh_soon()
        self.copy_backups()
        self.start_indexing()  # anything left over from last time
        if self.library.folders():
            self.rescan()

    # ---- layout ----

    def _build_toolbar(self):
        tb = QToolBar("Main", movable=False)
        tb.setIconSize(QSize(16, 16))
        self.addToolBar(tb)

        add = QAction("＋ Add Folder", self)
        add.setToolTip(tip("Add a folder of 3D models. You can also drag one onto the window.", "Ctrl+O"))
        add.triggered.connect(self.choose_folder)
        tb.addAction(add)
        rescan = QAction("⟳ Rescan", self)
        rescan.setToolTip(tip("Look for new, moved and deleted files in all your folders", "Ctrl+R"))
        rescan.triggered.connect(self.rescan)
        tb.addAction(rescan)
        tb.addSeparator()

        # View buttons: list, small / medium / large previews, full-screen preview.
        tb.setIconSize(QSize(20, 20))
        self.view_actions = {}
        group = QActionGroup(self)
        group.setExclusive(True)
        views = [
            ("list", "List View"),
            ("small", "Small Previews"),
            ("medium", "Medium Previews"),
            ("large", "Large Previews"),
        ]
        for number, (mode, label) in enumerate(views, start=1):
            action = QAction(toolbar_icon(VIEW_ICONS[mode]), label, self, checkable=True)
            action.setShortcut(QKeySequence(f"Ctrl+{number}"))
            action.setToolTip(tip(label, action.shortcut()))
            action.triggered.connect(lambda _checked, m=mode: self.set_view_mode(m))
            group.addAction(action)
            tb.addAction(action)
            tb.widgetForAction(action).setStyleSheet(VIEW_BUTTON_STYLE)
            self.view_actions[mode] = action

        self.preview_action = QAction(QIcon(str(ICON_DIR / "icon.png")), "Full-Screen Preview", self, checkable=True)
        self.preview_action.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self.preview_action.setToolTip("Full-screen preview  (Space; Esc to leave, ← → for other models)")
        self.preview_action.toggled.connect(self.set_preview)
        tb.addAction(self.preview_action)
        tb.addSeparator()

        self.search = QLineEdit(placeholderText="Search names, tags, folders, readmes, PDFs…", clearButtonEnabled=True)
        self.search.setMinimumWidth(320)
        self.search.setToolTip(
            tip("Finds models that match every word", "Ctrl+F") + '\nFor an exact tag, type tag:PETG or tag:"two words"'
        )
        self.search.textChanged.connect(lambda: self.search_timer.start())
        tb.addWidget(self.search)

        self.coffee_action = QAction(feedback.COFFEE_TEXT, self)
        self.coffee_action.setToolTip("Enjoying Hoardling3D? Buy the maker a coffee on Venmo")
        self.coffee_action.triggered.connect(feedback.buy_coffee)
        self.coffee_button = QToolButton()
        self.coffee_button.setDefaultAction(self.coffee_action)
        self.coffee_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.coffee_button.setStyleSheet(
            "QToolButton { background: #008cff; color: white; font-weight: 600;"
            " border: none; border-radius: 12px; padding: 4px 12px; margin: 0 6px; }"
            "QToolButton:hover { background: #0074d4; }"
            "QToolButton:pressed { background: #005fae; }"
        )

        self.type_filter = TypeFilter()
        self.type_filter.setToolTip("Choose which types of file to show")
        self.type_filter.changed.connect(self._on_search)
        tb.addWidget(self.type_filter)

        tb.addWidget(self.coffee_button)

        # Shortcuts that only work in full-screen preview.
        self.preview_shortcuts = [
            QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=lambda: self.set_preview(False)),
            QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=lambda: self._step(1)),
            QShortcut(QKeySequence(Qt.Key.Key_Down), self, activated=lambda: self._step(1)),
            QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=lambda: self._step(-1)),
            QShortcut(QKeySequence(Qt.Key.Key_Up), self, activated=lambda: self._step(-1)),
        ]
        for shortcut in self.preview_shortcuts:
            shortcut.setEnabled(False)

    def _build_body(self):
        self.sidebar = QListWidget()
        self.sidebar.setMinimumWidth(180)
        self.sidebar.currentItemChanged.connect(lambda *_: self.refresh_soon())
        self.sidebar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sidebar.customContextMenuRequested.connect(self._sidebar_menu)

        self.models = ModelTable(self.thumbs, self)
        self.models.unavailable = self.unavailable
        self.grid = QListView()
        self.grid.setModel(self.models)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setLayoutMode(QListView.LayoutMode.Batched)  # show the first ones right away, then place the rest
        self.grid.setBatchSize(LAYOUT_BATCH)
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        self.grid.setItemDelegate(GridDelegate(self.grid))

        # File-browser-style list. It shares the grid's selection, so switching views keeps the selected model.
        self.list = QTreeView()
        self.list.setModel(self.models)
        self.list.setSelectionModel(self.grid.selectionModel())
        self.list.setRootIsDecorated(False)
        self.list.setItemsExpandable(False)
        self.list.setUniformRowHeights(True)
        self.list.setAlternatingRowColors(True)
        self.list.setAllColumnsShowFocus(True)
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setIconSize(QSize(LIST_ICON_SIZE, LIST_ICON_SIZE))
        header = self.list.header()
        header.setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        header.setSortIndicatorClearable(True)
        header.setStretchLastSection(True)
        for column, width in [(NAME, 320), (DIMS, 190), (SIZE, 80), (KIND, 60), (MODIFIED, 150)]:
            header.resizeSection(column, width)
        self.list.setSortingEnabled(True)

        for view in (self.grid, self.list):
            view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            view.doubleClicked.connect(self._open_current)
            self.models.refreshed.connect(view.viewport().update)
            view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            view.customContextMenuRequested.connect(lambda pos, v=view: self._item_menu(v, pos))
        self.grid.selectionModel().currentChanged.connect(self._on_select)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self._on_selection())

        self.empty = EmptyPage()
        self.center = QStackedWidget()
        self.center.addWidget(self.grid)
        self.center.addWidget(self.list)
        self.center.addWidget(self.empty)
        self.showing = ShowingBar()
        self.sort = self.showing.sort
        self.sort.currentTextChanged.connect(self._on_sort_menu)
        self.showing.all_types.clicked.connect(lambda: self.type_filter.set_types([]))
        self.center_panel = QWidget()
        middle = QVBoxLayout(self.center_panel)
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(0)
        middle.addWidget(self.showing)
        middle.addWidget(self.center, 1)

        self.viewer = ModelViewer()
        self.viewer.meshLoaded.connect(self._on_mesh_loaded)
        self.details = DetailsPanel(self.library.docs_for, self.unavailable)
        self.details.selected = self._selected_rows
        self.details.tags.tagsChanged.connect(self._save_tags)
        self.details.tags.tagClicked.connect(self.search.setText)
        self.details.tags.set_completions(self.library.all_tags())
        self.details.favorite.toggled.connect(self._save_favorite)
        self.details.reveal.clicked.connect(lambda: self.details.row and desktop.reveal(self.details.row["path"]))
        self.details.open.clicked.connect(self._open_current)

        self.right_split = QSplitter(Qt.Orientation.Vertical)
        self.right_split.addWidget(self.viewer)
        self.right_split.addWidget(self.details)
        self.right_split.setStretchFactor(0, 3)
        self.right_split.setStretchFactor(1, 1)

        # The sidebar: the logo, then the library list.
        self.logo = SidebarLogo()
        self.sidebar_panel = QWidget()
        side = QVBoxLayout(self.sidebar_panel)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(0)
        side.addWidget(self.logo)
        side.addWidget(self.sidebar, 1)

        self.main_split = QSplitter()
        self.main_split.addWidget(self.sidebar_panel)
        self.main_split.addWidget(self.center_panel)
        self.main_split.addWidget(self.right_split)
        self.main_split.setStretchFactor(1, 3)
        self.main_split.setStretchFactor(2, 2)
        self.main_split.setSizes([200, 700, 500])
        self.activity = activity.ActivityBar()
        self.activity.details.connect(self.show_activity)
        everything = QWidget()
        column = QVBoxLayout(everything)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.main_split, 1)
        column.addWidget(self.activity)
        self.setCentralWidget(everything)

    def _build_menus(self):
        """A Windows-style menu bar: File, Edit, View, Help, inside the window on every platform."""
        bar = self.menuBar()
        bar.setNativeMenuBar(False)  # on a Mac, keep it in the window instead of the top of the screen
        bar.setStyleSheet(
            "QMenuBar { padding: 2px 4px; }"
            "QMenuBar::item { padding: 4px 10px; border-radius: 4px; background: transparent; }"
            "QMenuBar::item:selected, QMenuBar::item:pressed { background: rgba(127, 127, 127, 0.18); }"
        )
        finder = desktop.FILE_MANAGER

        def action(menu, text, slot, shortcut=None):
            act = menu.addAction(text, slot)
            if shortcut:
                act.setShortcuts([QKeySequence(k) for k in shortcut] if isinstance(shortcut, list) else [QKeySequence(shortcut)])
            return act

        # File
        file_menu = bar.addMenu("&File")
        action(file_menu, "&Add Folder…", self.choose_folder, "Ctrl+O")
        action(file_menu, "&Rescan All Folders", self.rescan, ["Ctrl+R", "F5"])
        file_menu.addSeparator()
        self.model_actions = [
            action(file_menu, "&Open in Slicer / Default App", self._open_current, "Ctrl+Return"),
            action(file_menu, f"Show in {finder}", self._reveal_current, "Ctrl+Shift+R"),
        ]
        file_menu.addSeparator()
        action(file_menu, "E&xit", self.close, "Ctrl+Q")

        # Edit
        edit_menu = bar.addMenu("&Edit")
        action(edit_menu, "&Find…", self._focus_search, "Ctrl+F")
        action(edit_menu, "Select &All Models", lambda: self._items_view().selectAll(), "Ctrl+A")
        edit_menu.addSeparator()
        self.favorite_action = action(edit_menu, "Add to &Favorites", self._toggle_current_favorite, "Ctrl+D")
        self.model_actions += [
            self.favorite_action,
            action(edit_menu, "Add &Tag", self._focus_tags, "Ctrl+T"),
            action(edit_menu, "Regenerate &Preview", lambda: [self._regenerate(r) for r in self._selected_rows()]),
        ]
        edit_menu.addSeparator()
        action(edit_menu, "&Manage Tags…", self.manage_tags, "Ctrl+Shift+T")
        action(edit_menu, "Restore Tags and Favorites from &Backup…", self.restore_backup)
        action(
            edit_menu,
            f"Show Backups in {finder}",
            self._show_backups,
        )
        edit_menu.addSeparator()
        action(edit_menu, "&Settings…", self.show_settings, "Ctrl+,")
        edit_menu.aboutToShow.connect(self._update_model_actions)
        file_menu.aboutToShow.connect(self._update_model_actions)

        # View
        view_menu = bar.addMenu("&View")
        for mode in VIEW_MODES:
            view_menu.addAction(self.view_actions[mode])
        view_menu.addSeparator()
        view_menu.addAction(self.preview_action)
        action(view_menu, "&Activity…", self.show_activity)
        view_menu.addSeparator()
        self._combo_menu(view_menu, "&Sort By", self.sort)
        view_menu.addMenu(self.type_filter.menu)
        view_menu.addSeparator()
        self.full_path_action = view_menu.addAction("Full &Path on Hover")
        self.full_path_action.setCheckable(True)
        self.full_path_action.toggled.connect(self._set_show_full_path)
        self.full_path_action.setChecked(QSettings().value("show_full_path", False, type=bool))
        self.details_action = view_menu.addAction("Model &Details on Hover")
        self.details_action.setCheckable(True)
        self.details_action.toggled.connect(self._set_show_details)
        self.details_action.setChecked(QSettings().value("show_details", False, type=bool))
        self.titles_action = view_menu.addAction("Use Internal &Names")
        self.titles_action.setCheckable(True)
        self.titles_action.setChecked(QSettings().value("use_titles", True, type=bool))
        self.models.use_titles = self.details.use_titles = self.titles_action.isChecked()
        self.titles_action.toggled.connect(self._set_use_titles)
        view_menu.addSeparator()
        self._appearance_menu(view_menu)

        # Support
        support_menu = bar.addMenu("&Support")
        action(support_menu, "&Report a Bug or Request a Feature…", self.report_issue)
        action(support_menu, "Get the &Source Code on GitHub", feedback.open_source_page)
        support_menu.addSeparator()
        support_menu.addAction(self.coffee_action)

        # Help
        help_menu = bar.addMenu("&Help")
        action(help_menu, "&Keyboard Shortcuts", self._show_shortcuts, "F1")
        help_menu.addSeparator()
        action(help_menu, f"&About {APP_NAME}", self._show_about)

        self._update_model_actions()

    def _appearance_menu(self, parent):
        menu = parent.addMenu("App&earance")
        group = QActionGroup(menu)
        self.theme_actions = {}
        for key, (label, _scheme) in settings.THEMES.items():
            act = menu.addAction(label, lambda k=key: settings.set_theme(k))
            act.setCheckable(True)
            group.addAction(act)
            self.theme_actions[key] = act
        self.theme_actions[settings.theme()].setChecked(True)

    def _combo_menu(self, parent, title, combo):
        """A submenu of radio items that mirrors a toolbar combo box."""
        menu = parent.addMenu(title)
        group = QActionGroup(menu)
        items = {}
        for i in range(combo.count()):
            text = combo.itemText(i)
            act = menu.addAction(text, lambda t=text: combo.setCurrentText(t))
            act.setCheckable(True)
            group.addAction(act)
            items[text] = act
        items[combo.currentText()].setChecked(True)
        combo.currentTextChanged.connect(lambda t: items[t].setChecked(True))

    def manage_tags(self):
        dialog = tags.TagManagerDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def tags_changed(self):
        """Show tags changed across the library."""
        self.refresh_soon()
        self.details.tags.set_completions(self.library.all_tags())

    def show_search(self, text):
        """Search the whole library, whatever folder or type was being shown."""
        self._show_in_sidebar(ALL_MODELS)
        self.type_filter.set_types([])
        self.search.setText(text)

    def show_settings(self):
        dialog = settings.SettingsDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "view_actions"):
            for mode, act in self.view_actions.items():  # drawn in the text colour, which is now another one
                act.setIcon(toolbar_icon(VIEW_ICONS[mode]))
            QTimer.singleShot(0, self._restyle)  # once every window has the new colors

    def _restyle(self):
        settings.restyle()
        more = self.findChild(QToolButton, "qt_toolbar_ext_button")  # the toolbar's "more" button, in a narrow window
        if more:
            more.setIcon(more.style().standardIcon(QStyle.StandardPixmap.SP_ToolBarHorizontalExtensionButton, None, more))

    def report_issue(self):
        feedback.FeedbackDialog(self).exec()

    def _set_use_titles(self, on):
        """Name models by the title inside the file (e.g. "14_Hose_Barb_Coupler") or by file name."""
        self.models.use_titles = self.details.use_titles = on
        QSettings().setValue("use_titles", on)
        self.models.layoutAboutToBeChanged.emit()
        self.models.layoutChanged.emit()  # the grid and list redraw with the other names
        self.refresh_soon()  # and the Name sort follows them
        self.details.show_row(self.details.row)

    def _set_show_details(self, on):
        self.models.show_details = on
        QSettings().setValue("show_details", on)

    def _set_show_full_path(self, on):
        self.models.show_full_path = on
        QSettings().setValue("show_full_path", on)

    def _update_model_actions(self):
        """Grey out actions that need a selected model, and word the favorite action for it."""
        row = self.details.row
        for act in self.model_actions:
            act.setEnabled(row is not None)
        connected = row is not None and row["folder"] not in self.unavailable
        self.model_actions[0].setText(self._open_label(row, "&Open in"))
        rows = self._selected_rows()
        for act in self.model_actions[:2]:  # open, show in the file browser
            act.setEnabled(connected and len(rows) < 2)
        on = all(r["favorite"] for r in rows) if rows else row is not None and row["favorite"]
        self.favorite_action.setText("Remove from &Favorites" if on else "Add to &Favorites")

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _focus_tags(self):
        if self.details.row:
            self.details.tags.input.setFocus()

    def _toggle_current_favorite(self):
        if self.details.row:
            self.details.favorite.toggle()  # saves through the checkbox

    def _reveal_current(self):
        row = self.details.row
        if row and row["folder"] not in self.unavailable:
            desktop.reveal(row["path"])

    def _show_shortcuts(self):
        lines = []
        for menu in self.menuBar().findChildren(QMenu):
            for act in menu.actions():
                keys = act.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                if keys and not act.isSeparator():
                    lines.append(f"<tr><td>{html.escape(act.text().replace('&', ''))}</td><td>&nbsp;&nbsp;<b>{html.escape(keys)}</b></td></tr>")
        lines.append("<tr><td>Next / previous model in full-screen preview</td><td>&nbsp;&nbsp;<b>→ ←</b></td></tr>")
        lines.append("<tr><td>Leave full-screen preview</td><td>&nbsp;&nbsp;<b>Esc</b></td></tr>")
        box = QMessageBox(self)
        box.setWindowTitle("Keyboard Shortcuts")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText("<table>" + "".join(dict.fromkeys(lines)) + "</table>")
        box.exec()

    def _show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"About {APP_NAME}")
        box.setIconPixmap(QIcon(str(ICON_DIR / "icon.png")).pixmap(96, 96))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)  # the license link opens
        box.setText(f"<h3>{APP_NAME} {__version__}</h3><p><i>Every maker needs a Hoardling.</i></p>"
                    "<p>Organize, browse, find and view your 3D printing files.</p>"
                    "<p>Copyright © 2026 Jim Callahan.<br>Licensed under the "
                    f'<a href="{feedback.REPO_URL}/blob/main/LICENSE.md">PolyForm Shield License 1.0.0</a>.</p>'
                    + ("<p>Binary G-code is read with Prusa's libbgcode, which has its own license (AGPL-3.0): "
                       if bgcode_available() else "<p>It uses other people's work, under their own licenses: ")
                    + f'<a href="{feedback.REPO_URL}/blob/main/THIRD_PARTY.md">third-party software</a>.</p>')
        box.exec()

    def _build_status(self):
        self.status_label = QLabel()
        self.statusBar().addWidget(self.status_label)
        self.statusBar().addPermanentWidget(QLabel(f"{APP_NAME} {__version__}"))

    def _shown(self):
        """What is selected in the sidebar: a folder, or NO_FOLDER, ALL_MODELS or FAVORITES."""
        item = self.sidebar.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else NO_FOLDER

    def _show_in_sidebar(self, key):
        for i in range(self.sidebar.count()):
            if self.sidebar.item(i).data(Qt.ItemDataRole.UserRole) == key:
                self.sidebar.setCurrentRow(i)
                return
        self.sidebar.setCurrentRow(0)

    def _reload_sidebar(self):
        current = self._shown()
        self.sidebar.blockSignals(True)
        self.sidebar.clear()
        for label, key in [("No folder selected", NO_FOLDER), ("All models", ALL_MODELS), ("★ Favorites", FAVORITES)]:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.sidebar.addItem(item)
        for folder in self.library.folders():
            name = Path(folder).name or folder
            item = QListWidgetItem("📁 " + name)
            item.setToolTip(folder)
            if folder in self.unavailable:
                item.setText(f"📁 {name} — not connected")
                item.setForeground(UNAVAILABLE_GREY)
                item.setToolTip(
                    f"{folder}\n\nNot connected, or empty. Its models stay in your library with their tags,\n"
                    "and it is rescanned automatically when it is back."
                )
            item.setData(Qt.ItemDataRole.UserRole, folder)
            self.sidebar.addItem(item)
        self._show_in_sidebar(current)
        self.sidebar.blockSignals(False)

    # ---- library ----

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Add a folder of 3D models")
        if folder:
            self.import_folders([folder])

    def import_folders(self, folders):
        """Ask which types of file to take, then add the folders."""
        folders = list(dict.fromkeys(normalize_folder(f) for f in folders))
        dialog = importing.ImportDialog(folders, parent=QApplication.activeWindow() or self)
        self._looking = dialog.thread_
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        self._looking = None
        if accepted:
            if len(folders) > 1 and self._shown() == NO_FOLDER:
                self._show_in_sidebar(ALL_MODELS)  # rather than just the first of them
            for folder in folders:
                found = dialog.found().get(folder)
                self.add_folder(folder, dialog.choices(), found, dialog.ignored(folder))
        dialog.deleteLater()

    def choose_types(self, folder):
        """Change which types of file are taken from a folder in the library."""
        dialog = importing.ImportDialog([folder], self.library.folder_types(folder), self, self.library.ignored(folder))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.library.set_folder_types(folder, dialog.choices())
            self._rescan_with(folder, dialog.found().get(folder))
        dialog.deleteLater()

    def _rescan_with(self, folder, found):
        """Rescan, using what was just found there, if anything."""
        if found:
            self._just_found[folder] = found
        self._scan_afresh(folder)

    def _scan_afresh(self, folder):
        """Scan with what was just chosen for the folder. A scan that is going on is stopped, and done again after."""
        if self.scan_thread and self.scan_thread.isRunning() and folder in self.scan_thread.folders:
            self._scan_queue += [f for f in self.scan_thread.folders if f != folder and f not in self._scan_queue]
            self.scan_thread.requestInterruption()
        self.rescan([folder])

    def set_ignored(self, folder, paths):
        self.library.set_ignored(folder, paths)
        self._scan_afresh(folder)

    def edit_ignored(self, folder):
        before = self.library.ignored(folder)
        dialog = importing.IgnoredDialog(folder, before, self.library.models_below(folder), self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.ignored() != before:
            self.set_ignored(folder, dialog.ignored())
        dialog.deleteLater()

    def ignore_folder(self, folder, path):
        """Ignore a folder inside a library folder, after asking."""
        count = self.library.models_below(folder)[path]
        text = (
            f"{'Its one model leaves' if count == 1 else f'Its {count:,} models leave'} your library. The files aren't "
            "touched, and tags come back if you stop ignoring it.\n\nTo undo this, right-click "
            f"“{Path(folder).name or folder}” in the sidebar and choose Ignored folders…"
        )
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(self, f"Ignore “{Path(path).name}”?", text, buttons.Yes | buttons.Cancel) == buttons.Yes:
            self.set_ignored(folder, [*self.library.ignored(folder), path])

    def add_folder(self, folder, types=None, found=None, ignored=()):
        """types: {type: whether to take it}, if not the usual. found: what is in the folder, if that is known.
        ignored: folders inside it to leave out."""
        folder = self.library.add_folder(folder)  # normalized, e.g. no trailing slash
        if types:
            self.library.set_folder_types(folder, types)
        if ignored:
            self.library.set_ignored(folder, [*self.library.ignored(folder), *ignored])
        self._reload_sidebar()
        self._rescan_with(folder, found)
        if self._shown() == NO_FOLDER:
            self._show_in_sidebar(folder)

    def folder_added(self, folder):
        """Show and scan a folder that is new in the library, or has new files."""
        self._reload_sidebar()
        self.rescan([folder])

    def rescan(self, folders=None):
        for folder in folders or self.library.folders():
            if folder not in self._scan_queue:
                self._scan_queue.append(folder)
        if self.scan_thread and self.scan_thread.isRunning():
            return  # picked up when the current scan finishes
        self.scan_thread = ScanThread(self._scan_queue, self.library.db_path, self, self.activity_log.add, self._just_found)
        self._scan_queue, self._just_found = [], {}
        self.scan_thread.foundSome.connect(self._on_found_some)
        self.scan_thread.scanned.connect(self._on_scanned)
        self.scan_thread.unavailable.connect(self._on_unavailable)
        self.scan_thread.finished.connect(self._on_scan_finished)
        self.scan_thread.start()

    def _on_found_some(self, folder):
        if folder in self.library.folders():
            self.refresh_soon()

    def _on_scan_finished(self):
        for folder, *result in self.scan_thread.summaries:
            self.scan_history[folder] = (time.time(), *result)
        self._update_activity()
        if self.center.currentWidget() is self.empty:
            self.refresh_soon()  # no longer gathering treasure
        self.scanFinished.emit()
        if self._scan_queue:
            self.rescan(list(self._scan_queue))

    def _on_scanned(self, folder, changed):
        if folder not in self.library.folders():
            return  # removed while scanning
        if folder in self.unavailable:
            self.unavailable.discard(folder)
            self._reload_sidebar()
            changed = True  # it was greyed out
        if self.thumbs.retry_unreachable(folder):
            changed = True
        if changed:
            self.refresh_soon()
            self.start_indexing()

    def _on_unavailable(self, folder):
        """The folder is missing, unreadable or empty: keep its models and tags, and show it as not connected."""
        if folder in self.library.folders() and folder not in self.unavailable:
            self.unavailable.add(folder)
            self._reload_sidebar()
            self.refresh_soon()

    def _poll_drives(self):
        drives = desktop.drives_signature()
        if drives != self._drives:
            self._drives = drives
            self.mount_settle_timer.start()  # check the library folders once the drive has settled

    def check_folders(self):
        """Look, off the main thread, for library folders that have come back or gone away."""
        if self._copy_again and not self._closing:
            self.copy_backups()
        if self._closing or (self._availability_thread and self._availability_thread.isRunning()):
            return
        self._availability_thread = AvailabilityThread(self.library.folders(), self)
        self._availability_thread.checked.connect(self._on_availability)
        self._availability_thread.start()

    def _on_availability(self, result):
        back = [f for f, ok in result.items() if ok and f in self.unavailable]
        gone = [f for f, ok in result.items() if not ok and f not in self.unavailable]
        for folder in gone:
            self._on_unavailable(folder)
        if back:
            self.rescan(back)  # the scan marks them connected again

    def copy_backups(self):
        """Copy the backups to the second location, if there is one (Settings > Storage)."""
        folder, name = settings.second_location()
        if not folder:
            return
        if self._copy_thread and self._copy_thread.isRunning():
            self._copy_again = True
            return
        self._copy_again = False
        self._copy_thread = CopyBackupsThread(self.library.history_dir, folder, name, self)
        self._copy_thread.copied.connect(self._on_backups_copied)
        self._copy_thread.start()

    def _on_backups_copied(self, ok):
        self.backups_copied = ok
        if not ok:
            self._copy_again = True  # tried again with the next folder check

    def restore_backup(self):
        dialog = backups.RestoreDialog(self.library.backups(), self.library.backups_in, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.chosen():
            self._restore(dialog.chosen()["path"], dialog.exact.isChecked())
        dialog.deleteLater()

    def _restore(self, path, exact):
        result = self.library.restore_from_backup(path, exact)
        if result is None:
            QMessageBox.warning(self, "Couldn't restore", "That backup can't be read. Nothing was changed.")
            return
        added, updated, waiting = result
        self._reload_sidebar()
        if added:
            self.rescan(added)
        self.tags_changed()
        message = f"Restored tags and favorites on {updated:,} models."
        if added:
            message += f"\nRe-added {len(added)} folder(s) to the library."
        if waiting:
            message += (
                f"\n{waiting:,} files are not where they were. If they are on a drive that isn't connected, or in a folder "
                "that was just re-added, their tags come back when they are scanned. If they were moved, relink them in "
                "Edit → Manage Tags… → Missing Files."
            )
        QMessageBox.information(self, "Restored", message)

    def _show_backups(self):
        saved = self.library.backups()
        if saved:
            desktop.reveal(str(saved[0]["path"]))

    # ---- search index ----

    def start_indexing(self):
        if self.indexer.isRunning():
            self._index_again = True
        elif not self._closing:
            self._index_again = False
            self.indexer.start(QThread.Priority.LowPriority)

    def _on_index_finished(self):
        # Files added while the indexer was finishing up are picked up by another pass.
        # Ones that couldn't be reached wait until their folder is scanned again.
        if not self._closing and (self._index_again or self.library.index_pending() > len(self.indexer.skipped)):
            self.start_indexing()
        self._on_index_progress(finished=True)

    def _on_index_batch(self, names):
        self._indexed_any = True
        self._indexed_names |= names
        if not self.index_refresh_timer.isActive():
            # Now and then, and less often if it takes long.
            self.index_refresh_timer.start(max(1500, round(self._search_seconds * 10_000)))

    def _on_index_progress(self, finished=False):
        # Newly indexed files can match the search, and can have a name of their own to show.
        if self._indexed_names or (self._indexed_any and (finished or self.search.text().strip())):
            self._indexed_any = self._indexed_names = False
            self.refresh_soon()
        if self.details.row:
            row = self.library.get(self.details.row["path"])
            if row:
                self.details.row.update(row)
                self.details.show_row(self.details.row)

    def _on_search(self):
        if self._shown() == NO_FOLDER and (self.search.text().strip() or self.type_filter.types):
            self._show_in_sidebar(ALL_MODELS)  # refreshes
        else:
            self.refresh_soon()

    def _query(self):
        """What to show, for Library.search."""
        key = self._shown()
        return {
            "text": self.search.text(),
            "ext": self.type_filter.exts(),
            "not_ext": self.type_filter.not_exts(),
            "folder": None if key in (ALL_MODELS, FAVORITES) else key,
            "favorites": key == FAVORITES,
            "sort": self.sort.currentText(),
            "titles": self.models.use_titles,
        }

    def _count_models(self):
        self._model_count = self.library.count()  # kept for the status bar: counting very many takes a moment
        return self._model_count

    def refresh(self):
        """Show the models of the folder, search and file types chosen, as they are in the library now."""
        self._search = None  # no longer needed
        self._count_models()
        self._show_rows([] if self._shown() == NO_FOLDER else self.library.search(**self._query()))

    def refresh_soon(self):
        """The same, but in the background if there are very many models."""
        if self._closing:
            return
        if self._shown() == NO_FOLDER or self._count_models() <= MANY_MODELS:
            self.refresh()
            return
        query = self._query()
        if query != self._query_shown:
            self.showing.setVisible(True)
            self.showing.show_loading()
        self._found_stats, self._stats_changes = {}, 0
        self._changes_before = self.library.conn.total_changes
        self._search = SearchThread(self.library.db_path, query)
        self._search.finished.connect(self._on_search_done)
        if not self._search_running:
            self._search_running = self._search
            self._search.start()

    def _on_search_done(self):
        thread, self._search_running = self._search_running, None
        if self._closing or not self._search:
            return
        if thread is not self._search:  # another has been asked for meanwhile
            self._changes_before, self._stats_changes = self.library.conn.total_changes, 0
            self._search_running = self._search
            self._search.start()
            return
        self._search = None
        self._search_seconds = thread.seconds
        if self.library.conn.total_changes - self._changes_before != self._stats_changes:
            self.refresh_soon()  # something was edited meanwhile, so these may be out of date
        elif thread.rows is not None:
            self._show_rows(thread.rows)
            for path, stats in self._found_stats.items():
                self.models.refresh_path(path, **stats)

    def _show_rows(self, rows):
        key = self._shown()
        selected = self.details.row["path"] if self.details.row else None
        several = [r["path"] for r in self._selected_rows()]
        top = self.models.row_at(self._items_view().indexAt(QPoint(20, 20))) if self._query_shown == self._query() else None
        self._query_shown = self._query()
        self.models.set_rows(rows)
        self.showing.setVisible(key != NO_FOLDER)
        place = {ALL_MODELS: "All models", FAVORITES: "Favorites"}.get(key) or Path(key).name or key
        self.showing.show_what(place, self.type_filter.types, self.search.text().strip(), len(rows))

        if rows:
            self.center.setCurrentWidget(self._items_view())
        else:
            self.center.setCurrentWidget(self.empty)
            if not self.library.folders():
                self.empty.setText("Your Hoardling is hungry.\n\nClick “＋ Add Folder” (or drag a folder here)\nto feed it your 3D models.")
            elif key == NO_FOLDER:
                self.empty.setText("Your Hoardling is guarding its hoard.\n\nChoose a folder on the left, or search,\nto see your 3D models.")
            elif self.scan_thread and self.scan_thread.isRunning():
                self.empty.setText("Your Hoardling is gathering treasure…\n\nModels appear here as they are found.")
            else:
                self.empty.setText("Nothing in the hoard matches that.")

        place = self.models._index_of.get(top["path"]) if top else None
        if place and place < LAYOUT_BATCH:  # new models can have come before those being looked at
            self._items_view().scrollTo(self.models.index(place, 0), QAbstractItemView.ScrollHint.PositionAtTop)
        several = [self.models._index_of[p] for p in several if p in self.models._index_of]
        index = self.models._index_of.get(selected, several[0] if several else None)
        if index is not None:
            self._select(index, several or [index])
            if self.details.row is not self.models.rows[index]:
                self.details.show_row(self.models.rows[index])  # pick up fresh data, e.g. newly indexed info
        else:
            self.details.show_row(None)
            self.viewer.clear()
            self._update_model_actions()

    def _update_activity(self):
        """The bar above the status bar: what is going on, if anything is."""
        scan, indexer = self.scan_thread, self.indexer
        scanning = scan is not None and scan.isRunning()
        looking = self._looking is not None and self._looking.isRunning()  # the import window
        self.keep_awake.set(not self._closing and (scanning or looking or indexer.isRunning()))
        if scanning:
            self.activity.show_state(activity.scan_text(scan))
        elif indexer.isRunning() and indexer.total:
            self.activity.show_state(activity.index_text(indexer), indexer.done, indexer.total)
        else:
            self.activity.hide()
            return
        self.activity.setVisible(not self._previewing)

    def _activity_summary(self):
        lines = []
        if self.scan_thread and self.scan_thread.isRunning():
            lines.append(activity.scan_text(self.scan_thread))
        if self.indexer.isRunning() and self.indexer.total:
            lines.append(activity.index_text(self.indexer))
        lines = lines or ["Nothing is going on right now."]
        for folder, (when, models, docs, searched, unread, took) in self.scan_history.items():
            line = (f"{Path(folder).name or folder}: {models:,} models and {docs:,} documents in {searched:,} folders, "
                    f"scanned in {activity.duration(took)}, at {time.strftime('%H:%M', time.localtime(when))}")
            lines.append(line + (f". {unread:,} folders couldn't be read" if unread else ""))
        return lines

    def show_activity(self):
        if self.activity_dialog is None:
            self.activity_dialog = activity.ActivityDialog(self.activity_log, self._activity_summary, self)
        self.activity_dialog.show()  # beside the window, which can still be used
        self.activity_dialog.raise_()

    def _update_status(self):
        self._update_activity()
        text = f"{self._model_count:,} in the hoard"
        if self._shown() != NO_FOLDER:
            text = f"{len(self.models.rows):,} shown · {text}"
        if self.thumbs.pending_count():
            text += f" · rendering {self.thumbs.pending_count()} previews"
        if self.unavailable:
            n = len(self.unavailable)
            text += f" · {n} folder{'s' if n > 1 else ''} not connected"
        away = tuple(os.path.join(folder, "") for folder in self.unavailable)
        missing = sum(not path.startswith(away) for path in self.library.missing_paths())
        if missing:
            text += f" · {missing:,} tagged file{'s' if missing > 1 else ''} missing (Edit → Manage Tags)"
        self.status_label.setText(text)

    # ---- selection & editing ----

    def _selected_rows(self):
        """The selected models, in the order shown."""
        return [self.models.rows[i] for i in sorted(self._selected_indexes())]

    def _selected_indexes(self):
        # By the Name cell: the list selects whole rows, but the grid only selects and deselects that one.
        ranges = self.grid.selectionModel().selection()
        return {i for r in ranges if r.left() == NAME for i in range(r.top(), r.bottom() + 1)}

    def _select(self, current, indexes):
        """Select the models at these positions."""
        model = self.grid.selectionModel()
        if model.currentIndex().row() != current:
            model.setCurrentIndex(self.models.index(current, 0), QItemSelectionModel.SelectionFlag.NoUpdate)
        if self._selected_indexes() != set(indexes) or self.view_mode == "list":  # there, the whole rows
            wanted, runs = QItemSelection(), []
            for i in sorted(indexes):  # one range for each run of neighbours
                if runs and i == runs[-1][1] + 1:
                    runs[-1][1] = i
                else:
                    runs.append([i, i])
            for first, last in runs:
                wanted.append(QItemSelectionRange(self.models.index(first, 0), self.models.index(last, len(COLUMNS) - 1)))
            model.select(wanted, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _on_selection(self):
        """Models were added to or taken out of the selection, perhaps without changing the current one."""
        rows = self._selected_rows()
        shown = self.details.row["path"] if self.details.row else None
        if rows and not any(r["path"] == shown for r in rows):
            # The current model was just deselected, or there is none: show one that is selected.
            self.grid.selectionModel().setCurrentIndex(
                self.models.index(self.models._index_of[rows[0]["path"]], 0), QItemSelectionModel.SelectionFlag.NoUpdate
            )
        self.details.show_row(self.details.row)
        self._update_model_actions()

    def _on_select(self, current, _previous):
        row = self.models.row_at(current)
        same_model = row is not None and self.details.row is not None and row["path"] == self.details.row["path"]
        self.details.show_row(row)
        self.update_open_labels()
        if row and row["folder"] in self.unavailable:
            self.viewer.clear()  # the file is on a drive that is not connected
        elif row and not same_model:
            self.viewer.show_model(row["path"])

    # ---- views ----

    def _items_view(self):
        return self.list if self.view_mode == "list" else self.grid

    def set_view_mode(self, mode):
        if mode not in VIEW_MODES:
            mode = "medium"
        self.view_mode = mode
        self.view_actions[mode].setChecked(True)
        QSettings().setValue("view_mode", mode)
        if mode != "list":
            size = GRID_SIZES[mode]
            self.grid.setIconSize(QSize(size, size))
            text_height = NAME_LINES[mode] * self.grid.fontMetrics().lineSpacing()
            cell = QSize(size + 24, size + text_height + 4 + GridDelegate.room_below(self.grid.style()))
            self.grid.itemDelegate().cell = cell
            self.grid.setGridSize(cell + QSize(6, 8))
        if self.center.currentWidget() is not self.empty:
            self.center.setCurrentWidget(self._items_view())
        current = self.grid.selectionModel().currentIndex()
        if current.isValid():
            if mode == "list":  # select the whole rows, not just the Name cells the grid selected
                self._select(current.row(), self._selected_indexes() or [current.row()])
            self._items_view().scrollTo(current)

    def set_preview(self, on):
        """Full-screen 3D preview: the viewer fills the screen; ← → step through the models."""
        if on == self._previewing:
            return
        self._previewing = on
        self.preview_action.setChecked(on)
        if on:
            if self._shown() == NO_FOLDER:
                self._show_in_sidebar(ALL_MODELS)  # something to step through
                self.refresh()
            if self.details.row is None and self.models.rows:
                self._items_view().setCurrentIndex(self.models.index(0, 0))
            self._state_before_preview = (self.windowState(), self.main_split.saveState(), self.right_split.saveState())
            for widget in (self.sidebar_panel, self.center_panel, self.details, self.statusBar()):
                widget.hide()
            self.showFullScreen()
            self.viewer.setFocus()
        else:
            window_state, main_state, right_state = self._state_before_preview
            for widget in (self.sidebar_panel, self.center_panel, self.details, self.statusBar()):
                widget.show()
            self.setWindowState(window_state)
            self.main_split.restoreState(main_state)
            self.right_split.restoreState(right_state)
            self._items_view().setFocus()
        for shortcut in self.preview_shortcuts:
            shortcut.setEnabled(on)

    def _step(self, delta):
        if not self.models.rows:
            return
        current = self.grid.selectionModel().currentIndex()
        row = current.row() + delta if current.isValid() else 0
        row = max(0, min(len(self.models.rows) - 1, row))
        self._items_view().setCurrentIndex(self.models.index(row, 0))

    def _on_sort_menu(self):
        # Choosing from the Sort menu replaces any column sort picked in the list view.
        self.list.header().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.refresh_soon()

    def _on_thumbnail(self, path, stats):
        if stats:
            before = self.library.conn.total_changes
            self.library.update(path, **stats)
            if self._search:
                self._stats_changes += self.library.conn.total_changes - before
                self._found_stats[path] = stats
            self.models.refresh_path(path, **stats)
            if self.details.row and self.details.row["path"] == path:
                self.details.show_row(self.details.row)
        else:
            self.models.refresh_path(path)

    def _on_mesh_loaded(self, path, verts, faces):
        if self.details.row and self.details.row["path"] == path and self.details.row.get("dx") is None:
            self._on_thumbnail(path, mesh_stats(verts, faces))

    def _save_tags(self, tags):
        row, rows = self.details.row, self._selected_rows()
        if row is None:
            return
        if len(rows) > 1:  # `tags` is what all of them should have; each keeps its others
            before, after = shared_tags(rows)[0], split_tags(tags)
            keys = {t.lower() for t in after}
            add = [t for t in after if t not in before]
            self.library.change_tags([r["path"] for r in rows], add, [t for t in before if t.lower() not in keys])
            self.models.update_rows(rows, tags=lambda r: self.library.get(r["path"])["tags"])
        elif tags != row["tags"]:
            self.library.update(row["path"], tags=tags)
            self.models.refresh_path(row["path"], tags=tags)
        self.details.show_row(row)
        self.details.tags.set_completions(self.library.all_tags())

    def _save_favorite(self, checked):
        if self.details.row is not None:
            self._set_favorite(self._selected_rows() or [self.details.row], checked)

    def _set_favorite(self, rows, favorite):
        self.library.set_favorite([r["path"] for r in rows], favorite)
        self.models.update_rows(rows, favorite=int(favorite))
        self.details.show_row(self.details.row)
        self._update_model_actions()

    def _open_current(self, *_):
        if self.details.row:
            self._open_row(self.details.row)

    def _open_row(self, row):
        """Open the file in the app chosen in Settings, or the system's default app for it."""
        app = settings.slicer_for(row["ext"])
        if not app:
            QDesktopServices.openUrl(QUrl.fromLocalFile(row["path"]))
        elif not desktop.open_with(app, row["path"]):
            QMessageBox.warning(self, "Couldn't open the file", f"{desktop.app_name(app)} could not be started. You can "
                                "choose another app in Edit → Settings → Slicer.")

    def _open_label(self, row, verb="Open in"):
        app = settings.slicer_for(row["ext"]) if row else ""
        return f"{verb} {desktop.app_name(app)}" if app else f"{verb} Slicer / Default App"

    def update_open_labels(self):
        """Name the chosen app on the button and in the menu, after it or the selected model changes."""
        self.details.open.setText(self._open_label(self.details.row))
        self._update_model_actions()

    # ---- context menus ----

    def _item_menu(self, view, pos):
        row = self.models.row_at(view.indexAt(pos))
        if row is None:
            return
        menu = QMenu(self)
        rows = self._selected_rows()
        if len(rows) > 1:
            on = all(r["favorite"] for r in rows)
            text = f"Remove {len(rows):,} models from favorites" if on else f"★ Add {len(rows):,} models to favorites"
            menu.addAction(text, lambda: self._set_favorite(rows, not on))
            menu.addAction(f"Add a tag to {len(rows):,} models", self._focus_tags)
            menu.addAction("Regenerate previews", lambda: [self._regenerate(r) for r in rows])
            menu.exec(view.viewport().mapToGlobal(pos))
            return
        menu.addAction(self._open_label(row), lambda: self._open_row(row))
        menu.addAction(self.details.reveal.text(), lambda: desktop.reveal(row["path"]))
        menu.addAction("Remove from favorites" if row["favorite"] else "★ Add to favorites", lambda: self._toggle_favorite(row))
        menu.addAction("Regenerate preview", lambda: self._regenerate(row))
        inside = [str(p) for p in Path(row["path"]).parents if str(p).startswith(os.path.join(row["folder"], ""))]
        if inside:
            menu.addSeparator()
            ignore = menu.addMenu("Ignore a folder it is in")
            for path in reversed(inside):  # the outermost first
                name = os.path.relpath(path, row["folder"]).replace("&", "&&")
                ignore.addAction(name, lambda p=path: self.ignore_folder(row["folder"], p))
        menu.exec(view.viewport().mapToGlobal(pos))

    def _toggle_favorite(self, row):
        self._set_favorite([row], not row["favorite"])

    def _regenerate(self, row):
        self.thumbs.invalidate(row)
        self.models.refresh_path(row["path"])

    def _sidebar_menu(self, pos):
        item = self.sidebar.itemAt(pos)
        folder = item.data(Qt.ItemDataRole.UserRole) if item else None
        if folder in (None, NO_FOLDER, ALL_MODELS, FAVORITES):
            return
        menu = QMenu(self)
        menu.addAction(self.details.reveal.text(), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        menu.addAction("Rescan this folder", lambda: self.rescan([folder]))
        types = menu.addAction("Choose file types…", lambda: self.choose_types(folder))
        types.setEnabled(folder not in self.unavailable)
        menu.addAction("Ignored folders…", lambda: self.edit_ignored(folder))
        menu.addAction("Remove from library (files are not deleted)", lambda: self._remove_folder(folder))
        menu.exec(self.sidebar.viewport().mapToGlobal(pos))

    def _remove_folder(self, folder):
        self.remove_folders([folder])

    def remove_folders(self, folders):
        self.library.remove_folders(folders)
        self._reload_sidebar()
        self.refresh_soon()

    # ---- drag & drop folders ----

    def dragEnterEvent(self, event):
        if any(Path(u.toLocalFile()).is_dir() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        folders = [u.toLocalFile() for u in event.mimeData().urls() if Path(u.toLocalFile()).is_dir()]
        event.acceptProposedAction()
        if folders:  # once the drop is over, or the other program would wait for the answer
            QTimer.singleShot(0, lambda: self.import_folders(folders))

    def closeEvent(self, event):
        self._closing = True
        self.availability_timer.stop()
        self.mount_settle_timer.stop()
        self.drive_poll_timer.stop()
        self.indexer.stop()
        self.set_preview(False)
        QSettings().setValue("geometry", self.saveGeometry())
        QSettings().setValue("list_header", self.list.header().saveState())
        self.keep_awake.set(False)
        self.hide()  # what follows can take a few seconds
        self.thumbs.pool.clear()  # the previews still to be made; there can be hundreds
        for thread in filter(None, (self._search_running, self.scan_thread)):
            thread.requestInterruption()
            if not thread.wait(3000):
                thread.terminate()  # stuck on a dead network share; found in the next scan
                thread.wait()
        self.thumbs.pool.waitForDone(3000)
        self.indexer.wait(5000)
        if self._availability_thread and not self._availability_thread.wait(2000):
            self._availability_thread.terminate()  # stuck on a dead network share; don't hang on quit
            self._availability_thread.wait()
        if self._copy_thread and not self._copy_thread.wait(3000):
            self._copy_thread.terminate()  # stuck on a dead network share; copied next time
            self._copy_thread.wait()
        self.viewer.shutdown()
        QSettings().setValue("running", False)
        super().closeEvent(event)


def main():
    desktop.set_app_identity()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Hoardling")
    settings.apply_theme()
    app.setWindowIcon(QIcon(str(ICON_DIR / "icon.png")))
    crashed = QSettings().value("running", False, type=bool)  # it didn't close properly, so check the library fully
    if not backups.recover_if_damaged(library_path(), thorough=crashed):
        return
    QSettings().setValue("running", True)
    QSettings().sync()
    window = MainWindow()
    window.show()
    code = app.exec()
    # Everything is saved now. Leave at once: a normal exit waits for files that are still being read, which can take
    # long on a network drive.
    window.library.conn.close()
    QSettings().sync()
    sys.stdout and sys.stdout.flush()
    sys.stderr and sys.stderr.flush()
    os._exit(code)
