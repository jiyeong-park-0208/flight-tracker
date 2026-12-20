#!/bin/bash
# Mac 최초 설정 (한 번만). ~/flight-tracker 에서 실행.
set -e
cd "$(dirname "$0")"
chmod +x *.sh

# 개인 설정만 남기기 (메일 주소 등). 공용 설정은 settings.json 이 담당.
python3 - <<'PY'
import json, os
keep = {}
if os.path.exists("config.json"):
    old = json.load(open("config.json"))
    for k in ("email", "send_email", "keychain_service"):
        if k in old: keep[k] = old[k]
json.dump(keep, open("config.json", "w"), ensure_ascii=False, indent=2)
print("개인 설정:", keep)
PY

git config user.name "jiyeong-park-0208"
git config user.email "jiyeong-park-0208@users.noreply.github.com"
git config credential.helper osxkeychain
git config pull.rebase true

./install.sh

echo ""
echo "GitHub 첫 업로드를 시험합니다. 로그인 정보를 물으면:"
echo "  Username: jiyeong-park-0208"
echo "  Password: 토큰(github_pat_...)을 붙여넣으세요 (화면에 안 보이는 게 정상)"
echo ""
mkdir -p docs
[ -f reports/latest.html ] && cp reports/latest.html docs/index.html
git add docs/index.html
git commit -q -m "첫 리포트 업로드" || true
git push -u origin main
echo ""
echo "완료! GitHub 저장소 Settings > Pages 에서 main / docs 를 켜 주세요."
