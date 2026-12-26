// 폰 페이지(/app) 시험 — 등록·지문 로그인·위조 거부·요청이 태블릿까지 갔다 오는 길. KV 는 Map, 지문은 소프트웨어 열쇠.   node cloudflare/alerts/test/phone.mjs
import assert from 'node:assert/strict';
import { webcrypto as wc, createHash, createSign, generateKeyPairSync } from 'node:crypto';
import worker from '../src/index.js';
import { addCmd, argOk, pending } from '../src/phone.js';
import { clientData, view } from '../src/phone-ui.js';

let n = 0; const t = async (name, f) => { await f(); n++; };
const kv = new Map(), O = 'https://stock-alerts.wonithink.workers.dev'; let puts = 0, sent = [];
const env = { ALERTS: { get: async (k) => kv.get(k) ?? null, put: async (k, v) => { puts++; kv.set(k, v); }, delete: async (k) => { kv.delete(k); } }, TELEGRAM_BOT_TOKEN: 'tok', TELEGRAM_CHAT_ID: '111', TELEGRAM_TRADE_CHAT_ID: '222', ADMIN_KEY: 'adminkey', ENROLL: 'on' };
globalThis.fetch = async (url, init) => { if (String(url).includes('telegram')) { sent.push(JSON.parse(init.body)); return Response.json({ ok: true }); } return new Response('', { status: 500 }); };
const b64u = (b) => Buffer.from(b).toString('base64url'), sha = (b) => createHash('sha256').update(b).digest();
const req = (p, method = 'GET', body, headers = {}) => worker.fetch(new Request(O + p, { method, headers, body: body === undefined ? undefined : typeof body === 'string' ? body : JSON.stringify(body) }), env);
const adm = (p, m = 'GET', b) => req(p, m, b, { Authorization: 'Bearer adminkey' });
const newKey = () => { const k = generateKeyPairSync('ec', { namedCurve: 'P-256' }); return { ...k, id: b64u(wc.getRandomValues(new Uint8Array(16))), spki: b64u(k.publicKey.export({ type: 'spki', format: 'der' })) }; };
function assertion(key, ch, o = {}) {                                                       // 폰의 지문 칩이 하는 일
  const cd = Buffer.from(JSON.stringify({ type: o.type || 'webauthn.get', challenge: b64u(ch), origin: o.origin || O }));
  const ad = Buffer.concat([sha(o.rp || new URL(O).hostname), Buffer.from([o.flags ?? 5, 0, 0, 0, 0])]);
  return { id: key.id, authData: b64u(ad), clientData: b64u(cd), sig: b64u(createSign('SHA256').update(Buffer.concat([ad, sha(cd)])).sign(key.privateKey)) };
}
async function act(key, op, id = '', o = {}) {
  const c = await (await req('/app/ch', 'POST', { op, id })).json();
  return req('/app/do', 'POST', { op: o.op || op, id: o.id ?? id, t: c.t + (o.dt || 0), cred: assertion(key, c.ch, o) });
}
const invite = async () => { sent = []; const r = await (await adm('/app/invite', 'POST')).text(); assert.ok(!r.includes('s=')); return Object.fromEntries(new URLSearchParams(sent[0].text.split('#')[1])); };
const phone = newKey(), APP = { auto: 'off', killed: false, server: true, plans: [], done: [], acked: [], last: null };

await t('등록: 텔레그램 링크로만, 한 번만, 만료·위조 거부', async () => {
  assert.equal((await req('/app/invite', 'POST')).status, 404);                               // 관리 키 없으면 링크를 못 만든다
  const q = await invite(), body = { ...q, id: phone.id, spki: phone.spki };
  assert.equal(sent[0].chat_id, '111');
  assert.equal((await req('/app/enroll', 'POST', { ...body, s: '0'.repeat(64) })).status, 403);
  assert.equal((await req('/app/enroll', 'POST', { ...body, x: String(+q.x + 1) })).status, 403);
  assert.equal((await req('/app/enroll', 'POST', { ...body, spki: 'AAAA' })).status, 400);
  assert.equal(kv.has('app_keys'), false);
  assert.equal((await req('/app/enroll', 'POST', body)).status, 200);
  assert.match(sent.at(-1).text, /새 기기가 등록/);
  assert.equal((await req('/app/enroll', 'POST', { ...body, id: newKey().id })).status, 403);  // 같은 링크 재사용
  const real = Date.now; const q2 = await invite(); Date.now = () => real() + 25 * 3600e3;
  assert.equal((await req('/app/enroll', 'POST', { ...q2, id: newKey().id, spki: phone.spki })).status, 403); Date.now = real;
});

