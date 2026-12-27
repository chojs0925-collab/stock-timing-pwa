#!/usr/bin/env python3
"""PWA UI 자동 검증 (Playwright + 로컬 headless Chrome).

- 412x915 모바일 뷰포트 렌더링, 콘솔 에러 수집
- 탭 전환, 픽 카드 → 주문 계산 시트, 예산/수수료 토글 계산, 내 종목 추가·수정·삭제·저장 유지
- 판정단 도우미 4종: 찬성 vs 반대 토론 · 성향별 진입 3줄 · 허용 손실 계산기 · 외인 보유율 20일 · 일/주/월봉 차트
- 스크린샷: preview.png, preview-holdings.png, preview-sheet.png, preview-rules.png,
  preview-v3-detail.png, preview-v3-debate.png, preview-v3-calc.png, preview-v3-trend.png, preview-v3-blocked.png (390px)

실행(로컬 8765 서버가 떠 있는 상태):
    python3 engine/verify_ui.py
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("APP_URL", "http://127.0.0.1:8765/index.html")
CHROME = os.environ.get(
    "CHROME_BIN", "/workspace/tmp/chs/chrome-headless-shell-linux64/chrome-headless-shell"
)
LIB_PATH = os.environ.get("CHROME_LIB_PATH", "/workspace/tmp/chlibs/usr/lib/x86_64-linux-gnu")
if not os.path.isdir(LIB_PATH):
    LIB_PATH = "/workspace/tmp/libs/usr/lib/x86_64-linux-gnu"

results: list[tuple[bool, str]] = []


def load_seed() -> list[dict]:
    """내 보유 종목 시드 — 공개 저장소에 올리지 않는 data/holdings.local.json에서 읽는다."""
    path = os.path.join(ROOT, "data", "holdings.local.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    return spec.get("holdings", []) if isinstance(spec, dict) else spec


def build_import_url(seed: list[dict]) -> str:
    minimal = [
        {"code": h["code"], "name": h["name"], "qty": int(h["qty"]),
         "avgPrice": int(h.get("avg_price", h.get("avgPrice", 0)))}
        for h in seed
    ]
    raw = json.dumps(minimal, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return BASE + "#import=" + base64.urlsafe_b64encode(raw).decode("ascii")


def check(cond: bool, label: str, detail: str = "") -> None:
    results.append((bool(cond), label))
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {label}" + (f" — {detail}" if detail else ""))


def main() -> int:
    os.environ["LD_LIBRARY_PATH"] = f"{LIB_PATH}:{os.environ.get('LD_LIBRARY_PATH', '')}"
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=CHROME,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"],
        )
        ctx = browser.new_context(
            viewport={"width": 412, "height": 915},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            locale="ko-KR",
            timezone_id="Asia/Seoul",
            user_agent=(
                "Mozilla/5.0 (Linux; Android 15; SM-S928N) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36"
            ),
        )
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("requestfailed", lambda r: failed_requests.append(f"{r.url} ({r.failure})"))

        seed = load_seed()
        data = json.load(open(os.path.join(ROOT, "data", "signals.json"), encoding="utf-8"))

        page.goto(build_import_url(seed) if seed else BASE, wait_until="networkidle")
        page.wait_for_selector(".pick-card", state="attached", timeout=15000)

        # #import= 가져오기: localStorage 저장 후 주소창 해시 제거 (시드 파일이 있을 때만)
        if not seed:
            print("[skip] data/holdings.local.json 없음 — #import= 검증 건너뜀")
        else:
            check(page.evaluate("location.hash") == "", "가져오기 후 URL 해시 제거", repr(page.evaluate("location.hash")))
            stored_n = page.evaluate(
                "JSON.parse(localStorage.getItem('gj.holdings.v1')||'[]').length"
            )
            check(stored_n == len(seed), "가져오기 → localStorage 저장", f"{stored_n}/{len(seed)}종목")
            check(page.evaluate("document.querySelector('#view-holdings').classList.contains('active')"),
                  "가져오기 후 내 종목 탭으로 이동")
            page.locator('.tabbar .tab[data-tab="picks"]').click()
            page.wait_for_timeout(150)

        # ---------- 기본 렌더 ----------
        title = page.title()
        check(title == "국장 매매 타이밍", "페이지 타이틀", title)

        picks = page.locator(".pick-card").count()
        check(picks == len(data["picks"]) and picks >= 3, "픽 카드 개수", f"{picks}장")

        rows = page.locator("#allList .row").count()
        check(rows == len(data["stocks"]), "전체 종목 목록", f"{rows}행 / 분석 {data['summary']['analyzed']}종목")

        market_txt = page.locator("#marketCard").inner_text()
        check("코스피" in market_txt and "코스닥" in market_txt, "시장 지수 카드", market_txt.splitlines()[0])
        check("5일선" in market_txt, "지수 5일선 표시", [l for l in market_txt.splitlines() if "5일선" in l][0] if "5일선" in market_txt else "")
        badge_ok = ("신규 매수 가능" in market_txt) or ("신규 매수 보류" in market_txt)
        check(badge_ok, "신규 매수 가능/보류 배지", [l for l in market_txt.splitlines() if "신규 매수" in l][:2])

        idx_data = data.get("index") or {}
        blocked_markets = [k for k, v in idx_data.items() if v.get("allow_new_buy") is False]
        expected_flags = sum(1 for p in data["picks"] if str(p.get("market", "")).lower() in blocked_markets)
        flag_n = page.locator(".pick-flag").count()
        if blocked_markets:
            if expected_flags:
                check(flag_n == expected_flags and flag_n > 0, "픽 카드 신규 매수 보류 배지",
                      f"{flag_n}장 (차단 시장 {', '.join(blocked_markets)})")
            else:
                # 차단 시장이 있어도 오늘 픽이 모두 허용 시장 종목이면 보류 배지는 0장이 정상
                check(flag_n == 0, "차단 시장 종목 없음 — 픽 카드 보류 배지 없음",
                      f"차단 시장 {', '.join(blocked_markets)} · 픽 {len(data['picks'])}종목 모두 허용 시장")
        else:
            check(flag_n == 0, "지수 5일선 위 — 보류 배지 없음", f"{flag_n}장")

        body_text = page.locator("body").inner_text()
        bad = [w for w in ("NaN", "undefined", "[object Object]") if w in body_text]
        check(not bad, "깨진 값 없음", ", ".join(bad) if bad else "NaN/undefined 없음")

        # 숫자 포맷(천 단위 콤마) 확인: 첫 픽 카드 가격
        first_price = page.locator(".pick-card .pick-price b").first.inner_text()
        check(bool(re.fullmatch(r"\d{1,3}(,\d{3})*", first_price)), "가격 콤마 포맷", first_price)

        grid_labels = page.locator(".pick-card .price-grid").first.inner_text()
        check("진입가" in grid_labels and "목표" in grid_labels and "손절" in grid_labels,
              "진입·목표·손절 라벨", grid_labels.replace("\n", " "))
        vol_txt = page.locator(".pick-card .pick-vol").first.inner_text()
        check("ATR" in vol_txt and "본전" in vol_txt, "픽 카드 변동성·본전 손절 안내", vol_txt)

        # 신호등 색상 클래스
        pills = page.locator(".pick-card .pill").first.get_attribute("class")
        check("pill" in pills and any(k in pills for k in ("buy", "watch", "sell")), "신호등 배지", pills)

        # ---------- 공시·수급 배지 ----------
        sup_picks = [p for p in data["picks"] if (p.get("supply_info") or {}).get("bonus")]
        flow_badges = page.locator(".pick-card .flow-badge").count()
        check(flow_badges == len(sup_picks), "픽 카드 수급 배지",
              f"배지 {flow_badges}장 / 데이터 {len(sup_picks)}종목")
        caution_picks = [p for p in data["picks"] if p.get("disclosure_risk") == "caution"]
        pick_news = page.locator(".pick-card .news-badge").count()
        check(pick_news == len(caution_picks), "픽 카드 공시 주의 배지",
              f"배지 {pick_news}장 / 데이터 {len(caution_picks)}종목")
        check(all(p.get("disclosure_risk") != "strong" for p in data["picks"]),
              "악재 공시 종목은 픽에서 제외", f"픽 {len(data['picks'])}종목 중 악재 0")
        risk_n = sum(1 for s in data["stocks"] if s.get("disclosure_risk"))
        all_flags = page.locator("#allList .mini-flag.news").count()
        check(all_flags == risk_n, "전체 목록 공시 배지", f"{all_flags}/{risk_n}종목")
        sup_n = sum(1 for s in data["stocks"] if (s.get("supply_info") or {}).get("bonus"))
        if sup_n:
            check("외인 " in page.locator("#allList").inner_text(), "전체 목록 수급 줄 표시",
                  f"수급 가산 {sup_n}종목")

        # 그리드 3열이 뷰포트 안에 들어오는지(가로 스크롤 없음)
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(overflow <= 1, "가로 스크롤 없음", f"overflow {overflow}px")

        page.screenshot(path=os.path.join(ROOT, "preview.png"), full_page=False)
        page.screenshot(path=os.path.join(ROOT, "preview-full.png"), full_page=True)

        # ---------- 거시 방어 카드 (engine/macro.py) ----------
        macro = data.get("macro") or {}
        macro_box = page.locator("#macroCard")
        check(macro_box.is_visible(), "쉬운 시장 환경 · 거시 방어 카드", "macroCard 노출")
        macro_txt = macro_box.inner_text() if macro_box.is_visible() else ""
        for label in ("VIX(시장 불안 지수)", "달러인덱스(달러 강도)", "미 10년물(미국 금리)"):
            check(label in macro_txt, f"거시 항목 쉬운 이름 — {label}", label)
        wl = macro.get("warning") or {}
        rl = macro.get("recovery") or {}
        check("탈출·경고 단계" in macro_txt and "회복 단계" in macro_txt,
              "경고(탈출)·회복 단계 게이지",
              f"경고 {wl.get('level')}/{wl.get('max')} · 회복 {rl.get('level')}/{rl.get('max')}")
        con = macro.get("conclusion") or {}
        check(con.get("title", "") in macro_txt and con.get("detail", "")[:12] in macro_txt,
              "거시 결론 배너(행동 문장)", con.get("title", ""))
        macro_items_n = page.locator("#macroCard .macro-item").count()
        check(macro_items_n == 3 and page.locator("#macroCard .mi-bar i").count() == 3,
              "거시 지표 3개 게이지 바", f"항목 {macro_items_n}개")
        item_lines = page.locator("#macroCard .mi-line").all_inner_texts()
        check(len(item_lines) == 3 and all(len(t) > 8 for t in item_lines), "거시 한 줄 해석 문구",
              " / ".join(item_lines))
        check("출처" in macro_txt or "불러오지 못해" in macro_txt, "거시 출처·기준일 표기",
              [l for l in macro_txt.splitlines() if "출처" in l or "불러오지" in l][:1])

        # ---------- 초보자 10초 용어 안내 (접이식) ----------
        gl = page.locator("#glossary")
        check(gl.count() == 1 and not gl.evaluate("el => el.open"), "용어 사전 <details> 접힌 상태", "접힘")
        gl.locator("summary").click()
        page.wait_for_timeout(120)
        gl_txt = gl.inner_text()
        missing_terms = [t for t in ("5일선", "손익비", "물타기", "VIX", "RSI", "ATR") if t not in gl_txt]
        check(not missing_terms, "용어 사전 6개 항목(5일선·손익비·물타기·VIX·RSI·ATR)", ", ".join(missing_terms) or "6개 모두")
        missing_new = [t for t in ("주봉·월봉", "외국인 보유율", "허용 손실") if t not in gl_txt]
        check(not missing_new, "용어 사전 추가 3항목(주봉·월봉·외국인 보유율·허용 손실)", ", ".join(missing_new) or "3개 모두")
        gl.locator("summary").click()
        page.wait_for_timeout(100)

        # ---------- 3초 판단 (픽 카드) ----------
        picks_data = data["picks"]
        judge_cards = page.locator(".pick-card .judge-box").count()
        check(judge_cards == len(picks_data), "픽 카드 3초 판단 영역", f"{judge_cards}장 / 픽 {len(picks_data)}종목")
        jtxt = page.locator(".pick-card .judge-box").first.inner_text()
        missing_kw = [kw for kw in ("3초 판단", "손익비", "권장 비중", "손절가", "목표가", "현재가",
                                    "이 가격 아래면 정리", "1차 기대 가격", "한 종목 최대") if kw not in jtxt]
        check(not missing_kw, "3초 판단 4칸·쉬운 설명", ", ".join(missing_kw) or jtxt.replace("\n", " ")[:90])
        badges_shown = page.locator(".pick-card .verdict-badge").all_inner_texts()
        check(badges_shown == [p.get("verdict_badge") for p in picks_data], "픽 카드 verdict_badge = 데이터",
              " / ".join(badges_shown))
        good_verdicts = {"절대 진입 금지", "기다리기 (관망)", "분할 매수 검토"}
        check(all(b in good_verdicts for b in badges_shown), "verdict_badge 3단계 라벨",
              "·".join(sorted(set(badges_shown))))
        first_plain = page.locator(".pick-card .judge-reason").first.inner_text()
        check(first_plain == picks_data[0].get("plain_reason"), "plain_reason 데이터 = 화면", first_plain[:60])
        check(all(len((p.get("plain_reason") or "")) > 10 for p in data["stocks"]), "전 종목 plain_reason 생성",
              f"{len(data['stocks'])}종목")

        # ---------- 과매도 반등 관찰 (참고 전용 섹션) ----------
        rb = data.get("rebound_watch") or []
        heads = page.locator("#view-picks .section-head h2", has_text="과매도 반등 관찰").count()
        check(heads == 1, "과매도 반등 관찰 섹션 존재", f"{heads}개")
        order_ok = page.evaluate(
            "() => { const p=document.querySelector('#pickList'), r=document.querySelector('#reboundList'),"
            " a=document.querySelector('#allList');"
            " return !!(p && r && a) && (p.compareDocumentPosition(r) & Node.DOCUMENT_POSITION_FOLLOWING) > 0"
            " && (r.compareDocumentPosition(a) & Node.DOCUMENT_POSITION_FOLLOWING) > 0; }"
        )
        check(order_ok, "섹션 위치: 오늘의 픽 아래 · 전체 종목 위", "pickList → reboundList → allList")

        note = page.locator("#reboundNote").inner_text()
        note_bits = ["5일 -8% 이하", "RSI 30 미만", "매수 신호 아님", "1,110건",
                     "+2.0%", "58%", "-5% 이하"]
        missing = [b for b in note_bits if b not in note]
        check(not missing, "반등 관찰 안내 문구(기준·근거·주의)", note if not missing else f"누락: {missing}")

        rb_cards = page.locator("#reboundList .rebound-card").count()
        check(rb_cards == len(rb), "반등 관찰 카드 개수", f"{rb_cards}장 / 데이터 {len(rb)}종목")

        if blocked_markets:
            check(page.locator("#reboundList").is_visible() and page.locator("#reboundNote").is_visible(),
                  "지수 5일선 아래(매수 보류)에서도 섹션 노출",
                  f"차단 시장 {', '.join(blocked_markets)} · 카드 {rb_cards}장")

        if rb:
            first_txt = page.locator("#reboundList .rebound-card").first.inner_text()
            top = rb[0]
            check(top["name"] in first_txt and top["code"] in first_txt and top["market"] in first_txt,
                  "반등 카드 종목명·코드·시장", f"{top['name']} {top['code']} {top['market']}")
            check(f"{top['close']:,}" in first_txt and f"{top['ret5']:.1f}%" in first_txt,
                  "반등 카드 현재가·5일 수익률", first_txt.replace("\n", " "))
            check(f"RSI {top['rsi14']}" in first_txt, "반등 카드 RSI", f"RSI {top['rsi14']}")
            check(f"{top['change_pct']:+.2f}%" in first_txt, "반등 카드 당일 등락률",
                  f"{top['change_pct']:+.2f}%")
            no_plan = all(w not in first_txt for w in ("목표", "손절", "ATR"))
            check(no_plan, "반등 카드에 ATR 목표·손절 없음", first_txt.replace("\n", " "))

            rets_txt = page.evaluate(
                "() => Array.from(document.querySelectorAll('#reboundList .rebound-card'))"
                ".map(c => (c.querySelector('.rb-row .rb-chip b')||{}).textContent || '')"
            )
            rets = [float(t.replace("%", "").replace("+", "")) for t in rets_txt if t]
            check(rets == sorted(rets), "정렬: 5일 낙폭 큰 순", ", ".join(f"{v:.2f}%" for v in rets))

            deep_n = sum(1 for s in rb if s.get("deep_rebound"))
            deep_badges = page.locator("#reboundList .rebound-badge").count()
            check(deep_badges == deep_n, "깊은 과매도 배지(-12% 이하만)",
                  f"배지 {deep_badges}개 / 데이터 {deep_n}개")

            # 깊은 과매도 배지 렌더(데이터에 없어도 템플릿 검증) + 클릭 → 상세 시트
            page.evaluate(
                "() => { window.__rbBackup = state.data.rebound_watch;"
                " state.data.rebound_watch = [{code:'000270', name:'기아', market:'KOSPI',"
                " close:86400, change_pct:-1.14, ret5:-12.4, rsi14:22.1, deep_rebound:true}];"
                " renderRebound(); }"
            )
            deep_txt = page.locator("#reboundList .rebound-card").first.inner_text()
            check("깊은 과매도" in deep_txt, "깊은 과매도 배지 표시", deep_txt.replace("\n", " "))
            page.evaluate(
                "() => { state.data.rebound_watch = window.__rbBackup; renderRebound(); }"
            )

            page.locator("#reboundList .rebound-card").first.click()
            page.wait_for_selector("#sheet:not(.hidden)")
            check(page.locator("#sheetTitle").inner_text() == top["name"],
                  "반등 카드 클릭 → 종목 상세 시트", page.locator("#sheetTitle").inner_text())
            check("3단 콤보" in page.locator("#sheet").inner_text(), "상세 시트 3단 콤보 확인 가능")
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(250)

        # 빈 목록 안내 문구(오늘 0종목인 날의 화면)
        page.evaluate(
            "() => { window.__rbBackup2 = state.data.rebound_watch;"
            " state.data.rebound_watch = []; renderRebound(); }"
        )
        empty_txt = page.locator("#reboundList").inner_text()
        check("급락 반등 관찰 종목이 없어요" in empty_txt, "반등 관찰 0종목 빈 안내", empty_txt)
        page.evaluate("() => { state.data.rebound_watch = window.__rbBackup2; renderRebound(); }")
        check(page.locator("#reboundList .rebound-card").count() == len(rb), "반등 목록 복원", f"{len(rb)}장")

        # ---------- 공시 주의 · 픽 제외 섹션 ----------
        dw = data.get("disclosure_watch") or []
        risk_head = page.locator("#newsRiskHead")
        risk_cards = page.locator("#newsRiskList .risk-card").count()
        if dw:
            check(risk_head.is_visible() and risk_cards == len(dw), "공시 주의(픽 제외) 섹션",
                  f"{risk_cards}장 / 데이터 {len(dw)}종목")
            top = dw[0]
            first_txt = page.locator("#newsRiskList .risk-card").first.inner_text()
            check(top["name"] in first_txt and top["disclosure_alerts"][0]["label"] in first_txt,
                  "공시 주의 카드 종목·사유", first_txt.replace("\n", " ")[:120])
            check(f"-{top.get('disclosure_penalty', 15)}" in first_txt, "공시 감점 표시",
                  f"-{top.get('disclosure_penalty', 15)}점")
            page.locator("#newsRiskList .risk-card").first.click()
            page.wait_for_selector("#sheet:not(.hidden)")
            sheet_txt = page.locator("#sheet").inner_text()
            check(page.locator("#sheetTitle").inner_text() == top["name"],
                  "공시 주의 카드 → 상세 시트", page.locator("#sheetTitle").inner_text())
            check("수급 · 공시" in sheet_txt and top["disclosure_alerts"][0]["title"][:12] in sheet_txt,
                  "시트 공시 내역 표시", [l for l in sheet_txt.splitlines() if "공시" in l][:2])
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(250)
        else:
            check(not risk_head.is_visible() and risk_cards == 0, "공시 주의 없음 — 섹션 숨김", "0장")

        # ---------- 시트: 예산 계산 ----------
        first_card = page.locator(".pick-card").first
        first_code = first_card.get_attribute("data-code")
        stock = next(s for s in data["stocks"] if s["code"] == first_code)
        first_card.locator(".pick-cta").click()
        page.wait_for_selector("#sheet:not(.hidden)")
        check(page.locator("#sheetTitle").inner_text() == stock["name"], "시트 열림 · 종목명", stock["name"])

        qty_txt = page.locator("#calcGrid .calc-cell").first.inner_text()
        expected_qty = int(1_000_000 // stock["entry"])
        check(f"{expected_qty}주" in qty_txt, "기본 예산 100만원 수량", qty_txt.splitlines()[1] if len(qty_txt.splitlines()) > 1 else qty_txt)

        combo_txt = page.locator("#sheet .combo-grid").inner_text().replace(" ", "")
        check("목표" in combo_txt and "손절" in combo_txt and "본전손절" in combo_txt,
              "시트 3단 콤보 기준", combo_txt.replace("\n", " "))
        want_t = f"+{stock['target_pct']:.1f}%"
        want_s = f"{stock['stop_pct']:.1f}%"
        check(want_t in combo_txt and want_s in combo_txt, "시트 동적 목표·손절 %",
              f"{want_t} / {want_s}")
        sheet_txt = page.locator("#sheet").inner_text()
        check("ATR" in sheet_txt, "시트 ATR 변동성 표시", [l for l in sheet_txt.splitlines() if "ATR" in l][:1])

        # 수급 · 공시 섹션 (픽 종목 기준)
        check("수급 · 공시" in sheet_txt, "시트 수급·공시 섹션",
              [l for l in sheet_txt.splitlines() if "수급" in l][:1])
        sup = stock.get("supply_info") or {}
        if sup:
            check(f"{sup['foreign_buy_days']}/5일" in sheet_txt and f"{sup['organ_buy_days']}/5일" in sheet_txt,
                  "시트 외인·기관 순매수 일수", f"외인 {sup['foreign_buy_days']}/5 · 기관 {sup['organ_buy_days']}/5")
        base = stock.get("base_score", stock["score"])
        check(f"기술 {base}점" in sheet_txt, "시트 기술 점수·가산·감점 분해",
              [l for l in sheet_txt.splitlines() if "기술" in l][:1])

        page.locator('#quickChips [data-budget="2000000"]').click()
        page.wait_for_timeout(150)
        qty_txt2 = page.locator("#calcGrid .calc-cell").first.inner_text()
        expected_qty2 = int(2_000_000 // stock["entry"])
        check(f"{expected_qty2}주" in qty_txt2, "예산 200만원 수량 갱신", qty_txt2.splitlines()[1])

        # 수수료 토글 → 왕복 비용 변화 확인
        cost_before = page.locator("#calcGrid .calc-cell.wide b").inner_text()
        page.locator('#feeToggle [data-fee="standard"]').click()
        page.wait_for_timeout(150)
        cost_after = page.locator("#calcGrid .calc-cell.wide b").inner_text()
        check(cost_before != cost_after, "수수료 토글 계산 반영", f"{cost_before} → {cost_after}")

        copy_btn = page.locator('[data-copy="target"]')
        check(f"{stock['target']:,}" in copy_btn.inner_text(), "목표가 복사 버튼 값", copy_btn.inner_text())

        # 숫자 검증: 순수익 = 매도 - 매수 - 수수료 - 세금
        numbers = page.locator("#calcGrid").inner_text()
        check("왕복 비용" in numbers and "최대 손실" in numbers, "계산 항목 표시", "순수익/최대손실/왕복비용")

        # ---------- 상세 시트: 맨 위 3초 판단 · 4축 스코어카드 · 함정 체크 3줄 ----------
        sheet_full = page.locator("#sheet").inner_text()
        check("3초 판단" in sheet_full and sheet_full.index("3초 판단") < sheet_full.index("3단 콤보"),
              "상세 시트 맨 위 3초 판단",
              f"3초 판단 위치 {sheet_full.index('3초 판단')} < 3단 콤보 {sheet_full.index('3단 콤보')}")
        check(page.locator("#sheet .judge-box").count() == 1, "상세 시트 3초 판단 영역", "1개")
        sc_rows = page.locator("#sheet .scorecard-section .sc-row").count()
        check(sc_rows == 4, "상세 시트 4축 스코어카드", f"{sc_rows}개")
        sc_labels = page.locator("#sheet .scorecard-section .sc-label").all_inner_texts()
        check(sc_labels == ["추세", "타이밍", "수급·거래량", "리스크·공시"], "4축 이름", " · ".join(sc_labels))
        sc_qs = page.locator("#sheet .scorecard-section .sc-q").all_inner_texts()
        check(all(q.endswith("?") for q in sc_qs), "4축 쉬운 질문", " / ".join(sc_qs))
        trap_items = page.locator("#sheet .trap-list li").count()
        check(trap_items == 3, "상세 시트 함정 체크 3줄", f"{trap_items}줄")
        trap_icons = page.locator("#sheet .trap-list .trap-icon").all_inner_texts()
        check(all(i in ("✓", "⚠") for i in trap_icons), "함정 체크 ✓/⚠ 아이콘", " ".join(trap_icons))
        trap_labels = page.locator("#sheet .trap-list li b").all_inner_texts()
        check(trap_labels == ["가짜 돌파·윗꼬리 주의", "하락 재이탈 주의", "과열·손익비 주의"],
              "함정 체크 3줄 라벨", " / ".join(trap_labels))

        # 기본 수수료 모드(평생혜택 비대면)로 되돌려 기본 화면을 캡처
        page.locator('#feeToggle [data-fee="benefit"]').click()
        page.wait_for_timeout(150)
        benefit_active = page.locator('#feeToggle [data-fee="benefit"]').get_attribute("class")
        check("active" in (benefit_active or ""), "수수료 기본값 = 평생혜택 비대면", benefit_active)

        # ---------- 판정단 도우미 ① 찬성 vs 반대 토론 · ③ 성향별 진입 3줄 ----------
        deb = stock.get("debate") or {}
        check(page.locator("#sheet .debate-section").count() == 1, "상세 시트 찬성 vs 반대 토론 카드", "1개")
        check(page.locator("#sheet .debate-section .debate-bull").inner_text() == deb.get("bull", "")
              and page.locator("#sheet .debate-section .debate-bear").inner_text() == deb.get("bear", ""),
              "토론 찬성·반대 문구 = 데이터", f"찬성: {deb.get('bull', '')[:28]}…")
        deb_sum = page.locator("#sheet .debate-section .debate-summary").inner_text()
        check(deb_sum == deb.get("summary", "") and deb_sum.startswith(f"결론: {stock['verdict_badge']}"),
              "토론 결론 = verdict 와 일치", deb_sum)
        deb_tags = page.locator("#sheet .debate-section .debate-tag").all_inner_texts()
        check(len(deb_tags) == 2 and "찬성" in deb_tags[0] and "반대" in deb_tags[1],
              "토론 찬성·반대 라벨", " / ".join(deb_tags))

        sp = stock.get("style_plans") or []
        sp_items = page.locator("#sheet .style-section .style-list li")
        check(sp_items.count() == 3, "성향별 진입 3줄 개수", f"{sp_items.count()}줄")
        sp_labels = page.locator("#sheet .style-section .style-head b").all_inner_texts()
        check(sp_labels == ["공격형", "중립형", "보수형"], "성향별 라벨(공격·중립·보수)", " / ".join(sp_labels))
        sp_lines = page.locator("#sheet .style-section .style-list li p").all_inner_texts()
        check(sp_lines == [x.get("line") for x in sp], "성향별 한 줄 = 데이터")
        if stock["verdict_key"] == "buy_split":
            check("고점" in sp[0]["line"] and "절반" in sp[1]["line"] and "소액" in sp[2]["line"],
                  "성향별 내용 — 공격(돌파)·중립(분할)·보수(소액)", " / ".join(sp_labels))
        else:
            check(all("신규 진입 보류" in x.get("line", "") for x in sp), "성향별 3줄 — 절대 진입 금지면 모두 보류")

        # ---------- ④ 외인 보유율 20일 추이 ----------
        fr = stock.get("foreign_ratio") or {}
        fr_box = page.locator("#sheet .fr-block")
        check(fr_box.count() == 1, "외인 보유율 20일 추이 블록", f"points {len(fr.get('points') or [])}개")
        if fr:
            fr_txt = fr_box.inner_text()
            check(f"{fr['latest_pct']:.2f}%" in fr_txt and f"{fr['change_pp']:+.2f}%p" in fr_txt,
                  "외인 보유율 최신·증감(%p) 표시",
                  f"{fr['oldest_pct']:.2f}% → {fr['latest_pct']:.2f}% ({fr['change_pp']:+.2f}%p)")
            check("20일 추이" in fr_txt and "20거래일 전" in fr_txt, "외인 보유율 20일 추이 문구",
                  [l for l in fr_txt.splitlines() if "거래일 전" in l][:1])
            check(len(fr.get("points") or []) == 20 and fr_box.locator("svg.fr-svg polyline").count() == 1,
                  "외인 보유율 20개 점 그래프", f"{len(fr.get('points') or [])}개")
        # 값이 없으면 억지로 표시하지 않는다
        no_fr = page.evaluate(
            "(code) => { const s = Object.assign({}, state.stockMap.get(code), {foreign_ratio: null});"
            " return flowSection(s).includes('fr-block'); }", stock["code"]
        )
        check(no_fr is False, "외인 보유율 데이터 없으면 블록 생략", "foreign_ratio=null → fr-block 없음")
        fr_n = sum(1 for s in data["stocks"] if s.get("foreign_ratio"))
        check(fr_n == len(data["stocks"]) and data["summary"].get("foreign_ratio_ok") == fr_n,
              "전 종목 외인 보유율 확보", f"{fr_n}/{len(data['stocks'])}종목")

        # ---------- ④ 큰 추세 보기: 일·주·월봉 + data/bars.json 집계 검증 ----------
        bars_path = os.path.join(ROOT, "data", "bars.json")
        bars_data = json.load(open(bars_path, encoding="utf-8")) if os.path.exists(bars_path) else {}
        check(bool(bars_data.get("series")), "data/bars.json 존재·종목 시리즈", f"{bars_data.get('count', 0)}종목")
        bidx = (bars_data.get("series") or {}).get(stock["code"]) or {}
        check(all(len(bidx.get(k) or []) >= 2 for k in ("d", "w", "m")), "bars.json 일·주·월 봉 포함",
              f"일 {len(bidx.get('d', []))} · 주 {len(bidx.get('w', []))} · 월 {len(bidx.get('m', []))}")

        def _iso_week(s):
            from datetime import date as _d
            y, m, dd = (int(x) for x in s.split("-"))
            iso = _d(y, m, dd).isocalendar()
            return f"{iso[0]}-W{iso[1]:02d}"

        def _bucket_agg(rows_in, key_fn):
            out = {}
            for row in rows_in or []:
                k = key_fn(row[0])
                if k not in out:
                    out[k] = [row[0], row[1], row[2], row[3], row[4], row[5]]
                else:
                    g = out[k]
                    g[0] = row[0]
                    g[2] = max(g[2], row[2])
                    g[3] = min(g[3], row[3])
                    g[4] = row[4]
                    g[5] += row[5]
            return [list(v) for v in out.values()]

        check(_bucket_agg(bidx.get("d"), _iso_week) == (bidx.get("w") or []), "주봉 집계 = 일봉 ISO 주 재계산",
              f"주봉 {len(bidx.get('w') or [])}개 일치")
        check(_bucket_agg(bidx.get("d"), lambda d: d[:7]) == (bidx.get("m") or []), "월봉 집계 = 일봉 달력 월 재계산",
              f"월봉 {len(bidx.get('m') or [])}개 일치")

        page.wait_for_selector("#trendChart .trend-svg", timeout=10000)
        period_btns = page.locator("#periodToggle [data-period]")
        check(period_btns.count() == 3 and period_btns.all_inner_texts() == ["일봉", "주봉", "월봉"],
              "일·주·월봉 전환 버튼", " / ".join(period_btns.all_inner_texts()))
        check("active" in (page.locator("#periodToggle [data-period='d']").get_attribute("class") or ""),
              "차트 기본값 = 일봉", "data-period=d active")
        d_rows = (bidx.get("d") or [])[-60:]
        d_chg = (d_rows[-1][4] / d_rows[0][4] - 1) * 100
        d_txt = page.locator("#trendChart").inner_text()
        check(f"{d_chg:+.1f}%" in d_txt and f"최근 {len(d_rows)}거래일" in d_txt, "일봉 차트 기간 수익률",
              f"{len(d_rows)}거래일 {d_chg:+.1f}%")
        check("20일선" in d_txt and page.locator("#trendChart .trend-svg .line").count() == 1
              and page.locator("#trendChart .trend-svg .ma").count() == 1, "일봉 차트 종가선·20일선", "line + ma")
        check(page.locator("#trendChart .trend-stats > div").count() == 4, "차트 요약 4칸(수익률·최고·최저·이동평균)")

        page.locator("#periodToggle [data-period='w']").click()
        page.wait_for_timeout(150)
        w_rows = (bidx.get("w") or [])[-40:]
        w_chg = (w_rows[-1][4] / w_rows[0][4] - 1) * 100
        w_txt = page.locator("#trendChart").inner_text()
        check(f"{w_chg:+.1f}%" in w_txt and f"최근 {len(w_rows)}주" in w_txt and "주봉" in w_txt,
              "주봉 전환 — 주봉 수익률·기간", f"{len(w_rows)}주 {w_chg:+.1f}%")
        check("20주선" in page.locator("#trendChart .trend-stats").inner_text(), "주봉 20주선 요약",
              page.locator("#trendChart .trend-stats").inner_text().replace("\n", " "))
        page.locator("#periodToggle [data-period='m']").click()
        page.wait_for_timeout(150)
        m_rows = (bidx.get("m") or [])[-12:]
        m_chg = (m_rows[-1][4] / m_rows[0][4] - 1) * 100
        m_txt = page.locator("#trendChart").inner_text()
        check(f"{m_chg:+.1f}%" in m_txt and f"최근 {len(m_rows)}개월" in m_txt and "월봉" in m_txt,
              "월봉 전환 — 월봉 수익률·기간", f"{len(m_rows)}개월 {m_chg:+.1f}%")
        check("5개월선" in page.locator("#trendChart .trend-stats").inner_text(), "월봉 5개월선 요약",
              page.locator("#trendChart .trend-stats").inner_text().replace("\n", " "))
        page.locator("#periodToggle [data-period='d']").click()
        page.wait_for_timeout(120)

        # ---------- ② 허용 손실 기준 매수 주수 계산기 ----------
        def _risk_plan(entry, stop, seed_v, loss_pct):
            per_s = max(1, int(entry) - int(stop))
            allow_v = round(seed_v * loss_pct / 100)
            qty_loss_v = allow_v // per_s
            cap_amt_v = int(seed_v * 15 / 100)
            qty_cap_v = cap_amt_v // int(entry) if entry else 0
            qty_v = min(qty_loss_v, qty_cap_v)
            return per_s, allow_v, qty_loss_v, cap_amt_v, qty_cap_v, qty_v, qty_v * per_s

        def _check_risk_ui(tag, st, seed_v, loss_pct):
            per_s, allow_v, ql, cap_a, qc, q, ml = _risk_plan(st["entry"], st["stop"], seed_v, loss_pct)
            txt = page.locator("#riskResult").inner_text()
            if q < 1:
                check(page.locator("#riskResult .risk-zero").count() == 1 and "권장 수량 0주" in txt,
                      f"{tag} — 0주 사유 안내", f"허용 {allow_v:,}원 · 1주당 {per_s:,}원 · 15% 상한 수량 {qc}주")
                return "zero"
            capped = ql > qc
            check(f"{allow_v:,}원" in txt and f"{per_s:,}원" in txt and f"{ql}주" in txt and f"{qc}주" in txt
                  and f"최종 권장 {q}주" in txt and f"-{ml:,}원" in txt,
                  f"{tag} — 허용 손실액·손실폭·권장 수량·15% 상한 수량·최대 손실",
                  f"허용 {allow_v:,}원 ÷ 1주당 {per_s:,}원 = 손실기준 {ql}주 · 15% 상한 {qc}주 · 최종 {q}주 · 최대 -{ml:,}원")
            if capped:
                cap_txt = page.locator("#riskResult .risk-note.cap").inner_text()
                check(page.locator("#riskResult .risk-note.cap").count() == 1
                      and "15% 상한" in cap_txt and f"최대 {qc}주" in cap_txt,
                      f"{tag} — 15% 상한 초과 경고", cap_txt[:70])
                return "cap"
            check(page.locator("#riskResult .risk-note.ok").count() == 1,
                  f"{tag} — 15% 상한 이내 안내", f"손실 기준 {ql}주 ≤ 상한 {qc}주")
            return "ok"

        check(page.locator("#riskSeed").input_value() == "1,000,000" and page.locator("#riskLoss").input_value() == "1.5",
              "계산기 기본 예시값(시드 100만·1.5%)",
              f"{page.locator('#riskSeed').input_value()}원 / {page.locator('#riskLoss').input_value()}%")
        res0 = _check_risk_ui(f"계산기 기본(100만·1.5% · {stock['name']})", stock, 1_000_000, 1.5)
        # 시드 1000만원 — 비싼 종목도 15% 상한 안에서 수량이 계산되는지
        page.locator("#riskSeed").fill("10000000")
        page.locator("#riskSeed").dispatch_event("change")
        page.wait_for_timeout(120)
        res1 = _check_risk_ui(f"계산기 시드 1000만·1.5% · {stock['name']}", stock, 10_000_000, 1.5)
        page.locator('#riskChips [data-loss="0.5"]').click()
        page.wait_for_timeout(120)
        res2 = _check_risk_ui(f"계산기 시드 1000만·0.5% · {stock['name']}", stock, 10_000_000, 0.5)
        risk_ls = page.evaluate("JSON.parse(localStorage.getItem('gj.risk.v1')||'null')")
        check(risk_ls == {"seed": 10000000, "lossPct": 0.5}, "계산기 입력 localStorage 저장", str(risk_ls))
        # 시드가 작으면 0주 — 사유 안내
        page.locator("#riskSeed").fill("100000")
        page.locator("#riskSeed").dispatch_event("change")
        page.locator('#riskChips [data-loss="1.5"]').click()
        page.wait_for_timeout(120)
        res3 = _check_risk_ui(f"계산기 시드 10만·1.5% · {stock['name']}", stock, 100_000, 1.5)
        check(res3 == "zero", "계산기 0주 케이스 확인", f"{stock['name']} 시드 10만·1.5% → 0주")
        z_txt = page.locator("#riskResult").inner_text()
        check("못 사요" in z_txt or "감당하지 못하고" in z_txt, "계산기 0주 사유 문구", z_txt.replace("\n", " ")[:80])
        risk_ls2 = page.evaluate("JSON.parse(localStorage.getItem('gj.risk.v1')||'null')")
        check(risk_ls2 == {"seed": 100000, "lossPct": 1.5}, "시드 변경 저장", str(risk_ls2))
        # 기본값으로 복원
        page.locator("#riskSeed").fill("1000000")
        page.locator("#riskSeed").dispatch_event("change")
        page.wait_for_timeout(120)
        check(page.locator("#riskSeed").input_value() == "1,000,000" and page.locator("#riskLoss").input_value() == "1.5",
              "계산기 기본값 복원", "1,000,000원 · 1.5%")
        check(_check_risk_ui(f"계산기 복원 후(100만·1.5% · {stock['name']})", stock, 1_000_000, 1.5) == res0,
              "계산기 복원 후 결과 동일", f"{res0}")
        sheet_all = page.locator("#sheet").inner_text()
        bad_sheet = [w for w in ("NaN", "undefined", "[object Object]") if w in sheet_all]
        check(not bad_sheet, "상세 시트 깨진 값 없음", ", ".join(bad_sheet) if bad_sheet else "NaN/undefined 없음")
        sheet_overflow = page.evaluate("(() => { const s=document.querySelector('#sheet'); return s.scrollWidth - s.clientWidth; })()")
        check(sheet_overflow <= 1, "상세 시트 가로 넘침 없음", f"overflow {sheet_overflow}px")

        page.screenshot(path=os.path.join(ROOT, "preview-sheet.png"), full_page=False)
        page.locator("#sheet .sheet-close").click()
        page.wait_for_timeout(250)

        # ---------- ② 계산기: 값싼 픽 종목에서 수량 계산·15% 상한 경고·비상한 안내 ----------
        cheap = next((s for s in data["stocks"] if s["verdict_key"] == "buy_split" and s["entry"] <= 50000), None)
        if cheap:
            page.locator(f'#allList .row[data-code="{cheap["code"]}"]').click()
            page.wait_for_selector("#sheet:not(.hidden)")
            page.wait_for_timeout(150)
            c1 = _check_risk_ui(f"계산기 {cheap['name']} 100만·1.5%", cheap, 1_000_000, 1.5)
            check(c1 in ("cap", "ok"), f"{cheap['name']} 기본값 — 수량 계산됨", f"결과 {c1}")
            page.locator('#riskChips [data-loss="0.5"]').click()
            page.wait_for_timeout(120)
            c2 = _check_risk_ui(f"계산기 {cheap['name']} 100만·0.5%", cheap, 1_000_000, 0.5)
            check(c2 == "ok", f"{cheap['name']} 0.5% — 15% 상한 이내 안내", "loss 0.5% ≤ 15% cap")
            page.locator('#riskChips [data-loss="3"]').click()
            page.wait_for_timeout(120)
            c3 = _check_risk_ui(f"계산기 {cheap['name']} 100만·3%", cheap, 1_000_000, 3)
            check(c3 == "cap", f"{cheap['name']} 3% — 15% 상한 초과 경고", "손실 기준 > 15% 상한")
            risk_ls3 = page.evaluate("JSON.parse(localStorage.getItem('gj.risk.v1')||'null')")
            check(risk_ls3 == {"seed": 1000000, "lossPct": 3}, "계산기 손실% 변경 저장", str(risk_ls3))
            page.locator('#riskChips [data-loss="1.5"]').click()
            page.wait_for_timeout(120)
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(250)

        # ---------- 탭 2: 내 종목 ----------
        page.locator('.tabbar .tab[data-tab="holdings"]').click()
        page.wait_for_selector("#view-holdings.active")
        cards = page.locator(".hold-card").count()
        check(cards == len(seed), "보유 종목 자동 로드", f"{cards}개 (시드 {len(seed)}개)")

        # +3% 본전 손절 배지 — 정규장 종가 기준 평단 대비 +3% 이상
        def expected_breakeven() -> int:
            n = 0
            for h in seed:
                stock_row = next((x for x in data["stocks"] if x["code"] == h["code"]), None)
                close = stock_row["close"] if stock_row else (h.get("avg_price") or h.get("avgPrice") or 0)
                avg = h.get("avg_price") or h.get("avgPrice") or 0
                if avg and close >= avg * 1.03:
                    n += 1
            return n

        if seed:
            be_n = page.locator(".hold-card .be-badge").count()
            want_be = expected_breakeven()
            check(be_n == want_be, "+3% 본전손절 배지", f"배지 {be_n}개 / 기준 {want_be}개")
            check(page.locator(".hold-card .be-line").count() == len(seed),
                  "보유 종목 본전손절 안내 줄", f"{len(seed)}개")
            if want_be:
                check("본전손절 구간" in page.locator(".hold-card").first.inner_text()
                      or "본전손절 구간" in page.locator("#holdingList").inner_text(),
                      "본전손절 문구 노출", "+3% 구간/까지")

        hold_text = page.locator("#holdingList").inner_text()
        if not seed:
            print("[skip] 보유 종목 시드 없음 — data/holdings.local.json을 두면 실제 시드로 검증합니다")
        else:
            for h in seed:
                if h.get("name") and h["name"] not in hold_text:
                    check(False, "보유 종목 표시", f"{h['name']} 누락")
                    break
            else:
                check(True, f"보유 종목 {len(seed)}건 표시",
                      "·".join(h["name"] for h in seed[:4]) + " 등")

        # ---------- 목표가 최소 평단가 원칙 (2026-12-11 지시) ----------
        # 평단가가 ATR 목표보다 높으면 카드의 목표가 범례에 평단가가 찍히고 '평단' 표시가 붙는다.
        if seed:
            floor_cases = []
            for h in seed:
                stock_row = next((x for x in data["stocks"] if x["code"] == h["code"]), None)
                if not stock_row or not stock_row.get("target"):
                    continue
                avg = h.get("avg_price") or h.get("avgPrice") or 0
                floor_cases.append((h, stock_row, max(stock_row["target"], avg)))
            floored_n = sum(1 for _, s, w in floor_cases if w > s["target"])
            ok_all, details = True, []
            for h, stock_row, want in floor_cases:
                lbl = page.locator(f'.hold-card[data-code="{h["code"]}"] .range-labels .target')
                txt = lbl.inner_text() if lbl.count() else ""
                marked = ("평단" in txt) if want > stock_row["target"] else True
                if f"{want:,}" not in txt or not marked:
                    ok_all = False
                    details.append(f"{h['name']} 기대 {want:,} 실제 '{txt}'")
            check(ok_all, "보유 종목 목표가 ≥ 평단가", "; ".join(details) if details else
                  f"{len(floor_cases)}종목 · 평단가 적용 {floored_n}종목")
            marks = page.locator(".hold-card .range-labels .avg-mark").count()
            check(marks == floored_n, "평단가 기준 표시", f"{marks}개 / 평단 적용 {floored_n}종목")
            notes = page.locator(".hold-card .hold-note.avg").count()
            check(notes == floored_n, "평단 조정 안내 줄", f"{notes}개")

            # 보유 종목 상세 시트에도 평단가 기준 안내
            h0 = next(((h, s, w) for h, s, w in floor_cases if w > s["target"]), None)
            if h0:
                page.locator('.tabbar .tab[data-tab="picks"]').click()
                page.wait_for_timeout(150)
                page.locator(f'#allList .row[data-code="{h0[0]["code"]}"]').click()
                page.wait_for_selector("#sheet:not(.hidden)")
                stx = page.locator("#sheetBody").inner_text()
                check("평단가 기준" in stx and f"{h0[2]:,}" in stx, "보유 종목 상세 시트 평단가 기준 안내",
                      [l for l in stx.splitlines() if "평단" in l][:1])
                page.locator("#sheet .sheet-close").click()
                page.wait_for_timeout(200)
                page.locator('.tabbar .tab[data-tab="holdings"]').click()
                page.wait_for_timeout(150)

        total_txt = page.locator("#holdSummary").inner_text()
        check("평가금액" in total_txt and "매입금액" in total_txt, "계좌 요약", total_txt.splitlines()[0])
        check("NaN" not in total_txt, "계좌 요약 계산 정상")

        page.screenshot(path=os.path.join(ROOT, "preview-holdings.png"), full_page=False)

        # 추가 (정리·손절 기준가 포함)
        page.locator("#toggleAddBtn").click()
        page.locator("#stockSearch").fill("기아")
        page.locator("#avgPriceInput").fill("95000")
        page.locator("#qtyInput").fill("3")
        page.locator("#exitTargetInput").fill("130000")
        page.locator("#exitStopInput").fill("60000")
        page.locator("#saveHoldingBtn").click()
        page.wait_for_timeout(250)
        check(page.locator(".hold-card").count() == len(seed) + 1, "종목 추가", "기아 3주")
        last_card = page.locator(".hold-card").last.inner_text()
        check("내 정리" in last_card and "내 손절" in last_card, "정리·손절 기준가 카드 표시",
              [l for l in last_card.splitlines() if "내 정리" in l][:1])
        stored_exit = page.evaluate(
            "(JSON.parse(localStorage.getItem('gj.holdings.v1')||'[]').slice(-1)[0]||{})"
        )
        check(stored_exit.get("exitTarget") == 130000 and stored_exit.get("exitStop") == 60000,
              "정리·손절 기준가 localStorage 저장",
              f"exitTarget={stored_exit.get('exitTarget')} exitStop={stored_exit.get('exitStop')}")

        # 정리 기준가가 평단가보다 낮으면 평단가로 올려 표시한다 (기기 저장값은 그대로)
        page.locator("#toggleAddBtn").click()
        page.locator("#stockSearch").fill("코스맥스")
        page.locator("#avgPriceInput").fill("500000")
        page.locator("#qtyInput").fill("1")
        page.locator("#exitTargetInput").fill("1000")
        page.locator("#saveHoldingBtn").click()
        page.wait_for_timeout(250)
        cm_card = page.locator(".hold-card").last
        cm_txt = cm_card.inner_text()
        check("500,000" in cm_txt and "평단" in cm_txt, "평단 아래 정리 기준가 → 평단가로 상향 표시",
              [l for l in cm_txt.splitlines() if "내 정리" in l][:1])
        check("정리 구간 도달" not in cm_txt, "평단가로 올린 기준가는 도달 배지 없음",
              [l for l in cm_txt.splitlines() if "도달" in l][:1] or "배지 없음")
        cm_range = cm_card.locator(".range-labels .target").inner_text()
        check("500,000" in cm_range, "ATR 목표도 평단가 밑으로 내려가지 않음", cm_range)
        cm_store = page.evaluate(
            "(JSON.parse(localStorage.getItem('gj.holdings.v1')||'[]').slice(-1)[0]||{})"
        )
        check(cm_store.get("exitTarget") == 1000, "기기에 저장된 정리 기준가 원본 유지",
              f"exitTarget={cm_store.get('exitTarget')}")
        page.locator('.hold-card [data-act="delete"]').last.click()
        page.wait_for_timeout(200)
        check(page.locator(".hold-card").count() == len(seed) + 1, "임시 종목 정리(코스맥스)",
              f"{len(seed) + 1}개")

        # 수정
        page.locator('.hold-card [data-act="edit"]').last.click()
        page.locator("#qtyInput").fill("7")
        page.locator("#saveHoldingBtn").click()
        page.wait_for_timeout(200)
        check("7주" in page.locator(".hold-card").last.inner_text(), "종목 수정", "3주 → 7주")

        # 삭제
        page.locator('.hold-card [data-act="delete"]').last.click()
        page.wait_for_timeout(200)
        check(page.locator(".hold-card").count() == len(seed), "종목 삭제", f"{len(seed)}개로 복귀")

        # 저장 유지 (새로고침)
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".pick-card")
        page.locator('.tabbar .tab[data-tab="holdings"]').click()
        page.wait_for_timeout(200)
        check(page.locator(".hold-card").count() == len(seed), "새로고침 후 localStorage 유지", f"{len(seed)}개")
        risk_after = page.evaluate("JSON.parse(localStorage.getItem('gj.risk.v1')||'null')")
        check(risk_after == {"seed": 1000000, "lossPct": 1.5}, "새로고침 후 계산기 입력 유지", str(risk_after))

        # ---------- 탭 3: 원칙·연동 ----------
        page.locator('.tabbar .tab[data-tab="rules"]').click()
        page.wait_for_selector("#view-rules.active")
        rules_text = page.locator("#view-rules").inner_text()
        check("스윙 3단 콤보" in rules_text and "brokerAdapter" in rules_text, "원칙·연동 탭 콘텐츠")
        check("5일선 위에서만" in rules_text and "ATR" in rules_text and "본전 손절" in rules_text,
              "3단 콤보 원칙 문구", "지수 5일선 · ATR · 본전 손절")
        check("악재 공시는 감점" in rules_text and "+8점" in rules_text, "공시·수급 필터 원칙 문구",
              "공시 -15점 · 수급 +8점")
        check("찬성 vs 반대" in rules_text and "허용 손실 기준 매수 주수 계산기" in rules_text
              and "외인 보유율 20일 추이" in rules_text and "일 · 주 · 월봉" in rules_text,
              "원칙 탭 — 판정단 도우미 4가지 안내", "토론·계산기·외인 보유율·주/월봉")
        check("추천 기록" in rules_text, "추천 기록 섹션")
        rec_rows = page.locator("#recordCard .record-row").count()
        check(rec_rows >= 1, "추천 기록 저장", f"{rec_rows}일치")
        bt = page.locator("#backtestCard").is_visible()
        check(bt, "신호 과거 검증 카드", page.locator("#backtestCard").inner_text().splitlines()[0] if bt else "숨김")
        if bt:
            bt_txt = page.locator("#backtestCard").inner_text()
            check("본전 손절" in bt_txt and "PF" in bt_txt, "백테스트 본전 청산·PF 표시",
                  [l for l in bt_txt.splitlines() if "본전" in l][:1])
        page.screenshot(path=os.path.join(ROOT, "preview-rules.png"), full_page=False)

        # ---------- 좁은 화면(360px) 확인 ----------
        page.set_viewport_size({"width": 360, "height": 800})
        page.locator('.tabbar .tab[data-tab="picks"]').click()
        page.wait_for_timeout(200)
        overflow2 = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(overflow2 <= 1, "360px 폭에서도 가로 스크롤 없음", f"overflow {overflow2}px")
        page.set_viewport_size({"width": 412, "height": 915})

        # ---------- 390px 뷰포트: 거시 방어 · 3초 판단 · GS건설 상세 · 물타기 금지 (v2 캡처) ----------
        page.set_viewport_size({"width": 390, "height": 844})
        page.locator('.tabbar .tab[data-tab="picks"]').click()
        page.wait_for_timeout(250)
        overflow390 = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        check(overflow390 <= 1, "390px 폭 가로 스크롤 없음(거시 카드·3초 판단)", f"overflow {overflow390}px")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(150)
        page.screenshot(path=os.path.join(ROOT, "preview-v2-top.png"), full_page=False)
        page.locator("#pickList .pick-card").first.scroll_into_view_if_needed()
        page.wait_for_timeout(150)
        page.screenshot(path=os.path.join(ROOT, "preview-v2-picks.png"), full_page=False)

        # GS건설(중대재해 공시) — 강한 공시 감점 · disclosure_watch · 절대 진입 금지
        gs = next((s for s in data["stocks"] if s["name"] == "GS건설"), None)
        if gs:
            adj = gs.get("score_adjust") or {}
            check(gs.get("disclosure_risk") == "strong" and gs.get("disclosure_penalty") == 15,
                  "GS건설 중대재해 공시 = strong -15점",
                  f"risk {gs.get('disclosure_risk')} / penalty {gs.get('disclosure_penalty')}")
            check(gs["score"] == max(0, min(100, gs["base_score"] + adj.get("supply", 0) - 15)),
                  "GS건설 총점 = 기술 + 수급 - 공시15",
                  f"{gs['base_score']} + {adj.get('supply', 0)} - 15 = {gs['score']}")
            check(gs.get("verdict_badge") == "절대 진입 금지" and "중대재해" in gs.get("plain_reason", ""),
                  "GS건설 절대 진입 금지·쉬운 사유", gs.get("plain_reason", ""))
            check(any(p["code"] == gs["code"] for p in data.get("disclosure_watch") or []),
                  "GS건설 공시 주의(픽 제외) 목록 포함", f"disclosure_watch {len(data.get('disclosure_watch') or [])}종목")
            check(all(p["code"] != gs["code"] for p in data["picks"]), "GS건설 오늘의 픽에서 제외", "픽 미포함")
            risktxt = page.locator("#newsRiskList").inner_text()
            check("중대재해" in risktxt and "절대 진입 금지" in risktxt, "공시 주의 카드에 중대재해·절대 진입 금지",
                  [l for l in risktxt.splitlines() if "중대재해" in l][:1])
            page.locator(f'#allList .row[data-code="{gs["code"]}"]').click()
            page.wait_for_selector("#sheet:not(.hidden)")
            page.evaluate("document.querySelector('#sheet').scrollTop = 0")
            page.wait_for_timeout(150)
            gs_sheet = page.locator("#sheet").inner_text()
            check("3초 판단" in gs_sheet and "절대 진입 금지" in gs_sheet and "중대재해" in gs_sheet,
                  "GS건설 상세 시트 3초 판단", [l for l in gs_sheet.splitlines() if "중대재해" in l][:1])
            # 판정단 도우미 — 절대 진입 금지 모순 방지
            gs_deb_sum = page.locator("#sheet .debate-summary").inner_text()
            check(gs_deb_sum.startswith("결론: 절대 진입 금지") and "중대재해" in gs_deb_sum
                  and "분할 매수 검토" not in gs_deb_sum, "GS건설 토론 결론 = 절대 진입 금지(모순 없음)", gs_deb_sum)
            gs_deb_bear = page.locator("#sheet .debate-bear").inner_text()
            check("중대재해" in gs_deb_bear, "GS건설 토론 반대 — 중대재해 근거", gs_deb_bear[:60])
            gs_sp = page.locator("#sheet .style-section .style-list li p").all_inner_texts()
            check(len(gs_sp) == 3 and all("신규 진입 보류" in t for t in gs_sp)
                  and not any(w in t for t in gs_sp for w in ("대응해", "분할로", "절반만 사")),
                  "GS건설 성향별 3줄 = 모두 신규 진입 보류", gs_sp[0][:60])
            gs_risk = page.locator("#sheet .risk-blocked")
            check(gs_risk.count() == 1 and "절대 진입 금지" in gs_risk.inner_text()
                  and "계산하지 않아요" in gs_risk.inner_text()
                  and page.locator("#sheet #riskResult .risk-grid").count() == 0,
                  "GS건설 계산기 — 수량 대신 사유 안내", gs_risk.inner_text().replace("\n", " ")[:70])
            if gs.get("foreign_ratio"):
                gs_fr_txt = page.locator("#sheet .fr-block").inner_text()
                check(f"{gs['foreign_ratio']['latest_pct']:.2f}%" in gs_fr_txt
                      and f"{gs['foreign_ratio']['change_pp']:+.2f}%p" in gs_fr_txt,
                      "GS건설 외인 보유율 표시",
                      f"{gs['foreign_ratio']['oldest_pct']:.2f}% → {gs['foreign_ratio']['latest_pct']:.2f}%")
            page.screenshot(path=os.path.join(ROOT, "preview-v2-detail.png"), full_page=False)
            page.locator("#sheet .risk-section").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(ROOT, "preview-v3-blocked.png"), full_page=False)
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(250)

        # 분할 매수 검토 대표 상세 시트 캡처
        sds = next((p for p in data["picks"] if p.get("verdict_key") == "buy_split"), None)
        if sds:
            page.locator(f'#allList .row[data-code="{sds["code"]}"]').click()
            page.wait_for_selector("#sheet:not(.hidden)")
            page.evaluate("document.querySelector('#sheet').scrollTop = 0")
            page.wait_for_timeout(150)
            sds_txt = page.locator("#sheet").inner_text()
            check("분할 매수 검토" in sds_txt and "손익비" in sds_txt, "분할 매수 검토 시트", sds["name"])
            page.screenshot(path=os.path.join(ROOT, "preview-v2-detail-buy.png"), full_page=False)
            page.screenshot(path=os.path.join(ROOT, "preview-v3-detail.png"), full_page=False)
            # 찬성 vs 반대 토론 + 성향별 진입 3줄 캡처
            page.locator("#sheet .debate-section").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(ROOT, "preview-v3-debate.png"), full_page=False)
            # 주봉 차트 캡처
            page.wait_for_selector("#trendChart .trend-svg", timeout=10000)
            page.locator("#periodToggle [data-period='w']").click()
            page.wait_for_timeout(200)
            page.locator("#sheet .trend-section").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(ROOT, "preview-v3-trend.png"), full_page=False)
            page.locator("#periodToggle [data-period='d']").click()
            page.wait_for_timeout(100)
            # 허용 손실 계산기 캡처
            page.locator("#sheet .risk-section").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(ROOT, "preview-v3-calc.png"), full_page=False)
            s_ov = page.evaluate("(() => { const s=document.querySelector('#sheet'); return s.scrollWidth - s.clientWidth; })()")
            check(s_ov <= 1, "390px 상세 시트 가로 넘침 없음", f"overflow {s_ov}px")
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(250)

        # 내 종목: 물타기 금지 안내 + 손절/정리 구분
        page.locator('.tabbar .tab[data-tab="holdings"]').click()
        page.wait_for_timeout(200)
        expected_warn = 0
        for h in seed:
            st = next((x for x in data["stocks"] if x["code"] == h["code"]), None)
            if not st:
                continue
            avg = h.get("avg_price") or h.get("avgPrice") or 0
            close = st["close"]
            weak = st.get("verdict_key") != "buy_split"
            hard = st.get("disclosure_risk") == "strong" or st.get("trading_halted") or (st.get("stop") and close <= st.get("stop"))
            if close < avg and (weak or hard):
                expected_warn += 1
        warn_n = page.locator(".hold-card .averaging-warn").count()
        check(warn_n == expected_warn, "내 종목 물타기 금지 안내 박스",
              f"{warn_n}개 / 기준 {expected_warn}개(평단 아래+약세)")
        if warn_n:
            wtxt = page.locator(".hold-card .averaging-warn").first.inner_text()
            check("물타기 금지" in wtxt and "다시 오르기 시작하는 걸 확인하기 전까진 현금을 아끼세요" in wtxt,
                  "물타기 금지 문구", wtxt.replace("\n", " ")[:70])
            page.locator(".hold-card .averaging-warn").first.scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(ROOT, "preview-v2-holdings.png"), full_page=False)
        legend = page.locator("#stopLegend").inner_text()
        check("손절" in legend and "정리" in legend and "자동 계산한 방어선" in legend and "직접 정한" in legend,
              "손절 vs 정리 배지 구분 안내", legend.replace("\n", " "))

        # 보유 손실 종목 상세 시트에도 물타기 금지 안내
        warn_hold = None
        for h in seed:
            st = next((x for x in data["stocks"] if x["code"] == h["code"]), None)
            if st and st["close"] < (h.get("avg_price") or h.get("avgPrice") or 0) and st.get("verdict_key") != "buy_split":
                warn_hold = h
                break
        if warn_hold:
            page.locator('.tabbar .tab[data-tab="picks"]').click()
            page.wait_for_timeout(150)
            page.locator(f'#allList .row[data-code="{warn_hold["code"]}"]').click()
            page.wait_for_selector("#sheet:not(.hidden)")
            page.evaluate("document.querySelector('#sheet').scrollTop = 0")
            page.wait_for_timeout(120)
            hw = page.locator("#sheet .averaging-warn")
            check(hw.count() == 1 and "물타기 금지" in hw.inner_text(),
                  "보유 손실 종목 상세 시트 물타기 금지", f"{warn_hold['name']}")
            page.locator("#sheet .sheet-close").click()
            page.wait_for_timeout(200)
            page.locator('.tabbar .tab[data-tab="holdings"]').click()
            page.wait_for_timeout(150)
        page.evaluate("window.scrollTo(0, 0)")
        page.set_viewport_size({"width": 412, "height": 915})

        # ---------- 분석 대상이 아닌 종목 ----------
        page.locator('.tabbar .tab[data-tab="holdings"]').click()
        page.locator("#toggleAddBtn").click()
        page.locator("#stockSearch").fill("POSCO홀딩스")
        page.locator("#avgPriceInput").fill("380000")
        page.locator("#qtyInput").fill("2")
        page.locator("#saveHoldingBtn").click()
        page.wait_for_timeout(250)
        extra = page.locator(".hold-card").last
        check("POSCO홀딩스" in extra.inner_text() and "분석 전" in extra.inner_text(),
              "카탈로그 종목 추가(분석 전 표시)", extra.inner_text().splitlines()[0])
        page.locator('.hold-card [data-act="delete"]').last.click()
        page.wait_for_timeout(200)
        check(page.locator(".hold-card").count() == len(seed), "임시 종목 정리", f"{len(seed)}개")

        # ---------- 오프라인(서비스 워커 캐시) ----------
        page.locator('.tabbar .tab[data-tab="picks"]').click()
        page.wait_for_timeout(1200)  # SW 활성화 대기
        ctx.set_offline(True)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(".pick-card", timeout=15000)
        offline_picks = page.locator(".pick-card").count()
        check(offline_picks == len(data["picks"]), "오프라인에서도 마지막 신호 표시", f"{offline_picks}장")
        offline_rb = page.locator("#reboundList .rebound-card").count()
        check(offline_rb == len(data.get("rebound_watch") or []), "오프라인에서도 반등 관찰 유지",
              f"{offline_rb}장")
        ctx.set_offline(False)

        # ---------- 결과 ----------
        check(not page_errors, "JS 런타임 에러 없음", "; ".join(page_errors) if page_errors else "0건")
        check(not console_errors, "콘솔 에러 없음", "; ".join(console_errors) if console_errors else "0건")
        check(not failed_requests, "요청 실패 없음", "; ".join(failed_requests) if failed_requests else "0건")

        sw = page.evaluate("navigator.serviceWorker.getRegistrations().then(r => r.length)")
        check(sw >= 1, "서비스 워커 등록", f"{sw}개")

        browser.close()

    passed = sum(1 for ok, _ in results if ok)
    print(f"\n결과: {passed}/{len(results)} 통과")
    if page_errors:
        print("pageerror:", page_errors)
    if console_errors:
        print("console.error:", console_errors)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
