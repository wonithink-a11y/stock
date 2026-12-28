/**
 * collect.js (v4 - 가격 정의 regular_session_close_v2)
 *
 * 관심종목(한국+미국)의 시세·밸류에이션·기술지표·수급 데이터를 수집해
 * data/inputs.json 으로 저장합니다 (analyze.js의 입력).
 *
 * ── v3.4 → v4 변경점 (2026-12-28) ─────────────────────────────────
 * 가격은 '정규장 종가가 확정된 날'의 것만 쓴다. 판정은 lib/priceBasis.js.
 *  - 시작할 때 기준 지수(^KS11·^KQ11·^GSPC)로 시장별 기준 거래일을 정한다. 못 정하면 저장하지 않고 실패한다.
 *  - 한국 시·고·저·종은 2026-09-14 부터 Yahoo(정규장), 거래량과 그 전 봉은 네이버.
 *  - 기준일 봉이 없거나 값·배율이 이상한 종목은 보류(결과에서 뺀다). 직전 실행 값·Stooq·재무 파일의 옛 PER 로 채우지 않는다.
 *  - 한국 PER·PBR = 확정 종가 ÷ 네이버 EPS·BPS(네이버가 주는 PER 은 실시간 현재가 기준이라 쓰지 않는다).
 *
 * ── v3.3 → v3.4 변경점 ──────────────────────────────────────────
 * (0) perRelative 를 외부 소스에 의존하지 않고 스스로 만듭니다 [버그 수정] ★
 *     한국 종목 perRelative 가 계속 결측이었습니다(valuation 가중치 0.30 중 PER 몫이
 *     통째로 비는 상태). 원인은 네이버 '동일업종 PER' 추출 실패인데, 비공식 화면을
 *     긁는 방식이라 마크업이 바뀌면 또 깨집니다. 그래서 2단으로 바꿨습니다.
 *       1순위: 네이버 동일업종 PER (있으면 그대로 — 업종 분류가 네이버 기준이라 더 정밀)
 *       2순위: 같은 sectorType 그룹의 PER 중위값 대비 배율 (자체 계산, 외부 의존 0)
 *     2순위는 미국 종목이 이미 쓰던 방식(fetch-fundamentals-us.py 의 sectorPer)과 같은
 *     논리를 한국에도 적용한 것입니다. 표본 3종목 미만인 업종은 대표성이 없어 산출하지
 *     않습니다(추정값으로 점수를 만들지 않는다는 원칙).
 *     각 종목의 valuation.perRelativeSource 에 무엇으로 계산했는지 남깁니다.
 *
 * ── v3 → v3.3 변경점 ────────────────────────────────────────────
 * (1) 미국 일봉 1차 소스를 Stooq → Yahoo chart API 로 교체 [버그 수정] ★
 *     Stooq /q/d/l 는 IP당 일일 다운로드 한도가 있어 GitHub Actions 에서는 CSV 대신
 *     "Exceeded the daily hits limit" 본문을 HTTP 200 으로 돌려줍니다. 코드에는
 *     'CSV 파싱 실패'로만 보이고 200이라 재시도 조건에도 안 걸려, 미국 종목이
 *     prices.json 에 한 건도 들어오지 못했습니다(tickers=100 = 한국 종목 수).
 *     Yahoo chart API 는 무키·크럼 불필요. Stooq 는 폴백으로 남겨둡니다(v4 에서 제거).
 *
 * (2) 미국 PER/PBR 일일 재계산 [기능]
 *     scripts/fetch-fundamentals-us.py 가 월 1회 저장한 epsTtm(주당순이익 TTM)·
 *     bvps(주당순자산)·sectorPer(섹터 PER 중위값)를 분모로 쓰고, 분자는 그날 종가입니다.
 *       per = 종가/epsTtm,  pbr = 종가/bvps,  perRelative = per/sectorPer
 *     분기마다 PER 을 박아두면 다음 분기까지 주가 변동이 반영되지 않던 문제를 없앱니다.
 *     추가 네트워크 호출 0회(이미 받은 일봉 종가를 씁니다).
 *
 * (3) 미국도 업종별 채점 기준 적용 [버그 수정]
 *     미국 종목을 무조건 sectorType='general' 로 고정하던 부분을 제거했습니다.
 *     이 상태로는 JPM·BAC·GS·MS 의 부채비율(1000%대)이 일반 기준(poor 300%)에 걸려
 *     fundamental 최하점 + 오경고가 났습니다(한국 금융주에서 겪은 문제와 동일).
 *
 * (4) industryPer 지역변수화 + perRelative 단일 선언 [버그 수정]
 *     industryPer 가 선언 없이 대입돼 암묵적 전역이었습니다. 미국 종목은 이 값을
 *     대입하지 않으므로 **직전 한국 종목의 동일업종 PER** 을 물려받아 엉뚱한
 *     perRelative 가 찍혔습니다. perRelative 도 선언이 두 번이라 SyntaxError 였습니다.
 *
 * ── v2 → v3 변경점 (유지) ──────────────────────────────────────
 *     일봉 시계열(OHLCV)을 compact 형태(d/o/h/l/c/v)로 stocks[].candles 에 저장.
 *     analyze.js 가 이 candles 로 docs/data/prices.json 을 만듭니다.
 *
 * 데이터 소스:
 *  [한국 KR] 일봉: Yahoo(정규장 가격) + fchart.stock.naver.com(거래량·조정 기준) | EPS·BPS·동일업종PER·수급: m.stock.naver.com
 *  [미국 US] 일봉: Yahoo chart API | PER/PBR: 종가 ÷ epsTtm/bvps
 *  [공통]    재무: config/fundamentals.json
 *            (KR = fetch-fundamentals-kr.js 분기, US = fetch-fundamentals-us.py 월 1회)
 *
 * 설계 원칙: 수집 실패는 에러로 죽지 않고 해당 필드를 결측(null)으로 남깁니다.
 */

