// 폰 페이지(/app) 시험 — 등록·지문 로그인·위조 거부·요청이 태블릿까지 갔다 오는 길. KV 는 Map, 지문은 소프트웨어 열쇠.   node cloudflare/alerts/test/phone.mjs
import assert from 'node:assert/strict';
import { webcrypto as wc, createHash, createSign, generateKeyPairSync } from 'node:crypto';
import worker from '../src/index.js';
import { addCmd, pending, view } from '../src/phone.js';

let n = 0; const t = async (name, f) => { await f(); n++; };
const kv = new Map(), O = 'https://stock-alerts.wonithink.workers.dev'; let puts = 0, sent = [];
const env = { ALERTS: { get: async (k) => kv.get(k) ?? null, put: async (k, v) => { puts++; kv.set(k, v); }, delete: async (k) => { kv.delete(k); } }, TELEGRAM_BOT_TOKEN: 'tok', TELEGRAM_CHAT_ID: '111', TELEGRAM_TRADE_CHAT_ID: '222', ADMIN_KEY: 'adminkey' };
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
  for (const b of ['{', { op: 'live' }, { op: 'constructor' }, { op: 'cancel', id: '../x' }, { op: 'on', id: 'x' }]) assert.equal((await req('/app/ch', 'POST', b)).status, 400);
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

await t('앱 안 브라우저(텔레그램 등)에서는 크롬으로 열라고 안내한다', async () => {
  const js = /<script nonce="[^"]+">([\s\S]*)<\/script>/.exec(await (await req('/app/enroll')).text())[1];
  for (const [ua, err, want] of [['Android 16; wv) Chrome/140', null, /크롬/], ['Android 16) Chrome/140', null, /^$/], ['Android 16) Chrome/140', 'NotSupportedError', /크롬/], ['Android 16) Chrome/140', 'NotAllowedError', /취소/]]) {
    const m = { textContent: '' }; let click;
    const b = { id: 'enroll', dataset: {}, disabled: false }, doc = { querySelector: () => m, body: { dataset: {} }, addEventListener: (_, f) => { click = f; } };
    new Function('document', 'navigator', 'window', 'location', 'setInterval', js)(doc, { userAgent: ua, credentials: { create: async () => { throw Object.assign(new Error('x'), { name: err }); } } }, { PublicKeyCredential: 1 }, { hash: '#x=1', hostname: 'h' }, () => {});
    if (err) { click({ target: { closest: () => b } }); await new Promise((r) => setTimeout(r, 5)); }
    assert.match(m.textContent, want);
  }
});

await t('폰 분실: 등록을 지우면 로그인돼 있던 화면도 닫힌다', async () => {
  assert.equal((await req('/app/keys', 'DELETE')).status, 404);
  await adm('/app/keys', 'DELETE');
  assert.match(await (await req('/app', 'GET', undefined, { Cookie: cookie })).text(), /지문으로 로그인/); assert.equal((await act(phone, 'on')).status, 403);
});
console.log(`OK ${n}/${n}`);
