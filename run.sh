#!/bin/bash
# 매일 실행: (GitHub 연결 시) 최신 코드 받기 → 조회 → docs/data.json 게시 (화면은 docs/index.html)
# 전체를 { } 로 감싸서, git pull이 이 파일을 바꿔도 실행 중인 내용이 꼬이지 않게 한다.
{
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
# --auto: launchd가 부른 경우. 하루 한 번, AUTO_HOUR시 이후에만 실행한다.
AUTO=0
if [ "$1" = "--auto" ]; then AUTO=1; shift; fi
TODAY="$(date +%F)"
DONE="data/.done-$TODAY"
if [ $AUTO = 1 ]; then
  [ -f "$DONE" ] && exit 0                                   # 오늘 이미 완료
  [ "$(date +%H)" -lt "${AUTO_HOUR:-7}" ] && exit 0            # 아직 이른 시각
fi
# 동시에 두 번 돌지 않게 잠금. 잠금을 만든 프로세스가 이미 없으면(비정상 종료) 잠금을 치운다.
LOCK=".run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  OLDPID="$(cat "$LOCK/pid" 2>/dev/null)"
  if [ -n "$OLDPID" ] && kill -0 "$OLDPID" 2>/dev/null; then
    [ $AUTO = 1 ] && exit 0; echo "이미 실행 중입니다 (PID $OLDPID)."; exit 1
  fi
  rm -rf "$LOCK"; mkdir "$LOCK"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT
echo "===== $(date '+%F %T') 시작"
if [ -d .git ]; then
  # Mac은 코드를 고치지 않고 docs/ 데이터만 올리므로, 항상 GitHub 최신 상태에 맞춘다
  # (예전에 못 올린 데이터 커밋이나 꼬인 rebase가 있어도 여기서 정리된다. config.json·.venv·data/는 그대로)
  git rebase --abort >/dev/null 2>&1
  git fetch -q origin main && git reset -q --hard origin/main && echo "코드 최신화 완료" || echo "코드 받기 실패 (기존 코드로 진행)"
  uv pip install -q --python .venv/bin/python -r requirements.txt || true
fi
./.venv/bin/python tracker.py "$@"
status=$?
# 전체 기간을 정상 조회했으면 오늘 완료 표시 (시험용 --days 실행은 제외)
if [ $status = 0 ] && [[ " $* " != *" --days"* ]]; then mkdir -p data && touch "$DONE"; fi
# tracker.py가 docs/data.json 을 직접 게시한다. 남은 변경(통계 이력 등)이 있으면 마저 올린다.
if [ -d .git ] && [ -n "$(git status --porcelain docs)" ]; then
  git add docs && git commit -q -m "데이터 $(date +%F)" && \
    (git push -q || (git fetch -q origin main && (git rebase -q -X theirs origin/main || (git rebase --abort; false)) && git push -q)) \
    && echo "웹 데이터 게시 완료" || echo "웹 데이터 게시 실패"
fi
echo "===== $(date '+%F %T') 종료 ($status)"
exit $status
}
