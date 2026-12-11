# 국장 매매 타이밍 (PWA)

국장 **일봉 스윙 매매 타이밍** 앱. 네이버 금융 공개 일봉으로 37종목(코스피·코스닥 대형 + 시총 3,000억~4조원
중소형주 균형, 매주 금요일 장후 유동성 상위 종목으로 자동 교체)을 분석해 신호등(🟢🟡🔴)과
진입가·목표가·손절가를 보여주고, 증권사 앱에서 바로 주문할 수 있도록 수량·수수료·세금까지 계산한다.
설치형 PWA(홈 화면 추가)로 오프라인에서도 마지막 신호를 볼 수 있다.

- 배포 주소: <https://chojs0925-collab.github.io/stock-timing-pwa/>
- 화면: 3개 탭 — 오늘의 픽 / 내 종목 / 원칙·연동 (412×915 모바일 기준, 360px까지 대응)

## 폴더 구조

```
.
├─ index.html            화면 골격 (3개 탭 + 주문 계산 시트)
├─ styles.css            다크 핀테크 모바일 UI
├─ app.js                렌더링·계산·localStorage·#import=·서비스워커 등록
├─ sw.js                 오프라인 캐시 (앱 셸 캐시 우선, data/ 네트워크 우선)
├─ manifest.webmanifest  PWA 설치 정보
├─ icons/                192·512·maskable·apple-touch 아이콘
├─ data/
│  ├─ signals.json       분석 결과 (앱이 읽는 유일한 실시간 파일)
│  ├─ catalog.json       코스피·코스닥 시총 상위 200종목 (종목코드 입력·검색용)
│  ├─ holdings.json      공개용 보유 종목 자리 (빈 배열)
│  ├─ backtest.json      신호 과거 검증 결과
│  ├─ raw/{code}.json    종목별 일봉 캐시 (오프라인 재계산용)
│  ├─ history/           기준일별 추천 스냅샷 + index.json
│  └─ universe_rotation.json  마지막 주간 교체 결과(편입·편출 기록)
└─ engine/
   ├─ naver.py           네이버 금융 일봉/종목목록 + 공시·투자자별 매매동향 수집
   ├─ indicators.py      지표·KRX 호가단위·점수·수수료 계산
   ├─ disclosure.py      최근 14일 공시 악재 키워드 필터(감점)
   ├─ supply.py          외국인·기관 5거래일 수급 가산
   ├─ analyze.py         분석 실행 → data/signals.json
   ├─ rotate_universe.py 주 1회 분석 대상 교체 → engine/universe.json
   ├─ backtest.py        신호 과거 검증 → data/backtest.json
   ├─ test_indicators.py 지표·호가단위·비용 단위 테스트
   ├─ test_extras.py     공시·수급 단위 테스트
   ├─ universe.json      분석 대상 37종목(pinned=자동 교체 제외)
   ├─ make_icons.py      아이콘 생성
   └─ verify_ui.py       Playwright UI 자동 검증
```

## 실행

```bash
python3 engine/analyze.py          # 최신 일봉 + 공시·수급으로 signals.json 갱신 (약 1분)
python3 engine/analyze.py --offline # 네트워크 없이 data/raw·extras 캐시로 재계산
python3 engine/test_indicators.py  # 지표·호가단위·비용 단위 테스트
python3 engine/test_extras.py      # 공시·수급 단위 테스트
python3 engine/rotate_universe.py --dry-run   # 이번 주에 교체하면 어떻게 되는지 확인(파일 안 씀)
python3 engine/rotate_universe.py              # 실제 교체 → engine/universe.json 갱신
python3 engine/backtest.py         # 신호 과거 검증 갱신
python3 -m http.server 8765        # 로컬 확인: http://127.0.0.1:8765/index.html
```

## 분석 대상 37종목은 매주 금요일 장후 자동 교체된다

`engine/rotate_universe.py`가 네이버 금융 시가총액 목록으로 유니버스를 다시 채운다.
정기 실행은 `scheduled-actions/📈-국장-타이밍-장후-자동-갱신`(금요일 15:40)이 `analyze.py` 앞에서 호출한다.

- **제외**: 스팩 · ETF/ETN · 우선주 · 리츠/펀드 · 거래정지(거래대금 0) · 상장 65거래일 미만 ·
  일봉이 끊긴 종목, 그리고 시총 3,000억원 미만
- **버킷과 정원**: 코스피 대형(시총 4조원↑) 12 · 코스피 중소형(3,000억~4조원) 9 ·
  코스닥 대형 5 · 코스닥 중소형 11 = 37종목
  (12-10 엠젠솔루션·12-11 제이앤티씨를 고정 종목으로 넣으면서 코스닥 중소형 정원을 9→10→11로
  한 칸씩 늘려 기존 종목이 밀려나지 않게 했다)
- **순위**: 최근 20거래일 평균 거래대금(종가×거래량). 하루짜리 급등 거래량에 휘둘리지 않게 20일 평균을 쓴다.
- **고정**: `universe.json`의 `"pinned": true` 종목은 무조건 유지한다(보유 종목·수동 관심 종목용.
  코드만 있고 수량·평단가는 없다). 고정을 바꿀 때는 `--pin-code 005930`처럼 추가하거나 파일에서 직접 고친다.
- **유지 우선**: 기존 종목은 정원의 1.5배 순위 안이면 그대로 두고, 신종목은 정원 안(상위 N위)에
  들 때만 넣는다. 매주 37종목이 통째로 갈리는 것을 막는 장치다.
- **선택 사항**: 관리종목처럼 공개 데이터로 안 잡히는 종목은 `engine/exclude.local.json`
  (`{"codes": ["000000"]}` 또는 `["000000"]`)에 적어 두면 빠진다.
