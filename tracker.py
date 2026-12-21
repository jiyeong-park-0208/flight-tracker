#!/usr/bin/env python3
"""김포(GMP) ↔ 상하이 홍차오(SHA) 편도 최저가 수집기.

구글 플라이트에서 실행일 기준 30일의 날짜별·편별 편도 최저가(성인 1명)를
이코노미/비즈니스로 조회해 docs/data.json 에 쓴다.
화면은 docs/index.html 이 data.json 을 읽어 브라우저에서 그린다 (화면 수정은 조회와 무관).

사용법:
  python3 tracker.py              # 조회 → docs/data.json 갱신 (GitHub 저장소면 진행 중에도 게시)
  python3 tracker.py --days 2     # 앞의 2일만 (시험용)
"""

import argparse
import datetime as dt
import json
import random
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
# settings.json: 공용 설정(GitHub에 올라감) / config.json: Mac 전용 덮어쓰기(선택)
CONFIG = json.loads((HERE / "settings.json").read_text(encoding="utf-8"))
if (HERE / "config.json").exists():
    CONFIG.update(json.loads((HERE / "config.json").read_text(encoding="utf-8")))
DATA_DIR = HERE / "data"      # Mac에만 남는 날짜별 원본
DOCS = HERE / "docs"          # GitHub Pages로 공개되는 폴더

ROUTES = [("GMP", "SHA", "가는 편 · 김포 → 홍차오"), ("SHA", "GMP", "오는 편 · 홍차오 → 김포")]
SEATS = [("economy", "이코노미"), ("business", "비즈니스")]
AIRLINE_NAMES = {"KE": "대한항공", "MU": "동방항공", "FM": "상하이항공", "OZ": "아시아나"}
WEEKDAYS = "월화수목금토일"


# ───────────────────────── 조회 ─────────────────────────

class CaptchaError(RuntimeError):
    pass


class EmptyResult(RuntimeError):
    pass


class StaleRun(RuntimeError):
    pass


CAPTCHA_MARKERS = ("/sorry/index", "unusual traffic", "비정상적인 트래픽")
STATS = {"captcha": 0, "empty": 0, "other_errors": 0}

def _segment_number(seg, fallback_code):
    """구간 데이터에서 편명(KE 819 등)을 최대한 꺼낸다. 형식이 바뀌면 None."""
    try:
        info = seg[22]
        if isinstance(info, list) and isinstance(info[0], str) and info[1]:
            return f"{info[0]} {info[1]}"
    except (IndexError, TypeError):
        pass
    return None


def _hhmm(v):
    v = [*(v or []), None, None]
    return f"{v[0] or 0:02d}:{v[1] or 0:02d}"


def parse_payload(page_html):
    """구글 플라이트 HTML에서 직항 편 목록을 뽑는다.

    반환: [{carrier, number, dep, arr, price}], 실패 시 예외.
    """
    from selectolax.lexbor import LexborHTMLParser

    if any(m in page_html for m in CAPTCHA_MARKERS):
        raise CaptchaError("CAPTCHA (구글이 자동 조회로 판단해 차단)")
    script = LexborHTMLParser(page_html).css_first(r"script.ds\:1")
    if script is None:
        raise RuntimeError("결과 데이터 없음 (페이지 구조 변경 가능성)")
    raw = script.text().split("data:", 1)[1].rsplit(",", 1)[0]
    if raw.endswith("errorHasStatus: true"):
        raise EmptyResult("빈 응답 (구글 오류 표시)")
    payload = json.loads(raw)

    found_block = False
    best = {}  # 편명 → 그 응답 안에서 가장 싼 항목
    # [2]: 추천 항공편, [3]: 기타 항공편 (둘 중 하나만 있을 수 있음)
    for idx in (2, 3):
        try:
            block = payload[idx][0]
        except (IndexError, TypeError):
            continue
        if not block:
            continue
        found_block = True
        for item in block:
            try:
                flight, price = item[0], item[1][0][1]
                segs = flight[2]
            except (IndexError, TypeError):
                continue
            if price is None or len(segs) != 1:  # 직항만
                continue
            seg = segs[0]
            carrier = flight[0]
            dep, arr = _hhmm(seg[8]), _hhmm(seg[10])
            number = _segment_number(seg, carrier) or f"{carrier} {dep}"
            f = {"carrier": carrier, "number": number, "dep": dep, "arr": arr, "price": int(price)}
            # 같은 편이 한 응답에 여러 번 나오면(판매처가 다르면 그럴 수 있다) 더 싼 쪽을 남긴다
            if number not in best or f["price"] < best[number]["price"]:
                best[number] = f
    if not found_block:
        raise EmptyResult("빈 응답 (항공편 목록 없음)")
    return sorted(best.values(), key=lambda f: f["dep"])


