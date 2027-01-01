"""Render model thumbnails in background threads.

Uses a small software renderer (QPainter on a QImage) rather than VTK, because
QImage painting is safe off the main thread and needs no OpenGL context.
"""

import hashlib
import os
import re
import shutil
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF

from hoardling.gcode import GCODE_EXTS, picture
from hoardling.indexer import can_read
from hoardling.loader import load_mesh, mesh_stats

THUMB_SIZE = 256
MAX_FACES = 40_000
GOLD = np.array([222, 168, 64], dtype=np.float64)
SHADES = 64
MAX_IN_MEMORY = 600  # decoded thumbnails kept in memory; the rest reload from the disk cache


def _view_matrix(azimuth_deg=-35.0, elevation_deg=28.0):
    """Rotation from model space (Z up, front = -Y) to screen space (x right, y up, z toward viewer)."""
    a, e = np.radians(azimuth_deg), np.radians(elevation_deg)
    rz = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    to_screen = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])
    rx = np.array([[1, 0, 0], [0, np.cos(e), -np.sin(e)], [0, np.sin(e), np.cos(e)]])
    return rx @ to_screen @ rz


def _reduce(verts, faces):
    if len(faces) <= MAX_FACES:
        return verts, faces
    try:
        import trimesh

        # process=True merges duplicate vertices (STL stores each triangle separately), which decimation needs.
        small = trimesh.Trimesh(verts, faces, process=True).simplify_quadric_decimation(face_count=MAX_FACES)
        return np.asarray(small.vertices), np.asarray(small.faces)
    except Exception:
        idx = np.random.default_rng(0).choice(len(faces), MAX_FACES, replace=False)
        return verts, faces[idx]


