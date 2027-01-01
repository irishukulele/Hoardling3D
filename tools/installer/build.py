"""Make the download for this kind of computer: a .dmg on a Mac, a setup .exe on Windows, an .AppImage on Linux.

    .venv/bin/python -m pip install -r tools/installer/requirements.txt
    .venv/bin/python tools/installer/build.py [--skip-test]

It packs the app with Python and every package it uses, except Prusa's libbgcode (see THIRD_PARTY.md), runs the smoke
test with the packed copies, and puts the result in dist/. It can only make the one for the computer it runs on; GitHub makes all
of them for each release (.github/workflows/installers.yml).

Needs: Inno Setup 6 on Windows; mksquashfs (squashfs-tools) on Linux.
"""

import hashlib
import importlib.metadata
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools" / "mac"))
from hoardling import __version__  # noqa: E402

HERE = Path(__file__).resolve().parent
BUILD, DIST = REPO / "build" / "installer", REPO / "dist"
# The small program at the start of every AppImage, which opens the rest. Pinned by its contents.
RUNTIME = "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
RUNTIME_SHA256 = "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"


def run(*command, **options):
    print("+", *command, flush=True)
    subprocess.run([str(c) for c in command], check=True, **options)


def collect_licenses(folder):
    """Hoardling3D's license, and those of everything packed with it."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for name in ("LICENSE.md", "THIRD_PARTY.md"):
        shutil.copy(REPO / name, folder / name)
    python = Path(sys.base_prefix)
    for place in (python / "LICENSE.txt", Path(os.__file__).parent / "LICENSE.txt"):
        if place.exists():
            shutil.copy(place, folder / "Python.txt")
            break
    for package in importlib.metadata.distributions():
        if package.metadata["Name"] == "pybgcode":  # left out: see hoardling.spec
            continue
        name = f"{package.metadata['Name']}-{package.version}"
        for file in package.files or []:
            if ".dist-info" in str(file) and any(w in file.name.upper() for w in ("LICENSE", "LICENCE", "COPYING", "NOTICE")):
                source = Path(package.locate_file(file))
                if source.is_file():
                    (folder / name).mkdir(exist_ok=True)
                    shutil.copy(source, folder / name / source.name)


def pack():
    environment = {**os.environ, "HOARDLING_LICENSES": str(BUILD / "licenses")}
    collect_licenses(BUILD / "licenses")
    if sys.platform == "darwin":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import make_app
        from PySide6.QtGui import QGuiApplication

        _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        make_app.make_icns(BUILD / "Hoardling3D.icns")
        environment["HOARDLING_ICNS"] = str(BUILD / "Hoardling3D.icns")
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", BUILD / "packed", "--workpath", BUILD / "work",
        HERE / "hoardling.spec", env=environment)
    if left := list((BUILD / "packed").rglob("*bgcode*")):
        sys.exit(f"libbgcode shouldn't be in the downloads: {left}")
    if sys.platform == "darwin":
        app = BUILD / "packed" / "Hoardling3D.app"
        return app, app / "Contents" / "MacOS"
    return (BUILD / "packed" / "Hoardling3D",) * 2


def test(programs):
    """Run the smoke test, and one that opens each kind of file, with the packed copies of everything."""
    with tempfile.TemporaryDirectory() as folder:  # away from the repository, so that its code isn't used instead
        for script in (REPO / "tests" / "test_smoke.py", HERE / "check_formats.py"):
            copy = Path(folder) / "copy" / script.name
            copy.parent.mkdir(exist_ok=True)
            shutil.copy(script, copy)
            run(programs / f"hoardling-check{'.exe' if sys.platform == 'win32' else ''}", copy, cwd=folder, timeout=600,
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})


def make_dmg(app):
    # Taking the test program out breaks the seal, so sign again. "-" is no one in particular: that needs a paid
    # Apple developer account, so a Mac warns about it the first time (see the README).
    run("codesign", "--force", "--deep", "--sign", "-", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    chip = "Apple-Silicon" if platform.machine() == "arm64" else "Intel"
    target = DIST / f"Hoardling3D-{__version__}-Mac-{chip}.dmg"
    with tempfile.TemporaryDirectory() as folder:
        run("ditto", app, Path(folder) / app.name)
        os.symlink("/Applications", Path(folder) / "Applications")
        run("hdiutil", "create", "-volname", "Hoardling3D", "-srcfolder", folder, "-ov", "-format", "ULFO", target)
    return target


def make_setup(folder):
    places = [shutil.which("iscc")] + [
        Path(os.environ.get(v, "")) / "Inno Setup 6" / "ISCC.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")
    ]
    compiler = next((p for p in places if p and Path(p).exists()), None)
    if not compiler:
        sys.exit("Inno Setup 6 is needed: https://jrsoftware.org/isdl.php")
    run(compiler, f"/DVersion={__version__}", f"/DSource={folder}", f"/DOutput={DIST}", f"/DRepo={REPO}", HERE / "hoardling.iss")
    return DIST / f"Hoardling3D-{__version__}-Windows-Setup.exe"


def make_appimage(folder):
    if platform.machine() != "x86_64":
        sys.exit("Only for 64-bit Intel and AMD computers so far.")
    root = BUILD / "AppDir"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(folder, root / "app", symlinks=True)
    shutil.copy(REPO / "hoardling" / "resources" / "icon.png", root / "hoardling3d.png")
    (root / ".DirIcon").symlink_to("hoardling3d.png")
    (root / "hoardling3d.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Hoardling3D\nComment=Organize, browse, find and view 3D printing files\n"
        "Exec=Hoardling3D\nIcon=hoardling3d\nCategories=Graphics;3DGraphics;\nTerminal=false\n"
    )
    start = root / "AppRun"
    start.write_text('#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")/app/Hoardling3D" "$@"\n')
    start.chmod(0o755)
    with urllib.request.urlopen(RUNTIME) as page:
        runtime = page.read()
    if hashlib.sha256(runtime).hexdigest() != RUNTIME_SHA256:
        sys.exit("The AppImage runtime isn't the one expected.")
    packed = BUILD / "app.squashfs"
    packed.unlink(missing_ok=True)
    run("mksquashfs", root, packed, "-root-owned", "-noappend", "-comp", "zstd", "-quiet")
    target = DIST / f"Hoardling3D-{__version__}-Linux-x86_64.AppImage"
    with open(target, "wb") as f, open(packed, "rb") as contents:
        f.write(runtime)
        shutil.copyfileobj(contents, f)
    target.chmod(0o755)
    return target


def main():
    DIST.mkdir(exist_ok=True)
    packed, programs = pack()
    if "--skip-test" not in sys.argv:
        test(programs)
    for program in programs.glob("hoardling-check*"):
        program.unlink()
    make = {"darwin": make_dmg, "win32": make_setup}.get(sys.platform, make_appimage)
    target = make(packed)
    print(f"Made {target} ({target.stat().st_size / 1e6:,.0f} MB)")


if __name__ == "__main__":
    main()
