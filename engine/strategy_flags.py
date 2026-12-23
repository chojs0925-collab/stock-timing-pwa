#!/usr/bin/env python3
"""관찰 배지(strategy_flags) — 백테스트에서 검증한 VCP·RS / 테마 초입 조건.

scratch/bt-compare/REPORT.md 의 B(VCP+RS)·C(테마 초입)·D-OR(둘 중 하나)를
`backtest_compare_strategies.py` 의 `build_features()` 와 **같은 식**으로 계산해
매일 분석 결과에 관찰 배지로만 붙인다.

- 점수(score)·신호등(signal)·추천픽(picks)·주문가(entry/target/stop)에는
  전혀 반영하지 않는다(비침습). 실시간 OOS 검증용 표시다.
- 조건(확정 기준):
  * vcp_rs     : VCP[최근 10일 평균 TR% ≤ 직전 50일 평균 × 0.80
                      또는 BB(20,2σ) 폭 ≤ 60일 중앙값 × 0.80 + 종가 ≥ BB 상단]
                 AND RS[20일·60일 수익률 모두 해당 지수(KOSPI/KOSDAQ) 수익률 상회]
  * theme_early: 당일 상승률 ≥ +3% 및 < +10% · 양봉(close > open)
                 · 거래량 ≥ 직전 20일 평균(당일 제외) × 2.0 · 최근 5일 수익률 < +40%
  * d_or       : vcp_rs 또는 theme_early 중 하나 이상

`python3 engine/test_strategy_flags.py` 로 검증한다.
"""
from __future__ import annotations

import bisect
import statistics

# ---------------------------------------------------- VCP / RS / 테마 파라미터
# backtest_compare_strategies.py 와 같은 값 — 한쪽만 바뀌면 백테스트와 어긋난다.
VCP_TR_WINDOW = 10        # 최근 변동성 창 (거래일)
VCP_TR_BASE = 50          # 직전 기준 창 (거래일)
VCP_TR_MAX_RATIO = 0.80   # 최근 10일 평균 TR% ≤ 직전 50일 평균 TR% × 0.80
VCP_BBW_LOOKBACK = 60     # BB 폭 중앙값 기준 창
VCP_BBW_MAX_RATIO = 0.80  # BB 폭 ≤ 60일 중앙값 × 0.80 이면 수축
RS_LOOKBACKS = (20, 60)   # 종목 수익률 > 해당 지수 수익률 (20일·60일 모두)

THEME_GAIN_MIN = 3.0      # 당일 상승률 하한 (%)
THEME_GAIN_MAX = 10.0     # 당일 상승률 상한 — 이상은 과열 제외 (%)
THEME_VOL_MIN = 2.0       # 거래량 ≥ 직전 20일 평균 × 2.0
THEME_RET5_MAX = 40.0     # 최근 5일 수익률 ≥ 40% 는 과열 제외

WARMUP = 65               # backtest build_features 와 같은 최소 봉 수

LABEL_VCP_RS = "VCP·RS"
LABEL_THEME_EARLY = "테마초입"

# signals.json params 에 기록할 사람이 읽는 규칙 요약
PARAMS = {
    "vcp": (
        f"최근 {VCP_TR_WINDOW}일 평균 TR% ≤ 직전 {VCP_TR_BASE}일 평균 × {VCP_TR_MAX_RATIO} "
        f"또는 BB(20,2σ) 폭 ≤ {VCP_BBW_LOOKBACK}일 중앙값 × {VCP_BBW_MAX_RATIO} + 종가 ≥ BB 상단"
    ),
    "rs": f"{RS_LOOKBACKS[0]}일·{RS_LOOKBACKS[1]}일 수익률 모두 해당 지수(KOSPI/KOSDAQ) 수익률 상회",
    "theme_early": (
        f"당일 상승률 ≥ +{THEME_GAIN_MIN:g}% 및 < +{THEME_GAIN_MAX:g}% · 양봉(close > open) · "
        f"거래량 ≥ 직전 20일 평균 × {THEME_VOL_MIN} · 최근 5일 수익률 < +{THEME_RET5_MAX:g}%"
    ),
    "d_or": "vcp_rs 또는 theme_early",
    "note": "관찰 배지 — 실시간 검증용, 점수·신호등·추천픽 미반영",
}


def _true_ranges(rows: list[dict]) -> list[float | None]:
    out: list[float | None] = [None]
    for k in range(1, len(rows)):
        high, low = rows[k]["high"], rows[k]["low"]
        prev = rows[k - 1]["close"]
        out.append(max(high - low, abs(high - prev), abs(low - prev)))
    return out


def _index_close(dates: list[str], closes: list[float], date: str) -> float | None:
    """해당 날짜 이하 마지막 지수 종가 (backtest IndexSeries.close_at 과 같은 방식)."""
    pos = bisect.bisect_right(dates, date) - 1
    return closes[pos] if pos >= 0 else None


def _index_ret(dates: list[str], closes: list[float], d0: str, d1: str) -> float | None:
    c0, c1 = _index_close(dates, closes, d0), _index_close(dates, closes, d1)
    if not c0 or c1 is None:
        return None
    return (c1 / c0 - 1) * 100


def _empty() -> dict:
    return {"vcp_rs": False, "theme_early": False, "d_or": False, "labels": [], "detail": None}


