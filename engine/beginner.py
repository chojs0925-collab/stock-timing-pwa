#!/usr/bin/env python3
"""초보자용 '3초 판단' — verdict_badge · plain_reason · 4축 scorecard · 함정 체크 3줄.

기존 총점(score)·신호등(signal) 산식은 건드리지 않고, 그 결과를 초보자가 3초 만에
이해할 수 있는 쉬운 말로 풀어쓴다. analyze.py 가 종목별 dict(result)를 넘겨준다.

- verdict: 절대 진입 금지 / 기다리기 (관망) / 분할 매수 검토
- plain_reason: 2문장 이내 쉬운 해석
- scorecard: 추세 · 타이밍 · 수급·거래량 · 리스크·공시 (각 0~100점)
- trap_checks: 가짜 돌파/윗꼬리 · 하락 재이탈 · 과열·손익비
"""
from __future__ import annotations

VERDICT_NO_ENTRY = "절대 진입 금지"
VERDICT_WAIT = "기다리기 (관망)"
VERDICT_BUY_SPLIT = "분할 매수 검토"

# 분할 매수 검토는 손익비가 이 값 이상일 때만 낸다(아니면 기다리기).
RISK_REWARD_MIN_BUY = 1.5

MARKET_KR = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}

AXIS_META = {
    "trend": ("추세", "오르는 길 위에 있나?"),
    "timing": ("타이밍", "너무 급하게 오르지 않고 적당히 쉬었나?"),
    "flow": ("수급·거래량", "큰손(외인·기관)이 사고 있나?"),
    "risk": ("리스크·공시", "갑작스런 악재나 주의 딱지는 없나?"),
}


def _level(score: int) -> str:
    if score >= 70:
        return "good"
    if score >= 45:
        return "mid"
    return "warn"


def _first_alert(alerts: list, level: str) -> dict | None:
    for a in alerts or []:
        if isinstance(a, dict) and a.get("level") == level:
            return a
    return None


