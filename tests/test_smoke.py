"""Smoke test: one pass over Hoardling3D's main features in an offscreen window.

Run from the project folder:

    .venv/bin/python tests/test_smoke.py

It builds a throwaway library of generated models in a temporary folder, keeps its settings in that
folder and its data in Qt's separate test location (so your real library, tags and preferences are
never touched, on any platform), and prints ALL OK when every check passes. A failed check stops with an AssertionError naming it. The 3D viewer is replaced
by a stand-in, because an offscreen window has no OpenGL.

Covered: view modes and list sorting, full-screen preview, menus and hover text, the Support menu and
bug report window, the sidebar logo, searching
names and READMEs, tags, and a library folder on a "drive" that is unplugged and plugged back in.
"""

import os
import shutil
import sys
import tempfile
from urllib.parse import unquote_plus
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import trimesh  # noqa: E402
from PySide6.QtCore import QEventLoop, QMimeData, QSettings, QStandardPaths, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

import hoardling.app as app_module  # noqa: E402
from hoardling.app import Qt  # noqa: E402

TEST_APP = "Hoardling3D-smoketest"
TEST_ORG = "Hoardling-smoketest"


class FakeViewer(QWidget):
    meshLoaded = Signal(str, object, object)
    shown = []

    def show_model(self, path):
        self.shown.append(path)

    def clear(self):
        pass

    def shutdown(self):
        pass


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def settle(cond, ms=10_000):
    for _ in range(ms // 100):
        wait(100)
        if cond():
            return True
    return False


def make_library(drive):
    shapes = {
        "Wyvern - 1/files/wyvern_body.stl": trimesh.creation.icosphere(radius=20),
        "Wyvern - 1/files/wyvern_wings.stl": trimesh.creation.box((60, 40, 3)),
        "Gears/sun_gear.stl": trimesh.creation.cylinder(radius=15, height=6),
        "Gears/ring_gear.stl": trimesh.creation.torus(25, 4),
    }
    for rel, mesh in shapes.items():
        (drive / rel).parent.mkdir(parents=True, exist_ok=True)
        mesh.export(drive / rel)
    (drive / "Wyvern - 1" / "README.txt").write_text("By MakerMorgan. Includes the body and wings. Silk PLA.")
    # A binary STL whose header names the model, as many exporters write it; and one with exporter junk.
    for rel, header in [("Clips/car_clip_v4_14_hose_barb_coupler.stl", b"14_Hose_Barb_Coupler"),
                        ("Clips/plain_clip.stl", b"Exported from Blender-4.1")]:
        (drive / rel).parent.mkdir(parents=True, exist_ok=True)
        data = trimesh.creation.box((10, 10, 30)).export(file_type="stl")
        (drive / rel).write_bytes(header.ljust(80, b" ") + data[80:])


def run(root):
    volumes = root / "Volumes"  # stands in for /Volumes
    drive = volumes / "PrintDrive"
    parked = root / "parked"  # where the "drive" goes while unplugged
    make_library(drive)

    w = app_module.MainWindow()
    w.resize(1300, 800)
    w.show()

    def names():
        return sorted(r["name"] for r in w.models.rows)

    def select(name):
        i = next(i for i, r in enumerate(w.models.rows) if r["name"] == name)
        w._items_view().setCurrentIndex(w.models.index(i, 0))
        wait(100)

    w.add_folder(str(drive) + os.sep)  # as drag and drop hands it over: stored without the separator
    assert w.library.folders() == [str(drive)], w.library.folders()
    assert settle(
        lambda: len(w.models.rows) == 6
        and not w.scan_thread.isRunning()
        and not w.indexer.isRunning()
        and w.thumbs.pending_count() == 0
    ), "library did not finish scanning and indexing"
    wait(300)
    assert names() == ["car_clip_v4_14_hose_barb_coupler", "plain_clip", "ring_gear", "sun_gear", "wyvern_body", "wyvern_wings"], names()

    # Names from inside files: shown, sorted and searched by; the file name stays in the details.
    shown = lambda: [w.models.data(w.models.index(i, 0)) for i in range(len(w.models.rows))]  # noqa: E731
    assert settle(lambda: shown()[0] == "14_Hose_Barb_Coupler"), shown()  # once the indexer's refresh lands
    assert shown() == ["14_Hose_Barb_Coupler", "plain_clip", "ring_gear", "sun_gear", "wyvern_body", "wyvern_wings"], shown()
    select("car_clip_v4_14_hose_barb_coupler")
    assert w.details.name.text() == "14_Hose_Barb_Coupler"
    assert w.details.file.text() == "car_clip_v4_14_hose_barb_coupler.stl"
    assert "14_Hose_Barb_Coupler\ncar_clip_v4_14_hose_barb_coupler.stl" in w.models.data(
        w.models.index(0, 0), Qt.ItemDataRole.ToolTipRole)
    w.search.setText("barb coupler")
    wait(400)
    assert names() == ["car_clip_v4_14_hose_barb_coupler"], names()
    w.search.setText("")
    wait(400)
    w.titles_action.trigger()  # View > Use Names from Inside Files, off
    assert shown()[0] == "car_clip_v4_14_hose_barb_coupler", shown()
    assert w.details.name.text() == "car_clip_v4_14_hose_barb_coupler"
    w.titles_action.trigger()
    assert shown()[0] == "14_Hose_Barb_Coupler"
    print("names from inside files: ok")

    # Views keep the selection; list header sort keeps it too; the Sort menu clears the header sort.
    select("sun_gear")
    for mode in ["small", "medium", "large", "list"]:
        w.view_actions[mode].trigger()
        wait(100)
        assert w.details.row["name"] == "sun_gear", f"selection lost switching to {mode}"
        assert w.center.currentWidget() is (w.list if mode == "list" else w.grid)
    w.list.sortByColumn(app_module.SIZE, Qt.SortOrder.DescendingOrder)
    sizes = [r["size"] for r in w.models.rows]
    assert sizes == sorted(sizes, reverse=True) and w.details.row["name"] == "sun_gear"
    w.sort.setCurrentText("Largest")
    w.sort.setCurrentText("Name")
    assert w.list.header().sortIndicatorSection() == -1
    print("views and sorting: ok")

    # Full-screen preview, with arrow-key stepping.
    w.preview_action.trigger()
    wait(100)
    assert w._previewing and not w.sidebar.isVisible()
    before = w.details.row["name"]
    w._step(1)
    assert w.details.row["name"] != before
    w.set_preview(False)
    wait(100)
    assert w.sidebar.isVisible() and not w.preview_action.isChecked()
    print("preview: ok")

    # Menu bar and hover text.
    assert [a.text() for a in w.menuBar().actions()] == ["&File", "&Edit", "&View", "&Support", "&Help"]
    print("menus: ok")

    # Support menu: report window, source code, separator, coffee. Links open in the browser.
    feedback = app_module.feedback
    opened = []
    feedback.QDesktopServices.openUrl = lambda url: opened.append(unquote_plus(url.toString()))
    support = w.menuBar().actions()[3].menu().actions()
    assert [a.text() for a in support] == [
        "&Report a Bug or Request a Feature…", "Get the &Source Code on GitHub", "", feedback.COFFEE_TEXT
    ], [a.text() for a in support]
    assert support[2].isSeparator()
    w.coffee_button.click()
    support[3].trigger()
    support[1].trigger()
    assert opened == [feedback.COFFEE_URL, feedback.COFFEE_URL, feedback.REPO_URL], opened

    dialog = feedback.FeedbackDialog(w)
    assert not dialog.submit.isEnabled(), "a report needs a title"
    dialog.kind.setCurrentText("Feature request")
    dialog.title.setText("Sort by print time")
    dialog.description.setPlainText("Show estimated print time & sort by it.")
    shot = QImage(320, 200, QImage.Format.Format_RGB32)
    shot.fill(Qt.GlobalColor.red)
    mime = QMimeData()
    mime.setImageData(shot)
    dialog.description.insertFromMimeData(mime)  # pasting a picture into the description attaches it
    assert dialog.screenshot is not None and dialog.remove_button.isEnabled()
    assert dialog.description.toPlainText() == "Show estimated print time & sort by it."
    opened.clear()
    dialog.send()
    url = opened[0]
    assert url.startswith(feedback.NEW_ISSUE_URL + "?"), url
    for part in ["title=[Feature] Sort by print time", "labels=enhancement", "print time & sort", "Screenshot", "Hoardling3D "]:
        assert part in url, (part, url)
    assert QApplication.clipboard().image().size() == shot.size(), "screenshot not put on the clipboard"
    dialog.set_screenshot(None)
    dialog.include_system.setChecked(False)
    dialog.kind.setCurrentText("Bug report")
    url = unquote_plus(dialog.url())
    assert "labels=bug" in url and "Screenshot" not in url and "Python" not in url, url
    print("support menu and reports: ok")
    plain = next(i for i, r in enumerate(w.models.rows) if r["name"] == "plain_clip")  # no title inside
    tip = lambda: w.models.data(w.models.index(plain, 0), Qt.ItemDataRole.ToolTipRole)  # noqa: E731
    assert "\n" not in tip()
    w.full_path_action.trigger()
    assert str(drive) in tip()
    w.full_path_action.trigger()
    w._show_shortcuts()
    w._show_about()
    print("hover: ok")

    # Sidebar logo: − folds it to a slim row, + brings it back, and the choice is remembered.
    logo = w.logo
    assert logo.large.isVisible() and not logo.small.isVisible() and logo.button.text() == "−"
    logo.button.click()
    assert logo.minimized and not logo.large.isVisible() and logo.small.isVisible() and logo.button.text() == "+"
    assert QSettings().value("logo_minimized", type=bool) is True
    assert app_module.SidebarLogo().minimized, "minimized logo not remembered"
    logo.button.click()
    assert not logo.minimized and logo.large.isVisible()
    print("sidebar logo: ok")

    # Search: README words, and a shared README not pulling in siblings named for another part.
    for query, want in [
        ("makermorgan", ["wyvern_body", "wyvern_wings"]),
        ("wings", ["wyvern_wings"]),
        ("gear", ["ring_gear", "sun_gear"]),
    ]:
        w.search.setText(query)
        wait(400)
        assert names() == want, (query, names())
    w.search.setText("")
    wait(400)
    select("wyvern_wings")
    assert "README.txt" in w.details.docs.text()
    print("search and documents: ok")

    # Tags: add, add several, ignore repeats, remove, click to search, suggestions.
    tags = w.details.tags
    assert tags.empty.isVisible() and not tags.add_button.isEnabled()
    tags.input.setText("button plug")
    tags.add_button.click()
    tags.input.setText("PETG, gift, petg")
    tags.input.returnPressed.emit()
    stored = lambda: w.library.get(w.details.row["path"])["tags"]  # noqa: E731
    assert stored() == "button plug, PETG, gift", stored()
    chip = tags.flow.itemAt(2).widget()
    chip.removed.emit(chip.tag)
    assert stored() == "button plug, PETG", stored()
    assert "PETG" in tags.completions.stringList()
    tags.flow.itemAt(1).widget().clicked.emit("PETG")
    wait(400)
    assert w.search.text() == "PETG" and names() == ["wyvern_wings"], names()
    w.search.setText("")
    wait(400)
    print("tags: ok")

    # Unplug the drive: nothing deleted, models greyed out. Plug it back in: rescanned, tags kept.
    shutil.move(str(drive), str(parked))
    assert settle(lambda: str(drive) in w.unavailable), "unplugged drive not noticed"
    assert len(w.models.rows) == 6, "models from an unplugged drive were removed"
    assert w.models.data(w.models.index(0, 0), Qt.ItemDataRole.ForegroundRole) == app_module.UNAVAILABLE_GREY
    shutil.move(str(parked), str(drive))
    assert settle(lambda: str(drive) not in w.unavailable), "drive coming back not noticed"
    assert settle(lambda: not w.scan_thread.isRunning())
    assert w.library.get(str(drive / "Wyvern - 1/files/wyvern_wings.stl"))["tags"] == "button plug, PETG"
    print("drives: ok")

    w.close()


def isolate(settings_dir):
    """Keep the test's settings and data away from the real app's, on every platform."""
    QStandardPaths.setTestModeEnabled(True)  # library database and thumbnail cache go to a test location
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)  # settings in a file, not the registry or a plist
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(settings_dir))


def remove_test_data():
    for location in (QStandardPaths.StandardLocation.AppDataLocation, QStandardPaths.StandardLocation.CacheLocation):
        place = Path(QStandardPaths.writableLocation(location))
        # The test's own organization folder (".../Hoardling-smoketest/<app>"), and nothing else.
        org = next((p for p in [place, *place.parents] if p.name == TEST_ORG), None)
        if org is not None:
            shutil.rmtree(org, ignore_errors=True)


def main():
    app_module.ModelViewer = FakeViewer
    app_module.AVAILABILITY_CHECK_MS = 600_000  # only the drive watcher may notice, so it gets tested
    QMessageBox.exec = lambda self: 0  # the Help dialogs would otherwise wait for a click
    with tempfile.TemporaryDirectory(prefix="hoardling-smoke-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp).resolve()
        isolate(root / "settings")
        app = QApplication(sys.argv)
        app.setApplicationName(TEST_APP)
        app.setOrganizationName(TEST_ORG)
        app_module.desktop.mount_roots = lambda: [str(root / "Volumes")]
        try:
            run(root)
        finally:
            remove_test_data()
    print("ALL OK")


if __name__ == "__main__":
    main()
