#!/bin/sh
# Starts Pyrite on macOS and Linux, as Pyrite.cmd does on Windows: Pyrite.command (macOS) and Pyrite.desktop (Linux)
# run this on a double-click, and it can be run from a terminal too. It runs `pyrite open`, which starts the dashboard
# if it's down, replaces it if it has hung, and opens it in your browser. The dashboard keeps going after this window
# closes. The workspace comes from PYRITE_HOME or .pyrite-home, and the port from port under [dashboard] in
# search.toml (8787 if unset). With no workspace yet, the dashboard opens on making one. See docs/setup.md.
# Started through a link, such as one on the desktop, it works in the folder it lives in, not the link's.
here="$(readlink -f "$0" 2>/dev/null || printf '%s' "$0")"
cd "$(dirname "$here")" || exit 1

# Anything said before closing stays on screen until Return, since a double-click's window closes with the script.
stop() {
    printf '%s\n' "$@"
    printf 'Press Return to close this window.\n'
    read -r _ || true
    exit 1
}

open_pyrite() {
    .venv/bin/python tools/pyrite.py open || stop "Pyrite couldn't open, as it says above."
    exit 0
}

# An update that was cut off, as by the power going, is put right first, in case tools/pyrite.py is a file it was cut off
# writing. tools/pyrite.py does it too, however else Pyrite is started.
if [ -f .git/pyrite-update/marker.json ] && [ -x .venv/bin/python ]; then
    .venv/bin/python .git/pyrite-update/finish.py . || stop "Pyrite couldn't open, as it says above."
fi

[ -f tools/pyrite.py ] || stop "Pyrite.sh has to stay in Pyrite's own folder, beside tools/. Start it from there."

# A venv with what Pyrite needs is ready. One without, such as one whose install was cut short, is made again.
[ -x .venv/bin/python ] && .venv/bin/python -c "import docx" >/dev/null 2>&1 && open_pyrite
rm -rf .venv

echo "Setting Pyrite up in this folder for the first time. This takes a minute or two, and only happens once."
# Every draft's PDF comes from LibreOffice here, as Word makes it on Windows. Pyrite still sets up without it, so this
# only says so, before anything else, with how to get it.
if ! command -v soffice >/dev/null 2>&1 && [ ! -x /Applications/LibreOffice.app/Contents/MacOS/soffice ] \
        && [ ! -x "$HOME/Applications/LibreOffice.app/Contents/MacOS/soffice" ]; then
    echo "Note: LibreOffice isn't installed, and Pyrite needs it to make the PDF of each draft. Finding and scoring jobs work without it."
    if [ "$(uname -s 2>/dev/null)" = Darwin ]; then
        echo "  Get it from https://www.libreoffice.org/download/, or with Homebrew: brew install --cask libreoffice"
    else
        echo "  On Debian or Ubuntu: sudo apt install libreoffice-writer. Elsewhere, https://www.libreoffice.org/download/"
    fi
fi
# The first new enough Python, newest by name first, since python3 can be an older one, as the stand-in on a new Mac is.
python=""
found=""
for name in python3.15 python3.14 python3.13 python3.12 python3.11 python3 python; do
    command -v "$name" >/dev/null 2>&1 || continue
    found="$name"
    if "$name" -c "import sys; sys.exit(sys.version_info < (3, 11))" >/dev/null 2>&1; then
        python="$name"
        break
    fi
done
get="Install it from https://www.python.org/downloads/, then start Pyrite again. See docs/setup.md."
[ -n "$found" ] || stop "Pyrite needs Python 3.11 or newer, and this computer has none Pyrite could find." "$get"
[ -n "$python" ] || stop "Pyrite needs Python 3.11 or newer, and the newest this computer has is older." "$get"
if [ "$(uname -s 2>/dev/null)" = Darwin ]; then
    venv_help="$get"
else
    venv_help="On Debian or Ubuntu, install python3-venv first. Then start Pyrite again. See docs/setup.md."
fi
"$python" -m venv .venv && [ -x .venv/bin/python ] || {
    rm -rf .venv
    stop "Pyrite couldn't make its venv with $python, as it says above." "$venv_help"
}
.venv/bin/python -m pip install --disable-pip-version-check -q -r tools/requirements.txt || {
    rm -rf .venv
    stop "Pyrite couldn't install what it needs, as pip says above. It needs the internet for this, once." \
        "Start Pyrite again to try again, or follow docs/setup.md to do it by hand."
}
# Neither stops Pyrite, but without them it can never update itself, so it says so once, here.
command -v git >/dev/null 2>&1 || echo "Note: git isn't installed, so Pyrite can't update itself. \"What you need first\" in README.md says where to get it."
[ -e .git ] || echo "Note: this copy was downloaded rather than cloned with git, so it can't update itself. \"Get Pyrite\" in README.md says how to get one that can."
echo "Done. Opening Pyrite, which starts on making your workspace."
open_pyrite