- 교체 결과는 `data/universe_rotation.json`에 편입·편출로 남고, `--dry-run`은 `engine/universe.json`을
  건드리지 않고 예상만 출력한다.

## 보유 종목은 어디에도 저장되지 않는다

보유 종목·평균단가는 **브라우저 localStorage에만** 남는다. 서버도 저장소도 거치지 않는다.

- 공개 저장소의 `data/holdings.json`은 빈 배열(`[]`)이다. 실제 보유분은 `data/holdings.local.json`에만
  두며 `.gitignore`로 제외한다. `engine/analyze.py`도 기본값으로는 보유 종목을 `signals.json`에 넣지 않는다
  (`--include-holdings`는 로컬 확인용).
- 기기를 바꾸거나 초기 세팅할 때는 **가져오기 링크**를 쓴다.

  ```
  https://<배포주소>/#import=<base64(UTF-8 JSON)>
  JSON 형식: [{"code":"005930","name":"삼성전자","qty":10,"avgPrice":70000}, ...]
  ```

  URL 해시는 HTTP 요청으로 서버에 전송되지 않으므로, 링크를 열면 앱이 곧바로 localStorage에 저장하고
  `history.replaceState`로 주소창의 해시를 지운 뒤 "보유 종목 N종목 불러오기 완료" 안내를 띄운다.
  이후에는 어디에도 그 값이 남지 않는다.

## 분석 규칙

- **지표**: 20일/60일 이동평균 배열과 20일선 5거래일 기울기, Wilder RSI(14),
  20일 평균 대비 당일 거래량 배수, 최근 20일 고점 대비 눌림폭.
- **점수(0~100)**: 추세 40 + RSI 25 + 거래량 20 + 눌림 15.
  - 70점 이상 🟢 매수, 45~69 🟡 관망, 45 미만 🔴 주의
  - 20·60일선 역배열은 42점 상한, RSI 78 이상은 68점 상한, 고점 대비 -25% 이하는 50점 상한.
- **주문가**: 진입가=현재가, 손절가=1.5×ATR14(3.5~7.0% 클램프), 목표가=손절×2(7~14%),
  +3% 도달 시 손절선을 본전으로. 지수가 5일선 아래면 그 시장 신규 매수는 🟡 관망으로 내린다.
  KRX 호가단위(2,000원 미만 1원 / 5,000원 미만 5원 / 2만원 미만 10원 / 5만원 미만 50원 /
  20만원 미만 100원 / 50만원 미만 500원 / 이상 1,000원)로 반올림.
- **공시 악재(최근 14일)**: 유상증자·전환사채(CB)·BW·EB·주식담보·불성실공시·투자경고/관리종목·
  감사의견·횡령/배임·채무불이행 등은 **-15점**을 깎고 `오늘의 픽`에서 제외한다(앱에 `공시 주의 · 픽 제외` 섹션).
  합병·분할·투자주의·소송 등은 **-5점** 경고만 준다. 공시는 네이버 금융 공시 목록(KOSCOM 경유 DART/KIND, API 키 불필요)을 쓰고,
  조회에 실패하면 감점 없이 넘어가며 종목 상세에 "공시 조회 실패"를 표시한다.
- **수급 가산(최근 5거래일)**: 외국인·기관 동반 순매수 3일↑ **+8점**, 2일 **+6점**,
  한쪽만 4일 이상 **+5점**(100점 상한). 네이버 투자자별 매매동향 기준.
- **비용**: 수수료 0.00364% 기본(일반 온라인 0.015% 토글),
  매도세는 코스피·코스닥 모두 0.20%(2026년: 증권거래세 0.05% + 농특세 0.15%).

## 신호 과거 검증 (최근 결과)

- 구간 2026-06-26 ~ 2026-11-11, 매수 신호 145건
- 목표(+8%) 먼저 도달 28.3%, 손절(-4%) 먼저 도달 68.3%, 평균 수익률 -0.67%
- 즉 그 구간에서 '무조건 신호대로 사는' 규칙은 마이너스였다. 앱은 이 수치를 그대로 보여준다.
  → 신호는 후보를 좁히는 용도로만 쓰고, 매수는 시장 국면·분할·손절선 관리와 함께 판단할 것.

## 검증

```bash
python3 engine/verify_ui.py       # 로컬 서버가 떠 있어야 함
```

412×915 모바일 뷰포트에서 렌더링, 탭 전환, 주문 계산(예산·수수료 토글), `#import=` 가져오기와 해시 제거,
내 종목 추가·수정·삭제·새로고침 유지, 카탈로그 종목(분석 전) 추가, 오프라인 캐시, 360px 폭,
공시 주의 섹션·수급/공시 배지·상세 시트 수급 분해·+3% 본전손절 배지,
콘솔/런타임 에러 0건을 확인한다. (마지막 실행 75/75 통과)

검증 스크립트는 Playwright + 로컬 headless Chrome을 쓴다. Chrome 실행 파일 경로는 `CHROME_BIN` 환경변수로 지정한다.

```bash
curl -L -o chs.zip https://cdn.playwright.dev/builds/cft/159.0.8154.6/linux64/chrome-headless-shell-linux64.zip
unzip chs.zip -d ./tmp/chs && chmod +x ./tmp/chs/chrome-headless-shell-linux64/chrome-headless-shell
pip install playwright
```

## 유의

- 신호는 **일봉 종가 기준**이며 장중 실시간 가격이 아니다. 투자 자문이 아니다.
- 실제 주문은 증권사 앱·HTS에서 직접 한다. 자동 주문 연동은 `app.js`의 `brokerAdapter` 규격을 구현하면 된다.
