"""Interactive 3D viewer panel (VTK via pyvista)."""

import os
import sys

os.environ.setdefault("QT_API", "pyside6")

import numpy as np
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStackedLayout, QVBoxLayout, QWidget

from hoardling.loader import load_mesh

MODEL_COLOR = "#dea840"


def _check_graphics():
    """On Windows without a graphics driver, such as over some remote connections, VTK would crash the whole app."""
    if sys.platform == "win32":
        import vtkmodules.vtkRenderingOpenGL2  # noqa: F401
        from vtkmodules.vtkRenderingCore import vtkRenderWindow

        window = vtkRenderWindow()  # a kind that draws to memory instead, if this computer can't draw to a window
        if not (window.IsA("vtkWin32OpenGLRenderWindow") and window.SupportsOpenGL()):
            raise RuntimeError("it needs a graphics driver with OpenGL 3.2, which this computer doesn't have right now.")


class _Signals(QObject):
    loaded = Signal(int, object, object)  # request id, verts or None, faces or error message


class _LoadJob(QRunnable):
    def __init__(self, request_id, path, signals):
        super().__init__()
        self.request_id, self.path, self.signals = request_id, path, signals

    def run(self):
        try:
            verts, faces = load_mesh(self.path)
            self.signals.loaded.emit(self.request_id, verts, faces)
        except Exception as e:
            self.signals.loaded.emit(self.request_id, None, str(e))


class ModelViewer(QWidget):
    meshLoaded = Signal(str, object, object)  # path, verts, faces

    def __init__(self, parent=None):
        super().__init__(parent)
        self._request = 0
        self._path = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals()
        self._signals.loaded.connect(self._on_loaded)

        self.message = QLabel("Select a model to view it in 3D", alignment=Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #9a9aa2; font-size: 14px; background: #1e1f24;")

        self.plotter = None
        try:
            _check_graphics()
            from pyvistaqt import QtInteractor

            self.plotter = QtInteractor(self)
            self.plotter.set_background("#1e1f24", top="#3a3c45")
            self.plotter.add_axes()
        except Exception as e:
            self.message.setText(f"3D viewer unavailable:\n{e}")

        self.stack = QStackedLayout()
        self.stack.addWidget(self.message)
        if self.plotter is not None:
            self.stack.addWidget(self.plotter.interactor)

        buttons = QHBoxLayout()
        for label, slot in [
            ("Iso", self._iso), ("Front", self._front), ("Top", self._top), ("Side", self._side)
        ]:
            b = QPushButton(label)
            view = "at an angle" if label == "Iso" else f"from the {label.lower()}"
            b.setToolTip(f"Look at the model {view}\nDrag to rotate, scroll to zoom, Shift-drag to move it")
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.stack, 1)
        layout.addLayout(buttons)

    def show_model(self, path):
        if self.plotter is None or path == self._path:
            return
        self._path = path
        self._request += 1
        self.message.setText("Loading…")
        self.stack.setCurrentWidget(self.message)
        self._pool.start(_LoadJob(self._request, path, self._signals))

    def clear(self):
        self._path = None
        self._request += 1
        self.message.setText("Select a model to view it in 3D")
        self.stack.setCurrentWidget(self.message)

    def _on_loaded(self, request_id, verts, faces):
        if request_id != self._request:
            return  # the user has already picked another model
        if verts is None:
            self.message.setText(f"Couldn't open this model\n\n{faces}")
            return
        import pyvista as pv

        cells = np.hstack([np.full((len(faces), 1), 3, dtype=np.int64), faces]).ravel()
        mesh = pv.PolyData(verts, cells)
        self.plotter.clear_actors()
        self.plotter.add_mesh(mesh, color=MODEL_COLOR, specular=0.35, specular_power=20, smooth_shading=False)
        self.stack.setCurrentWidget(self.plotter.interactor)
        self._iso()
        self.meshLoaded.emit(self._path, verts, faces)

    def _iso(self):
        if self.plotter:
            self.plotter.view_isometric()

    def _front(self):
        if self.plotter:
            self.plotter.view_xz()

    def _top(self):
        if self.plotter:
            self.plotter.view_xy()

    def _side(self):
        if self.plotter:
            self.plotter.view_yz()

    def shutdown(self):
        self._pool.clear()
        if self.plotter is not None:
            self.plotter.close()
