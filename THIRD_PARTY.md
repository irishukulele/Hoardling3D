# Third-party software

Hoardling3D's [license](LICENSE.md) covers Hoardling3D's own code. **It does not cover the software listed here**, which belongs to its authors and comes under their licenses. None of it is included in this repository: setup downloads it from its publishers. The [ready-made downloads](README.md#download) (the Mac, Windows and Linux installers) do include it, unmodified, with each package's license in the `licenses` folder inside the app.

## libbgcode

[libbgcode](https://github.com/prusa3d/libbgcode), with its Python module `pybgcode`, is by Prusa Research and is licensed under the [GNU Affero General Public License v3.0](https://github.com/prusa3d/libbgcode/blob/main/LICENSE). Hoardling3D uses it, unmodified, to read binary G-code (`.bgcode`). It is **not** part of Hoardling3D and is **not** covered by the PolyForm Shield License.

Its source code, in exactly the version used, is at the commit named in [requirements-bgcode.txt](requirements-bgcode.txt), and [tools/installer](tools/installer) has everything used to pack it. In the downloads it is a file of its own (`_bgcode…`, in the `pybgcode` folder), so it can be replaced or removed.

Hoardling3D works without it. To remove it from a copy set up from the source code: `.venv/bin/python -m pip uninstall pybgcode` (Windows: `.venv\Scripts\python -m pip uninstall pybgcode`).

If you pass on a copy of Hoardling3D with libbgcode included, such as a packaged app, the AGPL's terms apply to what you pass on.

## Packages in requirements.txt

| Package | License |
|---|---|
| PySide6 (Qt) | LGPL-3.0, GPL-2.0 or GPL-3.0 |
| cadquery-ocp (Open CASCADE) | Apache-2.0, and LGPL-2.1 with the Open CASCADE exception; bundles FreeImage (FreeImage license or GPL) and LibRaw (LGPL-2.1), among others |
| pypdfium2 (PDFium) | BSD-3-Clause, Apache-2.0 |
| numpy, networkx, lxml, VTK | BSD |
| trimesh, pyvista, pyvistaqt, fast-simplification | MIT |

These bring in further packages of their own. Each installed package's license is in its `.dist-info` folder in `.venv`.
