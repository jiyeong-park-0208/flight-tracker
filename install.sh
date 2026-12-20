#!/bin/bash
# Mac 설치: 가상환경 + 매일 아침 실행(launchd) 등록
set -e
cd "$(dirname "$0")"
DIR="$(pwd)"
HOUR="${1:-7}"; MIN="${2:-37}"
# 맥 기본 python3(3.9)은 너무 오래돼서, uv로 파이썬 3.12 환경을 만든다 (관리자 권한 불필요)
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
rm -rf .venv
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
./.venv/bin/python --version
PLIST="$HOME/Library/LaunchAgents/com.user.flight-tracker.plist"
mkdir -p "$HOME/Library/LaunchAgents" logs
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.user.flight-tracker</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$DIR/run.sh</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartCalendarInterval</key><dict>
    <key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MIN</integer>
  </dict>
  <key>StandardOutPath</key><string>$DIR/logs/run.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/run.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "등록 완료: 매일 ${HOUR}:${MIN} 실행 (잠자기 중이었다면 깨어날 때 실행)"
