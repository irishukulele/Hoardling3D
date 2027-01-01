"""The model catalog: library folders, indexed files, tags and favorites, stored in SQLite."""

import gc
import os
import queue
import re
import shutil
import sqlite3
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import QThread, Signal

from hoardling.gcode import bgcode_available
from hoardling.indexer import DOC_EXTS, fts_query
from hoardling.loader import SUPPORTED_EXTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (path TEXT PRIMARY KEY);
-- Types of file to take from a folder, or not, where that differs from SUPPORTED_EXTS.
CREATE TABLE IF NOT EXISTS folder_types (folder TEXT, ext TEXT, take INTEGER NOT NULL, PRIMARY KEY (folder, ext));
-- Folders inside a library folder that are left out.
CREATE TABLE IF NOT EXISTS ignored (folder TEXT, path TEXT, PRIMARY KEY (folder, path));
CREATE TABLE IF NOT EXISTS models (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    folder TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    dx REAL, dy REAL, dz REAL, tris INTEGER
);
CREATE INDEX IF NOT EXISTS models_folder ON models(folder);

-- READMEs, text, HTML and PDF files found in library folders.
CREATE TABLE IF NOT EXISTS docs (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    folder TEXT NOT NULL,          -- the library folder it was found under
    dir TEXT NOT NULL,             -- the directory it is in
    kind TEXT NOT NULL,            -- extension without the dot
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    indexed TEXT                   -- "size|mtime" of the version whose text is in doc_fts
);
CREATE INDEX IF NOT EXISTS docs_folder ON docs(folder);

