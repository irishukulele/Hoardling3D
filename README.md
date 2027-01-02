<p align="center"><img src="assets/logo-wordmark.png" alt="Hoardling3D" width="560"></p>

<p align="center"><a href="https://venmo.com/u/irishukulele"><img src="https://img.shields.io/badge/%E2%98%95%20Buy%20me%20a%20coffee-Venmo-008CFF?style=for-the-badge&logo=venmo&logoColor=white" alt="Buy me a coffee on Venmo"></a></p>

# Hoardling3D 🐉

*Every maker needs a Hoardling.*

A desktop app to organize, browse, find and view your 3D printing files.

![Hoardling3D showing a grid of models, with a dragon egg in the 3D viewer and its details](docs/images/main.png)

> **Hoardling3D is in beta.** It works, and it never changes your model files, but expect some rough edges. [What to try and how to report problems](#beta-testing)

## Features

- **Library folders**: add folders with the toolbar button or by dragging them onto the window. Subfolders are scanned too. Hoardling3D opens to its dragon until you choose a folder in the sidebar or search; **No folder selected**, at the top of the sidebar, takes you back there.
- **Thumbnail grid** of every model, rendered in the background and cached, in small, medium or large (⌘2, ⌘3, ⌘4), each labeled with its file type.
- **List view** (⌘1), like Finder's: name, dimensions, size, kind, date modified and tags. Click a column header to sort.
- **Full-screen preview**: click the dragon button or press Space. Use ← → to step through your models and Esc to leave.
- **Search everything** about a model: its name, tags and folder, the title, designer, description and part names stored inside the file (3MF, STL, OBJ, STEP, PLY, glTF), notes and PDFs bundled inside 3MF projects, and the READMEs, text, HTML and PDF files in its folder or the folders above it. Type `tag:PETG` or `tag:"two words"` for models with exactly that tag. Tick one or more file types to show only those, and sort by name, newest, largest or file type at the upper right of the models. The line above the models says which are being shown.
- **Names from inside the files**: many STL exporters write the model's own name into the file (e.g. `14_Hose_Barb_Coupler` in `car_clip_v4_14_hose_barb_coupler.stl`), and 3MF projects carry a title. When a file has one, it's the name shown and sorted by, unless several files share it, as the parts of a set often do; those show their file names. The file name stays in the details panel and the tooltip. Exporter stamps like "Exported from Blender" are ignored. Turn it off with **View → Use Internal Names**.
- **Interactive 3D viewer**: rotate, zoom and pan, with Iso, Front, Top and Side views.
- **Details**: dimensions (mm), triangle count and file size.
- **Tags and favorites** for your own organization. A model's tags show as chips in the details panel: type a tag and press Enter or **Add Tag** (commas add several at once), click × to remove one, or click a tag to search for it. Select several models (⌘-click, ⇧-click or ⌘A) to tag or favorite them all at once. Tags you've used before are suggested as you type.
- **Tag manager** (Edit → Manage Tags…, ⇧⌘T): rename, merge or delete a tag across the whole library, or show the models that have it. If a tagged file is moved or renamed, its tags are kept under **Missing Files**, usually with the place it is now, so you can put them back on it. If it isn't found, **Relink…** lets you choose the file, and offers to add its folder if that isn't in the library.
- **Menu bar** (File, Edit, View, Help) inside the window, with keyboard shortcuts for everything (Help → Keyboard Shortcuts, or F1). **View → Full Path on Hover** adds each file's full path to its tooltip, and **View → Model Details on Hover** its size, dimensions and tags, and the print time and filament of G-code.
- **Choose what to import**: when you add a folder, a window lists the types of file in it, with the printable ones on the right and the rest on the left. Drag types across or use the arrows, and import without waiting for it to finish looking. In the **Folders** tab, tick any folders to leave out, such as a computer backup. Files made for resin printers can be listed too, without a preview. To change it later, right-click the folder and pick **Choose file types…**.
- **Ignore folders** inside a library folder, such as a computer backup: right-click a model in it and pick **Ignore a folder it is in**, or right-click the library folder pick **Ignored folders…** and tick it. Tags are kept in case you change your mind. The insides of Mac apps are always skipped.
- **Light or dark**: **View → Appearance** follows the system, or keeps the window light or dark.
- **Activity**: while folders are scanned and files are read for search, a bar at the bottom shows how far it is. **Details…** (or **View → Activity…**) lists the files, anything that couldn't be read, and how long each folder took. The computer doesn't go to sleep by itself in the meantime, though closing a laptop's lid still puts it to sleep. Folders where a NAS or Windows keeps deleted files, such as `#recycle`, are skipped.
- **Support menu**: **Report a Bug or Request a Feature…** opens a short form (with room for a pasted or dragged-in screenshot) and then GitHub's New issue page with your report filled in; the screenshot is put on the clipboard so you can paste it into the page. Also a link to this project's source code, and **☕ Buy Me a Coffee** (also on the toolbar) if Hoardling3D saves you some time.
- **Settings** (Edit → Settings…, ⌘,): your library folders with their model counts, which app opens models and which opens G-code, and the thumbnails' size on disk and location, and a second location for backups.
- **Open in your slicer** (or the default app) and **Show in Finder** (Explorer on Windows).

- **Sliced files**: G-code shows the slicer's own preview picture, and its printer, print time, filament and layer height in the details panel and in search. The 3D viewer shows the printed lines; dimensions appear once you've opened the file there.

Supported formats: STL, 3MF, OBJ, STEP/STP, PLY, OFF, GLB/GLTF, G-code (`.gcode`) and Prusa's binary G-code (`.bgcode`, only when run from the source code, see [below](#binary-g-code)).

![The list view, showing only STL and G-code files, with a sliced vase and its print time and filament](docs/images/gcode.png)

## Beta testing

Thanks for trying Hoardling3D early! [Download it](#download), add a folder or two, and use it the way you normally would. These are the things I'd most like to hear about:

- **Installing**: did it work the first time? Which step was confusing?
- **Your files**: is anything missing, slow to open, or drawn wrong? Which slicer or program made it?
- **Big libraries and network drives**: how many files do you have, and how long did the first scan take?
- **Finding things**: did search find what you expected?
- **Tags**: do they survive you moving, renaming and unplugging things?

**To report a problem or suggest something**, use **Support → Report a Bug or Request a Feature…** in the app. It fills in a GitHub issue for you to look over and send, which needs a free GitHub account.

What to know first:

- Your computer will warn you the first time you open it: see [Download](#download).
- It has been tested with 200,000 made-up models, but not yet with a very large real library, or with backups copied to a real network drive.
- The dimensions of a G-code file appear only once you've opened it in the viewer.
- Your model files are only ever read. Your tags and favorites are [backed up automatically](#backup).

To update, download and install the new version over the old one. Your library, tags and settings are kept, because they're [stored elsewhere](#where-data-lives).

## Download

Get the file for your computer from the [latest release](https://github.com/irishukulele/Hoardling3D/releases/latest). Everything is included; you don't need Python.

| Computer | File | To install |
|---|---|---|
| Mac with Apple silicon (M1 or later) | `…-Mac-Apple-Silicon.dmg` | Open it and drag Hoardling3D to Applications |
| Windows 10 or 11 (64-bit) | `…-Windows-Setup.exe` | Run it. It installs for you only, without an administrator's password |
| Linux (64-bit Intel or AMD) | `…-Linux-x86_64.AppImage` | Allow it to run (`chmod +x`, or in the file's properties), then open it |

**The first time you open it, your computer will warn you** that it doesn't know who made it, because the app isn't signed with a paid developer certificate:

- **Mac**: click **Done**, then go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
- **Windows**: click **More info**, then **Run anyway**.

On Windows, **your browser may hold the download back first**. The file is then called something like `Unconfirmed 123456.crdownload` and can't be opened. Press **Ctrl+J** to see your downloads, then:

- **Chrome**: choose **Keep** next to the file. It may be in the **⋮** menu, or be called **Download suspicious file**.
- **Edge**: point at the file, click **⋯** and **Keep**, then **Show more** and **Keep anyway**.

`SHA256SUMS.txt` in the release has each file's checksum, if you want to check your download. On Linux, if nothing happens, start it from a terminal to see what's missing.

## Running it from the source code

This is for making changes, or if there's no download for your computer, such as a Mac with an Intel processor. You need 64-bit **Python 3.11, 3.12, 3.13 or 3.14** from [python.org](https://www.python.org/downloads/).

### Mac

```bash
./setup.sh      # once: creates .venv and installs the packages
./run.sh        # start Hoardling3D
```

`run.sh` starts the app through a development copy of the app bundle in `build/` (made automatically the first time), so the menu bar and Dock show Hoardling3D and its icon rather than Python. Output and errors appear in the terminal.

To get a proper app you can open from Finder, Spotlight or Launchpad, or keep in the Dock:

```bash
.venv/bin/python tools/mac/make_app.py      # puts Hoardling3D.app in ~/Applications
```

The app runs the code in this folder, so it picks up changes automatically. Run the command again only if you move the folder, recreate `.venv` or upgrade Python.

### Windows

Double-click **`setup.bat`** once. It creates `.venv`, installs the packages and adds **Hoardling3D** to the Start menu, with the dragon icon. Then open Hoardling3D from the Start menu, or double-click **`run.bat`**.

- `run.bat --console` starts it with a console window, to see error messages.
- `.venv\Scripts\python tools\windows\make_shortcut.py --desktop` also puts a shortcut on the desktop. Run it again if you move the folder or recreate `.venv`.

### Linux

`./setup.sh`, then `./run.sh`, as on a Mac. Qt needs the usual desktop libraries (on Ubuntu: `libegl1 libgl1 libxkbcommon0 libfontconfig1`).

### Binary G-code

`.bgcode` files are read with Prusa's [libbgcode](https://github.com/prusa3d/libbgcode). The downloads don't include it because of its license, so they list `.bgcode` files but can't show what's in them. To open them, [run Hoardling3D from the source code](#running-it-from-the-source-code): setup compiles libbgcode, which needs git and a C++ compiler: Xcode's command line tools on a Mac (`xcode-select --install`), Visual Studio Build Tools with "Desktop development with C++" on Windows, or `build-essential` on Ubuntu. If that doesn't work, setup carries on and only `.bgcode` files won't open. Run setup again once you have a compiler.

libbgcode has its own license (AGPL-3.0) and isn't covered by Hoardling3D's; see [THIRD_PARTY.md](THIRD_PARTY.md).

### Keyboard shortcuts

Shortcuts are written here with ⌘ for a Mac; on Windows and Linux use **Ctrl** instead. **Help → Keyboard Shortcuts** (F1) lists them all for your system.

## Search index

Indexing runs in the background after each scan, with progress in the status bar. The first time, everything but PDFs is searchable within seconds even for thousands of models; PDFs follow. After that only new or changed files are read again. Only the start of each model file is read, and long documents are capped (40 pages of a PDF, 1 MB of a text file).

A document describes every model in its folder and the folders below it, which matches how Thingiverse and Printables downloads are laid out. Documents directly in a library folder only describe the models next to them. A model's documents are listed in the details panel; click one to open it.

## Drives and network shares

Library folders can be on external drives or network shares. If one isn't connected (or shows up empty, as an unmounted share does), Hoardling leaves its models and tags alone: the folder is marked "not connected" in the sidebar and its models are greyed out. When the drive is plugged back in, Hoardling notices within a few seconds and rescans it (on a Mac it watches /Volumes; on Windows it watches the drive letters); network shares are checked every 15 seconds. Subfolders that can't be read during a scan keep their entries too, instead of being treated as deleted.

## Backup

Hoardling3D backs up your folders, tags and favorites, in small files next to the library:

- **A history**, in `backups/`: saved when the app opens and before each big change (changing tags in Manage Tags, tagging several models, relinking, removing a folder, restoring), and after every 25 small ones. The latest 3 of each day are kept, for the latest 3 days you used the app. If nothing has changed since the last one, no new one is made, so an older one isn't lost for nothing.
- **A second location**, if you want one: tick **Edit → Settings… → Storage → Also keep backups in a second location** and choose a folder, such as one on a network drive. The history is copied there too, into a folder for each computer. If it isn't connected, the copies are made when it is. On another computer, use **Look in Another Folder…** in the restore window to restore from it.
- **The latest change**: `library-backup.sqlite3` is always your library just before the last change, however small.

A tagged or favorite file that disappears from a connected folder keeps its tags in the library, in case it was only moved: see **Edit → Manage Tags… → Missing Files**.

**Edit → Restore Tags and Favorites from Backup…** lists them all, with when and why each was made, how many files have tags in it, and how many have changed since. Restoring puts those tags and favorites back and re-adds any folders you removed. You choose whether tags and favorites added since then are removed. The current library is backed up first, so you can undo a restore.

If the library file itself is ever damaged, Hoardling3D says so when it starts and offers the same list, to start a new library from a backup. The damaged file is kept, in a `damaged library …` folder next to it. Tags for models that aren't in the library at that moment (say, on a drive that isn't connected) are kept and applied when those models are next scanned.

## Tests

```bash
.venv/bin/python tests/test_smoke.py          # Mac, Linux
.venv\Scripts\python tests\test_smoke.py      # Windows
```

A quick pass over the main features in an offscreen window: view modes and sorting, full-screen preview, menus, search (including READMEs), tags, and a library folder on a drive that is unplugged and plugged back in. It uses a throwaway library in a temporary folder and keeps its settings separate, so your real library is never touched. It prints `ALL OK` when everything passes.

GitHub runs it on **Windows, macOS and Linux** on every push (`.github/workflows/tests.yml`), using `setup.bat` / `setup.sh` the way a person would, and checks that the Windows shortcut and the Mac app get built. Results are on the repository's **Actions** tab.

## Where data lives

Your model files are never modified. The app only reads them.

| | Mac | Windows |
|---|---|---|
| Library database (folders, tags, favorites, search index) and its backup | `~/Library/Application Support/Hoardling/Hoardling3D/` | `%APPDATA%\Hoardling\Hoardling3D\` |
| Thumbnail cache | `~/Library/Caches/Hoardling/Hoardling3D/` | `%LOCALAPPDATA%\Hoardling\Hoardling3D\cache\` |
| Settings (window size, view, columns, and the Settings window) | `~/Library/Preferences/com.hoardling.Hoardling3D.plist` | Registry: `HKEY_CURRENT_USER\Software\Hoardling\Hoardling3D` |

**Edit → Settings… → Storage** can keep the thumbnails somewhere else, in a folder called `Hoardling3D thumbnails`. If that place isn't connected when Hoardling3D starts, the usual folder is used until it is.

## Versions

Hoardling3D uses [semantic versioning](https://semver.org/): the version (shown in the status bar and
**Help → About**) goes up 0.1.0 → 0.1.1 for fixes and 0.1.0 → 0.2.0 for new features. Each version is
tagged and listed under [Releases](https://github.com/irishukulele/Hoardling3D/releases), and
[CHANGELOG.md](CHANGELOG.md) says what changed. New versions are made automatically from commit messages;
see [CONTRIBUTING.md](CONTRIBUTING.md#commit-messages).

## License

Hoardling3D is **source-available** under the [PolyForm Shield License 1.0.0](LICENSE.md). Copyright (c) 2026 Jim Callahan.

In plain words (the [license](LICENSE.md) is what counts):

- **You can** use Hoardling3D for anything, including in a business, for example to organize a print shop's model library.
- **You can** change the code, build your own copy, and share your changes, as long as the license and copyright notice go with them.
- **You can't** use it to compete with Hoardling3D: no selling it, rebranding it, or making a rival file organizer from it, free or paid.

The license covers Hoardling3D's own code, not the libraries it uses. In particular, **Prusa's libbgcode is not included in this license**: it is Prusa Research's, under the AGPL-3.0. The downloads don't include it; only setup from the source code installs it. See [THIRD_PARTY.md](THIRD_PARTY.md).

Want to contribute? See [CONTRIBUTING.md](CONTRIBUTING.md). Need different terms? Open an issue.

## Project layout

| Path | Purpose |
|---|---|
| `hoardling/app.py` | Main window, grid, list, sidebar, details panel, menus |
| `hoardling/library.py` | SQLite catalog, folder scanning, backup |
| `hoardling/indexer.py` | Reads embedded metadata and documents into the search index |
| `hoardling/loader.py` | Reads every format into a triangle mesh |
| `hoardling/gcode.py` | Reads G-code and binary G-code: settings, preview picture, printed lines |
| `hoardling/thumbnails.py` | Background thumbnail renderer and cache |
| `hoardling/viewer.py` | Interactive 3D viewer (VTK/pyvista) |
| `hoardling/desktop.py` | Everything that differs between Mac, Windows and Linux: file browser, drives, taskbar identity |
| `hoardling/settings.py` | The Settings window |
| `hoardling/backups.py` | The window for restoring a backup |
| `hoardling/tags.py` | The tag manager window |
| `hoardling/importing.py` | The window for choosing which types of file to take from a folder |
| `hoardling/activity.py` | The progress bar and the Activity window |
| `hoardling/feedback.py` | The Support menu: bug and feature report window, source code and coffee links |
| `hoardling/resources/` | App icon (`icon.png`; `icon.ico` for Windows), made by `tools/make_icons.py` |
| `hoardling/resources/dragon.png` | The dragon shown when there are no models: cut out of the logo, with a longer tail |
| `setup.sh`, `run.sh` | Mac and Linux: set up, start |
| `setup.bat`, `run.bat` | Windows: set up, start |
| `tools/mac/make_app.py` | Builds Hoardling3D.app |
| `tools/installer/` | Makes the Mac, Windows and Linux downloads (`build.py`) and tests them |
| `tools/windows/make_shortcut.py` | Makes the Start menu and desktop shortcuts, and `icon.ico` |
| `assets/logo-mark-1024.png` | The logo: the one source picture every icon is made from |
| `tools/make_icons.py` | Makes the app icon, `icon.ico` and the README wordmark from the logo. To change the logo, replace `assets/logo-mark-1024.png` and run it (and `./run.sh` rebuilds the Mac app's icon) |
| `tests/test_smoke.py` | Offscreen smoke test |
| `LICENSE.md`, `CONTRIBUTING.md` | The license (PolyForm Shield 1.0.0) and how to contribute |
| `requirements.txt`, `requirements-bgcode.txt` | The packages setup installs; the second is optional (libbgcode) |
| `THIRD_PARTY.md` | Licenses of the libraries Hoardling3D uses |
| `.github/workflows/tests.yml` | Runs the smoke test on Windows, macOS and Linux |
| `.github/workflows/installers.yml` | Makes the downloads for each release |
| `.github/workflows/retry.yml` | Starts jobs again, at most twice, when GitHub had no computer free for them |
| `.github/workflows/release.yml`, `pyproject.toml` | Versioning: works out each new version from commit messages, updates `CHANGELOG.md`, tags it and publishes a GitHub Release |
| `CHANGELOG.md` | What changed in each version |
| `.github/dependabot.yml` | Monthly pull requests for new versions of the pinned packages and actions |
