"""Everything that differs between macOS, Windows and Linux, in one place.

The rest of the app asks this module instead of checking the platform itself:

* FILE_MANAGER: what the system file browser is called, for "Show in …" labels.
* reveal(path): show a file selected in that file browser.
* mount_roots(): folders where drives and network shares appear, to watch for changes.
* drives_signature(): a cheap value that changes when a drive letter comes or goes (Windows).
* set_app_identity(): before the window opens, so the taskbar shows Hoardling3D's own icon (Windows).
"""

import os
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


def reveal(path):
    """Open the file browser with `path` selected (on Linux, open the folder it is in)."""
    if IS_MAC:
        subprocess.run(["open", "-R", path])
    elif IS_WINDOWS:
        # Explorer wants /select and the path as one argument, and always exits with 1.
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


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