-- Which documents describe which models: those in the model's directory or any directory above it.
CREATE TABLE IF NOT EXISTS model_docs (
    model_id INTEGER NOT NULL,
    doc_id INTEGER NOT NULL,
    PRIMARY KEY (model_id, doc_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS model_docs_doc ON model_docs(doc_id);

-- Full-text indexes. rowid = models.id / docs.id.
CREATE VIRTUAL TABLE IF NOT EXISTS model_fts USING fts5(words, meta, tokenize = 'unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE IF NOT EXISTS doc_fts USING fts5(text, tokenize = 'unicode61 remove_diacritics 2');

-- Tags and favorites of files that are not in the library: ones that a scan found missing, and ones restored
-- from the backup that are not scanned yet. Applied if a file appears at that path; the tag manager lists them,
-- and can move them to another file.
CREATE TABLE IF NOT EXISTS pending_restore (
    path TEXT PRIMARY KEY,
    tags TEXT NOT NULL,
    favorite INTEGER NOT NULL
);

CREATE TRIGGER IF NOT EXISTS models_deleted AFTER DELETE ON models BEGIN
    DELETE FROM model_fts WHERE rowid = old.id;
    DELETE FROM model_docs WHERE model_id = old.id;
END;
CREATE TRIGGER IF NOT EXISTS docs_deleted AFTER DELETE ON docs BEGIN
    DELETE FROM doc_fts WHERE rowid = old.id;
    DELETE FROM model_docs WHERE doc_id = old.id;
END;
"""

BACKUP_NAME = "library-backup.sqlite3"
BACKUPS_PER_DAY, BACKUP_DAYS = 3, 3
EDITS_PER_BACKUP = 25  # single tag and favorite edits
SECOND_FOLDER = "Hoardling3D backups"  # made inside the second location
HISTORY_NAME = "%Y-%m-%d %H.%M.%S.sqlite3"
HISTORY_DAY = len("2027-01-01")
_HISTORY_FILE = re.compile(r"\d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d\.sqlite3")
MARKED = "(tags != '' OR favorite = 1)"
BACKUP_SCHEMA = """
CREATE TABLE info (reason TEXT NOT NULL);
CREATE TABLE folders (path TEXT PRIMARY KEY);
CREATE TABLE models (path TEXT PRIMARY KEY, tags TEXT NOT NULL, favorite INTEGER NOT NULL, size INTEGER, mtime REAL);
CREATE TABLE pending_restore (path TEXT PRIMARY KEY, tags TEXT NOT NULL, favorite INTEGER NOT NULL, size INTEGER, mtime REAL);
"""
USER_DATA_FIELDS = {"tags", "favorite"}


class FolderUnavailable(Exception):
    """A library folder that is missing, unreadable or empty, e.g. on a drive that is not connected."""


# Columns added after the first release; added to older databases on open.
MODEL_COLUMNS = {
    "meta": "TEXT NOT NULL DEFAULT ''",  # text embedded in the model file
    "indexed": "TEXT",  # "size|mtime" of the version whose metadata is indexed
    "title": "TEXT NOT NULL DEFAULT ''",  # the model's own name from inside the file, if it has one
}

# The same for pending_restore: what the file was like, to recognize it elsewhere.
PENDING_COLUMNS = {
    "size": "INTEGER",
    "mtime": "REAL",
    "last_id": "INTEGER",  # the newest models.id before the scan that missed it; files added since are higher
}

# The name a model is shown and sorted by: its own title when it has one, otherwise its file name. A title that
# several files share (often the whole set's name, in every part) doesn't tell them apart, so it isn't used.
DISPLAY_NAME = (
    "CASE WHEN title = '' OR title COLLATE NOCASE IN"
    " (SELECT title FROM models WHERE title != '' GROUP BY title COLLATE NOCASE HAVING COUNT(*) > 1)"
    " THEN name ELSE title END"
)
MODEL_FIELDS = f"*, {DISPLAY_NAME} AS shown_name"

SORTS = {
    "Name": "shown_name COLLATE NOCASE, name COLLATE NOCASE",
    "Newest": "mtime DESC",
    "Largest": "size DESC",
    "File type": "ext, shown_name COLLATE NOCASE, name COLLATE NOCASE",
}


def split_tags(text):
    """Tags from comma-separated text, trimmed, without empties or case-insensitive repeats."""
    seen, tags = set(), []
    for tag in (t.strip() for t in text.split(",")):
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    return tags


def tag_query(tag):
    """Search text that finds exactly the models with this tag."""
    return 'tag:"' + tag.replace('"', '""') + '"'


def _has_tag(tags, wanted):
    return wanted in (t.strip().lower() for t in tags.split(","))


# Search text is words, and tag:PETG or tag:"two words" (a quote inside is doubled) for one exact tag.
_SEARCH_PART = re.compile(r'''tag:"(?P<quoted>(?:[^"]|"")+)"(?=\s|$)|tag:(?P<tag>[^\s"]\S*)|(?P<word>\S+)''', re.IGNORECASE)


def _read_state(conn):
    """The folders, and {path: (tags, favorite, size, mtime)} of every file with tags or a favorite, missing ones too."""
    folders = list(dict.fromkeys(normalize_folder(r[0]) for r in conn.execute("SELECT path FROM folders ORDER BY path")))
    marks = {}
    columns = {r[1] for r in conn.execute("PRAGMA table_info(pending_restore)")}
    if columns:
        version = "size, mtime" if "size" in columns else "NULL, NULL"
        marks = {r[0]: tuple(r)[1:] for r in conn.execute(f"SELECT path, tags, favorite, {version} FROM pending_restore")}
    marks |= {r[0]: tuple(r)[1:] for r in conn.execute(f"SELECT path, tags, favorite, size, mtime FROM models WHERE {MARKED}")}
    return {"folders": folders, "marks": marks}


def history_files(folder):
    """The history's backups in a folder, oldest first. Only files named the way save_history does."""
    try:
        return sorted(p for p in Path(folder).iterdir() if _HISTORY_FILE.fullmatch(p.name))
    except OSError:
        return []


def find_backups(folder):
    """Backups in any folder, or up to two folders down in it, such as a second location."""
    files = [p for pattern in ("*.sqlite3", "*/*.sqlite3", "*/*/*.sqlite3") for p in Path(folder).glob(pattern)]
    return [p for p in files if _HISTORY_FILE.fullmatch(p.name) or p.name == BACKUP_NAME]


def prune_history(folder, keep=None):
    """Keep the latest BACKUPS_PER_DAY of each of the latest BACKUP_DAYS days that have any, and `keep`."""
    days = {}
    for file in history_files(folder):
        days.setdefault(file.name[:HISTORY_DAY], []).append(file)
    wanted = {file for day in sorted(days)[-BACKUP_DAYS:] for file in days[day][-BACKUPS_PER_DAY:]} | {keep}
    for file in (f for files in days.values() for f in files if f not in wanted):
        try:
            file.unlink()
        except OSError as e:
            print(f"Hoardling: could not remove an old backup: {e}")


def copy_history(source, parent, name):
    """Copy the history to parent/SECOND_FOLDER/name, and keep as many there. Raises OSError if that can't be done, e.g.
    because it is on a drive that is not connected; `parent` itself is never made."""
    if not os.path.isdir(parent):
        raise FileNotFoundError(parent)
    target = Path(parent) / SECOND_FOLDER / name
    target.mkdir(parents=True, exist_ok=True)
    have = {p.name for p in history_files(target)}
    for file in history_files(source):
        if file.name not in have:
            part = target / f"{file.name}.part"
            shutil.copyfile(file, part)
            os.replace(part, target / file.name)
    prune_history(target)


def read_backup(path):
    """A backup's contents, or None if it can't be read. Also reads the whole-library copies older versions made."""
    try:
        src = sqlite3.connect(f"file:{quote(path.as_posix())}?mode=ro", uri=True)
        try:
            state = _read_state(src)
            has_info = src.execute("SELECT 1 FROM sqlite_master WHERE name = 'info'").fetchone()
            state["reason"] = src.execute("SELECT reason FROM info").fetchone()[0] if has_info else "Before the latest change"
        finally:
            src.close()
    except (sqlite3.Error, TypeError):
        return None
    return state


def describe_backups(files, now):
    """The backups in these files that can be read, newest first, compared with the library's state `now`: "restored" are
    the paths whose tags or favorite would change to the backup's, "cleared" those that had none then."""
    found = []
    for path in files:
        state = read_backup(path)
        if state is None:
            continue
        if path.name == BACKUP_NAME:
            if any(_same_state(other, state) for other in found[-1:]):
                continue  # the newest one in the history has it already
            state["when"] = path.stat().st_mtime
        else:
            state["when"] = time.mktime(time.strptime(path.name, HISTORY_NAME))
        state["path"], state["tagged"] = path, len(state["marks"])
        state["restored"], state["cleared"] = _compare(state["marks"], now["marks"])
        state["folders_missing"] = [f for f in state["folders"] if f not in now["folders"]]
        found.append(state)
    # Names in the history are only to the second, so within one, go by when the files were written.
    return sorted(found, key=lambda b: (int(b["when"]), b["path"].stat().st_mtime), reverse=True)


def is_damaged(db_path, thorough=False):
    """Whether the library file is damaged. Being locked, unreadable or missing isn't damage. `thorough` reads all of it."""
    db_path = Path(db_path)
    if not db_path.exists():
        return False
    if db_path.stat().st_size == 0:
        return True
    try:
        library = Library(db_path)
        try:
            library._state()
            return thorough and library.conn.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
        finally:
            library.conn.close()
    except sqlite3.DatabaseError as e:
        damaged = (getattr(e, "sqlite_errorcode", 0) & 0xFF) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
    gc.collect()  # the error can hold on to a query, and that keeps the file open
    return damaged


def set_aside(db_path):
    """Move a damaged library out of the way, into a folder beside it, which is returned."""
    db_path = Path(db_path)
    folder = db_path.with_name(time.strftime("damaged library %Y-%m-%d %H.%M.%S"))
    folder.mkdir()
    for name in (db_path.name, f"{db_path.name}-wal", f"{db_path.name}-shm"):  # the first may be the only one
        if db_path.with_name(name).exists():
            os.replace(db_path.with_name(name), folder / name)
    return folder


def _compare(then, now):
    """(paths whose tags or favorite then differ from now, paths that have some now but had none then)"""
    return [p for p, m in then.items() if p not in now or now[p][:2] != m[:2]], [p for p in now if p not in then]


def _same_state(a, b):
    return set(a["folders"]) == set(b["folders"]) and not any(_compare(a["marks"], b["marks"]))


# Folders where NAS systems and Windows keep deleted files, previews and copies: not searched.
SYSTEM_FOLDERS = {"#recycle", "@recycle", "@recently-snapshot", "@eadir", "#snapshot", "$recycle.bin", "system volume information",
                  "lost+found"}
LISTERS = 8  # folders listed at the same time: on a network drive, nearly all the time is spent waiting for answers
SAVE_EVERY = 5  # seconds between saving what a scan has found so far, at first; then less often
SYNC_CHUNK = 1000  # files saved at a time, so that a big scan doesn't keep the window from saving something in between
_backup_lock = threading.Lock()  # the window and a scan can both make one


class ScanStopped(Exception):
    """The app is closing, or the folder was removed from the library."""


class Library:
    """prepare=False is for another thread, which needs a connection of its own to a library that is already open."""

    def __init__(self, db_path, prepare=True):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path)
        self.backup_path = self.db_path.with_name(BACKUP_NAME)
        self.history_dir = self.db_path.with_name("backups")
        self._edits = 0  # changes since the history was last added to
        self.history_saved = lambda: None  # called after a backup is added to the history
        self.conn = sqlite3.connect(str(db_path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("has_tag", 2, _has_tag, deterministic=True)
        if not prepare:
            return
        try:
            self._open()
        except BaseException:
            self.conn.close()  # Windows can't move or delete a file that is still open
            raise

    def _open(self):
        # WAL lets the background indexer write while the window reads.
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(models)")}
        have_pending = {r["name"] for r in self.conn.execute("PRAGMA table_info(pending_restore)")}
        with self.conn:
            for column, decl in PENDING_COLUMNS.items():
                if column not in have_pending:
                    self.conn.execute(f"ALTER TABLE pending_restore ADD COLUMN {column} {decl}")
            for column, decl in MODEL_COLUMNS.items():
                if column not in have:
                    self.conn.execute(f"ALTER TABLE models ADD COLUMN {column} {decl}")
            if "title" not in have:
                # Read every model again once, to pick up the titles inside the files.
                self.conn.execute("UPDATE models SET indexed = NULL")
            if bgcode_available():
                # Read binary G-code again if it was indexed before libbgcode was installed.
                self.conn.execute("UPDATE models SET indexed = NULL WHERE ext = 'bgcode' AND meta = ''")
            if self.conn.execute("PRAGMA user_version").fetchone()[0] < 1:
                # Up to 0.4.0, files on a drive that was disconnected while they were being read were marked as read,
                # with no text. Read everything without any text again, once.
                self.conn.execute("UPDATE models SET indexed = NULL WHERE COALESCE(meta, '') = '' AND COALESCE(title, '') = ''")
                self.conn.execute("UPDATE docs SET indexed = NULL WHERE id NOT IN (SELECT rowid FROM doc_fts WHERE text != '')")
                self.conn.execute("PRAGMA user_version = 1")
        self._normalize_folders()

    def _normalize_folders(self):
        """Older versions stored folders as given, e.g. with a trailing slash from drag and drop, or with
        forward slashes on Windows. Store them in the platform's normal form instead, so they compare
        equal to the directories a scan walks through."""
        with self.conn:
            for folder in self.folders():
                normal = normalize_folder(folder)
                if normal == folder:
                    continue
                if normal not in self.folders():
                    self.conn.execute("UPDATE folders SET path = ? WHERE path = ?", (normal, folder))
                else:
                    self.conn.execute("DELETE FROM folders WHERE path = ?", (folder,))
                self.conn.execute("UPDATE models SET folder = ? WHERE folder = ?", (normal, folder))
                self.conn.execute("UPDATE docs SET folder = ? WHERE folder = ?", (normal, folder))

    def folders(self):
        return [r["path"] for r in self.conn.execute("SELECT path FROM folders ORDER BY path")]

    # ---- backup ----

    # Backups hold the folders, tags and favorites, not the search index, which scans make again. There are two kinds:
    # * library-backup.sqlite3: the library just before the latest change, whatever it was.
    # * backups/: a history, saved when the app opens and before each big change. It keeps the latest BACKUPS_PER_DAY
    #   of each day, for the latest BACKUP_DAYS days that have any.

    def backup(self, reason=None):
        """Save the library as it is, before a change. Give a reason to add it to the history too; small changes, made
        without one, are added after every EDITS_PER_BACKUP of them."""
        self._write_backup(self.backup_path, reason or "Before the latest change")
        self._edits += 1
        if reason or self._edits >= EDITS_PER_BACKUP:
            self.save_history(reason or f"While editing ({self._edits} changes)")

    def save_history(self, reason):
        """Add the library as it is to the history, unless the newest backup there is already the same: that would
        only push out an older, different one."""
        self._edits = 0
        now, files = self._state(), self._history_files()
        newest = read_backup(files[-1]) if files else None
        if (newest and _same_state(newest, now)) or not (now["folders"] or now["marks"]):
            return
        self.history_dir.mkdir(exist_ok=True)
        stamp = time.time()
        if files:  # later than the newest, also when several are made within a second
            last = time.mktime(time.strptime(files[-1].name, HISTORY_NAME))
            if last < stamp + 60:  # not if the clock was wrong then
                stamp = max(stamp, last + 1)
        while (path := self.history_dir / time.strftime(HISTORY_NAME, time.localtime(stamp))).exists():
            stamp += 1
        if not self._write_backup(path, reason):
            return
        prune_history(self.history_dir, keep=path)
        self.history_saved()

    def _history_files(self):
        return history_files(self.history_dir)

    def _write_backup(self, path, reason):
        with _backup_lock:
            return self._write_backup_file(path, reason)

    def _write_backup_file(self, path, reason):
        tmp = path.with_suffix(".tmp")
        try:
            tmp.unlink(missing_ok=True)
            dest = sqlite3.connect(str(tmp))
            try:
                dest.executescript(BACKUP_SCHEMA)
                with dest:
                    dest.execute("INSERT INTO info VALUES (?)", (reason,))
                    dest.executemany("INSERT INTO folders VALUES (?)", [(f,) for f in self.folders()])
                    for table, where in (("models", f"WHERE {MARKED}"), ("pending_restore", "")):
                        rows = self.conn.execute(f"SELECT path, tags, favorite, size, mtime FROM {table} {where}")
                        dest.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?)", [tuple(r) for r in rows])
            finally:
                dest.close()
            os.replace(tmp, path)
            for left in ("-wal", "-shm"):  # beside backups made by versions up to 0.3.0
                path.with_name(path.name + left).unlink(missing_ok=True)
            return True
        except (OSError, sqlite3.Error) as e:
            print(f"Hoardling: could not back up the library: {e}")
            return False

    def _state(self):
        return _read_state(self.conn)

    def backups(self):
        """The backups to choose from, newest first; see describe_backups."""
        return describe_backups([*self._history_files(), self.backup_path], self._state())

    def backups_in(self, folder):
        return describe_backups(find_backups(folder), self._state())

    def restore_from_backup(self, path=None, exact=False, backup_first=True):
        """Put back a backup's folders, tags and favorites (the one before the latest change by default).

        With `exact`, tags and favorites that weren't there then are removed; otherwise nothing is cleared. Tags for
        files not in the library right now are kept and applied when they are next scanned. The current library is
        backed up first, so a restore can itself be undone.
        Returns (folders added, models updated, models waiting to be scanned), or None if it can't be read."""
        state = read_backup(path or self.backup_path)
        if state is None:
            return None
        if backup_first:
            self.backup("Before restoring")
        have = set(self.folders())
        added = [f for f in state["folders"] if f not in have]
        restored, cleared = _compare(state["marks"], self._state()["marks"])
        updated = waiting = 0
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO folders(path) VALUES (?)", [(f,) for f in added])
            for file in restored:
                tags, favorite, size, mtime = state["marks"][file]
                cur = self.conn.execute("UPDATE models SET tags = ?, favorite = ? WHERE path = ?", (tags, favorite, file))
                if cur.rowcount:
                    updated += 1
                else:
                    waiting += 1
                    self.conn.execute(
                        "INSERT OR REPLACE INTO pending_restore(path, tags, favorite, size, mtime) VALUES (?, ?, ?, ?, ?)",
                        (file, tags, favorite, size, mtime),
                    )
            if exact:
                for file in cleared:
                    updated += self.conn.execute("UPDATE models SET tags = '', favorite = 0 WHERE path = ?", (file,)).rowcount
                    self.conn.execute("DELETE FROM pending_restore WHERE path = ?", (file,))
        return added, updated, waiting

    # ---- folders ----

    def add_folder(self, path):
        """Add a library folder; returns it as stored (normalized)."""
        path = normalize_folder(path)
        self.backup()
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (path,))
        return path

    def folder_types(self, folder):
        """{type: whether files of it are taken}, e.g. {".ctb": True}, where that isn't the usual."""
        rows = self.conn.execute("SELECT ext, take FROM folder_types WHERE folder = ?", (folder,))
        return {ext: bool(take) for ext, take in rows}

    def set_folder_types(self, folder, types):
        with self.conn:
            self.conn.execute("DELETE FROM folder_types WHERE folder = ?", (folder,))
            self.conn.executemany(
                "INSERT INTO folder_types(folder, ext, take) VALUES (?, ?, ?)",
                [(folder, ext, take) for ext, take in types.items() if take != (ext in SUPPORTED_EXTS)],
            )

    def ignored(self, folder):
        """The folders inside this library folder that are left out."""
        return [path for (path,) in self.conn.execute("SELECT path FROM ignored WHERE folder = ? ORDER BY path", (folder,))]

    def set_ignored(self, folder, paths):
        """The next scan takes out what is in them, or finds it again. Tags are kept, as for any file that is gone."""
        with self.conn:
            self.conn.execute("DELETE FROM ignored WHERE folder = ?", (folder,))
            self.conn.executemany("INSERT OR IGNORE INTO ignored(folder, path) VALUES (?, ?)", [(folder, p) for p in paths])

    def models_below(self, folder):
        """{directory: number of models in and below it}, for the directories in a library folder that have any."""
        direct, below = Counter(), Counter()
        for (path,) in self.conn.execute("SELECT path FROM models WHERE folder = ?", (folder,)):
            direct[os.path.dirname(path)] += 1
        for d, count in direct.items():
            while len(d) > len(folder):
                below[d] += count
                d = os.path.dirname(d)
        return below

    def take_out_ignored(self, folder, stopped=lambda: False, pause=0):
        """Returns whether there was anything."""
        out = _under_any(self.ignored(folder))
        kept, some_out = [], False
        for table in ("models", "docs"):
            rows = [tuple(r) for r in self.conn.execute(f"SELECT path, size, mtime FROM {table} WHERE folder = ?", (folder,))]
            kept.append([r for r in rows if not out(r[0])])
            some_out = some_out or len(kept[-1]) < len(rows)
        if some_out:
            self.sync_folder(folder, *kept, stopped=stopped, pause=pause)
        return some_out

    def remove_folders(self, paths):
        """Remove library folders, with their models' tags. One backup covers them all, so Restore brings all back."""
        self.backup("Before removing a folder")
        with self.conn:
            for path in paths:
                self.conn.execute("DELETE FROM folders WHERE path = ?", (path,))
                self.conn.execute("DELETE FROM models WHERE folder = ?", (path,))
                self.conn.execute("DELETE FROM docs WHERE folder = ?", (path,))
                self.conn.execute("DELETE FROM folder_types WHERE folder = ?", (path,))
                self.conn.execute("DELETE FROM ignored WHERE folder = ?", (path,))
            removed, kept = _under_any(paths), _under_any(self.folders())
            self.conn.executemany(
                "DELETE FROM pending_restore WHERE path = ?",
                [(p,) for p in self.missing_paths() if removed(p) and not kept(p)],
            )

    def sync_folder(self, folder, files, docs=(), unreadable=(), stopped=lambda: False, pause=0):
        """Make the index for one folder match `files` and `docs` [(path, size, mtime)]. Keeps tags of unchanged
        paths. Entries under `unreadable` directories (ones the scan could not read) are left alone.

        It is saved in small steps, each complete in itself, with a `pause` (in seconds) between them for others to
        save something. Raises ScanStopped if stopped() is true, or the folder is no longer in the library."""

        def steps(items):
            for start in range(0, len(items), SYNC_CHUNK):
                if stopped():
                    raise ScanStopped
                with self.conn:
                    self.conn.execute("BEGIN IMMEDIATE")
                    if not self.conn.execute("SELECT 1 FROM folders WHERE path = ?", (folder,)).fetchone():
                        raise ScanStopped
                    yield items[start : start + SYNC_CHUNK]
                time.sleep(pause)

        keep = _under_any(unreadable)
        new, changed, gone, existing = self._differences("models", folder, files, keep)
        if gone:
            self.backup()
        last_id = self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM models").fetchone()[0]
        for some in steps(gone):
            self.conn.executemany(  # remember the tags of files that are gone; they may only have moved
                """INSERT OR REPLACE INTO pending_restore(path, tags, favorite, size, mtime, last_id)
                   SELECT path, tags, favorite, size, mtime, ? FROM models WHERE path = ? AND (tags != '' OR favorite = 1)""",
                [(last_id, p) for p in some],
            )
            self.conn.executemany("DELETE FROM models WHERE path = ?", [(p,) for p in some])
        for some in steps(changed):
            self.conn.executemany(
                "UPDATE models SET size = ?, mtime = ?, dx = NULL, dy = NULL, dz = NULL, tris = NULL WHERE path = ?",
                [(size, mtime, path) for path, size, mtime in some],
            )
        self._sync_docs(folder, docs, keep, existing.keys() - set(gone), steps)

        by_dir = {}
        for r in self.conn.execute("SELECT id, dir FROM docs WHERE folder = ?", (folder,)):
            by_dir.setdefault(r["dir"], []).append(r["id"])
        waiting = {r["path"] for r in self.conn.execute("SELECT path FROM pending_restore")}
        for some in steps(new):
            links = []
            for path, size, mtime in some:
                p = Path(path)
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO models(path, folder, name, ext, size, mtime) VALUES (?, ?, ?, ?, ?, ?)",
                    (path, folder, p.stem, p.suffix.lower().lstrip("."), size, mtime),
                )
                if cur.rowcount:
                    links += [(cur.lastrowid, doc) for d in _doc_dirs(path, folder, by_dir) for doc in by_dir[d]]
            self.conn.executemany("INSERT OR IGNORE INTO model_docs(model_id, doc_id) VALUES (?, ?)", links)
            if any(f[0] in waiting for f in some):
                self._apply_pending_restore(folder)
        if self.conn.execute("SELECT 1 FROM pending_restore WHERE path IN (SELECT path FROM models) LIMIT 1").fetchone():
            with self.conn:
                self._apply_pending_restore(folder)
        return len(new), len(gone)

    def _differences(self, table, folder, files, keep):
        """What a scan found that isn't in the table yet, or is another version, and what is gone from it."""
        existing = {
            path: (size, mtime)
            for path, size, mtime in self.conn.execute(f"SELECT path, size, mtime FROM {table} WHERE folder = ?", (folder,))
        }
        new = [f for f in files if f[0] not in existing]
        changed = [f for f in files if f[0] in existing and existing[f[0]] != tuple(f[1:])]
        seen = {f[0] for f in files}
        return new, changed, [p for p in existing if p not in seen and not keep(p)], existing

    def _apply_pending_restore(self, folder):
        self.conn.execute(
            """UPDATE models SET
                   tags = (SELECT tags FROM pending_restore p WHERE p.path = models.path),
                   favorite = (SELECT favorite FROM pending_restore p WHERE p.path = models.path)
               WHERE folder = ? AND path IN (SELECT path FROM pending_restore)""",
            (folder,),
        )
        self.conn.execute("DELETE FROM pending_restore WHERE path IN (SELECT path FROM models)")

    def _sync_docs(self, folder, docs, keep, models, steps):
        """The same for documents. `models` are the paths of the models already there, to link new documents to."""
        new, changed, gone, _existing = self._differences("docs", folder, docs, keep)
        for some in steps(gone):
            self.conn.executemany("DELETE FROM docs WHERE path = ?", [(p,) for p in some])
        for some in steps(changed):
            self.conn.executemany(
                "UPDATE docs SET size = ?, mtime = ? WHERE path = ?", [(size, mtime, path) for path, size, mtime in some]
            )
        by_dir = {}
        for doc in new:
            by_dir.setdefault(os.path.dirname(doc[0]), []).append(doc[0])
        described = {}  # directory -> the models that its documents describe
        for path in models if by_dir else ():
            for d in _doc_dirs(path, folder, by_dir):
                described.setdefault(d, []).append(path)
        for some in steps(new):
            for path, size, mtime in some:
                d = os.path.dirname(path)
                cur = self.conn.execute(
                    "INSERT OR IGNORE INTO docs(path, folder, dir, kind, size, mtime) VALUES (?, ?, ?, ?, ?, ?)",
                    (path, folder, d, Path(path).suffix.lower().lstrip("."), size, mtime),
                )
                if cur.rowcount:
                    self.conn.executemany(
                        "INSERT OR IGNORE INTO model_docs(model_id, doc_id) SELECT id, ? FROM models WHERE path = ?",
                        [(cur.lastrowid, model) for model in described.get(d, ())],
                    )

    def docs_for(self, path):
        """Documents describing a model, nearest first."""
        return [
            r["path"]
            for r in self.conn.execute(
                """SELECT d.path FROM docs d
                   JOIN model_docs md ON md.doc_id = d.id
                   JOIN models m ON m.id = md.model_id
                   WHERE m.path = ? ORDER BY length(d.dir) DESC, d.path""",
                (path,),
            )
        ]

    def index_pending(self):
        sig = "size || '|' || mtime"
        return sum(
            self.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE indexed IS NOT ({sig})").fetchone()[0]
            for table in ("models", "docs")
        )

    def search(self, text="", ext=None, folder=None, favorites=False, sort="Name", titles=True, not_ext=None):
        """Every word in `text` must match the model, either directly or through a document. tag:PETG or
        tag:"two words" matches models with exactly that tag.

        Directly: anywhere in its file name, title, tags or path, or as the start of a word in its embedded metadata.
        Through a document: as the start of a word in a README or PDF that describes it. A document is
        shared by every model in its folder, so it only counts when none of those models match the word
        directly. Otherwise a PDF listing all the parts in a download would make every part match the
        name of any one of them.
        """
        sql, args = [f"SELECT {MODEL_FIELDS} FROM models WHERE 1"], []
        for part in _SEARCH_PART.finditer(text):
            tag, word = part["tag"] or (part["quoted"] or "").replace('""', '"'), part["word"]
            if tag:
                sql.append("AND has_tag(tags, ?)")
                args.append(tag.strip().lower())
                continue
            like = f"%{word}%"
            query = fts_query(word)
            direct = "{m}name LIKE ? OR {m}title LIKE ? OR {m}tags LIKE ? OR {m}path LIKE ?"
            direct_args = [like, like, like, like]
            if query:
                direct += " OR {m}id IN (SELECT rowid FROM model_fts WHERE model_fts MATCH ?)"
                direct_args.append(query)
            clause = direct.format(m="")
            args += direct_args
            if query:
                clause += (
                    " OR id IN (SELECT md.model_id FROM model_docs md"
                    " WHERE md.doc_id IN (SELECT rowid FROM doc_fts WHERE doc_fts MATCH ?)"
                    " AND NOT EXISTS (SELECT 1 FROM model_docs sib JOIN models m2 ON m2.id = sib.model_id"
                    f" WHERE sib.doc_id = md.doc_id AND ({direct.format(m='m2.')})))"
                )
                args += [query, *direct_args]
            sql.append(f"AND ({clause})")
        if ext:
            sql.append(f"AND ext IN ({','.join('?' * len(ext))})")
            args += ext
        if not_ext:
            sql.append(f"AND ext NOT IN ({','.join('?' * len(not_ext))})")
            args += not_ext
        if folder:
            sql.append("AND folder = ?")
            args.append(folder)
        if favorites:
            sql.append("AND favorite = 1")
        order = SORTS.get(sort, SORTS["Name"])
        if sort == "Name" and not titles:
            order = "name COLLATE NOCASE"
        sql.append(f"ORDER BY {order}")
        return [dict(r) for r in self.conn.execute(" ".join(sql), args)]

    def get(self, path):
        row = self.conn.execute(f"SELECT {MODEL_FIELDS} FROM models WHERE path = ?", (path,)).fetchone()
        return dict(row) if row else None

    def all_tags(self):
        """Every tag in the library, most used first, for suggestions."""
        return [tag for tag, count in self.tag_counts() if count]

    def tag_counts(self):
        """[(tag, models with it)], most used first. Tags that only missing files have count 0."""
        counts, spelling = {}, {}
        for table, one in (("models", 1), ("pending_restore", 0)):
            for (text,) in self.conn.execute(f"SELECT tags FROM {table} WHERE tags != ''"):
                for tag in split_tags(text):
                    key = tag.lower()
                    counts[key] = counts.get(key, 0) + one
                    spelling.setdefault(key, tag)
        return [(spelling[k], counts[k]) for k in sorted(counts, key=lambda k: (-counts[k], k))]

    def count_tagged(self, tags):
        """Models with at least one of these tags."""
        wanted = {t.lower() for t in tags}
        rows = self.conn.execute("SELECT tags FROM models WHERE tags != ''")
        return sum(any(t.lower() in wanted for t in split_tags(text)) for (text,) in rows)

    def replace_tags(self, old, new):
        """Turn every one of the tags `old` into `new`, or remove them if it is None, on models and missing files."""
        self.backup("Before changing tags in Manage Tags")
        old = {t.lower() for t in old}
        with self.conn:
            for table in ("models", "pending_restore"):
                changes = []
                for path, text in self.conn.execute(f"SELECT path, tags FROM {table} WHERE tags != ''"):
                    tags = split_tags(text)
                    if not any(t.lower() in old for t in tags):
                        continue
                    kept = [new if t.lower() in old else t for t in tags]
                    changes.append((", ".join(split_tags(",".join(t for t in kept if t))), path))
                self.conn.executemany(f"UPDATE {table} SET tags = ? WHERE path = ?", changes)
            self.conn.execute("DELETE FROM pending_restore WHERE tags = '' AND favorite = 0")

    # ---- missing files ----

    def missing_paths(self):
        return [r[0] for r in self.conn.execute("SELECT path FROM pending_restore")]

    def missing(self):
        """Files with tags or a favorite that are not in the library, as dicts, with the file each one probably is now
        as "match" (None if there is no such file, or more than one)."""
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM pending_restore ORDER BY path COLLATE NOCASE")]
        if not rows:
            return rows
        by_name, by_version = {}, {}
        for m in self.conn.execute("SELECT id, path, name, ext, size, mtime FROM models"):
            by_name.setdefault((m["name"].lower(), m["ext"]), []).append(m)
            by_version.setdefault((m["ext"], m["size"], m["mtime"]), []).append(m)
        for row in rows:
            p = Path(row["path"])
            ext = p.suffix.lower().lstrip(".")
            # Moved: the same name and size.
            found = [m for m in by_name.get((p.stem.lower(), ext), []) if row["size"] in (None, m["size"])]
            if not found and row["last_id"] is not None:
                # Renamed: the same size and date, and new since. Files from one download can share both.
                found = [m for m in by_version.get((ext, row["size"], row["mtime"]), []) if m["id"] > row["last_id"]]
            row["match"] = found[0]["path"] if len(found) == 1 else None
        return rows

    def relink(self, pairs):
        """Move tags and favorites from missing files to files in the library: [(missing path, new path)]. They are
        added to any the file already has."""
        self.backup("Before relinking files")
        with self.conn:
            for old, new in pairs:
                source = self.conn.execute("SELECT tags, favorite FROM pending_restore WHERE path = ?", (old,)).fetchone()
                target = self.conn.execute("SELECT tags, favorite FROM models WHERE path = ?", (new,)).fetchone()
                if source and target:
                    tags = ", ".join(split_tags(f"{target['tags']},{source['tags']}"))
                    self.conn.execute(
                        "UPDATE models SET tags = ?, favorite = ? WHERE path = ?",
                        (tags, max(target["favorite"], source["favorite"]), new),
                    )
                    self.conn.execute("DELETE FROM pending_restore WHERE path = ?", (old,))

    def locate(self, path):
        """(path as a scan stores it, the library folder it is in or None) for a file chosen in a file dialog."""
        path = normalize_folder(path)
        folder = max((f for f in self.folders() if _under_any([f])(path)), key=len, default=None)
        return _as_on_disk(path, folder or os.path.dirname(path)), folder

    def relink_unscanned(self, old, new, add_folder=None):
        """Move a missing file's tags to a file that no scan has found yet, which gets them when one does. Also adds a
        library folder if given, all as one change."""
        self.backup("Before relinking files")
        with self.conn:
            if add_folder:
                self.conn.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (add_folder,))
            source, target = (
                self.conn.execute("SELECT * FROM pending_restore WHERE path = ?", (p,)).fetchone() for p in (old, new)
            )
            if source and old != new:
                tags, favorite = source["tags"], source["favorite"]
                if target:
                    tags = ", ".join(split_tags(f"{target['tags']},{tags}"))
                    favorite = max(favorite, target["favorite"])
                self.conn.execute("DELETE FROM pending_restore WHERE path = ?", (old,))
                self.conn.execute(
                    "INSERT OR REPLACE INTO pending_restore(path, tags, favorite) VALUES (?, ?, ?)", (new, tags, favorite)
                )

    def forget_missing(self, paths):
        self.backup("Before forgetting missing files")
        with self.conn:
            self.conn.executemany("DELETE FROM pending_restore WHERE path = ?", [(p,) for p in paths])

    def folder_counts(self):
        """Models per library folder."""
        return dict(tuple(r) for r in self.conn.execute("SELECT folder, COUNT(*) FROM models GROUP BY folder"))

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

    def change_tags(self, paths, add=(), remove=()):
        """Add and remove tags on several models, leaving their other tags alone."""
        self.backup(f"Before tagging {len(paths):,} files")
        gone = {t.lower() for t in remove}
        with self.conn:
            for path in paths:
                row = self.conn.execute("SELECT tags FROM models WHERE path = ?", (path,)).fetchone()
                if row:
                    tags = split_tags(",".join([*(t for t in split_tags(row["tags"]) if t.lower() not in gone), *add]))
                    self.conn.execute("UPDATE models SET tags = ? WHERE path = ?", (", ".join(tags), path))

    def set_favorite(self, paths, favorite):
        self.backup(f"Before changing {len(paths):,} favorites" if len(paths) > 1 else None)
        with self.conn:
            self.conn.executemany("UPDATE models SET favorite = ? WHERE path = ?", [(int(favorite), p) for p in paths])

    def update(self, path, **fields):
        if USER_DATA_FIELDS & fields.keys():
            self.backup()
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.conn:
            self.conn.execute(f"UPDATE models SET {cols} WHERE path = ?", (*fields.values(), path))


