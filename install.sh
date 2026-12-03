#!/bin/bash
# Installs coffeju as a LaunchAgent that starts at login.
# Paths are derived from wherever this repo sits, so a clone on another
# machine needs no editing - just run ./install.sh.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3)"
PLIST="$HOME/Library/LaunchAgents/com.coffeju.widget.plist"

python3 -c "import objc, AppKit" 2>/dev/null || {
  echo "Missing PyObjC. Install it first:"
  echo "  $PY -m pip install --user pyobjc-core pyobjc-framework-Cocoa requests"
  exit 1
}

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.coffeju.widget</string>
    <key>ProgramArguments</key>
    <array><string>$PY</string><string>$HERE/widget.py</string></array>
    <key>WorkingDirectory</key><string>$HERE</string>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
    <key>StandardOutPath</key><string>$HERE/widget.log</string>
    <key>StandardErrorPath</key><string>$HERE/widget.err</string>
</dict>
</plist>
PLIST_EOF

# --- Coffeju.app: a Spotlight entry that raises the card -------------------
# Spotlight indexes .app bundles, not loose scripts. This one holds no UI of
# its own (LSUIElement) - it signals the running widget and exits.
APP="$HOME/Applications/Coffeju.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"

cat > "$APP/Contents/Info.plist" <<APP_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Coffeju</string>
    <key>CFBundleDisplayName</key><string>Coffeju</string>
    <key>CFBundleIdentifier</key><string>com.coffeju.summon</string>
    <key>CFBundleExecutable</key><string>summon</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1.0</string>
    <key>LSUIElement</key><true/>
</dict>
</plist>
APP_EOF

cat > "$APP/Contents/MacOS/summon" <<SUMMON_EOF
#!/bin/sh
# Raise the running card. The path is matched in full so this never signals
# some unrelated widget.py on the machine.
if pkill -USR1 -f "^.*$HERE/widget\.py\$" 2>/dev/null; then
  exit 0
fi
# Not running - let launchd start it, falling back to a direct launch.
launchctl kickstart "gui/\$(id -u)/com.coffeju.widget" 2>/dev/null && exit 0
exec "$PY" "$HERE/widget.py"
SUMMON_EOF
chmod +x "$APP/Contents/MacOS/summon"
touch "$APP"

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed. coffeju starts at login and is running now."
echo "Set ntfy_topic in config.json if you want pushes to your phone."
echo "Cmd-Space and type 'coffeju' to bring the card forward."