# ------------------------------------------------------------ 4축 스코어카드
def build_scorecard(s: dict, sup: dict | None, disc: dict | None,
                    blocked: bool, halted: bool) -> list[dict]:
    """기존 점수 구성(추세 40 · RSI 25 · 거래량 20 · 눌림 15)을 네 갈래로 나눠 보여준다."""
    parts = s.get("score_parts") or {}
    trend_pts = float(parts.get("trend", 0) or 0)
    timing_pts = float(parts.get("rsi", 0) or 0) + float(parts.get("pullback", 0) or 0)
    volume_pts = float(parts.get("volume", 0) or 0)
    bonus = int((sup or {}).get("bonus") or 0)

    trend_score = int(round(trend_pts / 40 * 100))
    timing_score = int(round(timing_pts / 40 * 100))
    flow_score = int(round(volume_pts / 20 * 70 + min(8, max(0, bonus)) / 8 * 30))

    alerts = (disc or {}).get("alerts") or []
    strong = _first_alert(alerts, "strong")
    caution = _first_alert(alerts, "caution")
    flags = s.get("flags") or []
    rsi14 = float(s.get("rsi14") or 0)

    # 리스크·공시 — 100점에서 악재만큼 깎는다.
    risk_score = 100
    if strong:
        risk_score -= 80
    elif caution:
        risk_score -= 35
    if halted:
        risk_score -= 90
    if blocked:
        risk_score -= 25
    if "과열" in flags or rsi14 >= 75:
        risk_score -= 15
    if "역배열" in flags:
        risk_score -= 15
    if "추세훼손" in flags:
        risk_score -= 20
    risk_score = max(0, min(100, risk_score))

    close = float(s.get("close") or 0)
    ma20 = float(s.get("ma20") or 0)
    ma60 = float(s.get("ma60") or 0)
    vol = float(s.get("vol_ratio") or 0)
    dd = float(s.get("drawdown_from_high20") or 0)
    market = MARKET_KR.get(str(s.get("market") or "").upper(), s.get("market") or "시장")

    # ---- 추세
    if close > ma20 and ma20 > ma60:
        trend_note = "20일선 위에 있고 20일선이 60일선보다 위(정배열)예요. 오르는 길 위에 있어요."
    elif close < ma20 and ma20 < ma60:
        trend_note = "20일선 아래이고 20일선도 60일선보다 아래(역배열)예요. 내려가는 길이에요."
    elif close > ma20:
        trend_note = "20일선은 지키고 있지만 60일선과 아직 방향이 엇갈려요."
    else:
        trend_note = f"20일선({ma20:,.0f}원) 아래로 내려와 있어요."

    # ---- 타이밍
    if rsi14 >= 75:
        timing_note = f"RSI {rsi14:.1f}로 너무 급하게 올라 과열권이에요."
    elif rsi14 >= 70:
        timing_note = f"RSI {rsi14:.1f}로 단기 과열에 가까워요."
    elif -8 <= dd <= -2:
        timing_note = f"최근 고점에서 {abs(dd):.1f}% 눌려 적당히 쉬어간 자리예요."
    elif dd > -2:
        timing_note = "고점 부근이라 따라 사면 부담스러워요."
    elif rsi14 <= 30:
        timing_note = f"RSI {rsi14:.1f}로 너무 많이 빠진(과매도) 상태예요."
    elif dd <= -12:
        timing_note = f"고점 대비 {abs(dd):.0f}% 빠져서 반등 확인이 먼저예요."
    else:
        timing_note = f"RSI {rsi14:.1f}로 보통(중립) 구간이에요."

    # ---- 수급·거래량
    if vol >= 1.5:
        vol_note = f"거래량이 20일 평균의 {vol:.1f}배로 활발해요."
    elif vol >= 0.8:
        vol_note = "거래량은 평소와 비슷해요."
    else:
        vol_note = "거래량이 평소보다 적어 관심이 식었어요."
    sup_label = (sup or {}).get("label") or ""
    if bonus > 0 and sup_label:
        sup_note = f"큰손은 {sup_label}예요."
    else:
        sup_note = "외국인·기관이 사는 흐름은 아직 약해요."
    flow_note = f"{vol_note} {sup_note}"

    # ---- 리스크·공시
    disc_penalty = int((disc or {}).get("penalty") or 0)
    if halted:
        risk_note = "거래가 멈춘(거래정지) 종목이라 사고팔기 어려워요."
    elif strong:
        risk_note = f"악재 공시({strong.get('label')})가 있어 {disc_penalty or 15}점 깎였어요. 오늘의 픽에서 빠져요."
    elif caution:
        risk_note = f"주의 공시({caution.get('label')})가 있어 {disc_penalty or 5}점 깎였어요."
    elif blocked:
        risk_note = f"{market} 지수가 5일선 아래라 신규 매수가 보류돼요."
    elif s.get("disclosure_checked") is False:
        risk_note = "공시 정보를 확인하지 못했어요 — 이번 계산에는 공시 감점을 넣지 못했어요."
    else:
        risk_note = "최근 14일 악재 공시가 없어요."
    if blocked and (halted or strong or caution):
        risk_note += f" {market} 지수가 5일선 아래라 신규 매수도 막혀 있어요."

    rows = [
        ("trend", trend_score, trend_note),
        ("timing", timing_score, timing_note),
        ("flow", flow_score, flow_note),
        ("risk", risk_score, risk_note),
    ]
    out = []
    for key, score, note in rows:
        label, question = AXIS_META[key]
        out.append({"key": key, "label": label, "question": question,
                    "score": int(score), "level": _level(int(score)), "note": note})
    return out


