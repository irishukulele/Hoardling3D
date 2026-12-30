<p align="center"><img src="assets/logo-wordmark.png" alt="Hoardling3D" width="560"></p>

# Hoardling3D 🐉

*Every maker needs a Hoardling.*

A desktop app to organize, browse, find and view your 3D printing files.

## Features

- **Library folders**: add folders with the toolbar button or by dragging them onto the window. Subfolders are scanned too.
- **Thumbnail grid** of every model, rendered in the background and cached, in small, medium or large (⌘2, ⌘3, ⌘4).
- **List view** (⌘1), like Finder's: name, dimensions, size, kind, date modified and tags. Click a column header to sort.
- **Full-screen preview**: click the dragon button or press Space. Use ← → to step through your models and Esc to leave.
- **Search everything** about a model: its name, tags and folder, the title, designer, description and part names stored inside the file (3MF, STL, OBJ, STEP, PLY, glTF), notes and PDFs bundled inside 3MF projects, and the READMEs, text, HTML and PDF files in its folder or the folders above it. Filter by file type and sort by name, newest or largest.
- **Interactive 3D viewer**: rotate, zoom and pan, with Iso, Front, Top and Side views.
- **Details**: dimensions (mm), triangle count and file size.
- **Tags and favorites** for your own organization. A model's tags show as chips in the details panel: type a tag and press Enter or **Add Tag** (commas add several at once), click × to remove one, or click a tag to search for it. Tags you've used before are suggested as you type.
- **Menu bar** (File, Edit, View, Help) inside the window, with keyboard shortcuts for everything (Help → Keyboard Shortcuts, or F1). **View → Show Full Path on Hover** adds each file's full path to its tooltip.
- **Open in your slicer** (or the default app) and **Show in Finder**.

Supported formats: STL, 3MF, OBJ, STEP/STP, PLY, OFF, GLB/GLTF.

## Setup

```bash
cd ~/dev/hoardling
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run

```bash
./run.sh
```

On a Mac, `run.sh` starts the app through a development copy of the app bundle in `build/` (made automatically the first time), so the menu bar and Dock show Hoardling3D and its icon rather than Python.

### As a Mac app

```bash
.venv/bin/python tools/make_app.py
```

This puts **Hoardling3D.app** in `~/Applications`, with the dragon icon. Open it from Finder, Spotlight or Launchpad, or drag it to the Dock. The app runs the code in this folder, so it picks up changes automatically. Run the command again only if you recreate `.venv` or upgrade Python.

## Search index

Indexing runs in the background after each scan, with progress in the status bar. The first time, everything but PDFs is searchable within seconds even for thousands of models; PDFs follow. After that only new or changed files are read again. Only the start of each model file is read, and long documents are capped (40 pages of a PDF, 1 MB of a text file).

A document describes every model in its folder and the folders below it, which matches how Thingiverse and Printables downloads are laid out. Documents directly in a library folder only describe the models next to them. A model's documents are listed in the details panel; click one to open it.

## Drives and network shares

Library folders can be on external drives or network shares. If one isn't connected (or shows up empty, as an unmounted share does), Hoardling leaves its models and tags alone: the folder is marked "not connected" in the sidebar and its models are greyed out. When the drive is plugged back in, Hoardling notices within a few seconds and rescans it; network shares are checked every 15 seconds. Subfolders that can't be read during a scan keep their entries too, instead of being treated as deleted.

## Backup

Before every change to your folders, tags or favorites (and before a scan removes models), the library database is copied to `library-backup.sqlite3`, next to the library. So the backup is always your library as it was just before the latest change.

**Library → Restore Tags and Favorites from Backup…** puts the backup's tags and favorites back and re-adds any folders you removed. It doesn't clear anything else, and it backs up the current library first, so restoring again undoes it. Tags for models that aren't in the library at that moment (say, on a drive that isn't connected) are kept and applied when those models are next scanned.

## Tests

```bash
.venv/bin/python tests/test_smoke.py
```

A quick pass over the main features in an offscreen window: view modes and sorting, full-screen preview, menus, search (including READMEs), tags, and a library folder on a drive that is unplugged and plugged back in. It uses a throwaway library in a temporary folder and its own settings, so your real library is never touched. It prints `ALL OK` when everything passes.

## Where data lives

Your model files are never modified. The app only reads them.

- Library database (folders, tags, favorites, search index) and its backup: `~/Library/Application Support/Hoardling/Hoardling3D/`
- Thumbnail cache: `~/Library/Caches/Hoardling/Hoardling3D/`

## Project layout

| File | Purpose |
|---|---|
| `hoardling/app.py` | Main window, grid, sidebar, details panel |
| `hoardling/library.py` | SQLite catalog and folder scanning |
| `hoardling/indexer.py` | Reads embedded metadata and documents into the search index |
| `hoardling/loader.py` | Reads every format into a triangle mesh |
| `hoardling/thumbnails.py` | Background thumbnail renderer and cache |
| `hoardling/viewer.py` | Interactive 3D viewer (VTK/pyvista) |