const fs = require('fs');
const path = require('path');
const { resolveSector } = require('../lib/sectorResolver');
const PB = require('../lib/priceBasis');

const ROOT = path.join(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'data');
const INPUTS_PATH = path.join(DATA_DIR, 'inputs.json');

const UA = { 'User-Agent': 'Mozilla/5.0 (compatible; stock-scoring-app)' };

// Yahoo 는 UA 에 따라 429/403 을 주는 경우가 있어 이 호출만 브라우저 UA 를 씁니다.
const YAHOO_UA = {
  'User-Agent':
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36',
  Accept: 'application/json',
};

// ---------- 수집 파라미터 ----------
const REQUEST_DELAY_MS = Number(process.env.COLLECT_DELAY_MS || 1500); // 종목 사이 간격
const INTRA_DELAY_MS = Number(process.env.COLLECT_INTRA_DELAY_MS || 600); // 한 종목 내 요청 사이 간격
const MAX_RETRIES = Number(process.env.COLLECT_MAX_RETRIES || 4);
const TIMEOUT_MS = Number(process.env.COLLECT_TIMEOUT_MS || 15000);
const RETRY_BASE_MS = 1500; // 지수 백오프 기준값 (1.5s → 3s → 6s, 429는 ×3)
// [v3.1] inputs.json / prices.json 에 저장할 일봉 개수.
//  - CANDLE_FETCH: 받아올 개수(260 ≈ 1년 거래일). 기술지표+1년 수익률용.
//  - CANDLE_KEEP:  저장 개수(250). 1D/1W/1M/3M/6M/1Y/YTD 등락률과 차트 기간 토글에 사용.
const CANDLE_FETCH = Number(process.env.COLLECT_CANDLE_FETCH || 260);
const CANDLE_KEEP = Number(process.env.COLLECT_CANDLE_KEEP || 250);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 수집 실패 집계 (마지막에 요약 출력)
const failures = [];
function noteFailure(scope, target, message) {
  failures.push({ scope, target, message });
}

// ---------- 재시도·타임아웃이 붙은 fetch ----------

function isRetriable(status) {
  if (status === undefined) return true; // 네트워크 오류
  if (status === 429) return true; // 요청 과다 - 백오프 대상
  return status >= 500;
}

// [v3.3] headers 인자 추가 — Yahoo 만 브라우저 UA 를 쓰기 위함(기본값은 기존과 동일).
async function fetchWithRetry(url, parse, headers = UA) {
  let lastErr;
  for (let attempt = 1; attempt <= MAX_RETRIES; attempt++) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    try {
      const res = await fetch(url, { headers, signal: controller.signal });
      clearTimeout(timer);
      if (!res.ok) {
        const err = new Error(`HTTP ${res.status}`);
        err.status = res.status;
        throw err;
      }
      return await parse(res);
    } catch (e) {
      clearTimeout(timer);
      lastErr = e;
      const status = e.status;
      if (!isRetriable(status) || attempt === MAX_RETRIES) break;
      const wait = RETRY_BASE_MS * Math.pow(2, attempt - 1) * (status === 429 ? 3 : 1);
      await sleep(wait);
    }
  }
  throw lastErr;
}

const fetchText = (url) => fetchWithRetry(url, (res) => res.text());
const fetchJson = (url) => fetchWithRetry(url, (res) => res.json());

// ---------- 일봉 수집: 한국 (fchart: XML 형태) ----------

async function fetchDailyCandlesKR(symbol, count = 140) {
  const url = `https://fchart.stock.naver.com/sise.nhn?symbol=${symbol}&timeframe=day&count=${count}&requestType=0`;
  const xml = await fetchText(url);
  const candles = [];
  const re = /<item data="([^"]+)"\s*\/>/g;
  let m;
  while ((m = re.exec(xml)) !== null) {
    const [date, open, high, low, close, volume] = m[1].split('|');
    candles.push({
      date,
      open: Number(open),
      high: Number(high),
      low: Number(low),
      close: Number(close),
      volume: Number(volume),
    });
  }
  if (candles.length === 0) throw new Error(`일봉 파싱 실패: ${symbol}`);
  return candles; // 과거 → 최신 순
}

// ---------- 일봉 수집: Yahoo (미국 전부, 한국은 정규장 가격) ----------