def normalize_folder(path):
    """A folder path in the platform's normal form: absolute, no trailing separator, and on Windows
    with backslashes (folder pickers and drag and drop hand over forward slashes)."""
    return os.path.normpath(os.path.abspath(str(path)))


def _as_on_disk(path, folder):
    """The path with names below `folder` spelled as the disk has them. A Mac's file dialogs can write accented letters
    in another Unicode form than a scan finds, which would look like a different file."""
    nfc = lambda name: unicodedata.normalize("NFC", name)  # noqa: E731
    found = folder
    for part in Path(path).relative_to(folder).parts:
        try:
            names = os.listdir(found)
        except OSError:
            names = []
        found = os.path.join(found, part if part in names else next((n for n in names if nfc(n) == nfc(part)), part))
    return found


def _under_any(dirs):
    """A test for whether a path is inside any of `dirs`."""
    prefixes = tuple(os.path.join(d, "") for d in dirs)
    return (lambda path: path.startswith(prefixes)) if prefixes else (lambda path: False)


def folder_available(folder):
    """True if the folder exists and has something in it. An empty folder is treated as unavailable,
    because that is what a network share or drive mount point looks like when it is not connected."""
    try:
        with os.scandir(folder) as entries:
            return any(True for _ in entries)
    except OSError:
        return False