await t('등록 잠금: 관리 키로 만든 올바른 링크도 거부, 설정이 없으면 잠김, 배포 설정은 off', async () => {
  const q = await invite(), k = newKey(), before = kv.get('app_keys');
  for (const v of ['off', undefined, '']) {
    env.ENROLL = v; sent = [];
    assert.equal((await req('/app/enroll', 'POST', { ...q, id: k.id, spki: k.spki })).status, 403);
    assert.equal((await req('/app/enroll')).status, 403); assert.equal((await adm('/app/invite', 'POST')).status, 403); assert.equal(sent.length, 0);
  }
  env.ENROLL = 'on'; assert.equal(kv.get('app_keys'), before);
  assert.match((await import('node:fs')).readFileSync(new URL('../wrangler.toml', import.meta.url), 'utf8'), /^ENROLL = "off"$/m);
});

let cookie = '';
await t('로그인: 등록한 지문만 열린다. 로그인 전에는 상태가 안 보인다', async () => {
  await adm('/hb', 'POST', { app: { ...APP, plans: [{ id: 'p1', sym: '005930', name: '<b>삼성', status: 'wait', ko: '대기', low: 1, high: 2, stop: 1, target: 3, qty: 1, until: '2099-12-31' }] } });
  const out = await (await req('/app')).text(); assert.match(out, /지문으로 로그인/); assert.ok(!out.includes('삼성'));
  const r = await act(phone, 'login'); assert.equal(r.status, 200);
  cookie = r.headers.get('Set-Cookie'); assert.match(cookie, /Secure; HttpOnly; SameSite=Lax/); cookie = cookie.split(';')[0];
  const page = await req('/app', 'GET', undefined, { Cookie: cookie }), h = await page.text();
  assert.ok(h.includes('&lt;b&gt;삼성') && !h.includes('<b>삼성')); assert.match(page.headers.get('Content-Security-Policy'), /default-src 'none'/);
  for (const bad of [cookie.replace(/.$/, (c) => (c === '0' ? '1' : '0')), cookie.replace(/=(\d+)/, (_, x) => `=${+x + 1}`)]) assert.match(await (await req('/app', 'GET', undefined, { Cookie: bad })).text(), /지문으로 로그인/);
});

await t('조작 거부: 남의 열쇠·다른 사이트·지문 확인 없음·요청 바꿔치기·늦은 요청. 실패는 KV 에 안 쓴다', async () => {
  puts = 0; const stranger = newKey();
  for (const [k, o] of [[stranger, {}], [{ ...stranger, id: phone.id }, {}], [phone, { origin: 'https://evil.test' }], [phone, { rp: 'evil.test' }], [phone, { flags: 1 }], [phone, { type: 'webauthn.create' }], [phone, { op: 'on' }], [phone, { dt: 1 }], [phone, { dt: -4 * 60e3 }]]) assert.equal((await act(k, 'off', '', o)).status, 403, JSON.stringify(o));
  assert.equal((await act(phone, 'cancel', 'p1', { id: 'p2' })).status, 403);
  assert.equal((await req('/app/do', 'POST', { op: 'on', t: Date.now(), cred: null })).status, 403);
  for (const b of ['{', { op: 'live' }, { op: 'constructor' }, { op: 'new', id: '{}' }, { op: 'cancel', id: '../x' }, { op: 'on', id: 'x' }]) assert.equal((await req('/app/ch', 'POST', b)).status, 400);
  assert.equal((await req('/app/do', 'POST', 'x'.repeat(9000))).status, 413);
  assert.equal((await req('/app/do', 'POST', { op: 'on' }, { Cookie: cookie })).status, 403);  // 로그인 쿠키만으로는 조작 못 한다
  assert.equal(puts, 0); assert.equal(kv.has('app_cmd'), false);
});