# ------------------------------------------------------------ 함정 체크 3줄
def build_trap_checks(s: dict) -> list[dict]:
    close = float(s.get("close") or 0)
    ma20 = float(s.get("ma20") or 0)
    rsi14 = float(s.get("rsi14") or 0)
    rr = s.get("risk_reward")
    wick_ratio = float(s.get("upper_wick_ratio") or 0)
    wick_pct = float(s.get("upper_wick_pct") or 0)

    # 1) 가짜 돌파 · 윗꼬리 — 장중 고가에서 밀린 정도
    wick_warn = wick_ratio >= 0.45 and wick_pct >= 1.0
    if wick_warn:
        wick_note = f"장중 고점보다 {wick_pct:.1f}% 밀려 윗꼬리가 길어요. 따라 사기 전에 한 번 더 확인하세요."
    else:
        wick_note = "장중 고점에서 크게 밀리지 않았어요."

    # 2) 하락 재이탈 — 20일선 아래로 다시 떨어졌는지
    below20 = close < ma20
    below_note = (f"20일선({ma20:,.0f}원) 아래로 다시 내려왔어요. 반등이 가짜일 수 있어요."
                  if below20 else "20일선 위를 지키고 있어요.")

    # 3) 과열 · 손익비 — RSI 70↑ 또는 손익비 1:1.2 미만
    rr_low = rr is not None and float(rr) < 1.2
    rsi_hot = rsi14 >= 70
    if rsi_hot and rr_low:
        hot_note = f"RSI {rsi14:.1f}로 과열이고 손익비도 1:{float(rr):.1f}로 낮아요."
    elif rsi_hot:
        hot_note = f"RSI {rsi14:.1f}로 과열이에요. 지금 따라 사면 위험해요."
    elif rr_low:
        hot_note = f"손익비가 1:{float(rr):.1f}로 손실 대비 이득이 작아요."
    else:
        rr_txt = f"{float(rr):.1f}" if rr is not None else "-"
        hot_note = f"RSI {rsi14:.1f}로 과열이 아니고 손익비도 1:{rr_txt}으로 괜찮아요."

    checks = [
        ("fake_breakout", "가짜 돌파·윗꼬리 주의", not wick_warn, wick_note),
        ("rebreak", "하락 재이탈 주의", not below20, below_note),
        ("overheat_rr", "과열·손익비 주의", not (rsi_hot or rr_low), hot_note),
    ]
    return [{"key": k, "label": label, "ok": ok, "icon": "✓" if ok else "⚠", "note": note}
            for k, label, ok, note in checks]


