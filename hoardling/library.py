"""The model catalog: library folders, indexed files, tags and favorites, stored in SQLite."""

import os
import re
import sqlite3
import time
import unicodedata
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from hoardling.gcode import bgcode_available
from hoardling.indexer import DOC_EXTS, fts_query
from hoardling.loader import SUPPORTED_EXTS

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (path TEXT PRIMARY KEY);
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


class Library:
    def __init__(self, db_path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path)
        self.backup_path = self.db_path.with_name(BACKUP_NAME)
        self.conn = sqlite3.connect(str(db_path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.create_function("has_tag", 2, _has_tag, deterministic=True)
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

    def backup(self):
        """Copy the whole database to the backup file. Called before each change to folders, tags or favorites,
        so the backup is always the library as it was just before the latest change."""
        tmp = self.backup_path.with_suffix(".tmp")
        try:
            dest = sqlite3.connect(str(tmp))
            try:
                self.conn.backup(dest)
            finally:
                dest.close()
            os.replace(tmp, self.backup_path)
        except (OSError, sqlite3.Error) as e:
            print(f"Hoardling: could not back up the library: {e}")

    def backup_summary(self):
        """(when it was made, folders, tagged or favorite models) for the backup, or None if there is none."""
        if not self.backup_path.exists():
            return None
        try:
            src = sqlite3.connect(f"file:{self.backup_path.as_posix()}?mode=ro", uri=True)
            try:
                folders = src.execute("SELECT COUNT(*) FROM folders").fetchone()[0]
                marked = src.execute("SELECT COUNT(*) FROM models WHERE tags != '' OR favorite = 1").fetchone()[0]
            finally:
                src.close()
        except sqlite3.Error:
            return None
        return time.localtime(self.backup_path.stat().st_mtime), folders, marked

    def restore_from_backup(self):
        """Merge the backup's folders, tags and favorites into the library.

        Models with tags or a favorite in the backup get those back; nothing else is cleared. Tags for
        models not in the library right now are kept and applied when they are next scanned. The current
        library is backed up first, so a restore can itself be undone by restoring again.
        Returns (folders added, models updated, models waiting to be scanned)."""
        src = sqlite3.connect(f"file:{self.backup_path.as_posix()}?mode=ro", uri=True)
        try:
            folders = list(dict.fromkeys(normalize_folder(r[0]) for r in src.execute("SELECT path FROM folders")))
            marked = src.execute("SELECT path, tags, favorite, size, mtime FROM models WHERE tags != '' OR favorite = 1").fetchall()
            columns = {r[1] for r in src.execute("PRAGMA table_info(pending_restore)")}
            fields = ", ".join(c if c in columns else "NULL" for c in PENDING_COLUMNS)
            missing = src.execute(f"SELECT path, tags, favorite, {fields} FROM pending_restore").fetchall() if columns else []
        finally:
            src.close()
        self.backup()
        have = set(self.folders())
        added = [f for f in folders if f not in have]
        updated = waiting = 0
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO folders(path) VALUES (?)", [(f,) for f in added])
            for path, tags, favorite, size, mtime in marked:
                cur = self.conn.execute("UPDATE models SET tags = ?, favorite = ? WHERE path = ?", (tags, favorite, path))
                if cur.rowcount:
                    updated += 1
                else:
                    waiting += 1
                    self.conn.execute(
                        "INSERT OR REPLACE INTO pending_restore(path, tags, favorite, size, mtime) VALUES (?, ?, ?, ?, ?)",
                        (path, tags, favorite, size, mtime),
                    )
            for row in missing:
                if not self.conn.execute("SELECT 1 FROM models WHERE path = ?", (row[0],)).fetchone():
                    waiting += 1
                    self.conn.execute(
                        "INSERT OR REPLACE INTO pending_restore(path, tags, favorite, size, mtime, last_id)"
                        " VALUES (?, ?, ?, ?, ?, ?)", row
                    )
        return added, updated, waiting

    # ---- folders ----

    def add_folder(self, path):
        """Add a library folder; returns it as stored (normalized)."""
        path = normalize_folder(path)
        self.backup()
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (path,))
        return path

    def remove_folders(self, paths):
        """Remove library folders, with their models' tags. One backup covers them all, so Restore brings all back."""
        self.backup()
        with self.conn:
            for path in paths:
                self.conn.execute("DELETE FROM folders WHERE path = ?", (path,))
                self.conn.execute("DELETE FROM models WHERE folder = ?", (path,))
                self.conn.execute("DELETE FROM docs WHERE folder = ?", (path,))
            removed, kept = _under_any(paths), _under_any(self.folders())
            self.conn.executemany(
                "DELETE FROM pending_restore WHERE path = ?",
                [(p,) for p in self.missing_paths() if removed(p) and not kept(p)],
            )

    def sync_folder(self, folder, files, docs=(), unreadable=()):
        """Make the index for one folder match `files` and `docs` [(path, size, mtime)]. Keeps tags of unchanged
        paths. Entries under `unreadable` directories (ones the scan could not read) are left alone."""
        seen = {f[0] for f in files}
        existing = {r["path"]: r for r in self.conn.execute("SELECT path, size, mtime FROM models WHERE folder = ?", (folder,))}
        keep = _under_any(unreadable)
        gone = [p for p in existing if p not in seen and not keep(p)]
        if gone:
            self.backup()
        last_id = self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM models").fetchone()[0]
        with self.conn:
            for path, size, mtime in files:
                old = existing.get(path)
                if old is None:
                    p = Path(path)
                    self.conn.execute(
                        "INSERT OR IGNORE INTO models(path, folder, name, ext, size, mtime) VALUES (?, ?, ?, ?, ?, ?)",
                        (path, folder, p.stem, p.suffix.lower().lstrip("."), size, mtime),
                    )
                elif old["size"] != size or old["mtime"] != mtime:
                    self.conn.execute(
                        "UPDATE models SET size = ?, mtime = ?, dx = NULL, dy = NULL, dz = NULL, tris = NULL WHERE path = ?",
                        (size, mtime, path),
                    )
            self.conn.executemany(  # remember the tags of files that are gone; they may only have moved
                """INSERT OR REPLACE INTO pending_restore(path, tags, favorite, size, mtime, last_id)
                   SELECT path, tags, favorite, size, mtime, ? FROM models WHERE path = ? AND (tags != '' OR favorite = 1)""",
                [(last_id, p) for p in gone],
            )
            self.conn.executemany("DELETE FROM models WHERE path = ?", [(p,) for p in gone])
            self._apply_pending_restore(folder)
            self._sync_docs(folder, docs, keep)
            self._link_docs(folder)
        return len(seen - existing.keys()), len(gone)

    def _apply_pending_restore(self, folder):
        self.conn.execute(
            """UPDATE models SET
                   tags = (SELECT tags FROM pending_restore p WHERE p.path = models.path),
                   favorite = (SELECT favorite FROM pending_restore p WHERE p.path = models.path)
               WHERE folder = ? AND path IN (SELECT path FROM pending_restore)""",
            (folder,),
        )
        self.conn.execute("DELETE FROM pending_restore WHERE path IN (SELECT path FROM models)")

    def _sync_docs(self, folder, docs, keep):
        seen = {d[0] for d in docs}
        existing = {r["path"]: r for r in self.conn.execute("SELECT path, size, mtime FROM docs WHERE folder = ?", (folder,))}
        for path, size, mtime in docs:
            old = existing.get(path)
            if old is None:
                self.conn.execute(
                    "INSERT OR IGNORE INTO docs(path, folder, dir, kind, size, mtime) VALUES (?, ?, ?, ?, ?, ?)",
                    (path, folder, os.path.dirname(path), Path(path).suffix.lower().lstrip("."), size, mtime),
                )
            elif old["size"] != size or old["mtime"] != mtime:
                self.conn.execute("UPDATE docs SET size = ?, mtime = ? WHERE path = ?", (size, mtime, path))
        self.conn.executemany("DELETE FROM docs WHERE path = ?", [(p,) for p in existing if p not in seen and not keep(p)])

    def _link_docs(self, folder):
        """Each model is described by the documents in its directory and the directories above it,
        up to the library folder. Documents directly in the library folder only describe the models
        beside them, or every model would match them."""
        by_dir = {}
        for r in self.conn.execute("SELECT id, dir FROM docs WHERE folder = ?", (folder,)):
            by_dir.setdefault(r["dir"], []).append(r["id"])
        self.conn.execute("DELETE FROM model_docs WHERE model_id IN (SELECT id FROM models WHERE folder = ?)", (folder,))
        if not by_dir:
            return
        links = []
        for r in self.conn.execute("SELECT id, path FROM models WHERE folder = ?", (folder,)):
            model_dir = d = os.path.dirname(r["path"])
            while True:
                if d in by_dir and (d != folder or model_dir == folder):
                    links += [(r["id"], doc_id) for doc_id in by_dir[d]]
                parent = os.path.dirname(d)
                if d == folder or parent == d or len(parent) < len(folder):
                    break
                d = parent
        self.conn.executemany("INSERT OR IGNORE INTO model_docs(model_id, doc_id) VALUES (?, ?)", links)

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

    def search(self, text="", ext=None, folder=None, favorites=False, sort="Name", titles=True):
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
        self.backup()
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
        self.backup()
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
        self.backup()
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
        self.backup()
        with self.conn:
            self.conn.executemany("DELETE FROM pending_restore WHERE path = ?", [(p,) for p in paths])

    def folder_counts(self):
        """Models per library folder."""
        return dict(tuple(r) for r in self.conn.execute("SELECT folder, COUNT(*) FROM models GROUP BY folder"))

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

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


def scan_folder(folder):
    """Model files and documents under folder, as lists of (path, size, mtime), plus the directories that
    could not be read. Skips hidden files and folders. Raises FolderUnavailable if the folder itself is
    missing, unreadable or empty, or disappears during the scan."""
    if not folder_available(folder):
        raise FolderUnavailable(folder)
    models, docs, unreadable = [], [], []

    def on_error(error):
        unreadable.append(error.filename)

    for root, dirs, files in os.walk(folder, onerror=on_error):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if name.startswith("."):
                continue
            ext = Path(name).suffix.lower()
            target = models if ext in SUPPORTED_EXTS else docs if ext in DOC_EXTS else None
            if target is None:
                continue
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                unreadable.append(root)  # don't treat the rest of this directory as deleted
                continue
            target.append((path, st.st_size, st.st_mtime))
    if not os.path.isdir(folder):
        raise FolderUnavailable(folder)  # unplugged mid-scan
    return models, docs, unreadable


class ScanThread(QThread):
    """Walks folders off the main thread; the main thread writes results to the database."""

    scanned = Signal(str, list, list, list)  # folder, models, docs [(path, size, mtime)], unreadable dirs
    unavailable = Signal(str)  # folder that is missing, unreadable or empty

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = list(folders)

    def run(self):
        for folder in self.folders:
            try:
                result = scan_folder(folder)
            except FolderUnavailable:
                self.unavailable.emit(folder)
            else:
                self.scanned.emit(folder, *result)


class AvailabilityThread(QThread):
    """Checks which library folders are reachable, off the main thread: a dead network share can make
    even a simple check hang for a long time."""

    checked = Signal(dict)  # folder -> available

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = list(folders)

    def run(self):
        self.checked.emit({folder: folder_available(folder) for folder in self.folders})
