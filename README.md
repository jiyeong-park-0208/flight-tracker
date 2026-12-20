# 김포 ↔ 상하이 홍차오 편도 최저가 트래커

구글 플라이트에서 실행일 다음 날부터 30일(`settings.json`의 `start_offset_days`, `days`)의 날짜별·편별 편도 최저가를
대한항공·동방항공·상하이항공, 이코노미/비즈니스로 조회해 매일 갱신한다.

- 리포트: `docs/index.html` (GitHub Pages로 게시)
- 매일 실행: Mac의 launchd → `run.sh` (최신 코드 받기 → 조회 → 게시)
- 공용 설정: `settings.json` / 개인 설정(메일 주소): Mac의 `config.json` (저장소에 올리지 않음)

## 수동 실행
```bash
./.venv/bin/python tracker.py --days 2 --no-email     # 시험 조회
./run.sh                                               # 전체 실행 + 게시
```
