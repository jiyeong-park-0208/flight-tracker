# 김포 ↔ 상하이 홍차오 편도 최저가 트래커

구글 플라이트에서 실행일 다음 날부터 30일(`settings.json`의 `start_offset_days`, `days`)의
날짜별·편별 편도 최저가를 대한항공·동방항공·상하이항공, 이코노미/비즈니스로 조회한다.

- 웹 화면: https://jiyeong-park-0208.github.io/flight-tracker/
- 구조
  - `tracker.py` (Mac에서 실행): 조회 → `docs/data.json` 게시 (조회 중에도 진행 상황을 주기적으로 게시)
  - `docs/index.html`: `data.json`을 읽어 브라우저에서 화면을 그린다. **화면 수정은 이 파일만 고치면 바로 반영** (조회와 무관)
  - `docs/previous.json`: 어제 최종 결과 (어제 대비 ▼▲, '어제 결과 보기')
  - `docs/stats-history.jsonl`: 매일의 조회 통계 (2차 조회 효과 분석용)
- 매일 실행: Mac의 launchd → `run.sh --auto` (7시 이후 하루 한 번, 최신 코드 받기 → 조회 → 게시)

## 수동 실행
```bash
./.venv/bin/python tracker.py --days 2   # 시험 조회 (앞의 2일)
./run.sh                                 # 전체 실행
```
