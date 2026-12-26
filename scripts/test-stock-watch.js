/** 1분 감시(cloudflare/watch)·관심종목 공용 함수(alerts/src/naver.js) 회귀. 네트워크 없음.
 *  핀하는 것: 기록만(텔레그램·주문 주소로 나가지 않는다) · 휴장·장 밖은 안 쓴다 · 실패한 분도 남는다 · 거래정지·모르는 값은 판정 안 함 · 한도 200 · 손절 식 = 파이썬 정본 */
const assert = require('assert'), path = require('path'), { pathToFileURL } = require('url'), { execFileSync } = require('child_process');
const load = (p) => import(pathToFileURL(path.join(__dirname, '..', 'cloudflare', p)).href);
(async () => {
  const W = await load('watch/src/index.js'), N = await load('alerts/src/naver.js');
  let n = 0; const ok = async (name, f) => { await f(); n++; };
  const MON = (hm) => new Date(`2026-12-28T${hm}:00+09:00`);
  const q = (c, px, pct = 0, o = {}) => ({ itemCode: c, stockName: c, closePriceRaw: String(px), fluctuationsRatioRaw: String(pct), localTradedAt: '2026-12-28T10:00:00+09:00', marketStatus: 'OPEN', tradeStopType: { name: 'TRADING' }, ...o });
  let puts, urls, feed, data, kv;
  const reset = () => { puts = []; urls = []; feed = { items: [{ c: '111111', g: 'ai', s: 90, t: 120 }, { c: '222222', g: 'book', s: 50, t: 80 }] }; data = [q('005930', 1), q('111111', 90), q('222222', 80, 10.5)]; kv = { favs: '[]' }; };
  const env = { ALERTS: { get: async (k) => kv[k] ?? null, put: async (...a) => { puts.push(a); } } };
  global.fetch = async (u) => { urls.push(String(u)); if (String(u).includes('watch-list')) return feed ? Response.json(feed) : new Response('', { status: 500 }); return data ? Response.json({ datas: data }) : new Response('', { status: 503 }); };

  await ok('장중 한 분: 기록 1건, 손절·목표·±10% 가 남고 밖으로는 시세 요청만', async () => {
    reset(); const m = await W.run(env, MON('10:00'));
    assert.strictEqual(puts.length, 1); assert.strictEqual(puts[0][0], 'w:20261228:1000'); assert.deepStrictEqual(puts[0][2].metadata, m);
    assert.deepStrictEqual([m.n, m.g, m.x], [2, 2, 3]); assert.strictEqual(m.h, '222222:T 222222:U10 111111:S');
    assert.ok(urls.every((u) => /watch-list\.json$|polling\.finance\.naver\.com/.test(u)), urls.join());
  });
  await ok('장 밖·주말·휴장(삼성전자 오늘 체결 없음)은 쓰지 않는다', async () => {
    reset(); await W.run(env, MON('08:59')); await W.run(env, MON('15:31')); await W.run(env, new Date('2026-12-27T10:00:00+09:00')); assert.strictEqual(urls.length, 0);
    data = [q('005930', 1, 0, { localTradedAt: '2026-12-24T15:30:00+09:00' })]; await W.run(env, MON('10:00')); assert.strictEqual(puts.length, 0);
  });
  await ok('시세 실패·목록 실패도 기록에 남는다', async () => {
    reset(); data = null; assert.match((await W.run(env, MON('10:00'))).e, /503/); assert.strictEqual(puts.length, 1);
    reset(); feed = null; kv.favs = JSON.stringify([{ c: '111111', s: 95, t: 200 }]); const m = await W.run(env, MON('10:00')); assert.deepStrictEqual([m.w, m.n, m.h], ['feed', 1, '111111:S']);
  });
  await ok('관심 → 장부 → AI 순, 중복은 관심 값, 200개에서 자른다', () => {
    const f = [{ c: '111111', g: 'ai' }, { c: '222222', g: 'book' }, ...Array.from({ length: 300 }, (_, i) => ({ c: 'A' + String(i).padStart(5, '0'), g: 'ai' }))];
    const m = W.merge([{ c: '111111', s: 1 }], f); assert.strictEqual(m.length, W.MAX); assert.deepStrictEqual(m.slice(0, 2).map((x) => x.c), ['111111', '222222']); assert.strictEqual(m[0].s, 1);
  });
  await ok('거래정지·가격 모름·손절 없음은 닿았다고 하지 않는다', () => {
    const it = [{ c: 'A', s: 90, t: 120 }], x = (o) => W.hits(it, [{ c: 'A', px: 80, pct: -20, halt: false, ...o }]);
    assert.deepStrictEqual(x({}), ['A:S', 'A:D20']); assert.deepStrictEqual(x({ halt: true }), []); assert.deepStrictEqual(x({ px: null }), []); assert.deepStrictEqual(x({ pct: null }), ['A:S']);
    assert.deepStrictEqual(W.hits([{ c: 'A', s: null, t: null }], [{ c: 'A', px: 80, pct: 0 }]), []); assert.strictEqual(N.n('-'), null); assert.strictEqual(N.n('1,234'), 1234);
  });
  await ok('기록이 많이 닿아도 metadata 1,024바이트를 안 넘는다', async () => {
    reset(); const cs = Array.from({ length: 200 }, (_, i) => 'A' + String(i).padStart(5, '0')); feed = { items: cs.map((c) => ({ c, g: 'ai', s: 90, t: 120 })) }; data = [q('005930', 1), ...cs.map((c) => q(c, 80, -29.9))];
    const m = await W.run(env, MON('10:00')); assert.strictEqual(m.x, 400); assert.ok(Buffer.byteLength(JSON.stringify(m)) < 1024, String(Buffer.byteLength(JSON.stringify(m))));
    assert.ok(N.summary([{ t: '1000', ...m }], '1000').cut);
  });
  await ok('하루 요약: 빠진 분·덜 받은 분·처음 닿은 시각', () => {
    const s = N.summary([{ t: '0900', n: 2, g: 2, d: 3, h: 'A:S', x: 1 }, { t: '0901', n: 2, g: 1, d: 9, h: 'A:S A:D11', x: 2 }, { t: '0903', e: 'HTTP 503' }], '0904');
    assert.deepStrictEqual([s.minutes, s.recorded, s.failed, s.short, s.delayMax, s.cut], [5, 3, 1, 1, 9, false]); assert.deepStrictEqual(s.hits, [{ c: 'A', k: 'S', v: '', t: '0900' }, { c: 'A', k: 'D', v: '11', t: '0901' }]);
    assert.strictEqual(N.summary([], '1700').minutes, 391); assert.strictEqual(N.summary([], '0800').minutes, 0);
  });
  await ok('손절·목표 = 파이썬 정본(picks_paper.levels)과 같다', () => {
    let s = 7; const r = () => (s = (s * 16807) % 2147483647) / 2147483647, b = []; let p = 10000;
    for (let i = 0; i < 60; i++) { const c = Math.round(p * (0.95 + r() * 0.1)), h = Math.round(Math.max(p, c) * (1 + r() * 0.03)), l = Math.round(Math.min(p, c) * (1 - r() * 0.03)); b.push([h, l, c]); p = c; }
    const py = JSON.parse(execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', 'import sys,json;sys.path.insert(0,"scripts");import picks_paper as p;b=json.load(sys.stdin);print(json.dumps(p.levels([("d",0,*x) for x in b],b[-1][2])))'], { input: JSON.stringify(b), cwd: path.join(__dirname, '..') }));
    assert.deepStrictEqual(N.levels(b, p), { s: Math.round(py[0]), t: Math.round(py[1]) }); assert.deepStrictEqual(N.levels(b.slice(0, 14), p), { s: null, t: null });
  });
  await ok('크론 요일은 숫자로 쓰지 않는다(Cloudflare 는 1 = 일요일이라 1-5 면 금요일이 빠진다)', () => {
    for (const w of ['alerts', 'watch']) for (const c of /crons = \[(.*)\]/.exec(require('fs').readFileSync(path.join(__dirname, '..', 'cloudflare', w, 'wrangler.toml'), 'utf8'))[1].match(/"[^"]+"/g)) assert.ok(/ (\*|MON-FRI)"$/.test(c), c);
  });
  console.log(`OK ${n}/${n}`);
})().catch((e) => { console.error(e); process.exit(1); });
