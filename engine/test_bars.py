#!/usr/bin/env python3
"""주봉·월봉 집계(engine/bars.py) 단위 테스트. 실행: python3 engine/test_bars.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bars  # noqa: E402

failures = []


def eq(actual, expected, label):
    if actual != expected:
        failures.append(f"{label}: {actual} != {expected}")
        print(f"[FAIL] {label}: {actual} != {expected}")
    else:
        print(f"[PASS] {label}: {actual}")


def ok(cond, label, detail=""):
    if not cond:
        failures.append(f"{label}: {detail}")
        print(f"[FAIL] {label}: {detail}")
    else:
        print(f"[PASS] {label}: {detail}")


def row(day, o, h, l, c, v):
    return {"date": day, "open": o, "high": h, "low": l, "close": c, "volume": v}


# 2026-11-27(금) + 11-30(월)~12-04(금) 한 주 + 그 다음 주(12-07~12-11, 12-14~12-18, 12-21~12-24)
rows = [
    # 11월 마지막 주 — 금요일 11-27 만 거래 (11-30 월요일은 다음 주)
    row("2026-11-27", 10000, 10500, 9900, 10400, 1000),
    # 11-30~12-04 한 주 (월~금)
    row("2026-11-30", 10400, 10600, 10300, 10500, 500),
    row("2026-12-01", 10500, 10800, 10300, 10700, 1200),
    row("2026-12-02", 10700, 10900, 10600, 10800, 1300),
    row("2026-12-03", 10800, 11000, 10500, 10600, 1100),
    row("2026-12-04", 10600, 10700, 10200, 10300, 900),
    # 12월 둘째 주 — 월~금 (12-07~12-11)
    row("2026-12-07", 10300, 10400, 10000, 10100, 800),
    row("2026-12-08", 10100, 10300, 10000, 10200, 850),
    row("2026-12-09", 10200, 10600, 10100, 10500, 950),
    row("2026-12-10", 10500, 11200, 10400, 11100, 1400),
    row("2026-12-11", 11100, 11300, 10900, 11200, 1500),
    # 12월 셋째 주 — 월~금 (12-14~12-18)
    row("2026-12-14", 11200, 11400, 11000, 11100, 1000),
    row("2026-12-15", 11100, 11500, 11000, 11400, 1100),
    row("2026-12-16", 11400, 11600, 11300, 11500, 1200),
    row("2026-12-17", 11500, 11500, 11100, 11200, 1300),
    row("2026-12-18", 11200, 11300, 10900, 11000, 1400),
    # 12월 넷째 주 — 월~목 (12-21~12-24) · 12-25 휴장
    row("2026-12-21", 11000, 11200, 10900, 11100, 900),
    row("2026-12-22", 11100, 11300, 11000, 11200, 950),
    row("2026-12-23", 11200, 11400, 11100, 11300, 1000),
    row("2026-12-24", 11300, 11800, 11200, 11700, 2000),
]

# ---- 일봉: 그대로 [date, o, h, l, c, v] --------------------------------
d = bars.aggregate(rows, "d")
eq(len(d), len(rows), "일봉 집계 개수 = 원본 행 수")
eq(d[0], ["2026-11-27", 10000, 10500, 9900, 10400, 1000], "일봉 첫 행(숫자 변환)")
eq(d[-1], ["2026-12-24", 11300, 11800, 11200, 11700, 2000], "일봉 마지막 행")

# ---- 주봉: 월요일 시작 ISO 주, 시가=첫날, 고가=최고, 저가=최저, 종가=마지막, 거래량=합 ----
w = bars.aggregate(rows, "w")
eq(len(w), 5, "주봉 개수(11-27 · 11-30~12-04 · 12-07~11 · 12-14~18 · 12-21~24)")
eq(w[0], ["2026-11-27", 10000, 10500, 9900, 10400, 1000], "11-27 주(하루)")
eq(w[1], ["2026-12-04", 10400, 11000, 10200, 10300, 500 + 1200 + 1300 + 1100 + 900], "11-30~12-04 주봉 OHLCV(월요일 시작)")
eq(w[2], ["2026-12-11", 10300, 11300, 10000, 11200, 800 + 850 + 950 + 1400 + 1500], "12-07~11 주봉 OHLCV")
eq(w[3], ["2026-12-18", 11200, 11600, 10900, 11000, 1000 + 1100 + 1200 + 1300 + 1400], "12-14~18 주봉 OHLCV")
eq(w[4], ["2026-12-24", 11000, 11800, 10900, 11700, 900 + 950 + 1000 + 2000], "12-21~24 주봉 OHLCV(휴장 주)")
ok(all(w[i][0] < w[i + 1][0] for i in range(len(w) - 1)), "주봉 날짜 오래된 순(그 주 마지막 거래일)")

# ---- 월봉: 달력 월, 연도 경계 포함 --------------------------------------
m = bars.aggregate(rows, "m")
eq(len(m), 2, "월봉 개수(2026-11 · 2026-12)")
eq(m[0], ["2026-11-30", 10000, 10600, 9900, 10500, 1500], "11월 월봉(11-27·11-30)")
eq(m[1], ["2026-12-24", 10500, 11800, 10000, 11700, sum(r["volume"] for r in rows[2:])], "12월 월봉 OHLCV")

# 연도 경계 — ISO 주는 해가 바뀌어도 한 주로 묶고, 월봉은 12월/1월로 나눈다
ybound = [
    row("2025-12-29", 100, 110, 95, 105, 10),   # 월 (2026-W01)
    row("2025-12-30", 105, 120, 104, 118, 20),  # 화
    row("2025-12-31", 118, 119, 110, 112, 30),  # 수
    row("2026-01-02", 112, 115, 108, 114, 40),  # 금 (같은 ISO 주 2026-W01)
    row("2026-01-05", 114, 130, 113, 128, 50),  # 다음 주
]
yw = bars.aggregate(ybound, "w")
eq(len(yw), 2, "연도 경계 주봉: 12-29~01-02 한 주로 묶음")
eq(yw[0], ["2026-01-02", 100, 120, 95, 114, 100], "연도 경계 주봉 OHLCV")
ym = bars.aggregate(ybound, "m")
eq([r[0] for r in ym], ["2025-12-31", "2026-01-05"], "월봉은 달력 월 경계로 나눔")

# ---- 입력 방어 ----------------------------------------------------------
eq(bars.aggregate([], "w"), [], "빈 입력 → 빈 목록")
eq(bars.aggregate([{"date": "bad", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}], "w"), [],
   "날짜 형식이 틀린 행은 건너뜀")
unsorted = list(reversed(rows))
eq(bars.aggregate(unsorted, "w"), w, "입력이 최신순이어도 날짜순으로 정렬해 집계")
try:
    bars.aggregate(rows, "x")
    ok(False, "알 수 없는 period 는 ValueError", "")
except ValueError:
    ok(True, "알 수 없는 period 는 ValueError", "ValueError")
# 반올림: 소수 가격은 2자리까지 유지, 정수는 int
mixed = [row("2026-12-21", 1000.5, 1010.25, 999.75, 1005.5, 10), row("2026-12-22", 1005.5, 1020.0, 1000.0, 1010.0, 20)]
eq(bars.aggregate(mixed, "d")[0], ["2026-12-21", 1000.5, 1010.25, 999.75, 1005.5, 10], "소수 가격 보존(2자리)")

# ---- build_series / build_payload ---------------------------------------
series = bars.build_series(rows)
eq(sorted(series.keys()), ["d", "m", "w"], "build_series 키 d·w·m")
eq(len(series["d"]), 20, "build_series 일봉 20개")
eq((len(series["d"]), len(series["w"]), len(series["m"])), (20, 5, 2), "build_series 길이")
short = bars.build_series(rows, daily_limit=5)
eq(len(short["d"]), 5, "daily_limit 로 일봉을 최근 N개로 자름")
eq(short["d"][-1][0], "2026-12-24", "daily_limit — 가장 최근 일봉까지 유지")

payload = bars.build_payload({"AAA": rows, "BBB": [], "CCC": rows[:3]}, "2026-12-24", "2026-12-27T20:00:00+09:00")
eq((payload["count"], sorted(payload["series"].keys())), (2, ["AAA", "CCC"]), "build_payload — 빈 종목 제외")
eq(payload["market_date"], "2026-12-24", "build_payload market_date")
eq(len(payload["series"]["AAA"]["w"]), 5, "build_payload 종목별 주봉")

# ---- summarize -----------------------------------------------------------
sm = bars.summarize(w)
eq((sm["bars"], sm["start"], sm["end"]), (5, "2026-11-27", "2026-12-24"), "summarize 기간")
eq(sm["change_pct"], round((11700 / 10000 - 1) * 100, 2), "summarize 수익률 = 마지막 종가 / 첫 시가")
eq((sm["high"], sm["low"]), (11800, 9900), "summarize 최고·최저")
eq(bars.summarize([]), None, "summarize 빈 목록 → None")

# ---- 실제 캐시 일봉(있으면)으로 교차 확인 --------------------------------
raw_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raw", "005930.json")
if os.path.exists(raw_path):
    import json
    raw_rows = json.load(open(raw_path, encoding="utf-8"))["rows"]
    real = bars.build_series(raw_rows)
    ok(len(real["w"]) < len(real["d"]) and len(real["m"]) < len(real["w"]),
       "실제 일봉 005930 — 일 > 주 > 월 개수", f"일 {len(real['d'])} · 주 {len(real['w'])} · 월 {len(real['m'])}")
    ok(real["d"][-1][4] == int(raw_rows[-1]["close"]), "실제 일봉 마지막 종가 = raw 종가",
       f"{real['d'][-1][4]} vs {int(raw_rows[-1]['close'])}")
    ok(real["m"][-1][0] == raw_rows[-1]["date"], "월봉 마지막 날짜 = 최근 거래일", real["m"][-1][0])
    ok(sum(r[5] for r in real["m"]) == sum(r[5] for r in real["d"]), "월봉 거래량 합 = 일봉 거래량 합",
       f"{sum(r[5] for r in real['m'])}")

print()
if failures:
    print(f"[FAIL] {len(failures)}건 실패")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("전체 통과")
