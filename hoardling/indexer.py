"""Full-text indexing: what each model file says about itself, plus the documents beside it.

Two sources feed the search index:

* Model metadata: titles (shown as the model's name), designers, descriptions and object names embedded in
  3MF, STL, OBJ, STEP, PLY and glTF files, the slicer's settings in G-code, plus notes and PDFs bundled inside
  3MF projects. Only the start of each file is read, so this stays fast.
* Documents: READMEs, text, Markdown, HTML and PDF files in the library folders.
  A document applies to every model in its folder and the folders below it.

Indexing runs on a background thread with its own database connection. It is
incremental: a file is re-read only when its size or modification time changes.
PDFs go last because they are the slowest; long ones are capped.
"""

import html
import io
import json
import re
import os
import sqlite3
import struct
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from hoardling.gcode import gcode_meta

DOC_EXTS = {".txt", ".md", ".markdown", ".pdf", ".html", ".htm"}

MAX_DOC_TEXT = 200_000  # characters kept per document
MAX_META_TEXT = 20_000  # characters kept per model file
MAX_PDF_PAGES = 40
MAX_TEXT_BYTES = 1_000_000  # bytes read from a text or HTML document
MAX_EMBEDDED_BYTES = 30_000_000  # largest document read from inside a 3MF
BATCH = 64  # files per database transaction
WORKERS = 4

# PDFium is not thread-safe, so PDF text extraction runs one document at a time.
_pdf_lock = threading.Lock()

_WS = re.compile(r"[\s\x00-\x1f\x7f]+")
_TAG = re.compile(r"<[^>]+>")
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")
_WORDS = re.compile(r"\w+")


class Unreachable(Exception):
    """The file can't be opened now, e.g. because its drive was disconnected. That says nothing about what is in it."""


