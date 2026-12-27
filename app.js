/* 국장 매매 타이밍 — 앱 로직
 * 데이터: data/signals.json (engine/analyze.py 생성), data/catalog.json, data/backtest.json
 */
'use strict';

/* ------------------------------------------------------------------ 유틸 */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const LS = {
  holdings: 'gj.holdings.v1',
  prefs: 'gj.prefs.v1',
  snaps: 'gj.snapshots.v1',
  risk: 'gj.risk.v1',        // 허용 손실 계산기 입력(시드·허용 손실%) — 이 폰에만 저장
};

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];

const nf = new Intl.NumberFormat('ko-KR');
const fmt = (n) => nf.format(Math.round(Number(n) || 0));
const fmtPct = (v, digits = 2) => `${Number(v) > 0 ? '+' : ''}${Number(v || 0).toFixed(digits)}%`;
const fmtPrice = (n) => `${fmt(n)}원`;
const fmtDateLabel = (iso) => {
  if (!iso) return '';
  const d = new Date(`${iso}T00:00:00+09:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return `${iso} (${WEEKDAYS[d.getDay()]})`;
};
const escapeHtml = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
));

const signalClass = (signal) => ({ BUY: 'buy', WATCH: 'watch', SELL: 'sell' }[signal] || 'na');
const pnlClass = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : 'flat');

/* -------------------------------------- 정규장·애프터마켓 금액 구분
 * signals.json 은 정규장 금액(close·change_pct)과 애프터마켓 금액
 * (after_price·after_change_pct·after_status)을 따로 담는다.
 * after_price 가 없으면 기존처럼 정규장 금액만 보여준다.
 */
const hasAfter = (s) => Number(s?.after_price) > 0;
const afterOpen = (s) => hasAfter(s) && s.after_status === 'OPEN';
function afterState(s) {
  return s.after_status === 'OPEN'
    ? { k: 'open', t: '진행중' }
    : { k: 'closed', t: '마감' };
}
const afterChip = (s) => {
  const st = afterState(s);
  return `<span class="after-chip ${st.k}">${st.t}</span>`;
};
const afterLine = (s, big = false) => {
  if (!hasAfter(s)) return '';
  return `<div class="px-after${big ? ' big' : ''}">
      <span class="px-tag aft">애프터</span>
      <b>${fmt(s.after_price)}</b><span class="won">원</span>
      <span class="chg ${pnlClass(s.after_change_pct)}">${fmtPct(s.after_change_pct)}</span>
      ${afterChip(s)}
    </div>`;
};

/* 지수 5일선 상태 — analyze.py index_summary() 의 allow_new_buy */
function marketInfo(market) {
  const idx = state.data?.index || {};
  return idx[String(market || '').toLowerCase()] || null;
}
function marketAllows(market) {
  const info = marketInfo(market);
  return !info || info.allow_new_buy !== false;
}
const marketName = (key) => (key === 'kospi' ? '코스피' : key === 'kosdaq' ? '코스닥' : key);

/* ------------------------------------------- 초보자용 3초 판단 (engine/beginner.py)
 * verdict_key: 'no_entry'(절대 진입 금지) | 'wait'(기다리기 (관망)) | 'buy_split'(분할 매수 검토)
 * plain_reason · risk_reward · recommended_weight_pct · scorecard(4축) · trap_checks(3줄)
 */
const VERDICT_CLASS = { no_entry: 'red', wait: 'amber', buy_split: 'green' };
function verdictClass(s) {
  if (s?.verdict_key && VERDICT_CLASS[s.verdict_key]) return VERDICT_CLASS[s.verdict_key];
  if (s?.verdict_tone === 'red' || s?.verdict_tone === 'green') return s.verdict_tone;
  return 'amber';
}
function verdictText(s) {
  if (s?.verdict_badge) return s.verdict_badge;
  return s?.signal === 'BUY' ? '분할 매수 검토' : s?.signal === 'SELL' ? '절대 진입 금지' : '기다리기 (관망)';
}

/* 카드·시트 맨 위의 「3초 판단」 — 핵심 4칸(현재가·손절가·목표가·권장 비중) + 손익비 */
function judgeBox(s) {
  const tone = verdictClass(s);
  const rr = Number(s?.risk_reward);
  const rrTxt = Number.isFinite(rr) ? rr.toFixed(1) : '-';
  const w = Number.isFinite(Number(s?.recommended_weight_pct)) ? Number(s.recommended_weight_pct) : 15;
  const chg = (s?.change_pct ?? 0) > 0 ? 'up' : (s?.change_pct ?? 0) < 0 ? 'down' : 'flat';
  const reason = s?.plain_reason || s?.reason || '';
  const weightNote = s?.weight_note || '한 종목에 몰지 말고 전체 돈의 15% 이하로 나눠 담는 걸 권장해요';
  return `
  <div class="judge-box ${tone}">
    <div class="judge-head">
      <span class="judge-title">3초 판단</span>
      <span class="verdict-badge ${tone}">${escapeHtml(verdictText(s))}</span>
    </div>
    <p class="judge-reason">${escapeHtml(reason)}</p>
    <div class="judge-grid">
      <div><span>현재가</span><b>${fmt(s?.close)}원</b><small class="chg ${chg}">${fmtPct(s?.change_pct || 0)}</small></div>
      <div class="stop"><span>손절가 <em>이 가격 아래면 정리</em></span><b>${fmt(s?.stop)}원</b></div>
      <div class="target"><span>목표가 <em>1차 기대 가격</em></span><b>${fmt(s?.target)}원</b></div>
      <div class="weight"><span>권장 비중 <em>한 종목 최대</em></span><b>${w}%</b></div>
    </div>
    <p class="judge-foot">손익비 <b>1 : ${rrTxt}</b> — 1원 잃을 자리에서 ${rrTxt}원을 벌 수 있는 자리예요.<br>${escapeHtml(weightNote)}</p>
  </div>`;
}

/* 물타기 금지 — 평단가 아래(손실 중) + 경고/약세 상태인 보유 종목 */
function averagingWarnHTML(avgPrice, stock) {
  const avg = Number(avgPrice) || 0;
  if (!stock || !stock.analyzed || !avg) return '';
  const close = Number(stock.close) || 0;
  if (!(close > 0 && close < avg)) return '';
  const weak = stock.verdict_key
    ? stock.verdict_key !== 'buy_split'
    : (stock.signal !== 'BUY' || stock.market_blocked === true
      || stock.disclosure_risk === 'strong' || stock.trading_halted === true);
  const hardWeak = stock.disclosure_risk === 'strong' || stock.trading_halted === true
    || (stock.stop && close <= stock.stop);
  if (!(weak || hardWeak)) return '';
  return `<div class="averaging-warn">
      <b>⚠️ 물타기 금지</b>
      <p>지금은 떨어지는 흐름이라 '싸졌으니 더 사야지(물타기)'는 위험해요. 다시 오르기 시작하는 걸 확인하기 전까진 현금을 아끼세요.</p>
    </div>`;
}

function scorecardSection(s) {
  const axes = Array.isArray(s?.scorecard) ? s.scorecard : [];
  if (!axes.length) return '';
  return `
    <div class="sheet-section scorecard-section">
      <h3>4가지 눈으로 보기 <em class="obs-tag">총점을 네 갈래로 나눠 봤어요</em></h3>
      <div class="sc-list">
        ${axes.map((a) => `
          <div class="sc-row ${escapeHtml(a.level || 'mid')}">
            <div class="sc-top">
              <span class="sc-label">${escapeHtml(a.label)}</span>
              <span class="sc-q">${escapeHtml(a.question || '')}</span>
              <b class="sc-score">${Math.round(Number(a.score) || 0)}</b>
            </div>
            <div class="sc-bar"><i style="width:${Math.max(0, Math.min(100, Number(a.score) || 0))}%"></i></div>
            <p class="sc-note">${escapeHtml(a.note || '')}</p>
          </div>`).join('')}
      </div>
    </div>`;
}

function trapSection(s) {
  const list = Array.isArray(s?.trap_checks) ? s.trap_checks : [];
  if (!list.length) return '';
  return `
    <div class="sheet-section trap-section">
      <h3>함정 체크 3줄 <em class="obs-tag">초보자가 자주 속는 자리인지 확인</em></h3>
      <ul class="trap-list">
        ${list.map((t) => `<li class="${t.ok ? 'ok' : 'warn'}">
          <span class="trap-icon" aria-hidden="true">${t.icon || (t.ok ? '✓' : '⚠')}</span>
          <div><b>${escapeHtml(t.label)}</b><small>${escapeHtml(t.note || '')}</small></div>
        </li>`).join('')}
      </ul>
    </div>`;
}

/* ------------------------------------------- 판정단에서 가져온 도우미 4종 (2026-12-27)
 * ① 찬성 vs 반대 한 줄 토론 (debate) — engine/beginner.py, 실측 지표만 사용
 * ② 허용 손실 기준 매수 주수 계산기 — 시드·허용 손실%는 localStorage(gj.risk.v1)에만 저장
 * ③ 성향별 진입 3줄 (style_plans) — 공격형·중립형·보수형
 * ④ 외인 보유율 20일 추이 (foreign_ratio) · 주/월봉 보기 (data/bars.json, 일봉을 합쳐 집계)
 */
function debateSection(s) {
  const d = s?.debate;
  if (!d || (!d.bull && !d.bear && !d.summary)) return '';
  return `
    <div class="sheet-section debate-section">
      <h3>찬성 vs 반대 한 줄 토론 <em class="obs-tag">실측 지표만 · 점수 미반영</em></h3>
      <div class="debate-grid">
        <div class="debate-side bull">
          <span class="debate-tag">찬성 · 오를 이유</span>
          <p class="debate-bull">${escapeHtml(d.bull || '')}</p>
        </div>
        <div class="debate-side bear">
          <span class="debate-tag">반대 · 조심할 이유</span>
          <p class="debate-bear">${escapeHtml(d.bear || '')}</p>
        </div>
      </div>
      <p class="debate-summary ${verdictClass(s)}">${escapeHtml(d.summary || '')}</p>
    </div>`;
}

function stylePlansSection(s) {
  const list = Array.isArray(s?.style_plans) ? s.style_plans : [];
  if (!list.length) return '';
  const hold = s?.verdict_key === 'no_entry';
  return `
    <div class="sheet-section style-section">
      <h3>성향별 진입 3줄 <em class="obs-tag">${hold ? '절대 진입 금지 · 세 성향 모두 보류' : '공격 · 중립 · 보수'}</em></h3>
      <ul class="style-list">
        ${list.map((p, i) => `
          <li class="style-${escapeHtml(p.key || ['aggressive', 'neutral', 'conservative'][i] || 'neutral')}${hold ? ' hold' : ''}">
            <div class="style-head"><b>${escapeHtml(p.label || '')}</b><small>${hold ? '지금은 보류' : escapeHtml(p.desc || '')}</small></div>
            <p>${escapeHtml(p.line || '')}</p>
          </li>`).join('')}
      </ul>
    </div>`;
}

/* ② 허용 손실 기준 매수 주수 계산기 — 계산은 순수 함수로 분리한다 */
function lossRiskPlan(stock, seed, lossPct) {
  const entry = Math.round(Number(stock?.entry) || Number(stock?.close) || 0);
  const stop = Math.round(Number(stock?.stop) || 0);
  const perShare = Math.max(1, entry - stop);           // 1주당 손실폭 = 진입가 − 손절가
  const seedVal = Math.max(0, Math.round(Number(seed) || 0));
  const pct = Math.min(RISK_LOSS_MAX, Math.max(0, Number(lossPct) || 0));
  const allowLoss = Math.round(seedVal * pct / 100);     // 1회 허용 손실액 = 시드 × 허용 손실%
  const qtyByLoss = Math.floor(allowLoss / perShare);    // 손실 기준 권장 수량
  const capAmount = Math.floor(seedVal * RISK_WEIGHT_CAP_PCT / 100);
  const qtyByCap = entry > 0 ? Math.floor(capAmount / entry) : 0;   // 15% 상한 기준 수량
  const capped = qtyByLoss > qtyByCap;
  const qty = Math.min(qtyByLoss, qtyByCap);
  const maxLoss = qty * perShare;
  return {
    entry, stop, perShare, seed: seedVal, lossPct: pct, allowLoss,
    qtyByLoss, capAmount, qtyByCap, capped, qty, maxLoss,
    weightPct: seedVal ? (qty * entry / seedVal) * 100 : 0,
  };
}

function riskResultHTML(stock) {
  if (stock?.verdict_key === 'no_entry') {
    return `<div class="risk-blocked">
        <b>계산하지 않아요 — 지금은 절대 진입 금지 종목이에요</b>
        <p>${escapeHtml(stock.plain_reason || '지금은 매수할 자리가 아니에요.')}</p>
        <small>매수 주수를 계산해도 들어갈 자리가 아니에요. '절대 진입 금지' 종목은 수량을 안내하지 않아요.</small>
      </div>`;
  }
  const p = lossRiskPlan(stock, state.risk.seed, state.risk.lossPct);
  if (p.qty < 1) {
    let why;
    if (p.qtyByLoss < 1 && p.qtyByCap < 1) {
      why = `허용 손실액 ${fmt(p.allowLoss)}원으로는 1주당 손실폭 ${fmt(p.perShare)}원을 감당하지 못하고, 시드의 15%(${fmt(p.capAmount)}원)로도 1주(${fmt(p.entry)}원)를 못 사요. 시드를 늘리거나 손절이 더 가까운 자리를 기다리세요.`;
    } else if (p.qtyByLoss < 1) {
      why = `허용 손실액 ${fmt(p.allowLoss)}원이 1주당 손실폭 ${fmt(p.perShare)}원보다 적어 0주예요. 허용 손실(%)을 조금 늘리거나 시드를 늘려보세요.`;
    } else {
      why = `시드의 15% 상한(${fmt(p.capAmount)}원)으로는 1주(${fmt(p.entry)}원)를 못 사요. 시드를 조금 늘려보세요.`;
    }
    return `<div class="risk-zero"><b>권장 수량 0주</b><p>${escapeHtml(why)}</p></div>`;
  }
  const waitNote = stock?.verdict_key === 'wait'
    ? `<p class="risk-note wait">지금은 '기다리기 (관망)' 상태라 참고용 계산이에요. 사기 전에 3초 판단을 확인하세요.</p>` : '';
  const capMsg = p.capped
    ? `<p class="risk-note cap">⚠️ 손실 기준으로는 ${fmt(p.qtyByLoss)}주지만, 한 종목 권장 비중 15% 상한(${fmt(p.capAmount)}원)에 걸려 <b>최대 ${fmt(p.qtyByCap)}주</b>까지만 권장해요. 한 종목에 몰지 마세요.</p>`
    : `<p class="risk-note ok">손실 기준 수량이 15% 상한 이내예요. 이만큼이면 손절돼도 시드의 ${p.lossPct}%(${fmt(p.allowLoss)}원) 안에서 끝나요.</p>`;
  return `
    <div class="risk-grid">
      <div><span>1회 허용 손실액</span><b>${fmt(p.allowLoss)}원</b><small>시드의 ${p.lossPct}%</small></div>
      <div><span>1주당 손실폭</span><b>${fmt(p.perShare)}원</b><small>진입 ${fmt(p.entry)} − 손절 ${fmt(p.stop)}</small></div>
      <div class="main"><span>권장 수량 (손실 기준)</span><b>${fmt(p.qtyByLoss)}주</b><small>${fmt(p.allowLoss)} ÷ ${fmt(p.perShare)}</small></div>
      <div><span>15% 상한 수량</span><b>${fmt(p.qtyByCap)}주</b><small>시드 15% = ${fmt(p.capAmount)}원</small></div>
    </div>
    <p class="risk-final">최종 권장 <b>${fmt(p.qty)}주</b> · 매수금 ${fmt(p.qty * p.entry)}원(시드의 ${p.weightPct.toFixed(1)}%) · 손절되면 최대 <b class="down">-${fmt(p.maxLoss)}원</b> 손실</p>
    ${capMsg}${waitNote}`;
}

function lossCalcSection(stock) {
  const presets = [0.5, 1, 1.5, 2, 3, 5];
  return `
    <div class="sheet-section risk-section">
      <h3>허용 손실 기준 매수 주수 계산기 <em class="obs-tag">이 폰에만 저장</em></h3>
      <p class="risk-intro">이번 매매가 손절되더라도 내 돈의 몇 %까지만 잃겠다고 정하면, 그 금액과 이 종목의 손절 폭으로 '몇 주를 사면 되는지' 계산해 줘요.</p>
      <div class="risk-inputs">
        <label class="risk-field">
          <span>내 투자 시드</span>
          <div class="risk-input-row"><input id="riskSeed" class="budget-input" type="text" inputmode="numeric" value="${fmt(state.risk.seed)}" aria-label="내 투자 시드"><em class="budget-unit">원</em></div>
        </label>
        <label class="risk-field">
          <span>1회 허용 손실</span>
          <div class="risk-input-row"><input id="riskLoss" class="budget-input" type="number" inputmode="decimal" min="${RISK_LOSS_MIN}" max="${RISK_LOSS_MAX}" step="0.1" value="${state.risk.lossPct}" aria-label="1회 허용 손실 비율"><em class="budget-unit">%</em></div>
        </label>
      </div>
      <div class="quick-chips" id="riskChips">
        ${presets.map((v) => `<button type="button" data-loss="${v}" class="${Math.abs(v - state.risk.lossPct) < 0.001 ? 'active' : ''}">${v}%</button>`).join('')}
      </div>
      <div id="riskResult" class="risk-result">${riskResultHTML(stock)}</div>
      <p class="warn-line">수수료·세금은 빼고 계산한 어림값이에요. 입력한 시드·비율은 이 폰(localStorage)에만 저장되고 서버·깃으로 보내지 않아요.</p>
    </div>`;
}

function bindRiskCalc(stock) {
  const seedInput = $('#riskSeed');
  const lossInput = $('#riskLoss');
  const box = $('#riskResult');
  if (!seedInput || !lossInput || !box) return;
  const refresh = () => { box.innerHTML = riskResultHTML(stock); };
  const markChips = () => $$('#riskChips [data-loss]').forEach((b) => {
    b.classList.toggle('active', Math.abs(Number(b.dataset.loss) - state.risk.lossPct) < 0.001);
  });
  const setLoss = (v) => {
    const n = Number(v);
    const val = Number.isFinite(n) ? Math.min(RISK_LOSS_MAX, Math.max(RISK_LOSS_MIN, Math.round(n * 10) / 10)) : RISK_LOSS_DEFAULT;
    state.risk.lossPct = val;
    lossInput.value = val;
    markChips();
    saveRisk();
    refresh();
  };
  seedInput.addEventListener('input', () => {
    const digits = String(seedInput.value).replace(/[^\d]/g, '').slice(0, 12);
    seedInput.value = digits ? fmt(digits) : '';
  });
  seedInput.addEventListener('change', () => {
    const v = parseInt(String(seedInput.value).replace(/[^\d]/g, ''), 10) || 0;
    state.risk.seed = v > 0 ? v : RISK_SEED_DEFAULT;
    seedInput.value = fmt(state.risk.seed);
    saveRisk();
    refresh();
  });
  seedInput.addEventListener('blur', () => {
    if (!seedInput.value) {
      state.risk.seed = RISK_SEED_DEFAULT;
      seedInput.value = fmt(state.risk.seed);
      saveRisk();
      refresh();
    }
  });
  lossInput.addEventListener('change', () => setLoss(lossInput.value));
  $$('#riskChips [data-loss]').forEach((btn) => btn.addEventListener('click', () => setLoss(btn.dataset.loss)));
}

/* ④ 큰 추세 보기 — data/bars.json(일봉을 주·월로 합친 시리즈)을 상세 시트에서 지연 로드 */
const TREND_PERIODS = {
  d: { label: '일봉', limit: 60, maWin: 20, maName: '20일선', unit: '거래일', phrase: '단기 흐름' },
  w: { label: '주봉', limit: 40, maWin: 20, maName: '20주선', unit: '주', phrase: '큰 흐름' },
  m: { label: '월봉', limit: 12, maWin: 5, maName: '5개월선', unit: '개월', phrase: '아주 큰 흐름' },
};

function loadBars() {
  if (state.bars) return Promise.resolve(state.bars);
  if (!state.barsLoading) {
    state.barsLoading = fetchJSON('data/bars.json')
      .then((d) => { state.bars = d; return d; })
      .catch((err) => { state.barsLoading = null; throw err; });
  }
  return state.barsLoading;
}

function smaSeries(values, win) {
  return values.map((_, i) => {
    if (i < win - 1) return null;
    let sum = 0;
    for (let j = i - win + 1; j <= i; j += 1) sum += values[j];
    return sum / win;
  });
}

function trendStats(rows, period) {
  const cfg = TREND_PERIODS[period] || TREND_PERIODS.d;
  const closes = rows.map((r) => Number(r[4]));
  const first = closes[0];
  const last = closes[closes.length - 1];
  const changePct = first ? (last / first - 1) * 100 : 0;
  const highs = rows.map((r) => Number(r[2]));
  const lows = rows.map((r) => Number(r[3]));
  const ma = smaSeries(closes, cfg.maWin);
  const maLast = ma[ma.length - 1];
  const hasMa = maLast !== null && maLast !== undefined;
  return {
    cfg, first, last, changePct,
    high: Math.max(...highs), low: Math.min(...lows),
    ma, maLast, hasMa, above: hasMa ? last >= maLast : null,
    startDate: rows[0][0], endDate: rows[rows.length - 1][0], bars: rows.length,
  };
}

function trendSvg(rows, ma) {
  const W = 320;
  const H = 112;
  const P = 10;
  const closes = rows.map((r) => Number(r[4]));
  const vals = closes.concat(ma.filter((v) => v !== null && v !== undefined));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const n = closes.length;
  const x = (i) => P + (n <= 1 ? 0 : (i / (n - 1)) * (W - P * 2));
  const y = (v) => H - P - ((v - min) / span) * (H - P * 2);
  const pts = closes.map((c, i) => `${x(i).toFixed(1)},${y(c).toFixed(1)}`).join(' ');
  const baseY = (H - P).toFixed(1);
  const area = `${x(0).toFixed(1)},${baseY} ${pts} ${x(n - 1).toFixed(1)},${baseY}`;
  const maPts = ma.map((v, i) => (v === null || v === undefined ? null
    : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean).join(' ');
  return `<svg class="trend-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(rows[0][0])}부터 ${escapeHtml(rows[n - 1][0])}까지 종가 흐름">
      <polygon class="area" points="${area}"></polygon>
      ${maPts ? `<polyline class="ma" points="${maPts}"></polyline>` : ''}
      <polyline class="line" points="${pts}"></polyline>
      <circle class="dot" cx="${x(n - 1).toFixed(1)}" cy="${y(closes[n - 1]).toFixed(1)}" r="3"></circle>
    </svg>`;
}

function trendChartHTML(series, period, error) {
  const cfg = TREND_PERIODS[period] || TREND_PERIODS.d;
  if (error) return `<p class="trend-empty">차트 데이터를 불러오지 못했어요. 새로고침 후 다시 시도해 주세요.</p>`;
  const all = Array.isArray(series?.[period]) ? series[period] : [];
  if (all.length < 2) return `<p class="trend-empty">${cfg.label} 데이터가 아직 부족해요.</p>`;
  const rows = all.slice(-cfg.limit);
  const t = trendStats(rows, period);
  const up = t.changePct >= 0;
  const cls = up ? 'up' : 'down';
  const chg = `${t.changePct > 0 ? '+' : ''}${t.changePct.toFixed(1)}%`;
  const line = t.hasMa
    ? `최근 ${t.bars}${t.cfg.unit} 동안 ${chg} ${up ? '올랐어요' : '내렸어요'}. ${t.cfg.maName}(${fmt(t.maLast)}원) ${t.above ? `위에 있어 ${t.cfg.phrase}은 위쪽이에요.` : `아래에 있어 ${t.cfg.phrase}은 아직 약해요.`}`
    : `최근 ${t.bars}${t.cfg.unit} 동안 ${chg} ${up ? '올랐어요' : '내렸어요'}.`;
  return `
    <div class="trend-chart-body ${cls}">
      ${trendSvg(rows, t.ma)}
      <div class="trend-axis"><span>${escapeHtml(t.startDate)}</span><span>${escapeHtml(t.endDate)}</span></div>
      <div class="trend-stats">
        <div><span>기간 수익률</span><b class="chg ${cls}">${chg}</b></div>
        <div><span>기간 최고</span><b>${fmt(t.high)}원</b></div>
        <div><span>기간 최저</span><b>${fmt(t.low)}원</b></div>
        <div><span>${t.cfg.maName}</span><b>${t.hasMa ? (t.above ? '위' : '아래') : '-'}</b></div>
      </div>
      <p class="trend-line">${escapeHtml(line)}</p>
      <p class="trend-note">${t.cfg.label} ${t.bars}${t.cfg.unit}(${escapeHtml(t.startDate)} ~ ${escapeHtml(t.endDate)}) · 실선=종가, 점선=이동평균 · 점수 미반영</p>
    </div>`;
}

function trendSection(stock) {
  const series = state.bars?.series?.[stock.code];
  const inner = series ? trendChartHTML(series, state.sheetPeriod, false) : '<p class="trend-loading">차트 불러오는 중…</p>';
  return `
    <div class="sheet-section trend-section">
      <h3>큰 추세 보기 <em class="obs-tag">주봉·월봉은 일봉을 합쳐 계산</em></h3>
      <div class="segmented period-toggle" id="periodToggle" role="tablist" aria-label="차트 기간">
        ${['d', 'w', 'm'].map((p) => `<button type="button" data-period="${p}" class="${state.sheetPeriod === p ? 'active' : ''}" role="tab" aria-selected="${state.sheetPeriod === p}">${TREND_PERIODS[p].label}</button>`).join('')}
      </div>
      <div id="trendChart" class="trend-chart">${inner}</div>
    </div>`;
}

function renderTrend(stock) {
  const box = $('#trendChart');
  if (!box) return;
  const draw = (err = false) => {
    if (state.sheetCode !== stock.code) return;
    const el = $('#trendChart');
    if (!el) return;
    const series = state.bars?.series?.[stock.code];
    if (err) el.innerHTML = trendChartHTML(null, state.sheetPeriod, true);
    else if (!series) el.innerHTML = trendChartHTML(null, state.sheetPeriod, false);
    else el.innerHTML = trendChartHTML(series, state.sheetPeriod, false);
  };
  if (state.bars) { draw(); return; }
  box.innerHTML = '<p class="trend-loading">차트 불러오는 중…</p>';
  loadBars().then(() => draw()).catch(() => draw(true));
}

function bindTrend(stock) {
  $$('#periodToggle [data-period]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.sheetPeriod = btn.dataset.period;
      $$('#periodToggle [data-period]').forEach((b) => {
        const on = b === btn;
        b.classList.toggle('active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      renderTrend(stock);
    });
  });
  renderTrend(stock);
}

/* ---------------------------------------- 공시·수급 (engine/analyze.py)
 * disclosure_risk: 'strong'(악재, 픽 제외) | 'caution'(주의) | null
 * disclosure_alerts: [{date, title, level, label}] 최근 14일
 * supply_info: {foreign_buy_days, organ_buy_days, bonus, label, ...} 5거래일
 * score_adjust: {supply, disclosure, total} — 기술 점수(base_score)에 반영한 가산·감점
 */
const riskOf = (s) => (s?.disclosure_risk === 'strong' ? 'strong'
  : s?.disclosure_risk === 'caution' ? 'caution' : null);
const supplyOf = (s) => (s?.supply_info && Number(s.supply_info.bonus) > 0 ? s.supply_info : null);
const fmtDay = (iso) => String(iso || '').slice(5).replace('-', '/');
const fmtSigned = (n) => `${Number(n) > 0 ? '+' : ''}${fmt(n)}`;

function newsBadge(s, compact = false) {
  const risk = riskOf(s);
  if (!risk) return '';
  if (compact) {
    return risk === 'strong'
      ? '<span class="mini-flag news">⚠️ 공시</span>'
      : '<span class="mini-flag news soft">공시</span>';
  }
  return risk === 'strong'
    ? `<span class="news-badge strong">⚠️ 공시주의 <b>-${s.disclosure_penalty ?? 15}</b></span>`
    : `<span class="news-badge soft">공시 참고 <b>-${s.disclosure_penalty ?? 5}</b></span>`;
}

function supplyBadge(s, compact = false) {
  const sup = supplyOf(s);
  if (!sup) return '';
  if (compact) return `<span class="mini-flag flow">수급 +${sup.bonus}</span>`;
  return `<span class="flow-badge">📈 ${escapeHtml(sup.label || '외인·기관 수급')} <b>+${sup.bonus}</b></span>`;
}

function flowTags(s) {
  const tags = `${newsBadge(s)}${supplyBadge(s)}`;
  return tags ? `<div class="pick-tags">${tags}</div>` : '';
}

/* ---------------------------------------------- 관찰 배지 (strategy_flags)
 * engine/strategy_flags.py — 백테스트(scratch/bt-compare/REPORT.md)에서 검증한
 * VCP·RS / 테마 초입 조건을 매일 같은 식으로 계산한 관찰용 표시.
 * 점수·신호등·추천픽에는 반영하지 않는다(실시간 검증용).
 *   vcp_rs     : VCP(변동성 수축) + RS(20·60일 지수 대비 강세)
 *   theme_early: 당일 +3~10% 양봉 · 거래량 2배 이상 · 5일 +40% 미만
 */
const hasObs = (s) => Boolean(s?.strategy_flags && (s.strategy_flags.vcp_rs || s.strategy_flags.theme_early));
function obsBadges(s, compact = false) {
  const f = s?.strategy_flags;
  if (!f) return '';
  const cls = compact ? 'mini-flag obs' : 'obs-badge';
  const out = [];
  if (f.vcp_rs) out.push(`<span class="${cls} vcp">VCP·RS</span>`);
  if (f.theme_early) out.push(`<span class="${cls} theme">테마초입</span>`);
  return out.join('');
}

/* 시트: 관찰 배지가 붙은 종목만 조건 근거 숫자와 함께 보여준다 */
function obsSection(stock) {
  const f = stock?.strategy_flags;
  if (!hasObs(stock)) return '';
  const d = f.detail || {};
  const pct = (v) => (v === null || v === undefined ? '—' : `${Number(v) > 0 ? '+' : ''}${Number(v).toFixed(1)}%`);
  const num = (v) => (v === null || v === undefined ? '—' : Number(v).toFixed(2));
  const rows = [];
  if (f.vcp_rs) {
    const basis = [];
    if (d.vcp_atr) basis.push(`TR 수축비 ${num(d.tr_ratio)}(≤0.80)`);
    if (d.bb_break) basis.push(`BB 폭 ${num(d.bbw_ratio)}×(60일 중앙값, ≤0.80) + 종가 ≥ BB 상단`);
    rows.push(`<li><span class="obs-badge vcp">VCP·RS</span><span>VCP ${basis.join(' + ') || '성립'} · RS 20일 ${pct(d.ret20)}(지수 ${pct(d.idx_ret20)}) · 60일 ${pct(d.ret60)}(지수 ${pct(d.idx_ret60)}) 모두 상회</span></li>`);
  }
  if (f.theme_early) {
    rows.push(`<li><span class="obs-badge theme">테마초입</span><span>당일 ${pct(d.chg)} 양봉 · 거래량 ${num(d.vol_ratio)}배(≥2.0) · 5일 ${pct(d.ret5)}(< +40%)</span></li>`);
  }
  return `
    <div class="sheet-section obs-section">
      <h3>관찰 배지 <em class="obs-tag">실시간 검증용 · 본점수 미반영</em></h3>
      <ul class="obs-list">${rows.join('')}</ul>
    </div>`;
}

/* ----------------------------------------------------------------- state */
const state = {
  data: null,
  catalog: [],
  stockMap: new Map(),
  holdings: [],
  records: [],
  backtest: null,
  bars: null,            // data/bars.json — {series: {code: {d, w, m}}} (상세 시트 열 때 지연 로드)
  barsLoading: null,
  sheetPeriod: 'd',      // 상세 시트 차트 기간: 'd' 일 | 'w' 주 | 'm' 월
  risk: { seed: 1000000, lossPct: 1.5 },
  prefs: { budget: 1000000, feeMode: 'benefit', budgetByCode: {} },
  tab: 'picks',
  editingCode: null,
  sheetCode: null,
};

/* 허용 손실 계산기 입력 — 기본 예시값(시드 100만원 · 1회 1.5% 손실)으로 시작해 기기에만 저장한다 */
const RISK_SEED_DEFAULT = 1000000;
const RISK_LOSS_DEFAULT = 1.5;
const RISK_LOSS_MIN = 0.5;
const RISK_LOSS_MAX = 5;
const RISK_WEIGHT_CAP_PCT = 15;
function loadRisk() {
  try {
    const raw = JSON.parse(localStorage.getItem(LS.risk) || 'null');
    if (raw && typeof raw === 'object') {
      const seed = Math.round(Number(raw.seed));
      let lossPct = Number(raw.lossPct);
      if (!Number.isFinite(lossPct)) lossPct = RISK_LOSS_DEFAULT;
      lossPct = Math.min(RISK_LOSS_MAX, Math.max(RISK_LOSS_MIN, Math.round(lossPct * 10) / 10));
      state.risk = { seed: seed > 0 ? seed : RISK_SEED_DEFAULT, lossPct };
    }
  } catch (e) { /* 저장값이 깨져도 기본값으로 시작 */ }
}
function saveRisk() {
  try { localStorage.setItem(LS.risk, JSON.stringify(state.risk)); } catch (e) { /* 저장 실패 무시 */ }
}

function loadPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(LS.prefs) || 'null');
    if (raw && typeof raw === 'object') {
      state.prefs = {
        budget: Number(raw.budget) > 0 ? Number(raw.budget) : 1000000,
        feeMode: raw.feeMode === 'standard' ? 'standard' : 'benefit',
        budgetByCode: raw.budgetByCode && typeof raw.budgetByCode === 'object' ? raw.budgetByCode : {},
      };
    }
  } catch (e) { /* 저장값이 깨져도 기본값으로 시작 */ }
}
function savePrefs() {
  try { localStorage.setItem(LS.prefs, JSON.stringify(state.prefs)); } catch (e) { /* 용량 초과 등 무시 */ }
}
function loadHoldings() {
  try {
    const raw = localStorage.getItem(LS.holdings);
    if (raw === null) return null;
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr : null;
  } catch (e) { return null; }
}
function saveHoldings() {
  try { localStorage.setItem(LS.holdings, JSON.stringify(state.holdings)); } catch (e) { /* 무시 */ }
}
function loadRecords() {
  try {
    const arr = JSON.parse(localStorage.getItem(LS.snaps) || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch (e) { return []; }
}
function saveRecords() {
  try { localStorage.setItem(LS.snaps, JSON.stringify(state.records.slice(-30))); } catch (e) { /* 무시 */ }
}

/* ------------------------------------------------- URL 해시로 종목 가져오기
 * #import=<base64(UTF-8 JSON)> — URL 해시는 HTTP 요청으로 서버에 전송되지 않으므로
 * 보유 종목을 서버·저장소에 두지 않고 기기 브라우저 localStorage로만 옮길 수 있다.
 * 받는 형식: [{"code":"005930","name":"삼성전자","qty":10,"avgPrice":70000}, ...]
 */
const IMPORT_PREFIX = '#import=';

function decodeBase64Utf8(b64) {
  const binary = atob(b64.replace(/-/g, '+').replace(/_/g, '/'));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return new TextDecoder('utf-8').decode(bytes);
}

function normalizeImportedHoldings(raw) {
  const list = Array.isArray(raw) ? raw : (raw && Array.isArray(raw.holdings) ? raw.holdings : null);
  if (!list) throw new Error('holdings 배열이 없습니다');
  const out = [];
  for (const h of list) {
    if (!h || typeof h !== 'object') continue;
    const code = String(h.code ?? '').trim().toUpperCase();
    if (!/^[0-9A-Z]{6}$/.test(code)) continue;
    const qty = Math.round(Number(h.qty) || 0);
    const avg = Math.round(Number(h.avgPrice ?? h.avg_price) || 0);
    if (qty < 1 || avg < 1) continue;
    out.push({ code, name: String(h.name || code), qty, avg_price: avg });
  }
  return out;
}

function clearImportHash() {
  try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* 무시 */ }
}

function applyImportHash() {
  const hash = location.hash || '';
  const at = hash.indexOf(IMPORT_PREFIX);
  if (at < 0) return false;
  const encoded = hash.slice(at + IMPORT_PREFIX.length).split('&')[0];
  let list;
  try {
    list = normalizeImportedHoldings(JSON.parse(decodeBase64Utf8(encoded)));
    if (!list.length) throw new Error('가져올 종목이 없습니다');
  } catch (err) {
    console.warn('보유 종목 가져오기 실패:', err);
    clearImportHash();
    toast('보유 종목을 불러오지 못했어요. 링크를 다시 확인해 주세요');
    return false;
  }
  state.holdings = list;
  saveHoldings();
  clearImportHash();
  toast(`보유 종목 ${list.length}종목 불러오기 완료`);
  return true;
}

/* ------------------------------------------------------------------ 통신 */
async function fetchJSON(path) {
  const res = await fetch(`${path}${path.includes('?') ? '&' : '?'}t=${Date.now()}`, { cache: 'no-store' });
  if (!res.ok) throw new Error(`${path} ${res.status}`);
  return res.json();
}

/* ------------------------------------------------------------------ 부팅 */
async function boot() {
  loadPrefs();
  loadRisk();
  state.records = loadRecords();
  bindStaticEvents();
  renderAdapterCode();
  const imported = applyImportHash();

  try {
    state.data = await fetchJSON('data/signals.json');
  } catch (err) {
    showLoadError(err);
    return;
  }

  // 카탈로그·백테스트는 부가 정보 — 실패해도 화면은 뜬다
  const [catalog, backtest] = await Promise.all([
    fetchJSON('data/catalog.json').catch(() => null),
    fetchJSON('data/backtest.json').catch(() => null),
  ]);
  state.catalog = (catalog && catalog.stocks) || [];
  state.backtest = backtest;

  buildStockMap();
  seedHoldingsIfNeeded();
  seedRecord();
  renderAll();
  registerServiceWorker();

  if (imported) switchTab('holdings');
  else {
    const tab = new URLSearchParams(location.search).get('tab');
    if (tab && ['picks', 'holdings', 'rules'].includes(tab)) switchTab(tab);
  }

  // 앱이 이미 열린 상태에서 가져오기 링크를 붙여넣은 경우
  window.addEventListener('hashchange', () => {
    if (!applyImportHash()) return;
    seedHoldingsIfNeeded();
    renderAll();
    switchTab('holdings');
  });
}

function buildStockMap() {
  const map = new Map();
  for (const s of state.catalog) {
    map.set(s.code, {
      code: s.code, name: s.name, market: s.market,
      close: s.close, change_pct: s.change_pct, signal: null,
      target: null, stop: null, entry: null, score: null, rsi14: null,
      vol_ratio: null, analyzed: false,
    });
  }
  for (const s of state.data.stocks) {
    map.set(s.code, { ...map.get(s.code), ...s, analyzed: true });
  }
  state.stockMap = map;
}

/* 개인 정리·손절 기준가 — 비어있으면 키를 만들지 않아 기존 저장 데이터와 그대로 호환된다 */
function normalizeExit(raw) {
  const out = {};
  const target = Math.round(Number(raw.exitTarget ?? raw.exit_target) || 0);
  const stop = Math.round(Number(raw.exitStop ?? raw.exit_stop) || 0);
  if (target > 0) out.exitTarget = target;
  if (stop > 0) out.exitStop = stop;
  return out;
}

function seedHoldingsIfNeeded() {
  const stored = loadHoldings();
  if (stored !== null) {
    state.holdings = stored.filter((h) => h && h.code).map((h) => ({
      code: String(h.code),
      name: h.name || (state.stockMap.get(String(h.code))?.name ?? String(h.code)),
      qty: Math.max(1, Math.round(Number(h.qty) || 0)),
      avg_price: Math.max(1, Math.round(Number(h.avg_price) || 0)),
      ...normalizeExit(h),
    }));
    return;
  }
  const seed = state.data.holdings_seed;
  const list = seed && Array.isArray(seed.holdings) ? seed.holdings : [];
  state.holdings = list.map((h) => ({
    code: String(h.code),
    name: h.name,
    qty: Math.max(1, Math.round(Number(h.qty) || 1)),
    avg_price: Math.max(1, Math.round(Number(h.avg_price) || 1)),
    ...normalizeExit(h),
  }));
  saveHoldings();
}

function seedRecord() {
  const marketDate = state.data.market_date;
  const picks = state.data.picks.map((p) => ({
    code: p.code, name: p.name, signal: p.signal, score: p.score, close: p.close,
  }));
  const exist = state.records.findIndex((r) => r.date === marketDate);
  const rec = { date: marketDate, picks, savedAt: new Date().toISOString() };
  if (exist >= 0) state.records[exist] = rec;
  else state.records.push(rec);
  saveRecords();
}

/* --------------------------------------------------------------- 렌더링 */
function renderAll() {
  renderHeader();
  renderMarketCard();
  renderMacroCard();
  renderChips();
  renderPicks();
  renderDisclosureWatch();
  renderRebound();
  renderAllList();
  renderHoldings();
  renderRecords();
  renderBacktest();
  renderDataNotes();
  renderDatalist();
}

function renderHeader() {
  const updated = new Date(state.data.generated_at);
  const hh = String(updated.getHours()).padStart(2, '0');
  const mm = String(updated.getMinutes()).padStart(2, '0');
  const liveAfter = (state.data.stocks || []).some(afterOpen);
  $('#marketDate').textContent = `기준일 ${fmtDateLabel(state.data.market_date)} · 서버 반영 ${hh}:${mm}${liveAfter ? ' · 애프터마켓 진행 중' : ''}`;
}

function renderMarketCard() {
  const idx = state.data.index || {};
  const kospi = idx.kospi;
  const kosdaq = idx.kosdaq;
  const sum = state.data.summary;
  const box = $('#marketCard');
  if (!kospi && !kosdaq) { box.textContent = '시장 지수 정보를 불러오지 못했어요.'; return; }

  const row = (label, d) => {
    if (!d) return '';
    const cls = d.change_pct > 0 ? 'up' : d.change_pct < 0 ? 'down' : 'flat';
    const hasMa5 = d.ma5 !== undefined && d.ma5 !== null;
    const allowed = d.allow_new_buy !== false;
    const ma5Line = hasMa5
      ? `<div class="mk-ma5">
          <span>5일선 ${fmt(d.ma5)} ${allowed ? '위' : '아래'} (${fmtPct(d.above_ma5_pct, 2)})</span>
          <span class="mk-badge ${allowed ? 'ok' : 'hold'}">${allowed ? '신규 매수 가능' : '신규 매수 보류'}</span>
        </div>`
      : '';
    return `<div class="mk-top">
      <span class="mk-label">${label}</span>
      <div class="mk-index"><b>${fmt(d.level)}</b><span class="chg ${cls}">${fmtPct(d.change_pct)}</span></div>
      <span class="mk-phase ${String(d.phase).includes('상승') || String(d.phase).includes('반등') ? 'up' : 'down'}">${escapeHtml(d.phase)}</span>
    </div>${ma5Line}`;
  };

  const k = kospi || kosdaq;
  const blocked = ['kospi', 'kosdaq'].filter((key) => idx[key] && idx[key].allow_new_buy === false);
  const below = k.level < k.ma20;
  let note;
  if (blocked.length) {
    note = `${blocked.map(marketName).join('·')}가 5일선 아래예요. 이 시장 종목은 매수 조건을 채워도 <b>신규 매수 보류</b>로 내려 관망만 합니다. 새로 사기보다 보유 종목의 목표·손절 관리에 집중하는 구간이에요.`;
  } else if (below) {
    note = `지수가 20일선(${fmt(k.ma20)}) 아래예요. 이런 구간에서는 추천 종목도 계획 금액의 절반만, 손절선은 짧게 가져가세요.`;
  } else {
    note = `지수가 5일선(${fmt(k.ma5)}) 위에서 버티고 있어요. 매수 신호 종목은 분할로 접근해도 좋습니다.`;
  }

  const blockedCount = state.data.summary.blocked_buy || 0;
  const blockedLine = blockedCount
    ? `<p class="mk-sub">오늘 매수 조건을 채웠지만 5일선 아래라 보류된 종목 <b>${blockedCount}개</b></p>`
    : '';

  box.innerHTML = `
    ${row('코스피', kospi)}
    ${kosdaq ? `<div style="height:10px"></div>${row('코스닥', kosdaq)}` : ''}
    <p class="mk-sub">분석 ${sum.analyzed}종목 · 평균 점수 ${sum.avg_score}점 · 오늘 평균 등락 ${fmtPct(sum.avg_change_pct)}</p>
    ${blockedLine}
    <p class="mk-note">${note}</p>`;
}

/* ------------------------------------------ 쉬운 시장 환경 · 거시 방어 카드
 * engine/macro.py — VIX(시장 불안 지수) · 달러인덱스(달러 강도) · 미 10년물(미국 금리)
 * 경고(탈출) 0~4단계 / 회복 0~3단계와 한 줄 해석, 상단 결론 배너.
 */
function renderMacroCard() {
  const box = $('#macroCard');
  if (!box) return;
  const m = state.data?.macro;
  if (!m) { box.classList.add('hidden'); return; }
  box.classList.remove('hidden');

  const items = Array.isArray(m.items) ? m.items : [];
  const warn = m.warning || { level: 0, max: 4, label: '평온', tone: 'green', reasons: [] };
  const rec = m.recovery || { level: 0, max: 3, label: '회복 전', tone: 'red', items: [] };
  const con = m.conclusion || { title: '', detail: '', tone: 'amber' };
  const warnLevel = Math.max(0, Math.min(Number(warn.max) || 4, Number(warn.level) || 0));
  const recLevel = Math.max(0, Math.min(Number(rec.max) || 3, Number(rec.level) || 0));
  const segs = (n, max) => Array.from({ length: max + 1 }, (_, i) => `<i class="${i <= n ? 'on' : ''}"></i>`).join('');
  const fmtItem = (it) => {
    if (it.value === null || it.value === undefined) return '—';
    return `${Number(it.value).toFixed(it.digits ?? 2)}${it.unit || ''}`;
  };
  const dateTag = m.as_of ? `${String(m.as_of).slice(5).replace('-', '/')} 미국장 기준` : '';

  box.innerHTML = `
    <div class="macro-head">
      <h2>쉬운 시장 환경 · 거시 방어</h2>
      <span class="macro-date">${escapeHtml(dateTag)}</span>
    </div>
    <div class="macro-conclusion ${escapeHtml(con.tone || 'amber')}">
      <b>${escapeHtml(con.title || '')}</b>
      <p>${escapeHtml(con.detail || '')}</p>
    </div>
    <div class="macro-levels">
      <div class="lvl ${escapeHtml(warn.tone || 'amber')}">
        <div class="lvl-top"><span>탈출·경고 단계</span><b>${warnLevel}/${warn.max ?? 4} · ${escapeHtml(warn.label || '')}</b></div>
        <div class="lvl-segs">${segs(warnLevel, Number(warn.max) || 4)}</div>
      </div>
      <div class="lvl ${escapeHtml(rec.tone || 'amber')}">
        <div class="lvl-top"><span>회복 단계</span><b>${recLevel}/${rec.max ?? 3} · ${escapeHtml(rec.label || '')}</b></div>
        <div class="lvl-segs">${segs(recLevel, Number(rec.max) || 3)}</div>
      </div>
    </div>
    ${(warn.reasons || []).length ? `<p class="macro-reasons"><b>지금 켜진 경고</b> ${warn.reasons.map((r) => `<span>${escapeHtml(r)}</span>`).join('')}</p>` : ''}
    <div class="macro-items">
      ${items.map((it) => `
        <div class="macro-item ${escapeHtml(it.tone || 'na')}">
          <div class="mi-top">
            <span class="mi-label">${escapeHtml(it.label || it.short || '')}</span>
            <b class="mi-value">${escapeHtml(fmtItem(it))}</b>
          </div>
          <div class="mi-bar"><i style="width:${Math.max(0, Math.min(100, Number(it.gauge_pct) || 0))}%"></i></div>
          <p class="mi-line">${escapeHtml(it.line || '')}</p>
        </div>`).join('')}
    </div>
    <p class="macro-foot">${m.checked === false
      ? '거시 지표를 불러오지 못해 지수 5일선 흐름만 반영했어요.'
      : `출처: ${escapeHtml(m.source || 'Yahoo Finance')}${m.from_cache ? ' · 이전에 받아 둔 값' : ''}`}</p>`;
}

function renderChips() {
  const s = state.data.summary;
  $('#summaryChips').innerHTML = `
    <div class="chip"><span class="dot buy"></span>매수 <b>${s.buy}</b></div>
    <div class="chip"><span class="dot watch"></span>관망 <b>${s.watch}</b></div>
    <div class="chip"><span class="dot sell"></span>주의 <b>${s.sell}</b></div>`;
}

function pickCard(s) {
  const cls = signalClass(s.signal);
  const chg = s.change_pct > 0 ? 'up' : s.change_pct < 0 ? 'down' : 'flat';
  const blocked = marketAllows(s.market) === false;
  const blockedFlag = blocked
    ? '<div class="pick-flag hold">신규 매수 보류 — ' + escapeHtml(s.market) + ' 지수 5일선 아래</div>'
    : '';
  const atr = s.atr_pct
    ? `<p class="pick-vol">14일 변동성(ATR) <b>${s.atr_pct}%</b> 기준 목표·손절 · +3% 도달 시 본전 손절</p>`
    : '';
  return `
  <article class="pick-card ${cls}" data-code="${s.code}" role="button" tabindex="0" aria-label="${escapeHtml(s.name)} 주문 계산 열기">
    <div class="pick-head">
      <div>
        <div class="pick-name">${escapeHtml(s.name)}</div>
        <div class="pick-meta">${s.code} · ${s.market}${s.sector ? ` · ${escapeHtml(s.sector)}` : ''}</div>
      </div>
      <span class="pill ${cls}">${s.signal_label}</span>
    </div>
    ${judgeBox(s)}
    ${flowTags(s)}
    ${hasObs(s) ? `<div class="pick-tags obs-tags">${obsBadges(s)}</div>` : ''}
    ${blockedFlag}
    <div class="pick-price">
      <div class="pp-main">
        ${hasAfter(s) ? '<span class="px-tag reg">정규</span>' : ''}
        <b>${fmt(s.close)}</b><span class="won">원</span>
        <span class="chg ${chg}">${fmtPct(s.change_pct)}</span>
        <div class="score-wrap">
          <div class="score-bar"><i style="width:${s.score}%; background:${s.signal === 'BUY' ? 'var(--green)' : s.signal === 'WATCH' ? 'var(--amber)' : 'var(--red)'}"></i></div>
          <span class="score-num"><b>${s.score}</b>점</span>
        </div>
      </div>
      ${afterLine(s)}
    </div>
    <div class="price-grid">
      <div><span>진입가</span><b>${fmt(s.entry)}</b></div>
      <div class="t"><span>목표 ${fmtPct(s.target_pct, 1)}</span><b>${fmt(s.target)}</b></div>
      <div class="s"><span>손절 ${fmtPct(s.stop_pct, 1)}</span><b>${fmt(s.stop)}</b></div>
    </div>
    ${atr}
    <p class="reason">${escapeHtml(s.reason)}</p>
    <button class="pick-cta" type="button">주문 계산 · mPOP 가이드</button>
  </article>`;
}

function renderPicks() {
  const picks = state.data.picks || [];
  const head = $('#pickHead');
  if (head) {
    const blockedCount = picks.filter((s) => marketAllows(s.market) === false).length;
    head.textContent = blockedCount
      ? `신규 매수 보류 ${blockedCount}종목 · 점수 참고용`
      : '매수 적합도 점수 순';
  }
  $('#pickList').innerHTML = picks.length
    ? picks.map(pickCard).join('')
    : '<div class="card placeholder">오늘은 매수 신호가 없어요. 관망 구간입니다.</div>';
  $$('#pickList [data-code]').forEach((el) => {
    el.addEventListener('click', (e) => {
      if (e.target.closest('button, a')) e.preventDefault();
      openSheet(el.dataset.code);
    });
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSheet(el.dataset.code); }
    });
  });
}

/* ------------------------------------------- 과매도 반등 관찰 (참고 전용)
 * engine/indicators.py 의 rebound_watch — 5일 -8% 이하 + RSI 30 미만.
 * 매수 신호(signal/score)와 별개 트랙이다: ATR 목표·손절을 붙이지 않고,
 * 카드를 눌러 종목 상세 시트만 연다.
 */
function reboundCard(s) {
  const chg = s.change_pct > 0 ? 'up' : s.change_pct < 0 ? 'down' : 'flat';
  const deep = s.deep_rebound
    ? '<span class="rebound-badge">깊은 과매도</span>'
    : '';
  return `
  <article class="rebound-card" data-code="${s.code}" role="button" tabindex="0" aria-label="${escapeHtml(s.name)} 상세 열기">
    <div class="rb-top">
      <div class="rb-id">
        <div class="rb-name">${escapeHtml(s.name)}</div>
        <div class="rb-meta">${s.code} · ${escapeHtml(s.market)}</div>
      </div>
      <div class="rb-price">
        ${hasAfter(s) ? '<span class="px-tag reg">정규</span>' : ''}
        <b>${fmt(s.close)}</b><span class="won">원</span>
        <span class="chg ${chg}">${fmtPct(s.change_pct)}</span>
        ${hasAfter(s) ? `<span class="rb-after"><span class="px-tag aft">애프터</span> ${fmt(s.after_price)}원 <em class="chg ${pnlClass(s.after_change_pct)}">${fmtPct(s.after_change_pct)}</em> ${afterChip(s)}</span>` : ''}
      </div>
    </div>
    <div class="rb-row">
      <span class="rb-chip ret">5일 <b>${fmtPct(s.ret5, 1)}</b></span>
      <span class="rb-chip rsi">RSI <b>${s.rsi14}</b></span>
      ${deep}
      ${obsBadges(s)}
    </div>
  </article>`;
}

/* -------------------------- 공시 주의 — 오늘의 픽에서 제외된 종목
 * engine/analyze.py 의 disclosure_watch. 최근 14일 악재 공시(유상증자·CB·BW·주식담보·
 * 불성실공시·투자경고 등)로 감점된 뒤 픽 후보에서 뺀 종목만 모은 별도 경고 목록이다.
 */
function riskCard(s) {
  const alerts = Array.isArray(s.disclosure_alerts) ? s.disclosure_alerts : [];
  const items = alerts.slice(0, 3).map((a) => `<li>
      <em>${fmtDay(a.date)}</em>
      <span>${escapeHtml(a.title)}</span>
      <i>${escapeHtml(a.label)}</i>
    </li>`).join('');
  return `
  <article class="risk-card" data-code="${s.code}" role="button" tabindex="0" aria-label="${escapeHtml(s.name)} 상세 열기">
    <div class="risk-top">
      <div>
        <div class="risk-name">${escapeHtml(s.name)}</div>
        <div class="risk-meta">${s.code} · ${escapeHtml(s.market)} · ${s.signal_label} · 기술 ${s.base_score ?? s.score}점 → 반영 <b>${s.score}점</b>${obsBadges(s, true)}</div>
        <div class="risk-verdict"><span class="verdict-badge ${verdictClass(s)}">${escapeHtml(verdictText(s))}</span>${s.plain_reason ? `<span class="risk-plain">${escapeHtml(s.plain_reason)}</span>` : ''}</div>
      </div>
      <span class="risk-pill">⚠️ 픽 제외</span>
    </div>
    <ul class="risk-alerts">${items || '<li>최근 14일 공시 내역을 불러오지 못했어요.</li>'}</ul>
    <div class="risk-note">악재 공시로 <b>-${s.disclosure_penalty ?? 15}점</b> 감점 · 오늘의 픽에서 제외</div>
  </article>`;
}

function renderDisclosureWatch() {
  const list = state.data?.disclosure_watch || [];
  const head = $('#newsRiskHead');
  const box = $('#newsRiskList');
  const count = $('#newsRiskCount');
  if (!head || !box) return;
  const show = list.length > 0;
  head.classList.toggle('hidden', !show);
  box.classList.toggle('hidden', !show);
  if (!show) { box.innerHTML = ''; return; }
  if (count) count.textContent = `${list.length}종목 · 점수 참고용`;
  box.innerHTML = list.map(riskCard).join('');
  $$('#newsRiskList [data-code]').forEach((el) => {
    el.addEventListener('click', () => openSheet(el.dataset.code));
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSheet(el.dataset.code); }
    });
  });
}

function renderRebound() {
  const list = state.data.rebound_watch || [];
  const hint = $('#reboundCount');
  if (hint) hint.textContent = list.length ? `${list.length}종목 · 5일 낙폭순` : '오늘 0종목';
  const box = $('#reboundList');
  if (!box) return;
  box.innerHTML = list.length
    ? list.map(reboundCard).join('')
    : '<div class="card empty">오늘 조건에 해당하는 급락 반등 관찰 종목이 없어요.</div>';
  $$('#reboundList [data-code]').forEach((el) => {
    el.addEventListener('click', () => openSheet(el.dataset.code));
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openSheet(el.dataset.code); }
    });
  });
}

function renderAllList() {
  const rows = state.data.stocks || [];
  $('#allCount').textContent = `${rows.length}종목 · 점수순`;
  $('#allList').innerHTML = rows.map((s) => {
    const cls = signalClass(s.signal);
    const chg = s.change_pct > 0 ? 'up' : s.change_pct < 0 ? 'down' : 'flat';
    const held = s.blocked_from === 'BUY' || (s.flags || []).includes('지수5일선하회');
    const sup = s.supply_info;
    const flow = sup && sup.bonus ? ` · 외인 ${sup.foreign_buy_days}/5·기관 ${sup.organ_buy_days}/5` : '';
    return `<div class="row" data-code="${s.code}" role="button" tabindex="0">
      <span class="dot ${cls}"></span>
      <div>
        <div class="row-name">${escapeHtml(s.name)}<small>${s.code}</small>${held ? '<span class="mini-flag">5일선↓ 보류</span>' : ''}${obsBadges(s, true)}${newsBadge(s, true)}</div>
        <div class="row-sub">RSI ${s.rsi14} · 거래량 ${s.vol_ratio}배 · 고점대비 ${fmtPct(s.drawdown_from_high20, 1)}${flow} · <b class="row-verdict ${verdictClass(s)}">${escapeHtml(verdictText(s))}</b></div>
      </div>
      <div class="row-score">${s.score}점</div>
      <div class="row-right">
        <div class="rr-line">${hasAfter(s) ? '<span class="px-tag reg">정규</span>' : ''}<b>${fmt(s.close)}</b><span class="chg ${chg}">${fmtPct(s.change_pct)}</span></div>
        ${hasAfter(s) ? `<div class="rr-line aft"><span class="px-tag aft">애프터</span><b>${fmt(s.after_price)}</b><span class="chg ${pnlClass(s.after_change_pct)}">${fmtPct(s.after_change_pct)}</span></div>` : ''}
      </div>
    </div>`;
  }).join('');
  $$('#allList [data-code]').forEach((el) => el.addEventListener('click', () => openSheet(el.dataset.code)));
}

/* 목표가 최소 평단가 원칙 (2026-12-11 지시)
 * 평단가보다 낮게 잡힌 목표·정리 기준가는 평단가로 올려서 쓰고 보여준다.
 * 기기에 저장된 값은 그대로 두고 표시·판정에만 적용하며, 수정 화면에는 올린 값이 채워진다. */
function floorToAvg(rawTarget, avgPrice) {
  const raw = Math.round(Number(rawTarget) || 0);
  const avg = Math.round(Number(avgPrice) || 0);
  if (raw > 0 && avg > raw) return { value: avg, raw, fromAvg: true };
  return { value: raw, raw, fromAvg: false };
}

/* 내가 정한 정리·손절 기준가 (localStorage 전용) */
function exitInfo(h, close) {
  const et = floorToAvg(h.exitTarget, h.avg_price);
  const es = Number(h.exitStop) || 0;
  if (!et.value && !es) return { badge: '', line: '' };
  let badge = '';
  if (et.value && close >= et.value) badge = '<span class="exit-badge target">🎯 정리 구간 도달</span>';
  else if (es && close <= es) badge = '<span class="exit-badge stop">⚠️ 손절선 이탈</span>';
  const parts = [];
  if (et.value) {
    const gap = (et.value / close - 1) * 100;
    parts.push(`<span class="${close >= et.value ? 'up' : ''}">내 정리 ${fmt(et.value)}원 <em>${close >= et.value ? '도달' : `까지 ${fmtPct(gap, 1)}`}</em>${et.fromAvg ? ' <em class="avg-mark">평단 기준</em>' : ''}</span>`);
  }
  if (es) {
    const gap = (es / close - 1) * 100;
    parts.push(`<span class="${close <= es ? 'down' : ''}">내 손절 ${fmt(es)}원 <em>${close <= es ? '이탈' : `까지 ${fmtPct(gap, 1)}`}</em></span>`);
  }
  return { badge, line: `<div class="exit-line">${parts.join('<i>·</i>')}</div>` };
}

/* +3% 본전 손절 구간 — 장중 감시(check.sh HOLD_BREAKEVEN)와 같은 기준 */
const BE_TRIGGER_PCT = 3;
function breakevenInfo(h, close, stock) {
  const avg = Number(h.avg_price) || 0;
  if (!avg || !close) return { badge: '', line: '' };
  const pct = (close / avg - 1) * 100;
  const trigger = avg * (1 + BE_TRIGGER_PCT / 100);
  if (close >= trigger) {
    const stopAbove = stock && stock.stop && stock.stop > avg;
    return {
      badge: '<span class="be-badge">🛡️ +3% 본전손절 구간</span>',
      line: stopAbove
        ? `<div class="be-line">평단 대비 ${fmtPct(pct, 1)} — 앱 ATR 손절선(${fmt(stock.stop)}원)이 이미 평단 위라 본전 손절은 충족된 상태예요.</div>`
        : `<div class="be-line">평단 대비 ${fmtPct(pct, 1)} — 손절선을 평단(${fmt(avg)}원)으로 올려 본전 이하 손실을 막는 구간이에요.</div>`,
    };
  }
  const toGo = (trigger / close - 1) * 100;
  return {
    badge: '',
    line: `<div class="be-line muted">🛡️ 본전손절 구간(평단 +3%)까지 ${fmtPct(toGo, 1)} · 평단 ${fmt(avg)}원</div>`,
  };
}

function holdingView(h) {
  const stock = state.stockMap.get(h.code);
  const close = stock?.close ?? h.avg_price;
  const afterPx = stock && hasAfter(stock) ? Number(stock.after_price) : null;
  const value = close * h.qty;
  const cost = h.avg_price * h.qty;
  const pnl = value - cost;
  const pnlPct = cost ? (pnl / cost) * 100 : 0;
  const cls = signalClass(stock?.signal);
  const tgt = floorToAvg(stock?.target, h.avg_price);
  let range = '';
  if (tgt.value && stock?.stop) {
    const pct = Math.min(100, Math.max(0, ((close - stock.stop) / (tgt.value - stock.stop)) * 100));
    range = `
      <div class="range">
        <div class="range-bar"><span class="range-dot" style="left:${pct}%"></span></div>
        <div class="range-labels">
          <span class="stop">손절 ${fmt(stock.stop)}</span>
          <span>현재 ${fmt(close)}</span>
          <span class="target">목표 ${fmt(tgt.value)}${tgt.fromAvg ? ' <em class="avg-mark">평단</em>' : ''}</span>
        </div>
      </div>`;
  }
  const targetDist = tgt.value ? ((tgt.value / close - 1) * 100) : null;
  const stopDist = stock?.stop ? ((stock.stop / close - 1) * 100) : null;
  const exit = exitInfo(h, close);
  const be = breakevenInfo(h, close, stock);

  return `
  <article class="hold-card" data-code="${h.code}">
    <div class="hold-top">
      <div>
        <div class="hold-name">${escapeHtml(h.name)}</div>
        <div class="hold-meta">${h.qty}주 · 평균 ${fmt(h.avg_price)}원 · ${afterPx !== null ? '정규' : '현재'} ${fmt(close)}원</div>
      </div>
      <div class="hold-tags">
        ${hasObs(stock) ? obsBadges(stock) : ''}
        ${be.badge}
        ${exit.badge}
        <span class="pill ${cls}">${stock?.signal_label || '분석 전'}</span>
      </div>
    </div>
    <div class="hold-nums">
      <b>${fmt(value)}원</b>
      <span class="pnl ${pnlClass(pnl)}">${pnl >= 0 ? '+' : ''}${fmt(pnl)}원 (${fmtPct(pnlPct, 1)})</span>
    </div>
    ${afterPx !== null ? `<div class="hold-after">
      <span class="px-tag aft">애프터</span><b>${fmt(afterPx)}</b><span class="won">원</span>
      <span class="chg ${pnlClass(stock.after_change_pct)}">${fmtPct(stock.after_change_pct)}</span>
      ${afterChip(stock)}
      <em>애프터 기준 평가 ${fmt(afterPx * h.qty)}원 (${(afterPx - h.avg_price) * h.qty >= 0 ? '+' : ''}${fmt((afterPx - h.avg_price) * h.qty)}원)</em>
    </div>` : ''}
    ${averagingWarnHTML(h.avg_price, stock)}
    ${exit.line}
    ${be.line}
    ${range}
    ${targetDist !== null ? `<div class="hold-meta" style="margin-top:8px">목표까지 ${fmtPct(targetDist, 1)} · 손절까지 ${fmtPct(stopDist, 1)}</div>` : ''}
    ${tgt.fromAvg ? `<p class="hold-note avg">목표가는 평단가(${fmt(h.avg_price)}원) 아래로 내려가지 않게 맞췄어요 · ATR 목표 ${fmt(tgt.raw)}원</p>` : ''}
    ${stock?.stop && h.avg_price > stock.stop ? '<p class="hold-note">평균단가가 손절선보다 높아요. 표시된 손절가는 지금 새로 진입할 때 기준입니다.</p>' : ''}
    <div class="hold-actions">
      <button type="button" data-act="edit" data-code="${h.code}">수정</button>
      <button type="button" data-act="delete" data-code="${h.code}">삭제</button>
    </div>
  </article>`;
}

function renderHoldings() {
  const afterOf = (h) => {
    const stock = state.stockMap.get(h.code);
    return stock && hasAfter(stock) ? Number(stock.after_price) : null;
  };
  const totalValue = state.holdings.reduce((acc, h) => acc + (state.stockMap.get(h.code)?.close ?? h.avg_price) * h.qty, 0);
  const totalCost = state.holdings.reduce((acc, h) => acc + h.avg_price * h.qty, 0);
  const pnl = totalValue - totalCost;
  const pnlPct = totalCost ? (pnl / totalCost) * 100 : 0;
  const winners = state.holdings.filter((h) => (state.stockMap.get(h.code)?.close ?? h.avg_price) > h.avg_price).length;
  // 애프터마켓 시세가 있는 종목이 하나라도 있으면 애프터 기준 평가금액을 참고로 같이 보여준다.
  const afterValue = state.holdings.reduce((acc, h) => {
    const a = afterOf(h);
    return acc + (a !== null ? a : (state.stockMap.get(h.code)?.close ?? h.avg_price)) * h.qty;
  }, 0);
  const anyAfter = state.holdings.some((h) => afterOf(h) !== null);
  const afterPnl = afterValue - totalCost;
  const afterDiff = afterValue - totalValue;

  $('#holdSummary').innerHTML = `
    <div class="total-label">내 계좌 평가금액 · 정규장 종가 기준</div>
    <div class="total-value">${fmt(totalValue)}원</div>
    <div class="total-pnl ${pnlClass(pnl)}">${pnl >= 0 ? '+' : ''}${fmt(pnl)}원 (${fmtPct(pnlPct, 1)})</div>
    ${anyAfter ? `<div class="total-after"><span class="px-tag aft">애프터</span> 애프터마켓 기준 <b>${fmt(afterValue)}원</b>
      <span class="chg ${pnlClass(afterDiff)}">${afterDiff >= 0 ? '+' : ''}${fmt(afterDiff)}원</span>
      <em>수익 ${afterPnl >= 0 ? '+' : ''}${fmt(afterPnl)}원</em></div>` : ''}
    <div class="total-grid">
      <div><span>매입금액</span><b>${fmt(totalCost)}원</b></div>
      <div><span>보유 종목</span><b>${state.holdings.length}개</b></div>
      <div><span>수익 종목</span><b>${winners}개</b></div>
    </div>`;

  const list = $('#holdingList');
  if (!state.holdings.length) {
    list.innerHTML = `<div class="card empty"><b>아직 담긴 종목이 없어요.</b><br>위의 <b>+ 종목 추가</b>로 관심·보유 종목을 넣거나,<br>오늘의 픽 카드에서 <b>내 종목에 담기</b>를 눌러보세요.</div>`;
    return;
  }
  list.innerHTML = state.holdings.map(holdingView).join('');
  $$('#holdingList [data-act]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.dataset.act === 'edit') startEdit(btn.dataset.code);
      else removeHolding(btn.dataset.code);
    });
  });
}

function renderRecords() {
  const records = state.records.slice().reverse().slice(0, 6);
  const box = $('#recordCard');
  if (!records.length) {
    box.innerHTML = '<p class="body-text">추천 기록이 아직 없어요. 앱을 열 때마다 그날의 픽이 자동으로 저장됩니다.</p>';
    return;
  }
  box.innerHTML = records.map((r) => {
    const items = r.picks.map((p) => {
      const cur = state.stockMap.get(p.code);
      const ret = cur && cur.close && p.close ? ((cur.close / p.close - 1) * 100) : null;
      const cls = ret === null ? 'flat' : ret > 0 ? 'up' : ret < 0 ? 'down' : 'flat';
      return `<span>${escapeHtml(p.name)} <em class="chg ${cls}">${ret === null ? '-' : fmtPct(ret, 1)}</em></span>`;
    }).join('<i>·</i>');
    return `<div class="record-row">
      <div class="record-date">${r.date.slice(5)}</div>
      <div class="record-body">
        <b>${r.picks.length}종목 추천</b>
        <div class="picks">${items}</div>
      </div>
    </div>`;
  }).join('') + '<p class="footnote">괄호 안은 추천 당시 종가 대비 현재가 수익률이에요.</p>';
}

function renderBacktest() {
  const bt = state.backtest;
  const card = $('#backtestCard');
  if (!bt || !bt.summary) { card.classList.add('hidden'); return; }
  const s = bt.summary;
  const be = s.breakevens ?? 0;
  const beRate = s.breakeven_rate ?? (s.trades ? (be / s.trades) * 100 : 0);
  const avgStop = Math.abs(Number(s.avg_stop_pct) || 0);
  const avgTarget = Number(s.avg_target_pct) || 0;
  card.classList.remove('hidden');
  card.innerHTML = `
    <div class="section-head" style="margin:0 0 6px"><h2 style="font-size:14px">신호 과거 검증</h2><span class="hint">${bt.period}</span></div>
    ${bt.rule ? `<p class="bt-rule">${escapeHtml(bt.rule)}</p>` : ''}
    <div class="bt-line"><span>검증한 매수 신호</span><b>${fmt(s.trades)}건</b></div>
    <div class="bt-line"><span>목표 도달</span><b class="up">${s.win_rate.toFixed(1)}%</b></div>
    <div class="bt-line"><span>손절</span><b class="down">${s.loss_rate.toFixed(1)}%</b></div>
    <div class="bt-line"><span>본전 손절 (+3% 뒤 되밀림)</span><b>${beRate.toFixed(1)}%</b></div>
    <div class="bt-line"><span>10일 내 평균 수익률</span><b class="${s.avg_return >= 0 ? 'up' : 'down'}">${fmtPct(s.avg_return, 2)}</b></div>
    <div class="bt-line"><span>평균 손절 폭 / 목표 폭</span><b>${avgStop.toFixed(1)}% / ${avgTarget.toFixed(1)}%</b></div>
    ${typeof s.pf === 'number' ? `<div class="bt-line"><span>이익/손실 비율(PF)</span><b>${s.pf.toFixed(2)}</b></div>` : ''}
    ${s.blocked_by_index ? `<div class="bt-line"><span>5일선 아래로 건너뛴 신호</span><b>${fmt(s.blocked_by_index)}건</b></div>` : ''}
    <p class="footnote">${escapeHtml(bt.note || '')}</p>`;
}

function renderDataNotes() {
  const p = state.data.params || {};
  const notes = [
    `신호는 ${fmtDateLabel(state.data.market_date)} 종가 기준 일봉으로 계산했습니다. 장중 시세는 피클이 서버(signals.json)에 주기적으로 반영하고, 새로고침은 그 최신 파일을 다시 불러옵니다(이 화면이 직접 시세를 조회하지는 않아요).`,
    '정규장 금액(정규)과 애프터마켓 금액(애프터)을 따로 표시합니다. 장 마감 뒤 일봉 종가가 시간외·애프터마켓 체결가로 덮이지 않도록 정규장 종가는 15:40 기준으로 고정하고, 애프터마켓(넥스트레이드, 15:40~20:00) 금액만 따로 갱신해요.',
    `손절·목표는 종목별 14일 변동성(ATR)으로 정합니다. 손절 = 1.5×ATR14(3.5~7.0%), 목표 = 손절의 2배(7~14%), 수익 +3%에 닿으면 손절선을 본전(진입가)으로 옮깁니다.`,
    `코스피·코스닥 지수가 각각 5일선 아래면 그 시장 종목은 매수 조건을 채워도 🟡 관망으로 내려 “신규 매수 보류”로 표시합니다.`,
    '거시 방어(쉬운 시장 환경) — VIX(시장 불안 지수)·달러인덱스(달러 강도)·미 10년물(미국 금리)을 Yahoo Finance 공개 시세로 읽어 경고(탈출) 0~4단계와 회복 0~3단계, 한 줄 해석과 결론 배너를 보여줍니다. 코스피·코스닥 5일선 하회, VIX 22↑(30↑ 추가), 달러인덱스 106↑, 미 10년물 5.0%↑를 경고로, 코스피·코스닥 5일선 위와 VIX 18 미만을 회복 조건으로 셉니다.',
    '3초 판단 — 종목 카드·상세 맨 위에 verdict_badge(절대 진입 금지 / 기다리기 (관망) / 분할 매수 검토)와 쉬운 2문장 해석, 현재가·손절가·목표가·권장 비중 4칸, 손익비(1원 잃을 자리에서 몇 원 벌 수 있는지)를 보여줍니다. 권장 비중은 하루 변동 폭(ATR)만큼을 전체 돈의 1% 손실로 잡는 1% 리스크 룰이며 한 종목 최대 15%로 제한합니다.',
    '4가지 눈(추세·타이밍·수급·거래량·리스크·공시) 스코어카드와 함정 체크 3줄(가짜 돌파·윗꼬리, 하락 재이탈, 과열·손익비)은 기존 총점 산식은 그대로 두고 같은 재료를 초보자용으로 나눠 보여주는 참고 지표입니다. 내 종목에서 평균단가 아래(손실 중)이면서 경고·약세 상태인 종목에는 물타기 금지 안내를 띄웁니다.',
    '찬성 vs 반대 한 줄 토론은 기존 실측 지표(이동평균·RSI·눌림·거래량·외인·기관 수급·공시·손익비·지수 5일선·관찰 배지)만으로 오를 이유와 조심할 이유를 1~2줄씩 정리한 참고 카드예요. 결론은 3초 판단과 같은 규칙으로 만들어 모순되지 않게 하고, 절대 진입 금지 종목은 결론·성향별 안내 모두 신규 진입 보류로 표시해요.',
    '성향별 진입 3줄 — 공격형(돌파·추세 확인 시 대응) · 중립형(눌림목·분할 진입) · 보수형(지지·고가 안착 확인 후 소액). 절대 진입 금지·거래정지·강한 악재 공시 종목은 세 성향 모두 신규 진입 보류 안내로 통일해요.',
    '허용 손실 기준 매수 주수 계산기 — 1회 허용 손실액 = 시드 × 허용 손실%, 권장 수량 = 허용 손실액 ÷ 1주당 손실폭(진입가 − 손절가)이고, 한 종목 권장 비중 15% 상한 수량을 나란히 보여줘요. 15%를 넘으면 경고를 띄우고, 절대 진입 금지·0주 종목은 수량 대신 사유를 안내해요. 입력한 시드·손실%는 이 폰(localStorage)에만 저장되고 서버·깃으로 보내지 않아요.',
    '큰 추세 보기(일·주·월봉) — 이미 받아 둔 일봉 히스토리를 추가 조회 없이 주(월요일 시작)·월(달력 월) 단위로 합쳐 보여줘요(시가=첫 거래일, 고가=최고, 저가=최저, 종가=마지막 거래일, 거래량=합계). 점수·신호등에는 반영하지 않아요.',
    '외국인 보유율 20일 추이 — 네이버 금융 투자자별 매매동향의 외국인 보유율(지분율)을 20거래일 전과 비교해 보여줘요. 조회에 실패하거나 값이 없으면 화면에서 생략하고 추정치를 만들지 않아요. 점수·신호등에는 반영하지 않아요.',
    `최근 14일 공시에서 유상증자·전환사채(CB)·BW·주식담보·불성실공시·투자경고·중대재해·사망·공사중지·영업정지 같은 악재가 잡히면 -15점을 깎고 오늘의 픽에서 빼요. 합병·분할·투자주의 등은 -5점 경고만 붙입니다. 공시는 네이버 금융 공시 목록(KOSCOM 경유 DART/KIND)을 쓰고, 조회에 실패하면 감점 없이 넘어갑니다.`,
    `최근 5거래일 외국인·기관 순매수 일수를 보고, 3일 이상 동반 순매수면 +8점, 2일이면 +6점, 한쪽만 4일 이상이면 +5점을 더합니다(100점 상한). 출처는 네이버 금융 투자자별 매매동향이에요.`,
    `내 종목의 🛡️ +3% 본전손절 배지는 정규장 종가를 평단가와 비교해 표시합니다. 장중 실시간 +3% 도달 알림은 장중 감시가 따로 보냅니다.`,
    '관찰 배지(VCP·RS · 테마초입)는 백테스트에서 검증한 별도 조건을 매일 같은 식으로 계산해 붙이는 표시로, 실시간 검증용이며 점수·신호등·추천픽에는 반영하지 않습니다. VCP·RS = 변동성 수축(VCP: 최근 10일 변동폭이 직전 50일 평균의 0.8배 이하 또는 볼린저밴드 폭 60일 중앙값의 0.8배 이하+상단 돌파)와 20·60일 지수 대비 강세(RS), 테마초입 = 당일 +3~10% 양봉 + 거래량 2배 이상 + 5일 +40% 미만.',
    `수수료는 삼성증권 평생혜택 비대면 ${(p.fee_presets?.benefit?.rate * 100 || 0.00364).toFixed(5)}%, 일반 온라인 ${(p.fee_presets?.standard?.rate * 100 || 0.015).toFixed(3)}% 중 선택해 계산합니다.`,
    '매도 세금은 코스피·코스닥 모두 0.20%(증권거래세 0.05% + 농특세 0.15%, 2026년 기준)로 계산했어요.',
    `주문가는 KRX 호가단위로 맞췄습니다. ${p.tick_table || ''}`,
    '내 종목의 정리·손절 기준가는 직접 정한 개인 기준으로, 이 폰에만 저장되고 서버·계좌로 전송되지 않아요.',
    '일봉 데이터 출처: 네이버 금융 공개 시세. 투자 자문이 아니라 참고 도구이며, 최종 판단과 주문은 본인이 mPOP에서 직접 합니다.',
  ];
  $('#dataNotes').innerHTML = notes.map((n) => `<li>${escapeHtml(n)}</li>`).join('');
}

function renderDatalist() {
  const options = [];
  for (const s of state.stockMap.values()) {
    options.push(`<option value="${escapeHtml(s.name)}">${s.code} · ${s.market}</option>`);
  }
  $('#stockOptions').innerHTML = options.join('');
}

const ADAPTER_SNIPPET = `// brokerAdapter 규격 v1 — 이 6개만 구현하면 주문 경로를 교체할 수 있어요.
const brokerAdapter = {
  id: 'manual-mpop',            // 'samsung-pop' | 'pickle-alert' | 'paper'
  name: '수동 주문 (mPOP)',

  // 현재가 조회 (장중 갱신·신호 재계산용)
  async getQuote(code) { /* → { code, price, ts } */ },

  // 잔고·예수금
  async getBalance() { /* → { cash, holdings: [{ code, qty, avgPrice }] } */ },

  // 지정가 매수/매도
  async placeOrder({ code, side, qty, price, type = 'limit' }) {
    // → { ok, orderId, filledQty, filledPrice }
  },

  // mPOP '자동감시주문(스탑로스)' 등록
  async placeBracket({ code, qty, targetPrice, stopPrice }) {
    // → { ok, bracketId }
  },

  async cancelOrder(orderId) { /* → { ok } */ },
  async getOrderStatus(orderId) { /* → { state, filledQty } */ },
};`;

function renderAdapterCode() {
  $('#adapterCode').textContent = ADAPTER_SNIPPET;
}

/* ------------------------------------------------------------ 주문 계산 */
function feeRateFor(mode) {
  const presets = state.data?.params?.fee_presets;
  if (presets?.[mode]?.rate != null) return presets[mode].rate;
  return mode === 'standard' ? 0.00015 : 0.0000364;
}
function taxRateFor(market) {
  const t = state.data?.params?.tax_rate;
  return t?.[market] ?? 0.002;
}

function computePlan(stock, budget, feeMode) {
  const feeRate = feeRateFor(feeMode);
  const taxRate = taxRateFor(stock.market);
  const entry = stock.entry;
  const qty = Math.floor(budget / entry);
  const buyAmount = entry * qty;
  const buyFee = Math.round(buyAmount * feeRate);
  const sellAmount = stock.target * qty;
  const sellFee = Math.round(sellAmount * feeRate);
  const sellTax = Math.round(sellAmount * taxRate);
  const netProfit = sellAmount - buyAmount - buyFee - sellFee - sellTax;
  const grossProfit = sellAmount - buyAmount;
  const stopAmount = stock.stop * qty;
  const stopFee = Math.round(stopAmount * feeRate);
  const stopTax = Math.round(stopAmount * taxRate);
  const maxLoss = buyAmount - stopAmount + buyFee + stopFee + stopTax;
  return {
    qty, buyAmount, buyFee, sellAmount, sellFee, sellTax, grossProfit, netProfit,
    netPct: buyAmount ? (netProfit / buyAmount) * 100 : 0,
    maxLoss, maxLossPct: buyAmount ? (maxLoss / buyAmount) * 100 : 0,
    costTotal: buyFee + sellFee + sellTax,
    remain: budget - buyAmount - buyFee,
    feeRate, taxRate,
  };
}

function planCellsHTML(stock, plan) {
  if (plan.qty === 0) {
    return `<div class="calc-cell wide" style="grid-column:1/-1"><span>예산 부족</span><b style="font-size:13px;color:var(--amber)">1주(${fmt(stock.entry)}원)보다 예산이 적어요</b>
      <small>예산을 ${fmt(stock.entry)}원 이상으로 올려보세요.</small></div>`;
  }
  return `
    <div class="calc-cell"><span>매수 수량</span><b>${plan.qty}주</b><small>${fmt(stock.entry)}원 지정가</small></div>
    <div class="calc-cell"><span>매수 금액</span><b>${fmt(plan.buyAmount)}원</b><small>수수료 ${fmt(plan.buyFee)}원</small></div>
    <div class="calc-cell profit"><span>목표 도달 순수익</span><b>+${fmt(plan.netProfit)}원</b><small>세전 +${fmt(plan.grossProfit)} / ${fmtPct(plan.netPct)}</small></div>
    <div class="calc-cell loss"><span>손절 시 최대 손실</span><b>-${fmt(plan.maxLoss)}원</b><small>-${Math.abs(plan.maxLossPct).toFixed(2)}% · 수수료·세금 포함</small></div>
    <div class="calc-cell wide"><span>왕복 비용 (수수료 + 세금)</span><b>${fmt(plan.costTotal)}원</b>
      <small>수수료율 ${(plan.feeRate * 100).toFixed(5)}% · 매도세 ${(plan.taxRate * 100).toFixed(2)}% · 남은 예산 ${fmt(plan.remain)}원</small></div>`;
}

/* ---------------------------------------- 수급 · 공시 상세 (시트) */
/* 외인 보유율 20일 추이 — foreign_ratio {points:[[date, pct]], latest_pct, oldest_pct, change_pp}
 * 값이 없으면(조회 실패·데이터 없음) 아무것도 그리지 않고 생략한다. */
function foreignRatioHTML(stock) {
  const fr = stock?.foreign_ratio;
  const pts = Array.isArray(fr?.points)
    ? fr.points.filter((p) => Array.isArray(p) && p.length === 2 && Number.isFinite(Number(p[1])))
    : [];
  if (!fr || pts.length < 2) return '';
  const latest = Number(fr.latest_pct ?? pts[pts.length - 1][1]);
  const oldest = Number(fr.oldest_pct ?? pts[0][1]);
  const change = Number.isFinite(Number(fr.change_pp)) ? Number(fr.change_pp) : Math.round((latest - oldest) * 100) / 100;
  const cls = change > 0 ? 'up' : change < 0 ? 'down' : 'flat';
  const sign = change > 0 ? '+' : '';
  const vals = pts.map((p) => Number(p[1]));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const W = 320;
  const H = 40;
  const P = 4;
  const n = vals.length;
  const x = (i) => P + (i / (n - 1)) * (W - P * 2);
  const y = (v) => H - P - ((v - min) / span) * (H - P * 2);
  const line = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const area = `${x(0).toFixed(1)},${(H - P).toFixed(1)} ${line} ${x(n - 1).toFixed(1)},${(H - P).toFixed(1)}`;
  const trendWord = change > 0
    ? '늘었어요 — 외국인이 조금씩 더 담고 있어요.'
    : change < 0
      ? '줄었어요 — 외국인 보유 비중이 조금씩 빠지고 있어요.'
      : '그대로예요 — 최근 기간 동안 변화가 없어요.';
  return `
    <div class="fr-block ${cls}">
      <div class="fr-top">
        <span>외국인 보유율 ${n}일 추이</span>
        <b>${latest.toFixed(2)}%</b>
      </div>
      <svg class="fr-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="외국인 보유율 ${n}거래일 추이">
        <polygon class="area" points="${area}"></polygon>
        <polyline class="line" points="${line}"></polyline>
      </svg>
      <div class="fr-scale"><span>${escapeHtml(String(pts[0][0]).slice(5))} ${oldest.toFixed(2)}%</span><span>${escapeHtml(String(pts[n - 1][0]).slice(5))} ${latest.toFixed(2)}%</span></div>
      <p class="fr-line">${n}거래일 전 ${oldest.toFixed(2)}% → 지금 ${latest.toFixed(2)}% <b class="chg ${cls}">${sign}${change.toFixed(2)}%p</b></p>
      <p class="fr-note">외국인이 가진 주식 비율이 ${Math.abs(change).toFixed(2)}%p ${escapeHtml(trendWord)}</p>
    </div>`;
}

function flowSection(stock) {
  const sup = stock.supply_info;
  const alerts = Array.isArray(stock.disclosure_alerts) ? stock.disclosure_alerts : [];
  const adj = stock.score_adjust || {};
  const base = stock.base_score ?? stock.score;
  const checked = stock.disclosure_checked !== false;

  const flowCells = sup ? `
    <div class="flow-grid">
      <div class="flow-cell"><span>외국인</span><b class="${sup.foreign_buy_days >= 3 ? 'up' : ''}">${sup.foreign_buy_days}/5일</b><small>${fmtSigned(sup.foreign_latest)}주</small></div>
      <div class="flow-cell"><span>기관</span><b class="${sup.organ_buy_days >= 3 ? 'up' : ''}">${sup.organ_buy_days}/5일</b><small>${fmtSigned(sup.organ_latest)}주</small></div>
      <div class="flow-cell"><span>동반 순매수</span><b>${sup.both_buy_days}일</b><small>${sup.bonus ? `점수 +${sup.bonus}` : '가산 없음'}</small></div>
    </div>
    <p class="warn-line">${escapeHtml(sup.label || '최근 5거래일 수급')} · 네이버 투자자별 매매동향 ${sup.days || 5}거래일, ${fmtDay(sup.latest_date)} 기준</p>`
    : '<p class="warn-line">외국인·기관 수급을 불러오지 못했어요 — 이번 계산에는 가산하지 않았습니다.</p>';

  const news = alerts.length
    ? `<ul class="sheet-news">${alerts.map((a) => `<li class="${a.level === 'strong' ? 'strong' : 'soft'}">
        <em>${fmtDay(a.date)}</em><span>${escapeHtml(a.title)}</span><i>${escapeHtml(a.label)}</i></li>`).join('')}</ul>`
    : `<p class="warn-line">${checked ? '최근 14일 악재 공시 없음' : '공시를 불러오지 못했어요 — 이번 계산에는 공시 필터를 적용하지 못했습니다.'}</p>`;

  const total = Number(adj.total) || 0;
  return `
    <div class="sheet-section">
      <h3>수급 · 공시</h3>
      ${flowCells}
      ${foreignRatioHTML(stock)}
      ${news}
      <p class="warn-line">종합 ${stock.score}점 = 기술 ${base}점${adj.supply ? ` + 수급 ${adj.supply}` : ''}${adj.disclosure ? ` − 공시 ${Math.abs(adj.disclosure)}` : ''}${total === 0 ? ' (가산·감점 없음)' : ''}</p>
    </div>`;
}

/* ----------------------------------------------------------------- 시트 */
function openSheet(code) {
  const stock = state.stockMap.get(code);
  if (!stock) return;
  const isAnalyzed = stock.analyzed;
  const cls = signalClass(stock.signal);
  const chg = (stock.change_pct ?? 0) > 0 ? 'up' : (stock.change_pct ?? 0) < 0 ? 'down' : 'flat';
  state.sheetCode = code;

  const budget = Math.max(10000, Math.round(state.prefs.budgetByCode[code] || state.prefs.budget || 1000000));
  const body = $('#sheetBody');

  if (!isAnalyzed) {
    body.innerHTML = `
      <div class="sheet-head">
        <div>
          <h2 id="sheetTitle">${escapeHtml(stock.name)}</h2>
          <div class="meta">${stock.code} · ${stock.market}</div>
        </div>
        <button class="sheet-close" type="button" aria-label="닫기">✕</button>
      </div>
      <div class="sheet-price"><b>${fmt(stock.close)}</b><span class="won">원</span><span class="chg ${chg}">${fmtPct(stock.change_pct || 0)}</span></div>
      <p class="sheet-reason">이 종목은 아직 신호 분석 대상이 아니에요. 현재가는 네이버 시세 기준이고, 다음 분석 때 자동으로 포함할 수 있어요.</p>
      <div class="sheet-actions">
        <button class="primary-btn" type="button" data-act="add-holding">내 종목에 담기</button>
        <button class="ghost-btn" type="button" data-act="close">닫기</button>
      </div>`;
    bindSheetBase(stock);
    showSheet();
    return;
  }

  const plan = computePlan(stock, budget, state.prefs.feeMode);
  // 보유 중인 종목은 ATR 목표보다 평단가가 높으면 평단가 기준으로 안내한다 (목표가 최소 평단가 원칙)
  const held = state.holdings.find((x) => x.code === stock.code);
  const heldTgt = floorToAvg(stock.target, held?.avg_price);
  const heldNote = (held && heldTgt.fromAvg)
    ? `<p class="sheet-after-note">보유 중 · 평단 ${fmt(held.avg_price)}원 — ATR 목표(${fmt(heldTgt.raw)}원)보다 평단가가 높아 <b>내 종목 목표는 평단가 기준 ${fmt(heldTgt.value)}원</b>으로 표시해요. 아래 주문 기준은 지금 새로 진입할 때의 ATR 계산이에요.</p>`
    : '';
  body.innerHTML = `
    <div class="sheet-head">
      <div>
        <h2 id="sheetTitle">${escapeHtml(stock.name)}</h2>
        <div class="meta">${stock.code} · ${stock.market}${stock.sector ? ` · ${escapeHtml(stock.sector)}` : ''} · 점수 ${stock.score}</div>
      </div>
      <button class="sheet-close" type="button" aria-label="닫기">✕</button>
    </div>

    ${judgeBox(stock)}
    ${held ? averagingWarnHTML(held.avg_price, stock) : ''}

    <div class="sheet-price">
      <div class="sp-line">
        ${hasAfter(stock) ? '<span class="px-tag reg">정규</span>' : ''}
        <b>${fmt(stock.close)}</b><span class="won">원</span>
        <span class="chg ${chg}">${fmtPct(stock.change_pct)}</span>
        <span class="pill ${cls}" style="margin-left:auto">${stock.signal_label}</span>
      </div>
      ${hasAfter(stock) ? `<div class="sp-line aft">
        <span class="px-tag aft">애프터</span><b>${fmt(stock.after_price)}</b><span class="won">원</span>
        <span class="chg ${pnlClass(stock.after_change_pct)}">${fmtPct(stock.after_change_pct)}</span>
        ${afterChip(stock)}
      </div>` : ''}
    </div>
    ${hasAfter(stock) ? '<p class="sheet-after-note">정규장 종가는 그대로 두고, 애프터마켓(넥스트레이드) 금액을 따로 표시해요. 주문 계산·목표·손절은 정규장 종가 기준입니다.</p>' : ''}
    <p class="sheet-reason">${escapeHtml(stock.reason)}</p>

    <div class="metric-chips">
      <span class="metric">20일선 <b>${fmt(stock.ma20)}</b></span>
      <span class="metric">60일선 <b>${fmt(stock.ma60)}</b></span>
      <span class="metric">RSI <b>${stock.rsi14}</b></span>
      <span class="metric">거래량 <b>${stock.vol_ratio}배</b></span>
      <span class="metric">고점대비 <b>${fmtPct(stock.drawdown_from_high20, 1)}</b></span>
      ${stock.atr_pct ? `<span class="metric">ATR14 <b>${stock.atr_pct}%</b></span>` : ''}
    </div>

    ${debateSection(stock)}

    ${scorecardSection(stock)}
    ${trapSection(stock)}
    ${stylePlansSection(stock)}

    ${flowSection(stock)}
    ${obsSection(stock)}
    ${trendSection(stock)}
    ${heldNote}

    <div class="sheet-section">
      <h3>3단 콤보 주문 기준</h3>
      <div class="combo-grid">
        <div><span>목표</span><b class="up">${fmtPct(stock.target_pct, 1)}</b><small>${fmt(stock.target)}원</small></div>
        <div><span>손절</span><b class="down">${fmtPct(stock.stop_pct, 1)}</b><small>${fmt(stock.stop)}원 · 자동 방어선</small></div>
        <div><span>본전 손절</span><b>+${stock.breakeven_trigger_pct ?? 3}%</b><small>도달 시 진입가로</small></div>
      </div>
      <p class="warn-line">
        손절 폭은 이 종목 14일 변동성(ATR ${stock.atr_pct ?? '-'}%)의 1.5배를 3.5~7.0% 범위로 자른 값이고, 목표는 손절의 2배예요.
        ${marketAllows(stock.market) ? '' : `<b>지금은 ${escapeHtml(stock.market)} 지수가 5일선 아래라 신규 매수 보류 상태예요.</b>`}
      </p>
    </div>

    ${lossCalcSection(stock)}

    <div class="sheet-section">
      <h3>주문 계산 (투자 예산 기준)</h3>
      <div class="budget-row">
        <input class="budget-input" id="budgetInput" type="text" inputmode="numeric" value="${fmt(budget)}" aria-label="투자 예산">
        <span class="budget-unit">원</span>
      </div>
      <div class="quick-chips" id="quickChips">
        ${[500000, 1000000, 2000000, 5000000].map((v) => `<button type="button" data-budget="${v}" class="${v === budget ? 'active' : ''}">${v / 10000}만</button>`).join('')}
      </div>
      <div class="segmented" id="feeToggle">
        <button type="button" data-fee="benefit" class="${state.prefs.feeMode === 'benefit' ? 'active' : ''}">평생혜택 비대면<br>${(feeRateFor('benefit') * 100).toFixed(5)}%</button>
        <button type="button" data-fee="standard" class="${state.prefs.feeMode === 'standard' ? 'active' : ''}">일반 온라인<br>${(feeRateFor('standard') * 100).toFixed(3)}%</button>
      </div>
      <div class="calc-grid" id="calcGrid">${planCellsHTML(stock, plan)}</div>
      <div class="copy-row">
        <button class="copy-btn" type="button" data-copy="target">목표가 복사 <span class="amount">${fmt(stock.target)}</span></button>
        <button class="copy-btn" type="button" data-copy="stop">손절가 복사 <span class="amount">${fmt(stock.stop)}</span></button>
      </div>
    </div>

    <div class="sheet-section">
      <h3>삼성증권 mPOP 주문 가이드</h3>
      <ol class="steps">
        <li><b>주식 → 매수</b>에서 종목코드 <b>${stock.code}</b>를 검색해요.</li>
        <li>주문가격에 <b>${fmt(stock.entry)}원</b>(진입가), 수량 <b id="stepQty">${plan.qty}주</b>를 넣고 <b>지정가</b>로 주문합니다.</li>
        <li>체결되면 <b>자동감시주문(스탑로스)</b>에서 목표 <b>${fmt(stock.target)}원</b> · 손절 <b>${fmt(stock.stop)}원</b>을 등록해요.</li>
      </ol>
      <p class="warn-line">계산은 종목별 KRX 호가단위와 수수료·매도세를 반영한 예상치입니다. 실제 체결 금액·세금은 증권사 명세와 다를 수 있어요.</p>
    </div>

    <div class="sheet-actions">
      <button class="primary-btn" type="button" data-act="add-holding">내 종목에 담기</button>
      <button class="ghost-btn" type="button" data-act="close">닫기</button>
    </div>`;

  bindSheetBase(stock);
  bindTrend(stock);
  bindRiskCalc(stock);

  const budgetInput = $('#budgetInput');
  const refreshCalc = () => {
    const b = Math.max(0, parseInt(String(budgetInput.value).replace(/[^\d]/g, ''), 10) || 0);
    state.prefs.budgetByCode[stock.code] = b;
    state.prefs.budget = b || state.prefs.budget;
    savePrefs();
    const p = computePlan(stock, b, state.prefs.feeMode);
    $('#calcGrid').innerHTML = planCellsHTML(stock, p);
    const q = $('#stepQty');
    if (q) q.textContent = `${p.qty}주`;
  };

  budgetInput.addEventListener('input', () => {
    const digits = String(budgetInput.value).replace(/[^\d]/g, '').slice(0, 10);
    budgetInput.value = digits ? fmt(digits) : '';
  });
  budgetInput.addEventListener('change', refreshCalc);
  budgetInput.addEventListener('blur', () => {
    refreshCalc();
    if (!budgetInput.value) budgetInput.value = fmt(state.prefs.budget);
  });

  $$('#quickChips [data-budget]').forEach((btn) => {
    btn.addEventListener('click', () => {
      budgetInput.value = fmt(Number(btn.dataset.budget));
      $$('#quickChips [data-budget]').forEach((b) => b.classList.toggle('active', b === btn));
      refreshCalc();
    });
  });

  $$('#feeToggle [data-fee]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.prefs.feeMode = btn.dataset.fee;
      savePrefs();
      $$('#feeToggle [data-fee]').forEach((b) => b.classList.toggle('active', b === btn));
      refreshCalc();
    });
  });

  showSheet();
}

function bindSheetBase(stock) {
  const body = $('#sheetBody');
  body.querySelectorAll('[data-act="close"]').forEach((b) => b.addEventListener('click', closeSheet));
  body.querySelector('.sheet-close')?.addEventListener('click', closeSheet);
  body.querySelectorAll('[data-act="add-holding"]').forEach((b) => {
    b.addEventListener('click', () => addToHoldingsFromSheet(stock));
  });
  body.querySelectorAll('[data-copy]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const which = btn.dataset.copy;
      const value = which === 'target' ? stock.target : stock.stop;
      const label = which === 'target' ? '목표가' : '손절가';
      copyText(String(value)).then((ok) => {
        toast(ok ? `${label} ${fmt(value)}원을 복사했어요` : '복사가 안 됐어요. 숫자를 길게 눌러 복사해 주세요');
      });
    });
  });
}

function showSheet() {
  $('#sheet').classList.remove('hidden');
  $('#sheetBackdrop').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeSheet() {
  $('#sheet').classList.add('hidden');
  $('#sheetBackdrop').classList.add('hidden');
  document.body.style.overflow = '';
  state.sheetCode = null;
}

async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (e) { /* 아래 fallback 시도 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch (e) { return false; }
}

/* --------------------------------------------------------------- 내 종목 */
function addToHoldingsFromSheet(stock) {
  if (state.holdings.some((h) => h.code === stock.code)) {
    toast('이미 내 종목에 담겨 있어요');
    closeSheet();
    switchTab('holdings');
    return;
  }
  let qty = 1;
  let price = Number(stock.close) || Number(stock.entry) || 0;
  if (stock.analyzed && stock.entry) {
    const budget = Math.max(0, Math.round(state.prefs.budgetByCode[stock.code] || state.prefs.budget || 1000000));
    const plan = computePlan(stock, budget, state.prefs.feeMode);
    qty = Math.max(1, plan.qty);
    price = stock.entry;
  }
  state.holdings.push({ code: stock.code, name: stock.name, qty, avg_price: price });
  saveHoldings();
  renderHoldings();
  closeSheet();
  switchTab('holdings');
  toast(`${stock.name} ${qty}주를 내 종목에 담았어요`);
}

function removeHolding(code) {
  const h = state.holdings.find((x) => x.code === code);
  if (!h) return;
  state.holdings = state.holdings.filter((x) => x.code !== code);
  saveHoldings();
  renderHoldings();
  toast(`${h.name}을(를) 내 종목에서 뺐어요`);
}

function startEdit(code) {
  const h = state.holdings.find((x) => x.code === code);
  if (!h) return;
  state.editingCode = code;
  $('#addForm').classList.remove('hidden');
  $('#stockSearch').value = h.name;
  $('#avgPriceInput').value = h.avg_price;
  $('#qtyInput').value = h.qty;
  $('#exitTargetInput').value = floorToAvg(h.exitTarget, h.avg_price).value || '';
  $('#exitStopInput').value = h.exitStop || '';
  $('#saveHoldingBtn').textContent = '수정 저장';
  $('#formMsg').classList.add('hidden');
  $('#stockSearch').focus({ preventScroll: true });
  $('#addForm').scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function resetForm() {
  state.editingCode = null;
  $('#addForm').reset();
  $('#addForm').classList.add('hidden');
  $('#saveHoldingBtn').textContent = '담기';
  $('#formMsg').classList.add('hidden');
  $('#exitTargetInput').value = '';
  $('#exitStopInput').value = '';
}

function resolveStock(text) {
  const q = String(text || '').trim();
  if (!q) return null;
  const byCode = state.stockMap.get(q.toUpperCase()) || state.stockMap.get(q);
  if (byCode) return byCode;
  const exact = Array.from(state.stockMap.values()).find((s) => s.name === q);
  if (exact) return exact;
  const loose = Array.from(state.stockMap.values()).find((s) => s.name.replace(/\s/g, '') === q.replace(/\s/g, ''));
  if (loose) return loose;
  const partial = Array.from(state.stockMap.values()).filter((s) => s.name.includes(q));
  return partial.length === 1 ? partial[0] : null;
}

function handleFormSubmit(e) {
  e.preventDefault();
  const msg = $('#formMsg');
  const stock = resolveStock($('#stockSearch').value);
  const avg = Math.round(Number($('#avgPriceInput').value));
  const qty = Math.round(Number($('#qtyInput').value));
  const exitTarget = Math.round(Number($('#exitTargetInput').value)) || 0;
  const exitStop = Math.round(Number($('#exitStopInput').value)) || 0;
  msg.classList.remove('hidden', 'error');

  if (!stock) {
    msg.textContent = '종목을 찾지 못했어요. 이름이나 종목코드(6자리)로 다시 입력해 주세요.';
    msg.classList.add('error');
    return;
  }
  if (!(avg > 0)) { msg.textContent = '매수 평균가를 입력해 주세요.'; msg.classList.add('error'); return; }
  if (!(qty > 0)) { msg.textContent = '보유 수량을 1주 이상 입력해 주세요.'; msg.classList.add('error'); return; }
  if (exitTarget && exitStop && exitStop >= exitTarget) {
    msg.textContent = '손절 기준가는 정리 기준가보다 낮아야 해요.';
    msg.classList.add('error');
    return;
  }

  const editingCode = state.editingCode;
  if (editingCode && editingCode !== stock.code && state.holdings.some((h) => h.code === stock.code)) {
    msg.textContent = '이미 담긴 종목이에요. 목록에서 수정해 주세요.';
    msg.classList.add('error');
    return;
  }
  if (state.holdings.some((h) => h.code === stock.code) && editingCode !== stock.code) {
    msg.textContent = `${stock.name}은(는) 이미 내 종목에 있어요.`;
    msg.classList.add('error');
    return;
  }

  const item = {
    code: stock.code, name: stock.name, qty, avg_price: avg,
    ...normalizeExit({ exitTarget, exitStop }),
  };
  if (editingCode) {
    // 수정 시 목록 순서를 그대로 둔다
    state.holdings = state.holdings.map((h) => (h.code === editingCode ? item : h));
  } else {
    state.holdings.push(item);
  }
  saveHoldings();
  renderHoldings();
  toast(editingCode ? `${stock.name} 정보를 수정했어요` : `${stock.name} ${qty}주를 담았어요`);
  resetForm();
}

/* ------------------------------------------------------------------ 탭 */
function switchTab(tab) {
  state.tab = tab;
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${tab}`));
  $$('.tabbar .tab').forEach((b) => {
    const on = b.dataset.tab === tab;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  window.scrollTo(0, 0);
}

function bindStaticEvents() {
  $$('.tabbar .tab').forEach((b) => b.addEventListener('click', () => switchTab(b.dataset.tab)));
  $('#sheetBackdrop').addEventListener('click', closeSheet);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSheet(); });

  $('#toggleAddBtn').addEventListener('click', () => {
    const form = $('#addForm');
    if (form.classList.contains('hidden')) {
      form.classList.remove('hidden');
      $('#saveHoldingBtn').textContent = '담기';
      $('#stockSearch').focus({ preventScroll: true });
    } else {
      resetForm();
    }
  });
  $('#cancelAddBtn').addEventListener('click', resetForm);
  $('#addForm').addEventListener('submit', handleFormSubmit);
  $('#refreshBtn').addEventListener('click', refreshData);
}

