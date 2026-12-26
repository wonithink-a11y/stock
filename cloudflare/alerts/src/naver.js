// 국내 시세·종목 자료(네이버 무료, 비공식) — 폰 관심종목과 1분 감시(cloudflare/watch)가 같이 쓴다. 주문 없음.
const UA = { 'User-Agent': 'Mozilla/5.0' };
export const CODE = /^[0-9A-Z]{6}$/;
export const n = (x) => { const v = x === null || x === undefined ? NaN : parseFloat(String(x).replace(/,/g, '')); return Number.isFinite(v) ? v : null; };   // '-' 는 0 이 아니라 모름
const get = async (u) => { const r = await fetch(u, { headers: UA, signal: AbortSignal.timeout(15000) }); if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); };

/** 여러 종목 현재가를 한 요청으로(400종목까지 확인, 2026-12-26). 없는 코드는 결과에서 빠진다 */
export async function quotes(codes) {
  if (!codes.length) return [];
  return ((await get(`https://polling.finance.naver.com/api/realtime/domestic/stock/${codes.join(',')}`)).datas || []).map((d) => ({
    c: d.itemCode, n: d.stockName, px: n(d.closePriceRaw), pct: n(d.fluctuationsRatioRaw), at: Date.parse(d.localTradedAt), open: d.marketStatus === 'OPEN', halt: !!d.tradeStopType && d.tradeStopType.name !== 'TRADING' }));
}

const ymd = (ms) => new Date(ms + 9 * 3600e3).toISOString().slice(0, 10).replaceAll('-', '');
/** 끝난 날의 일봉 [고, 저, 종, 시] — scripts/picks_paper.py bars_of 와 같은 창(150일)·같은 규칙(시가 0 = 정지일 제외, 15:40 전의 오늘 제외) */
export async function bars(code, now) {
  const raw = await get(`https://api.stock.naver.com/chart/domestic/item/${code}/day?startDateTime=${ymd(now - 150 * 864e5)}0000&endDateTime=${ymd(now)}2359`);
  const done = new Date(now + 9 * 3600e3).toISOString().slice(11, 16) >= '15:40', today = ymd(now);
  return raw.filter((b) => b.openPrice && (b.localDate < today || done)).map((b) => [b.highPrice, b.lowPrice, b.closePrice, b.openPrice]);
}
/** Wilder ATR — scripts/build-trade-levels.py atr_wilder 와 같다. 봉이 모자라면 null */
export function atr(bs, p = 14) {
  if (bs.length < p + 1) return null;
  const tr = bs.slice(1).map(([h, l], i) => Math.max(h - l, Math.abs(h - bs[i][2]), Math.abs(l - bs[i][2])));
  return tr.slice(p).reduce((v, x) => (v * (p - 1) + x) / p, tr.slice(0, p).reduce((a, b) => a + b, 0) / p);
}
/** 잠정 손절·목표(ATR14×3, 손절폭×1.5) — 장부·관찰 목록과 같은 식 */
export function levels(bs, px) {
  const a = atr(bs);
  return a && px - 3 * a > 0 ? { s: Math.round(px - 3 * a), t: Math.round(px + 4.5 * a) } : { s: null, t: null };
}

/** 종목 한 장: 시총·배수·52주·5일 수급·연간 실적 */
export async function facts(code) {
  const [j, f] = await Promise.all([get(`https://m.stock.naver.com/api/stock/${code}/integration`), get(`https://m.stock.naver.com/api/stock/${code}/finance/annual`).catch(() => ({}))]);
  const ti = Object.fromEntries((j.totalInfos || []).map((x) => [x.code, x.value])), deal = (j.dealTrendInfos || []).slice(0, 5), fi = f.financeInfo || {};
  const sum = (k) => { const v = deal.map((x) => n(x[k])); return v.length && !v.includes(null) ? v.reduce((a, b) => a + b, 0) : null; };
  const cell = (t, k) => n((((fi.rowList || []).find((r) => r.title === t) || { columns: {} }).columns[k] || {}).value);
  return { mcap: ti.marketValue, per: ti.per, pbr: ti.pbr, lo52: ti.lowPriceOf52Weeks, hi52: ti.highPriceOf52Weeks, foreign5: sum('foreignerPureBuyQuant'), inst5: sum('organPureBuyQuant'),
    fin: (fi.trTitleList || []).map((t) => ({ y: t.title.slice(0, 4) + (t.isConsensus === 'Y' ? ' 추정' : ''), sales: cell('매출액', t.key), op: cell('영업이익', t.key) })) };
}

/** 1분 감시 기록 — 키 w:YYYYMMDD:HHMM, 내용은 전부 metadata 에(목록 한 번으로 하루치를 읽는다). rows = [{t:'0931', ...meta}] */
export async function readDay(kv, day) {
  const r = await kv.list({ prefix: `w:${day}:`, limit: 1000 });
  return r.keys.map((k) => ({ t: k.name.slice(-4), ...k.metadata }));
}
const mins = (t) => +t.slice(0, 2) * 60 + +t.slice(2);
/** 하루 요약: 빠진 분·못 받은 시세·지연·종목마다 처음 닿은 시각. upto = 지금 'HHMM' */
export function summary(rows, upto = '1530') {
  const end = Math.min(mins(upto), 930), want = Math.max(0, end - 540 + 1), ok = rows.filter((r) => !r.e), first = {};
  for (const r of rows) for (const h of (r.h || '').split(' ').filter(Boolean)) { const [c, k] = h.split(':'), id = `${c}:${k[0]}`; first[id] ||= { c, k: k[0], v: k.slice(1), t: r.t }; }
  const d = ok.map((r) => r.d).filter((x) => x !== null && x !== undefined).sort((a, b) => a - b);
  return { minutes: want, recorded: rows.length, failed: rows.length - ok.length, short: ok.filter((r) => r.g < r.n).length, delayMid: d.length ? d[d.length >> 1] : null, delayMax: d.length ? d.at(-1) : null,
    last: rows.at(-1) || null, hits: Object.values(first), cut: rows.some((r) => r.x > (r.h || '').split(' ').filter(Boolean).length) };
}
