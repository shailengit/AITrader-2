#!/bin/bash
# Install TradeCraft.app and TradeCraft Stop.app into /Applications.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET_DIR="${TRADECRAFT_APP_DIR:-/Applications}"

if [ ! -w "$TARGET_DIR" ]; then
    TARGET_DIR="$HOME/Applications"
    mkdir -p "$TARGET_DIR"
fi

chmod +x "$ROOT/scripts/macos/tradecraft_start.sh" "$ROOT/scripts/macos/tradecraft_stop.sh"
# The database helpers are invoked as `bash <script>` (see Makefile `db` and
# dev.sh), but keeping the mode bits right avoids surprises in a terminal.
for helper in ensure_db.sh diagnose_db.sh probe_live.sh cleanup_move_leftovers.sh; do
    [ -f "$ROOT/scripts/macos/$helper" ] && chmod +x "$ROOT/scripts/macos/$helper"
done

PYTHON="$ROOT/backend/venv/bin/python"
if [ ! -x "$PYTHON" ]; then
    PYTHON="python3"
fi

ICON_DIR="$(mktemp -d)"
BACKUP_DIR="${TMPDIR:-/private/tmp}/tradecraft-app-backups"
mkdir -p "$BACKUP_DIR"
trap 'rm -rf "$ICON_DIR"' EXIT
"$PYTHON" "$ROOT/scripts/macos/generate_icons.py" --out-dir "$ICON_DIR"

install_app() {
    local app_name="$1"
    local display_name="$2"
    local bundle_id="$3"
    local executable="$4"
    local icon_name="$5"
    local app_dir="$TARGET_DIR/$app_name"

    if [ -d "$app_dir" ]; then
        mv "$app_dir" "$BACKUP_DIR/${app_name}.backup-$(date +%Y%m%d%H%M%S)"
    fi

    mkdir -p "$app_dir/Contents/MacOS" "$app_dir/Contents/Resources"
    cp "$ICON_DIR/$icon_name" "$app_dir/Contents/Resources/$icon_name"

    cat > "$app_dir/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>$display_name</string>
  <key>CFBundleDisplayName</key>
  <string>$display_name</string>
  <key>CFBundleIdentifier</key>
  <string>$bundle_id</string>
  <key>CFBundleVersion</key>
  <string>1.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>TradeCraftLauncher</string>
  <key>CFBundleIconFile</key>
  <string>$icon_name</string>
  <key>LSMinimumSystemVersion</key>
  <string>10.15</string>
  <key>LSArchitecturePriority</key>
  <array>
    <string>arm64</string>
    <string>x86_64</string>
  </array>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

    cat > "$app_dir/Contents/MacOS/TradeCraftLauncher" <<LAUNCHER
#!/bin/bash
exec "$executable"
LAUNCHER
    chmod +x "$app_dir/Contents/MacOS/TradeCraftLauncher"

    plutil -lint "$app_dir/Contents/Info.plist" >/dev/null
    codesign --force --deep --sign - "$app_dir" >/dev/null 2>&1 || true
    touch "$app_dir"
}

install_app \
    "TradeCraft.app" \
    "TradeCraft" \
    "com.tradecraft.launcher.start" \
    "$ROOT/scripts/macos/tradecraft_start.sh" \
    "TradeCraft.icns"

install_app \
    "TradeCraft Stop.app" \
    "TradeCraft Stop" \
    "com.tradecraft.launcher.stop" \
    "$ROOT/scripts/macos/tradecraft_stop.sh" \
    "TradeCraftStop.icns"

printf 'Installed:\n  %s/TradeCraft.app\n  %s/TradeCraft Stop.app\n' "$TARGET_DIR" "$TARGET_DIR"
