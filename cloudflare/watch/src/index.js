// stock-watch — 관찰·관심 종목 1분 감시. **기록만 한다: 텔레그램 없음 · 주문 없음**(사용자 GO 2026-12-26, 5거래일 확인 뒤 알림을 켠다).
// 보유 종목 손절 알림(stock-alerts)과 프로그램을 나눈 이유: 무료 CPU 한도(10ms)를 넘으면 그 실행이 통째로 죽는다 — 여기서 죽어도 손절 알림은 산다.
// 쓰기: 1분에 KV 1건(하루 391). 태블릿 신호 약 290건과 합쳐 무료 1,000건/일 안이라 종목이 늘어도 쓰기는 안 는다.
import { marketOpen } from '../../alerts/src/core.js';
import { quotes } from '../../alerts/src/naver.js';

const FEED = 'https://wonithink-a11y.github.io/stock/data/watch-list.json';
export const MAX = 200, MOVE = 10, REF = '005930';     // REF: 매초 거래되는 종목 — 이 종목의 체결 시각으로 시세 지연을 잰다
const HITS = 50;                                       // metadata 1,024바이트 한도. 넘치면 x(전체 수)만 남는다

/** 관심 → 장부 → AI 반복 순, 같은 종목은 앞의 것만 */
export function merge(favs, feed) {
  const m = new Map();
  for (const x of [...favs, ...feed.filter((x) => x.g === 'book'), ...feed.filter((x) => x.g !== 'book')]) if (!m.has(x.c)) m.set(x.c, x);
  return [...m.values()].slice(0, MAX);
}

/** 지금 닿아 있는 것: S 손절 · T 목표 · U/D 전일 대비 ±10%. 거래정지·모르는 가격은 판정하지 않는다 */
export function hits(items, qs) {
  const by = new Map(qs.map((q) => [q.c, q])), out = [];
  for (const x of items) {
    const q = by.get(x.c);
    if (!q || q.halt || !(q.px > 0)) continue;
    if (x.s > 0 && q.px <= x.s) out.push(`${x.c}:S`); else if (x.t > 0 && q.px >= x.t) out.push(`${x.c}:T`);
    if (q.pct !== null && Math.abs(q.pct) >= MOVE) out.push(`${x.c}:${q.pct > 0 ? 'U' : 'D'}${Math.trunc(Math.abs(q.pct))}`);
  }
  return out;
}

export async function run(env, now) {
  if (!marketOpen('KR', now)) return null;
  const k = new Date(now.getTime() + 9 * 3600e3).toISOString(), key = `w:${k.slice(0, 10).replaceAll('-', '')}:${k.slice(11, 13)}${k.slice(14, 16)}`;
  const [feed, favs] = await Promise.all([
    fetch(FEED, { cf: { cacheTtl: 600 }, signal: AbortSignal.timeout(15000) }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
    env.ALERTS.get('favs').then((v) => JSON.parse(v || '[]')).catch(() => null)]);
  const items = merge(favs || [], (feed && feed.items) || []), meta = { n: items.length };
  if (!feed || !favs) meta.w = !feed ? 'feed' : 'favs';                          // 목록 하나를 못 읽은 분 — 나머지로 계속하되 남긴다
  try {
    const t0 = Date.now(), all = await quotes([...new Set([REF, ...items.map((x) => x.c)])]), ref = all.find((q) => q.c === REF), t1 = Date.now();
    if (!ref || new Date(ref.at + 9 * 3600e3).toISOString().slice(0, 10) !== k.slice(0, 10)) return null;      // 삼성전자가 오늘 체결이 없으면 휴장(또는 개장 직전)
    const want = new Set(items.map((x) => x.c)), qs = all.filter((q) => want.has(q.c)), h = hits(items, qs);
    Object.assign(meta, { g: qs.length, d: Math.max(0, Math.round((t1 - ref.at) / 1000)), ms: t1 - t0, x: h.length, h: h.slice(0, HITS).join(' ') });
  } catch (e) { meta.e = String(e.message || e).slice(0, 60); }
  await env.ALERTS.put(key, '', { metadata: meta, expirationTtl: 60 * 86400 });
  return meta;
}

export default { async scheduled(event, env, ctx) { ctx.waitUntil(run(env, new Date(event.scheduledTime))); } };
