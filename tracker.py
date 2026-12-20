#!/usr/bin/env python3
"""김포(GMP) ↔ 상하이 홍차오(SHA) 편도 최저가 일일 리포트.

구글 플라이트에서 지정한 달의 날짜별·편별 편도 최저가(성인 1명)를
이코노미/비즈니스로 조회해 HTML 리포트를 만들고 Gmail로 보낸다.

사용법:
  python3 tracker.py              # 조회 + 리포트 저장 + 메일 발송
  python3 tracker.py --no-email   # 메일 없이 리포트만
  python3 tracker.py --days 2     # 앞의 2일만 (시험용)
"""

import argparse
import datetime as dt
import html
import json
import random
import smtplib
import subprocess
import sys
import time
import traceback
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

HERE = Path(__file__).resolve().parent
# settings.json: 공용 설정(GitHub에 올라감) / config.json: 개인 설정(메일 주소 등, Mac에만)
CONFIG = json.loads((HERE / "settings.json").read_text(encoding="utf-8"))
if (HERE / "config.json").exists():
    CONFIG.update(json.loads((HERE / "config.json").read_text(encoding="utf-8")))
DATA_DIR = HERE / "data"
REPORT_DIR = HERE / "reports"

ROUTES = [("GMP", "SHA", "가는 편 · 김포 → 홍차오"), ("SHA", "GMP", "오는 편 · 홍차오 → 김포")]
SEATS = [("economy", "이코노미"), ("business", "비즈니스")]
AIRLINE_NAMES = {"KE": "대한항공", "MU": "동방항공", "FM": "상하이항공", "OZ": "아시아나"}
WEEKDAYS = "월화수목금토일"


# ───────────────────────── 조회 ─────────────────────────

class CaptchaError(RuntimeError):
    pass


