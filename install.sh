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

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed. coffeju starts at login and is running now."
echo "Set ntfy_topic in config.json if you want pushes to your phone."