async function fetchDailyCandlesYahoo(sym, count = 140) {
  const range = count > 250 ? '2y' : '1y';
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=${range}&interval=1d`;
  const json = await fetchWithRetry(url, (res) => res.json(), YAHOO_UA);
  const r = json && json.chart && json.chart.result && json.chart.result[0];
  if (!r || !Array.isArray(r.timestamp)) {
    const msg = (json && json.chart && json.chart.error && json.chart.error.description) || '응답 형식 이상';
    throw new Error(`Yahoo 일봉 실패: ${msg}`);
  }
  if (r.meta.symbol !== sym) throw new Error(`Yahoo 가 다른 종목으로 답함: ${sym} → ${r.meta.symbol}`); // 교훈 81
  const q = (r.indicators && r.indicators.quote && r.indicators.quote[0]) || {};
  const candles = [];
  for (let i = 0; i < r.timestamp.length; i++) {
    const c = q.close ? q.close[i] : null;
    if (c === null || c === undefined || Number.isNaN(c)) continue; // 거래정지·미확정 봉 제외
    candles.push({
      date: PB.localDate(new Date(r.timestamp[i] * 1000), r.meta.exchangeTimezoneName),
      open: q.open && q.open[i] != null ? q.open[i] : c,
      high: q.high && q.high[i] != null ? q.high[i] : c,
      low: q.low && q.low[i] != null ? q.low[i] : c,
      close: c,
      volume: q.volume && q.volume[i] != null ? q.volume[i] : 0,
    });
  }
  if (candles.length === 0) throw new Error(`Yahoo 일봉 데이터 없음: ${sym}`);
  return candles.slice(-count); // 과거 → 최신 순
}

// [v3] 저장용 compact 변환 (키를 1글자로 줄여 파일 크기 절약)
function toCompactCandles(candles, keep = CANDLE_KEEP) {
  return candles.slice(-keep).map((c) => ({
    d: c.date,
    o: c.open,
    h: c.high,
    l: c.low,
    c: c.close,
    v: c.volume,
  }));
}

// ---------- 기술지표 계산 (시장 공통) ----------

function sma(values, period, offset = 0) {
  const end = values.length - offset;
  const slice = values.slice(end - period, end);
  if (slice.length < period) return null;
  return slice.reduce((a, b) => a + b, 0) / period;
}

function computeMaSignal(closes) {
  const ma20 = sma(closes, 20);
  const ma60 = sma(closes, 60);
  const ma20Prev = sma(closes, 20, 1);
  const ma60Prev = sma(closes, 60, 1);
  if (ma20 === null || ma60 === null) return null;
  if (ma20Prev !== null && ma60Prev !== null) {
    if (ma20Prev <= ma60Prev && ma20 > ma60) return 'goldenCross';
    if (ma20Prev >= ma60Prev && ma20 < ma60) return 'deadCross';
  }
  const last = closes[closes.length - 1];
  if (last > ma20 && last > ma60) return 'aboveBothMA';
  if (last < ma20 && last < ma60) return 'belowBothMA';
  return ma20 > ma60 ? 'aboveBothMA' : 'belowBothMA';
}

function computeRsi(closes, period = 14) {
  if (closes.length < period + 1) return null;
  let gain = 0;
  let loss = 0;
  for (let i = closes.length - period; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    if (diff > 0) gain += diff;
    else loss -= diff;
  }
  if (gain + loss === 0) return 50;
  const rs = loss === 0 ? Infinity : gain / loss;
  return Math.round((100 - 100 / (1 + rs)) * 10) / 10;
}

function ema(values, period) {
  const k = 2 / (period + 1);
  let e = values[0];
  const out = [e];
  for (let i = 1; i < values.length; i++) {
    e = values[i] * k + e * (1 - k);
    out.push(e);
  }
  return out;
}

function computeMacdSignal(closes) {
  if (closes.length < 35) return null;
  const ema12 = ema(closes, 12);
  const ema26 = ema(closes, 26);
  const macdLine = ema12.map((v, i) => v - ema26[i]);
  const signalLine = ema(macdLine, 9);
  const n = macdLine.length;
  const diffNow = macdLine[n - 1] - signalLine[n - 1];
  const diffPrev = macdLine[n - 2] - signalLine[n - 2];
  if (diffPrev <= 0 && diffNow > 0) return 'bullishCross';
  if (diffPrev >= 0 && diffNow < 0) return 'bearishCross';
  return 'neutral';
}

function computeTechnical(candles) {
  const closes = candles.map((c) => c.close);
  const volumes = candles.map((c) => c.volume);
  const last = candles[candles.length - 1];

  const avgVol20 = sma(volumes, 20, 1); // 당일 제외 20일 평균
  const volumeConfirmed = avgVol20 !== null && avgVol20 > 0 ? last.volume >= avgVol20 * 1.5 : undefined;

  const close5Ago = closes.length >= 6 ? closes[closes.length - 6] : null;
  const priceDropPct = close5Ago ? Math.round(((last.close - close5Ago) / close5Ago) * 1000) / 10 : undefined;
  const reboundVolumeConfirmed = volumeConfirmed === undefined ? undefined : volumeConfirmed;

  return {
    maSignal: computeMaSignal(closes),
    rsi: computeRsi(closes),
    macdSignal: computeMacdSignal(closes),
    volumeConfirmed,
    priceDropPct,
    reboundVolumeConfirmed,
    currentPrice: last.close,
    lastDate: last.date,
  };
}

// ---------- 밸류에이션: 한국 (네이버 모바일 API) ----------

/**
 * [v3.4] 응답 JSON 어디에 있든 '동일업종 PER' 을 찾아냅니다.
 *  네이버 통합 API 는 개편 때마다 필드 위치·이름이 바뀌어(totalInfos → stockItemTotalInfos 등)
 *  특정 경로를 하드코딩하면 조용히 결측이 됩니다. 키 이름과 라벨을 함께 보고 재귀 탐색합니다.
 *  - 키가 industryPer / sameIndustryPer / upjongPer 류이거나
 *  - 형제 필드에 '동일업종' 이라는 라벨이 있고 값이 숫자면 채택
 *  PER 값의 상식 범위(0 < v < 500)를 벗어나면 버립니다(다른 지표를 잘못 집는 것 방지).
 */
function findIndustryPer(node, depth = 0) {
  if (!node || depth > 6) return null;
  const toNum = (v) => parseFloat(String(v).replace(/[,배%\s]/g, ''));
  const sane = (v) => (typeof v === 'number' && !Number.isNaN(v) && v > 0 && v < 500 ? v : null);

  if (Array.isArray(node)) {
    for (const item of node) {
      const r = findIndustryPer(item, depth + 1);
      if (r !== null) return r;
    }
    return null;
  }
  if (typeof node !== 'object') return null;

  // 1) 키 이름으로 직접 매칭
  for (const [k, v] of Object.entries(node)) {
    if (/^(same)?industry.*per$|^upjong.*per$|^sameupjongper$/i.test(k)) {
      const n = sane(toNum(v));
      if (n !== null) return n;
    }
  }
  // 2) 같은 객체 안에 '동일업종' 라벨이 있으면 그 객체의 숫자 값을 채택
  const labels = Object.values(node).filter((v) => typeof v === 'string');
  if (labels.some((s) => /동일\s*업종/.test(s))) {
    for (const [k, v] of Object.entries(node)) {
      if (/label|name|title|key|code|desc/i.test(k)) continue;
      const n = sane(toNum(v));
      if (n !== null) return n;
    }
  }
  // 3) 하위 탐색
  for (const v of Object.values(node)) {
    if (v && typeof v === 'object') {
      const r = findIndustryPer(v, depth + 1);
      if (r !== null) return r;
    }
  }
  return null;
}

async function fetchValuationInfoKR(code) {
  const out = { eps: null, bps: null, period: null, industryPer: null, ok: false };
  const toNum = (v) => parseFloat(String(v).replace(/[,배%\s]/g, ''));
  try {
    const data = await fetchJson(`https://m.stock.naver.com/api/stock/${code}/integration`);
    const infos = data.totalInfos || [];
    for (const info of infos) {
      const value = toNum(info.value);
      if (Number.isNaN(value)) continue;
      // per·pbr 값은 읽지 않는다 — 네이버가 실시간 현재가로 나눈 값이다(2026-12-28 확인)
      if (info.code === 'eps') { out.eps = value; out.period = info.valueDesc || null; }
      else if (info.code === 'bps') { out.bps = value; out.bpsPeriod = info.valueDesc || null; }
    }
    // [v3.4] 동일업종 PER 은 네이버 응답 구조가 버전마다 달라 특정 필드만 보면 놓칩니다.
    //  응답 전체를 훑어 '동일업종' 또는 industryPer 류 키를 가진 숫자를 찾습니다.
    out.industryPer = findIndustryPer(data);
    out.ok = true;
  } catch (e) {
    console.warn(`  [경고] ${code} 밸류에이션 수집 실패: ${e.message}`);
    noteFailure('valuation', code, e.message);
  }
  // 통합 API에 동일업종 PER이 없으면 데스크톱 종목 페이지 HTML에서 폴백 추출.
  // (네이버 데스크톱은 EUC-KR 이라 UTF-8로 읽으면 한글이 깨져 매칭 실패 → EUC-KR 디코드)
  if (out.industryPer === null) {
    try {
      const html = await fetchWithRetry(
        `https://finance.naver.com/item/main.naver?code=${code}`,
        async (res) => new TextDecoder('euc-kr').decode(Buffer.from(await res.arrayBuffer()))
      );
      // [v3.3] 숫자와 '배' 사이에 닫는 태그(</em> 등)가 끼어 있어 기존 정규식이 매칭되지 않았습니다.
      //  네이버 실제 마크업: <th>동일업종 PER</th> ... <em>10.55</em>배
      //  → 태그를 건너뛸 수 있게 (?:<\/[a-zA-Z]+>\s*)* 를 넣고, 그래도 안 되면 태그를 벗겨 재시도.
      const RE_IND_PER = /동일업종\s*PER[\s\S]{0,300}?(-?[\d,]+\.?\d*)\s*(?:<\/[a-zA-Z]+>\s*)*배/;
      let m = html.match(RE_IND_PER);
      if (!m) {
        const plain = html.replace(/<[^>]+>/g, ' ');
        m = plain.match(/동일업종\s*PER[\s\S]{0,120}?(-?[\d,]+\.?\d*)\s*배/);
      }
      if (m) {
        const v = toNum(m[1]);
        if (!Number.isNaN(v) && v > 0) out.industryPer = v;
      } else {
        noteFailure('industryPer', code, '동일업종 PER 패턴 불일치(네이버 마크업 변경 가능)');
      }
    } catch (e) {
      noteFailure('industryPer', code, e.message);
    }
  }
  return out;
}

