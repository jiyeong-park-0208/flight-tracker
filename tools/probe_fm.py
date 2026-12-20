#!/usr/bin/env python3
"""실험: 상하이항공(FM) 편이 구글 응답에 언제 나타나는지 본다.

같은 조회(가는 편 이코노미)를 정해진 간격으로 반복하며, 응답에 담긴 편과 가격을 기록한다.
원본 응답(필터 전)을 그대로 보므로 항공사 필터의 영향이 없다.

실행: ./.venv/bin/python tools/probe_fm.py
"""
import datetime as dt
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker  # noqa: E402
from fast_flights import FlightQuery, Passengers, create_query, fetch_flights_html  # noqa: E402

OFFSETS = [0, 5, 30, 120, 300, 600]  # 첫 조회로부터 몇 초 뒤에 다시 볼지
today = dt.date.today()
DATES = [(today + dt.timedelta(days=d)).isoformat() for d in (7, 14)]


def one(date):
    q = create_query(flights=[FlightQuery(date=date, from_airport="GMP", to_airport="SHA")],
                     seat="economy", trip="one-way", passengers=Passengers(adults=1),
                     language="ko", currency="KRW", max_stops=0)
    html = fetch_flights_html(q)
    try:
        fl = tracker.parse_payload(html)
        return ", ".join(f"{f['number']} {f['price']:,}" for f in fl) or "(직항 없음)", "FM" in {f["carrier"] for f in fl}
    except Exception as e:
        return f"오류: {e}", False


rows = []
t0 = time.time()
for off in OFFSETS:
    wait = t0 + off - time.time()
    if wait > 0:
        time.sleep(wait)
    for date in DATES:
        text, fm = one(date)
        line = f"+{off:>3}초  {date}  FM {'있음' if fm else '없음'}  | {text}"
        print(line, flush=True)
        rows.append({"offset": off, "date": date, "fm": fm, "flights": text, "at": dt.datetime.now().isoformat(timespec="seconds")})
        time.sleep(3)

out = Path(__file__).resolve().parent.parent / "data" / f"probe-{dt.datetime.now():%Y%m%d-%H%M}.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"\n저장: {out}")
