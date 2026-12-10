#!/bin/sh
# Starts Pyrite on macOS and Linux, as Pyrite.cmd does on Windows: Pyrite.command (macOS) and Pyrite.desktop (Linux)
# run this on a double-click, and it can be run from a terminal too. It runs `pyrite open`, which starts the dashboard
# if it's down, replaces it if it has hung, and opens it in your browser. The dashboard keeps going after this window
# closes. The workspace comes from PYRITE_HOME or .pyrite-home, and the port from port under [dashboard] in
# search.toml (8787 if unset). With no workspace yet, the dashboard opens on making one. See docs/setup.md.
cd "$(dirname "$0")" || exit 1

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

[ -x .venv/bin/python ] && open_pyrite

# A fresh clone has no venv yet, so the first start makes one, with nothing to type.
echo "Setting Pyrite up in this folder for the first time. This takes a minute or two, and only happens once."
# The newest by name first, since python3 can be an older one, as the stand-in a new Mac has is.
python=""
for name in python3.14 python3.13 python3.12 python3.11 python3 python; do
    if command -v "$name" >/dev/null 2>&1; then
        python="$name"
        break
    fi
done
[ -n "$python" ] || stop "Pyrite needs Python 3.11 or newer, and this computer has none Pyrite could find." \
    "Install it from https://www.python.org/downloads/, then start Pyrite again. See docs/setup.md."
"$python" -m venv .venv && [ -x .venv/bin/python ] || {
    rm -rf .venv
    stop "Pyrite couldn't make its venv with $python, as it says above. On Debian or Ubuntu, install python3-venv." \
        "Then start Pyrite again. See docs/setup.md."
}
# Taken away again, so the next start tries afresh once a newer Python is installed.
.venv/bin/python -c "import sys; sys.exit(sys.version_info < (3, 11))" || {
    rm -rf .venv
    stop "Pyrite needs Python 3.11 or newer, and the newest this computer has is older." \
        "Install a newer one from https://www.python.org/downloads/, then start Pyrite again. See docs/setup.md."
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
