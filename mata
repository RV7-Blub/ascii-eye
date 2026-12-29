#!/bin/sh
# Jalankan mata dari folder mana saja. Saat pertama kali, numpy dipasang di .venv
set -e
dir=$(dirname "$(readlink -f "$0")")
py="$dir/.venv/bin/python"
if ! "$py" -c "import numpy" 2>/dev/null; then
    echo "Menyiapkan numpy (sekali saja)..."
    python3 -m venv "$dir/.venv"
    "$py" -m pip install -q -r "$dir/requirements.txt"
fi
exec "$py" "$dir/mata.py" "$@"
