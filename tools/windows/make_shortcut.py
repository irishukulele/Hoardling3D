"""Create Windows shortcuts for Hoardling3D, with the Hoardling icon.

The Windows counterpart of tools/mac/make_app.py. The shortcut runs the code in this repository with
the packages in .venv (no console window), so code changes show up the next time it is opened.

Usage, from the project folder:
    .venv\\Scripts\\python tools\\windows\\make_shortcut.py              Start menu shortcut
    .venv\\Scripts\\python tools\\windows\\make_shortcut.py --desktop    ...and one on the desktop
    .venv\\Scripts\\python tools\\windows\\make_shortcut.py --dest DIR   only in DIR (used by the tests)

Re-run it after moving the project folder or recreating .venv.
It also writes hoardling/resources/icon.ico, which can be run on any platform with --icon-only.
"""

import os
import struct
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # render the icon without opening a window

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402

APP_NAME = "Hoardling3D"
REPO = Path(__file__).resolve().parents[2]
ICON_SOURCE = REPO / "assets" / "logo-mark-1024.png"
# Windows icons fill their square more than Mac ones: trim the source's margin, keeping the tail.
ICO_CROP = QRect(51, 51, 922, 922)
ICON_ICO = REPO / "hoardling" / "resources" / "icon.ico"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)  # what Explorer, the taskbar and Start ask for


def _png(size):
    source = QImage(str(ICON_SOURCE))
    if source.isNull():
        sys.exit(f"Could not read {ICON_SOURCE}")
    img = source.copy(ICO_CROP).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buffer, "PNG")
    return bytes(data)


def write_ico(path=ICON_ICO):
    """A .ico holding the logo at every size Windows uses, each stored as PNG (supported since Vista)."""
    images = [(size, _png(size)) for size in ICO_SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    directory, blobs = b"", b""
    for size, png in images:
        edge = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        directory += struct.pack("<BBBBHHII", edge, edge, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    Path(path).write_bytes(header + directory + blobs)
    return Path(path)


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def make_shortcut(folder, icon):
    """Write Hoardling3D.lnk into `folder` using Windows Script Host, through PowerShell."""
    pythonw = REPO / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        sys.exit("No .venv found. Run setup.bat first.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    link = folder / f"{APP_NAME}.lnk"
    script = "; ".join(
        [
            f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(link)})",
            f"$s.TargetPath = {_ps_quote(pythonw)}",
            "$s.Arguments = '-m hoardling'",
            f"$s.WorkingDirectory = {_ps_quote(REPO)}",
            f"$s.IconLocation = {_ps_quote(str(icon) + ',0')}",
            "$s.Description = 'Organize, browse, find and view your 3D printing files'",
            "$s.Save()",
        ]
    )
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True)
    return link


def main():
    args = sys.argv[1:]
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841 (needed to render)
    icon = write_ico()
    print(f"Wrote {icon}")
    if "--icon-only" in args:
        return
    if sys.platform != "win32":
        sys.exit("Shortcuts can only be made on Windows. On a Mac, use tools/mac/make_app.py.")
    if "--dest" in args:
        targets = [Path(args[args.index("--dest") + 1])]
    else:
        targets = [Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"]
        if "--desktop" in args:
            targets.append(Path(os.environ["USERPROFILE"]) / "Desktop")
    for folder in targets:
        print(f"Created {make_shortcut(folder, icon)}")


if __name__ == "__main__":
    main()
