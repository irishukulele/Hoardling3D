"""Runs a Python script with the packaged app's own copies of everything, to test it: see build.py.

This is a second program in the package while it is being tested. build.py takes it out before making the installer."""

import runpy
import sys

if __name__ == "__main__":
    sys.argv = sys.argv[1:]
    runpy.run_path(sys.argv[0], run_name="__main__")
