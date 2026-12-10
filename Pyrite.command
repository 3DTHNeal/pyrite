#!/bin/sh
# Double-click in Finder to open Pyrite on a Mac. It runs Pyrite.sh beside it, which makes the venv the first time and
# then runs `pyrite open`. macOS asks once whether to open a file from the internet: Control-click it and choose Open.
exec "$(dirname "$0")/Pyrite.sh"
