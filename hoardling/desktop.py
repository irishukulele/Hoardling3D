"""Everything that differs between macOS, Windows and Linux, in one place.

The rest of the app asks this module instead of checking the platform itself:

* FILE_MANAGER: what the system file browser is called, for "Show in …" labels.
* reveal(path): show a file selected in that file browser.
* find_slicers(), app_name(path), app_chooser(): for choosing which app opens files.
* open_with(app, path): open a file in that app.
* mount_roots(): folders where drives and network shares appear, to watch for changes.
* drives_signature(): a cheap value that changes when a drive letter comes or goes (Windows).
* set_app_identity(): before the window opens, so the taskbar shows Hoardling3D's own icon (Windows).
* KeepAwake: keeps the computer from going to sleep while there is work to do.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

FILE_MANAGER = "Finder" if IS_MAC else "Explorer" if IS_WINDOWS else "File Manager"
APP_USER_MODEL_ID = "Hoardling.Hoardling3D"


def _outside_env():
    """The environment for other programs on Linux: the installed app has its own libraries on the search path, which
    they can't use."""
    env = dict(os.environ)
    if IS_LINUX and getattr(sys, "frozen", False):
        before = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if before:
            env["LD_LIBRARY_PATH"] = before
    return env


class KeepAwake:
    """Keeps the computer from going to sleep by itself; the screen may still turn off. It ends with the app, even if that
    crashes. Closing the lid of a laptop still puts it to sleep."""

    def __init__(self):
        self.on = False
        self._helper, self._untried = None, []
        self._accepted = False  # by Windows

    def set(self, on):
        """Cheap if nothing changes, so it can be called all the time. Use one thread."""
        if on != self.on:
            self.on = on
            if IS_WINDOWS:
                import ctypes

                continuous, system_required = 0x80000000, 0x00000001
                state = ctypes.c_uint(continuous | (system_required if on else 0))
                self._accepted = ctypes.windll.kernel32.SetThreadExecutionState(state) != 0
                return
            self._end_helper()
            self._untried = self._helpers() if on else []
        # A helper that isn't installed, or doesn't work with this desktop, ends at once: try the next one.
        while self.on and self._untried and not self.working():
            try:
                # On Linux it runs for as long as its input is open, which is as long as this app runs.
                self._helper = subprocess.Popen(
                    self._untried.pop(0), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=_outside_env(),
                )
            except OSError:
                pass

    def working(self):
        return self.on and self._accepted if IS_WINDOWS else self._helper is not None and self._helper.poll() is None

    @staticmethod
    def _helpers():
        if IS_MAC:
            return [["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())]]
        why = "Importing 3D models"
        helpers = [
            ["systemd-inhibit", "--what=sleep", "--mode=block", "--who=Hoardling3D", f"--why={why}", "cat"],
            ["gnome-session-inhibit", "--app-id", "Hoardling3D", "--reason", why, "--inhibit", "suspend", "cat"],
        ]
        return helpers[::-1] if "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper() else helpers

    def _end_helper(self):
        helper, self._helper = self._helper, None
        if helper:
            helper.stdin.close()
            helper.terminate()
            try:
                helper.wait(2)
            except subprocess.TimeoutExpired:
                helper.kill()


def reveal(path):
    """Open the file browser with `path` selected (on Linux, open the folder it is in)."""
    if IS_MAC:
        subprocess.run(["open", "-R", path])
    elif IS_WINDOWS:
        # Explorer wants /select and the path as one argument, and always exits with 1.
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


# What marks an installed app as a slicer, in its name.
_SLICERS = re.compile(r"slicer|bambu.?studio|\bcura\b|creality.?print|lychee|chitubox|simplify3d|ideamaker", re.IGNORECASE)


def _is_slicer(name):
    return bool(_SLICERS.search(name))


def find_slicers():
    """Paths of the slicers installed in the usual places, sorted by name."""
    found = []
    if IS_MAC:
        for root in (Path("/Applications"), Path.home() / "Applications"):
            found += [p for pattern in ("*.app", "*/*.app") for p in root.glob(pattern) if _is_slicer(p.stem)]
    elif IS_WINDOWS:
        for root in {os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")} - {None}:
            for folder in Path(root).glob("*"):
                if _is_slicer(folder.name) or folder.name == "Prusa3D":
                    found += [p for pattern in ("*.exe", "*/*.exe") for p in folder.glob(pattern) if _is_slicer(p.stem)
                              and not any(w in p.stem.lower() for w in ("console", "unins", "viewer", "crash", "update"))]
    else:
        names = ("prusa-slicer", "PrusaSlicer", "orca-slicer", "OrcaSlicer", "bambu-studio", "superslicer", "cura")
        found = [Path(p) for p in map(shutil.which, names) if p]
    return sorted(dict.fromkeys(str(p) for p in found), key=lambda p: app_name(p).lower())


def app_name(path):
    return Path(path).stem if Path(path).suffix.lower() in (".app", ".exe") else Path(path).name


def app_chooser():
    """(folder to start in, file filter) for a file dialog that picks an app."""
    if IS_MAC:
        return "/Applications", "Apps (*.app)"
    if IS_WINDOWS:
        return os.environ.get("ProgramFiles", ""), "Apps (*.exe)"
    return "/usr/bin", ""


def open_with(app, path):
    """Open `path` in `app`; returns whether it could be started."""
    if not os.path.exists(app):
        return False
    try:
        if IS_MAC and app.lower().endswith(".app"):
            return subprocess.run(["open", "-a", app, path], capture_output=True).returncode == 0
        subprocess.Popen([app, os.path.normpath(path)], start_new_session=not IS_WINDOWS, env=_outside_env())
        return True
    except OSError:
        return False


def mount_roots():
    """Folders where removable drives and network shares appear when they connect."""
    if IS_MAC:
        return ["/Volumes"]
    if IS_LINUX:
        user = os.environ.get("USER", "")
        return ["/media", f"/media/{user}", f"/run/media/{user}", "/mnt"]
    return []  # Windows has drive letters instead; see drives_signature()


def drives_signature():
    """On Windows, a bitmask of the drive letters in use, which changes the moment a drive is plugged
    in or removed. Cheap enough to poll every couple of seconds. None elsewhere."""
    if not IS_WINDOWS:
        return None
    import ctypes

    return ctypes.windll.kernel32.GetLogicalDrives()


def set_app_identity():
    """On Windows, give the process its own app ID, so the taskbar shows the Hoardling icon and groups
    its windows, instead of treating it as Python. Call before the first window opens."""
    if IS_WINDOWS:
        import ctypes

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except (AttributeError, OSError):
            pass
