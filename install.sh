#!/bin/sh
# Sets up localgrab for the current user on macOS or Linux. Run it again to update yt-dlp.
#   ./install.sh              install and start at login
#   ./install.sh uninstall    stop it and remove everything this script added
set -eu
root=$(cd "$(dirname "$0")" && pwd)
server="$root/server/localgrab.py"
python="$root/.venv/bin/python"
label=io.github.localgrab
plist="$HOME/Library/LaunchAgents/$label.plist"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/localgrab.service"
mac() { [ "$(uname)" = Darwin ]; }

stop() {
    if mac; then
        launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
    elif command -v systemctl >/dev/null; then
        systemctl --user disable --now localgrab.service 2>/dev/null || true
    fi
}

if [ "${1:-}" = uninstall ]; then
    stop
    if mac; then data="$HOME/Library/Application Support/localgrab"
    else data="${XDG_DATA_HOME:-$HOME/.local/share}/localgrab"; fi
    rm -rf "$plist" "$unit" "$root/.venv" "$data"
    echo "localgrab is removed. Remove the extension at chrome://extensions, then delete this folder."
    exit 0
fi

# These end up inside a service file, so keep them simple.
case "$root" in *[\"\\\&\<\>%$]*) echo "Move this folder to a path without special characters first." >&2; exit 1 ;; esac
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null ||
    { echo "Python 3.10 or newer is needed." >&2; exit 1; }
# A half-made environment (Debian without python3-venv) has no pip, so check for pip itself.
"$python" -m pip --version >/dev/null 2>&1 || python3 -m venv --clear "$root/.venv"
"$python" -m pip install --quiet --disable-pip-version-check --upgrade -r "$root/requirements.txt"
stop
if mac; then
    mkdir -p "$(dirname "$plist")"
    cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>$python</string><string>$server</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>RunAtLoad</key><true/>
</dict></plist>
PLIST
    launchctl bootstrap "gui/$(id -u)" "$plist"
elif command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$(dirname "$unit")"
    cat > "$unit" <<UNIT
[Unit]
Description=localgrab

[Service]
ExecStart="$python" "$server"
Restart=on-failure

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --now localgrab.service
else
    echo "No systemd user session here. Start localgrab yourself: \"$python\" \"$server\""
fi
command -v ffmpeg >/dev/null || echo "ffmpeg was not found. Install it, then run this script again."
command -v deno >/dev/null || [ -x "$HOME/.deno/bin/deno" ] || echo "Some sites also need Deno, which was not found: https://deno.com"
echo
echo "localgrab is installed. Keep this folder where it is."
echo "Last step, once: open chrome://extensions, turn on Developer mode, choose \"Load unpacked\" and pick"
echo "  $root/extension"