async function refreshData() {
  const btn = $('#refreshBtn');
  btn.classList.add('spin');
  try {
    state.data = await fetchJSON('data/signals.json');
    buildStockMap();
    seedRecord();
    renderAll();
    if (state.sheetCode) openSheet(state.sheetCode);
    const u = new Date(state.data.generated_at);
    const hh = String(u.getHours()).padStart(2, '0');
    const mm = String(u.getMinutes()).padStart(2, '0');
    toast(`서버 반영 기준 불러옴 (${fmtDateLabel(state.data.market_date)} ${hh}:${mm})`);
  } catch (e) {
    toast('갱신에 실패했어요. 잠시 뒤 다시 시도해 주세요');
  } finally {
    setTimeout(() => btn.classList.remove('spin'), 500);
  }
}

function showLoadError(err) {
  console.error('신호 데이터를 불러오지 못했습니다:', err);
  $('#pickList').innerHTML = `<div class="card placeholder">신호 데이터를 불러오지 못했어요.<br>우측 상단 새로고침을 눌러 다시 시도해 주세요.</div>`;
  $('#marketCard').textContent = '시장 정보를 불러오지 못했어요.';
}

/* --------------------------------------------------------------- 토스트 */
let toastTimer = null;
function toast(message) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 2200);
}

/* ------------------------------------------------------------------ SW */
function registerServiceWorker() {
  if (!('serviceWorker' in navigator) || location.protocol === 'file:') return;
  // 이미 서비스 워커가 있던 기기에서 새 버전(sw.js VERSION 변경)이 활성화되면
  // 한 번만 새로고침해 바뀐 화면(테마·CSS)이 바로 보이게 한다.
  const hadController = !!navigator.serviceWorker.controller;
  let reloading = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController || reloading) return;
    reloading = true;
    location.reload();
  });
  navigator.serviceWorker.register('sw.js').catch((err) => {
    console.warn('서비스 워커 등록 실패:', err);
  });
}

document.addEventListener('DOMContentLoaded', boot);
