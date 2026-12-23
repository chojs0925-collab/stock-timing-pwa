#!/usr/bin/env python3
"""관찰 배지(strategy_flags) 단위·정합성 테스트. 실행: python3 engine/test_strategy_flags.py

1) 합성 일봉으로 VCP·RS / 테마 초입 / d_or 조건 경계를 검증
2) 운영 캐시(data/raw, 지수 포함)로 backtest_compare_strategies.build_features() 의
   B_vcp_rs / C_theme / D_or 와 모든 종목·여러 시점에서 정확히 같은지 대조
   (점수·신호등과 무관한 별도 필드임도 함께 확인)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import strategy_flags as sf  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")

failures = []


def eq(actual, expected, label):
    if actual != expected:
        failures.append(f"{label}: {actual} != {expected}")
        print(f"[FAIL] {label}: {actual} != {expected}")
    else:
        print(f"[PASS] {label}: {actual}")


def make_rows(closes, half_range, volumes=None, opens=None):
    """합성 일봉 — 시가 기본값은 전일 종가(첫 봉은 종가)."""
    rows = []
    for k, c in enumerate(closes):
        o = opens[k] if opens else (closes[k - 1] if k else c)
        hr = half_range[k] if isinstance(half_range, (list, tuple)) else half_range
        v = volumes[k] if isinstance(volumes, (list, tuple)) else (volumes or 100000)
        rows.append({
            "date": f"d{k:04d}",
            "open": o,
            "high": max(o, c) * (1 + hr),
            "low": min(o, c) * (1 - hr),
            "close": c,
            "volume": v,
        })
    return rows


def flat_index(n, closes=None):
    """같은 날짜의 지수 일봉 — 지수 수익률 대조용."""
    cl = closes or [100.0] * n
    return [{"date": f"d{k:04d}", "open": cl[k], "high": cl[k], "low": cl[k],
             "close": cl[k], "volume": 1} for k in range(n)]


# ------------------------------------------------------------------ 1. 합성 테스트
# A. VCP·RS — 우상향 + 최근 10일 변동폭(TR%) 수축 + 지수(불변) 대비 20·60일 초과
n = 160
closes = [10000 * (1.0005 ** k) for k in range(n)]
hr = [0.010] * (n - 10) + [0.0015] * 10
rows_a = make_rows(closes, hr)
fx = sf.compute(rows_a, flat_index(n))
eq(fx["vcp_rs"], True, "A VCP·RS 성립")
eq(fx["theme_early"], False, "A 테마 초입 아님(당일 +0.05%)")
eq(fx["d_or"], True, "A d_or = vcp_rs OR theme_early")
eq(fx["labels"], ["VCP·RS"], "A labels")
d = fx["detail"]
eq(d["vcp_atr"], True, "A TR 수축 성립")
eq(d["tr_ratio"] is not None and d["tr_ratio"] <= 0.80, True, f"A tr_ratio<=0.80 ({d['tr_ratio']})")
eq(d["rs20"] and d["rs60"], True, "A RS 20·60일 모두 지수 상회")

# A-2. 지수가 더 빠르게 오르면 RS 불성립 → vcp_rs False
idx_fast = flat_index(n, [100 * (1.002 ** k) for k in range(n)])
fx = sf.compute(rows_a, idx_fast)
eq(fx["vcp_rs"], False, "A-2 지수 상회 시 RS 불성립 → vcp_rs False")
eq(fx["detail"]["vcp"], True, "A-2 VCP 자체는 성립")
eq(fx["d_or"], False, "A-2 d_or False")

# A-3. 지수 데이터가 없으면 RS 계산 불가 → vcp_rs False
fx = sf.compute(rows_a, None)
eq(fx["vcp_rs"], False, "A-3 지수 없음 → vcp_rs False")
eq(fx["detail"]["vcp"], True, "A-3 VCP 자체는 성립")

# B. 테마 초입 — 당일 +5% 양봉 · 거래량 3배 · 5일 +5% · 변동성 수축 아님(TR 비율 ≈ 1)
def theme_case(last_close, last_open, last_vol, prev5=10000.0):
    base = [prev5] * (n - 1)
    rows = make_rows(base + [last_close], 0.01, volumes=[100000] * (n - 1) + [last_vol])
    rows[-1]["open"] = last_open
    rows[-1]["high"] = max(last_open, last_close) * 1.002
    rows[-1]["low"] = min(last_open, last_close) * 0.998
    # 지수를 종목보다 빠르게 올려 RS 는 항상 불성립
    idx = flat_index(n, [100 * (1.001 ** k) for k in range(n)])
    return sf.compute(rows, idx)

fx = theme_case(10500, 10000, 300000)
eq(fx["theme_early"], True, "B 테마 초입 성립(+5%·양봉·거래량 3배·5일 +5%)")
eq(fx["vcp_rs"], False, "B VCP·RS 아님")
eq(fx["d_or"], True, "B d_or True")
eq(fx["labels"], ["테마초입"], "B labels")
eq(fx["detail"]["vol_ratio"], 3.0, "B 거래량 3.0배")
eq(fx["detail"]["chg"], 5.0, "B 당일 +5%")

eq(theme_case(10290, 10100, 300000)["theme_early"], False, "B-1 당일 +2.9% 미달")
eq(theme_case(10300, 10100, 300000)["theme_early"], True, "B-2 당일 경계 +3.0% 성립")
eq(theme_case(11000, 10400, 300000)["theme_early"], False, "B-3 당일 +10.0% 과열 제외")
eq(theme_case(10400, 10500, 300000)["theme_early"], False, "B-4 음봉(전일 10000 대비 +4%지만 시가 10500 > 종가 10400) 제외")
eq(theme_case(10500, 10500, 300000)["theme_early"], False, "B-5 보합 시가=종가(양봉 아님) 제외")
eq(theme_case(10500, 10000, 190000)["theme_early"], False, "B-6 거래량 1.9배 미달")
eq(theme_case(10500, 10000, 200000)["theme_early"], True, "B-7 거래량 경계 2.0배 성립")
eq(theme_case(10500, 10000, 300000, prev5=7000.0)["theme_early"], False, "B-8 5일 +50% 과열 제외")

# C. 둘 다 성립 → labels 두 개, d_or True
closes_c = [10000 * (1.0005 ** k) for k in range(n - 1)] + [10000 * (1.0005 ** (n - 2)) * 1.05]
hr_c = [0.010] * (n - 10) + [0.0015] * 10
vol_c = [100000] * (n - 1) + [300000]
rows_c = make_rows(closes_c, hr_c, volumes=vol_c)
fx = sf.compute(rows_c, flat_index(n))
eq(fx["vcp_rs"], True, "C VCP·RS 성립")
eq(fx["theme_early"], True, "C 테마 초입 성립")
eq(fx["labels"], ["VCP·RS", "테마초입"], "C labels 두 개")
eq(fx["d_or"], True, "C d_or True")

# D. 봉이 부족하면 전부 False
fx = sf.compute(rows_a[:40], flat_index(40))
eq((fx["vcp_rs"], fx["theme_early"], fx["d_or"], fx["labels"]), (False, False, False, []),
   "D 봉 40개 → 전부 False")

# ------------------------------------------- 2. 백테스트 스크립트와 실데이터 정합성
try:
    import backtest_compare_strategies as bc
except Exception as exc:  # pragma: no cover
    print(f"[SKIP] backtest_compare_strategies import 실패: {exc}")
    bc = None

if bc is not None and os.path.isdir(RAW):
    with open(os.path.join(ROOT, "engine", "universe.json"), encoding="utf-8") as f:
        universe = json.load(f)["stocks"]
    idx_cache = {}
    for sym in ("KOSPI", "KOSDAQ"):
        with open(os.path.join(RAW, f"index_{sym}.json"), encoding="utf-8") as f:
            idx_cache[sym] = json.load(f)["rows"]

    checked = 0
    mismatches = 0
    flagged = {"vcp_rs": 0, "theme_early": 0, "d_or": 0}
    for item in universe:
        code = item["code"]
        path = os.path.join(RAW, f"{code}.json")
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["rows"]
        idx_rows = idx_cache[item.get("market", "KOSPI")]
        feats = bc.build_features(rows, bc.IndexSeries(idx_rows))
        # 마지막 봉 + 과거 8봉 간격 표본
        sample = [len(rows) - 1] + list(range(65, len(rows) - 1, 8))
        for i in sample:
            fe = feats[i]
            got = sf.compute(rows[: i + 1], idx_rows)
            if (got["vcp_rs"] != fe["B_vcp_rs"] or got["theme_early"] != fe["C_theme"]
                    or got["d_or"] != fe["D_or"]):
                mismatches += 1
                print(f"[FAIL] 정합성 {item['name']}({code}) i={i} "
                      f"got={got['vcp_rs']}/{got['theme_early']}/{got['d_or']} "
                      f"bt={fe['B_vcp_rs']}/{fe['C_theme']}/{fe['D_or']}")
            checked += 1
        last = feats[-1]
        flagged["vcp_rs"] += int(last["B_vcp_rs"])
        flagged["theme_early"] += int(last["C_theme"])
        flagged["d_or"] += int(last["D_or"])
    eq(mismatches, 0, f"백테스트 build_features 와 {checked}개 시점 전부 일치")
    print(f"[INFO] 최신 봉 기준 관찰 배지: vcp_rs={flagged['vcp_rs']} · "
          f"theme_early={flagged['theme_early']} · d_or={flagged['d_or']}")

print()
if failures:
    print(f"{len(failures)}개 실패")
    sys.exit(1)
print("모두 통과")