def render_thumbnail(verts, faces, size=THUMB_SIZE):
    """Return a transparent QImage of the mesh, shaded gold, seen from the front-right and above."""
    verts, faces = _reduce(verts, faces)
    pts = (verts - (verts.min(axis=0) + verts.max(axis=0)) / 2) @ _view_matrix().T

    scale_px = size * 2  # draw at 2x then downscale for smooth edges
    extent = max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1]), 1e-9)
    s = scale_px * 0.84 / extent
    sx = scale_px / 2 + pts[:, 0] * s
    sy = scale_px / 2 - pts[:, 1] * s

    tri = pts[faces]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    keep = lengths > 0
    faces, normals = faces[keep], normals[keep] / lengths[keep, None]
    depth = pts[faces][:, :, 2].mean(axis=1)

    # Two-sided lighting, because many downloaded STLs have inconsistent winding.
    key = np.array([-0.45, 0.65, 0.62])
    key /= np.linalg.norm(key)
    light = 0.22 + 0.63 * np.abs(normals @ key) + 0.15 * np.abs(normals[:, 2])
    shade = np.clip((light * (SHADES - 1)).astype(int), 0, SHADES - 1)

    colors = [QColor(*np.clip(GOLD * (i / (SHADES - 1)) * 1.08, 0, 255).astype(int)) for i in range(SHADES)]
    pens = [QPen(c, 1.2) for c in colors]

    image = QImage(scale_px, scale_px, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    for f in np.argsort(depth):  # far to near
        a, b, c = faces[f]
        i = shade[f]
        painter.setPen(pens[i])
        painter.setBrush(colors[i])
        painter.drawPolygon(QPolygonF([QPointF(sx[a], sy[a]), QPointF(sx[b], sy[b]), QPointF(sx[c], sy[c])]))
    painter.end()
    return image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def fit_picture(image, size=THUMB_SIZE):
    """A picture from inside a file, scaled to fit a transparent square thumbnail."""
    out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    scaled = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(out)
    painter.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    painter.end()
    return out


_FILE_NAME = re.compile(r"[0-9a-f]{40}\.png")  # the names this module gives its files; no others are ever touched


class _Signals(QObject):
    done = Signal(str, bool, object)  # path, ok, stats dict, or whether the file could be opened


class _ThumbJob(QRunnable):
    def __init__(self, path, out_path, signals):
        super().__init__()
        self.path, self.out_path, self.signals = path, out_path, signals

    def run(self):
        try:
            if Path(self.path).suffix.lower() in GCODE_EXTS:
                # Use the slicer's own picture; reading the whole print is slow, so that waits until it's opened.
                image = picture(self.path)
                if image is not None:
                    self._save(fit_picture(image))
                    self.signals.done.emit(self.path, True, {})
                    return
            verts, faces = load_mesh(self.path)
            self._save(render_thumbnail(verts, faces))
            self.signals.done.emit(self.path, True, mesh_stats(verts, faces))
        except Exception:
            self.signals.done.emit(self.path, False, can_read(self.path))

    def _save(self, image):
        part = f"{self.out_path}.part"  # renamed once complete, so a half-written thumbnail is never used
        if not image.save(part, "PNG"):
            raise OSError(f"Could not save {self.out_path}")
        os.replace(part, self.out_path)


class ThumbnailManager(QObject):
    """Caches thumbnails on disk and in memory; renders missing ones in a thread pool."""

    ready = Signal(str, object)  # path, stats dict (None if rendering failed)

    def __init__(self, cache_dir, icon_size, parent=None):
        super().__init__(parent)
        self.icon_size = icon_size
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        # Keyed by file version (path, mtime, size), so a file that changes on disk gets a new thumbnail.
        self._pixmaps = OrderedDict()  # version -> QPixmap, least recently used first
        self._pending = set()
        self._failed = set()
        self._unreachable = set()  # those of the failed ones that couldn't be opened
        self._out_paths = {}

    def _cache_path(self, row):
        key = f"{row['path']}|{row['mtime']}|{row['size']}".encode()
        return self.cache_dir / (hashlib.sha1(key).hexdigest() + ".png")

    def pixmap(self, row):
        """The thumbnail if available; otherwise queues a render and returns None."""
        path, version = row["path"], self._version(row)
        if version in self._pixmaps:
            self._pixmaps.move_to_end(version)
            return self._pixmaps[version]
        cached = self._cache_path(row)
        if cached.exists():
            return self._remember(version, self._load(cached))
        if path not in self._pending and version not in self._failed:
            self._pending.add(path)
            self._out_paths[path] = (version, cached)
            self.pool.start(_ThumbJob(path, cached, self._signals))
        return None

    def _load(self, file):
        pm = QPixmap(str(file))
        if pm.width() > self.icon_size:
            pm = pm.scaled(
                self.icon_size, self.icon_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        return pm

    @staticmethod
    def _version(row):
        return (row["path"], row["mtime"], row["size"])

    def _remember(self, version, pm):
        self._pixmaps[version] = pm
        self._pixmaps.move_to_end(version)
        while len(self._pixmaps) > MAX_IN_MEMORY:
            self._pixmaps.popitem(last=False)
        return pm

    def _files(self):
        """Every thumbnail on disk, as directory entries."""
        try:
            with os.scandir(self.cache_dir) as entries:
                return [e for e in entries if _FILE_NAME.fullmatch(e.name)]
        except OSError:
            return []

    def usage(self):
        """(number of thumbnails on disk, bytes they use)"""
        files = size = 0
        for entry in self._files():
            try:
                size += entry.stat().st_size
                files += 1
            except OSError:
                pass  # deleted meanwhile
        return files, size

    def clear(self):
        """Delete every thumbnail; they are made again when next shown."""
        self._delete(self._files())
        self._pixmaps.clear()
        self._failed.clear()

    def move_to(self, folder, step):
        """Move the thumbnails to another folder and use it from now on. Calls step(done, total) as it goes; if that
        returns False, or a copy fails, everything stays where it was. Returns whether they were moved."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        files, copied = self._files(), []
        try:
            for i, entry in enumerate(files):
                if not step(i, len(files)):
                    break
                target = folder / entry.name
                if os.path.exists(entry.path) and not target.exists():
                    copied.append(target)
                    shutil.copyfile(entry.path, target)
            else:
                old, self.cache_dir = self._files(), folder
                self._failed.clear()
                self._delete(old)
                return True
        except OSError:
            self._delete(copied)
            raise
        self._delete(copied)
        return False

    @staticmethod
    def _delete(files):
        for file in files:
            try:
                os.unlink(file)
            except OSError:
                pass

    def failed(self, row):
        return self._version(row) in self._failed

    def retry_unreachable(self, folder):
        """Try the files in folder that couldn't be opened again when they are next shown. Returns whether there are any."""
        again = {v for v in self._unreachable if v[0].startswith(os.path.join(folder, ""))}
        self._unreachable -= again
        self._failed -= again
        return bool(again)

    def pending_count(self):
        return len(self._pending)

    def invalidate(self, row):
        self._pixmaps.pop(self._version(row), None)
        self._failed.discard(self._version(row))
        self._cache_path(row).unlink(missing_ok=True)

    def _on_done(self, path, ok, info):
        self._pending.discard(path)
        if ok:
            version, cached = self._out_paths.pop(path)
            pm = self._load(cached)
            if not pm.isNull():  # else cleared or moved in the meantime, and made again when next shown
                self._remember(version, pm)
            if cached.parent != self.cache_dir:
                self._delete([cached])  # finished just after the thumbnails moved
            self.ready.emit(path, info)
        else:
            version, _cached = self._out_paths.pop(path)
            self._failed.add(version)
            if not info:
                self._unreachable.add(version)
            self.ready.emit(path, None)
