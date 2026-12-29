"""The model catalog: library folders, indexed files, tags and favorites, stored in SQLite."""

import os
import sqlite3
from pathlib import Path

from PySide6.QtCore import QThread, Signal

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

CREATE TRIGGER IF NOT EXISTS models_deleted AFTER DELETE ON models BEGIN
    DELETE FROM model_fts WHERE rowid = old.id;
    DELETE FROM model_docs WHERE model_id = old.id;
END;
CREATE TRIGGER IF NOT EXISTS docs_deleted AFTER DELETE ON docs BEGIN
    DELETE FROM doc_fts WHERE rowid = old.id;
    DELETE FROM model_docs WHERE doc_id = old.id;
END;
"""

# Columns added after the first release; added to older databases on open.
MODEL_COLUMNS = {
    "meta": "TEXT NOT NULL DEFAULT ''",  # text embedded in the model file
    "indexed": "TEXT",  # "size|mtime" of the version whose metadata is indexed
}

SORTS = {
    "Name": "name COLLATE NOCASE",
    "Newest": "mtime DESC",
    "Largest": "size DESC",
}


class Library:
    def __init__(self, db_path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path)
        self.conn = sqlite3.connect(str(db_path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        # WAL lets the background indexer write while the window reads.
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(models)")}
        with self.conn:
            for column, decl in MODEL_COLUMNS.items():
                if column not in have:
                    self.conn.execute(f"ALTER TABLE models ADD COLUMN {column} {decl}")

    def folders(self):
        return [r["path"] for r in self.conn.execute("SELECT path FROM folders ORDER BY path")]

    def add_folder(self, path):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO folders(path) VALUES (?)", (str(path),))

    def remove_folder(self, path):
        with self.conn:
            self.conn.execute("DELETE FROM folders WHERE path = ?", (path,))
            self.conn.execute("DELETE FROM models WHERE folder = ?", (path,))
            self.conn.execute("DELETE FROM docs WHERE folder = ?", (path,))

    def sync_folder(self, folder, files, docs=()):
        """Make the index for one folder match `files` and `docs` [(path, size, mtime)]. Keeps tags of unchanged paths."""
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
            self._sync_docs(folder, docs)
            self._link_docs(folder)
        return len(seen - existing.keys()), len(gone)

    def _sync_docs(self, folder, docs):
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
        self.conn.executemany("DELETE FROM docs WHERE path = ?", [(p,) for p in existing if p not in seen])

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

    def search(self, text="", ext=None, folder=None, favorites=False, sort="Name"):
        """Every word in `text` must match the model, either directly or through a document.

        Directly: anywhere in its name, tags or path, or as the start of a word in its embedded metadata.
        Through a document: as the start of a word in a README or PDF that describes it. A document is
        shared by every model in its folder, so it only counts when none of those models match the word
        directly. Otherwise a PDF listing all the parts in a download would make every part match the
        name of any one of them.
        """
        sql, args = ["SELECT * FROM models WHERE 1"], []
        for word in text.split():
            like = f"%{word}%"
            query = fts_query(word)
            direct = "{m}name LIKE ? OR {m}tags LIKE ? OR {m}path LIKE ?"
            direct_args = [like, like, like]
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
        sql.append(f"ORDER BY {SORTS.get(sort, SORTS['Name'])}")
        return [dict(r) for r in self.conn.execute(" ".join(sql), args)]

    def get(self, path):
        row = self.conn.execute("SELECT * FROM models WHERE path = ?", (path,)).fetchone()
        return dict(row) if row else None

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

    def update(self, path, **fields):
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self.conn:
            self.conn.execute(f"UPDATE models SET {cols} WHERE path = ?", (*fields.values(), path))


def scan_folder(folder):
    """Model files and documents under folder, as two lists of (path, size, mtime). Skips hidden files and folders."""
    models, docs = [], []
    for root, dirs, files in os.walk(folder):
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
                continue
            target.append((path, st.st_size, st.st_mtime))
    return models, docs


class ScanThread(QThread):
    """Walks folders off the main thread; the main thread writes results to the database."""

    scanned = Signal(str, list, list)  # folder, models [(path, size, mtime)], docs [(path, size, mtime)]

    def __init__(self, folders, parent=None):
        super().__init__(parent)
        self.folders = list(folders)

    def run(self):
        for folder in self.folders:
            self.scanned.emit(folder, *scan_folder(folder))
