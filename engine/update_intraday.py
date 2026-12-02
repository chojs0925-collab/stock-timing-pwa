#!/usr/bin/env python3
"""장중·애프터마켓 실시간 시세를 data/signals.json에 가볍게 반영한다.

세션 구분
- 정규장(평일 09:00~15:30): close·change_pct를 갱신하고 after_*는 비운다(null).
- 애프터마켓(넥스트레이드, 15:40~20:00): 정규장 close·change_pct는 건드리지 않고
  after_price·after_change_pct·after_status("OPEN")만 갱신한다.
  (장 마감 뒤 네이버 closePrice는 시간외·애프터마켓 체결가로 덮여 내려오므로
   그 값을 정규장 종가로 쓰면 안 된다. → signals.json에 저장된 정규장 종가를 보존)
- 애프터마켓이 닫힌 뒤: 가격은 그대로 두고 after_status만 "CLOSE"(마감)로 바꾼다.

애프터마켓 시세로 인정하는 조건(더미 값 배제)
- overMarketPriceInfo.tradingSessionType == "AFTER_MARKET"
- overMarketStatus == "OPEN"
- tradableStatus == "tradable"  (competitiveTradeUnavailable / "stop" 종목의 더미 overPrice 제외)
- overPrice > 0

목표·손절·점수 등 일봉 기준 값은 유지한다. holdings_seed는 항상 빈 상태로 유지한다.
"""
from __future__ import annotations

import datetime
import json
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGNALS_PATH = os.path.join(ROOT, "data", "signals.json")

KST = datetime.timezone(datetime.timedelta(hours=9))
REGULAR_OPEN = datetime.time(9, 0)
REGULAR_CLOSE = datetime.time(15, 30)
AFTER_OPEN = datetime.time(15, 40)
AFTER_CLOSE = datetime.time(20, 0)


def _num(value):
    """'194,400' / None / '-' 같은 네이버 표기 숫자를 int 로 바꾼다. 실패하면 None."""
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    if not text or text in ("-", "N/A"):
        return None
    try:
        return int(round(float(text)))
    except ValueError:
        return None


def _ratio(value):
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    if not text or text in ("-", "N/A"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_quote(d: dict) -> dict:
    """실시간 응답 한 종목에서 정규장·애프터마켓 시세를 분리해 돌려준다."""
    over = d.get("overMarketPriceInfo") or {}
    after = None
    after_closed = False
    if over.get("tradingSessionType") == "AFTER_MARKET" and over.get("tradableStatus") == "tradable":
        over_price = _num(over.get("overPrice"))
        if over_price and over_price > 0:
            if over.get("overMarketStatus") == "OPEN":
                after = {
                    "price": over_price,
                    "change_pct": _ratio(over.get("fluctuationsRatio")),
                    "status": "OPEN",
                }
            elif over.get("overMarketStatus") == "CLOSE":
                after_closed = {
                    "price": over_price,
                    "change_pct": _ratio(over.get("fluctuationsRatio")),
                    "traded_date": str(over.get("localTradedAt") or "")[:10],
                }
    return {
        "close": _num(d.get("closePrice")),
        "change_pct": _ratio(d.get("fluctuationsRatio")),
        "market_status": d.get("marketStatus"),
        "after": after,
        "after_closed": after_closed,
    }


def fetch_realtime(codes: list[str]) -> dict[str, dict]:
    live: dict[str, dict] = {}
    for i in range(0, len(codes), 30):
        chunk = codes[i : i + 30]
        url = "https://polling.finance.naver.com/api/realtime/domestic/stock/" + ",".join(chunk)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            payload = json.loads(r.read().decode("utf-8"))
        for d in payload.get("datas", []):
            code = d.get("itemCode")
            if not code:
                continue
            quote = parse_quote(d)
            if quote["close"] or quote["after"]:
                live[code] = quote
    return live


def current_mode(now: datetime.datetime, live: dict[str, dict]) -> str:
    """이번 실행이 반영할 세션: 'after' | 'regular' | 'closed'.

    네이버 marketStatus 는 장 마감 뒤에도 OPEN 으로 내려오는 경우가 있어
    애프터마켓 응답(overMarketStatus=OPEN)을 먼저 본 뒤 시각으로 정규장을 판단한다.
    """
    if any(q.get("after") for q in live.values()):
        return "after"
    t = now.time()
    weekday = now.weekday() < 5
    if weekday and REGULAR_OPEN <= t <= REGULAR_CLOSE:
        if any(q.get("market_status") == "OPEN" for q in live.values()):
            return "regular"
    if weekday and AFTER_OPEN <= t < AFTER_CLOSE:
        # 애프터마켓 시간대인데 유효한 호가가 없으면 정규장 종가는 절대 건드리지 않는다.
        return "closed"
    return "closed"


def clear_after(item: dict) -> None:
    item["after_price"] = None
    item["after_change_pct"] = None
    item["after_status"] = None


def main() -> None:
    with open(SIGNALS_PATH, encoding="utf-8") as f:
        sig = json.load(f)

    codes = sorted(
        {s["code"] for s in sig.get("stocks", [])}
        | {p["code"] for p in sig.get("picks", [])}
    )
    live = fetch_realtime(codes)
    if not live:
        raise RuntimeError("실시간 시세를 받아오지 못했습니다.")

    now = datetime.datetime.now(KST)
    mode = current_mode(now, live)

    updated_regular = 0
    updated_after = 0
    closed_after = 0

    for group in ("stocks", "picks"):
        for item in sig.get(group, []):
            for key in ("after_price", "after_change_pct", "after_status"):
                item.setdefault(key, None)
            q = live.get(item.get("code"))
            if not q:
                continue
            if mode == "regular":
                # 정규장: 현재가로 close·change_pct 갱신, 애프터 값은 비운다.
                if q["close"] and q["close"] > 0:
                    item["close"] = q["close"]
                    item["change_pct"] = q["change_pct"] or 0.0
                    updated_regular += 1
                clear_after(item)
            elif mode == "after":
                # 애프터마켓: 정규장 close·change_pct 는 그대로 보존한다.
                if q.get("after"):
                    item["after_price"] = q["after"]["price"]
                    item["after_change_pct"] = q["after"]["change_pct"]
                    item["after_status"] = "OPEN"
                    updated_after += 1
                elif q.get("after_closed"):
                    if item.get("after_price"):
                        item["after_status"] = "CLOSE"
                # 유효한 애프터 호가가 없는 종목은 기존 값을 건드리지 않는다.
            else:
                # 애프터마켓이 닫힌 뒤: 당일 마감 확정가가 있으면 반영하고 상태는 '마감'으로.
                ac = q.get("after_closed")
                if isinstance(ac, dict) and ac.get("traded_date") == sig.get("market_date"):
                    item["after_price"] = ac["price"]
                    item["after_change_pct"] = ac["change_pct"]
                    item["after_status"] = "CLOSE"
                    closed_after += 1
                elif item.get("after_price") and item.get("after_status") == "OPEN":
                    item["after_status"] = "CLOSE"
                    closed_after += 1

    sig["generated_at"] = now.isoformat(timespec="seconds")
    sig["quote_session"] = {"mode": mode, "updated_at": sig["generated_at"]}
    sig["holdings_seed"] = {"holdings": []}

    tmp = SIGNALS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sig, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SIGNALS_PATH)
    print(
        f"mode={mode} · 정규장 {updated_regular}건 · 애프터 {updated_after}건 · "
        f"애프터 마감 {closed_after}건 · at {sig['generated_at']}"
    )


if __name__ == "__main__":
    main()
