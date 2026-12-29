"""The model catalog: library folders, indexed files, tags and favorites, stored in SQLite."""

import os
import sqlite3
from pathlib import Path

from PySide6.QtCore import QThread, Signal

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
"""

SORTS = {
    "Name": "name COLLATE NOCASE",
    "Newest": "mtime DESC",
    "Largest": "size DESC",
}


class Library:
    def __init__(self, db_path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def folders(self):
        return [r["path"] for r in self.conn.execute("SELECT path FROM folders ORDER BY path")]

    def add_folder(self, path):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (str(path),))

    def remove_folder(self, path):
        with self.conn:
            self.conn.execute("DELETE FROM folders WHERE path = ?", (path,))
            self.conn.execute("DELETE FROM models WHERE folder = ?", (path,))

    def sync_folder(self, folder, files):
        """Make the index for one folder match `files` [(path, size, mtime)]. Keeps tags of unchanged paths."""
        seen = {f[0] for f in files}
        existing = {r["path"]: r for r in self.conn.execute("SELECT path, size, mtime FROM models WHERE folder = ?", (folder,))}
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
            gone = [p for p in existing if p not in seen]
            self.conn.executemany("DELETE FROM models WHERE path = ?", [(p,) for p in gone])
        return len(seen - existing.keys()), len(gone)

    def search(self, text="", ext=None, folder=None, favorites=False, sort="Name"):
        """Every word in `text` must appear in the name, tags, or path."""
        sql, args = ["SELECT * FROM models WHERE 1"], []
        for word in text.split():
            sql.append("AND (name LIKE ? OR tags LIKE ? OR path LIKE ?)")
            args += [f"%{word}%"] * 3
        if ext:
            sql.append(f"AND ext IN ({','.join('?' * len(ext))})")
            args += ext
        if folder:
            sql.append("AND folder = ?")
            args.append(folder)
        if favorites:
            sql.append("AND favorite = 1")
        sql.append(f"ORDER BY {SORTS.get(sort, SORTS['Name'])}")
        return [dict(r) for r in self.conn.execute(" ".join(sql), args)]

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

    def update(self, path, **fields):
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.conn:
            self.conn.execute(f"UPDATE models SET {cols} WHERE path = ?", (*fields.values(), path))


def scan_folder(folder):
    """All supported model files under folder, skipping hidden files and folders."""
    found = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if name.startswith(".") or Path(name).suffix.lower() not in SUPPORTED_EXTS:
                continue
            path = os.path.join(root, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            found.append((path, st.st_size, st.st_mtime))
    return found


class ScanThread(QThread):
    """Walks folders off the main thread; the main thread writes results to the database."""

    scanned = Signal(str, list)  # folder, [(path, size, mtime)]

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = list(folders)

    def run(self):
        for folder in self.folders:
            self.scanned.emit(folder, scan_folder(folder))