// ---------- 수급: 한국 (외국인/기관 5일 추세) ----------

function netBuysToTrend(netBuys) {
  if (!netBuys || netBuys.length === 0) return null;
  const buyDays = netBuys.filter((v) => v > 0).length;
  const total = netBuys.reduce((a, b) => a + b, 0);
  if (buyDays === netBuys.length) return 'consistentBuy';
  if (buyDays === 0) return 'consistentSell';
  if (total > 0) return 'netBuy';
  if (total < 0) return 'netSell';
  return 'neutral';
}

async function fetchSupplyDemandKR(code, asOf) {
  try {
    const data = await fetchJson(`https://m.stock.naver.com/api/stock/${code}/trend?pageSize=20&page=1`);
    const rows = Array.isArray(data) ? data : data.trends || data.result || [];
    const num = (v) => {
      const n = Number(String(v ?? '').replace(/,/g, ''));
      return Number.isNaN(n) ? null : n;
    };
    // 일별 투자자 순매수(수량). naver는 최신→과거 순 → 과거→최신으로 뒤집어 시계열 저장.
    const flows = rows
      .map((r) => ({
        date: String(r.bizdate ?? r.localTradedAt ?? r.dt ?? '').replace(/[^0-9]/g, '').slice(0, 8),
        indiv: num(r.individualPureBuyQuant ?? r.individ_qty ?? r.indi_qty),
        foreign: num(r.foreignerPureBuyQuant ?? r.frgn_qty),
        org: num(r.organPureBuyQuant ?? r.orgn_qty),
      }))
      .filter((f) => f.date <= asOf) // 가격 기준일 뒤의 수급은 섞지 않는다
      .reverse();
    const recent5 = (k) => flows.slice(-5).map((f) => f[k]).filter((v) => v != null);
    return {
      foreignTrend5d: netBuysToTrend(recent5('foreign')),
      institutionTrend5d: netBuysToTrend(recent5('org')),
      flows,
    };
  } catch (e) {
    console.warn(`  [경고] ${code} 수급 수집 실패: ${e.message}`);
    noteFailure('supplyDemand', code, e.message);
    return { foreignTrend5d: null, institutionTrend5d: null, flows: [] };
  }
}

