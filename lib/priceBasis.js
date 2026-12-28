/**
 * priceBasis.js — 가격 정의 regular_session_close_v2 의 확정 판정. 네트워크 없는 순수 함수.
 *
 * 왜: 2026-09-14 KRX 애프터마켓(~20:00) 개장 뒤 네이버 일봉의 고·저·종가에 장 마감 후 체결이 섞이고,
 *     미국은 장중에 수집이 돌아 진행 중인 가격이 종가로 저장됐다(2026-12-28 확인).
 * 원칙: 확정하지 못한 가격은 다른 값으로 채우지 않고 종목을 보류한다. 기준 거래일을 모르면 실행을 실패시킨다.
 */
const BASIS_ID = 'regular_session_close_v2';
const KR_YAHOO_FROM = '20260914'; // 이 날부터 한국 시·고·저·종은 Yahoo(정규장), 그 전은 네이버
const MAX_INDEX_AGE_DAYS = 5; // 기준 지수가 이보다 오래되면 사람이 확인(6일 이상 연휴 포함)
const HELD_ABORT_RATIO = 0.2; // 한 시장의 이만큼이 보류면 제공처 장애로 보고 저장하지 않는다
const INDEX = { KOSPI: '^KS11', KOSDAQ: '^KQ11', US: '^GSPC' };
const TZ = { KOSPI: 'Asia/Seoul', KOSDAQ: 'Asia/Seoul', US: 'America/New_York' };
const SUFFIX = { KOSPI: '.KS', KOSDAQ: '.KQ' };

const round2 = (v) => Math.round(v * 100) / 100;
const toUtc = (d) => Date.UTC(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8));
const daysBetween = (a, b) => Math.round((toUtc(b) - toUtc(a)) / 86400000);

const FMT = {}; // 만드는 값이 비싸다 — 봉마다 새로 만들면 종목당 수 초가 든다(2026-12-28 실측)