# ------------------------------------------------------- 3초 판단(라벨·이유)
def build_verdict(s: dict, disc: dict | None, blocked: bool, halted: bool) -> dict:
    """signal·공시·시장 차단·거래정지·손익비를 합쳐 초보자용 결론을 만든다."""
    market = MARKET_KR.get(str(s.get("market") or "").upper(), s.get("market") or "시장")
    alerts = (disc or {}).get("alerts") or []
    strong = _first_alert(alerts, "strong")
    caution = _first_alert(alerts, "caution")
    rr = s.get("risk_reward")
    rr_val = float(rr) if rr is not None else None
    stop = int(s.get("stop") or 0)
    signal = s.get("signal")
    score = s.get("score")
    rsi14 = float(s.get("rsi14") or 0)
    flags = s.get("flags") or []

    def out(key, badge, tone, reason):
        return {"key": key, "badge": badge, "tone": tone, "plain_reason": reason}

    # 1) 거래정지 — 사고팔 수 없는 상태
    if halted:
        return out("no_entry", VERDICT_NO_ENTRY, "red",
                   "지금은 거래가 멈춘(거래정지) 종목이라 사고팔 수 없는 상태예요. 절대 진입하면 안 돼요.")

    # 2) 강한 악재 공시 (중대재해·거래정지 예고·유상증자·투자경고 등)
    if strong:
        label = str(strong.get("label") or "")
        title = str(strong.get("title") or "")
        if label == "중대재해":
            reason = "지금은 중대재해 공시가 나와 주가가 크게 흔들릴 수 있는 상태이니 절대 진입하면 안 돼요."
        elif label == "사망":
            reason = "지금은 사망사고 관련 공시가 나와 주가가 크게 흔들릴 수 있는 상태이니 절대 진입하면 안 돼요."
        elif label in ("공사중지", "영업정지"):
            reason = f"지금은 {label} 공시가 나와 회사 영업에 차질이 생길 수 있는 상태이니 절대 진입하면 안 돼요."
        elif "거래정지" in title:
            reason = "지금은 매매거래정지 예고·지정 공시가 나와 거래가 멈출 수 있는 상태이니 절대 진입하면 안 돼요."
        elif label == "투자경고·위험":
            reason = "지금은 투자경고·위험 종목 공시가 나온 상태라 절대 진입하면 안 돼요."
        else:
            reason = f"지금은 {label} 공시(악재)가 나와 주가가 크게 흔들릴 수 있는 상태이니 절대 진입하면 안 돼요."
        return out("no_entry", VERDICT_NO_ENTRY, "red", reason)

    # 3) 손익비 극악 — 오를 폭보다 떨어질 폭이 큰 자리
    if rr_val is not None and rr_val < 1.0:
        return out("no_entry", VERDICT_NO_ENTRY, "red",
                   f"지금은 오를 폭보다 떨어질 폭이 커서(손익비 1:{rr_val:.1f}) 따라 사기 불리한 자리예요. 절대 진입하면 안 돼요.")

    # 4) 🔴 주의 — 추세가 무너진 상태
    if signal == "SELL":
        return out("no_entry", VERDICT_NO_ENTRY, "red",
                   f"지금은 주가 흐름이 무너진 상태예요({score}점). 신규 매수는 절대 하지 말고, "
                   f"가지고 있다면 손절가 {stop:,}원 아래로 내려갈 때 정리하세요.")

    # 5) 지수 5일선 아래 — 그 시장 신규 매수 차단
    if blocked:
        if s.get("blocked_from") == "BUY":
            reason = (f"지금은 {market} 전체가 5일선 아래라 약한 흐름이에요. "
                      "점수는 좋아도 지금은 절대 진입하면 안 되고, 지수가 5일선 위로 올라올 때까지 기다리세요.")
        else:
            reason = f"지금은 {market} 전체가 5일선 아래라 약한 흐름이니 당장 사지 말고 기다리세요."
        return out("no_entry", VERDICT_NO_ENTRY, "red", reason)

    # 6) 🟢 매수 + 허용 시장
    if signal == "BUY":
        if rr_val is not None and rr_val < RISK_REWARD_MIN_BUY:
            return out("wait", VERDICT_WAIT, "amber",
                       f"지금은 매수 신호이긴 하지만 손익비가 1:{rr_val:.1f}로 아직 충분하지 않아요. 조금 더 좋은 자리를 기다리세요.")
        rr_txt = f"{rr_val:.1f}" if rr_val is not None else "-"
        if caution:
            return out("buy_split", VERDICT_BUY_SPLIT, "green",
                       f"지금은 오르는 흐름 위에 있지만 주의 공시({caution.get('label')})가 있어요. "
                       f"한 번에 다 사지 말고 계획 금액의 절반만 나눠 사고, {stop:,}원 아래면 정리하세요.")
        return out("buy_split", VERDICT_BUY_SPLIT, "green",
                   f"지금은 오르는 흐름 위에 있고 손익비도 1:{rr_txt}으로 괜찮은 자리예요. "
                   f"한 번에 다 사지 말고 계획 금액의 절반만 나눠 사고, {stop:,}원 아래면 정리하세요.")

    # 7) 나머지 = 🟡 관망 (허용 시장)
    if rsi14 >= 70 or "과열" in flags:
        return out("wait", VERDICT_WAIT, "amber",
                   f"지금은 단기 과열 상태예요(RSI {rsi14:.1f}). 따라 사지 말고 조금 식은 뒤를 기다리세요.")
    if float(s.get("close") or 0) < float(s.get("ma20") or 0):
        return out("wait", VERDICT_WAIT, "amber",
                   "지금은 20일선 아래라 추세가 아직 완성되지 않았어요. 매수는 지켜보고 기다리세요.")
    return out("wait", VERDICT_WAIT, "amber",
               f"지금은 점수가 매수 문턱(70점)에 못 미쳤어요({score}점). 서두르지 말고 조금 더 지켜보며 기다리세요.")


def enrich(s: dict, sup: dict | None, disc: dict | None,
           market_blocked: bool, halted: bool) -> dict:
    """analyze.py 가 종목 dict에 붙일 초보자용 필드를 한 번에 계산한다."""
    verdict = build_verdict(s, disc, market_blocked, halted)
    s["verdict_key"] = verdict["key"]
    s["verdict_badge"] = verdict["badge"]
    s["verdict_tone"] = verdict["tone"]
    s["plain_reason"] = verdict["plain_reason"]
    s["scorecard"] = build_scorecard(s, sup, disc, market_blocked, halted)
    s["trap_checks"] = build_trap_checks(s)
    s["trap_warn_count"] = sum(1 for t in s["trap_checks"] if not t["ok"])
    return s