class EmptyResult(RuntimeError):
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
    started = time.time()
    last_pub = [0.0]

    def progress(ps, force=False):
        if not on_progress or (not force and time.time() - last_pub[0] < CONFIG.get("progress_publish_seconds", 300)):
            return
        last_pub[0] = time.time()
        snap = _finalize(result)
        snap["errors"] = []  # 진행 중에는 아직 안 돈 바퀴가 있으니 실패 표시는 최종에만
        elapsed = time.time() - started
        snap["progress"] = {"done": n, "total": total, "pass": ps + 1, "passes": passes,
                            "eta_min": round(elapsed / n * (total - n) / 60) if n else None,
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


# ───────────────────────── 리포트 ─────────────────────────

def won(v):
    return f"{v:,}"


def build_report(cur, prev):
    e = html.escape
    S = {  # 메일 클라이언트용 인라인 스타일
        "body": "margin:0;padding:24px;background:#f5f6f8;font-family:-apple-system,'Apple SD Gothic Neo','Malgun Gothic',sans-serif;color:#1d2330;",
        "wrap": "max-width:1280px;margin:0 auto;",
        "card": "background:#fff;border:1px solid #e3e6ec;border-radius:10px;padding:20px 22px;margin-bottom:20px;",
        "h2": "font-size:17px;margin:0 0 4px;",
        "sub": "font-size:12px;color:#6b7280;margin:0 0 14px;",
        "table": "border-collapse:collapse;font-size:12.5px;width:100%;",
        "th": "background:#f0f2f5;border:1px solid #e3e6ec;padding:6px 8px;font-weight:600;text-align:center;white-space:nowrap;",
        "td": "border:1px solid #eceef2;padding:5px 8px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;",
        "date": "border:1px solid #eceef2;padding:5px 8px;text-align:left;white-space:nowrap;font-weight:600;",
    }
    prev_data = (prev or {}).get("data", {})

    def delta(key, date, number, price):
        try:
            old = next(f["price"] for f in prev_data[key][date]["flights"] if f["number"] == number)
        except (KeyError, StopIteration):
            return ""
        if price < old:
            return f'<span style="color:#0b7a3e;font-size:11px;"> ▼{won(old - price)}</span>'
        if price > old:
            return f'<span style="color:#c0392b;font-size:11px;"> ▲{won(price - old)}</span>'
        return ""

    # 상단 요약
    summary_rows = ""
    sections = ""
    for origin, dest, route_label in ROUTES:
        for seat, seat_label in SEATS:
            key = f"{origin}-{dest}-{seat}"
            days = cur["data"].get(key, {})
            all_f = [(date, f) for date, v in days.items() for f in v["flights"]]
            if all_f:
                bd, bf = min(all_f, key=lambda x: x[1]["price"])
                mdate = dt.date.fromisoformat(bd)
                best = (f'<b>{won(bf["price"])}원</b> · {mdate.month}/{mdate.day}({WEEKDAYS[mdate.weekday()]}) '
                        f'{e(bf["number"])} {bf["dep"]}')
            else:
                best = '<span style="color:#9ca3af;">결과 없음</span>'
            summary_rows += (f'<tr><td style="{S["date"]}">{route_label}</td><td style="{S["date"]}">{seat_label}</td>'
                             f'<td style="{S["td"]}text-align:left;">{best}</td></tr>')

            # 편 목록 (열): 항공사 순서 → 출발시각
            order = {c: i for i, c in enumerate(CONFIG["carriers"])}
            cols = {}
            for _, f in all_f:
                cols.setdefault(f["number"], f)
            cols = sorted(cols.values(), key=lambda f: (order.get(f["carrier"], 99), f["dep"]))
            period_min = min((f["price"] for _, f in all_f), default=None)

            head = "".join(
                f'<th style="{S["th"]}">{e(AIRLINE_NAMES.get(c["carrier"], c["carrier"]))}<br>'
                f'<span style="font-weight:400;color:#4b5563;">{e(c["number"])}<br>{c["dep"]}→{c["arr"]}</span></th>'
                for c in cols)
            body = ""
            for date in sorted(days):
                v = days[date]
                d = dt.date.fromisoformat(date)
                wd = WEEKDAYS[d.weekday()]
                wcolor = "#c0392b" if d.weekday() == 6 else "#2563eb" if d.weekday() == 5 else "#1d2330"
                link = v.get("url")
                label = f'{d.month}/{d.day} <span style="color:{wcolor};">({wd})</span>'
                if link:
                    label = f'<a href="{e(link)}" style="color:inherit;text-decoration:none;">{label}</a>'
                by_num = {f["number"]: f for f in v["flights"]}
                day_min = min((f["price"] for f in v["flights"]), default=None)
                cells = ""
                for c in cols:
                    f = by_num.get(c["number"])
                    if not f:
                        cells += f'<td style="{S["td"]}color:#c4c8d0;">–</td>'
                        continue
                    style = S["td"]
                    if f["price"] == period_min:
                        style += "background:#d9f2e3;font-weight:700;"
                    elif f["price"] == day_min:
                        style += "background:#eef8f1;font-weight:600;"
                    cells += f'<td style="{style}">{won(f["price"])}{delta(key, date, f["number"], f["price"])}</td>'
                if v.get("error"):
                    day_cell = '<span style="color:#c0392b;">조회 실패</span>'
                elif day_min is None:
                    day_cell = '<span style="color:#9ca3af;">없음</span>'
                else:
                    day_cell = f"<b>{won(day_min)}</b>"
                body += (f'<tr><td style="{S["date"]}">{label}</td>'
                         f'<td style="{S["td"]}background:#fafbfc;">{day_cell}</td>{cells}</tr>')

            sections += f'''
<div style="{S["card"]}">
  <h2 style="{S["h2"]}">{route_label} — {seat_label}</h2>
  <p style="{S["sub"]}">편도 · 성인 1명 · 원화 · 직항. 진한 초록 = 기간 최저가, 연한 초록 = 그날 최저가. ▼▲ = 어제 대비. 날짜를 누르면 구글 플라이트 검색이 열립니다.</p>
  <div style="overflow-x:auto;">
  <table style="{S["table"]}">
    <tr><th style="{S["th"]}">날짜</th><th style="{S["th"]}">그날 최저</th>{head}</tr>
    {body}
  </table>
  </div>
</div>'''

    all_dates = sorted({d for b in cur["data"].values() for d in b})
    def md(iso):
        x = dt.date.fromisoformat(iso)
        return f"{x.month}/{x.day}({WEEKDAYS[x.weekday()]})"
    period = f"{md(all_dates[0])} ~ {md(all_dates[-1])} · {len(all_dates)}일" if all_dates else ""
    st = cur.get("stats")
    stats_line = ""
    if st:
        stats_line = ('<p style="font-size:11px;color:#9ca3af;text-align:center;line-height:1.7;">조회 통계<br>'
                      + "<br>".join(e(l) for l in stats_lines(st)) + "</p>")
    errors = ""
    progress_html = ""
    pg = cur.get("progress")
    if pg:
        pct = round(pg["done"] / pg["total"] * 100) if pg["total"] else 0
        eta = f' · 예상 남은 시간 약 {pg["eta_min"]}분' if pg.get("eta_min") is not None else ""
        note = ("아래 표는 지금까지 수집한 결과입니다. 아직 조회 전인 날짜·편은 비어 있고, "
                "2차 조회에서 상하이항공·동방항공 운임이 더 채워질 수 있습니다.")
        prev_link = ('<br><a href="previous.html" style="color:#2563eb;">어제 최종 리포트 보기</a>'
                     if (HERE / "docs" / "previous.html").exists() else "")
        progress_html = f'''<!--progress-->
<div style="{S["card"]}background:#f0fdf4;border-color:#bbf7d0;">
  <div style="font-size:15px;font-weight:700;margin-bottom:8px;">🟢 항공권 조회 중 · {pg["pass"]}/{pg["passes"]}차 조회</div>
  <div style="background:#e5e7eb;border-radius:6px;height:14px;overflow:hidden;max-width:520px;">
    <div style="background:#16a34a;height:14px;width:{pct}%;"></div></div>
  <div style="font-size:13px;margin-top:8px;"><b>{pct}%</b> · {pg["done"]} / {pg["total"]}건 조회 완료{eta}
    · {pg["updated"]} 기준 (5분마다 갱신, 새로고침 필요)</div>
  <p style="{S["sub"]}margin:8px 0 0;">{note}{prev_link}</p>
</div>'''
    if cur["errors"]:
        errors = (f'<div style="{S["card"]}border-color:#f3c2bd;"><b style="color:#c0392b;">조회 실패 {len(cur["errors"])}건</b>'
                  f'<p style="{S["sub"]}margin-top:6px;">구글이 일시적으로 막았을 수 있습니다. 내일 다시 시도합니다.</p></div>')

    return f'''<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>김포↔홍차오 편도 최저가</title></head>
<body style="{S["body"]}"><div style="{S["wrap"]}">
{progress_html}
<div style="{S["card"]}">
  <h1 style="font-size:20px;margin:0 0 4px;">김포 ↔ 상하이 홍차오 편도 최저가</h1>
  <p style="font-size:15px;font-weight:600;margin:0 0 6px;">{period}</p>
  <p style="{S["sub"]}">조회 {cur["fetched_at"].replace("T", " ")} · 출처: 구글 플라이트 (항공사 직판·여행사 중 최저가) ·
  대상: {", ".join(AIRLINE_NAMES.get(c, c) for c in CONFIG["carriers"])}</p>
  <table style="{S["table"]}max-width:720px;">
    <tr><th style="{S["th"]}">구간</th><th style="{S["th"]}">좌석</th><th style="{S["th"]}">기간 최저가</th></tr>
    {summary_rows}
  </table>
</div>
{errors}
{sections}
{stats_line}
<p style="font-size:11px;color:#9ca3af;text-align:center;">가격은 조회 시점 기준이며 실제 예약 시 달라질 수 있습니다.</p>
</div></body></html>'''


# ───────────────────────── 메일 ─────────────────────────

def keychain_password(service, account):
    return subprocess.run(
        ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True, text=True, check=True).stdout.strip()


def send_mail(subject, body_html):
    addr = CONFIG["email"]
    pw = keychain_password(CONFIG.get("keychain_service", "flight-tracker-gmail"), addr)
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, addr, addr
    msg.attach(MIMEText("HTML 메일입니다. PC 메일 화면에서 확인하세요.", "plain", "utf-8"))
    msg.attach(MIMEText(body_html, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(addr, pw)
        s.send_message(msg)


def publish(report_html, message):
    """리포트를 docs/index.html에 쓰고, GitHub 저장소면 바로 올린다 (중간 리포트용)."""
    (REPORT_DIR / "latest.html").write_text(report_html, encoding="utf-8")
    (HERE / "docs").mkdir(exist_ok=True)
    (HERE / "docs" / "index.html").write_text(report_html, encoding="utf-8")
    if (HERE / ".git").exists():
        r = subprocess.run(
            f'git add docs && git commit -q -m "{message} $(date +%F)" && git push -q',
            shell=True, cwd=HERE, capture_output=True, text=True)
        print(f"{message} 게시 완료" if r.returncode == 0 else f"{message} 게시 실패: {r.stderr.strip()[:200]}", flush=True)


# ───────────────────────── 실행 ─────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-email", action="store_true")
    ap.add_argument("--days", help="앞의 N일만 조회 (시험용). 예: 2")
    ap.add_argument("--render-only", help="저장된 JSON으로 리포트만 다시 만들기")
    a = ap.parse_args()

    dates = target_dates()
    if a.days:
        dates = dates[: int(a.days.split("-")[-1])]

    DATA_DIR.mkdir(exist_ok=True)
    REPORT_DIR.mkdir(exist_ok=True)
    today = dt.date.today().isoformat()

    if a.render_only:
        cur = json.loads(Path(a.render_only).read_text(encoding="utf-8"))
        prev = None
    else:
        prev_files = sorted(p for p in DATA_DIR.glob("*.json") if p.stem < today)
        prev = json.loads(prev_files[-1].read_text(encoding="utf-8")) if prev_files else None
        idx = HERE / "docs" / "index.html"
        if not a.days and idx.exists() and "<!--progress-->" not in idx.read_text(encoding="utf-8"):
            (HERE / "docs" / "previous.html").write_text(idx.read_text(encoding="utf-8"), encoding="utf-8")
        cur = collect(dates, on_progress=lambda r: publish(build_report(r, prev), "진행 상황"))
        (DATA_DIR / f"{today}.json").write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")

    report = build_report(cur, prev)
    if not a.render_only and cur.get("stats"):
        with open(HERE / "docs" / "stats-history.jsonl", "a", encoding="utf-8") as fh:
            st = {k: v for k, v in cur["stats"].items() if k != "details"}
            fh.write(json.dumps({"date": today, "days": len(dates), **st}, ensure_ascii=False) + "\n")
    out = REPORT_DIR / f"{today}.html"
    out.write_text(report, encoding="utf-8")
    (REPORT_DIR / "latest.html").write_text(report, encoding="utf-8")
    print(f"리포트: {out}")

    if not a.no_email and CONFIG.get("send_email", True):
        mins = []
        for k in ("GMP-SHA-economy", "SHA-GMP-economy"):
            ps = [f["price"] for v in cur["data"].get(k, {}).values() for f in v["flights"]]
            mins.append(won(min(ps)) if ps else "-")
        subject = f"[항공권] 김포↔홍차오 {CONFIG.get('days', 30)}일 최저가 · 가는편 {mins[0]}원 / 오는편 {mins[1]}원 ({today})"
        send_mail(subject, report)
        print("메일 발송 완료")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