/** 그 시각의 거래소 현지 날짜(YYYYMMDD). 서머타임은 Intl 이 처리한다. */
function localDate(now, timeZone) {
  FMT[timeZone] = FMT[timeZone] || new Intl.DateTimeFormat('en-US', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' });
  const p = Object.fromEntries(FMT[timeZone].formatToParts(now).map((x) => [x.type, x.value]));
  return `${p.year}${p.month}${p.day}`;
}

/** 기준 지수에서 현지 날짜가 지난 마지막 봉의 날짜와 종가. 못 정하면 예외 — 부르는 쪽은 저장하지 않는다. */
function marketAsOf(board, indexCandles, now) {
  const today = localDate(now, TZ[board]);
  const last = (indexCandles || []).filter((c) => c.date < today && c.close > 0).pop();
  if (!last) throw new Error(`${board} 기준 지수에 확정된 봉이 없다`);
  const age = daysBetween(last.date, today);
  if (age > MAX_INDEX_AGE_DAYS) throw new Error(`${board} 기준 지수가 ${last.date} 에서 멈춤(${age}일)`);
  return { date: last.date, close: last.close };
}

const held = (reason, detail) => ({ status: 'held', reason, detail });

/** 마지막 봉이 기준일이고 값이 정상인가. 거래정지(거래량 0)는 시·고·저가 0 으로 와서 종가만 본다. */
function checkLast(candles, asOf) {
  const c = candles[candles.length - 1];
  if (!c || c.date !== asOf) return held('date', `마지막 봉 ${c ? c.date : '없음'} ≠ 기준일 ${asOf}`);
  const good = (v) => Number.isFinite(v) && v > 0;
  if (!good(c.close)) return held('invalid', `종가 ${c.close}`);
  if (c.volume > 0 && !(good(c.open) && good(c.high) && good(c.low) && c.low <= c.close && c.close <= c.high)) {
    return held('invalid', `시${c.open} 고${c.high} 저${c.low} 종${c.close}`);
  }
  return null;
}

function confirmUS(yahoo, asOf) {
  const candles = yahoo.filter((c) => c.date <= asOf);
  return checkLast(candles, asOf) || { status: 'confirmed', candles, provider: 'yahoo' };
}

const median = (xs) => { const v = xs.slice().sort((a, b) => a - b); const m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; };

/**
 * 한국: Yahoo 정규장 가격을 네이버(= KRX 기준가 조정) 단위로 맞춘다. 배율 = 네이버 시가 ÷ Yahoo 시가.
 * 배율이 바뀐 날은 adjustments(그 종목의 확인된 사건)에 있고 크기도 맞아야 한다. 아니면 보류.
 * @returns {status:'confirmed', candles, provider, audit} | {status:'held', reason, detail}
 */
function confirmKR(naver, yahoo, asOf, adjustments = []) {
  const bars = naver.filter((c) => c.date <= asOf);
  const early = checkLast(bars, asOf);
  if (early) return early;
  const y = new Map(yahoo.filter((c) => c.date <= asOf).map((c) => [c.date, c]));
  const segments = []; // 배율이 같은 구간들
  const out = [];
  let prev = null;
  for (const n of bars) {
    if (n.date < KR_YAHOO_FROM || n.volume === 0) { out.push(n); continue; } // 거래 없는 날은 섞일 체결도 없다
    const q = y.get(n.date);
    if (!q || !(q.close > 0)) return held('missing', `Yahoo ${n.date} 봉 없음`);
    if (!(q.open > 0) || !(n.open > 0)) return held('invalid', `${n.date} 시가 없음`);
    const r = n.open / q.open;
    const tol = 1e-4 + 0.5 / n.open + (prev ? 0.5 / prev.open : 0); // 네이버 조정가는 원 단위 반올림
    if (prev && Math.abs(prev.r / r - 1) > tol) {
      const e = adjustments.find((a) => a.date > prev.date && a.date <= n.date);
      const want = e ? e.krx / e.yahoo : null;
      if (!e || Math.abs(prev.r / r / want - 1) > tol + 1e-3) {
        return held('adjustment', `${n.date} 배율 ${prev.r.toFixed(4)}→${r.toFixed(4)}${e ? ' (등록된 크기와 다름)' : ' (확인된 사건 없음)'}`);
      }
      prev = null;
    }
    if (!prev) segments.push({ from: n.date, ratios: [], rows: [] });
    const s = segments[segments.length - 1];
    s.ratios.push(r); s.rows.push(q); s.to = n.date;
    prev = { r, date: n.date, open: n.open };
    out.push({ ...n, seg: s, q });
  }
  const lastSeg = segments[segments.length - 1];
  if (lastSeg && Math.abs(prev.r - 1) > 1e-4) return held('adjustment', `최신 배율 ${prev.r.toFixed(4)} ≠ 1`);
  for (const s of segments) s.factor = s === lastSeg ? 1 : median(s.ratios);
  const candles = out.map(({ seg, q, ...n }) => {
    if (!seg) return n;
    const p = (v) => (seg.factor === 1 ? v : Math.round(v * seg.factor));
    return { ...n, open: p(q.open), high: p(q.high), low: p(q.low), close: p(q.close) };
  });
  const audit = segments.filter((s) => Math.abs(s.factor - 1) > 1e-6)
    .map((s) => ({ from: s.from, to: s.to, factor: +s.factor.toFixed(6), d: s.rows.map((q) => q.date), yahooClose: s.rows.map((q) => q.close) }));
  return checkLast(candles, asOf) || { status: 'confirmed', candles, provider: 'yahoo+naver', audit };
}

// ---------- 재무 시점(PIT) ----------
/**
 * 보고서 하나에서 나온 값을 가격일(priceDate, YYYYMMDD)에 써도 되는가. 점수 계산일이 아니라 가격일과 비교한다.
 *  filed      접수일을 확인했고 가격일 이전
 *  future     접수일이 가격일 뒤, 또는 가격일 뒤에 접수된 정정이 값에 들어 있을 수 있다
 *  stale      값을 받은 뒤 정정이 접수됐는데(가격일 이전) 값에는 반영되지 않았다
 *  unverified 접수 기록이 없거나, 접수 목록을 가격일까지 확인하지 못했다
 * versions: 그 보고서의 접수번호들(정정 포함, 앞 8자리 = 접수일) · through: 접수 목록을 확인한 날 · got: 값을 받은 날
 * ponytail: through 와 got 사이(보통 당일 낮)에 접수된 정정은 못 본다 — 수집 직전에 목록을 갱신하면 없어진다.
 */
function reportPit(versions, priceDate, through, got) {
  const days = (versions || []).map((v) => v.slice(0, 8)).sort();
  const before = days.filter((d) => d <= priceDate);
  const status = !days.length || !(through >= priceDate) ? 'unverified'
    : !before.length || days.some((d) => d > priceDate && d <= got) ? 'future'
      : before.length > 1 && before[before.length - 1] >= got ? 'stale'
        : 'filed';
  return { status, filed: before[before.length - 1] || days[0] || null };
}

/** 네이버 EPS·BPS 의 분기("2026.09."). 더 최근 보고서가 가격일 이전에 이미 나왔으면 stale. */
function quarterPit(period, reports, priceDate, through, got) {
  const m = /^(\d{4}\.\d{2})/.exec(period || '');
  if (!m) return { status: 'missing', period: null, filed: null };
  const r = reportPit((reports || {})[m[1]], priceDate, through, got);
  const later = Object.entries(reports || {}).some(([p, v]) => p > m[1] && v.some((x) => x.slice(0, 8) <= priceDate));
  return { ...r, status: r.status === 'filed' && later ? 'stale' : r.status, period: m[1] };
}

const KR_ANNUAL = ['roe', 'debtRatio', 'debtRatioRaw', 'currentRatio', 'operatingMarginTrend', 'revenueGrowthYoY', 'epsGrowthRate', 'buybackOrDividendHistory'];

/** 한국 사업보고서 항목들의 상태. 5년 ROE 는 3년 전 보고서도 쓴다(fetch-fundamentals-kr.js). → {항목: {status, period, filed}} (값이 있는 것만) */
function annualPit(fund, reports, priceDate, through, got) {
  const y = +(/^DART (\d{4}) 사업보고서/.exec(fund._source || '') || [])[1];
  const at = (year) => ({ ...reportPit((reports || {})[`${year}.12`], priceDate, through, got), period: `${year}.12` });
  const out = {};
  const main = at(y);
  for (const k of KR_ANNUAL) if (fund[k] != null) out[k] = main;
  if (fund.roeHistory5y != null) {
    const old = fund.roeHistory5y.length > 3 ? at(y - 3) : main;
    out.roeHistory5y = main.status === 'filed' ? { ...main, ...(old.status === 'filed' ? {} : old) } : main;
  }
  return out;
}

const US_ITEMS = ['epsTtm', 'bvps', 'sectorPer', 'roe', 'roeHistory5y', 'debtRatio', 'debtRatioRaw', 'currentRatio', 'operatingMarginTrend', 'revenueGrowthYoY', 'epsGrowthRate', 'buybackOrDividendHistory'];

/** 미국: SEC 신고값과 맞아떨어진 항목만 filed. checked = config/filing-dates.json 의 {항목: {v: 대조한 값, filed}} — 값이 바뀌면 대조도 무효다. */
function usPit(fund, checked, priceDate) {
  const out = {};
  for (const k of US_ITEMS) {
    if (fund[k] == null) continue;
    const c = (checked || {})[k];
    const ok = c && JSON.stringify(c.v) === JSON.stringify(fund[k]);
    out[k] = { status: !ok ? 'unverified' : c.filed <= priceDate ? 'filed' : 'future', period: ok ? c.period : null, filed: ok ? c.filed : null };
  }
  return out;
}

/** 가격 ÷ 주당 값. 0 이하·결측이면 null — 음수 PER 은 '가장 싼 주식'으로 읽힌다. */
const ratio = (price, per) => (price > 0 && Number.isFinite(per) && per > 0 ? round2(price / per) : null);

module.exports = { BASIS_ID, KR_YAHOO_FROM, HELD_ABORT_RATIO, INDEX, TZ, SUFFIX, localDate, marketAsOf, confirmUS, confirmKR, reportPit, quarterPit, annualPit, usPit, ratio };
