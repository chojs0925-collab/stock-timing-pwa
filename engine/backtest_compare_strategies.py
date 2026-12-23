#!/usr/bin/env python3
"""국장 스윙 타이밍 엔진 — 진입 알고리즘 4종 비교 백테스트 (별도 검증용).

운영 파일(indicators.py / analyze.py / backtest.py / data/signals.json)은 수정하지 않고,
같은 유니버스·같은 기간·같은 비용·같은 청산 규칙 위에서 진입 신호만 바꿔 비교한다.

공통 조건
  - 신호일 i 의 종가까지의 데이터로만 판단 → 다음 거래일(i+1) 시가에 진입 (미래참조 없음)
  - 청산: 기존 backtest.py 와 동일
      · 손절 = 1.5×ATR14 (3.5~7.0% 클램프), 목표 = 손절×2 (진입 시가 기준으로 재산출)
      · +3% 도달 시 손절가를 본전(진입가)으로 이동
      · 최대 10거래일 보유, 같은 날 목표·손절 모두 닿으면 손절(보수적)
      · 갭을 별도 보정하지 않고 손절가·목표가 체결로 가정 (기존 backtest.py 와 동일)
  - 지수(코스피/코스닥) 5일선 위에서만 신규 진입 (아래면 보류)
  - 비용: 매수·매도 수수료 DEFAULT_FEE_RATE(0.00364%) + 매도세 0.2%
  - 한 종목은 청산 다음 날부터 다시 신호를 본다 (기존 backtest.py 와 동일)

전략
  A. 기존(Baseline): indicators.evaluate() 의 BUY 신호 그대로
  B. VCP + RS: 변동성 수축(VCP) + 지수 대비 상대강도(RS)
  C. 테마 초입: 당일 상승 + 양봉 + 거래량 급증 + 과열 제외
  D. VCP+RS+테마 초입 결합 — 4개 조건(VCP·RS20·RS60·테마) 중 3개 이상 (가산점)
     + 변형(엄격 AND / 완화 AND / OR / 가산점 ≥2)을 함께 계산

포트폴리오 지표
  · 기본: 보유 종목에 자본을 동일비중 배분(매일 리밸런싱, 미보유일은 현금 0%)한 일간 수익률 곡선
    → 누적수익률·MDD·샤프(연환산 = 일간 평균/표준편차×√252)
  · 보조: 10슬롯(거래당 자본 1/10, 동시 10종목 초과 시 균등 분할, 남는 슬롯은 현금) 곡선
    → 동시 보유가 적은 전략의 '소수 종목 집중' 효과를 줄인 보수적 모델

실행 예
  python3 engine/backtest_compare_strategies.py --raw-dir data/raw --out /tmp/bt_local.json
  python3 engine/backtest_compare_strategies.py --raw-dir /workspace/scratch/bt-compare/raw \
      --out /workspace/scratch/bt-compare/backtest_compare_results.json \
      --oos-start 2026-06-24 --extra-start 2026-08-06
  python3 engine/backtest_compare_strategies.py --fetch-dir /workspace/scratch/bt-compare/raw --fetch-count 420
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import naver  # noqa: E402
from indicators import (  # noqa: E402
    BREAKEVEN_TRIGGER_PCT,
    DEFAULT_FEE_RATE,
    STOP_ATR_MULT,
    STOP_MAX_PCT,
    STOP_MIN_PCT,
    TARGET_RR,
    TAX_RATE,
    atr,
    ceil_to_tick,
    dynamic_stop_pct,
    evaluate,
    floor_to_tick,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KST = timezone(timedelta(hours=9))
HOLD_DAYS = 10
INDEX_MA = 5
WARMUP = 65
FEE = DEFAULT_FEE_RATE

# ------------------------------------------------------------ VCP / RS / 테마 파라미터
VCP_TR_WINDOW = 10       # 최근 변동성 창 (거래일)
VCP_TR_BASE = 50         # 직전 기준 창 (거래일)
VCP_TR_MAX_RATIO = 0.80  # 최근 10일 평균 TR% ≤ 직전 50일 평균 TR% × 0.80
VCP_BBW_LOOKBACK = 60    # BB 폭 중앙값 기준 창
VCP_BBW_MAX_RATIO = 0.80  # BB 폭 ≤ 60일 중앙값 × 0.80 이면 수축
RS_LOOKBACKS = (20, 60)  # 종목 수익률 > 해당 지수 수익률 (20일·60일 모두)

THEME_GAIN_MIN = 3.0     # 당일 상승률 하한 (%)
THEME_GAIN_MAX = 10.0    # 당일 상승률 상한 — 이상은 과열 제외 (%)
THEME_VOL_MIN = 2.0      # 거래량 ≥ 직전 20일 평균 × 2.0
THEME_RET5_MAX = 40.0    # 최근 5일 수익률 ≥ 40% 는 과열 제외


# ------------------------------------------------------------------ 지수 시리즈
class IndexSeries:
    """지수 일봉 → 5일선 허용 여부 / 날짜별 종가 / 수익률 조회."""

    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.dates = [r["date"] for r in rows]
        self.closes = [r["close"] for r in rows]
        self.allow: dict[str, bool] = {}
        for i in range(INDEX_MA - 1, len(rows)):
            ma = sum(self.closes[i - INDEX_MA + 1: i + 1]) / INDEX_MA
            self.allow[self.dates[i]] = self.closes[i] > ma

    def pos(self, date: str) -> int:
        return bisect_right(self.dates, date) - 1

    def ok(self, date: str) -> bool:
        if not self.dates:
            return True
        p = self.pos(date)
        if p < 0:
            return True
        return self.allow[self.dates[p]]

    def close_at(self, date: str) -> float | None:
        p = self.pos(date)
        return self.closes[p] if p >= 0 else None

    def ret(self, d0: str, d1: str) -> float | None:
        c0, c1 = self.close_at(d0), self.close_at(d1)
        if not c0 or c1 is None:
            return None
        return (c1 / c0 - 1) * 100


# --------------------------------------------------------------- 종목별 피처 계산
def _true_ranges(rows: list[dict]) -> list[float | None]:
    out: list[float | None] = [None]
    for k in range(1, len(rows)):
        high, low = rows[k]["high"], rows[k]["low"]
        prev = rows[k - 1]["close"]
        out.append(max(high - low, abs(high - prev), abs(low - prev)))
    return out


def build_features(rows: list[dict], idx: IndexSeries) -> list[dict | None]:
    """i 번째 봉까지의 데이터만 사용해 신호 피처를 만든다 (i < WARMUP 구간은 None)."""
    n = len(rows)
    closes = [r["close"] for r in rows]
    opens = [r["open"] for r in rows]
    vols = [r["volume"] for r in rows]
    trs = _true_ranges(rows)
    tr_pct: list[float | None] = [None]
    for k in range(1, n):
        tr_pct.append((trs[k] / closes[k] * 100) if trs[k] is not None and closes[k] else None)

    # 볼린저밴드(20, 2σ) 폭 · 상단
    bbw: list[float | None] = [None] * n
    bbu: list[float | None] = [None] * n
    for k in range(19, n):
        cl = closes[k - 19: k + 1]
        ma = sum(cl) / 20
        sd = statistics.pstdev(cl)
        bbw[k] = (4 * sd / ma) if ma else 0.0
        bbu[k] = ma + 2 * sd

    feats: list[dict | None] = [None] * n
    for i in range(WARMUP, n):
        ev = evaluate(rows[: i + 1])
        raw_atr = atr(rows[: i + 1], 14)
        close, prev = closes[i], closes[i - 1]
        chg = (close / prev - 1) * 100 if prev else 0.0
        ret5 = (close / closes[i - 5] - 1) * 100 if i >= 5 and closes[i - 5] else None
        ret20 = (close / closes[i - 20] - 1) * 100 if i >= 20 and closes[i - 20] else None
        ret60 = (close / closes[i - 60] - 1) * 100 if i >= 60 and closes[i - 60] else None
        iret20 = idx.ret(rows[i - 20]["date"], rows[i]["date"]) if i >= 20 else None
        iret60 = idx.ret(rows[i - 60]["date"], rows[i]["date"]) if i >= 60 else None

        # 거래량: 당일 제외 직전 20일 평균 대비
        vol_avg = sum(vols[i - 20: i]) / 20 if i >= 20 else None
        vol_ratio = (vols[i] / vol_avg) if vol_avg else 0.0

        # VCP ① ATR(TR%) 수축: 최근 10일 평균 / 직전 50일 평균
        tr_ratio = None
        if i - VCP_TR_WINDOW - VCP_TR_BASE >= 0:
            recent = tr_pct[i - VCP_TR_WINDOW + 1: i + 1]
            base = tr_pct[i - VCP_TR_WINDOW - VCP_TR_BASE + 1: i - VCP_TR_WINDOW + 1]
            if all(x is not None for x in recent) and all(x is not None for x in base):
                b = sum(base) / len(base)
                tr_ratio = (sum(recent) / len(recent)) / b if b else None

        # VCP ② BB 폭 수축(60일 중앙값 대비) + 상단 돌파
        widths = [x for x in bbw[max(19, i - VCP_BBW_LOOKBACK + 1): i + 1] if x is not None]
        bbw_ratio = None
        if len(widths) >= 20 and bbw[i] is not None and statistics.median(widths) > 0:
            bbw_ratio = bbw[i] / statistics.median(widths)
        bb_break = bool(
            bbw_ratio is not None and bbw_ratio <= VCP_BBW_MAX_RATIO
            and bbu[i] is not None and close >= bbu[i]
        )
        vcp_atr = bool(tr_ratio is not None and tr_ratio <= VCP_TR_MAX_RATIO)
        vcp = vcp_atr or bb_break
        vcp_loose = bool(
            (tr_ratio is not None and tr_ratio <= 0.85) or bb_break
            or (bbw_ratio is not None and bbw_ratio <= 0.75)
        )

        rs20 = bool(ret20 is not None and iret20 is not None and ret20 > iret20)
        rs60 = bool(ret60 is not None and iret60 is not None and ret60 > iret60)
        rs = rs20 and rs60

        bull = close > opens[i]
        not_overheat = (chg < THEME_GAIN_MAX) and (ret5 is None or ret5 < THEME_RET5_MAX)
        theme = bool(chg >= THEME_GAIN_MIN and not_overheat and bull and vol_ratio >= THEME_VOL_MIN)
        theme4 = bool(chg >= 4.0 and not_overheat and bull and vol_ratio >= THEME_VOL_MIN)
        theme5 = bool(chg >= 5.0 and not_overheat and bull and vol_ratio >= THEME_VOL_MIN)
        theme_loose = bool(chg >= THEME_GAIN_MIN and not_overheat and bull and vol_ratio >= 1.5)

        # D 변형
        d_and = vcp and rs and theme
        d_relax_and = vcp_loose and (rs20 or rs60) and theme_loose
        d_or = (vcp and rs) or theme
        score4 = int(vcp) + int(rs20) + int(rs60) + int(theme)
        d_score = score4 >= 3 and (vcp or theme)          # D 채택안: 4개 중 3개 이상
        d_score2 = score4 >= 2 and (vcp or theme)         # 완화 가산점: 4개 중 2개 이상
        d_score_vcp = (int(vcp) + int(rs) + int(theme)) >= 2  # VCP·RS·테마 3개 중 2개 이상

        feats[i] = {
            "date": rows[i]["date"],
            "close": close,
            "open": opens[i],
            "chg": chg,
            "ret5": ret5,
            "ret20": ret20,
            "ret60": ret60,
            "iret20": iret20,
            "iret60": iret60,
            "vol_ratio": vol_ratio,
            "tr_ratio": tr_ratio,
            "bbw_ratio": bbw_ratio,
            "bb_break": bb_break,
            "vcp_atr": vcp_atr,
            "vcp": vcp,
            "vcp_loose": vcp_loose,
            "rs20": rs20,
            "rs60": rs60,
            "rs": rs,
            "theme": theme,
            "theme4": theme4,
            "theme5": theme5,
            "theme_loose": theme_loose,
            "base_buy": bool(ev and ev.get("signal") == "BUY"),
            "atr14": raw_atr,
            "ev": ev,
            "score": ev.get("score") if ev else None,
            "B_vcp_rs": vcp and rs,
            "C_theme": theme,
            "C_theme4": theme4,
            "C_theme5": theme5,
            "D_score": d_score,
            "D_and": d_and,
            "D_relax_and": d_relax_and,
            "D_or": d_or,
            "D_score2": d_score2,
            "D_score_vcp": d_score_vcp,
        }
    return feats


# ------------------------------------------------------------------ 매매 시뮬레이션
def net_return_pct(entry: float, exit_px: float, market: str) -> float:
    """기존 backtest.py 와 동일한 차감식: (총수익률 − (수수료×2 + 매도세))×100."""
    tax = TAX_RATE.get(market, 0.002)
    gross = (exit_px - entry) / entry
    return (gross - (FEE * 2 + tax)) * 100


def simulate(rows: list[dict], feats: list[dict | None], key: str, guard: IndexSeries,
             market: str, next_open: bool = True) -> tuple[list[dict], list[str]]:
    """key 피처가 True 인 날 신호 → (다음 날 시가 / 또는 기존 방식 종가) 진입 후 청산.

    next_open=False 는 기존 backtest.py 의 '신호일 종가 진입' 재현용(검증 참고용).
    반환: (거래 목록, 지수 5일선 필터로 보류된 신호일 목록)
    """
    n = len(rows)
    trades: list[dict] = []
    blocked_dates: list[str] = []
    i = WARMUP
    while i < n - 2:
        f = feats[i]
        if not f or not f.get(key):
            i += 1
            continue
        if not guard.ok(rows[i]["date"]):
            blocked_dates.append(rows[i]["date"])
            i += 1
            continue

        if next_open:
            entry_idx = i + 1
            entry_px = float(rows[entry_idx]["open"])
            entry_date = rows[entry_idx]["date"]
            check_from = entry_idx
        else:
            entry_idx = i
            entry_px = float(rows[i]["close"])
            entry_date = rows[i]["date"]
            check_from = i + 1

        if entry_px <= 0:
            i += 1
            continue
        ev = f.get("ev") or {}
        atr14 = f.get("atr14")
        if not next_open and ev.get("target") and ev.get("stop"):
            # 기존 backtest.py 와 동일하게 evaluate() 가 만든 주문가를 그대로 쓴다
            entry_px = float(ev["entry"])
            stop = int(ev["stop"])
            target = int(ev["target"])
        else:
            stop_pct = dynamic_stop_pct(entry_px, atr14)
            stop = floor_to_tick(entry_px * (1 - stop_pct))
            target = ceil_to_tick(entry_px * (1 + TARGET_RR * stop_pct))
            if stop >= entry_px:
                stop = floor_to_tick(entry_px - 1)
            if target <= entry_px:
                target = ceil_to_tick(entry_px + 1)

        cur_stop = stop
        mfe = 0.0
        exit_px = exit_idx = None
        outcome = None
        loop_end = min(check_from + HOLD_DAYS, n)
        for j in range(check_from, loop_end):
            bar = rows[j]
            mfe = max(mfe, (bar["high"] / entry_px - 1) * 100)
            if bar["low"] <= cur_stop:      # 같은 날 둘 다 닿으면 손절 우선(보수적)
                exit_px, exit_idx = float(cur_stop), j
                outcome = "stop" if cur_stop < entry_px else "breakeven"
                break
            if bar["high"] >= target:
                exit_px, exit_idx, outcome = float(target), j, "target"
                break
            if mfe >= BREAKEVEN_TRIGGER_PCT * 100:
                cur_stop = max(cur_stop, entry_px)
        if exit_px is None:
            exit_idx = min(check_from + HOLD_DAYS - 1, n - 1)
            exit_px = float(rows[exit_idx]["close"])
            outcome = "time"

        trades.append({
            "code": None,  # 호출부에서 채움
            "market": market,
            "signal_date": rows[i]["date"],
            "entry_date": entry_date,
            "exit_date": rows[exit_idx]["date"],
            "entry": round(entry_px, 2),
            "target": int(target),
            "stop": int(stop),
            "exit": round(exit_px, 2),
            "outcome": outcome,
            "days": (exit_idx - entry_idx + 1) if next_open else (exit_idx - i),
            "return_pct": round(net_return_pct(entry_px, exit_px, market), 2),
            "raw_net_pct": net_return_pct(entry_px, exit_px, market),
            "score": f.get("score"),
            "atr_pct": round(atr14 / rows[i]["close"] * 100, 2) if atr14 else None,
            "stop_pct": round((stop / entry_px - 1) * 100, 2),
            "target_pct": round((target / entry_px - 1) * 100, 2),
            "mfe": round(mfe, 2),
            "_entry_idx": entry_idx,
            "_exit_idx": exit_idx,
            "_signal_idx": i,
        })
        i = exit_idx + 1
    return trades, blocked_dates


# ------------------------------------------------------------------ 성과 지표
def _daily_portfolio(trades: list[dict], stocks: dict, calendar: list[str],
                     start: str, end: str, slots: int | None = None) -> dict:
    """일간 수익률 곡선.

    slots=None: 보유 종목에 균등 배분(매일 동일비중 리밸런싱, 미보유일 0%).
    slots=10  : 10슬롯(거래당 자본 1/10, 동시 10종목 초과 시 균등 분할, 남는 슬롯은 현금).
    """
    days = [d for d in calendar if start <= d <= end]
    per_day: dict[str, list[float]] = {d: [] for d in days}
    tax = TAX_RATE.get("KOSPI", 0.002)
    for t in trades:
        if t["entry_date"] < start or t["entry_date"] > end:
            continue
        rows = stocks[t["code"]]["rows"]
        e, x = t["_entry_idx"], t["_exit_idx"]
        entry_px, exit_px = t["entry"], t["exit"]
        for k in range(e, x + 1):
            d = rows[k]["date"]
            if d < start or d > end or d not in per_day:
                continue
            if e == x:
                r = exit_px * (1 - FEE - tax) / (entry_px * (1 + FEE)) - 1
            elif k == e:
                r = rows[k]["close"] / (entry_px * (1 + FEE)) - 1
            elif k == x:
                r = exit_px * (1 - FEE - tax) / rows[k - 1]["close"] - 1
            else:
                r = rows[k]["close"] / rows[k - 1]["close"] - 1
            per_day[d].append(r)

    daily = []
    n_open_sum = 0
    for d in days:
        rs = per_day[d]
        n_open_sum += len(rs)
        if not rs:
            daily.append(0.0)
        elif slots:
            daily.append(sum(rs) / max(slots, len(rs)))
        else:
            daily.append(sum(rs) / len(rs))

    equity = [1.0]
    for r in daily:
        equity.append(equity[-1] * (1 + r))
    peak = equity[0]
    mdd = 0.0
    for v in equity:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    total_return = (equity[-1] - 1) * 100
    if len(daily) > 1:
        sd = statistics.stdev(daily)
        sharpe = (statistics.mean(daily) / sd * math.sqrt(252)) if sd > 0 else None
    else:
        sharpe = None
    invested_days = sum(1 for d in days if per_day[d])
    return {
        "total_return_pct": round(total_return, 2),
        "mdd_pct": round(mdd * 100, 2),
        "sharpe": round(sharpe, 2) if sharpe is not None else None,
        "trading_days": len(days),
        "invested_days": invested_days,
        "exposure_pct": round(invested_days / len(days) * 100, 1) if days else 0.0,
        "avg_open_positions": round(n_open_sum / len(days), 1) if days else 0.0,
    }


def summarize(trades: list[dict], blocked_dates: list[str], stocks: dict, calendar: list[str],
              start: str, end: str) -> dict:
    sel = [t for t in trades if start <= t["entry_date"] <= end]
    rets = [t["raw_net_pct"] for t in sel]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]
    n = len(sel)
    avg_win = (sum(wins) / len(wins)) if wins else 0.0
    avg_loss = (sum(losses) / len(losses)) if losses else 0.0
    payoff = (avg_win / abs(avg_loss)) if losses and avg_loss != 0 else None
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else None
    blocked = sum(1 for d in blocked_dates if start <= d <= end)
    curve = _daily_portfolio(trades, stocks, calendar, start, end)
    slot10 = _daily_portfolio(trades, stocks, calendar, start, end, slots=10)
    denom = blocked + n
    return {
        "period": f"{start} ~ {end}",
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / n * 100, 1) if n else None,
        "target_hit_rate_pct": round(sum(1 for t in sel if t["outcome"] == "target") / n * 100, 1) if n else None,
        "stop_rate_pct": round(sum(1 for t in sel if t["outcome"] == "stop") / n * 100, 1) if n else None,
        "breakeven_rate_pct": round(sum(1 for t in sel if t["outcome"] == "breakeven") / n * 100, 1) if n else None,
        "timeout_rate_pct": round(sum(1 for t in sel if t["outcome"] == "time") / n * 100, 1) if n else None,
        "avg_return_pct": round(sum(rets) / n, 2) if n else None,
        "avg_win_pct": round(avg_win, 2) if wins else None,
        "avg_loss_pct": round(avg_loss, 2) if losses else None,
        "payoff_ratio": round(payoff, 2) if payoff is not None else None,
        "profit_factor": round(pf, 2) if pf is not None else None,
        "best_pct": round(max(rets), 2) if n else None,
        "worst_pct": round(min(rets), 2) if rets else None,
        "avg_days": round(sum(t["days"] for t in sel) / n, 1) if n else None,
        "blocked_by_index": blocked,
        "blocked_rate_pct": round(blocked / denom * 100, 1) if denom else None,
        **curve,
        "slot10": slot10,
    }


# ------------------------------------------------------------------ 입출력
def fetch_extended(out_dir: str, count: int) -> None:
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(ROOT, "engine", "universe.json"), encoding="utf-8") as f:
        universe = json.load(f)["stocks"]
    for sym in ("KOSPI", "KOSDAQ"):
        for attempt in range(3):
            try:
                payload = naver.fetch_daily(sym, count)
                with open(os.path.join(out_dir, f"index_{sym}.json"), "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=1)
                print(f"[fetch] {sym} {len(payload['rows'])} {payload['rows'][0]['date']}~{payload['rows'][-1]['date']}")
                break
            except Exception as exc:  # noqa: BLE001
                print(f"[warn] {sym} 재시도 {attempt + 1}: {exc}", file=sys.stderr)
                time.sleep(1.5)
        time.sleep(0.3)
    for s in universe:
        code = s["code"]
        for attempt in range(3):
            try:
                payload = naver.fetch_daily(code, count)
                with open(os.path.join(out_dir, f"{code}.json"), "w", encoding="utf-8") as f:
                    json.dump(payload, f, ensure_ascii=False, indent=1)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"[warn] {code} 재시도 {attempt + 1}: {exc}", file=sys.stderr)
                time.sleep(1.5)
        time.sleep(0.25)
    print(f"[fetch] 완료 → {out_dir}")


def load_all(raw_dir: str):
    with open(os.path.join(ROOT, "engine", "universe.json"), encoding="utf-8") as f:
        universe = json.load(f)["stocks"]
    indices = {}
    for sym in ("KOSPI", "KOSDAQ"):
        path = os.path.join(raw_dir, f"index_{sym}.json")
        rows = json.load(open(path, encoding="utf-8"))["rows"] if os.path.exists(path) else []
        indices[sym] = IndexSeries(rows)
    stocks = {}
    for s in universe:
        path = os.path.join(raw_dir, f"{s['code']}.json")
        if not os.path.exists(path):
            continue
        rows = json.load(open(path, encoding="utf-8"))["rows"]
        rows.sort(key=lambda r: r["date"])
        stocks[s["code"]] = {"name": s["name"], "market": s.get("market", "KOSPI"), "rows": rows}
    return universe, indices, stocks


# key → (표시 이름, 피처 키, 다음 날 시가 진입 여부, 주요/변형 구분)
STRATEGIES = {
    "A_baseline": ("A. 기존(Baseline) — evaluate() BUY, 다음 날 시가 진입", "base_buy", True, "main"),
    "B_vcp_rs": ("B. VCP+RS", "B_vcp_rs", True, "main"),
    "C_theme": ("C. 테마 초입(당일 ≥+3%)", "C_theme", True, "main"),
    "D_score": ("D. VCP+RS+테마 가산점(4개 중 ≥3)", "D_score", True, "main"),
    "A_original_close": ("A-원본: 기존 backtest.py 그대로(신호일 종가 진입)", "base_buy", False, "ref"),
    "C_theme4": ("C-변형: 테마 초입(당일 ≥+4%)", "C_theme4", True, "variant"),
    "C_theme5": ("C-변형: 테마 초입(당일 ≥+5%)", "C_theme5", True, "variant"),
    "D_and": ("D-변형1: B AND C (엄격 AND)", "D_and", True, "variant"),
    "D_relax_and": ("D-변형2: 완화 AND(완화 VCP & RS & 완화 테마)", "D_relax_and", True, "variant"),
    "D_or": ("D-변형3: B OR C", "D_or", True, "variant"),
    "D_score2": ("D-변형4: 가산점 4개 중 ≥2", "D_score2", True, "variant"),
    "D_score_vcp": ("D-변형5: VCP·RS·테마 3개 중 ≥2", "D_score_vcp", True, "variant"),
}


def run(raw_dir: str, out_path: str | None, oos_start: str | None,
        extra_start: str | None = None, include_variants: bool = True) -> dict:
    universe, indices, stocks = load_all(raw_dir)
    names = {s["code"]: s["name"] for s in universe}

    feats_by: dict[str, list[dict | None]] = {}
    for code, st in stocks.items():
        idx = indices.get(st["market"], IndexSeries([]))
        feats_by[code] = build_features(st["rows"], idx)

    cal = indices["KOSPI"].dates or sorted({r["date"] for st in stocks.values() for r in st["rows"]})
    long_code = max(stocks, key=lambda c: len(stocks[c]["rows"]))
    full_start = stocks[long_code]["rows"][WARMUP]["date"]
    cal_full = [d for d in cal if d >= full_start]
    full_end = cal_full[-1]

    periods: list[tuple[str, str, str]] = [("full", full_start, full_end)]
    if oos_start and full_start < oos_start < full_end:
        periods.append(("oos", oos_start, full_end))
        periods.append(("is", full_start, oos_start))
    if extra_start and full_start < extra_start < full_end:
        periods.append(("recent", extra_start, full_end))

    keys = [k for k, v in STRATEGIES.items() if include_variants or v[3] in ("main", "ref")]

    all_trades: dict[str, list[dict]] = {}
    all_blocked: dict[str, list[str]] = {}
    for key in keys:
        _, feat_key, next_open, _ = STRATEGIES[key]
        trades: list[dict] = []
        blocked_dates: list[str] = []
        for code, st in stocks.items():
            idx = indices.get(st["market"], IndexSeries([]))
            got, blocked = simulate(st["rows"], feats_by[code], feat_key, idx, st["market"], next_open=next_open)
            for t in got:
                t["code"] = code
                t["name"] = names.get(code, code)
            trades.extend(got)
            blocked_dates.extend(blocked)
        trades.sort(key=lambda t: (t["entry_date"], t["code"]))
        all_trades[key] = trades
        all_blocked[key] = blocked_dates

    results = {}
    for key in keys:
        label, feat_key, next_open, tier = STRATEGIES[key]
        entry = {"label": label, "tier": tier, "entry": "next_open" if next_open else "signal_close"}
        for pname, start, end in periods:
            entry[pname] = summarize(all_trades[key], all_blocked[key], stocks, cal_full, start, end)
        results[key] = entry

    data_from = min(st["rows"][0]["date"] for st in stocks.values())
    data_to = max(st["rows"][-1]["date"] for st in stocks.values())
    payload = {
        "generated_at": datetime.now(KST).isoformat(timespec="seconds"),
        "raw_dir": raw_dir,
        "data_range": {
            "from": data_from, "to": data_to,
            "stocks": len(stocks), "universe": len(universe), "index_days": len(cal),
        },
        "params": {
            "hold_days": HOLD_DAYS,
            "index_ma": INDEX_MA,
            "warmup_bars": WARMUP,
            "entry": "신호일 종가까지의 데이터로 판단 → 다음 거래일 시가 진입 (A-원본만 신호일 종가 진입)",
            "stop_atr_mult": STOP_ATR_MULT,
            "stop_min_pct": STOP_MIN_PCT,
            "stop_max_pct": STOP_MAX_PCT,
            "target_rr": TARGET_RR,
            "breakeven_trigger_pct": BREAKEVEN_TRIGGER_PCT,
            "fee_rate": FEE,
            "tax_rate": TAX_RATE,
            "vcp": {
                "atr_contraction": f"최근 {VCP_TR_WINDOW}일 평균 TR% ≤ 직전 {VCP_TR_BASE}일 평균 TR% × {VCP_TR_MAX_RATIO}",
                "bb_breakout": f"BB(20,2σ) 폭 ≤ {VCP_BBW_LOOKBACK}일 중앙값 × {VCP_BBW_MAX_RATIO} 이고 종가 ≥ BB 상단",
            },
            "rs": "종목 20일·60일 수익률 모두 해당 지수(코스피/코스닥) 수익률 상회",
            "theme": {
                "gain_min_pct": THEME_GAIN_MIN, "gain_max_pct": THEME_GAIN_MAX,
                "vol_min_x": THEME_VOL_MIN, "ret5_max_pct": THEME_RET5_MAX, "bull_candle": True,
            },
            "D_score": "VCP·RS20·RS60·테마 중 3개 이상 충족(단 VCP 또는 테마 최소 1개)",
            "portfolio_primary": "보유 종목 동일비중·매일 리밸런싱·미보유일 0% (일간 수익률 곡선)",
            "portfolio_slot10": "10슬롯: 거래당 자본 1/10, 동시 10종목 초과 시 균등 분할, 남는 슬롯은 현금",
            "sharpe": "일간 평균/표준편차 × √252 (무위험수익률 0)",
            "blocked_rate": "지수 5일선 필터로 보류된 신호일 수 / (보류 + 실제 진입 거래 수)",
        },
        "periods": {name: {"start": start, "end": end} for name, start, end in periods},
        "results": results,
        "trades": {k: [{kk: vv for kk, vv in t.items() if not kk.startswith("_")} for t in all_trades[k]]
                   for k in keys},
    }

    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print(f"[saved] {out_path}")

    for pname, start, end in periods:
        print(f"\n=== {pname.upper()} {start} ~ {end} ===")
        print(f"{'전략':<46}{'거래':>5}{'승률%':>6}{'평균%':>7}{'손익비':>6}{'PF':>5}{'누적%':>8}{'MDD%':>7}{'샤프':>5}{'보류%':>6}{'보유일':>5}{'동시오픈':>6}")
        for key in keys:
            s = results[key][pname]
            f2 = lambda v: v if v is not None else 0  # noqa: E731
            print(
                f"{STRATEGIES[key][0]:<46}{s['trades']:>5}{f2(s['win_rate_pct']):>6}{f2(s['avg_return_pct']):>7}"
                f"{f2(s['payoff_ratio']):>6}{f2(s['profit_factor']):>5}{s['total_return_pct']:>8}{s['mdd_pct']:>7}"
                f"{f2(s['sharpe']):>5}{f2(s['blocked_rate_pct']):>6}{f2(s['avg_days']):>5}{s['avg_open_positions']:>6}"
            )
        print(f"-- 10슬롯 모델: {'전략':<40}{'누적%':>8}{'MDD%':>7}{'샤프':>5}")
        for key in keys:
            s = results[key][pname]["slot10"]
            print(f"   {STRATEGIES[key][0]:<43}{s['total_return_pct']:>8}{s['mdd_pct']:>7}"
                  f"{(s['sharpe'] if s['sharpe'] is not None else 0):>5}")
    return payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", default=os.path.join(ROOT, "data", "raw"))
    ap.add_argument("--out", default=None)
    ap.add_argument("--oos-start", default=None, help="최근 6개월 OOS 시작일 예: 2026-06-24")
    ap.add_argument("--extra-start", default=None, help="추가 최근 구간 시작일 예: 2026-08-06(로컬 160일 캐시 시작)")
    ap.add_argument("--no-variants", action="store_true")
    ap.add_argument("--fetch-dir", default=None, help="네이버에서 확장 일봉을 받아 저장할 폴더")
    ap.add_argument("--fetch-count", type=int, default=420)
    args = ap.parse_args()

    if args.fetch_dir:
        fetch_extended(args.fetch_dir, args.fetch_count)
        if args.raw_dir == os.path.join(ROOT, "data", "raw"):
            args.raw_dir = args.fetch_dir

    run(args.raw_dir, args.out, args.oos_start, args.extra_start, include_variants=not args.no_variants)
    return 0


if __name__ == "__main__":
    sys.exit(main())
