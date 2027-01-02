/**
 * collect.js (v3.4 - perRelative 자체 산출 + 미국 일봉 Yahoo 전환)
 *
 * 관심종목(한국+미국)의 시세·밸류에이션·기술지표·수급 데이터를 수집해
 * data/inputs.json 으로 저장합니다 (analyze.js의 입력).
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
 *     Yahoo chart API 는 무키·크럼 불필요. Stooq 는 폴백으로 남겨둡니다.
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
 *  [한국 KR] 일봉/현재가: fchart.stock.naver.com | PER/PBR·동일업종PER·수급: m.stock.naver.com
 *  [미국 US] 일봉/현재가: Yahoo chart API (폴백 stooq.com) | PER/PBR: 종가 ÷ epsTtm/bvps
 *  [공통]    재무: config/fundamentals.json
 *            (KR = fetch-fundamentals-kr.js 분기, US = fetch-fundamentals-us.py 월 1회)
 *
 * 설계 원칙: 수집 실패는 에러로 죽지 않고 해당 필드를 결측(null)으로 남깁니다.
 */

const fs = require('fs');
const path = require('path');
const { epsUsable } = require('../lib/priceAdjust');
const { resolveSector } = require('../lib/sectorResolver');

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

// Yahoo 는 지수 심볼 표기가 달라 매핑이 필요합니다(^spx → ^GSPC).
const US_SYMBOL_YAHOO = { '^spx': '^GSPC', '^SPX': '^GSPC', '^ndx': '^NDX', '^dji': '^DJI' };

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

// ---------- 일봉 수집: 미국 ----------
// [v3.3] 1차 Yahoo chart API, 2차 Stooq.

async function fetchDailyCandlesUSYahoo(ticker, count = 140) {
  const sym = US_SYMBOL_YAHOO[ticker] || ticker;
  const range = count > 250 ? '2y' : '1y';
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=${range}&interval=1d`;
  const json = await fetchWithRetry(url, (res) => res.json(), YAHOO_UA);
  const r = json && json.chart && json.chart.result && json.chart.result[0];
  if (!r || !Array.isArray(r.timestamp)) {
    const msg = (json && json.chart && json.chart.error && json.chart.error.description) || '응답 형식 이상';
    throw new Error(`Yahoo 일봉 실패: ${msg}`);
  }
  const q = (r.indicators && r.indicators.quote && r.indicators.quote[0]) || {};
  const pad = (n) => String(n).padStart(2, '0');
  const candles = [];
  for (let i = 0; i < r.timestamp.length; i++) {
    const c = q.close ? q.close[i] : null;
    if (c === null || c === undefined || Number.isNaN(c)) continue; // 거래정지·미확정 봉 제외
    const d = new Date(r.timestamp[i] * 1000);
    candles.push({
      // 미국장 개장시각(13:30/14:30 UTC)은 UTC 기준으로도 같은 날짜라 UTC 변환이 안전합니다.
      date: `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}`,
      open: q.open && q.open[i] != null ? q.open[i] : c,
      high: q.high && q.high[i] != null ? q.high[i] : c,
      low: q.low && q.low[i] != null ? q.low[i] : c,
      close: c,
      volume: q.volume && q.volume[i] != null ? q.volume[i] : 0,
    });
  }
  if (candles.length === 0) throw new Error(`Yahoo 일봉 데이터 없음: ${ticker}`);
  return candles.slice(-count); // 과거 → 최신 순
}

async function fetchDailyCandlesUSStooq(ticker, count = 140) {
  const symbol = ticker.startsWith('^') ? ticker : `${ticker.toLowerCase()}.us`;
  const url = `https://stooq.com/q/d/l/?s=${encodeURIComponent(symbol)}&i=d`;
  const csv = await fetchText(url);
  // 한도 초과를 '파싱 실패'로 뭉개지 않고 원인을 그대로 남깁니다.
  if (/exceeded|limit/i.test(csv.slice(0, 200))) throw new Error('Stooq 일일 다운로드 한도 초과(IP 차단)');
  const lines = csv.trim().split('\n');
  if (lines.length < 2 || !lines[0].startsWith('Date')) {
    throw new Error(`CSV 파싱 실패: ${ticker} (본문 앞부분: ${csv.slice(0, 60).replace(/\s+/g, ' ')})`);
  }
  const candles = lines
    .slice(1)
    .map((line) => {
      const [date, open, high, low, close, volume] = line.split(',');
      return {
        date: date.replace(/-/g, ''),
        open: Number(open),
        high: Number(high),
        low: Number(low),
        close: Number(close),
        volume: Number(volume) || 0,
      };
    })
    .filter((c) => !Number.isNaN(c.close));
  if (candles.length === 0) throw new Error(`일봉 데이터 없음: ${ticker}`);
  return candles.slice(-count); // 과거 → 최신 순
}