// ---------- 기준 지수: 시장별 기준 거래일 ----------

/** 하나라도 못 정하면 예외 → main 이 실패로 끝나고 아무것도 저장하지 않는다. */
async function fetchAsOf(now) {
  const out = {};
  for (const [board, sym] of Object.entries(PB.INDEX)) {
    out[board] = PB.marketAsOf(board, await fetchDailyCandlesYahoo(sym, 20), now);
    await sleep(INTRA_DELAY_MS);
  }
  if (out.KOSPI.date !== out.KOSDAQ.date) {
    throw new Error(`코스피(${out.KOSPI.date})와 코스닥(${out.KOSDAQ.date}) 지수의 기준일이 다르다`);
  }
  return out;
}

// ---------- 환율 (국면 판단용) ----------

async function fetchUsdKrw() {
  try {
    const data = await fetchJson(
      'https://m.stock.naver.com/front-api/marketIndex/prices?category=exchange&reutersCode=FX_USDKRW&page=1&pageSize=21'
    );
    const rows = data.result || [];
    if (rows.length === 0) return null;
    const parse = (v) => Number(String(v).replace(/,/g, ''));
    const latest = parse(rows[0].closePrice);
    const past = rows.length >= 21 ? parse(rows[rows.length - 1].closePrice) : null;
    return {
      usdKrwLevel: latest,
      usdKrw20dChangePct: past ? Math.round(((latest - past) / past) * 1000) / 10 : null,
    };
  } catch (e) {
    console.warn(`  [경고] 환율 수집 실패: ${e.message}`);
    noteFailure('fx', 'USDKRW', e.message);
    return null;
  }
}

// ---------- 업종 해석 ----------

function resolveSectorFor(t, fund, market) {
  if (market === 'US') {
    // [v3.3] fetch-fundamentals-us.py 가 yfinance industry → sector-map-us.json 으로
    // 해석해 넣어둔 sectorType 을 씁니다. 없으면(첫 실행 전) general + resolved:false
    // → 엔진이 unmappedSector 경고를 띄워 '조용한 오채점'을 막습니다.
    return {
      sectorType: fund.sectorType || 'general',
      sectorResolved: fund.sectorType ? fund.sectorResolved !== false : false,
    };
  }

  if (fund.sectorType) {
    return {
      sectorType: fund.sectorType,
      sectorResolved: fund.sectorResolved !== undefined ? fund.sectorResolved : true,
    };
  }
  try {
    const r = resolveSector({ ticker: t.code, name: t.name, sicCode: fund.sicCode });
    for (const w of r.warnings) console.warn(`  [업종] ${w.message}`);
    return { sectorType: r.sectorType, sectorResolved: r.resolved };
  } catch (e) {
    console.warn(`  [경고] ${t.code} 업종 해석 실패(general로 진행): ${e.message}`);
    noteFailure('sector', t.code, e.message);
    return { sectorType: 'general', sectorResolved: false };
  }
}

// ---------- 종목 1건 수집 ----------

