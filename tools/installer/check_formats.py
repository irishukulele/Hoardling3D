"""Opens one file of each kind, to see that the packaged app has all the parts for it. Run by build.py."""

import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh

assert getattr(sys, "frozen", False), "this is for the packaged app"
import hoardling.gcode as gcode  # noqa: E402
from hoardling.loader import load_mesh  # noqa: E402

assert "_internal" in gcode.__file__ or "Frameworks" in gcode.__file__ or "Resources" in gcode.__file__, gcode.__file__

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    box = trimesh.creation.box((10, 20, 30))
    for kind in ("stl", "obj", "3mf", "ply", "off", "glb"):
        box.export(folder / f"box.{kind}")

    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    writer = STEPControl_Writer()
    writer.Transfer(BRepPrimAPI_MakeBox(10.0, 20.0, 30.0).Shape(), STEPControl_AsIs)
    writer.Write(str(folder / "box.step"))

    for file in sorted(folder.glob("box.*")):
        verts, faces = load_mesh(file)
        assert np.allclose(np.sort(np.ptp(verts, axis=0)), (10, 20, 30), atol=0.01) and len(faces) >= 12, file
        print(f"{file.suffix}: ok")

assert not gcode.bgcode_available(), "libbgcode shouldn't be in the downloads"
try:
    gcode._pybgcode()
    raise AssertionError("libbgcode shouldn't be in the downloads")
except gcode.GcodeError:
    print(".bgcode: left out, as it should be")

import pypdfium2  # noqa: E402

pypdfium2.PdfDocument.new().close()
print(".pdf: ok")

import pyvista  # noqa: E402
import pyvistaqt  # noqa: E402, F401

if sys.platform == "darwin":  # the other test computers have no graphics card to draw with
    plotter = pyvista.Plotter(off_screen=True, window_size=(200, 200))
    plotter.add_mesh(pyvista.Sphere(), color="#dea840")
    assert np.ptp(plotter.screenshot(None, return_img=True)) > 50
    print("3D drawing: ok")
print("ALL FORMATS OK")