def fetch_one(date, origin, dest, seat):
    from fast_flights import FlightQuery, Passengers, create_query, fetch_flights_html

    q = create_query(
        flights=[FlightQuery(date=date, from_airport=origin, to_airport=dest)],
        seat=seat, trip="one-way", passengers=Passengers(adults=1),
        language="ko", currency="KRW", max_stops=0,
    )
    # 구글은 같은 조회에도 매번 일부 편·판매처를 빼고 줄 때가 있어서,
    # 여러 번 조회해 합치고 편마다 가장 싼 가격을 쓴다.
    merged, ok, last_err = {}, 0, None
    for i in range(CONFIG.get("fetches_per_query", 1)):
        for attempt in range(3):
            try:
                for f in parse_payload(fetch_flights_html(q)):
                    k = f["number"]
                    if k not in merged or f["price"] < merged[k]["price"]:
                        merged[k] = f
                ok += 1
                break
            except EmptyResult as e:
                STATS["empty"] += 1
                last_err = e
                break  # 같은 자리에서 바로 재시도해도 비슷하다. 다음 바퀴에 맡긴다
            except CaptchaError as e:
                STATS["captcha"] += 1
                last_err = e
                time.sleep(120 * (attempt + 1))
            except Exception as e:  # 네트워크 등
                STATS["other_errors"] += 1
                last_err = e
                time.sleep(20 * (attempt + 1))
        if i + 1 < CONFIG.get("fetches_per_query", 1):
            time.sleep(random.uniform(*CONFIG.get("delay_seconds", [4, 8])))
    if not ok:
        raise RuntimeError(str(last_err))
    return sorted(merged.values(), key=lambda f: f["dep"]), q.url()


def target_dates(today=None):
    """조회 날짜: 오늘 + start_offset_days 부터 days 일."""
    today = today or dt.date.today()
    start = today + dt.timedelta(days=CONFIG.get("start_offset_days", 1))
    return [(start + dt.timedelta(days=i)).isoformat() for i in range(CONFIG.get("days", 30))]


def _finalize(result):
    """수집 중인 결과를 저장·리포트용으로 정리한 사본을 만든다 (원본은 그대로)."""
    import copy
    out = copy.deepcopy(result)
    out["errors"] = []
    for key, bucket in out["data"].items():
        for date, slot in bucket.items():
            if not slot.pop("ok"):
                slot["error"] = slot.get("last_error", "조회 실패")
                out["errors"].append(f"{key} {date}: {slot['error']}")
            slot.pop("last_error", None)
            slot.pop("first", None)
    return out


def _pass_stats(result):
    """1차 결과와 최종 결과를 비교해 2차 이후 조회가 얼마나 보탬이 됐는지 계산한다."""
    st = {"slots": 0, "first_pass_flights": 0, "later_new": 0, "later_cheaper": 0,
          "later_max_drop": 0, "complete_then_cheaper": 0, "day_min_changed": 0,
          "by_carrier": {}, "by_seat": {}, "details": []}
    for key, bucket in result["data"].items():
        seat = key.rsplit("-", 1)[1]
        for date, slot in bucket.items():
            first = slot.get("first")
            if first is None:  # 1차에서 실패한 자리: 비교 불가
                continue
            st["slots"] += 1
            final = {f["number"]: f for f in slot["flights"]}
            st["first_pass_flights"] += len(first)
            new = [n for n in final if n not in first]
            cheaper = [n for n in final if n in first and final[n]["price"] < first[n]]
            st["later_new"] += len(new)
            st["later_cheaper"] += len(cheaper)
            if not new and cheaper:
                st["complete_then_cheaper"] += 1  # 1차에 편은 다 찾았는데 2차에 가격이 내려감
            for n in cheaper:
                st["later_max_drop"] = max(st["later_max_drop"], first[n] - final[n]["price"])
            m1 = min(first.values(), default=None)
            m2 = min((f["price"] for f in final.values()), default=None)
            if m2 is not None and (m1 is None or m2 < m1):
                st["day_min_changed"] += 1
                st["details"].append(f"{key} {date}: 그날 최저 {won(m1) if m1 else '없음'} → {won(m2)}")
            for n, f in final.items():
                for group, name in ((st["by_carrier"], f["carrier"]), (st["by_seat"], seat)):
                    g = group.setdefault(name, {"found": 0, "missed_first": 0})
                    g["found"] += 1
                    g["missed_first"] += n not in first
    return st


