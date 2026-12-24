#!/usr/bin/env python3
"""거시 방어 프레임(engine/macro.py) 단위 테스트. 실행: python3 engine/test_macro.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import macro  # noqa: E402

failures = []


def eq(actual, expected, label):
    if actual != expected:
        failures.append(f"{label}: {actual} != {expected}")
        print(f"[FAIL] {label}: {actual} != {expected}")
    else:
        print(f"[PASS] {label}: {actual}")


# --- 지표별 한 줄 해석 ---------------------------------------------------
v = macro.vix_item(14.82)
eq((v["tone"], "안정적" in v["line"], v["label"]), ("green", True, "VIX(시장 불안 지수)"), "VIX 14.8 = 안정")
eq(macro.vix_item(23.0)["tone"], "red", "VIX 22↑ = 불안(빨강)")
eq("공포" in macro.vix_item(31.0)["line"], True, "VIX 30↑ 문구")
eq((macro.vix_item(None)["value"], macro.vix_item(None)["tone"]), (None, "na"), "VIX 값 없음 = 우아한 빈 값")

d = macro.dxy_item(106.06)
eq((d["tone"], "부담 구간" in d["line"], d["label"]), ("red", True, "달러인덱스(달러 강도)"), "달러 106↑ = 부담 구간")
eq(macro.dxy_item(103.0)["tone"], "green", "달러 103 = 여유")

u = macro.us10y_item(5.028)
eq((u["tone"], "기술주·성장주에 불리" in u["line"], u["unit"]), ("red", True, "%"), "미 10년물 5.0%↑ = 기술주 불리")
eq(macro.us10y_item(4.2)["tone"], "green", "미 10년물 4.2% = 우호적")

# --- 경고(탈출) 0~4 단계 -------------------------------------------------
w = macro.warning_level(14.82, 106.06, 5.028, kospi_below_ma5=False, kosdaq_below_ma5=True)
eq((w["level"], w["label"]), (3, "방어"), "현재 조합(코스닥↓·달러106↑·금리5%↑) = 3 방어")
eq(macro.warning_level(15.0, 100.0, 4.0, False, False)["level"], 0, "모두 정상 = 0")
eq(macro.warning_level(None, None, None, True, True)["level"], 2, "지표 없음 — 지수 5일선만으로 계산")
eq(macro.warning_level(31.0, 107.0, 5.2, True, True)["level"], 4, "위험 과다 = 4 상한")
eq(len(w["reasons"]), 3, "경고 사유 3줄")

# --- 회복 0~3 단계 -------------------------------------------------------
r = macro.recovery_level(14.82, kospi_above_ma5=True, kosdaq_above_ma5=False)
eq((r["level"], r["label"]), (2, "부분 회복"), "코스피 5일선 위 + VIX 18 미만 = 2")
eq(macro.recovery_level(20.0, True, True)["level"], 2, "VIX 20은 회복 조건 아님")
eq(macro.recovery_level(10.0, True, True)["level"], 3, "세 조건 모두 = 3")
eq(macro.recovery_level(25.0, False, False)["level"], 0, "아무 조건도 없음 = 0")

# --- 결론 배너 -----------------------------------------------------------
c = macro.conclusion(w, r, ["코스닥"], checked=True)
eq((c["title"], c["tone"]), ("지금은 현금을 아끼고 지켜볼 때예요", "red"), "3단계 결론 배너")
eq("코스닥이 5일선 아래" in c["detail"], True, "결론 상세에 코스닥 5일선 언급")
c2 = macro.conclusion(macro.warning_level(15.0, 102.0, 4.0, False, True),
                      macro.recovery_level(15.0, True, False), ["코스닥"], checked=True)
eq(("쉬어 가세요" in c2["title"], c2["tone"]), (True, "amber"), "지수만 막힌 경우 = 신규 매수 쉬어가기")
c3 = macro.conclusion(macro.warning_level(15.0, 102.0, 4.0, False, False),
                      macro.recovery_level(15.0, True, True), [], checked=True)
eq(c3["tone"], "green", "평온 = 초록")

# --- Yahoo chart 파싱 ----------------------------------------------------
payload = {"chart": {"result": [{
    "meta": {"gmtoffset": -21600},
    "timestamp": [1798012800, 1798099200],
    "indicators": {"quote": [{"close": [15.68, 14.82]}]},
}]}}
parsed = macro._parse_chart(payload)
eq((parsed["value"], parsed["prev"], parsed["date"]), (14.82, 15.68, "2026-12-24"), "Yahoo chart 파싱(거래소 시간대 날짜)")
eq(macro._parse_chart({"chart": {"result": []}}), None, "빈 응답 → None")
eq(macro._parse_chart({"chart": {"result": [{"meta": {}, "timestamp": [1], "indicators": {"quote": [{"close": [None]}]}}]}}), None,
   "값이 전부 None → None")

# --- 실패 폴백: 캐시 없음 → 값 None, checked False (예외 없음) ------------
_orig_fetch, _orig_cache = macro.fetch_one, macro.CACHE_PATH
try:
    with tempfile.TemporaryDirectory() as tmp:
        macro.CACHE_PATH = os.path.join(tmp, "macro.json")
        macro.fetch_one = lambda *a, **k: None
        values, meta = macro.collect(offline=False)
        eq((meta["checked"], values["vix"]["value"]), (False, None), "조회 실패 + 캐시 없음 = 우아한 빈 값")
        rep = macro.build_report({"kospi": {"allow_new_buy": True}, "kosdaq": {"allow_new_buy": False}}, offline=False)
        eq((rep["checked"], rep["warning"]["level"], rep["conclusion"]["tone"]), (False, 1, "amber"),
           "지표 실패 시에도 지수만으로 보고서 생성(죽지 않음)")

        # 캐시가 있으면 실패 시 캐시로 폴백
        with open(macro.CACHE_PATH, "w", encoding="utf-8") as f:
            f.write('{"values": {"vix": {"value": 21.0, "date": "2026-12-23", "prev": 20.0, "prev_date": "2026-12-22"},'
                    ' "dxy": {"value": 105.0, "date": "2026-12-23", "prev": 105.5, "prev_date": "2026-12-22"},'
                    ' "us10y": {"value": 4.9, "date": "2026-12-23", "prev": 4.8, "prev_date": "2026-12-22"}}}')
        values, meta = macro.collect(offline=False)
        eq((meta["checked"], meta["from_cache"], values["vix"]["value"], values["vix"]["from_cache"]),
           (True, True, 21.0, True), "조회 실패 → 직전 캐시 폴백")
        values_off, meta_off = macro.collect(offline=True)
        eq((values_off["us10y"]["from_cache"], meta_off["fetched_ok"]), (True, 0), "오프라인은 캐시만 사용")
finally:
    macro.fetch_one, macro.CACHE_PATH = _orig_fetch, _orig_cache

print()
if failures:
    print(f"[FAIL] {len(failures)}건 실패")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("전체 통과")