await t('켜기 요청 → 태블릿이 가져감 → 처리 보고 → 사라지고 매매방에 한 번 알림', async () => {
  assert.equal((await act(phone, 'on')).status, 200);
  let r = await (await adm('/kill')).json(); assert.deepEqual([r.kill, r.cmds.length, r.cmds[0].op], [null, 1, 'on']);
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /켜기 요청을 보냈습니다[\s\S]*자동매매 끄기/);
  const c = r.cmds[0].n, app = { ...APP, auto: 'execute', acked: [c], last: { n: c, text: '자동매매를 켰습니다(모의)' } };
  sent = []; await adm('/hb', 'POST', { app }); await adm('/hb', 'POST', { app });
  assert.equal(sent.length, 1); assert.equal(sent[0].chat_id, '222');
  assert.deepEqual((await (await adm('/kill')).json()).cmds, []);
  assert.equal((await req('/kill')).status, 404); assert.equal((await req('/hb', 'POST', { app })).status, 404);
});

await t('본문 없는 하트비트(옛 태블릿)도 그대로 받고, /stops 는 신호 시각만 준다', async () => {
  assert.equal((await adm('/hb', 'POST')).status, 200); assert.equal((await adm('/hb', 'POST', '{깨짐')).status, 200);
  assert.deepEqual(Object.keys((await (await adm('/stops')).json()).hb), ['t']);
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /상태 없음/);
});

await t('목록·화면: 켜기·끄기는 마지막 하나, 묵은 신호는 켜짐으로 말하지 않는다', async () => {
  let l = addCmd(addCmd(addCmd([], 'on', '', 5), 'cancel', 'a', 5), 'off', '', 5);
  assert.deepEqual(l.map((c) => [c.n, c.op]), [[6, 'cancel'], [7, 'off']]);
  assert.deepEqual(pending(l, { t: 0, app: { acked: [7] } }).map((c) => c.op), ['cancel']);
  const e = (x) => String(x), on = { ...APP, auto: 'execute' }, now = 1e12;
  assert.match(view({ t: now, app: on }, [], now, e), /ok">켜짐</); assert.match(view({ t: now - 13 * 60e3, app: on }, [], now, e), /응답 없음/);
  assert.ok(!view({ t: now - 13 * 60e3, app: APP }, [], now, e).includes('data-op="on"'));     // 태블릿이 죽었으면 켜기를 안 준다
  assert.match(view({ t: now, app: { ...on, server: false } }, [], now, e), /점검 멈춤/);
  assert.ok(!view({ t: now, app: { ...APP, killed: true } }, [], now, e).includes('data-op="on"'));
  assert.match(view({ t: now, app: { ...on, plans: [{ id: 'a', status: 'held', ko: '보유' }] } }, [], now, e), /보유 중 1건의 손절/);
});

await t('요청 모양: 새 계획·관망·기각·청산은 정해진 칸만, 내용은 서명에 묶인다', async () => {
  const S = 'cand:20261224:CR-1.0:000660', P = { symbol: '000660', entryLow: '100', entryHigh: '101', stop: '95', target: '115', riskPct: '1', validDays: '5' }, J = JSON.stringify;
  for (const [op, arg, want] of [['new', J(P), true], ['new', J({ ...P, sig: S, thesis: '<b>' }), true], ['new', J({ ...P, qty: '999' }), false], ['new', J({ ...P, stop: '-1' }), false], ['new', J({ ...P, stop: 95 }), false], ['new', J({ ...P, symbol: '../x' }), false], ['new', '[]', false], ['new', 'null', false], ['new', '', false],
    ['watch', J({ sig: S, note: '메모' }), true], ['watch', J({ sig: 'x' }), false], ['unwatch', J({ sig: S }), true], ['reject', J({ sig: S, reason: 'chart' }), true], ['reject', J({ sig: S, reason: 'constructor' }), false], ['close', '261228-091000', true], ['close', '', false], ['kill', '', true], ['resume', 'x', false], ['live', '', false]]) assert.equal(argOk(op, arg), want, `${op} ${arg}`);
  assert.equal((await act(phone, 'new', J(P), { id: J({ ...P, stop: '1' }) })).status, 403);          // 지문을 댄 내용과 다른 손절가
  assert.equal((await act(phone, 'new', J(P))).status, 200);
  const c = (await (await adm('/kill')).json()).cmds; assert.deepEqual([c.at(-1).op, JSON.parse(c.at(-1).id).stop], ['new', '95']);     // 앞 시험이 남긴 끄기도 같이 있다
  await adm('/hb', 'POST', { app: { ...APP, acked: c.map((x) => x.n) } });
});

await t('긴급 정지: 원격 킬 길로 가고, 아직 안 간 켜기·해제는 지운다. 해제는 지문 요청으로만', async () => {
  await act(phone, 'on'); await act(phone, 'resume'); sent = [];
  assert.equal((await act(phone, 'kill')).status, 200);
  const r = await (await adm('/kill')).json(); assert.ok(r.kill.t); assert.deepEqual(r.cmds, []); assert.match(sent[0].text, /긴급 정지 요청/);
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /긴급 정지 요청을 보냈습니다/);
  await adm('/kill/ack', 'POST'); await adm('/hb', 'POST', { app: { ...APP, v: 2, killed: true } });
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /data-op="resume"/);
  await act(phone, 'resume'); assert.equal((await (await adm('/kill')).json()).cmds[0].op, 'resume');
  await adm('/hb', 'POST', { app: APP });
});

