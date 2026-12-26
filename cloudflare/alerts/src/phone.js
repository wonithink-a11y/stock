// 폰 페이지(/app) — 태블릿 모의 자동매매 보기·켜기/끄기·긴급 정지와 해제·계획 적기/취소/청산·후보 판단. 화면은 phone-ui.js. 주문은 여기서 나가지 않는다(요청만 적고 태블릿이 매분 가져가 다시 검사한다).
// 로그인·조작은 전부 패스키(지문). 인터넷에 열린 주소라 비밀번호를 두지 않는다 — 추측할 것이 없고, 실패한 시도는 KV 에 아무것도 쓰지 않는다(무료 쓰기 1,000/일 보호).
// 관심종목(favs [{c,n,at,px,s,t}])은 태블릿과 무관하게 여기서 바로 적는다 — 기준값은 넣은 순간의 가격, 손절·목표는 잠정값. 1분 감시(cloudflare/watch)가 읽는다.
// KV: app_keys [{id,spki,at,n}] · app_cmd [{n,op,id}] · hb {t,app} (상태와 처리한 번호 acked 는 하트비트에 실려 온다 — 쓰기가 늘지 않고, 목록은 폰만 고쳐서 서로 덮어쓰지 않는다)
import { STALE_MS, LABEL, REASONS, LOGIN, ENROLL, html, view, clientData } from './phone-ui.js';
import { CODE, quotes, bars, atr, levels, facts, readDay, summary } from './naver.js';

