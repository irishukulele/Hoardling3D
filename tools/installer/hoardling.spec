# PyInstaller's recipe for packing Hoardling3D with Python and all its packages. Run it through build.py.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

REPO = Path(SPECPATH).parents[1]
sys.path.insert(0, str(REPO))
from hoardling import __version__  # noqa: E402

datas = [(str(REPO / "hoardling" / "resources"), "hoardling/resources"), (os.environ["HOARDLING_LICENSES"], "licenses")]
binaries = []
hidden = collect_submodules("hoardling") + ["PySide6.QtTest"]  # QtTest: for the smoke test
# Packages that load parts of themselves by name, or while running, which PyInstaller can't see.
for package in ("pypdfium2", "pypdfium2_raw", "pyvista", "pyvistaqt", "trimesh", "fast_simplification"):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
hidden += ["OCP.Bnd", "OCP.BRep", "OCP.BRepBndLib", "OCP.BRepMesh", "OCP.IFSelect", "OCP.STEPControl", "OCP.TopAbs", "OCP.TopExp",
           "OCP.TopLoc", "OCP.TopoDS", "OCP.BRepPrimAPI"]  # the last for check_formats.py
if sys.platform == "win32":
    icon = str(REPO / "hoardling" / "resources" / "icon.ico")
else:
    icon = os.environ.get("HOARDLING_ICNS") or None

analysis = {}
for script in ("start", "check"):
    analysis[script] = Analysis(
        [str(REPO / "tools" / "installer" / f"{script}.py")],
        pathex=[str(REPO)],
        datas=datas,
        binaries=binaries,
        hiddenimports=hidden,
        # pybgcode is Prusa's libbgcode. Its license, the AGPL, may not allow passing it on as part of this app.
        excludes=["pybgcode", "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
                  "PyQt5", "PyQt6", "PySide2", "IPython", "pytest"],
    )

if sys.platform == "linux":
    # Use the computer's own copies of these. Ours come from the old system this is made on, and stop newer graphics
    # drivers from loading ("Could not initialize GLX"). Every Linux desktop has them.
    for a in analysis.values():
        a.binaries = [b for b in a.binaries if Path(b[0]).name not in ("libstdc++.so.6", "libgcc_s.so.1")]


def program(script, name, console):
    a = analysis[script]
    return EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=name, console=console, icon=icon, upx=False)


app = analysis["start"]
folder = COLLECT(
    program("start", "Hoardling3D", False),
    program("check", "hoardling-check", True),
    app.binaries, app.datas, analysis["check"].binaries, analysis["check"].datas,
    name="Hoardling3D", upx=False,
)
if sys.platform == "darwin":
    BUNDLE(
        folder,
        name="Hoardling3D.app",
        icon=icon,
        bundle_identifier="com.hoardling.hoardling3d",
        version=__version__,
        info_plist={
            "CFBundleDisplayName": "Hoardling3D",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.utilities",
        },
    )