await t('화면: 청산·보유 손익·주문·관문이 보이고 태블릿이 보낸 글자는 그대로 실행되지 않는다', async () => {
  const x = '<img src=x onerror=1>', a = { ...APP, v: 2, auto: 'execute', gates: [{ ko: '낙폭', cur: 16, max: 15 }, { ko: '변동성', cur: null, max: 60 }], pos: [{ sym: '000660', name: x, qty: 10, avg: 1000, px: 900 }], posAt: '12-28 09:10', watch: [{ sym: '1', name: x, sig: 's"', at: '12-28', note: x }],
    orders: [{ at: '12-28 09:10', side: 'BUY', name: x, qty: 3, px: null, st: '접수', why: x }], plans: [{ id: 'p1', status: 'held', ko: '보유', name: x, qty: 10, held: 5, half: true }, { id: 'p2', status: 'held', ko: '보유', close: true, qty: 1 }], done: [{ name: x, R: -1.2, why: x }], allow: ['</script>'], limits: {} };
  kv.set('hb', JSON.stringify({ t: Date.now(), app: a }));
  const h = await (await req('/app', 'GET', undefined, { Cookie: cookie })).text();
  assert.ok(!h.includes('<img')); assert.ok(!h.includes('["</script>')); assert.match(h, /−1,000원 \(−10\.0%\)/); assert.match(h, /class="bad">16\.0%/); assert.match(h, /아직 안 잼/); assert.match(h, /−1\.20R/);
  assert.match(h, /data-op="close" data-id="p1"/); assert.ok(!h.includes('data-op="close" data-id="p2"')); assert.match(h, /보유 5\/10주 · 절반 팖/);
  const old = view({ t: Date.now(), app: APP }, [], Date.now(), (s) => String(s)); assert.match(old, /업데이트하면/); assert.ok(!old.includes('id="plan"'));       // 옛 태블릿이면 새 기능을 안 보인다
  assert.deepEqual(clientData(APP).allow, []);
});

await t('앱 안 브라우저(텔레그램 등)에서는 크롬으로 열라고 안내한다', async () => {
  const js = /<script nonce="[^"]+">([\s\S]*)<\/script><\/body>/.exec(await (await req('/app/enroll')).text())[1];
  for (const [ua, err, want] of [['Android 16; wv) Chrome/140', null, /크롬/], ['Android 16) Chrome/140', null, /^$/], ['Android 16) Chrome/140', 'NotSupportedError', /크롬/], ['Android 16) Chrome/140', 'NotAllowedError', /취소/]]) {
    const m = { textContent: '' }; let click;
    const b = { id: 'enroll', dataset: {}, disabled: false }, doc = { querySelector: (s) => (s === '#msg' ? m : null), querySelectorAll: () => [], body: { dataset: {} }, addEventListener: (_, f) => { click = f; } };
    new Function('document', 'navigator', 'window', 'location', 'setInterval', js)(doc, { userAgent: ua, credentials: { create: async () => { throw Object.assign(new Error('x'), { name: err }); } } }, { PublicKeyCredential: 1 }, { hash: '#x=1', hostname: 'h' }, () => {});
    if (err) { click({ target: { closest: () => b } }); await new Promise((r) => setTimeout(r, 5)); }
    assert.match(m.textContent, want);
  }
});

