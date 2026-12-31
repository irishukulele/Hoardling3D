# Changelog

Every version of Hoardling3D and what changed in it, newest first. New entries are written automatically
from commit messages when a version is released (see [CONTRIBUTING.md](CONTRIBUTING.md#commit-messages)).

<!-- version list -->

## v0.4.0 (2026-12-31)

### Features

- Add a tag manager, tagging of several models, a backup history and a file type filter
  ([#3](https://github.com/irishukulele/Hoardling3D/pull/3),
  [`2ddc842`](https://github.com/irishukulele/Hoardling3D/commit/2ddc842c8cb7b5c8c92dffe06a0fa3566b934db8))


## v0.3.0 (2026-12-31)

### Documentation

- List the other 0.2.0 changes in the changelog
  ([`aa74766`](https://github.com/irishukulele/Hoardling3D/commit/aa747664b873638a0ace5902c6bb9b54ad19794c))

### Features

- Add a Settings window ([#2](https://github.com/irishukulele/Hoardling3D/pull/2),
  [`7bbf8b5`](https://github.com/irishukulele/Hoardling3D/commit/7bbf8b5f9c82de2c971e7eb1fa5910b32d104edb))


## v0.2.0 (2026-12-31)

### Continuous Integration

- Pin the Tests workflow's actions and add Dependabot
  ([`04c339d`](https://github.com/irishukulele/Hoardling3D/commit/04c339df8f9bfe699b82ae295557f9c95c6ba184))

### Features

- Read G-code and binary G-code ([#1](https://github.com/irishukulele/Hoardling3D/pull/1),
  [`096ab88`](https://github.com/irishukulele/Hoardling3D/commit/096ab88c6ccd520a1308417a206ff9f6138f62fc))
- Wrap long file names over several lines under the thumbnails and in the details panel
- Label each thumbnail in the grid with its file type

### Bug Fixes

- Show file names when several files share the same name inside, as the parts of a set often do
- Windows setup picks a Python version that all the packages support (3.11 to 3.14), or the one set in
  `PY_PYTHON`, instead of the newest installed


## v0.1.0 (2026-12-30)

The first tagged version. Everything up to here:

- Library folders with subfolder scanning, a thumbnail grid in three sizes, a Finder-style list view and
  full-screen preview
- Search across names, tags, folders, metadata inside model files, and the READMEs and PDFs beside them
- Names from inside STL and 3MF files shown as model names
- Tags and favorites, kept safe when drives are unplugged, with a one-step backup and restore
- Interactive 3D viewer with dimensions and triangle counts
- Menu bar, keyboard shortcuts, and a Support menu with bug and feature reports
- Mac app bundle and Windows shortcuts with the Hoardling3D icon
- Licensed under the PolyForm Shield License 1.0.0