def _doc_dirs(path, folder, by_dir):
    """The directories in by_dir whose documents describe the model at path: its own and those above it, up to the
    library folder. Documents directly in the library folder only describe the models beside them, or every model would
    match them."""
    model_dir = d = os.path.dirname(path)
    found = []
    while True:
        if d in by_dir and (d != folder or model_dir == folder):
            found.append(d)
        parent = os.path.dirname(d)
        if d == folder or parent == d or len(parent) < len(folder):
            return found
        d = parent


def _under_models(docs, folder, model_dirs):
    """The documents that describe any model: see _doc_dirs. The rest, such as the help pages in a backup of a computer,
    could never be found or shown."""
    above = set()
    for d in model_dirs:
        while d not in above and len(d) > len(folder):
            above.add(d)
            d = os.path.dirname(d)
    if folder in model_dirs:
        above.add(folder)
    return [doc for doc in docs if os.path.dirname(doc[0]) in above]


def _skipped(entry):
    """Whether a scan stays out of this directory: links, what NASes and Windows keep for themselves, and Mac apps."""
    name = entry.name.lower()
    if name.startswith(".") or name in SYSTEM_FOLDERS or entry.is_symlink():
        return True
    return name.endswith(".app") and os.path.isdir(os.path.join(entry.path, "Contents"))