async function fetchDailyCandlesUS(ticker, count = 140) {
  try {
    return await fetchDailyCandlesUSYahoo(ticker, count);
  } catch (e) {
    console.warn(`  [경고] ${ticker} Yahoo 일봉 실패(${e.message}) → Stooq 폴백`);
    noteFailure('candlesYahoo', ticker, e.message);
    return await fetchDailyCandlesUSStooq(ticker, count);
  }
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
  const out = { per: null, pbr: null, industryPer: null, ok: false };
  const toNum = (v) => parseFloat(String(v).replace(/[,배%\s]/g, ''));
  try {
    const data = await fetchJson(`https://m.stock.naver.com/api/stock/${code}/integration`);
    const infos = data.totalInfos || [];
    for (const info of infos) {
      const value = toNum(info.value);
      if (Number.isNaN(value)) continue;
      if (info.code === 'per') out.per = value;
      else if (info.code === 'pbr') out.pbr = value;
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

async function fetchSupplyDemandKR(code) {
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

// ---------- 벤치마크 지수 ----------

async function fetchKospiClose() {
  try {
    const candles = await fetchDailyCandlesKR('KOSPI', 5);
    return candles[candles.length - 1].close;
  } catch (e) {
    console.warn(`  [경고] KOSPI 지수 수집 실패: ${e.message}`);
    noteFailure('index', 'KOSPI', e.message);
    return null;
  }
}

async function fetchSpxClose() {
  try {
    // '^spx' 는 US_SYMBOL_YAHOO 가 '^GSPC' 로 바꿔줍니다(Stooq 폴백에서는 '^spx' 그대로).
    const candles = await fetchDailyCandlesUS('^spx', 5);
    return candles[candles.length - 1].close;
  } catch (e) {
    console.warn(`  [경고] S&P500 지수 수집 실패: ${e.message}`);
    noteFailure('index', 'SPX', e.message);
    return null;
  }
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

async function collectOne(t, fundamentals, prevByTicker) {
  const market = t.market || 'KR';
  const fund = fundamentals.byTicker[t.code] || {};
  const prev = prevByTicker[t.code] || null;

  let technical = {};
  let candlesOk = false;
  let candles = []; // [v3] 저장용 compact 일봉 시계열
  try {
    const rawCandles =
      market === 'US'
        ? await fetchDailyCandlesUS(t.code, CANDLE_FETCH)
        : await fetchDailyCandlesKR(t.code, CANDLE_FETCH);
    technical = computeTechnical(rawCandles);
    candles = toCompactCandles(rawCandles); // [v3]
    candlesOk = true;
  } catch (e) {
    console.warn(`  [경고] ${t.code} 일봉 수집 실패: ${e.message}`);
    noteFailure('candles', t.code, e.message);
    // 폴백: 직전 실행 결과의 기술지표·시계열을 그대로 사용 (하루 사이 크게 변하지 않음)
    if (prev && prev.technical) {
      technical = {
        ...prev.technical,
        currentPrice: prev.meta && prev.meta.currentPrice,
        lastDate: prev.meta && prev.meta.lastDate,
      };
      console.warn(`  [폴백] ${t.code} 직전 일봉 데이터 사용 (${technical.lastDate})`);
    }
    if (prev && Array.isArray(prev.candles)) candles = prev.candles; // [v3] 시계열도 폴백
  }

  let per = null;
  let pbr = null;
  let industryPer = null; // [v3.3] KR 네이버 동일업종 PER. 선언 없이 쓰이던 암묵적 전역을 지역변수로.
  let perRelative = null; // US 는 아래 US 분기에서, KR 은 if/else 뒤에서 채웁니다.
  let supplyDemand = { foreignTrend5d: null, institutionTrend5d: null };

  if (market === 'US') {
    // [v3.3] 미국 PER/PBR 일일 재계산 (수동 입력 폐지)
    //  per = 종가/epsTtm,  pbr = 종가/bvps,  perRelative = per/sectorPer
    //  ↑ 세 분모는 fetch-fundamentals-us.py 가 월 1회 fundamentals.json 에 넣습니다.
    //  적자(epsTtm<=0)면 PER 을 만들지 않습니다 — 음수 PER 은 lowerIsBetter 규칙에서
    //  '가장 싼 주식'으로 오채점됩니다(결측이 오답보다 낫다).
    const round2 = (v) => Math.round(v * 100) / 100;
    const price = technical.currentPrice ?? null;
    if (epsUsable(price, fund.epsTtm, fund.per)) per = round2(price / fund.epsTtm);   // 분할 전 EPS 는 버리고 아래 폴백
    if (price && fund.bvps > 0) pbr = round2(price / fund.bvps);
    // 계산 불가 시 분기 스냅샷 값으로 폴백 (구버전 수동 입력값도 여기서 살아남습니다)
    if (per === null) per = fund.per ?? null;
    if (pbr === null) pbr = fund.pbr ?? null;
    if (per !== null && fund.sectorPer > 0) perRelative = round2(per / fund.sectorPer);
    // 수급: 미국은 KRX식 일별 수급 데이터가 없어 결측 유지 (criteria-us.json 에서 비중 0)
  } else {
    await sleep(INTRA_DELAY_MS);
    const valuationInfo = await fetchValuationInfoKR(t.code);
    per = valuationInfo.per;
    pbr = valuationInfo.pbr;
    industryPer = valuationInfo.industryPer;
    if (!valuationInfo.ok && prev && prev.valuation) {
      per = prev.valuation.per ?? null;
      pbr = prev.valuation.pbr ?? null;
    }
    await sleep(INTRA_DELAY_MS);
    supplyDemand = await fetchSupplyDemandKR(t.code);
  }

  // PER 업종평균 대비 배율.
  //  KR: 동일업종 PER을 받았으면 개별PER/업종PER, 없으면 재무파일 값 폴백
  //  US: 위 US 분기에서 섹터 PER 중위값으로 이미 계산했으므로 덮어쓰지 않습니다.
  //  둘 다 없으면 main() 의 2패스(같은 업종 PER 중위값)가 채웁니다.
  let perRelativeSource = perRelative !== null ? 'sectorPer(US)' : null;
  if (perRelative === null) {
    if (typeof per === 'number' && per > 0 && typeof industryPer === 'number' && industryPer > 0) {
      perRelative = Math.round((per / industryPer) * 1000) / 1000;
      perRelativeSource = 'naverIndustryPer';
    } else if (fund.perRelative != null) {
      perRelative = fund.perRelative;
      perRelativeSource = 'fundamentals';
    }
  }

  const sector = resolveSectorFor(t, fund, market);

  return {
    ok: candlesOk,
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
        perRelativeSource, // [v3.4] naverIndustryPer | sectorPer(US) | sectorMedian | fundamentals | null
        industryPer,
        pbr,
        per,
        epsGrowthRate: fund.epsGrowthRate,
        currentPrice: technical.currentPrice,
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
function fillPerRelativeBySectorMedian(stocks) {
  const groups = {};
  for (const s of stocks) {
    const per = s.valuation && s.valuation.per;
    if (typeof per === 'number' && per > 0) {
      const key = `${s.market}|${(s.fundamental && s.fundamental.sectorType) || 'general'}`;
      (groups[key] = groups[key] || []).push(per);
    }
  }

  const medians = {};
  for (const [key, arr] of Object.entries(groups)) {
    if (arr.length < 3) continue;
    const v = arr.slice().sort((a, b) => a - b);
    const n = v.length;
    const med = n % 2 ? v[(n - 1) / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
    medians[key] = Math.round(med * 100) / 100;
  }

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
    }
  }
  return { medians, filled };
}

// ---------- 메인 ----------

async function main() {
  const watchlist = JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'watchlist.json'), 'utf-8'));
  const fundamentals = JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'fundamentals.json'), 'utf-8'));

  fs.mkdirSync(DATA_DIR, { recursive: true });

  let prevByTicker = {};
  try {
    if (fs.existsSync(INPUTS_PATH)) {
      const prev = JSON.parse(fs.readFileSync(INPUTS_PATH, 'utf-8'));
      prevByTicker = Object.fromEntries((prev.stocks || []).map((s) => [s.ticker, s]));
    }
  } catch (e) {
    console.warn(`[경고] 직전 inputs.json 로드 실패(폴백 비활성): ${e.message}`);
  }

  const tickers = watchlist.tickers || [];
  const stocks = [];
  const retryQueue = [];

  console.log(
    `수집 시작: ${tickers.length}종목 (딜레이 ${REQUEST_DELAY_MS}ms, 재시도 ${MAX_RETRIES}회, 일봉저장 ${CANDLE_KEEP}일)`
  );
  const startedAt = Date.now();

  for (let i = 0; i < tickers.length; i++) {
    const t = tickers[i];
    console.log(`[${i + 1}/${tickers.length}] ${t.name} (${t.code}, ${t.market || 'KR'})`);
    const r = await collectOne(t, fundamentals, prevByTicker);
    stocks.push(r.stock);
    if (!r.ok) retryQueue.push({ index: stocks.length - 1, ticker: t });
    if (i < tickers.length - 1) await sleep(REQUEST_DELAY_MS);
  }

  if (retryQueue.length > 0) {
    console.log(`\n2차 재시도: ${retryQueue.length}종목 (일봉 실패분)`);
    await sleep(3000);
    for (const { index, ticker } of retryQueue) {
      console.log(`  재시도: ${ticker.name} (${ticker.code})`);
      const r = await collectOne(ticker, fundamentals, prevByTicker);
      if (r.ok) {
        stocks[index] = r.stock;
        console.log(`  ✓ ${ticker.code} 복구`);
      }
      await sleep(REQUEST_DELAY_MS * 2);
    }
  }

  // [v3.4] perRelative 2패스 — 1패스에서 못 채운 종목을 업종 PER 중위값으로 보완
  const perRel = fillPerRelativeBySectorMedian(stocks);

  const kospiClose = await fetchKospiClose();
  await sleep(INTRA_DELAY_MS);
  const spxClose = await fetchSpxClose();
  await sleep(INTRA_DELAY_MS);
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
    kospiClose,
    spxClose,
    fx,
    stocks,
    _diagnostics: {
      elapsedSec: elapsed,
      requested: tickers.length,
      collected: stocks.length,
      candleFailures: retryQueue.length,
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

main().catch((e) => {
  console.error('수집 실패:', e);
  process.exit(1);
});
