#!/bin/bash
# PolyDesk — build the release .app bundle.
#   scripts/build_app.sh              → build/PolyDesk.app
#   scripts/build_app.sh --install    → also copy to ~/Applications (stable path keeps the
#                                       notification permission grant across rebuilds)
# Dev/debug without bundling: open Package.swift in Xcode 26 (everything works except
# notifications, which require a bundle identifier).
set -euo pipefail
cd "$(dirname "$0")/.."

APP_NAME=PolyDesk
BUNDLE_ID=com.andy.polydesk
MIN_OS=15.0
VERSION=$(date +%Y.%m.%d)

echo "── swift build -c release ──"
swift build -c release 2>&1 | tail -2

APP="build/${APP_NAME}.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp ".build/release/${APP_NAME}" "$APP/Contents/MacOS/"

# Icon: regenerate the .icns only when the source png is newer (sips + iconutil).
if [[ Resources/icon_1024.png -nt build/AppIcon.icns ]]; then
  echo "── regenerating AppIcon.icns ──"
  ICONSET=build/AppIcon.iconset
  rm -rf "$ICONSET"; mkdir -p "$ICONSET"
  for s in 16 32 128 256 512; do
    sips -z $s $s Resources/icon_1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) Resources/icon_1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o build/AppIcon.icns
fi
cp build/AppIcon.icns "$APP/Contents/Resources/"

cat > "$APP/Contents/Info.plist" << PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key><string>${BUNDLE_ID}</string>
    <key>CFBundleName</key><string>${APP_NAME}</string>
    <key>CFBundleDisplayName</key><string>${APP_NAME}</string>
    <key>CFBundleExecutable</key><string>${APP_NAME}</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>${VERSION}</string>
    <key>CFBundleVersion</key><string>${VERSION}</string>
    <key>CFBundleIconFile</key><string>AppIcon</string>
    <key>LSMinimumSystemVersion</key><string>${MIN_OS}</string>
    <key>LSUIElement</key><false/>
    <key>NSPrincipalClass</key><string>NSApplication</string>
    <key>NSHumanReadableCopyright</key><string>paper only — no live trades</string>
    <key>NSSupportsAutomaticGracefulTermination</key><false/>
</dict>
</plist>
PLIST

# Ad-hoc signature — required on Apple Silicon. Re-signing can occasionally make macOS
# re-prompt for notification permission; accepted for a personal dev app.
codesign --force --deep --sign - "$APP"

if [[ "${1:-}" == "--install" ]]; then
  mkdir -p "$HOME/Applications"
  rm -rf "$HOME/Applications/${APP_NAME}.app"
  cp -R "$APP" "$HOME/Applications/"
  echo "Installed → ~/Applications/${APP_NAME}.app"
fi

echo "Done. Run: open $PWD/$APP"