def subfolders(path):
    """The directories directly in this one that a scan would look in, or None if it can't be read."""
    try:
        with os.scandir(path) as entries:
            return [e.path for e in entries if e.is_dir() and not _skipped(e)]
    except OSError:
        return None


def _list_directory(path, exts=SUPPORTED_EXTS, every=False, ignored=()):
    """(directories, models, documents, unreadable) directly in this one. Models are files of the types in exts, or with
    `every`, all files. Leaves out the directories in `ignored`, and the insides of Mac apps."""
    dirs, models, docs, unreadable = [], [], [], []
    try:
        with os.scandir(path) as listing:
            entries = list(listing)
    except OSError:
        return dirs, models, docs, [path]
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            is_dir = entry.is_dir()
        except OSError:
            is_dir = False
        if is_dir:
            if entry.path not in ignored and not _skipped(entry):
                dirs.append(entry.path)
            continue
        ext = os.path.splitext(entry.name)[1].lower()
        is_model, is_doc = every or ext in exts, ext in DOC_EXTS and not every
        if not (is_model or is_doc):
            continue
        try:
            st = os.stat(entry.path)
        except OSError:
            unreadable.append(path)  # don't treat the rest of this directory as deleted
            continue
        file = (entry.path, st.st_size, st.st_mtime)
        if is_model:
            models.append(file)
        if is_doc:
            docs.append(file)
    return dirs, models, docs, unreadable


