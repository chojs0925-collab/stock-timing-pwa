#!/usr/bin/env python3
"""최근 공시에서 악재 키워드를 찾아 감점·경고를 만든다.

공시 원자료는 engine/naver.py 의 fetch_disclosures() — 네이버 금융이 KOSCOM을 거쳐
DART/KIND 공시 목록을 공개 JSON으로 준다(API 키 불필요). 조회가 실패하면 analyze.py 가
빈 결과로 폴백하고, 이 모듈의 순수 함수는 네트워크를 타지 않는다.

이 파일은 수치 감점만 계산한다. 점수 반영·픽 제외는 analyze.py 가 한다.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

WINDOW_DAYS = 14          # 최근 14일 공시만 본다
STRONG_PENALTY = 15       # 악재 공시 감점
CAUTION_PENALTY = 5       # 주의 공시 감점(경고만, 픽 제외는 안 함)
MAX_ALERTS = 6            # UI·데이터에 남길 경고 수

# (표시 이름, 정규식) — 위에서부터 먼저 걸리는 것을 쓴다.
STRONG_RULES: list[tuple[str, re.Pattern]] = [
    ("유상증자", re.compile(r"유상증자")),
    ("전환사채(CB)", re.compile(r"전환사채|전환우선주|전환가액\s*조정")),
    ("신주인수권부사채(BW)", re.compile(r"신주인수권부사채|신주인수권증권")),
    ("교환사채(EB)", re.compile(r"교환사채")),
    ("주식담보", re.compile(r"주식\s*담보|담보\s*제공|담보권\s*설정")),
    ("불성실공시", re.compile(r"불성실공시|공시위반")),
    ("투자경고·위험", re.compile(r"투자경고|투자위험|단기과열|관리종목|거래정지|상장폐지|상장적격성")),
    ("감사의견", re.compile(r"의견\s*거절|의견\s*한정|의견\s*부적정|감사범위.{0,6}한정")),
    ("자본잠식", re.compile(r"자본잠식")),
    ("횡령·배임", re.compile(r"횡령|배임")),
    ("채무불이행·부도", re.compile(r"채무불이행|부도")),
    ("파산·회생", re.compile(r"파산|회생절차|워크아웃")),
    # 중대재해·사망·공사중지·영업정지는 2026-12-24 GS건설 '중대재해 발생' 공시가
    # 키워드에 없어 100점 매수로 남았던 사례 때문에 추가했다(위험 강도 strong, -15점).
    ("중대재해", re.compile(r"중대재해")),
    ("사망", re.compile(r"사망")),
    ("공사중지", re.compile(r"공사\s*중지")),
    ("영업정지", re.compile(r"영업\s*정지")),
]

# 합병·분할은 호재일 수도 있어 감점만 작게 하고 픽에서는 빼지 않는다.
# 액면분할·주식분할(호재성 중립)은 걸리지 않게 '회사분할' 등으로 한정한다.
CAUTION_RULES: list[tuple[str, re.Pattern]] = [
    ("투자주의", re.compile(r"투자주의")),
    ("합병·분할", re.compile(r"합병|회사분할|물적분할|인적분할")),
    ("주식병합", re.compile(r"주식병합|액면병합")),
    ("무상감자", re.compile(r"무상감자")),
    ("소송", re.compile(r"소송")),
    ("최대주주 변경", re.compile(r"최대주주\s*변경|경영권\s*양수도")),
]

_DATE_RE = re.compile(r"(\d{4})[-./]?(\d{2})[-./]?(\d{2})")


def parse_date(value) -> date | None:
    """'2026-12-01T16:38:21' / '20261201' 같은 표기에서 날짜만 뽑는다."""
    m = _DATE_RE.search(str(value or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def classify(title: str) -> tuple[str | None, str | None]:
    """공시 제목 → ('strong'|'caution'|None, 표시 이름)."""
    text = str(title or "")
    # 우선주(예: SK증권우) 단기과열·투자경고는 보통주와 별개라 건너뛴다.
    if re.search(r"우선주|우\)|우\s*\(", text) and re.search(r"투자경고|투자위험|단기과열", text):
        return None, None
    # 종속회사·자회사의 증자·사채는 모회사 지분 희석이 간접적이라 강한 악재에서 뺀다.
    if re.search(r"종속회사|자회사", text) and re.search(r"유상증자|전환사채|신주인수권|교환사채", text):
        return "caution", "종속회사 증자·사채"
    for label, rx in STRONG_RULES:
        if rx.search(text):
            return "strong", label
    for label, rx in CAUTION_RULES:
        if rx.search(text):
            return "caution", label
    return None, None


def empty() -> dict:
    """공시를 못 읽었을 때의 기본값. checked=False 로 조회 실패를 구분한다."""
    return {
        "level": None,
        "penalty": 0,
        "alerts": [],
        "recent_count": 0,
        "window_days": WINDOW_DAYS,
        "checked": False,
    }


def summarize(items, today: date | None = None, window_days: int = WINDOW_DAYS) -> dict:
    """공시 목록 → {level, penalty, alerts, recent_count, window_days, checked}."""
    today = today or datetime.now().date()
    oldest = today - timedelta(days=window_days)
    recent = 0
    alerts: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for item in items or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        day = parse_date(item.get("datetime") or item.get("date"))
        if not title or day is None:
            continue
        # 미래 날짜(오타·예정 공시)와 창 밖은 제외
        if day < oldest or day > today + timedelta(days=1):
            continue
        key = (day.isoformat(), title)
        if key in seen:  # 같은 공시가 정정/중복으로 여러 번 오는 경우
            continue
        seen.add(key)
        recent += 1
        level, label = classify(title)
        if not level:
            continue
        alerts.append({"date": day.isoformat(), "title": title, "level": level, "label": label})

    alerts.sort(key=lambda a: (a["date"], a["title"]), reverse=True)
    levels = {a["level"] for a in alerts}
    if "strong" in levels:
        level, penalty = "strong", STRONG_PENALTY
    elif "caution" in levels:
        level, penalty = "caution", CAUTION_PENALTY
    else:
        level, penalty = None, 0

    return {
        "level": level,
        "penalty": penalty,
        "alerts": alerts[:MAX_ALERTS],
        "recent_count": recent,
        "window_days": window_days,
        "checked": True,
    }
