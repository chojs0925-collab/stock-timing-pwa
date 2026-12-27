#!/usr/bin/env python3
"""일봉 OHLCV → 주봉·월봉 집계 (상세 화면 '일 / 주 / 월' 차트용).

추가 네트워크 호출 없이 이미 받아 둔 일봉 히스토리(engine/analyze.py 의 rows)만으로
주봉(월요일 시작 ISO 주) · 월봉(달력 월)을 만든다.

- rows : 오래된 순 [{date:'YYYY-MM-DD', open, high, low, close, volume}, ...]
- 집계 봉 : [date, open, high, low, close, volume]
  · open   = 그 기간 첫 거래일의 시가
  · high   = 기간 중 가장 높은 고가, low = 가장 낮은 저가
  · close  = 기간 마지막 거래일의 종가
  · volume = 기간 거래량 합계
  · date   = 그 기간의 마지막 거래일 (차트 라벨·기간 표시용)
"""
from __future__ import annotations

from datetime import date

PERIODS = ("d", "w", "m")


def _num(value) -> int | float:
    """가격·거래량을 JSON에 콤팩트하게 숫자로 저장한다(정수면 int)."""
    x = float(value or 0)
    if x.is_integer():
        return int(x)
    return round(x, 2)


def compact(rows) -> list[list]:
    """일봉 rows → [[date, o, h, l, c, v], ...] 오래된 순. 잘못된 행은 건너뛴다.

    이미 집계된 봉 목록(리스트 행)을 다시 넣어도 그대로 통과한다.
    """
    out: list[list] = []
    for r in rows or []:
        if isinstance(r, (list, tuple)):
            if len(r) < 6:
                continue
            vals = r[:6]
        elif isinstance(r, dict):
            vals = [r.get("date"), r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume")]
        else:
            continue
        day = str(vals[0] or "").strip()
        if len(day) != 10:
            continue
        try:
            out.append([day, _num(vals[1]), _num(vals[2]), _num(vals[3]), _num(vals[4]), _num(vals[5])])
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda row: row[0])
    return out


def _bucket_key(day: str, period: str) -> str:
    d = date.fromisoformat(day)
    if period == "w":
        iso = d.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if period == "m":
        return day[:7]
    return day


def aggregate(rows, period: str) -> list[list]:
    """일봉 rows 를 period('w' 주봉 | 'm' 월봉 | 'd' 일봉) 로 집계한다."""
    if period not in PERIODS:
        raise ValueError(f"unknown period: {period}")
    daily = compact(rows)
    if period == "d":
        return daily
    groups: list[list] = []   # [key, date, o, h, l, c, v]
    for day, o, h, l, c, v in daily:
        key = _bucket_key(day, period)
        if groups and groups[-1][0] == key:
            g = groups[-1]
            g[1] = day
            if h > g[3]:
                g[3] = h
            if l < g[4]:
                g[4] = l
            g[5] = c
            g[6] = _num(g[6] + v)
        else:
            groups.append([key, day, o, h, l, c, v])
    return [[g[1], g[2], g[3], g[4], g[5], g[6]] for g in groups]


def build_series(rows, daily_limit: int = 160) -> dict:
    """종목 하나의 일·주·월 집계 시리즈."""
    daily = compact(rows)
    if daily_limit and len(daily) > daily_limit:
        daily = daily[-daily_limit:]
    return {
        "d": daily,
        "w": aggregate(daily, "w"),
        "m": aggregate(daily, "m"),
    }


def build_payload(rows_by_code: dict[str, list], market_date: str, generated_at: str) -> dict:
    """data/bars.json 전체 페이로드. series[code] = {d, w, m}."""
    series = {}
    for code in sorted(rows_by_code):
        rows = rows_by_code[code]
        if not rows:
            continue
        built = build_series(rows)
        if built["d"]:
            series[str(code)] = built
    return {
        "generated_at": generated_at,
        "market_date": market_date,
        "count": len(series),
        "series": series,
    }


def summarize(series_rows: list[list]) -> dict | None:
    """집계 봉 목록 → 기간 수익률·최고·최저 요약 (단위 테스트·보조 계산용)."""
    if not series_rows:
        return None
    first = series_rows[0]
    last = series_rows[-1]
    base = float(first[1] or 0)   # 첫 봉 시가
    close = float(last[4] or 0)
    highs = [float(r[2]) for r in series_rows]
    lows = [float(r[3]) for r in series_rows]
    return {
        "bars": len(series_rows),
        "start": first[0],
        "end": last[0],
        "change_pct": round((close / base - 1) * 100, 2) if base else None,
        "high": max(highs),
        "low": min(lows),
        "close": close,
    }