def scan_folder(folder, stopped=lambda: False, listed=lambda path, models, docs, unreadable: None,
                skip=lambda path: False, **which):
    """Model files and documents under folder, as lists of (path, size, mtime), plus the directories that
    could not be read. Skips hidden files and folders. Raises FolderUnavailable if the folder itself is
    missing, unreadable or empty, or disappears during the scan. Calls listed() after each directory.
    Stays out of directories for which skip() is true. `which` files to look for: see _list_directory."""
    if not folder_available(folder):
        raise FolderUnavailable(folder)
    models, docs, unreadable = [], [], []
    to_do, results = queue.SimpleQueue(), queue.SimpleQueue()

    def work():
        while (path := to_do.get()) is not None:
            results.put((path, None if skip(path) else _list_directory(path, **which)))

    # Daemon threads, so that one waiting for a dead network share can't keep the app from closing.
    for _ in range(LISTERS):
        threading.Thread(target=work, daemon=True).start()
    try:
        to_do.put(folder)
        waiting = 1
        while waiting:
            if stopped():
                raise ScanStopped
            try:
                path, listing = results.get(timeout=0.2)
            except queue.Empty:
                continue
            if listing is None:
                waiting -= 1
                continue
            dirs, some_models, some_docs, failed = listing
            for d in dirs:
                to_do.put(d)
            waiting += len(dirs) - 1
            models += some_models
            docs += some_docs
            unreadable += failed
            listed(path, some_models, some_docs, failed)
    finally:
        if stopped():
            while not to_do.empty():
                try:
                    to_do.get_nowait()
                except queue.Empty:
                    break
        for _ in range(LISTERS):
            to_do.put(None)
    if not os.path.isdir(folder):
        raise FolderUnavailable(folder)  # unplugged mid-scan
    return models, docs, unreadable


