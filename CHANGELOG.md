# Changelog

Every version of Hoardling3D and what changed in it, newest first. New entries are written automatically
from commit messages when a version is released (see [CONTRIBUTING.md](CONTRIBUTING.md#commit-messages)).

<!-- version list -->

## v0.5.3 (2027-01-02)

### Bug Fixes

- Start on newer Linux systems such as Ubuntu 24.04 and Linux Mint 22
  ([#9](https://github.com/irishukulele/Hoardling3D/pull/9),
  [`8c82354`](https://github.com/irishukulele/Hoardling3D/commit/8c8235441a5e514424aa3e4584efadad3508424e))

### Continuous Integration

- Start jobs again when GitHub had no computer free for them
  ([#10](https://github.com/irishukulele/Hoardling3D/pull/10),
  [`cc269bb`](https://github.com/irishukulele/Hoardling3D/commit/cc269bb8cba74ab1408f51ca56209219ae98305c))

### Documentation

- List the changes since 0.4.0 in the changelog
  ([`b10ce2c`](https://github.com/irishukulele/Hoardling3D/commit/b10ce2c81c478b98f8101f4e0ee60335b7a92a67))


## v0.5.2 (2027-01-01)

### Bug Fixes

- Make light and dark mode readable on Windows, and move Appearance to the View menu
  ([#8](https://github.com/irishukulele/Hoardling3D/pull/8),
  [`9a3d862`](https://github.com/irishukulele/Hoardling3D/commit/9a3d862a171d1ca866c4c3abf91730b373d652e2))
- Leave some room below the names of selected models on Windows

### Documentation

- Say what to do when a browser holds back the Windows download
  ([#7](https://github.com/irishukulele/Hoardling3D/pull/7),
  [`0e3dacd`](https://github.com/irishukulele/Hoardling3D/commit/0e3dacd3f544e97f2bfe9d6be2b20ddebe599f36))


## v0.5.1 (2027-01-01)

### Bug Fixes

- Publish each release with its installers
  ([#6](https://github.com/irishukulele/Hoardling3D/pull/6),
  [`d75db4f`](https://github.com/irishukulele/Hoardling3D/commit/d75db4f2a80d652c9c74e5cbb05b2ee7168036c8))
- Offer downloads for Windows, Macs with Apple silicon, and Linux, which don't need Python. They list `.bgcode`
  files but can't open them; that needs the source code version


## v0.5.0 (2027-01-01)

### Features

- Add installers and keep very large libraries responsive
  ([#4](https://github.com/irishukulele/Hoardling3D/pull/4),
  [`ad0b1d3`](https://github.com/irishukulele/Hoardling3D/commit/ad0b1d356d13f898cac015b60119dceef9c7a1c0))
- Choose which file types to import when adding a folder, or later with **Choose file types…**
- Leave out folders, such as a computer backup, when importing or later with **Ignored folders…**, and keep their
  tags
- Leave out the insides of Mac apps, and documents that don't describe a model
- Keep the window responding during big scans: with 200,000 small files, the longest freeze went from 6.6 seconds
  to under 0.2
- Show new models while the scan is still running, with a bar for how far it is, and list the files, problems and
  times in **View → Activity…**
- Keep the computer from going to sleep by itself during an import (not tried on a Linux desktop yet)
- Sort by file type, with the sort menu now at the upper right of the models

### Bug Fixes

- Read files again once their drive is back, if it was disconnected
- Quit without waiting for all the remaining previews
- Show a message instead of crashing on Windows computers without a graphics driver


## v0.4.0 (2026-12-31)

### Features

- Add a tag manager, tagging of several models, a backup history and a file type filter
  ([#3](https://github.com/irishukulele/Hoardling3D/pull/3),
  [`2ddc842`](https://github.com/irishukulele/Hoardling3D/commit/2ddc842c8cb7b5c8c92dffe06a0fa3566b934db8))
- Add a tag manager: rename, merge or delete a tag across the whole library, or show the models that have it
- Keep the tags of files that were moved or renamed, and put them back with **Relink…** under Missing Files
- Tag or favorite several models at once
- Find models with exactly one tag by searching for `tag:PETG` or `tag:"two words"`
- Keep a history of backups, three a day for the last three days you used the app, and restore from a dated
  list
- Copy backups to a second location, if you choose one in Settings
- Offer to recover from a backup at startup if the library file is damaged
- Open to the dragon until you choose a folder or search, and go back to it with **No folder selected**
- Show several file types at once with check boxes, and say above the models what is being shown
- Explain the buttons on hover, and optionally show a model's details on hover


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