def collect(dates, on_progress=None):
    """조회 기간 전체를 passes번 돌고 결과를 합친다.

    구글은 중국 항공사(FM/MU) 운임을 늦게 붙이는 경우가 있어,
    한 바퀴 돈 뒤 다시 조회하면 빠졌던 편이 잡히는 일이 많다.
    같은 조회가 돌아오기까지 이미 10분 이상 걸리므로 바퀴 사이 대기는 기본 0.
    1차 결과를 따로 기억해 두었다가, 2차 이후가 얼마나 보탬이 됐는지 stats에 남긴다.
    on_progress(중간 결과)는 시작할 때, progress_publish_seconds마다, 바퀴가 끝날 때 불린다.
    조회 횟수는 늘지 않는다 (이미 모은 결과로 리포트만 다시 그린다).
    """
    carriers = set(CONFIG["carriers"])
    passes = CONFIG.get("passes", 2)
    result = {"fetched_at": dt.datetime.now().isoformat(timespec="minutes"), "data": {}, "errors": []}
    total = passes * len(dates) * len(ROUTES) * len(SEATS)
    n = 0
    start_day = dt.date.today()
    recent = []  # 최근 조회 완료 시각들 (남은 시간 계산용; 잠자기 시간이 끼지 않게 최근 속도만 본다)
    last_pub = [0.0]

    def progress(ps, force=False):
        if not on_progress or (not force and time.time() - last_pub[0] < CONFIG.get("progress_publish_seconds", 300)):
            return
        last_pub[0] = time.time()
        snap = _finalize(result)
        snap["errors"] = []  # 진행 중에는 아직 안 돈 바퀴가 있으니 실패 표시는 최종에만
        pace = None
        if len(recent) >= 2:
            gaps = [b - a for a, b in zip(recent, recent[1:]) if b - a < 600]  # 10분 넘는 공백(잠자기)은 제외
            pace = sum(gaps) / len(gaps) if gaps else None
        snap["progress"] = {"done": n, "total": total, "pass": ps + 1, "passes": passes,
                            "eta_min": round(pace * (total - n) / 60) if pace else None,
                            "updated": dt.datetime.now().strftime("%H:%M")}
        try:
            on_progress(snap)
        except Exception as e:
            print(f"진행 상황 게시 실패: {e}", flush=True)

    progress(0, force=True)
    for ps in range(passes):
        if ps and CONFIG.get("pass_gap_seconds", 0):
            time.sleep(CONFIG["pass_gap_seconds"])
        for origin, dest, _ in ROUTES:
            for seat, _ in SEATS:
                key = f"{origin}-{dest}-{seat}"
                bucket = result["data"].setdefault(key, {})
                for date in dates:
                    if dt.date.today() != start_day:
                        # Mac이 조회 도중 잠들었다가 다음 날 깨어난 경우: 기간이 하루 밀렸으니 중단하고 새로 돌게 한다
                        raise StaleRun("조회 도중 날짜가 바뀌어 중단합니다 (다음 실행에서 새 기간으로 다시 조회)")
                    n += 1
                    slot = bucket.setdefault(date, {"flights": [], "url": None, "ok": False})
                    try:
                        flights, url = fetch_one(date, origin, dest, seat)
                        flights = [f for f in flights if f["carrier"] in carriers]
                        slot["url"], slot["ok"] = url, True
                        if ps == 0:
                            slot["first"] = {f["number"]: f["price"] for f in flights}
                        have = {f["number"]: f for f in slot["flights"]}
                        for f in flights:
                            old = have.get(f["number"])
                            if old is None or f["price"] < old["price"]:
                                have[f["number"]] = f
                        slot["flights"] = sorted(have.values(), key=lambda f: f["dep"])
                        print(f"[{n}/{total}] {key} {date}: {len(slot['flights'])}편", flush=True)
                    except Exception as e:
                        print(f"[{n}/{total}] {key} {date}: 실패 {e}", flush=True)
                        slot["last_error"] = str(e)
                    recent.append(time.time())
                    del recent[:-30]
                    time.sleep(random.uniform(*CONFIG.get("delay_seconds", [4, 8])))
                    progress(ps)
        if ps + 1 < passes:
            progress(ps + 1, force=True)  # 1차 완료 직후 한 번 확실히 게시

    stats = _pass_stats(result) if passes > 1 else {}
    final = _finalize(result)
    stats.update(passes=passes, **STATS, final_failures=len(final["errors"]))
    final["stats"] = stats
    print("── 조회 통계 ──")
    for line in stats_lines(stats):
        print(line)
    return final