def compute(rows: list[dict], index_rows: list[dict] | None = None) -> dict:
    """마지막 봉(신호일 종가) 기준 관찰 배지.

    rows       : 오래된 순 일봉 — analyze.py 의 evaluate(rows) 와 같은 rows
    index_rows : 같은 시장 지수(KOSPI/KOSDAQ) 일봉 — 20·60일 RS 비교용.
                 없으면 RS 를 계산할 수 없어 vcp_rs 는 false 가 된다.
    """
    n = len(rows)
    if n < WARMUP:
        return _empty()

    closes = [float(r["close"]) for r in rows]
    opens = [float(r.get("open", r["close"])) for r in rows]
    vols = [float(r.get("volume") or 0) for r in rows]
    i = n - 1

    trs = _true_ranges(rows)
    tr_pct: list[float | None] = [None] * n
    for k in range(1, n):
        if trs[k] is not None and closes[k]:
            tr_pct[k] = trs[k] / closes[k] * 100

    # ---- VCP ① ATR(TR%) 수축: 최근 10일 평균 / 직전 50일 평균
    recent = tr_pct[i - VCP_TR_WINDOW + 1: i + 1]
    base = tr_pct[i - VCP_TR_WINDOW - VCP_TR_BASE + 1: i - VCP_TR_WINDOW + 1]
    tr_ratio = None
    if (
        i - VCP_TR_WINDOW - VCP_TR_BASE >= 0
        and all(x is not None for x in recent)
        and all(x is not None for x in base)
    ):
        b = sum(base) / len(base)
        tr_ratio = (sum(recent) / len(recent)) / b if b else None
    vcp_atr = bool(tr_ratio is not None and tr_ratio <= VCP_TR_MAX_RATIO)

    # ---- VCP ② BB(20,2σ) 폭 수축(60일 중앙값 대비) + 상단 돌파
    def _bb(k: int) -> tuple[float, float]:
        cl = closes[k - 19: k + 1]
        ma = sum(cl) / 20
        sd = statistics.pstdev(cl)
        return (4 * sd / ma if ma else 0.0), (ma + 2 * sd)

    bbw_i, bbu_i = _bb(i)
    widths = [_bb(k)[0] for k in range(max(19, i - VCP_BBW_LOOKBACK + 1), i + 1)]
    bbw_ratio = None
    if len(widths) >= 20 and statistics.median(widths) > 0:
        bbw_ratio = bbw_i / statistics.median(widths)
    bb_break = bool(
        bbw_ratio is not None and bbw_ratio <= VCP_BBW_MAX_RATIO and closes[i] >= bbu_i
    )
    vcp = bool(vcp_atr or bb_break)

    # ---- RS: 20일·60일 수익률 모두 해당 지수 수익률 상회
    close, prev = closes[i], closes[i - 1]
    ret20 = (close / closes[i - 20] - 1) * 100 if i >= 20 and closes[i - 20] else None
    ret60 = (close / closes[i - 60] - 1) * 100 if i >= 60 and closes[i - 60] else None
    dates = [str(r.get("date", "")) for r in (index_rows or [])]
    icloses = [float(r["close"]) for r in (index_rows or [])]
    iret20 = _index_ret(dates, icloses, rows[i - 20]["date"], rows[i]["date"]) if dates and i >= 20 else None
    iret60 = _index_ret(dates, icloses, rows[i - 60]["date"], rows[i]["date"]) if dates and i >= 60 else None
    rs20 = bool(ret20 is not None and iret20 is not None and ret20 > iret20)
    rs60 = bool(ret60 is not None and iret60 is not None and ret60 > iret60)
    rs = rs20 and rs60

    # ---- 테마 초입: 당일 +3% 이상 +10% 미만 · 양봉 · 거래량 2배 이상 · 5일 +40% 미만
    chg = (close / prev - 1) * 100 if prev else 0.0
    vol_avg = sum(vols[i - 20:i]) / 20 if i >= 20 else None
    vol_ratio = (vols[i] / vol_avg) if vol_avg else 0.0
    ret5 = (close / closes[i - 5] - 1) * 100 if i >= 5 and closes[i - 5] else None
    bull = close > opens[i]
    not_overheat = (chg < THEME_GAIN_MAX) and (ret5 is None or ret5 < THEME_RET5_MAX)
    theme_early = bool(chg >= THEME_GAIN_MIN and not_overheat and bull and vol_ratio >= THEME_VOL_MIN)

    vcp_rs = bool(vcp and rs)
    d_or = bool(vcp_rs or theme_early)
    labels: list[str] = []
    if vcp_rs:
        labels.append(LABEL_VCP_RS)
    if theme_early:
        labels.append(LABEL_THEME_EARLY)

    def _r(v, nd=3):
        return round(v, nd) if v is not None else None

    return {
        "vcp_rs": vcp_rs,
        "theme_early": theme_early,
        "d_or": d_or,
        "labels": labels,
        "detail": {
            "vcp": vcp,
            "vcp_atr": vcp_atr,
            "bb_break": bb_break,
            "tr_ratio": _r(tr_ratio),
            "bbw_ratio": _r(bbw_ratio),
            "rs": rs,
            "rs20": rs20,
            "rs60": rs60,
            "ret20": _r(ret20, 2),
            "ret60": _r(ret60, 2),
            "idx_ret20": _r(iret20, 2),
            "idx_ret60": _r(iret60, 2),
            "chg": _r(chg, 2),
            "bull": bull,
            "vol_ratio": _r(vol_ratio, 2),
            "ret5": _r(ret5, 2),
        },
    }
