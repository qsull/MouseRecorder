#!/usr/bin/env bash
# Creates a private .venv next to this file and installs the dependencies.
# Uses --system-site-packages so system PyGObject (GTK / AppIndicator) works for pystray on Linux.
set -euo pipefail

cd "$(dirname "$0")"
VPY=".venv/bin/python"

if [[ ! -x "$VPY" ]] || ! "$VPY" -c "import sys" >/dev/null 2>&1; then
    if [[ -d ".venv" ]]; then
        echo "Removing unusable .venv ..."
        rm -rf .venv
    fi
    if ! command -v python3 >/dev/null 2>&1; then
        echo "No python3 found on this system. Install Python 3.10+ and run ./setup.sh again." >&2
        exit 1
    fi
    echo "Creating .venv with python3 --system-site-packages ..."
    python3 -m venv --system-site-packages .venv
fi

echo "Installing dependencies ..."
"$VPY" -m pip install --disable-pip-version-check -r requirements.txt

mkdir -p recordings microbot-exports

echo
echo "Checking optional Linux environment helpers:"
if [[ "${XDG_SESSION_TYPE:-}" == "wayland" || -n "${WAYLAND_DISPLAY:-}" ]]; then
    if "$VPY" -c "import evdev" >/dev/null 2>&1; then
        if id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
            echo "  [ok] Wayland: evdev available and user is in 'input' group (system-wide capture)."
        else
            echo "  [note] Wayland: add yourself to the 'input' group for system-wide capture:"
            echo "         sudo usermod -aG input \"$USER\"  (then log out and back in)"
            echo "         Without it, capture falls back to XWayland windows only."
        fi
    else
        echo "  [note] Wayland: install python-evdev (e.g. pip install evdev) for native Wayland capture."
    fi
fi

if ! "$VPY" -c "import tkinter" >/dev/null 2>&1 && ! command -v zenity >/dev/null 2>&1; then
    echo "  [note] Neither tkinter nor zenity found. Install one for optional menu dialogs."
fi

if ! command -v xdg-open >/dev/null 2>&1; then
    echo "  [note] xdg-open not found. Install xdg-utils to open folders and reports automatically."
fi

echo
echo "Setup complete. Run ./launch.sh"
