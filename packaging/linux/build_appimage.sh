#!/usr/bin/env bash
# Wrap dist/DrumFreaks in an AppImage. Run from the repository root.
set -euo pipefail

TOOL_URL=https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage
TOOL_SHA256=46fdd785094c7f6e545b61afcfb0f3d98d8eab243f644b4b17698c01d06083d1

curl -fsSL --retry 3 -o build/appimagetool "$TOOL_URL"
echo "$TOOL_SHA256  build/appimagetool" | sha256sum --check
chmod +x build/appimagetool

dir=build/DrumFreaks.AppDir
rm -rf "$dir"
mkdir -p "$dir/usr"
cp -a dist/DrumFreaks "$dir/usr/bin"
cp packaging/linux/drumfreaks.desktop "$dir/"
cp build/icon-256.png "$dir/drumfreaks.png"
ln -s usr/bin/DrumFreaks "$dir/AppRun"

mkdir -p release
# Extract-and-run: build machines and containers often have no FUSE.
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 build/appimagetool --no-appstream \
  "$dir" release/DrumFreaks-linux-x86_64.AppImage
