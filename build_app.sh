#!/bin/bash
# Builds ~/Applications/Frown Detector.app from FrownDetector.applescript with icon.png as its icon.
set -e
cd "$(dirname "$0")"
APP="$HOME/Applications/Frown Detector.app"
TMP="$(mktemp -d)"
ICONSET="$TMP/icon.iconset"
mkdir -p "$ICONSET" "$HOME/Applications"
for s in 16 32 128 256 512; do
  sips -z $s $s icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$TMP/applet.icns"
rm -rf "$APP"
# fill in this folder's path, escaped for sed and for an AppleScript string
DIR="$(pwd | sed -e 's/[\\"]/\\&/g' -e 's/[\\&|]/\\&/g')"
sed "s|__TOOL_DIR__|$DIR|" FrownDetector.applescript > "$TMP/app.applescript"
osacompile -o "$APP" "$TMP/app.applescript"
cp "$TMP/applet.icns" "$APP/Contents/Resources/applet.icns"
rm -f "$APP/Contents/Resources/Assets.car"   # otherwise macOS keeps the default script icon
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
touch "$APP"
rm -rf "$TMP"
echo "Built $APP"
