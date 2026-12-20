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
    <string>/bin/bash</string><string>$DIR/run.sh</string><string>--auto</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>AUTO_HOUR</key><string>$HOUR</string>
  </dict>
  <key>WorkingDirectory</key><string>$DIR</string>
  <!-- 켜질 때/로그인할 때 한 번 + 매시 MIN분마다 확인. 오늘 이미 돌았으면 run.sh가 바로 끝낸다 -->
  <key>RunAtLoad</key><true/>
  <key>StartCalendarInterval</key><array>
    <dict><key>Hour</key><integer>0</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>1</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>2</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>5</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>9</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>11</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>13</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>14</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>15</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>16</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>17</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>19</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>20</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>21</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>22</integer><key>Minute</key><integer>$MIN</integer></dict>
    <dict><key>Hour</key><integer>23</integer><key>Minute</key><integer>$MIN</integer></dict>
  </array>
  <key>StandardOutPath</key><string>$DIR/logs/run.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/run.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "등록 완료: 매일 ${HOUR}:${MIN} 이후 하루 한 번 실행"
echo "  (잠자기였으면 깨어날 때, 꺼져 있었으면 켜고 로그인할 때 실행)"
