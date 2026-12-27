#!/usr/bin/env python3
"""외국인·기관 수급(최근 5거래일 순매수) 점수 가산.

원자료는 engine/naver.py 의 fetch_deal_trend() — 네이버 금융 종목 통합 API의
dealTrendInfos(일별 외국인·기관·개인 순매매 수량). 조회가 실패하면 analyze.py 가
빈 결과로 폴백하고, 이 모듈의 순수 함수는 네트워크를 타지 않는다.
"""
from __future__ import annotations

DAYS = 5              # 최근 5거래일
BONUS_MAX = 8         # 가산 상한
BONUS_BOTH3 = 8       # 외인·기관 3일 이상 동반 순매수
BONUS_BOTH2 = 6       # 외인·기관 2일 동반 순매수
BONUS_ONE4 = 5        # 한쪽이라도 4일 이상 순매수
FOREIGN_RATIO_DAYS = 20   # 외인 보유율 20일 추이 표시용


def _net(value) -> int | None:
    """'+1,468,553' / '-57,738' / '-' → int. 숫자가 아니면 None."""
    if value is None:
        return None
    text = str(value).replace(",", "").replace("+", "").strip()
    if not text or text in ("-", "N/A"):
        return None
    try:
        return int(round(float(text)))
    except ValueError:
        return None


def _iso_day(value) -> str:
    """'20261203' → '2026-12-03'."""
    text = str(value or "").strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text


def summarize(rows, days: int = DAYS) -> dict | None:
    """dealTrendInfos 목록(최신순) → 수급 요약. 쓸 수 있는 날이 없으면 None."""
    items: list[dict] = []
    for row in (rows or [])[:days]:
        if not isinstance(row, dict):
            continue
        foreign = _net(row.get("foreignerPureBuyQuant"))
        organ = _net(row.get("organPureBuyQuant"))
        if foreign is None or organ is None:
            continue
        items.append({
            "date": _iso_day(row.get("bizdate")),
            "foreign": foreign,
            "organ": organ,
        })
    if not items:
        return None

    foreign_days = sum(1 for i in items if i["foreign"] > 0)
    organ_days = sum(1 for i in items if i["organ"] > 0)
    both_days = sum(1 for i in items if i["foreign"] > 0 and i["organ"] > 0)

    if both_days >= 3:
        bonus, label = BONUS_BOTH3, "외인·기관 3일↑ 동반 순매수"
    elif both_days == 2:
        bonus, label = BONUS_BOTH2, "외인·기관 2일 동반 순매수"
    elif foreign_days >= 4:
        bonus, label = BONUS_ONE4, "외인 순매수 우위"
    elif organ_days >= 4:
        bonus, label = BONUS_ONE4, "기관 순매수 우위"
    else:
        bonus, label = 0, ""

    return {
        "days": len(items),
        "latest_date": items[0]["date"],
        "foreign_buy_days": foreign_days,
        "organ_buy_days": organ_days,
        "both_buy_days": both_days,
        "foreign_latest": items[0]["foreign"],
        "organ_latest": items[0]["organ"],
        "bonus": min(BONUS_MAX, bonus),
        "label": label,
    }


def _pct(value) -> float | None:
    """'45.55%' / '45.55' → 45.55. 숫자가 아니면 None."""
    if value is None:
        return None
    text = str(value).replace("%", "").replace(",", "").strip()
    if not text or text in ("-", "N/A"):
        return None
    try:
        return round(float(text), 2)
    except ValueError:
        return None


def summarize_foreign_ratio(rows, days: int = FOREIGN_RATIO_DAYS) -> dict | None:
    """trend 응답(최신순) → 외국인 보유율 추이 요약.

    - points: 오래된순 [[date, pct], ...] — UI 스파크라인·증감 표시용
    - latest_pct / oldest_pct / change_pp: 최신 보유율, N거래일 전 보유율, 증감(%p)
    보유율이 비어 있는 행은 건너뛰고, 쓸 수 있는 날이 2일 미만이면 None(표시 생략).
    """
    items: list[tuple[str, float]] = []
    seen: set[str] = set()
    for row in (rows or []):
        if not isinstance(row, dict):
            continue
        pct = _pct(row.get("foreignerHoldRatio"))
        day = _iso_day(row.get("bizdate"))
        if pct is None or not day or day in seen:
            continue
        seen.add(day)
        items.append((day, pct))
    items.sort(key=lambda x: x[0])
    items = items[-days:]
    if len(items) < 2:
        return None
    latest_date, latest_pct = items[-1]
    oldest_date, oldest_pct = items[0]
    change = round(latest_pct - oldest_pct, 2)
    return {
        "days": len(items),
        "latest_date": latest_date,
        "latest_pct": latest_pct,
        "oldest_date": oldest_date,
        "oldest_pct": oldest_pct,
        "change_pp": change,
        "high_pct": max(p for _, p in items),
        "low_pct": min(p for _, p in items),
        "points": [[d, p] for d, p in items],
    }
