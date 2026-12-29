<p align="center"><img src="assets/logo-wordmark.png" alt="Hoardling3D" width="560"></p>

# Hoardling3D 🐉

*Every maker needs a Hoardling.*

A desktop app to organize, browse, find and view your 3D printing files.

## Features

- **Library folders**: add folders with the toolbar button or by dragging them onto the window. Subfolders are scanned too.
- **Thumbnail grid** of every model, rendered in the background and cached, in small, medium or large (⌘2, ⌘3, ⌘4).
- **List view** (⌘1), like Finder's: name, dimensions, size, kind, date modified and tags. Click a column header to sort.
- **Full-screen preview**: click the dragon button or press Space. Use ← → to step through your models and Esc to leave.
- **Search** by name, tags or folder. Filter by file type and sort by name, newest or largest.
- **Interactive 3D viewer**: rotate, zoom and pan, with Iso, Front, Top and Side views.
- **Details**: dimensions (mm), triangle count and file size.
- **Tags and favorites** for your own organization.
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

### As a Mac app

```bash
.venv/bin/python tools/make_app.py
```

This puts **Hoardling3D.app** in `~/Applications`, with the dragon icon. Open it from Finder, Spotlight or Launchpad, or drag it to the Dock. The app runs the code in this folder, so it picks up changes automatically. Run the command again only if you recreate `.venv` or upgrade Python.

## Where data lives

Your model files are never modified. The app only reads them.

- Library database (folders, tags, favorites): `~/Library/Application Support/Hoardling/Hoardling3D/`
- Thumbnail cache: `~/Library/Caches/Hoardling/Hoardling3D/`

## Project layout

| File | Purpose |
|---|---|
| `hoardling/app.py` | Main window, grid, sidebar, details panel |
| `hoardling/library.py` | SQLite catalog and folder scanning |
| `hoardling/loader.py` | Reads every format into a triangle mesh |
| `hoardling/thumbnails.py` | Background thumbnail renderer and cache |
| `hoardling/viewer.py` | Interactive 3D viewer (VTK/pyvista) |