/** ctx: { now, asOf, boards: 종목→KOSPI|KOSDAQ, quarters, adjustments } */
async function collectOne(t, fundamentals, ctx) {
  const market = t.market || 'KR';
  let fund = fundamentals.byTicker[t.code] || {};
  const board = market === 'US' ? 'US' : ctx.boards[t.code] && ctx.boards[t.code].market;
  const hold = (reason, detail) => {
    console.warn(`  [보류] ${t.code} ${reason}: ${detail}`);
    noteFailure(`held:${reason}`, t.code, detail);
    const sectorType = resolveSectorFor(t, fund, market).sectorType;
    return { ok: false, held: { ticker: t.code, name: t.name, market, sectorType, reason, detail } };
  };
  if (!PB.TZ[board]) return hold('market', '코스피·코스닥 구분을 모름(data/backfill/universe/a1a/current.jsonl)');
  const asOf = ctx.asOf[board].date;
  const today = PB.localDate(ctx.now, 'Asia/Seoul'); // 점수 산출일

  let basis;
  try {
    if (market === 'US') {
      basis = PB.confirmUS(await fetchDailyCandlesYahoo(t.code, CANDLE_FETCH), asOf);
    } else {
      const naver = await fetchDailyCandlesKR(t.code, CANDLE_FETCH);
      await sleep(INTRA_DELAY_MS);
      const yahoo = await fetchDailyCandlesYahoo(t.code + PB.SUFFIX[board], CANDLE_FETCH);
      basis = PB.confirmKR(naver, yahoo, asOf, ctx.adjustments[t.code]);
    }
  } catch (e) {
    return hold('fetch', e.message);
  }
  if (basis.status !== 'confirmed') return hold(basis.reason, basis.detail);
  const technical = computeTechnical(basis.candles);
  const candles = toCompactCandles(basis.candles); // [v3]
  const price = technical.currentPrice;

  let eps;
  let bps;
  let items; // 재무 항목별 공시 상태(PIT) — 가격 상태와 따로 적는다
  let observedAt;
  let industryPer = null; // [v3.3] KR 네이버 동일업종 PER
  let perRelative = null; // US 는 아래 US 분기에서, KR 은 if/else 뒤에서 채웁니다.
  let supplyDemand = { foreignTrend5d: null, institutionTrend5d: null };

  if (market === 'US') {
    // [v3.3] 분모는 fetch-fundamentals-us.py 가 월 1회 넣은 값. 받은 날(_asOf)이 산출일보다 늦으면 미래 정보다.
    eps = fund.epsTtm;
    bps = fund.bvps;
    items = PB.usPit(fund, (ctx.filings.us[t.code] || {}).items, asOf);
    observedAt = fund._asOf || null;
  } else {
    await sleep(INTRA_DELAY_MS);
    const v = await fetchValuationInfoKR(t.code);
    if (!v.ok) return hold('fetch', 'EPS·BPS 수집 실패');
    ({ eps, bps, industryPer } = v);
    observedAt = new Date().toISOString();
    const reports = ctx.filings.kr[t.code];
    const through = ctx.filings.krCheckedThrough;
    const q = PB.quarterPit(v.period, reports, asOf, through, today);
    if (v.bpsPeriod !== v.period) bps = null; // 서로 다른 분기의 값을 섞지 않는다
    const gotAnnual = (fund._asOf || ctx.filings.krValueAsOf[t.code] || ctx.filings.krValueAsOf.default).replace(/-/g, '');
    items = { ...(eps != null && { eps: q }), ...(bps != null && { bps: q }), ...PB.annualPit(fund, reports, asOf, through, gotAnnual) };
    await sleep(INTRA_DELAY_MS);
    supplyDemand = await fetchSupplyDemandKR(t.code, asOf);
  }
  // 한국은 공시일이 확인된 항목만 점수에 넣는다. 미국은 가격일 뒤 공시만 빼고, 미확인은 표시만 한다(추천 이력에는 안 남긴다).
  const unverified = Object.keys(items).filter((k) => items[k].status !== 'filed');
  const blocked = unverified.filter((k) => market === 'KR' || items[k].status === 'future');
  const usable = (...ks) => !ks.some((k) => blocked.includes(k));
  const finance = { verified: unverified.length === 0, unverified, observedAt, eps: eps ?? null, bps: bps ?? null,
    items: Object.fromEntries(Object.entries(items).map(([k, i]) => [k, [i.status, i.period, i.filed].filter(Boolean).join(' ')])) };
  if (blocked.length) {
    finance.raw = Object.fromEntries(blocked.filter((k) => fund[k] != null).map((k) => [k, fund[k]])); // 뺀 값의 원본
    fund = { ...fund, ...Object.fromEntries(blocked.map((k) => [k, null])) };
  }
  const per = usable('eps', 'epsTtm') ? PB.ratio(price, eps) : null; // 적자·결측은 null(음수 PER 은 '가장 싼 주식'으로 읽힌다)
  const pbr = usable('bps', 'bvps') ? PB.ratio(price, bps) : null;
  // 뺀 PER — 업종 중간값이 얼마나 움직였는지 재는 데만 쓴다
  const droppedPer = usable('eps') ? null : PB.ratio(price, eps);
  if (market === 'US' && per !== null && fund.sectorPer > 0) perRelative = Math.round((per / fund.sectorPer) * 100) / 100;

  // PER 업종평균 대비 배율.
  //  KR: main() 의 2패스(같은 업종의 확정 PER 중위값)가 채웁니다. 네이버 동일업종 PER 은 어느 날 가격·어느 보고서로 만든
  //      값인지 알 수 없어 점수에 쓰지 않고 industryPer 로 기록만 합니다. 재무 파일의 옛 perRelative 도 쓰지 않습니다.
  //  US: 위 US 분기에서 섹터 PER 중위값으로 이미 계산했습니다.
  const perRelativeSource = perRelative !== null ? 'sectorPer(US)' : null;

  const sector = resolveSectorFor(t, fund, market);

  return {
    ok: true,
    audit: basis.audit,
    droppedPer,
    stock: {
      ticker: t.code,
      name: t.name,
      market,
      fundamental: {
        roe: fund.roe,
        roeHistory5y: fund.roeHistory5y,
        debtRatio: fund.debtRatio,
        currentRatio: fund.currentRatio,
        operatingMarginTrend: fund.operatingMarginTrend,
        revenueGrowthYoY: fund.revenueGrowthYoY,
        buybackOrDividendHistory: fund.buybackOrDividendHistory,
        debtRatioRaw: fund.debtRatioRaw,
        sectorType: sector.sectorType,
        sectorResolved: sector.sectorResolved,
      },
      valuation: {
        perRelative,
        perRelativeSource, // [v3.4] sectorPer(US) | sectorMedian | null
        industryPer,
        pbr,
        per,
        epsGrowthRate: fund.epsGrowthRate,
        currentPrice: technical.currentPrice,
        finance, // {verified, unverified, items: {항목: '상태 기간 접수일'}, eps, bps} — 과거 점수를 재현할 때 이 값을 쓴다
      },
      technical: {
        maSignal: technical.maSignal,
        rsi: technical.rsi,
        macdSignal: technical.macdSignal,
        volumeConfirmed: technical.volumeConfirmed,
        priceDropPct: technical.priceDropPct,
        reboundVolumeConfirmed: technical.reboundVolumeConfirmed,
      },
      supplyDemand: {
        foreignTrend5d: supplyDemand.foreignTrend5d,
        institutionTrend5d: supplyDemand.institutionTrend5d,
        flows: supplyDemand.flows || [],
      },
      // [v3] 대시보드 스파크라인·차트용 일봉 시계열 (compact: d/o/h/l/c/v, 최근 CANDLE_KEEP일)
      candles,
      meta: {
        currentPrice: technical.currentPrice ?? null,
        lastDate: technical.lastDate ?? null,
        groups: t.groups || [],
        market,
        board,
        priceProvider: basis.provider,
        priceStatus: basis.status,
        fetchedAt: new Date().toISOString(),
      },
    },
  };
}

// ---------- [v3.4] perRelative 2패스: 같은 업종 PER 중위값 ----------

/**
 * 1패스에서 perRelative 를 못 만든 종목을, 같은 (시장 × sectorType) 그룹의 PER 중위값으로 채웁니다.
 *
 * 평균이 아니라 중위값을 쓰는 이유: PER 은 이익이 바닥일 때 수백 배로 튀어 평균을 오염시킵니다.
 * 표본 3종목 미만인 그룹은 '업종 평균'이라 부를 수 없어 산출하지 않습니다(결측 유지).
 * 적자 종목(PER 없음)은 분모 계산에서 자연히 빠집니다 — 이것이 이 지표의 알려진 한계입니다.
 */
