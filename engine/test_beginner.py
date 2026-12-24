#!/usr/bin/env python3
"""초보자용 3초 판단(engine/beginner.py) 단위 테스트. 실행: python3 engine/test_beginner.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import beginner  # noqa: E402

failures = []


def eq(actual, expected, label):
    if actual != expected:
        failures.append(f"{label}: {actual} != {expected}")
        print(f"[FAIL] {label}: {actual} != {expected}")
    else:
        print(f"[PASS] {label}: {actual}")


def ok(cond, label, detail=""):
    if not cond:
        failures.append(f"{label}: {detail}")
        print(f"[FAIL] {label}: {detail}")
    else:
        print(f"[PASS] {label}: {detail}")


def make_stock(**kw):
    """evaluate() 결과와 비슷한 최소 종목 dict."""
    base = {
        "code": "000000", "name": "테스트", "market": "KOSPI", "close": 10_000,
        "ma20": 9_500, "ma60": 9_000, "rsi14": 55.0, "vol_ratio": 1.1,
        "drawdown_from_high20": -4.0, "high20": 10_500,
        "score": 80, "signal": "BUY", "signal_label": "🟢 매수",
        "stop": 9_300, "target": 11_400, "entry": 10_000,
        "risk_reward": 2.0, "recommended_weight_pct": 15,
        "weight_note": "한 종목에 몰지 말고 전체 돈의 15% 이하로 나눠 담는 걸 권장해요",
        "atr_pct": 6.0, "flags": [], "disclosure_risk": None, "disclosure_penalty": 0,
        "disclosure_checked": True, "score_parts": {"trend": 40, "rsi": 21, "volume": 16, "pullback": 15},
        "upper_wick_ratio": 0.1, "upper_wick_pct": 0.3, "blocked_from": None,
        "market_blocked": False, "trading_halted": False,
    }
    base.update(kw)
    return base


def disc(level=None, label=None, title=None):
    if not level:
        return {"level": None, "penalty": 0, "alerts": []}
    return {"level": level, "penalty": 15 if level == "strong" else 5,
            "alerts": [{"date": "2026-12-24", "title": title or "테스트 공시", "level": level, "label": label or "유상증자"}]}


# ---- 절대 진입 금지: 중대재해 (GS건설 2026-12-24 사례) -------------------
gs = make_stock(name="GS건설", score=86, signal="BUY", disclosure_risk="strong")
v = beginner.build_verdict(gs, disc("strong", "중대재해", "지에스건설(주) 중대재해 발생"), blocked=False, halted=False)
eq((v["key"], v["badge"], v["tone"]), ("no_entry", "절대 진입 금지", "red"), "중대재해 = 절대 진입 금지")
ok("중대재해" in v["plain_reason"] and "절대 진입하면 안 돼요" in v["plain_reason"], "중대재해 쉬운 이유", v["plain_reason"])

# ---- 절대 진입 금지: 거래정지(거래량 0) ---------------------------------
h = beginner.build_verdict(make_stock(name="아시아나항공", signal="BUY", score=81),
                           disc(), blocked=False, halted=True)
eq((h["key"], h["badge"]), ("no_entry", "절대 진입 금지"), "거래정지 = 절대 진입 금지")
ok("거래가 멈춘" in h["plain_reason"], "거래정지 쉬운 이유", h["plain_reason"])

# ---- 절대 진입 금지: 코스닥 5일선 하회(매수 차단) ------------------------
b1 = beginner.build_verdict(make_stock(market="KOSDAQ", signal="WATCH", score=95, blocked_from="BUY"),
                            disc(), blocked=True, halted=False)
eq((b1["key"], b1["badge"]), ("no_entry", "절대 진입 금지"), "지수 5일선 하회 = 절대 진입 금지")
ok("코스닥 전체가 5일선 아래" in b1["plain_reason"], "코스닥 5일선 이유(시장 이름)", b1["plain_reason"])
b2 = beginner.build_verdict(make_stock(market="KOSDAQ", signal="WATCH", score=55),
                            disc(), blocked=True, halted=False)
eq(b2["badge"], "절대 진입 금지", "코스닥 관망도 절대 진입 금지")
ok("당장 사지 말고 기다리세요" in b2["plain_reason"], "코스닥 관망 이유", b2["plain_reason"])

# ---- 절대 진입 금지: 손익비 극악 ----------------------------------------
rr = beginner.build_verdict(make_stock(risk_reward=0.5), disc(), blocked=False, halted=False)
eq(rr["badge"], "절대 진입 금지", "손익비 1:0.5 = 절대 진입 금지")
ok("손익비 1:0.5" in rr["plain_reason"], "손익비 쉬운 이유", rr["plain_reason"])

# ---- 절대 진입 금지: 🔴 주의 --------------------------------------------
sell = beginner.build_verdict(make_stock(signal="SELL", signal_label="🔴 주의", score=40),
                              disc(), blocked=False, halted=False)
eq(sell["badge"], "절대 진입 금지", "🔴 주의 = 절대 진입 금지")
ok("무너진" in sell["plain_reason"] and "9,300원" in sell["plain_reason"], "🔴 주의 이유·손절가", sell["plain_reason"])

# ---- 분할 매수 검토 ------------------------------------------------------
buy = beginner.build_verdict(make_stock(), disc(), blocked=False, halted=False)
eq((buy["key"], buy["badge"], buy["tone"]), ("buy_split", "분할 매수 검토", "green"), "🟢 매수 + 허용 시장 + 손익비 2.0")
ok("절반만 나눠 사고" in buy["plain_reason"] and "9,300원" in buy["plain_reason"], "분할 매수 이유", buy["plain_reason"])
buy_wait = beginner.build_verdict(make_stock(risk_reward=1.3), disc(), blocked=False, halted=False)
eq(buy_wait["badge"], "기다리기 (관망)", "손익비 1.3은 분할 매수 보류")
caution = beginner.build_verdict(make_stock(), disc("caution", "종속회사 증자·사채"), blocked=False, halted=False)
eq(caution["badge"], "분할 매수 검토", "주의 공시는 픽 제외 아님(분할 매수 검토)")
ok("주의 공시" in caution["plain_reason"], "주의 공시 언급", caution["plain_reason"])

# ---- 기다리기 (관망) -----------------------------------------------------
w1 = beginner.build_verdict(make_stock(signal="WATCH", signal_label="🟡 관망", score=55, close=9_000, ma20=9_500),
                            disc(), blocked=False, halted=False)
eq((w1["key"], w1["badge"], w1["tone"]), ("wait", "기다리기 (관망)", "amber"), "🟡 관망 = 기다리기")
ok("20일선 아래" in w1["plain_reason"], "관망 이유(추세 미완성)", w1["plain_reason"])
w2 = beginner.build_verdict(make_stock(signal="WATCH", signal_label="🟡 관망", score=60, rsi14=73.0),
                            disc(), blocked=False, halted=False)
ok("과열" in w2["plain_reason"], "관망 이유(과열)", w2["plain_reason"])
w3 = beginner.build_verdict(make_stock(signal="WATCH", signal_label="🟡 관망", score=47),
                            disc(), blocked=False, halted=False)
ok("70점" in w3["plain_reason"], "관망 이유(점수 미달)", w3["plain_reason"])

# ---- 4축 스코어카드 ------------------------------------------------------
sc = beginner.build_scorecard(make_stock(), {"bonus": 8, "label": "외인·기관 3일↑ 동반 순매수"},
                              disc(), blocked=False, halted=False)
eq([a["key"] for a in sc], ["trend", "timing", "flow", "risk"], "스코어카드 4축 순서")
eq([a["label"] for a in sc], ["추세", "타이밍", "수급·거래량", "리스크·공시"], "스코어카드 4축 이름")
ok(all(a["question"].endswith("?") for a in sc), "4축 쉬운 질문 문장", " / ".join(a["question"] for a in sc))
eq((sc[0]["score"], sc[1]["score"], sc[2]["score"], sc[3]["score"]), (100, 90, 86, 100), "점수 환산(추세 40→100·타이밍 36→90·수급 56+30)")
gs_sc = beginner.build_scorecard(gs, {"bonus": 5, "label": "기관 순매수 우위"},
                                 disc("strong", "중대재해"), blocked=False, halted=False)
eq(gs_sc[3]["score"], 20, "강한 악재 공시 = 리스크 축 20점")
ok("중대재해" in gs_sc[3]["note"], "리스크 축 쉬운 설명", gs_sc[3]["note"])
bl_sc = beginner.build_scorecard(make_stock(market="KOSDAQ"), None, disc(), blocked=True, halted=False)
eq(bl_sc[3]["score"], 75, "지수 5일선 하회 = 리스크 축 -25")
eq(bl_sc[2]["score"], 56, "수급 없음 = 거래량 70%만 반영(16/20×70≈56)")

# ---- 함정 체크 3줄 -------------------------------------------------------
tr = beginner.build_trap_checks(make_stock())
eq([t["key"] for t in tr], ["fake_breakout", "rebreak", "overheat_rr"], "함정 체크 3줄 순서")
eq([t["ok"] for t in tr], [True, True, True], "정상 종목 = 3개 모두 통과")
eq([t["icon"] for t in tr], ["✓", "✓", "✓"], "통과 아이콘 ✓")
tr2 = beginner.build_trap_checks(make_stock(upper_wick_ratio=0.6, upper_wick_pct=3.2, close=9_000, ma20=9_500, rsi14=72.5))
eq([t["ok"] for t in tr2], [False, False, False], "윗꼬리·20일선 이탈·과열 = 모두 주의")
eq([t["icon"] for t in tr2], ["⚠", "⚠", "⚠"], "주의 아이콘 ⚠")
ok("윗꼬리" in tr2[0]["note"] and "20일선" in tr2[1]["note"] and "과열" in tr2[2]["note"], "함정별 쉬운 설명", " / ".join(t["note"] for t in tr2))
tr3 = beginner.build_trap_checks(make_stock(risk_reward=1.1))
eq(tr3[2]["ok"], False, "손익비 1:1.2 미만 = 주의")
ok("손익비" in tr3[2]["note"], "손익비 주의 설명", tr3[2]["note"])

# ---- enrich: 기존 총점·신호는 그대로, 새 필드만 추가 ---------------------
before = make_stock(score=86, signal="BUY", signal_label="🟢 매수")
s = dict(before)
beginner.enrich(s, {"bonus": 5, "label": "기관 순매수 우위"}, disc("strong", "중대재해"), False, False)
eq((s["score"], s["signal"], s["signal_label"]), (before["score"], before["signal"], before["signal_label"]),
   "enrich는 총점·신호를 바꾸지 않음")
for key in ("verdict_key", "verdict_badge", "verdict_tone", "plain_reason", "scorecard", "trap_checks", "trap_warn_count"):
    ok(key in s, f"필드 {key} 추가")
eq(s["trap_warn_count"], sum(1 for t in s["trap_checks"] if not t["ok"]), "trap_warn_count = 주의 개수")
ok(len(s["plain_reason"].split(".")) <= 3, "plain_reason 2문장 이내", s["plain_reason"])

print()
if failures:
    print(f"[FAIL] {len(failures)}건 실패")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("전체 통과")
