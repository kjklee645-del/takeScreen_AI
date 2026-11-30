#!/bin/bash
# Build a standalone Linux executable -> dist/takescreen
# Uses the system's PyGObject (gi), GTK4 and GStreamer.
# gi._gi_cairo is loaded lazily, so PyInstaller misses it and every cairo draw func fails (black windows)
set -e
cd "$(dirname "$0")"
rm -rf .build-venv build dist
python3 -m venv --system-site-packages .build-venv
.build-venv/bin/pip install -q pyinstaller
# PyInstaller points GTK_PATH into the bundle, so GTK's video backend must be inside it or Gtk.Video shows an X
MEDIA=$(ls /usr/lib/*/gtk-4.0/4.0.0/media/libmedia-gstreamer.so | head -1)
.build-venv/bin/pyinstaller --add-binary "$MEDIA:lib/gtk-4.0/4.0.0/media" --windowed --onefile --hidden-import gi._gi_cairo --hidden-import cairo --name takescreen --distpath dist --workpath build --specpath build takescreen.py
echo "Done: $(pwd)/dist/takescreen"