def stats_lines(st):
    if not st:
        return []
    lines = [f"{st['passes']}바퀴 · 빈 응답 {st['empty']} · CAPTCHA {st['captcha']} · 기타 오류 {st['other_errors']} · 최종 실패 {st['final_failures']}"]
    if "slots" in st:
        lines += [
            f"1차 발견 {st['first_pass_flights']}편 → 2차 이후 새로 발견 {st['later_new']}편, 가격 인하 {st['later_cheaper']}편 (최대 {won(st['later_max_drop'])}원)",
            f"1차에 편은 다 찾았는데 2차에 가격이 내려간 건 {st['complete_then_cheaper']} / 그날 최저가가 바뀐 건 {st['day_min_changed']} (비교 {st['slots']}건)",
            "1차 누락률 · 항공사: " + ", ".join(
                f"{AIRLINE_NAMES.get(c, c)} {g['missed_first']}/{g['found']}" for c, g in sorted(st["by_carrier"].items())),
            "1차 누락률 · 좌석: " + ", ".join(
                f"{dict(SEATS).get(c, c)} {g['missed_first']}/{g['found']}" for c, g in sorted(st["by_seat"].items())),
        ]
    return lines


# ───────────────────────── 게시 ─────────────────────────

def won(v):
    return f"{v:,}"


def site_payload(result, dates):
    """화면(docs/index.html)이 읽는 데이터."""
    return {
        "version": 1,
        "fetched_at": result["fetched_at"],
        "dates": dates,
        "carriers": CONFIG["carriers"],
        "data": result["data"],
        "errors": result.get("errors", []),
        "stats": result.get("stats"),
        "progress": result.get("progress"),
        "progress_publish_seconds": CONFIG.get("progress_publish_seconds", 300),
    }


def publish(payload, message):
    """docs/data.json 을 쓰고, GitHub 저장소면 바로 올린다."""
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if (HERE / ".git").exists():
        r = subprocess.run(
            f'git add docs && git commit -q -m "{message} $(date +%F)" && '
            # 그사이 화면·코드 수정이 올라와 있으면 그 위에 데이터 커밋을 얹어 다시 올린다
            f'(git push -q || (git fetch -q origin main && (git rebase -q -X theirs origin/main || (git rebase --abort; false)) && git push -q))',
            shell=True, cwd=HERE, capture_output=True, text=True)
        print(f"{message} 게시 완료" if r.returncode == 0 else f"{message} 게시 실패: {r.stderr.strip()[:200]}", flush=True)


# ───────────────────────── 실행 ─────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", help="앞의 N일만 조회 (시험용). 예: 2")
    ap.add_argument("--no-email", action="store_true", help="(예전 옵션, 무시됨)")
    a = ap.parse_args()

    dates = target_dates()
    if a.days:
        dates = dates[: int(a.days.split("-")[-1])]

    DATA_DIR.mkdir(exist_ok=True)
    DOCS.mkdir(exist_ok=True)
    today = dt.date.today().isoformat()

    # 어제 최종 결과를 보관 (화면의 '어제 대비'와 '어제 결과 보기'용)
    cur_file = DOCS / "data.json"
    if not a.days and cur_file.exists():
        try:
            old = json.loads(cur_file.read_text(encoding="utf-8"))
            if not old.get("progress") and old.get("fetched_at", "")[:10] < today:
                (DOCS / "previous.json").write_text(cur_file.read_text(encoding="utf-8"), encoding="utf-8")
        except (ValueError, OSError):
            pass

    try:
        cur = collect(dates, on_progress=lambda r: publish(site_payload(r, dates), "진행 상황"))
    except StaleRun as e:
        # 화면에 멈춘 진행 막대가 남지 않게, 마지막으로 완료된 결과로 되돌려 둔다
        print(e, flush=True)
        prev_file = DOCS / "previous.json"
        if prev_file.exists():
            (DOCS / "data.json").write_text(prev_file.read_text(encoding="utf-8"), encoding="utf-8")
            publish(json.loads(prev_file.read_text(encoding="utf-8")), "중단 · 마지막 완료 결과로 복원")
        sys.exit(2)
    (DATA_DIR / f"{today}.json").write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    if cur.get("stats") and not a.days:
        with open(DOCS / "stats-history.jsonl", "a", encoding="utf-8") as fh:
            st = {k: v for k, v in cur["stats"].items() if k != "details"}
            fh.write(json.dumps({"date": today, "days": len(dates), **st}, ensure_ascii=False) + "\n")
    publish(site_payload(cur, dates), "최종 결과")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