function fillPerRelativeBySectorMedian(stocks, heldPers = []) {
  const groups = {};
  for (const s of stocks) {
    const per = s.valuation && s.valuation.per;
    if (typeof per === 'number' && per > 0) {
      const key = `${s.market}|${(s.fundamental && s.fundamental.sectorType) || 'general'}`;
      (groups[key] = groups[key] || []).push(per);
    }
  }

  const medianOf = (arr) => {
    if (arr.length < 3) return undefined;
    const v = arr.slice().sort((a, b) => a - b);
    const n = v.length;
    const med = n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
    return Math.round(med * 100) / 100;
  };
  const medians = {};
  for (const [key, arr] of Object.entries(groups)) if (medianOf(arr) !== undefined) medians[key] = medianOf(arr);
  // 보류 종목이 빠져 중간값이 움직이면 남은 종목 점수도 바뀐다. 직전 확정 PER 을 넣은 중간값으로도 재 둔다(점수에는 안 쓴다).
  const withHeld = { ...medians };
  for (const key of new Set(heldPers.map((h) => h.key))) {
    withHeld[key] = medianOf([...(groups[key] || []), ...heldPers.filter((h) => h.key === key).map((h) => h.per)]);
  }
  const alt = {}; // 종목 → 보류 종목까지 넣었을 때의 perRelative (달라지는 것만)

  let filled = 0;
  for (const s of stocks) {
    if (s.valuation.perRelative != null) continue;
    const per = s.valuation.per;
    const key = `${s.market}|${(s.fundamental && s.fundamental.sectorType) || 'general'}`;
    const med = medians[key];
    if (typeof per === 'number' && per > 0 && med > 0) {
      s.valuation.perRelative = Math.round((per / med) * 1000) / 1000;
      s.valuation.perRelativeSource = 'sectorMedian';
      filled++;
      if (withHeld[key] > 0 && withHeld[key] !== med) alt[s.ticker] = Math.round((per / withHeld[key]) * 1000) / 1000;
    }
  }
  return { medians, filled, alt };
}

/** 보류 종목의 직전 기록 PER — 업종 중간값이 얼마나 움직였는지 재는 데만 쓴다. */
function lastPers(held) {
  const dir = path.join(ROOT, 'docs', 'data', 'history');
  if (!held.length || !fs.existsSync(dir)) return [];
  const out = [];
  const want = new Map(held.map((h) => [h.ticker, h]));
  for (const f of fs.readdirSync(dir).filter((x) => x.endsWith('.json')).sort().reverse().slice(0, 10)) {
    if (!want.size) break;
    for (const s of JSON.parse(fs.readFileSync(path.join(dir, f), 'utf-8')).stocks) {
      const h = want.get(s.ticker);
      if (!h) continue;
      want.delete(s.ticker);
      const per = s.stockData.valuation.per;
      if (per > 0) out.push({ key: `${h.market}|${h.sectorType || 'general'}`, per });
    }
  }
  return out;
}

// ---------- 메인 ----------

