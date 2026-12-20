#!/bin/bash
# 매일 실행: (GitHub 연결 시) 최신 코드 받기 → 조회/리포트 → 웹페이지 갱신
# 전체를 { } 로 감싸서, git pull이 이 파일을 바꿔도 실행 중인 내용이 꼬이지 않게 한다.
{
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
echo "===== $(date '+%F %T') 시작"
if [ -d .git ]; then
  git pull --rebase -q && echo "코드 최신화 완료" || echo "코드 받기 실패 (기존 코드로 진행)"
  uv pip install -q --python .venv/bin/python -r requirements.txt || true
fi
./.venv/bin/python tracker.py "$@"
status=$?
if [ -d .git ] && [ -f reports/latest.html ]; then
  mkdir -p docs && cp reports/latest.html docs/index.html
  git add docs/index.html
  git commit -q -m "리포트 $(date +%F)" && git push -q && echo "웹페이지 갱신 완료" || echo "웹페이지 갱신 실패"
fi
echo "===== $(date '+%F %T') 종료 ($status)"
exit $status
}
