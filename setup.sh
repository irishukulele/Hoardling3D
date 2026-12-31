#!/bin/sh
# One-time setup on a Mac (or Linux): create .venv and install the packages Hoardling3D needs.
# Needs Python 3.10 or newer. On a Mac, use the python.org installer: tools/mac/make_app.py needs it.
cd "$(dirname "$0")" || exit 1
PYTHON="${PYTHON:-python3}"
"$PYTHON" -m venv .venv || exit 1
.venv/bin/python -m pip install --upgrade pip || exit 1
.venv/bin/python -m pip install -r requirements.txt || exit 1
echo
echo "Building Prusa's libbgcode, to read .bgcode files (optional; takes a few minutes the first time)..."
.venv/bin/python -m pip install -r requirements-bgcode.txt ||
    echo "Could not build libbgcode, so .bgcode files won't open. Everything else works. See \"Binary G-code\" in the README."
echo
echo "Done. Start Hoardling3D with ./run.sh"
