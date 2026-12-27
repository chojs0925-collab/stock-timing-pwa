#!/usr/bin/env python3
"""공시 악재 필터 · 외인·기관 수급 단위 테스트. 실행: python3 engine/test_extras.py"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import disclosure  # noqa: E402
import supply  # noqa: E402

failures = []
TODAY = date(2026, 12, 4)


def eq(actual, expected, label):
    if actual != expected:
        failures.append(f"{label}: {actual} != {expected}")
        print(f"[FAIL] {label}: {actual} != {expected}")
    else:
        print(f"[PASS] {label}: {actual}")


# --- 공시 키워드 분류 ---------------------------------------------------
eq(disclosure.classify("삼성전자(주) 유상증자 결정")[0], "strong", "유상증자 = 악재")
eq(disclosure.classify("(주)심텍 전환사채권 발행결정")[0], "strong", "전환사채(CB) = 악재")
eq(disclosure.classify("(주)심텍 신주인수권부사채 발행")[0], "strong", "BW = 악재")
eq(disclosure.classify("(주)A 교환사채 발행결정")[0], "strong", "EB = 악재")
eq(disclosure.classify("(주)대한 최대주주 주식담보제공계약 체결")[0], "strong", "주식담보 = 악재")
eq(disclosure.classify("(주)에이치피에스피 최대주주 변경을 수반하는 주식 담보제공 계약 체결")[0],
   "strong", "뛰어쓰기된 주식 담보제공 = 악재")
eq(disclosure.classify("(주)한빛 불성실공시법인 지정")[0], "strong", "불성실공시 = 악재")
eq(disclosure.classify("(주)다온 투자경고종목 지정")[0], "strong", "투자경고 = 악재")
eq(disclosure.classify("(주)가람 관리종목 지정 우려")[0], "strong", "관리종목 = 악재")
eq(disclosure.classify("(주)나래 횡령·배임 혐의 발생")[0], "strong", "횡령·배임 = 악재")
eq(disclosure.classify("(주)별빛 감사의견 거절")[0], "strong", "감사의견 거절 = 악재")
# 중대재해·사망·공사중지·영업정지 — 2026-12-24 GS건설 '중대재해 발생' 공시가 빠져 100점 매수로 남았던 사례 보강
eq(disclosure.classify("지에스건설(주) 중대재해 발생"), ("strong", "중대재해"), "중대재해 = 강한 악재")
eq(disclosure.classify("(주)A 근로자 사망사고 발생"), ("strong", "사망"), "사망사고 = 강한 악재")
eq(disclosure.classify("(주)A 공사중지 명령"), ("strong", "공사중지"), "공사중지 = 강한 악재")
eq(disclosure.classify("(주)A 영업정지 처분"), ("strong", "영업정지"), "영업정지 = 강한 악재")

_gs = disclosure.summarize(
    [{"title": "지에스건설(주) 중대재해 발생", "datetime": "2026-12-24T17:58:05"}],
    today=date(2026, 12, 25))
eq((_gs["level"], _gs["penalty"], _gs["alerts"][0]["label"]), ("strong", 15, "중대재해"),
   "GS건설 중대재해 → strong·-15점·알림")

eq(disclosure.classify("(주)하늘 투자주의종목 지정")[0], "caution", "투자주의 = 주의")
eq(disclosure.classify("SK증권(주) 단기과열종목 지정 연장(SK증권우)")[0], None,
   "우선주 단기과열은 보통주와 별개 — 무시")
eq(disclosure.classify("(주)엘지에너지솔루션 (정정)유상증자결정(종속회사의 주요경영사항)")[0],
   "caution", "종속회사 유상증자는 주의")
eq(disclosure.classify("(주)미래 합병 결정")[0], "caution", "합병 = 주의")
eq(disclosure.classify("(주)미래 인적분할 결정")[0], "caution", "인적분할 = 주의")

# 악재가 아닌 공시는 걸러야 한다 (오탐 방지)
for title in (
    "삼성전자(주) 단일판매ㆍ공급계약체결",
    "(주)테크윙 단일판매ㆍ공급계약체결(자율공시)",
    "에스케이하이닉스(주) 조회공시 요구(풍문 또는 보도)",
    "에스케이하이닉스(주) 풍문 또는 보도에 대한 해명(미확정)",
    "(주)스트라드비젼 (정정)단일판매ㆍ공급계약체결",
    "(주)매드업 기업설명회(IR) 개최",
    "(주)매드업 중간(분기)배당락",
    "(주)매드업 추가상장(주식매수선택권행사)",
    "(주)테크윙 주식선물 2단계 가격제한폭 확대요건 도달(상승)",
    "삼성전자(주) 주식분할 결정",
    "삼성전자(주) 액면분할 결정",
    "삼성전자(주) 무상증자 결정",
    "삼성전자(주) 현금ㆍ현물배당 결정",
):
    eq(disclosure.classify(title)[0], None, f"오탐 없음 — {title[:26]}")

# --- 공시 요약(14일 창) ------------------------------------------------
items = [
    {"title": "(주)A 유상증자 결정", "datetime": "2026-12-01T09:00:00"},
    {"title": "(주)A 단일판매ㆍ공급계약체결", "datetime": "2026-12-02T09:00:00"},
    {"title": "(주)A 유상증자 결정", "datetime": "2026-12-01T09:00:00"},          # 중복
    {"title": "(주)A 불성실공시법인 지정", "datetime": "2026-11-01T09:00:00"},     # 14일 밖
    {"title": "(주)A 횡령 혐의", "datetime": "2027-01-05T09:00:00"},              # 미래
]
d = disclosure.summarize(items, today=TODAY)
eq(d["level"], "strong", "요약 — 악재 등급")
eq(d["penalty"], 15, "요약 — 감점 15점")
eq(len(d["alerts"]), 1, "요약 — 14일 안 중복·미래 제외")
eq(d["alerts"][0]["label"], "유상증자", "요약 — 감점 사유")
eq(d["recent_count"], 2, "요약 — 14일 공시 건수")
eq(d["checked"], True, "요약 — 조회 성공 표시")

caution = disclosure.summarize(
    [{"title": "(주)B 합병 결정", "datetime": "2026-12-01"}], today=TODAY)
eq((caution["level"], caution["penalty"]), ("caution", 5), "주의 공시는 -5점")

clean = disclosure.summarize(
    [{"title": "(주)C 단일판매ㆍ공급계약체결", "datetime": "2026-12-02"}], today=TODAY)
eq((clean["level"], clean["penalty"], len(clean["alerts"])), (None, 0, 0), "악재 없음 = 감점 0")
eq(disclosure.summarize([], today=TODAY)["checked"], True, "빈 공시 목록도 조회 성공")
eq(disclosure.empty()["checked"], False, "조회 실패 기본값은 checked=False")

# --- 수급 점수 ---------------------------------------------------------
def trend(pairs):
    return [{"bizdate": f"2026120{i + 1}", "foreignerPureBuyQuant": f, "organPureBuyQuant": o}
            for i, (f, o) in enumerate(pairs)]


s = supply.summarize(trend([("+10", "+5"), ("+3", "+2"), ("+7", "+1")] ))
eq((s["both_buy_days"], s["bonus"], s["label"]), (3, 8, "외인·기관 3일↑ 동반 순매수"), "3일 동반 = +8")
s = supply.summarize(trend([("+10", "+5"), ("+3", "+2"), ("-5", "+1"), ("-1", "-1"), ("-2", "+1")]))
eq((s["both_buy_days"], s["bonus"]), (2, 6), "2일 동반 = +6")
s = supply.summarize(trend([("+10", "-5"), ("+3", "-2"), ("+7", "-1"), ("-1", "+1"), ("+2", "-1")]))
eq((s["foreign_buy_days"], s["bonus"], s["label"]), (4, 5, "외인 순매수 우위"), "외인 4일 = +5")
s = supply.summarize(trend([("-10", "-5"), ("-3", "-2"), ("-7", "-1")]))
eq((s["bonus"], s["label"]), (0, ""), "순매도면 가산 없음")
eq(supply.summarize([]), None, "수급 데이터 없으면 None")
eq(supply.summarize([{"bizdate": "20261201", "foreignerPureBuyQuant": "-", "organPureBuyQuant": "-"}]),
   None, "수치 없는 행은 건너뜀")
s = supply.summarize(trend([("+1,468,553", "+1,366,556")]))
eq((s["foreign_latest"], s["organ_latest"], s["latest_date"]), (1468553, 1366556, "2026-12-01"),
   "콤마·부호 파싱과 날짜 형식")

# 가산은 8점을 넘지 않는다
s = supply.summarize(trend([("+1", "+1")] * 5))
eq(s["bonus"], 8, "가산 상한 8점")

# --- 외인 보유율 20일 추이 (summarize_foreign_ratio) ----------------------
# trend 응답과 같은 모양(최신순, foreignerHoldRatio '45.55%')
fr_rows = [
    {"bizdate": "20261224", "foreignerHoldRatio": "45.55%"},
    {"bizdate": "20261223", "foreignerHoldRatio": "45.56%"},
    {"bizdate": "20261222", "foreignerHoldRatio": "45.53%"},
    {"bizdate": "20261221", "foreignerHoldRatio": "45.59%"},
    {"bizdate": "20261218", "foreignerHoldRatio": "45.61%"},
    {"bizdate": "20261217", "foreignerHoldRatio": "45.61%"},
    {"bizdate": "20261216", "foreignerHoldRatio": "45.64%"},
    {"bizdate": "20261215", "foreignerHoldRatio": "45.66%"},
    {"bizdate": "20261214", "foreignerHoldRatio": "45.74%"},
    {"bizdate": "20261211", "foreignerHoldRatio": "45.86%"},
    {"bizdate": "20261210", "foreignerHoldRatio": "45.98%"},
    {"bizdate": "20261209", "foreignerHoldRatio": "45.97%"},
    {"bizdate": "20261208", "foreignerHoldRatio": "45.99%"},
    {"bizdate": "20261207", "foreignerHoldRatio": "46.00%"},
    {"bizdate": "20261204", "foreignerHoldRatio": "46.02%"},
    {"bizdate": "20261203", "foreignerHoldRatio": "46.06%"},
    {"bizdate": "20261202", "foreignerHoldRatio": "46.06%"},
    {"bizdate": "20261201", "foreignerHoldRatio": "46.04%"},
    {"bizdate": "20261130", "foreignerHoldRatio": "46.00%"},
    {"bizdate": "20261127", "foreignerHoldRatio": "45.91%"},
]
fr = supply.summarize_foreign_ratio(fr_rows)
eq((fr["days"], fr["latest_date"], fr["latest_pct"], fr["oldest_date"], fr["oldest_pct"]),
   (20, "2026-12-24", 45.55, "2026-11-27", 45.91), "외인 보유율 20일 요약(최신·20거래일 전)")
eq(fr["change_pp"], -0.36, "보유율 증감(%p) = 최신 − 20일 전")
eq((len(fr["points"]), fr["points"][0], fr["points"][-1]), (20, ["2026-11-27", 45.91], ["2026-12-24", 45.55]),
   "points 오래된순 [날짜, 보유율]")
eq((fr["high_pct"], fr["low_pct"]), (46.06, 45.53), "20일 최고·최저 보유율")
eq(supply.summarize_foreign_ratio(list(reversed(fr_rows))), fr, "입력 순서가 바뀌어도 같은 결과")
eq(supply.summarize_foreign_ratio([{"bizdate": "20261224", "foreignerHoldRatio": "45.55%"}]), None,
   "하루치뿐이면 None(표시 생략)")
eq(supply.summarize_foreign_ratio([{"bizdate": "20261224", "foreignerHoldRatio": "-"}, {"bizdate": "20261223", "foreignerHoldRatio": "-"}]),
   None, "보유율 '-' 뿐이면 None")
eq(supply.summarize_foreign_ratio([]), None, "빈 응답이면 None")
fr_skip = supply.summarize_foreign_ratio([
    {"bizdate": "20261224", "foreignerHoldRatio": "45.55%"},
    {"bizdate": "20261223", "foreignerHoldRatio": "-"},
    {"bizdate": "20261222", "foreignerHoldRatio": "45.53%"},
    {"bizdate": "20261224", "foreignerHoldRatio": "45.55%"},
])
eq((fr_skip["days"], fr_skip["latest_date"], fr_skip["oldest_date"], fr_skip["change_pp"]),
   (2, "2026-12-24", "2026-12-22", 0.02), "비는 행·중복 날짜는 건너뜀")
fr_many = [{"bizdate": f"2026{m:02d}{d:02d}", "foreignerHoldRatio": f"{40 + i * 0.1:.2f}%"}
           for i, (m, d) in enumerate([(12, 24), (12, 23), (12, 22), (12, 21), (12, 18)])]
eq(len(supply.summarize_foreign_ratio(fr_many, days=3)["points"]), 3, "days 보다 많으면 최근 days 개만")

print()
if failures:
    print(f"[FAIL] {len(failures)}건 실패")
    for f in failures:
        print(" -", f)
    sys.exit(1)
print("전체 통과")
