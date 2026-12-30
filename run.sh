#!/bin/sh
# Start Hoardling3D from this folder, on a Mac or Linux. (On Windows, use run.bat.)
#
# On a Mac it runs through a development copy of the app bundle in build/, so the menu bar and Dock
# say "Hoardling3D" with the dragon icon instead of "Python". The copy is (re)built automatically
# when it is missing or the app builder or icon has changed; it runs this folder's code, so code
# changes need no rebuild. Output still appears in this terminal.
cd "$(dirname "$0")" || exit 1

if [ "$(uname)" = "Darwin" ]; then
    APP="build/Hoardling3D.app"
    LAUNCHER="$APP/Contents/MacOS/Hoardling3D"
    if [ ! -x "$LAUNCHER" ] || [ tools/mac/make_app.py -nt "$APP" ] || [ assets/logo-mark-1024.png -nt "$APP" ] || [ .venv/pyvenv.cfg -nt "$APP" ]; then
        echo "Preparing Hoardling3D.app for this folder…"
        .venv/bin/python tools/mac/make_app.py build --dev >/dev/null 2>&1 || {
            echo "Could not build the app bundle; starting with plain Python instead." >&2
            exec .venv/bin/python -m hoardling "$@"
        }
    fi
    exec "$LAUNCHER" "$@"
fi

exec .venv/bin/python -m hoardling "$@"
