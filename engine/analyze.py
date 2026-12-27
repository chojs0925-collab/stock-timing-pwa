#!/usr/bin/env python3
"""국장 일봉 스윙 타이밍 분석 엔진.

실행:
    python3 engine/analyze.py            # data/signals.json, data/catalog.json, data/history/{기준일}.json 생성
    python3 engine/analyze.py --offline  # 네트워크 없이 기존 data/raw 캐시로 재계산
    python3 engine/analyze.py --include-holdings  # 보유 종목 시드까지 포함(로컬 전용, 공개 배포 금지)

보유 종목: 실제 보유분은 data/holdings.local.json에만 두고(공개 저장소 제외 대상),
공개 배포용 data/holdings.json은 빈 배열로 둔다.

데이터 출처: 네이버 금융 공개 일봉 (fchart.stock.naver.com/sise.nhn),
공시 목록(m.stock.naver.com/api/stock/{code}/disclosure, KOSCOM 경유 DART/KIND),
투자자별 매매동향(m.stock.naver.com/api/stock/{code}/integration).
공시·수급은 engine/disclosure.py · engine/supply.py 가 점수 가감점으로 바꾸고,
조회 실패는 빈 목록으로 폴백해 분석을 막지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, time as dtime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import naver  # noqa: E402
import disclosure  # noqa: E402
import supply  # noqa: E402
import strategy_flags  # noqa: E402
import macro  # noqa: E402
import beginner  # noqa: E402
import bars  # noqa: E402
from indicators import (  # noqa: E402
    DEEP_REBOUND_RET5_MAX, DEFAULT_FEE_RATE, FEE_PRESETS, REBOUND_RET5_MAX, REBOUND_RSI_MAX,
    TAX_RATE, evaluate, signal_for_score,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
RAW = os.path.join(DATA, "raw")
HIST = os.path.join(DATA, "history")
EXTRAS = os.path.join(RAW, "extras")  # 공시·수급 원자료 캐시(공개 저장소 제외)

TARGET_PCT = 0.08   # 기존 호환용 기본값 — 실제 손절·목표는 14일 ATR 로 종목별 산출
STOP_PCT = 0.04
FETCH_COUNT = 160  # 약 8개월치 일봉
INDEX_MA = 5       # 지수 5일선 위에서만 신규 매수


def load_universe() -> list[dict]:
    with open(os.path.join(ROOT, "engine", "universe.json"), encoding="utf-8") as f:
        return json.load(f)["stocks"]


def load_raw(code: str) -> list[dict] | None:
    path = os.path.join(RAW, f"{code}.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)["rows"]


def save_raw(code: str, payload: dict) -> None:
    os.makedirs(RAW, exist_ok=True)
    with open(os.path.join(RAW, f"{code}.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------- 공시 · 수급 원자료
# 네이버 공개 API에서 종목별 공시 목록과 투자자별 매매동향을 받아 캐시한다.
# 조회가 실패해도 분석은 계속한다(빈 목록 → 감점·가산 없음, UI에는 조회 실패 표시).
def load_extra_cache(code: str) -> dict:
    path = os.path.join(EXTRAS, f"{code}.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_extra_cache(code: str, payload: dict) -> None:
    try:
        os.makedirs(EXTRAS, exist_ok=True)
        with open(os.path.join(EXTRAS, f"{code}.json"), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
    except OSError as exc:
        print(f"[warn] {code} 공시·수급 캐시 저장 실패: {exc}", file=sys.stderr)


def collect_flow(code: str, offline: bool) -> dict:
    """공시·수급·외인 보유율 원자료. 실패 시 예외 없이 빈 결과로 폴백한다."""
    out = {
        "disclosures": [], "deal_trend": [], "foreign_ratio": None,
        "disclosure_ok": False, "supply_ok": False, "foreign_ratio_ok": False,
    }
    cached = load_extra_cache(code)
    if offline:
        out["disclosures"] = cached.get("disclosures") or []
        out["deal_trend"] = cached.get("deal_trend") or []
        out["foreign_ratio"] = cached.get("foreign_ratio") or None
        out["disclosure_ok"] = bool(cached.get("disclosure_ok"))
        out["supply_ok"] = bool(cached.get("supply_ok"))
        out["foreign_ratio_ok"] = bool(cached.get("foreign_ratio_ok") and out["foreign_ratio"])
        return out

    disclosure_ok = supply_ok = foreign_ratio_ok = False
    try:
        out["disclosures"] = naver.fetch_disclosures(code)
        disclosure_ok = True
    except Exception as exc:  # 공시 조회 실패는 종목 분석을 막지 않는다
        print(f"[warn] {code} 공시 조회 실패: {exc}", file=sys.stderr)
    try:
        out["deal_trend"] = naver.fetch_deal_trend(code)
        supply_ok = True
    except Exception as exc:  # 수급 조회 실패도 마찬가지
        print(f"[warn] {code} 수급 조회 실패: {exc}", file=sys.stderr)
    # 외인 보유율 20일 추이 — 부가 정보라 짧은 타임아웃(8초)·재시도 1회로 빠르게 실패하고
    # 실패하면 캐시·직전 값을 그대로 쓴다(표시할 값이 없으면 UI에서 생략).
    try:
        trend_rows = naver.fetch_trend(code, page_size=supply.FOREIGN_RATIO_DAYS)
        fr = supply.summarize_foreign_ratio(trend_rows)
        if fr:
            out["foreign_ratio"] = fr
            foreign_ratio_ok = True
    except Exception as exc:
        print(f"[warn] {code} 외인 보유율 조회 실패: {exc}", file=sys.stderr)

    if not disclosure_ok and cached.get("disclosures"):
        out["disclosures"] = cached["disclosures"]
        disclosure_ok = bool(cached.get("disclosure_ok"))
    if not supply_ok and cached.get("deal_trend"):
        out["deal_trend"] = cached["deal_trend"]
        supply_ok = bool(cached.get("supply_ok"))
    if not foreign_ratio_ok and cached.get("foreign_ratio"):
        out["foreign_ratio"] = cached["foreign_ratio"]
        foreign_ratio_ok = bool(cached.get("foreign_ratio_ok"))
    out["disclosure_ok"], out["supply_ok"] = disclosure_ok, supply_ok
    out["foreign_ratio_ok"] = foreign_ratio_ok
    if disclosure_ok or supply_ok or foreign_ratio_ok:
        save_extra_cache(code, {
            "fetched_at": naver.now_kst().isoformat(timespec="seconds"),
            "disclosure_ok": disclosure_ok,
            "supply_ok": supply_ok,
            "foreign_ratio_ok": foreign_ratio_ok,
            "disclosures": out["disclosures"],
            "deal_trend": out["deal_trend"],
            "foreign_ratio": out["foreign_ratio"],
        })
    return out


def prev_disclosure(prev_item: dict | None) -> dict | None:
    """직전 signals.json 의 공시 결과. 이번 조회가 실패했을 때 그대로 승계한다."""
    if not prev_item or "disclosure_penalty" not in prev_item:
        return None
    return {
        "level": prev_item.get("disclosure_risk"),
        "penalty": int(prev_item.get("disclosure_penalty") or 0),
        "alerts": prev_item.get("disclosure_alerts") or [],
        "recent_count": prev_item.get("disclosure_recent") or 0,
        "window_days": disclosure.WINDOW_DAYS,
        "checked": bool(prev_item.get("disclosure_checked")),
    }


# 장 마감(15:30) 뒤에는 네이버 일봉의 당일 종가가 시간외·애프터마켓 체결가로 덮여
# 내려올 수 있다. 그 뒤 재실행할 때는 이미 저장된 같은 날 정규장 종가를 보존한다.
REGULAR_CLOSE_AT = dtime(15, 30)


def load_previous_signals() -> dict | None:
    path = os.path.join(DATA, "signals.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def build_catalog() -> list[dict]:
    """종목코드 입력용 카탈로그: 코스피/코스닥 시총 상위 100종목씩."""
    rows: dict[str, dict] = {}
    for market in ("KOSPI", "KOSDAQ"):
        try:
            for s in naver.fetch_market_list(market, size=100, pages=1):
                if s["code"] and s["name"]:
                    rows.setdefault(s["code"], s)
        except Exception as exc:  # 카탈로그는 부가 정보 — 실패해도 본 분석은 진행
            print(f"[warn] {market} 종목 목록 실패: {exc}", file=sys.stderr)
    return sorted(rows.values(), key=lambda s: (-s.get("market_cap_eok", 0), s["code"]))


def index_summary(symbol: str, offline: bool = False) -> dict | None:
    """시장 지수(KOSPI/KOSDAQ) 국면 요약 + 5일선 기준 신규 매수 허용 여부.

    지수가 5일선 아래면 그 시장 종목의 신규 매수는 보류(allow_new_buy=False)한다.
    일봉은 data/raw/index_{심볼}.json 에 캐시해 두어 오프라인·백테스트에서도 같은 5일선을 쓴다.
    """
    cache_path = os.path.join(RAW, f"index_{symbol}.json")
    rows = None
    if not offline:
        try:
            payload = naver.fetch_daily(symbol, FETCH_COUNT)
            rows = payload["rows"]
            os.makedirs(RAW, exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
        except Exception as exc:
            print(f"[warn] {symbol} 지수 조회 실패: {exc}", file=sys.stderr)
            rows = None
    if rows is None and os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            rows = json.load(f).get("rows") or []
    if not rows or len(rows) < 65:
        return None
    closes = [r["close"] for r in rows]
    ma5 = sum(closes[-INDEX_MA:]) / INDEX_MA
    ma20 = sum(closes[-20:]) / 20
    ma60 = sum(closes[-60:]) / 60
    level = closes[-1]
    if level > ma20 > ma60:
        phase = "상승 추세"
    elif level > ma20:
        phase = "반등 시도"
    elif ma20 > ma60:
        phase = "조정"
    else:
        phase = "하락 추세"
    return {
        "symbol": symbol,
        "level": round(level, 2),
        "change_pct": round((level / closes[-2] - 1) * 100, 2),
        "ma5": round(ma5, 2),
        "allow_new_buy": bool(level > ma5),
        "above_ma5_pct": round((level / ma5 - 1) * 100, 2),
        "ma20": round(ma20, 2),
        "ma60": round(ma60, 2),
        "week_change_pct": round((level / closes[-6] - 1) * 100, 2) if len(closes) > 6 else 0,
        "phase": phase,
        "date": rows[-1]["date"],
    }


def holdings_path() -> str | None:
    """보유 종목 파일 경로. 개인 보유분은 data/holdings.local.json 에 두고 공개하지 않는다."""
    for name in ("holdings.local.json", "holdings.json"):
        path = os.path.join(DATA, name)
        if os.path.exists(path):
            return path
    return None


def load_holdings(stocks: list[dict]) -> dict:
    """실제 보유 종목에 현재가·신호등을 붙여 앱 초기 데이터 형태로 만든다."""
    path = holdings_path()
    if not path:
        return {"holdings": []}
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    if isinstance(spec, list):
        spec = {"holdings": spec}
    by_code = {s["code"]: s for s in stocks}
    out = []
    for h in spec.get("holdings", []):
        if not h or "code" not in h:
            continue
        avg = h.get("avg_price", h.get("avgPrice", 0))
        s = by_code.get(str(h["code"]))
        item = {
            "code": str(h["code"]),
            "name": h.get("name") or (s["name"] if s else str(h["code"])),
            "qty": int(h.get("qty") or 0),
            "avg_price": int(avg or 0),
        }
        if s:
            item.update({
                "market": s["market"],
                "close": s["close"],
                "signal": s["signal"],
                "signal_label": s["signal_label"],
                "score": s["score"],
                "base_score": s.get("base_score"),
                "score_adjust": s.get("score_adjust"),
                "target": s["target"],
                "stop": s["stop"],
                "rsi14": s["rsi14"],
                "vol_ratio": s["vol_ratio"],
                "disclosure_risk": s.get("disclosure_risk"),
                "disclosure_alerts": s.get("disclosure_alerts") or [],
                "supply_info": s.get("supply_info"),
                "verdict_key": s.get("verdict_key"),
                "verdict_badge": s.get("verdict_badge"),
                "verdict_tone": s.get("verdict_tone"),
                "plain_reason": s.get("plain_reason"),
                "risk_reward": s.get("risk_reward"),
                "recommended_weight_pct": s.get("recommended_weight_pct"),
                "weight_note": s.get("weight_note"),
                "trading_halted": s.get("trading_halted"),
            })
        out.append(item)
    spec["holdings"] = out
    return spec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="data/raw 캐시만 사용")
    ap.add_argument(
        "--include-holdings",
        action="store_true",
        help="보유 종목 시드를 signals.json에 넣는다(로컬 확인용). 공개 저장소로 올릴 때는 쓰지 말 것",
    )
    args = ap.parse_args()

    os.makedirs(DATA, exist_ok=True)
    universe = load_universe()
    stocks: list[dict] = []
    errors: list[dict] = []
    market_date = ""

    # 직전 signals.json — 정규장 종가 보존과 애프터마켓 값 승계에 쓴다.
    prev = load_previous_signals()
    prev_by_code = {s["code"]: s for s in (prev.get("stocks") or []) if s.get("code")} if prev else {}
    prev_market_date = (prev or {}).get("market_date")
    now_kst = naver.now_kst()
    prev_gen = parse_iso((prev or {}).get("generated_at"))
    prev_is_today = bool(prev_gen and prev_gen.astimezone(naver.KST).date() == now_kst.date())
    # 15:30 이후에 만들어진 같은 날 스냅샷이면 그 close 는 이미 정규장 종가다.
    prev_has_regular_close = bool(
        prev_is_today and prev_gen.time() >= REGULAR_CLOSE_AT
    )
    preserved_close = 0

    # 지수 5일선 상태를 먼저 구해 두어야 종목별 신규 매수 차단을 적용할 수 있다.
    indexes: dict[str, dict] = {}
    for sym, key in (("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")):
        info = index_summary(sym, offline=args.offline)
        if info:
            indexes[key] = info
    allow_new_buy = {key.upper(): bool(v.get("allow_new_buy", True)) for key, v in indexes.items()}
    for key, allowed in allow_new_buy.items():
        if not allowed:
            print(f"[info] {key} 지수가 {INDEX_MA}일선 아래 — {key} 종목 신규 매수 보류", file=sys.stderr)

    # 관찰 배지(RS 비교용) — index_summary 가 방금 갱신했거나(온라인) 캐시된 지수 일봉.
    index_rows: dict[str, list[dict]] = {}
    for sym in ("KOSPI", "KOSDAQ"):
        path = os.path.join(RAW, f"index_{sym}.json")
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    index_rows[sym] = json.load(f).get("rows") or []
            except (OSError, ValueError):
                index_rows[sym] = []

    bars_by_code: dict[str, list[dict]] = {}   # 종목코드 → 일봉 rows (주/월봉 집계용)
    for i, item in enumerate(universe, 1):
        code = item["code"]
        rows = None
        fetched_name = ""
        if not args.offline:
            try:
                payload = naver.fetch_daily(code, FETCH_COUNT)
                rows = payload["rows"]
                fetched_name = payload.get("name", "")
                if len(rows) < 65:
                    raise RuntimeError(f"일봉이 {len(rows)}개뿐 (60일선 계산 불가)")
                save_raw(code, payload)
            except Exception as exc:
                print(f"[warn] {code} {item['name']} 조회 실패: {exc}", file=sys.stderr)
                rows = None
        if rows is None:
            rows = load_raw(code)
        if rows is None:
            errors.append({"code": code, "name": item["name"], "error": "데이터 없음"})
            continue

        last_date = rows[-1]["date"]
        prev_item = prev_by_code.get(code)
        if (
            prev_has_regular_close
            and last_date == prev_market_date
            and prev_item
            and prev_item.get("close")
        ):
            # 당일 일봉 종가가 시간외·애프터마켓 체결가로 덮였을 수 있으므로
            # 저장해 둔 정규장 종가로 되돌린 뒤 지표·신호를 계산한다.
            rows = [dict(r) for r in rows]
            rows[-1]["close"] = float(prev_item["close"])
            preserved_close += 1

        try:
            result = evaluate(rows)  # 손절·목표는 14일 ATR 변동성 기준
        except Exception as exc:
            errors.append({"code": code, "name": item["name"], "error": f"계산 실패: {exc}"})
            continue
        if result is None:
            errors.append({"code": code, "name": item["name"], "error": "데이터 부족"})
            continue
        # 마지막 봉 거래량이 0이면 거래정지(사고팔 수 없음)로 본다 — 초보자 절대 진입 금지 판정용.
        result["trading_halted"] = bool(rows and float(rows[-1].get("volume") or 0) == 0)

        market = item.get("market", "KOSPI")

        # ---- 관찰 배지 — 백테스트 검증 조건(VCP·RS / 테마 초입)을 그대로 계산해 붙인다.
        # 점수·신호등·픽·주문가에는 반영하지 않는다(비침습, 실시간 검증용).
        result["strategy_flags"] = strategy_flags.compute(rows, index_rows.get(str(market).upper()))

        # ---- 공시 악재 감점 · 외국인·기관 수급 가산 (0~100점)
        flow = collect_flow(code, args.offline)
        disc = disclosure.summarize(flow["disclosures"], today=now_kst.date()) if flow["disclosure_ok"] else None
        if disc is None:
            disc = prev_disclosure(prev_item) or disclosure.empty()
        sup = supply.summarize(flow["deal_trend"]) if flow["supply_ok"] else None
        if sup is None and prev_item and prev_item.get("supply_info"):
            sup = prev_item["supply_info"]
        # 외인 보유율 20일 추이 — 이번 수집이 실패하면 직전 signals.json 값을 승계한다(없으면 None → UI 생략).
        foreign_ratio = flow["foreign_ratio"] if flow["foreign_ratio_ok"] else None
        if foreign_ratio is None and prev_item and prev_item.get("foreign_ratio"):
            foreign_ratio = prev_item["foreign_ratio"]
        bonus = int((sup or {}).get("bonus") or 0)
        penalty = int(disc["penalty"])
        base_score = int(result["score"])
        adjusted = max(0, min(100, base_score + bonus - penalty))
        result["base_score"] = base_score
        result["score_adjust"] = {"supply": bonus, "disclosure": -penalty, "total": adjusted - base_score}
        if adjusted != base_score:
            result["score"] = adjusted
            result["signal"], result["signal_label"] = signal_for_score(adjusted)
        result["disclosure_alerts"] = disc["alerts"]
        result["disclosure_recent"] = disc["recent_count"]
        result["disclosure_risk"] = disc["level"]
        result["disclosure_penalty"] = penalty
        result["disclosure_checked"] = bool(disc["checked"] and flow["disclosure_ok"])
        result["supply_info"] = sup
        result["foreign_ratio"] = foreign_ratio
        if disc["level"] == "strong":
            result["flags"] = list(result.get("flags", [])) + ["공시주의"]

        blocked = allow_new_buy.get(str(market).upper()) is False
        result["market_blocked"] = blocked
        if blocked and result["signal"] == "BUY":
            # 지수가 5일선 아래면 점수·수급이 좋아도 신규 매수 차단 → 관망으로 내린다
            result["signal"] = "WATCH"
            result["signal_label"] = "🟡 관망"
            result["flags"] = list(result.get("flags", [])) + ["지수5일선하회"]
            result["blocked_from"] = "BUY"

        # ---- 초보자용 3초 판단: verdict_badge · plain_reason · 4축 scorecard · 함정 체크 3줄
        # 기존 총점·신호등 산식은 바꾸지 않고, 그 결과를 쉬운 말로 풀어 붙인다.
        result["market"] = market
        beginner.enrich(result, sup, disc, blocked, result["trading_halted"])

        if last_date > market_date:
            market_date = last_date
        # 애프터마켓 금액은 정규장 close/change_pct와 절대 섞지 않는다.
        after_fields = {"after_price": None, "after_change_pct": None, "after_status": None}
        if (
            prev_is_today
            and last_date == prev_market_date
            and prev_item
            and prev_item.get("after_price")
        ):
            after_fields = {
                "after_price": prev_item.get("after_price"),
                "after_change_pct": prev_item.get("after_change_pct"),
                "after_status": prev_item.get("after_status") or "CLOSE",
            }
        stocks.append({
            "code": code,
            "name": item.get("name") or fetched_name or code,
            "market": market,
            "sector": item.get("sector", ""),
            "date": last_date,
            **result,
            **after_fields,
        })
        # 주/월봉 집계용 일봉 히스토리 (추가 네트워크 호출 없이 이 rows 를 그대로 쓴다)
        bars_by_code[code] = rows
        if foreign_ratio:
            print(f"      └ 외인 보유율 20일: {foreign_ratio['oldest_pct']:.2f}% → "
                  f"{foreign_ratio['latest_pct']:.2f}% ({foreign_ratio['change_pp']:+.2f}%p)")
        else:
            print("      └ 외인 보유율 20일: 확보 못 함(표시 생략)")
        print(
            f"[{i:2d}/{len(universe)}] {item['name']:<12} {result['close']:>9,}원 "
            f"{result['signal_label']} {result['score']:>3}점 {result.get('verdict_badge', '')} "
            f"{' (기술 ' + str(base_score) + ')' if result['score'] != base_score else ''} "
            f"(MA20 {result['ma20']:,} / RSI {result['rsi14']} / 거래량 {result['vol_ratio']}배)"
        )
        time.sleep(0.25)

    if not stocks:
        print("[error] 분석된 종목이 없습니다. 네트워크/캐시를 확인하세요.", file=sys.stderr)
        return 1

    stocks.sort(key=lambda s: (-s["score"], s["code"]))
    # 악재 공시(강) 종목은 오늘의 픽 후보에서 뺀다 — 점수를 깎고도 상위에 남을 수 있다.
    risk_codes = {s["code"] for s in stocks if s.get("disclosure_risk") == "strong"}
    # 거래정지(거래량 0) 종목은 점수가 높아도 매수 추천에서 뺀다(사고팔 수 없는 상태).
    halted_codes = {s["code"] for s in stocks if s.get("trading_halted")}
    eligible = [s for s in stocks if s["code"] not in risk_codes and s["code"] not in halted_codes]
    # 오늘의 픽: 매수 적합도(점수) 상위 5종목. 신규 매수 차단 시장이 있으면
    # 그 시장 종목은 "신규 매수 보류" 참고용으로 최대 5개까지 보여준다.
    blocked_markets = [k for k, v in allow_new_buy.items() if not v]
    fill_target = 5 if blocked_markets else 3
    buys = [s for s in eligible if s["signal"] == "BUY"][:5]
    picks = list(buys)
    for s in eligible:
        if len(picks) >= fill_target:
            break
        if s not in picks:
            picks.append(s)
    picks.sort(key=lambda s: -s["score"])

    # 픽에서는 빠졌지만 기술 점수만 보면 후보였을 공시 주의 종목 — 별도 경고 섹션용
    disclosure_watch = sorted(
        (s for s in stocks if s["code"] in risk_codes and (s.get("base_score") or 0) >= 60),
        key=lambda s: (-(s.get("base_score") or 0), s["code"]),
    )[:5]
    disclosure_watch = [
        {k: s.get(k) for k in (
            "code", "name", "market", "sector", "close", "change_pct", "signal", "signal_label",
            "score", "base_score", "entry", "target", "stop", "disclosure_alerts", "disclosure_recent",
            "verdict_key", "verdict_badge", "verdict_tone", "plain_reason", "risk_reward",
            "recommended_weight_pct", "weight_note",
        )} | {"strategy_flags": s.get("strategy_flags")}
        for s in disclosure_watch
    ]
    # picks 를 그대로 담으면 stocks 객체와 섞이므로 얇은 사본에 표시용 필드를 붙인다
    # advisory_only = 오늘 매수 신호가 아니라 "점수 참고용/보류" 카드
    picks = [{**s, "advisory_only": s["signal"] != "BUY"} for s in picks]

    catalog = build_catalog() if not args.offline else []
    if catalog:
        os.makedirs(DATA, exist_ok=True)
        with open(os.path.join(DATA, "catalog.json"), "w", encoding="utf-8") as f:
            json.dump({
                "generated_at": naver.now_kst().isoformat(timespec="seconds"),
                "count": len(catalog),
                "stocks": catalog,
            }, f, ensure_ascii=False, indent=1)

    # 과매도 반등 관찰 — 매수 후보(picks)와 섞지 않는 별도 목록. 많이 빠진 순으로 정렬.
    rebound = [
        {
            "code": s["code"],
            "name": s["name"],
            "market": s["market"],
            "sector": s.get("sector", ""),
            "close": s["close"],
            "change_pct": s["change_pct"],
            "after_price": s.get("after_price"),
            "after_change_pct": s.get("after_change_pct"),
            "after_status": s.get("after_status"),
            "ret5": s["ret5"],
            "rsi14": s["rsi14"],
            "deep_rebound": bool(s["ret5"] is not None and s["ret5"] <= DEEP_REBOUND_RET5_MAX),
            "strategy_flags": s.get("strategy_flags"),
        }
        for s in stocks if s.get("rebound_watch")
    ]
    rebound.sort(key=lambda s: (s["ret5"] is None, s["ret5"] or 0))

    counts = {k: sum(1 for s in stocks if s["signal"] == k) for k in ("BUY", "WATCH", "SELL")}
    holdings = load_holdings(stocks) if args.include_holdings else {"holdings": []}
    # 거시 방어 프레임(VIX·달러인덱스·미 10년물 + 경고 0~4 / 회복 0~3) — 실패해도 analyze 는 계속된다.
    try:
        macro_block = macro.build_report(indexes, offline=args.offline)
    except Exception as exc:  # 방어적: 어떤 이유로도 본 분석을 막지 않는다
        print(f"[warn] 거시 지표 계산 실패: {exc}", file=sys.stderr)
        macro_block = macro.build_report({}, offline=True)
        macro_block["checked"] = False
    payload = {
        "app": "국장 매매 타이밍",
        "version": 1,
        "generated_at": naver.now_kst().isoformat(timespec="seconds"),
        "market_date": market_date,
        "source": "네이버 금융 일봉 (fchart.stock.naver.com/sise.nhn)",
        "params": {
            "target_pct": TARGET_PCT,
            "stop_pct": STOP_PCT,
            "atr_period": 14,
            "atr_mult": 1.5,
            "stop_min_pct": 0.035,
            "stop_max_pct": 0.070,
            "target_rr": 2.0,
            "breakeven_trigger_pct": 0.03,
            "disclosure_window_days": disclosure.WINDOW_DAYS,
            "disclosure_penalty": disclosure.STRONG_PENALTY,
            "disclosure_caution_penalty": disclosure.CAUTION_PENALTY,
            "supply_days": supply.DAYS,
            "supply_bonus_max": supply.BONUS_MAX,
            "index_ma": INDEX_MA,
            "rules": (
                "3단 콤보 — ① 손절 = 1.5×ATR14(3.5~7.0% 클램프) · 목표 = 손절×2(7~14%) "
                "② +3% 도달 시 손절가를 본전(진입가)으로 이동 "
                "③ 지수(코스피·코스닥) 5일선 위에서만 신규 매수"
            ),
            "flow_rule": (
                f"공시·수급 — 최근 {disclosure.WINDOW_DAYS}일 악재 공시(유상증자·CB·BW·주식담보·"
                f"불성실공시·투자경고·중대재해·사망·공사중지·영업정지 등)는 -{disclosure.STRONG_PENALTY}점·"
                f"오늘의 픽 제외, 합병·분할·투자주의 등은 -{disclosure.CAUTION_PENALTY}점. "
                f"최근 {supply.DAYS}거래일 외국인·기관 동반 순매수는 최대 +{supply.BONUS_MAX}점(100점 상한)"
            ),
            "macro_rule": (
                "거시 방어 프레임 — VIX(시장 불안 지수)·달러인덱스(달러 강도)·미 10년물(미국 금리)을 "
                "Yahoo Finance 공개 시세로 읽어 경고 0~4단계(지수 5일선 하회, VIX 22↑·30↑, 달러인덱스 106↑, "
                "미 10년물 5.0%↑)와 회복 0~3단계(코스피·코스닥 5일선 위, VIX 18 미만)를 계산"
            ),
            "beginner_rule": (
                "3초 판단 — verdict_badge(절대 진입 금지 / 기다리기 (관망) / 분할 매수 검토)·plain_reason, "
                "손익비 (목표-현재가)/(현재가-손절가), 1% 리스크 룰 권장 비중(ATR 기준, 최대 15%), "
                "4축 scorecard(추세·타이밍·수급·거래량·리스크·공시), 함정 체크 3줄(가짜 돌파·하락 재이탈·과열·손익비), "
                "찬성·반대 한 줄 토론(debate: bull/bear/summary), 성향별 진입 3줄(style_plans: 공격형·중립형·보수형). "
                "토론 결론·성향별 안내는 verdict 와 모순되지 않게 '절대 진입 금지'면 모두 신규 진입 보류로 통일"
            ),
            "foreign_ratio_rule": (
                f"외인 보유율 {supply.FOREIGN_RATIO_DAYS}일 추이 — 네이버 종목 trend API(외국인 보유율 "
                "foreignerHoldRatio)의 최신·20거래일 전 보유율과 증감(%p). 조회 실패 시 캐시·직전 값으로 "
                "폴백하고, 값이 없으면 화면에서 생략(추정치를 만들지 않음). 점수·신호등에는 미반영"
            ),
            "bars_rule": (
                "주봉·월봉 — 이미 받은 일봉 히스토리를 주(월요일 시작 ISO 주)·월(달력 월)로 OHLCV 집계해 "
                "data/bars.json 에 저장(추가 네트워크 호출 없음). 시가=첫 거래일, 고가=최고, 저가=최저, "
                "종가=마지막 거래일, 거래량=합계. 점수·신호등에는 미반영"
            ),
            "rebound_rule": (
                f"과매도 반등 관찰(참고 전용, 매수 신호 아님) — 5일 수익률 {REBOUND_RET5_MAX}% 이하 "
                f"+ RSI14 {REBOUND_RSI_MAX:g} 미만 · {DEEP_REBOUND_RET5_MAX}% 이하는 깊은 과매도 강조"
            ),
            "rebound_ret5_max": REBOUND_RET5_MAX,
            "rebound_rsi_max": REBOUND_RSI_MAX,
            "deep_rebound_ret5_max": DEEP_REBOUND_RET5_MAX,
            "strategy_flags_rule": strategy_flags.PARAMS,
            "budget_default": 1_000_000,
            "fee_rate": DEFAULT_FEE_RATE,
            "fee_presets": FEE_PRESETS,
            "tax_rate": TAX_RATE,
            "tick_table": "KRX 호가단위: <2,000원 1원 / ~5,000원 5원 / ~20,000원 10원 / ~50,000원 50원 / ~200,000원 100원 / ~500,000원 500원 / 이상 1,000원",
        },
        "summary": {
            "analyzed": len(stocks),
            "buy": counts["BUY"],
            "watch": counts["WATCH"],
            "sell": counts["SELL"],
            "avg_change_pct": round(sum(s["change_pct"] for s in stocks) / len(stocks), 2),
            "avg_score": round(sum(s["score"] for s in stocks) / len(stocks), 1),
            "blocked_buy": sum(1 for s in stocks if s.get("blocked_from") == "BUY"),
            "blocked_markets": blocked_markets,
            "rebound_watch": len(rebound),
            "disclosure_risk": len(risk_codes),
            "disclosure_caution": sum(1 for s in stocks if s.get("disclosure_risk") == "caution"),
            "disclosure_watch": len(disclosure_watch),
            "supply_bonus": sum(1 for s in stocks if (s.get("score_adjust") or {}).get("supply")),
            "disclosure_checked": sum(1 for s in stocks if s.get("disclosure_checked")),
            "foreign_ratio_ok": sum(1 for s in stocks if s.get("foreign_ratio")),
            "obs_vcp_rs": sum(1 for s in stocks if (s.get("strategy_flags") or {}).get("vcp_rs")),
            "obs_theme_early": sum(1 for s in stocks if (s.get("strategy_flags") or {}).get("theme_early")),
            "obs_d_or": sum(1 for s in stocks if (s.get("strategy_flags") or {}).get("d_or")),
            "trading_halted": len(halted_codes),
            "verdict_no_entry": sum(1 for s in stocks if s.get("verdict_key") == "no_entry"),
            "verdict_wait": sum(1 for s in stocks if s.get("verdict_key") == "wait"),
            "verdict_buy_split": sum(1 for s in stocks if s.get("verdict_key") == "buy_split"),
            "macro_warning_level": macro_block["warning"]["level"],
            "macro_recovery_level": macro_block["recovery"]["level"],
        },
        "index": indexes,
        "macro": macro_block,
        "rebound_watch": rebound,
        "disclosure_watch": disclosure_watch,
        "holdings_seed": holdings,
        "picks": picks,
        "stocks": stocks,
        "errors": errors,
        "regular_close_preserved": preserved_close,
    }

    with open(os.path.join(DATA, "signals.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    # 주/월봉 집계 — 이미 받아 둔 일봉 히스토리(rows)로 일·주·월 봉을 만들어 data/bars.json 에 쓴다.
    # signals.json 이 매 페이지마다 읽는 파일이라 차트용 봉 데이터는 따로 분리한다(상세 시트 열 때 지연 로드).
    bars_payload = bars.build_payload(bars_by_code, market_date, payload["generated_at"])
    with open(os.path.join(DATA, "bars.json"), "w", encoding="utf-8") as f:
        json.dump(bars_payload, f, ensure_ascii=False, separators=(",", ":"))

    # 추천 기록(성과 트래킹용) — 기준일별 스냅샷 저장, 같은 기준일은 덮어씀
    os.makedirs(HIST, exist_ok=True)
    snapshot = {
        "market_date": market_date,
        "generated_at": payload["generated_at"],
        "index": {k: {"level": v["level"], "ma5": v["ma5"], "allow_new_buy": v["allow_new_buy"]}
                  for k, v in indexes.items()},
        "picks": [
            {k: s[k] for k in ("code", "name", "market", "close", "signal", "signal_label",
                               "score", "entry", "target", "stop", "target_pct", "stop_pct",
                               "atr_pct", "market_blocked", "advisory_only") if k in s}
            for s in picks
        ],
        "all": [
            {k: s[k] for k in ("code", "name", "signal", "score", "close", "entry", "target",
                               "stop", "atr_pct", "market_blocked") if k in s}
            for s in stocks
        ],
    }
    with open(os.path.join(HIST, f"{market_date}.json"), "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)

    hist_files = sorted(x for x in os.listdir(HIST) if x.endswith(".json") and x != "index.json")
    index = []
    for name in hist_files:
        with open(os.path.join(HIST, name), encoding="utf-8") as f:
            snap = json.load(f)
        index.append({"market_date": snap["market_date"], "picks": snap["picks"]})
    with open(os.path.join(HIST, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_at": payload["generated_at"], "records": index}, f,
                  ensure_ascii=False, indent=1)

    print()
    print(f"기준일 {market_date} · 분석 {len(stocks)}종목 · 매수 {counts['BUY']} / 관망 {counts['WATCH']} / 주의 {counts['SELL']}")
    print(f"공시 주의 {len(risk_codes)}종목(픽 제외 {len(disclosure_watch)}) · 수급 가산 {payload['summary']['supply_bonus']}종목 · 공시 조회 {payload['summary']['disclosure_checked']}/{len(stocks)}")
    print(f"3초 판단 — 절대 진입 금지 {payload['summary']['verdict_no_entry']} / 기다리기 {payload['summary']['verdict_wait']} / 분할 매수 검토 {payload['summary']['verdict_buy_split']} · 거래정지 {len(halted_codes)}종목")
    print(f"외인 보유율 20일 추이 {payload['summary']['foreign_ratio_ok']}/{len(stocks)}종목 확보 · 주/월봉 {bars_payload['count']}종목 → data/bars.json")
    print(f"거시 방어 — 경고 {macro_block['warning']['level']}/{macro_block['warning']['max']} {macro_block['warning']['label']} · "
          f"회복 {macro_block['recovery']['level']}/{macro_block['recovery']['max']} {macro_block['recovery']['label']} · "
          f"{macro_block['conclusion']['title']}")
    print("오늘의 픽:", ", ".join(f"{s['name']}({s['score']})" for s in picks))
    if errors:
        print(f"실패 {len(errors)}건:", errors, file=sys.stderr)
    print(f"저장: {os.path.join('data', 'signals.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