await t('관심종목: 지문으로 넣고 빼기, 없는 코드는 거부, 로그인 없이는 안 보인다. 태블릿 요청에는 안 섞인다', async () => {
  const old = globalThis.fetch, day = (i) => ({ localDate: `202611${String(i).padStart(2, '0')}`, openPrice: 100, highPrice: 101, lowPrice: 99, closePrice: 100 });
  globalThis.fetch = async (u, i) => (String(u).includes('polling.finance') ? Response.json({ datas: String(u).split('/').pop().split(',').filter((c) => c !== '999999').map((c) => ({ itemCode: c, stockName: '<b>' + c, closePriceRaw: '100', fluctuationsRatioRaw: '1.5', localTradedAt: '2026-12-24T15:30:00+09:00' })) })
    : String(u).includes('/chart/') ? Response.json(Array.from({ length: 20 }, (_, k) => day(k + 1))) : old(u, i));
  env.ALERTS.list = async ({ prefix }) => ({ keys: [...kv.keys()].filter((k) => k.startsWith(prefix)).map((name) => ({ name, metadata: {} })) });
  const cmds = kv.get('app_cmd'), get = (p, c = cookie) => req(p, 'GET', undefined, { Cookie: c });
  assert.equal((await act(phone, 'fav', '005930,0156T0')).status, 200);
  let f = JSON.parse(kv.get('favs')); assert.deepEqual(f.map((x) => [x.c, x.px, x.s, x.t]), [['005930', 100, 94, 109], ['0156T0', 100, 94, 109]]);
  assert.equal((await act(phone, 'fav', '005930')).status, 200); assert.equal(JSON.parse(kv.get('favs')).length, 2);                          // 같은 종목을 또 넣어도 기준값은 그대로
  const r = await act(phone, 'fav', '000660,999999'); assert.equal(r.status, 400); assert.match((await r.json()).error, /999999/); assert.equal(JSON.parse(kv.get('favs')).length, 2);
  for (const x of ['', '12345', '005930,', '../../etc', '005930;1']) assert.equal(argOk('fav', x), false); assert.equal(argOk('fav', Array(21).fill('005930').join(',')), false);
  assert.equal((await get('/app/fav', '')).status, 401); assert.equal((await get('/app/stock?c=005930', '')).status, 401); assert.equal((await get('/app/stock?c=../x')).status, 400);
  const j = await (await get('/app/fav')).json(); assert.deepEqual([j.favs[0].px, j.favs[0].pct, j.favs[0].base, j.day], [100, 1.5, 100, null]);
  assert.equal((await act(phone, 'unfav', '005930')).status, 200); assert.deepEqual(JSON.parse(kv.get('favs')).map((x) => x.c), ['0156T0']);
  assert.equal(kv.get('app_cmd'), cmds); assert.equal((await req('/watch')).status, 404);
  for (const v of [view(null, [], Date.now(), String), view({ t: Date.now(), app: { ...APP, v: 2 } }, [], Date.now(), String)]) assert.match(v, /id="books"/);
  assert.match(view(null, [], Date.now(), String), /data-go="fav"/);                                                                            // 태블릿이 없어도 관심 탭은 있다
  globalThis.fetch = old;
});