class ScanThread(QThread):
    """Looks through folders and saves what it finds, off the main thread. New files are saved while it is looking, so
    they can be shown; what is gone is only known at the end."""

    foundSome = Signal(str)  # folder that new files were saved for
    scanned = Signal(str, bool)  # folder, whether anything in it was different
    unavailable = Signal(str)  # folder that is missing, unreadable or empty

    def __init__(self, folders, db_path, parent=None, log=lambda what, file="": None, found=None):
        super().__init__(parent)
        self.folders, self.db_path, self.log = list(folders), db_path, log
        self.found = found or {}  # folder -> (all files, unreadable), for folders that were just looked through
        # How far it is, for the window to look at:
        self.folder, self.current, self.started = (self.folders or [""])[0], "", time.time()
        self.models = self.searched = 0
        self.summaries = []  # a line about each folder that is done

    def run(self):
        library = Library(self.db_path, prepare=False)
        try:
            for folder in self.folders:
                if self.isInterruptionRequested():
                    return
                self.folder, self.current, self.started = folder, "", time.time()
                self.models = self.searched = 0
                self.log("Scanning", folder)
                before = library.conn.total_changes
                try:
                    self._scan(library, folder)
                except FolderUnavailable:
                    self.log("Not connected, or empty", folder)
                    self.unavailable.emit(folder)
                except ScanStopped:
                    continue
                else:
                    self.scanned.emit(folder, library.conn.total_changes != before)
        finally:
            library.conn.close()

    def _scan(self, library, folder):
        found, found_docs, model_dirs = [], [], set()  # not saved yet, and the directories with models
        ignored = library.ignored(folder)
        if ignored and library.take_out_ignored(folder, self.isInterruptionRequested, 0.01):
            self.foundSome.emit(folder)
        types = library.folder_types(folder)
        exts = {e for e in SUPPORTED_EXTS if types.get(e, True)} | {e for e, take in types.items() if take}
        saved, wait, cannot_read = time.monotonic(), SAVE_EVERY, 0

        def listed(path, models, docs, unreadable):
            nonlocal saved, wait, cannot_read, found_docs
            self.current = path
            self.searched += 1
            self.models += len(models)
            for directory in unreadable:
                cannot_read += 1
                self.log("Couldn't be read", directory)
            if models or docs:
                self.log("Found " + ", ".join(f"{n:,} {what}{'s' * (n != 1)}" for n, what in ((len(models), "model"), (len(docs), "document")) if n), path)
            found.extend(models)
            found_docs.extend(docs)
            if models:
                model_dirs.add(path)
            if found and time.monotonic() - saved >= wait:
                changes = library.conn.total_changes
                # Counting the whole folder as unread keeps what hasn't been found again yet.
                library.sync_folder(folder, found, _under_models(found_docs, folder, model_dirs), [folder], self.isInterruptionRequested, 0.01)
                found.clear()
                found_docs = []  # those without a model yet are looked at again at the end
                if library.conn.total_changes != changes:
                    self.foundSome.emit(folder)
                saved, wait = time.monotonic(), min(wait * 1.5, 60)

        if folder in self.found:
            files, unreadable = self.found.pop(folder)
            out = _under_any(ignored)
            by_ext = [(f, os.path.splitext(f[0])[1].lower()) for f in files if not out(f[0])]
            models, docs = [f for f, ext in by_ext if ext in exts], [f for f, ext in by_ext if ext in DOC_EXTS]
            self.models, self.searched = len(models), len({os.path.dirname(f[0]) for f in files})
        else:
            models, docs, unreadable = scan_folder(folder, self.isInterruptionRequested, listed, exts=exts, ignored=ignored)
        # What is in directories that couldn't be read isn't known, so documents above those are kept as well.
        docs = _under_models(docs, folder, {os.path.dirname(m[0]) for m in models} | set(unreadable))
        result = models, docs, unreadable
        self.current = "saving"
        library.sync_folder(folder, *result, stopped=self.isInterruptionRequested, pause=0.01)
        took = time.time() - self.started
        self.summaries.append((folder, len(result[0]), len(result[1]), self.searched, cannot_read, took))
        self.log(f"Scanned in {took:,.0f} s", folder)