const enc = new TextEncoder();
const CH_MS = 3 * 60e3, SESS_S = 30 * 86400, INVITE_MS = 24 * 3600e3, MAX_KEYS = 5, MAX_FAV = 100, ID = /^[\w-]{1,64}$/;
const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const unb = (s) => Uint8Array.from(atob(String(s).replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const sha = async (b) => new Uint8Array(await crypto.subtle.digest('SHA-256', b));
const es256 = (spki) => crypto.subtle.importKey('spki', unb(spki), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
const SIG = /^cand:\d{8}:[\w.-]{1,20}:[0-9A-Z]{6}$/, NUM = /^\d{1,9}(\.\d{1,4})?$/;

/** 요청의 내용(글자 하나 — 지문 서명이 이 글자 전체에 걸린다)이 그 조작에 맞는 모양인가. 값의 뜻(손절<진입 등)은 태블릿이 다시 본다 */
export function argOk(op, arg) {
  if (['login', 'on', 'off', 'kill', 'resume'].includes(op)) return arg === '';
  if (op === 'cancel' || op === 'close') return ID.test(arg);
  if (op === 'rule') return /^rule-[a-z0-9-]{1,27}:(off|dry|execute)$/.test(arg);                // 실계좌 값은 없다 — 모의까지만
  if (op === 'unfav') return CODE.test(arg);
  if (op === 'fav') return arg.length < 150 && arg.split(',').every((c) => CODE.test(c)) && arg.split(',').length <= 20;
  if (!['new', 'watch', 'unwatch', 'reject'].includes(op) || arg.length > 1500) return false;
  let j; try { j = JSON.parse(arg); } catch { return false; }
  if (!j || typeof j !== 'object' || Array.isArray(j) || Object.values(j).some((x) => typeof x !== 'string')) return false;
  const only = (...k) => Object.keys(j).every((x) => k.includes(x));
  if (op === 'watch') return only('sig', 'note') && SIG.test(j.sig) && (j.note || '').length <= 40;
  if (op === 'unwatch') return only('sig') && SIG.test(j.sig);
  if (op === 'reject') return only('sig', 'reason') && SIG.test(j.sig) && Object.hasOwn(REASONS, j.reason);
  return only('symbol', 'entryLow', 'entryHigh', 'stop', 'target', 'riskPct', 'validDays', 'invalidation', 'thesis', 'tag', 'sig') && /^[0-9A-Z]{6}$/.test(j.symbol)
    && ['entryLow', 'entryHigh', 'stop', 'target', 'riskPct'].every((k) => NUM.test(j[k])) && /^\d{0,2}$/.test(j.validDays || '')
    && ['invalidation', 'thesis', 'tag'].every((k) => (j[k] || '').length <= 200) && (j.sig === undefined || SIG.test(j.sig));
}
const bad = (msg, status = 403) => Response.json({ error: msg }, { status });

/** WebAuthn 서명(DER) → WebCrypto 가 받는 r||s 64바이트 */
export function derToRaw(d) {
  const int = (at) => { if (d[at] !== 2) throw new Error('DER'); return [d.slice(at + 2, at + 2 + d[at + 1]), at + 2 + d[at + 1]]; };
  if (d[0] !== 0x30) throw new Error('DER');
  const [r, next] = int(2), [s] = int(next), out = new Uint8Array(64);
  for (const [v, off] of [[r, 0], [s, 32]]) { const x = v[0] === 0 ? v.slice(1) : v; if (x.length > 32) throw new Error('DER'); out.set(x, off + 32 - x.length); }
  return out;
}

async function verify(key, cred, challenge, url) {
  const cd = unb(cred.clientData), ad = unb(cred.authData), c = JSON.parse(new TextDecoder().decode(cd));
  if (c.type !== 'webauthn.get' || c.origin !== url.origin || c.challenge !== b64u(enc.encode(challenge))) return false;
  const rp = await sha(enc.encode(url.hostname));
  if (ad.length < 37 || rp.some((x, i) => x !== ad[i]) || (ad[32] & 5) !== 5) return false;            // 사용자 있음(1) + 지문·잠금 확인(4)
  const h = await sha(cd), msg = new Uint8Array(ad.length + 32); msg.set(ad); msg.set(h, ad.length);
  return crypto.subtle.verify({ name: 'ECDSA', hash: 'SHA-256' }, await es256(key.spki), derToRaw(unb(cred.sig)), msg);
}

/** 목록에 요청을 더한다. 켜기·끄기는 마지막 것 하나만, 같은 요청은 한 번만 남긴다. */
const TOGGLE = ['on', 'off'], same = (c, op, id) => c.op === op && (c.id === id || (op === 'rule' && c.id.split(':')[0] === id.split(':')[0]));
const starts = (c) => ['on', 'resume'].includes(c.op) || (c.op === 'rule' && c.id.endsWith(':execute'));
export function addCmd(list, op, id, now) {
  const n = Math.max(now, ...list.map((c) => c.n + 1));
  return [...list.filter((c) => !same(c, op, id) && !(TOGGLE.includes(op) && TOGGLE.includes(c.op))), { n, op, id }].slice(-30);
}

/** 관심종목 넣기·빼기. 돌려주는 글자가 있으면 거부 사유 */
async function favEdit(env, op, arg, now, d) {
  const favs = await d.kvJson(env, 'favs', []);
  if (op === 'unfav') { await env.ALERTS.put('favs', JSON.stringify(favs.filter((x) => x.c !== arg))); return ''; }
  const add = [...new Set(arg.split(','))].filter((c) => !favs.some((x) => x.c === c));
  if (!add.length) return '';
  if (favs.length + add.length > MAX_FAV) return `관심종목은 ${MAX_FAV}개까지입니다`;
  let qs; try { qs = await quotes(add); } catch { return '시세를 받지 못했습니다. 잠시 뒤 다시 눌러 주세요.'; }
  const miss = add.filter((c) => !qs.some((q) => q.c === c && q.px > 0));
  if (miss.length) return `찾을 수 없는 종목코드: ${miss.join(', ')}`;
  const rows = await Promise.all(add.map(async (c) => { const q = qs.find((x) => x.c === c); return { c, n: q.n, at: now, px: q.px, ...levels(await bars(c, now).catch(() => []), q.px) }; }));
  await env.ALERTS.put('favs', JSON.stringify([...favs, ...rows]));
  return '';
}

/** 태블릿이 아직 처리하지 않은 요청 */
export const pending = (cmds, hb) => { const done = new Set((hb && hb.app && hb.app.acked) || []); return cmds.filter((c) => !done.has(c.n)); };

export async function phone(request, env, url, d) {
  const { pathname: p } = url, get = request.method === 'GET', post = request.method === 'POST';
  const sig = (m) => d.hmacHex(env, m), keys = () => d.kvJson(env, 'app_keys', []);
  if (!env.ADMIN_KEY) return new Response('Not Found', { status: 404 });

  const authed = async () => {
    const m = /(?:^|; )__Host-app=(\d+)\.([\w-]+)\.([0-9a-f]+)/.exec(request.headers.get('Cookie') || '');
    return !!m && +m[1] > Date.now() && d.sameHex(m[3], await sig(`app-sess|${m[1]}|${m[2]}`)) && (await keys()).some((k) => k.id === m[2]);
  };
  if (['/app/fav', '/app/stock', '/app/px'].includes(p) && get) {
    if (!(await authed())) return bad('다시 로그인해 주세요', 401);
    if (p === '/app/px') {                                                       // 목록 화면의 현재가(한 요청에 40종목까지)
      const c = (url.searchParams.get('c') || '').split(',');
      return c.length <= 40 && c.every((x) => CODE.test(x)) ? Response.json(Object.fromEntries((await quotes(c).catch(() => [])).map((q) => [q.c, q]))) : bad('형식 오류', 400);
    }
    if (p === '/app/stock') {                                                    // 종목 한 장 + 현재가·일봉 40개·변동폭. 하나가 실패해도 나머지는 준다
      const c = url.searchParams.get('c') || ''; if (!CODE.test(c)) return bad('형식 오류', 400);
      const [f, q, k] = await Promise.all([facts(c).catch(() => ({ error: '자료를 받지 못했습니다' })), quotes([c]).catch(() => []), bars(c, Date.now()).catch(() => [])]);
      return Response.json({ ...f, q: q[0] || null, k: k.slice(-40), atr: atr(k) });
    }
    const k = new Date(Date.now() + 9 * 3600e3).toISOString(), favs = await d.kvJson(env, 'favs', []);
    const [qs, rows] = await Promise.all([quotes(favs.map((x) => x.c)).catch(() => []), readDay(env.ALERTS, k.slice(0, 10).replaceAll('-', '')).catch(() => [])]);
    return Response.json({ favs: favs.map((x) => { const q = qs.find((y) => y.c === x.c); return { ...x, base: x.px, px: q ? q.px : null, pct: q ? q.pct : null, halt: !!q && q.halt }; }), day: rows.length ? summary(rows, k.slice(11, 13) + k.slice(14, 16)) : null });
  }
  if (p === '/app' && get) {
    if (!(await authed())) return html(LOGIN);
    const hb = await d.kvJson(env, 'hb', null);
    return html(view(hb, pending(await d.kvJson(env, 'app_cmd', []), hb), Date.now(), d.esc, await d.kvJson(env, 'kill_req', null)), clientData((hb && hb.app) || {}, !!hb && Date.now() - hb.t < STALE_MS));
  }
  if (p === '/app/enroll' && env.ENROLL !== 'on') return bad('새 기기 등록이 잠겨 있습니다');       // 관리 키로 만든 링크도 안 통한다
  if (p === '/app/enroll' && get) return html(ENROLL);

  if (!post) return new Response('Not Found', { status: 404 });
  const text = await request.text();
  if (text.length > 8000) return bad('너무 깁니다', 413);
  let j; try { j = JSON.parse(text); } catch { return bad('형식 오류', 400); }

  if (p === '/app/enroll') {
    if (!(+j.x > Date.now()) || !ID.test(j.n || '') || !d.sameHex(String(j.s || ''), await sig(`app-enroll|${j.x}|${j.n}`))) return bad('등록 링크가 만료됐거나 올바르지 않습니다');
    const ks = await keys();
    if (ks.some((k) => k.n === j.n)) return bad('이미 쓴 링크입니다');
    if (ks.length >= MAX_KEYS) return bad(`기기는 ${MAX_KEYS}개까지입니다`);
    if (!/^[\w-]{8,700}$/.test(j.id || '')) return bad('형식 오류', 400);
    try { await es256(j.spki); } catch { return bad('이 기기의 패스키 방식은 지원하지 않습니다', 400); }
    await env.ALERTS.put('app_keys', JSON.stringify([...ks, { id: j.id, spki: j.spki, at: Date.now(), n: j.n }]));
    await d.send(env, '[폰 페이지] 새 기기가 등록됐습니다. 직접 한 것이 아니면 바로 알려 주세요.', { chat: 'trade', kakao: false });
    return Response.json({ ok: true });
  }

  const op = String(j.op || ''), id = String(j.id || '');
  if (!Object.hasOwn(LABEL, op) || !argOk(op, id)) return bad('형식 오류', 400);
  if (p === '/app/ch') { const t = Date.now(); return Response.json({ t, ch: await sig(`app-ch|${op}|${t}|${id}`) }); }
  if (p === '/app/do') {
    const t = +j.t, now = Date.now();
    if (!(t <= now && now - t < CH_MS)) return bad('시간이 지났습니다. 다시 눌러 주세요.');
    const key = (await keys()).find((k) => k.id === (j.cred || {}).id);
    let ok = false; try { ok = !!key && await verify(key, j.cred, await sig(`app-ch|${op}|${t}|${id}`), url); } catch { /* 깨진 입력 = 거부 */ }
    if (!ok) return bad(key ? '지문 확인에 실패했습니다' : '등록되지 않은 기기입니다');
    if (op === 'fav' || op === 'unfav') { const e = await favEdit(env, op, id, now, d); if (e) return bad(e, 400); }
    const list = ['login', 'fav', 'unfav'].includes(op) ? [] : pending(await d.kvJson(env, 'app_cmd', []), await d.kvJson(env, 'hb', null));
    if (op === 'kill') {                                                          // 정지는 원래 있던 원격 킬 길로(기본+모든 프로필). 아직 안 간 '켜기·해제'는 지운다
      await d.killRequest(env, '폰 페이지');
      if (list.some(starts)) await env.ALERTS.put('app_cmd', JSON.stringify(list.filter((c) => !starts(c))));
    } else if (!['login', 'fav', 'unfav'].includes(op)) await env.ALERTS.put('app_cmd', JSON.stringify(addCmd(list, op, id, now)));   // ponytail: 읽고-고쳐-쓰기(잠금 없음) — 쓰는 사람이 한 명이라 충분
    const exp = now + SESS_S * 1000;
    return Response.json({ ok: true }, { headers: { 'Set-Cookie': `__Host-app=${exp}.${key.id}.${await sig(`app-sess|${exp}|${key.id}`)}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=${SESS_S}` } });
  }
  return new Response('Not Found', { status: 404 });
}

/** Bearer 뒤의 관리 경로. 해당 없으면 null. */
export async function phoneAdmin(request, env, pathname, base, d) {
  if (pathname === '/app/invite' && env.ENROLL !== 'on') return bad('새 기기 등록이 잠겨 있습니다(wrangler.toml ENROLL)');
  if (pathname === '/app/invite' && request.method === 'POST') {                 // 등록 링크를 내 텔레그램으로(24시간·한 번). 응답에는 링크를 넣지 않는다
    const x = Date.now() + INVITE_MS, n = crypto.randomUUID();
    return Response.json(await d.send(env, `[폰 페이지] 등록 링크(24시간·한 번만). 폰 크롬에서 열어 지문으로 등록하세요.\n${base}/app/enroll#x=${x}&n=${n}&s=${await d.hmacHex(env, `app-enroll|${x}|${n}`)}`, { kakao: false }));
  }
  if (pathname === '/app/keys' && request.method === 'DELETE') { await env.ALERTS.delete('app_keys'); return Response.json({ ok: true }); }   // 폰 분실: 전 기기 등록 해제 + 로그아웃
  if (pathname === '/hb' && request.method === 'POST') {                          // 하트비트 + 상태(본문 없으면 옛 방식 그대로)
    const text = await request.text();
    let app; try { app = text.length < 60000 ? JSON.parse(text).app : undefined; } catch { /* 본문 없음·깨짐: 살아 있다는 신호만 */ }
    const old = app && app.last ? await d.kvJson(env, 'hb', null) : null;
    await env.ALERTS.put('hb', JSON.stringify({ t: Date.now(), app }));
    if (app && app.last && app.last.n > (old?.app?.last?.n || 0)) await d.send(env, `[폰 조작] ${app.last.text}`, { chat: 'trade', kakao: false });
    return Response.json({ ok: true });
  }
  return null;
}