await t('폰 분실: 등록을 지우면 로그인돼 있던 화면도 닫힌다', async () => {
  assert.equal((await req('/app/keys', 'DELETE')).status, 404);
  await adm('/app/keys', 'DELETE');
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /지문으로 로그인/); assert.equal((await act(phone, 'on')).status, 403);
});
await t('규칙 탭: 모의까지만 켠다. 같은 규칙은 마지막 요청만 남고, 긴급 정지는 기다리던 켜기를 지운다', async () => {
  for (const [x, ok] of [['rule-pbr:execute', true], ['rule-pbr:dry', true], ['rule-pbr:live', false], ['plans:execute', false], ['rule-pbr', false], ['rule-<b>:off', false]]) assert.equal(argOk('rule', x), ok, x);
  let l = addCmd([], 'rule', 'rule-pbr:execute', 10); l = addCmd(l, 'rule', 'rule-b:dry', 11); l = addCmd(l, 'on', '', 12); l = addCmd(l, 'rule', 'rule-pbr:off', 13);
  assert.deepEqual(l.map((c) => c.op + c.id), ['rulerule-b:dry', 'on', 'rulerule-pbr:off']);
  const rule = { id: 'rule-pbr', ko: 'PBR 결합', about: 'x', auto: 'execute', killed: false, cap: 1e7, day: '2027-01-04', started: true, ret: -1.234, cash: 1, why: '', items: [{ n: '<i>가', qty: 3, avg: 100, px: 90, why: '팔 예정' }, { n: '나', qty: null, avg: null, px: null, why: '살 예정' }] };
  const esc = (s) => String(s).replace(/</g, '&lt;'), v = (r, c = [], o = {}) => view({ t: Date.now(), app: { ...APP, v: 2, rules: r && [{ ...rule, ...r }], ...o } }, c, Date.now(), esc);
  const h = v({}); assert.ok(h.includes('&lt;i>가') && !h.includes('<i>가') && h.includes('−1.23%') && h.includes('−10.0%') && h.includes('보유 1종목의 교체와 매도도'));
  assert.match(h, /data-id="rule-pbr:execute" aria-pressed="true" disabled/); assert.match(h, /<button type="button" disabled>실계좌/); assert.ok(!h.includes(':live'));
  assert.match(v({ auto: 'off' }, [], { killed: true }), /rule-pbr:execute" aria-pressed="false" disabled/);
  assert.match(v({ auto: 'off' }, [{ n: 1, op: 'rule', id: 'rule-pbr:execute' }]), /바꾸는 요청을 보냈습니다/);
  assert.match(v(null), /업데이트하면 보입니다/);
  kv.set('app_keys', JSON.stringify([{ id: phone.id, spki: phone.spki }])); kv.set('app_cmd', '[]'); await adm('/hb', 'POST', { app: { ...APP } });
  assert.equal((await act(phone, 'rule', 'rule-pbr:execute')).status, 200); assert.match(kv.get('app_cmd'), /rule-pbr:execute/);
  assert.equal((await act(phone, 'kill')).status, 200); assert.ok(!kv.get('app_cmd').includes('rule-pbr'));
});

await t('매수 수량: 폰이 보여 준 주 수 = 태블릿이 다시 센 주 수(plans.size_qty), 크기별 금액·손실 한도를 안 넘는다', async () => {
  const js = String((await import('node:fs')).readFileSync(new URL('../src/phone-ui.js', import.meta.url), 'utf8')), body = /function size\(hi, st, k\) \{[\s\S]*?\n  \}/.exec(js)[0], sty = /const STY = (\[\[.*?\]\])/.exec(js)[1];
  const LIM = 3e6, cap = 1e7, size = new Function('D', 'LIM', `const STY = ${sty}; ${body}; return size;`)({ cap }, LIM), STY = JSON.parse(sty.replace(/'/g, '"')); let some = 0;
  for (let i = 0; i < 20000; i++) {
    const hi = Math.round(10 ** (3 + (i % 97) / 97 * 3)), st = Math.round(hi * (1 - (i % 89 + 1) / 90 * 0.6)), k = i % 3, z = size(hi, st, k); if (!z.q) continue; some++;
    assert.equal(Math.floor(cap * +String(z.r) / 100 / (hi - st)), z.q); assert.ok(z.q * hi <= Math.min(STY[k][2], LIM) && z.q * (hi - st) <= cap * STY[k][1] / 100 + 1e-6 && /^\d{1,9}(\.\d{1,4})?$/.test(String(z.r)), `${hi} ${st} ${k} ${JSON.stringify(z)}`);
  }
  assert.ok(some > 15000); assert.ok(js.includes('symbol: pick.c') && js.includes('symbol: J.c') && !js.includes('symbol: S.c'));   // 종목을 바꾸는 중에 앞 종목 가격이 새 종목으로 나가지 않게(2026-12-27)
});

await t('목록 현재가: 로그인 없이는 안 보이고, 형식이 틀리면 거부', async () => {
  const h = { Cookie: cookie }; assert.equal((await req('/app/px?c=005930')).status, 401);
  for (const c of ['', '../x', '005930,', Array(41).fill('005930').join(',')]) assert.notEqual((await req('/app/px?c=' + c, 'GET', undefined, h)).status, 200);
});

console.log(`OK ${n}/${n}`);
