#!/bin/bash
cd "$(dirname "$0")" || exit 1
helper=src/recover.py
if [ ! -f "$helper" ]; then helper=src/data/user/updates/recover.py; fi
for python in "$HOME/fuzzy-macro-env/bin/python" python3.9 python3.8 python3.7 python3; do
    if command -v "$python" >/dev/null; then exec "$python" -s "$helper"; fi
done
echo "Repair the Python environment in Fuzzy Macro Launcher first."
exit 1
