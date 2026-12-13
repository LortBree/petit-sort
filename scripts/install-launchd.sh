#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$(realpath "${BASH_SOURCE[0]}")")/.." && pwd)"
VENV_PY="$PROJECT_DIR/.venv/bin/python"
PLIST="$HOME/Library/LaunchAgents/com.bree.petitsort.plist"
LOG_DIR="$HOME/.local/share/petitsort"
BIN_DIR="$HOME/.local/bin"

mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR" "$BIN_DIR"

chmod +x "$PROJECT_DIR/scripts/petitsort-ctl" \
         "$PROJECT_DIR/scripts/build-app.sh" \
         "$PROJECT_DIR/scripts/install-launchd.sh"

ln -sf "$PROJECT_DIR/scripts/petitsort-ctl" "$BIN_DIR/petitsort-ctl"
ln -sf "$PROJECT_DIR/scripts/petitsort-ctl" "$BIN_DIR/petitsort"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.bree.petitsort</string>
  <key>ProgramArguments</key>
  <array>
    <string>${VENV_PY}</string>
    <string>-m</string>
    <string>petitsort</string>
    <string>serve</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${PROJECT_DIR}</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONPATH</key>
    <string>${PROJECT_DIR}</string>
    <key>PATH</key>
    <string>${BIN_DIR}:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/daemon.out.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/daemon.err.log</string>
</dict>
</plist>
EOF

echo "Installed LaunchAgent plist at $PLIST and CLI symlinks in $BIN_DIR"