class SearchThread(QThread):
    """Finds the models to show, off the main thread: with very many, that takes a second or more."""

    def __init__(self, db_path, query, parent=None):
        super().__init__(parent)
        self.db_path, self.query = db_path, query
        self.rows = None
        self.seconds = 0

    def run(self):
        start = time.perf_counter()
        library = Library(self.db_path, prepare=False)
        try:
            self.rows = library.search(**self.query)
        finally:
            library.conn.close()
            self.seconds = time.perf_counter() - start


class CopyBackupsThread(QThread):
    """Copies the backups to the second location off the main thread, as a network drive can be slow or hang."""

    copied = Signal(bool)

    def __init__(self, source, parent_folder, name, parent=None):
        super().__init__(parent)
        self.args = source, parent_folder, name

    def run(self):
        try:
            copy_history(*self.args)
        except OSError as e:
            print(f"Hoardling: could not copy the backups to the second location: {e}")
            self.copied.emit(False)
        else:
            self.copied.emit(True)


class AvailabilityThread(QThread):
    """Checks which library folders are reachable, off the main thread: a dead network share can make
    even a simple check hang for a long time."""

    checked = Signal(dict)  # folder -> available

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = list(folders)

    def run(self):
        self.checked.emit({folder: folder_available(folder) for folder in self.folders})