async function main() {
  const watchlist = JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'watchlist.json'), 'utf-8'));
  const fundamentals = JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'fundamentals.json'), 'utf-8'));

  fs.mkdirSync(DATA_DIR, { recursive: true });

  const now = new Date(); // 기준 시각은 한 번만 정한다 — 수집이 자정을 넘겨도 모든 종목이 같은 기준
  const asOf = await fetchAsOf(now);
  console.log(`기준 거래일: 한국 ${asOf.KOSPI.date} · 미국 ${asOf.US.date} (${PB.BASIS_ID})`);
  const ctx = {
    now,
    asOf,
    boards: Object.fromEntries(
      fs.readFileSync(path.join(ROOT, 'data', 'backfill', 'universe', 'a1a', 'current.jsonl'), 'utf-8')
        .split('\n').filter(Boolean).map((l) => JSON.parse(l)).map((a) => [a.ticker, { market: a.market }])
    ),
    filings: JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'filing-dates.json'), 'utf-8')),
    adjustments: JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'price-adjustments.json'), 'utf-8')).byTicker,
  };

  if (!(ctx.filings.krCheckedThrough >= asOf.KOSPI.date)) { // 전 종목 재무가 미확인이 된다 — 재무 없는 점수를 저장하지 않는다
    throw new Error(`DART 접수 목록이 ${ctx.filings.krCheckedThrough} 까지만 확인됨(가격일 ${asOf.KOSPI.date}) — scripts/build-filing-dates.py --only kr 를 먼저 돌린다`);
  }

  const tickers = watchlist.tickers || [];
  const got = []; // 관심종목 순서 그대로: {stock, audit} 또는 {held}

  console.log(
    `수집 시작: ${tickers.length}종목 (딜레이 ${REQUEST_DELAY_MS}ms, 재시도 ${MAX_RETRIES}회, 일봉저장 ${CANDLE_KEEP}일)`
  );
  const startedAt = Date.now();

  for (let i = 0; i < tickers.length; i++) {
    const t = tickers[i];
    console.log(`[${i + 1}/${tickers.length}] ${t.name} (${t.code}, ${t.market || 'KR'})`);
    got.push(await collectOne(t, fundamentals, ctx));
    if (i < tickers.length - 1) await sleep(REQUEST_DELAY_MS);
  }

  const retry = got.map((r, i) => (r.held ? i : -1)).filter((i) => i >= 0);
  if (retry.length > 0) {
    console.log(`\n2차 재시도: ${retry.length}종목 (보류분)`);
    await sleep(3000);
    for (const i of retry) {
      const r = await collectOne(tickers[i], fundamentals, ctx);
      if (r.ok) console.log(`  ✓ ${tickers[i].code} 복구`);
      got[i] = r;
      await sleep(REQUEST_DELAY_MS * 2);
    }
  }
  const stocks = got.filter((r) => r.stock).map((r) => r.stock);
  const held = got.filter((r) => r.held).map((r) => r.held);
  for (const m of ['KR', 'US']) {
    const all = tickers.filter((t) => (t.market || 'KR') === m).length;
    const n = held.filter((h) => h.market === m).length;
    if (n > 0 && n >= all * PB.HELD_ABORT_RATIO) throw new Error(`${m} 보류 ${n}/${all}종목 — 제공처 장애로 보고 저장하지 않는다`);
  }

  // [v3.4] perRelative 2패스 — 1패스에서 못 채운 종목을 업종 PER 중위값으로 보완
  const dropped = got.filter((r) => r.droppedPer).map((r) => ({ key: `${r.stock.market}|${r.stock.fundamental.sectorType || 'general'}`, per: r.droppedPer }));
  const perRel = fillPerRelativeBySectorMedian(stocks, [...lastPers(held), ...dropped]);

  const fx = await fetchUsdKrw();

  const elapsed = Math.round((Date.now() - startedAt) / 1000);

  const sectorCount = {};
  const perRelSource = {};
  let unresolved = 0;
  let withCandles = 0;
  // [v3.3] 시장별 집계 — 미국 종목이 통째로 빠지는 사고를 로그에서 바로 보기 위한 것
  const byMarket = {};
  for (const s of stocks) {
    const st = (s.fundamental && s.fundamental.sectorType) || 'general';
    sectorCount[st] = (sectorCount[st] || 0) + 1;
    if (s.fundamental && s.fundamental.sectorResolved === false) unresolved++;
    const hasCandles = Array.isArray(s.candles) && s.candles.length > 0;
    if (hasCandles) withCandles++;
    const mk = s.market || 'KR';
    if (!byMarket[mk]) byMarket[mk] = { total: 0, candles: 0, per: 0, perRelative: 0 };
    byMarket[mk].total++;
    if (hasCandles) byMarket[mk].candles++;
    if (s.valuation && typeof s.valuation.per === 'number') byMarket[mk].per++;
    if (s.valuation && s.valuation.perRelative != null) byMarket[mk].perRelative++;
    const src = (s.valuation && s.valuation.perRelativeSource) || 'none';
    perRelSource[src] = (perRelSource[src] || 0) + 1;
  }

  const output = {
    collectedAt: new Date().toISOString(),
    priceBasis: {
      id: PB.BASIS_ID,
      runAt: now.toISOString(),
      asOf: { KOSPI: asOf.KOSPI.date, KOSDAQ: asOf.KOSDAQ.date, US: asOf.US.date },
      confirmed: stocks.length,
      held,
    },
    perRelativeAlt: perRel.alt,
    priceAudit: Object.fromEntries(got.filter((r) => r.audit && r.audit.length).map((r) => [r.stock.ticker, r.audit])),
    kospiClose: asOf.KOSPI.close,
    spxClose: asOf.US.close,
    fx,
    stocks,
    _diagnostics: {
      elapsedSec: elapsed,
      requested: tickers.length,
      collected: stocks.length,
      held: held.length,
      withCandles, // [v3] 시계열이 채워진 종목 수
      byMarket, // [v3.3] 시장별 일봉·PER 채움 현황
      perRelativeSource: perRelSource, // [v3.4] perRelative 를 무엇으로 만들었는지
      sectorPerMedian: perRel.medians, // [v3.4] 시장|업종별 PER 중위값 (표본 3 이상만)
      sectorPerFilled: perRel.filled,
      unresolvedSector: unresolved,
      sectorCount,
      failures: failures.slice(0, 50),
    },
  };
  fs.writeFileSync(INPUTS_PATH, JSON.stringify(output, null, 2), 'utf-8');

  console.log(`\n완료: ${stocks.length}개 종목 → data/inputs.json (${elapsed}초)`);
  const unv = (m) => stocks.filter((s) => s.market === m && !s.valuation.finance.verified).length;
  console.log(`재무 공시일 미확인 항목이 있는 종목: 한국 ${unv('KR')} · 미국 ${unv('US')}`);
  console.log(`일봉 시계열: ${withCandles}/${stocks.length}종목 저장`);
  for (const [mk, v] of Object.entries(byMarket)) {
    console.log(`  ${mk}: ${v.total}종목 / 일봉 ${v.candles} / PER ${v.per} / perRelative ${v.perRelative}`);
    if (v.candles === 0 && v.total > 0) console.log(`  ⚠ ${mk} 일봉이 전건 실패했습니다 — 아래 실패 요약 확인`);
    if (mk === 'US' && v.per === 0 && v.total > 0) {
      console.log('  ⚠ US PER이 하나도 없습니다 — fundamentals.json 에 epsTtm/bvps 가 비었을 가능성');
      console.log('    → Actions에서 fundamentals-us 워크플로를 먼저 실행하세요');
    }
  }
  console.log(`업종 분포: ${JSON.stringify(sectorCount)}`);
  console.log(`perRelative 산출: ${JSON.stringify(perRelSource)} (업종중위값 보완 ${perRel.filled}종목)`);
  console.log(`업종 PER 중위값: ${JSON.stringify(perRel.medians)}`);
  if (unresolved > 0) console.log(`⚠ 업종 미분류 ${unresolved}종목 — sector-map.json / sector-map-us.json 확인 필요`);
  if (failures.length > 0) {
    console.log(`⚠ 수집 경고 ${failures.length}건`);
    for (const f of failures.slice(0, 20)) console.log(`   ${f.scope} ${f.target}: ${f.message}`);
  }
}

module.exports = { collectOne, fetchAsOf, fillPerRelativeBySectorMedian, fetchDailyCandlesYahoo };

if (require.main === module) main().catch((e) => {
  console.error('수집 실패:', e);
  process.exit(1);
});
