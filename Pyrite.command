#!/bin/sh
# Double-click in Finder to open Pyrite on a Mac. It runs Pyrite.sh beside it, which makes the venv the first time and
# then runs `pyrite open`. If macOS says it can't check the file, open System Settings › Privacy & Security and choose
# Open Anyway.
exec "$(dirname "$0")/Pyrite.sh"
