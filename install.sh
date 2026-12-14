#!/bin/bash
# Mouthpiece installer. Safe to run twice.
#   bash install.sh
# Optional: pick your own bundle identifier first, e.g.
#   MOUTHPIECE_ID=com.yourname.mouthpiece bash install.sh
set -euo pipefail

if [ "$(uname -m)" != "arm64" ]; then
  echo "Mouthpiece needs an Apple Silicon Mac (M1 or later). MLX does not run on Intel."; exit 1
fi

PYVER=""
for v in 3.13 3.12; do
  if [ -x "/Library/Frameworks/Python.framework/Versions/$v/bin/python3" ]; then PYVER=$v; break; fi
done
if [ -z "$PYVER" ]; then
  echo "Install Python 3.13 (or 3.12) from python.org first, then run this again."; exit 1
fi
PY="/Library/Frameworks/Python.framework/Versions/$PYVER/bin/python3"

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.mouthpiece"
LABEL="${MOUTHPIECE_ID:-local.mouthpiece}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

mkdir -p "$APP/app"
cp "$HERE/mouthpiece.py" "$APP/app/mouthpiece.py"
[ -e "$APP/vocab.txt" ] || cp "$HERE/vocab.txt" "$APP/vocab.txt"

[ -x "$APP/venv/bin/python" ] || "$PY" -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --upgrade pip
"$APP/venv/bin/pip" install -q mlx-whisper mlx-lm sounddevice pynput rumps numpy

echo "Checking the Whisper model (about 1.6 GB the first time)..."
"$APP/venv/bin/python" -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/whisper-large-v3-turbo')" >/dev/null
echo "Checking the translator model (about 2.3 GB the first time)..."
"$APP/venv/bin/python" -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/Qwen3-4B-Instruct-2507-4bit')" >/dev/null
echo "Checking the multi-out translator (TranslateGemma 4B, about 2.1 GB the first time)..."
"$APP/venv/bin/python" -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/translategemma-4b-it-4bit')" >/dev/null

# python.org's Python is hardened without the mic entitlement, so it records silence.
# Mouthpiece.app = a copy of the Python binary, ad-hoc signed, with its own mic prompt.
# Rebuilt only when Python changes, so privacy grants survive a rerun.
BUNDLE="$APP/Mouthpiece.app"
SRC="/Library/Frameworks/Python.framework/Versions/$PYVER/Resources/Python.app/Contents/MacOS/Python"
PYAPP="$BUNDLE/Contents/MacOS/Mouthpiece"
SITE="$APP/venv/lib/python$PYVER/site-packages"
if ! cmp -s "$SRC" "$APP/.python-src" 2>/dev/null || [ ! -x "$PYAPP" ]; then
  mkdir -p "$BUNDLE/Contents/MacOS"
  cp "$SRC" "$PYAPP"
  cp "$SRC" "$APP/.python-src"
  cat > "$BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$LABEL</string>
  <key>CFBundleName</key><string>Mouthpiece</string>
  <key>CFBundleExecutable</key><string>Mouthpiece</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSUIElement</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Mouthpiece listens only while you hold Right Option, and transcribes on this Mac.</string>
</dict></plist>
EOF
  codesign --force --deep -s - --identifier "$LABEL" "$BUNDLE"
  echo "Built Mouthpiece.app (new app: grant Accessibility and Input Monitoring to Mouthpiece once)."
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$PYAPP</string><string>$APP/app/mouthpiece.py</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>LANG</key><string>en_US.UTF-8</string>
    <key>PYTHONPATH</key><string>$SITE</string>
    <key>HF_HUB_OFFLINE</key><string>1</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/mouthpiece.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/mouthpiece.log</string>
</dict></plist>
EOF

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in 1 2 3 4 5 6 7 8 9 10; do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$PLIST"

sleep 2
if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then
  echo "CHECK: Mouthpiece is running. Look for the hourglass, then the mic, in the menu bar."
  echo "One time: System Settings > Privacy & Security, add $BUNDLE under Accessibility and Input Monitoring,"
  echo "then restart it:  launchctl kickstart -k gui/\$(id -u)/$LABEL"
else
  echo "CHECK FAILED: see ~/Library/Logs/mouthpiece.log"
fi
