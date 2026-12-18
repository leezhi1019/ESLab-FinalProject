#!/bin/bash
# AirTaiko - double-click in Finder to start the game.
# Turn both drumsticks on first (power bank or USB); the game finds and connects them.
# The first start makes the Python environment (tools/venv), which takes a minute.
cd "$(dirname "$0")" || exit 1
if [ ! -x tools/venv/bin/python ]; then
  echo "First start: installing the Python packages into tools/venv ..."
  python3 -m venv tools/venv && tools/venv/bin/pip install -q -r tools/requirements.txt || {
    echo "Could not install the packages. Is python3 installed (brew install python)?"; read -r; exit 1; }
fi
cd game && exec ../tools/venv/bin/python taiko_game.py "$@"