def can_read(path):
    try:
        with open(path, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def _clean(text, limit):
    return _WS.sub(" ", text).strip()[:limit]


def _strip_html(text):
    return html.unescape(_TAG.sub(" ", _SCRIPT.sub(" ", text)))


def name_words(name):
    """The file name plus its camelCase and number boundaries split apart: DragonEgg2 -> DragonEgg2 Dragon Egg 2."""
    return f"{name} {_CAMEL.sub(' ', name)}"


def fts_query(word):
    """An FTS5 prefix query for one search word, or None if it has no letters or digits."""
    tokens = _WORDS.findall(word)
    return '"' + " ".join(tokens) + '"*' if tokens else None


# ---- documents ----


def pdf_text(source):
    """Text of the first pages of a PDF, from a path or bytes."""
    import pypdfium2 as pdfium

    parts, total = [], 0
    with _pdf_lock:
        pdf = pdfium.PdfDocument(source)
        try:
            for i in range(min(len(pdf), MAX_PDF_PAGES)):
                page = pdf[i]
                textpage = page.get_textpage()
                text = textpage.get_text_bounded()
                textpage.close()
                page.close()
                parts.append(text)
                total += len(text)
                if total >= MAX_DOC_TEXT:
                    break
        finally:
            pdf.close()
    return " ".join(parts)


def doc_text_from_bytes(data, ext):
    if ext == ".pdf":
        return pdf_text(data)
    text = data[:MAX_TEXT_BYTES].decode("utf-8", errors="replace")
    if ext in (".html", ".htm"):
        text = _strip_html(text)
    return text


def doc_text(path):
    """Searchable text of a document file; empty if it makes no sense. Raises Unreachable if it can't be opened."""
    ext = Path(path).suffix.lower()
    try:
        if ext == ".pdf":
            text = pdf_text(path)
        else:
            with open(path, "rb") as f:
                text = doc_text_from_bytes(f.read(MAX_TEXT_BYTES), ext)
    except Exception as e:
        if not can_read(path):
            raise Unreachable(path) from e
        return ""
    return _clean(text, MAX_DOC_TEXT)


# ---- model metadata ----


def _read_head(path, n):
    with open(path, "rb") as f:
        return f.read(n)


# Header text that names the program or format, not the model: "Exported from Blender", "COLOR=...".
_NOT_A_TITLE = re.compile(
    r"export|generat|creat|convert|binary|\bstl\b|\bascii\b|solidworks|autodesk|fusion ?360|inventor|"
    r"blender|onshape|rhino|openscad|meshmixer|meshlab|sketchup|freecad|tinkercad|cura|prusa|slic3r|"
    r"bambu|orca|netfabb|materialise|magics|vcg|numpy|trimesh|cadquery|catia|creo|\bnx\b|zbrush|"
    r"3d ?builder|meshconv|color *=|material *=|untitled|^(mesh|model|object|part|body|default|"
    r"unnamed|noname|none|stl ?file|solid)[\s_-]*\d*$",
    re.I,
)
_TITLE_MAX = 120


def clean_title(text):
    """A model's own name from inside its file, or "" if the text is not a usable name."""
    text = "".join(c if c.isprintable() else " " for c in text.split("\x00", 1)[0])
    text = _WS.sub(" ", text).strip(" _-.")
    if not (2 <= len(text) <= _TITLE_MAX) or _NOT_A_TITLE.search(text):
        return ""
    # Mostly letters and digits: rules out leftover binary bytes and decorations like "*****".
    if sum(c.isalnum() for c in text) < 0.7 * len(text.replace(" ", "")) or not any(c.isalpha() for c in text):
        return ""
    return text


def _stl_meta(path):
    """(searchable text, title) from an STL: the name after "solid" in a text STL, or the 80-byte
    header of a binary one, where many exporters put the model's name."""
    with open(path, "rb") as f:
        head = f.read(512)
        f.seek(0, 2)
        size = f.tell()
    count = struct.unpack("<I", head[80:84])[0] if len(head) >= 84 else -1
    if size == 84 + 50 * count:  # binary, even when the header happens to start with "solid"
        text = head[:80].decode("latin-1")
        if text[:5].lower() == "solid":
            text = text[5:]
    else:
        text = head.split(b"\n", 1)[0][5:].decode("utf-8", errors="ignore")
    text = text.split("\x00", 1)[0]
    return "".join(c if c.isprintable() else " " for c in text), clean_title(text)


_3MF_META = re.compile(r'<metadata\s+name="([^"]+)"[^>]*>(.*?)</metadata>', re.S)
_3MF_OBJECT_NAME = re.compile(r'<object\b[^>]*\bname="([^"]*)"')
_CONFIG_NAME = re.compile(r'key="name"\s+value="([^"]*)"')
_SKIP_3MF_KEYS = {"CreationDate", "ModificationDate", "Thumbnail", "DesignerCover", "DesignerUserId", "ProfileCover"}


def _3mf_meta(path):
    parts, title = [], ""
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            name = info.filename
            lower = name.lower()
            if lower.startswith("3d/") and lower.endswith(".model"):
                with zf.open(info) as f:
                    head = f.read(262_144).decode("utf-8", errors="ignore")
                for key, value in _3MF_META.findall(head):
                    if key not in _SKIP_3MF_KEYS:
                        parts.append(_strip_html(html.unescape(value)))
                    if key.lower() == "title" and not title:
                        title = clean_title(_strip_html(html.unescape(value)))
                parts += [html.unescape(n) for n in _3MF_OBJECT_NAME.findall(head)]
            elif lower.startswith("metadata/") and lower.endswith(".config") and "model" in lower:
                # Object and part names from Bambu Studio, OrcaSlicer and PrusaSlicer projects.
                with zf.open(info) as f:
                    head = f.read(524_288).decode("utf-8", errors="ignore")
                parts += [html.unescape(n) for n in _CONFIG_NAME.findall(head)]
            elif Path(lower).suffix in DOC_EXTS and info.file_size <= MAX_EMBEDDED_BYTES:
                # Notes and PDFs bundled in the project, e.g. Bambu's Auxiliaries/ folder.
                parts.append(Path(name).stem)
                try:
                    parts.append(doc_text_from_bytes(zf.read(info), Path(lower).suffix)[:MAX_META_TEXT])
                except Exception:
                    pass
    return " ".join(parts), title


def _obj_meta(path):
    names = []
    for line in _read_head(path, 131_072).decode("utf-8", errors="ignore").splitlines():
        if line.startswith("#"):
            names.append(line[1:])
        elif line.startswith(("o ", "g ", "mtllib ")):
            names.append(line.split(None, 1)[1] if " " in line else "")
        if len(names) >= 200:
            break
    return " ".join(dict.fromkeys(names))


def _ply_off_meta(path):
    lines = []
    for line in _read_head(path, 16_384).decode("latin-1").splitlines():
        if line.startswith(("comment ", "obj_info ")):
            lines.append(line.split(None, 1)[1] if " " in line else "")
        elif line.startswith("#"):
            lines.append(line[1:])
        elif line.strip() == "end_header":
            break
    return " ".join(lines)


_STEP_HEADER = re.compile(r"HEADER;(.*?)ENDSEC;", re.S)
_STEP_STRING = re.compile(r"'((?:[^']|'')*)'")
_STEP_PRODUCT = re.compile(r"PRODUCT\s*\(\s*'((?:[^']|'')*)'\s*,\s*'((?:[^']|'')*)'")


def _step_meta(path):
    head = _read_head(path, 262_144).decode("latin-1")
    parts = []
    header = _STEP_HEADER.search(head)
    if header:
        parts += _STEP_STRING.findall(header.group(1))
    for pid, pname in _STEP_PRODUCT.findall(head):
        parts += [pid, pname]
    return " ".join(p.replace("''", "'") for p in parts if p and not p.startswith("$"))


def _gltf_json_meta(doc):
    parts = []
    asset = doc.get("asset", {})
    parts += [str(asset.get("generator", "")), str(asset.get("copyright", ""))]
    if isinstance(asset.get("extras"), dict):
        parts += [str(v) for v in asset["extras"].values()]
    for key in ("scenes", "nodes", "meshes", "materials"):
        for item in doc.get(key, [])[:500]:
            if isinstance(item, dict) and item.get("name"):
                parts.append(str(item["name"]))
    return " ".join(dict.fromkeys(parts))


def _glb_meta(path):
    with open(path, "rb") as f:
        magic, _version, _length = struct.unpack("<4sII", f.read(12))
        if magic != b"glTF":
            return ""
        chunk_len, chunk_type = struct.unpack("<II", f.read(8))
        if chunk_type != 0x4E4F534A or chunk_len > 4_000_000:  # "JSON"
            return ""
        return _gltf_json_meta(json.loads(f.read(chunk_len)))


def _gltf_meta(path):
    if Path(path).stat().st_size > 8_000_000:
        return ""
    with open(path, "rb") as f:
        return _gltf_json_meta(json.load(io.TextIOWrapper(f, encoding="utf-8")))


_META_READERS = {
    "stl": _stl_meta,
    "3mf": _3mf_meta,
    "obj": _obj_meta,
    "ply": _ply_off_meta,
    "off": _ply_off_meta,
    "step": _step_meta,
    "stp": _step_meta,
    "glb": _glb_meta,
    "gltf": _gltf_meta,
    "gcode": gcode_meta,
    "bgcode": gcode_meta,
}


def model_meta(path, ext):
    """(searchable text, title) embedded in a model file. The title is the model's own name, when
    the file has one worth showing; both are empty if there is nothing or it makes no sense.
    Raises Unreachable if the file can't be opened."""
    reader = _META_READERS.get(ext)
    if reader is None:
        return "", ""
    try:
        found = reader(path)
    except Exception as e:
        if not can_read(path):
            raise Unreachable(path) from e
        return "", ""
    text, title = found if isinstance(found, tuple) else (found, "")
    return _clean(text, MAX_META_TEXT), title


# ---- background indexing ----


class IndexThread(QThread):
    """Reads pending models and documents and writes their text to the search index."""

    batchSaved = Signal(bool)  # whether any of the files had a name of its own inside

    def __init__(self, db_path, parent=None):
        super().__init__(parent)
        self.db_path = str(db_path)
        self.done = 0
        self.total = 0
        self.current = ""  # the file being read
        self.started = 0.0
        self.log = lambda what, file: None
        self.skipped = set()  # (kind, id) of files that couldn't be reached the last time it ran; they stay pending
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        self._stop = False
        self.skipped = set()
        conn = sqlite3.connect(self.db_path, timeout=30)
        try:
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                while not self._stop:
                    tasks = [t for t in self._pending(conn) if t[:2] not in self.skipped]
                    if not tasks:
                        break
                    self.started = time.time()
                    self.done, self.total = 0, len(tasks)
                    while tasks and not self._stop:
                        batch, tasks = tasks[:BATCH], tasks[BATCH:]
                        results = list(pool.map(self._read, batch))
                        read = [(t, r) for t, r in zip(batch, results) if r is not None]
                        if len(read) < len(batch):
                            self.skipped.update(t[:2] for t, r in zip(batch, results) if r is None)
                            tasks = self._without_gone(conn, tasks)
                        if read:
                            self._save(conn, *zip(*read))
                            self.batchSaved.emit(any(t[0] == "model" and r[1] for t, r in read))
        finally:
            conn.close()
            self.done = self.total = 0

    def _read(self, task):
        self.current = task[2]
        try:
            result = _extract(task)
        except Unreachable:
            result = None
        self.done += 1
        self.log("Read for search" if result is not None else "Couldn't be reached", task[2])
        return result

    def _without_gone(self, conn, tasks):
        """Leave out the files in library folders that are gone, rather than waiting for each of them to fail."""
        gone = []
        for (folder,) in conn.execute("SELECT path FROM folders").fetchall():
            try:
                os.listdir(folder)
            except OSError:
                gone.append(os.path.join(folder, ""))
        left = [t for t in tasks if not t[2].startswith(tuple(gone))]
        if len(left) < len(tasks):
            self.skipped.update({t[:2] for t in tasks} - {t[:2] for t in left})
            self.total -= len(tasks) - len(left)
        return left

    @staticmethod
    def _pending(conn):
        sig = "size || '|' || mtime"
        docs = conn.execute(f"SELECT 'doc', id, path, kind, size, mtime FROM docs WHERE indexed IS NOT ({sig})").fetchall()
        models = conn.execute(
            f"SELECT 'model', id, path, ext, size, mtime, name FROM models WHERE indexed IS NOT ({sig})"
        ).fetchall()
        # Cheapest first, so most of the index is ready quickly: text documents, then models, then PDFs.
        text_docs = [d for d in docs if d[3] != "pdf"]
        pdfs = [d for d in docs if d[3] == "pdf"]
        return text_docs + models + pdfs

    @staticmethod
    def _save(conn, batch, results):
        with conn:
            for task, text in zip(batch, results):
                kind, row_id, _path, _ext, size, mtime = task[:6]
                if kind == "doc":
                    # Only store text for the version that was read; skip if it changed or was removed meanwhile.
                    cur = conn.execute(
                        "UPDATE docs SET indexed = size || '|' || mtime WHERE id = ? AND size = ? AND mtime = ?",
                        (row_id, size, mtime),
                    )
                    if cur.rowcount:
                        conn.execute("DELETE FROM doc_fts WHERE rowid = ?", (row_id,))
                        conn.execute("INSERT INTO doc_fts(rowid, text) VALUES (?, ?)", (row_id, text))
                else:
                    text, title = text
                    cur = conn.execute(
                        "UPDATE models SET meta = ?, title = ?, indexed = size || '|' || mtime"
                        " WHERE id = ? AND size = ? AND mtime = ?",
                        (text, title, row_id, size, mtime),
                    )
                    if cur.rowcount:
                        conn.execute("DELETE FROM model_fts WHERE rowid = ?", (row_id,))
                        conn.execute(
                            "INSERT INTO model_fts(rowid, words, meta) VALUES (?, ?, ?)",
                            (row_id, f"{name_words(task[6])} {name_words(title)}", text),
                        )


def _extract(task):
    kind, _id, path, ext = task[:4]
    return doc_text(path) if kind == "doc" else model_meta(path, ext)
