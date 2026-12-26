#!/bin/sh
# Installs the Python packages into a local virtual environment (.venv).
set -eu
cd "$(dirname "$(readlink -f "$0")")"
unset PYTHONHOME PYTHONPATH
/usr/bin/python3 -c 'import gi, cairo; gi.require_version("Gtk", "3.0"); gi.require_foreign("cairo"); from gi.repository import Gtk'
sha256sum --check model/SHA256SUMS
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install --only-binary=:all: -r requirements.txt
site=$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
printf '%s\n' /usr/lib/python3/dist-packages > "$site/debian-gtk.pth"
MPLCONFIGDIR="$PWD/.venv/.mplconfig" .venv/bin/python -B -c 'import gi, cv2, mediapipe, cairo; print("Kurulum tamamlandı. ./Baslat.sh ile çalıştırabilirsin.")'
