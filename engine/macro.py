#!/usr/bin/env python3
"""거시 방어 프레임 — VIX · 달러인덱스 · 미국 10년물 금리.

무료·무키 공개 출처(Yahoo Finance chart API)에서 3가지 지표를 읽어
'탈출·경고 단계(0~4)'와 '회복 단계(0~3)', 초보자용 한 줄 해석을 만든다.

- 각 요청은 짧은 타임아웃(기본 6초)으로 순서대로 조회한다.
- 조회에 실패하면 직전 캐시(data/raw/extras/macro.json, .gitignore 대상)로 폴백한다.
- 캐시도 없으면 값 없이(index 메타만) 단계를 계산한다 — analyze.py 를 절대 막지 않는다.

표시 이름은 초보자가 바로 이해하도록 쉬운 말을 괄호로 붙인다:
  VIX(시장 불안 지수) · 달러인덱스(달러 강도) · 미 10년물(미국 금리)
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.path.join(ROOT, "data", "raw", "extras", "macro.json")

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"
TIMEOUT = 6
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; stock-timing-pwa macro)"}

# key → (야후 심볼, URL 인코딩 심볼, 짧은 이름, 쉬운 이름)
SYMBOLS: dict[str, dict] = {
    "vix": {"symbol": "^VIX", "url_sym": "%5EVIX", "short": "VIX", "label": "VIX(시장 불안 지수)"},
    "dxy": {"symbol": "DX-Y.NYB", "url_sym": "DX-Y.NYB", "short": "달러인덱스", "label": "달러인덱스(달러 강도)"},
    "us10y": {"symbol": "^TNX", "url_sym": "%5ETNX", "short": "미 10년물", "label": "미 10년물(미국 금리)"},
}

# 경고(탈출) 단계 기준
VIX_WARN = 22.0        # VIX 22 이상 +1
VIX_HIGH = 30.0        # VIX 30 이상 +2 (추가 +1)
VIX_CALM = 18.0        # 회복 단계: VIX 18 미만
DXY_WARN = 106.0       # 달러인덱스 106 이상
US10Y_WARN = 5.0       # 미국 10년물 5.0% 이상

WARNING_LABELS = {0: "평온", 1: "주의", 2: "경계", 3: "방어", 4: "탈출"}
WARNING_TONES = {0: "green", 1: "amber", 2: "amber", 3: "red", 4: "red"}
RECOVERY_LABELS = {0: "회복 전", 1: "회복 시작", 2: "부분 회복", 3: "회복 완료"}
RECOVERY_TONES = {0: "red", 1: "amber", 2: "amber", 3: "green"}


# ----------------------------------------------------------- 값 조회 · 캐시
def _parse_chart(payload: dict) -> dict | None:
    """Yahoo chart 응답 → {value, date, prev, prev_date}. 값이 없으면 None."""
    try:
        res = payload["chart"]["result"][0]
        stamps = res["timestamp"]
        closes = res["indicators"]["quote"][0].get("close") or []
        offset = int(res["meta"].get("gmtoffset") or 0)
        tz = timezone(timedelta(seconds=offset))
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    rows: list[tuple[str, float]] = []
    for i, ts in enumerate(stamps):
        if i >= len(closes) or closes[i] is None:
            continue
        try:
            day = datetime.fromtimestamp(int(ts), tz).date().isoformat()
            rows.append((day, float(closes[i])))
        except (TypeError, ValueError, OSError):
            continue
    if not rows:
        return None
    rows.sort(key=lambda r: r[0])
    # 같은 날짜가 중복으로 오면 마지막 값 사용
    dedup: dict[str, float] = {}
    for day, val in rows:
        dedup[day] = val
    days = sorted(dedup)
    last_day = days[-1]
    prev_day = days[-2] if len(days) >= 2 else None
    return {
        "value": round(dedup[last_day], 3),
        "date": last_day,
        "prev": round(dedup[prev_day], 3) if prev_day else None,
        "prev_date": prev_day,
    }


def fetch_one(url_sym: str, timeout: float = TIMEOUT) -> dict | None:
    url = CHART_URL.format(sym=url_sym)
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return _parse_chart(payload)


def load_cache() -> dict:
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(values: dict) -> None:
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"fetched_at": datetime.now(KST).isoformat(timespec="seconds"), "values": values},
                      f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def collect(offline: bool = False, timeout: float = TIMEOUT) -> tuple[dict, dict]:
    """3개 지표 값 수집 → (values, meta).

    values[key] = {value, date, prev, prev_date, from_cache}
    meta = {fetched_at, checked, from_cache}
    """
    cache = load_cache()
    cached_vals = cache.get("values") if isinstance(cache.get("values"), dict) else {}
    values: dict[str, dict] = {}
    fetched_ok = 0
    from_cache_any = False

    for key, spec in SYMBOLS.items():
        fresh = None if offline else fetch_one(spec["url_sym"], timeout=timeout)
        if fresh:
            fetched_ok += 1
            values[key] = {**fresh, "from_cache": False}
        elif isinstance(cached_vals.get(key), dict) and cached_vals[key].get("value") is not None:
            values[key] = {**cached_vals[key], "from_cache": True}
            from_cache_any = True
        else:
            values[key] = {"value": None, "date": None, "prev": None, "prev_date": None, "from_cache": False}

    checked = any(v.get("value") is not None for v in values.values())
    if fetched_ok == len(SYMBOLS):
        save_cache({k: {kk: v[kk] for kk in ("value", "date", "prev", "prev_date")} for k, v in values.items()})

    meta = {
        "fetched_at": datetime.now(KST).isoformat(timespec="seconds"),
        "checked": checked,
        "from_cache": from_cache_any,
        "fetched_ok": fetched_ok,
        "source": "Yahoo Finance (^VIX, DX-Y.NYB, ^TNX)",
    }
    return values, meta


# ------------------------------------------------------------- 해석 · 단계
def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def vix_item(value: float | None) -> dict:
    """VIX(시장 불안 지수) — 낮을수록 안정."""
    if value is None:
        return {"key": "vix", "label": SYMBOLS["vix"]["label"], "short": SYMBOLS["vix"]["short"],
                "value": None, "unit": "", "digits": 2, "gauge_pct": 0, "tone": "na", "line": "값을 불러오지 못했어요."}
    if value < VIX_CALM:
        tone, line = "green", "안정적이에요. 시장이 크게 흔들리지 않아요"
    elif value < VIX_WARN:
        tone, line = "amber", "조금 불안해요. 시장이 출렁일 수 있으니 신중하게 보세요"
    elif value < VIX_HIGH:
        tone, line = "red", "불안이 커졌어요. 무리한 신규 매수는 줄이세요"
    else:
        tone, line = "red", "시장이 크게 공포에 빠진 상태예요. 현금을 지키고 기다리세요"
    return {"key": "vix", "label": SYMBOLS["vix"]["label"], "short": SYMBOLS["vix"]["short"],
            "value": round(value, 2), "unit": "", "digits": 2,
            "gauge_pct": round(_clamp((value - 10) / 25 * 100), 1), "tone": tone, "line": line}


def dxy_item(value: float | None) -> dict:
    """달러인덱스(달러 강도) — 높을수록 달러 강세(외국인 자금 이탈 부담)."""
    if value is None:
        return {"key": "dxy", "label": SYMBOLS["dxy"]["label"], "short": SYMBOLS["dxy"]["short"],
                "value": None, "unit": "", "digits": 2, "gauge_pct": 0, "tone": "na", "line": "값을 불러오지 못했어요."}
    if value < 104:
        tone, line = "green", "달러가 약해서 외국인 자금이 국내로 들어오기 쉬운 여건이에요"
    elif value < DXY_WARN:
        tone, line = "amber", "달러가 조금 강한 편이에요. 외국인 수급을 지켜보세요"
    else:
        tone, line = "red", "달러가 강해서 외국인 자금이 빠지기 쉬운 부담 구간이에요"
    return {"key": "dxy", "label": SYMBOLS["dxy"]["label"], "short": SYMBOLS["dxy"]["short"],
            "value": round(value, 2), "unit": "", "digits": 2,
            "gauge_pct": round(_clamp((value - 95) / 15 * 100), 1), "tone": tone, "line": line}


def us10y_item(value: float | None) -> dict:
    """미 10년물(미국 금리, %) — 높을수록 기술주·성장주에 부담."""
    if value is None:
        return {"key": "us10y", "label": SYMBOLS["us10y"]["label"], "short": SYMBOLS["us10y"]["short"],
                "value": None, "unit": "%", "digits": 2, "gauge_pct": 0, "tone": "na", "line": "값을 불러오지 못했어요."}
    if value < 4.5:
        tone, line = "green", "금리가 낮아 기술주·성장주에 우호적이에요"
    elif value < US10Y_WARN:
        tone, line = "amber", "금리가 조금 높은 편이에요. 성장주 변동성을 살펴보세요"
    else:
        tone, line = "red", "금리가 높아 기술주·성장주에 불리해요"
    return {"key": "us10y", "label": SYMBOLS["us10y"]["label"], "short": SYMBOLS["us10y"]["short"],
            "value": round(value, 2), "unit": "%", "digits": 2,
            "gauge_pct": round(_clamp((value - 3) / 3 * 100), 1), "tone": tone, "line": line}


def warning_level(vix: float | None, dxy: float | None, us10y: float | None,
                  kospi_below_ma5: bool, kosdaq_below_ma5: bool) -> dict:
    """탈출·경고 단계 0~4.

    - 지수 5일선 하회: 코스피 +1, 코스닥 +1
    - VIX 22↑ +1, 30↑ 추가 +1
    - 달러인덱스 106↑ +1
    - 미 10년물 5.0%↑ +1
    합계를 4에서 자른다.
    """
    points = 0
    reasons: list[str] = []
    if kospi_below_ma5:
        points += 1
        reasons.append("코스피가 5일선 아래예요")
    if kosdaq_below_ma5:
        points += 1
        reasons.append("코스닥이 5일선 아래예요")
    if vix is not None:
        if vix >= VIX_HIGH:
            points += 2
            reasons.append(f"VIX가 {vix:.1f}로 크게 높아요({VIX_HIGH:.0f}↑)")
        elif vix >= VIX_WARN:
            points += 1
            reasons.append(f"VIX가 {vix:.1f}로 불안해요({VIX_WARN:.0f}↑)")
    if dxy is not None and dxy >= DXY_WARN:
        points += 1
        reasons.append(f"달러인덱스가 {dxy:.1f}로 강해요({DXY_WARN:.0f}↑)")
    if us10y is not None and us10y >= US10Y_WARN:
        points += 1
        reasons.append(f"미 10년물 금리가 {us10y:.2f}%로 높아요({US10Y_WARN:.1f}%↑)")
    level = max(0, min(4, points))
    return {"level": level, "max": 4, "label": WARNING_LABELS[level], "tone": WARNING_TONES[level],
            "reasons": reasons}


def recovery_level(vix: float | None, kospi_above_ma5: bool, kosdaq_above_ma5: bool) -> dict:
    """회복 단계 0~3 — 코스피 5일선 위 · 코스닥 5일선 위 · VIX 18 미만."""
    items = [
        {"key": "kospi", "label": "코스피 5일선 위", "ok": bool(kospi_above_ma5)},
        {"key": "kosdaq", "label": "코스닥 5일선 위", "ok": bool(kosdaq_above_ma5)},
        {"key": "vix", "label": f"VIX {VIX_CALM:.0f} 미만", "ok": bool(vix is not None and vix < VIX_CALM)},
    ]
    level = sum(1 for it in items if it["ok"])
    return {"level": level, "max": 3, "label": RECOVERY_LABELS[level], "tone": RECOVERY_TONES[level], "items": items}


def conclusion(warning: dict, recovery: dict, blocked: list[str], checked: bool) -> dict:
    """상단 결론 배너 — 초보자가 바로 행동을 알 수 있는 한 문장."""
    level = warning["level"]
    reasons = warning["reasons"]
    blocked_txt = "·".join(blocked)
    if level >= 4:
        title, tone = "지금은 현금을 지키고 나와 있을 때예요", "red"
        detail = "시장을 둘러싼 위험 신호가 한꺼번에 켜졌어요. 새로 사지 말고, 가진 종목의 손절가를 꼭 확인하세요."
    elif level == 3:
        title, tone = "지금은 현금을 아끼고 지켜볼 때예요", "red"
        macro_bits = [r for r in reasons if not r.startswith(("코스피", "코스닥"))]
        if blocked and macro_bits:
            detail = (f"{blocked_txt}이 5일선 아래로 약하고, {' · '.join(macro_bits)}. "
                      "새로 사기보다 가진 종목의 손절·목표를 챙기며 기다리세요.")
        elif blocked:
            detail = f"{blocked_txt}이 5일선 아래로 약해요. 새로 사기보다 가진 종목을 지키며 기다리세요."
        elif macro_bits:
            detail = (f"{' · '.join(macro_bits)}. 새로 사기보다 가진 종목의 손절·목표를 챙기며 기다리세요.")
        else:
            detail = "위험 신호가 여러 개 켜졌어요. 새로 사기보다 가진 종목을 지키며 기다리세요."
    elif blocked:
        title, tone = f"{blocked_txt}은 전체가 약해서 신규 매수를 쉬어 가세요", "amber"
        detail = f"{blocked_txt} 지수가 5일선 아래예요. {blocked_txt} 종목은 점수가 좋아도 지금은 새로 사지 마세요."
    elif level == 2:
        title, tone = "조심해서 움직일 때예요", "amber"
        detail = "위험 신호가 조금씩 켜지고 있어요. 매수는 한 번에 다 하지 말고 절반만 나눠서 접근하세요."
    elif not checked:
        title, tone = "거시 지표를 불러오지 못했어요", "amber"
        detail = "지수 5일선 흐름만 반영했어요. 새로 사기 전에 시장 분위기를 한 번 더 확인하세요."
    else:
        title, tone = "시장 환경은 무난해요", "green"
        detail = "큰 위험 신호가 없어요. 매수 신호가 나온 종목은 나눠서 접근해도 좋아요."
    return {"title": title, "tone": tone, "detail": detail}


def build_report(indexes: dict | None, offline: bool = False, timeout: float = TIMEOUT) -> dict:
    """analyze.py 가 signals.json['macro'] 로 저장할 전체 블록."""
    indexes = indexes or {}
    kospi = indexes.get("kospi") or {}
    kosdaq = indexes.get("kosdaq") or {}
    kospi_ok = kospi.get("allow_new_buy")
    kosdaq_ok = kosdaq.get("allow_new_buy")

    values, meta = collect(offline=offline, timeout=timeout)
    vix = values["vix"].get("value")
    dxy = values["dxy"].get("value")
    us10y = values["us10y"].get("value")

    items = [vix_item(vix), dxy_item(dxy), us10y_item(us10y)]
    dates = [values[k].get("date") for k in ("vix", "dxy", "us10y") if values[k].get("date")]
    as_of = max(dates) if dates else None
    # 각 항목에 기준일·전일값을 붙인다
    for it in items:
        v = values.get(it["key"], {})
        it["date"] = v.get("date")
        it["prev"] = v.get("prev")
        it["from_cache"] = bool(v.get("from_cache"))

    warn = warning_level(vix, dxy, us10y,
                         kospi_below_ma5=(kospi_ok is False),
                         kosdaq_below_ma5=(kosdaq_ok is False))
    rec = recovery_level(vix,
                         kospi_above_ma5=(kospi_ok is True),
                         kosdaq_above_ma5=(kosdaq_ok is True))
    blocked = [name for key, name in (("kospi", "코스피"), ("kosdaq", "코스닥"))
               if indexes.get(key) and indexes[key].get("allow_new_buy") is False]
    con = conclusion(warn, rec, blocked, checked=meta["checked"])

    return {
        "checked": meta["checked"],
        "from_cache": meta["from_cache"],
        "fetched_at": meta["fetched_at"],
        "as_of": as_of,
        "source": meta["source"],
        "items": items,
        "warning": warn,
        "recovery": rec,
        "conclusion": con,
        "blocked_markets": blocked,
    }


if __name__ == "__main__":
    import sys
    idx = {}
    for sym, key in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
        path = os.path.join(ROOT, "data", "raw", f"index_{sym}.json")
        try:
            with open(path, encoding="utf-8") as f:
                rows = json.load(f).get("rows") or []
            closes = [r["close"] for r in rows]
            ma5 = sum(closes[-5:]) / 5
            idx[key] = {"allow_new_buy": bool(closes[-1] > ma5)}
        except Exception:
            pass
    print(json.dumps(build_report(idx, offline="--offline" in sys.argv), ensure_ascii=False, indent=1))
