// 폰 페이지(/app) — 태블릿 모의 자동매매 상태 보기 · 켜기/끄기 · 계획 취소. 주문은 여기서 나가지 않는다(요청만 적고 태블릿이 매분 가져간다).
// 로그인·조작은 전부 패스키(지문). 인터넷에 열린 주소라 비밀번호를 두지 않는다 — 추측할 것이 없고, 실패한 시도는 KV 에 아무것도 쓰지 않는다(무료 쓰기 1,000/일 보호).
// KV: app_keys [{id,spki,at,n}] · app_cmd [{n,op,id}] · hb {t,app} (상태와 처리한 번호 acked 는 하트비트에 실려 온다 — 쓰기가 늘지 않고, 목록은 폰만 고쳐서 서로 덮어쓰지 않는다)
const enc = new TextEncoder();
const OPS = { login: '로그인', on: '자동매매 켜기', off: '자동매매 끄기', cancel: '계획 취소' };
const CH_MS = 3 * 60e3, SESS_S = 30 * 86400, STALE_MS = 12 * 60e3, INVITE_MS = 24 * 3600e3, MAX_KEYS = 5, ID = /^[\w-]{1,64}$/;
const b64u = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const unb = (s) => Uint8Array.from(atob(String(s).replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const sha = async (b) => new Uint8Array(await crypto.subtle.digest('SHA-256', b));
const es256 = (spki) => crypto.subtle.importKey('spki', unb(spki), { name: 'ECDSA', namedCurve: 'P-256' }, false, ['verify']);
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

/** 목록에 요청을 더한다. 켜기·끄기는 마지막 것 하나만 남긴다. */
export function addCmd(list, op, id, now) {
  const n = Math.max(now, ...list.map((c) => c.n + 1));
  return [...list.filter((c) => (op === 'cancel' ? !(c.op === 'cancel' && c.id === id) : c.op === 'cancel')), { n, op, id }].slice(-30);
}

/** 태블릿이 아직 처리하지 않은 요청 */
export const pending = (cmds, hb) => { const done = new Set((hb && hb.app && hb.app.acked) || []); return cmds.filter((c) => !done.has(c.n)); };

export async function phone(request, env, url, d) {
  const { pathname: p } = url, get = request.method === 'GET', post = request.method === 'POST';
  const sig = (m) => d.hmacHex(env, m), keys = () => d.kvJson(env, 'app_keys', []);
  if (!env.ADMIN_KEY) return new Response('Not Found', { status: 404 });

  if (p === '/app' && get) {
    const m = /(?:^|; )__Host-app=(\d+)\.([\w-]+)\.([0-9a-f]+)/.exec(request.headers.get('Cookie') || '');
    const ok = m && +m[1] > Date.now() && d.sameHex(m[3], await sig(`app-sess|${m[1]}|${m[2]}`)) && (await keys()).some((k) => k.id === m[2]);
    if (!ok) return html(LOGIN);
    const hb = await d.kvJson(env, 'hb', null);
    return html(view(hb, pending(await d.kvJson(env, 'app_cmd', []), hb), Date.now(), d.esc), 30);
  }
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
  if (!Object.hasOwn(OPS, op) || (op === 'cancel' ? !ID.test(id) : id !== '')) return bad('형식 오류', 400);
  if (p === '/app/ch') { const t = Date.now(); return Response.json({ t, ch: await sig(`app-ch|${op}|${id}|${t}`) }); }
  if (p === '/app/do') {
    const t = +j.t, now = Date.now();
    if (!(t <= now && now - t < CH_MS)) return bad('시간이 지났습니다. 다시 눌러 주세요.');
    const key = (await keys()).find((k) => k.id === (j.cred || {}).id);
    let ok = false; try { ok = !!key && await verify(key, j.cred, await sig(`app-ch|${op}|${id}|${t}`), url); } catch { /* 깨진 입력 = 거부 */ }
    if (!ok) return bad(key ? '지문 확인에 실패했습니다' : '등록되지 않은 기기입니다');
    if (op !== 'login') await env.ALERTS.put('app_cmd', JSON.stringify(addCmd(await d.kvJson(env, 'app_cmd', []), op, id, now)));   // ponytail: 읽고-고쳐-쓰기(잠금 없음) — 쓰는 사람이 한 명이라 충분
    const exp = now + SESS_S * 1000;
    return Response.json({ ok: true }, { headers: { 'Set-Cookie': `__Host-app=${exp}.${key.id}.${await sig(`app-sess|${exp}|${key.id}`)}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=${SESS_S}` } });
  }
  return new Response('Not Found', { status: 404 });
}

/** Bearer 뒤의 관리 경로. 해당 없으면 null. */
export async function phoneAdmin(request, env, pathname, base, d) {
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

// ---------------------------------------------------------------- 화면
const CSS = `:root{--bg:#0c0e13;--fg:#f2f4f7;--card:#161a22;--mut:#8a93a3;--line:rgba(255,255,255,.07);--chip:#212734;--acc:#3b82f6;--up:#f04452;--dn:#3b82f6;--ok:#2fca8b;--bad:#f5616a;--warn:#f5b73b}
*{box-sizing:border-box}body{margin:0 auto;max-width:560px;padding:20px 16px 48px;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all}
h1{font-size:22px;margin:4px 0 16px}h2{font-size:17px;margin:0 0 4px}.c{background:var(--card);border-radius:18px;padding:18px;margin:0 0 12px}
.r{display:flex;justify-content:space-between;align-items:center;gap:12px}.i{border-top:1px solid var(--line);padding:12px 0}.i:last-child{padding-bottom:0}.m{color:var(--mut);font-size:14px}
.p{padding:4px 12px;border-radius:99px;background:var(--chip);font-size:14px;font-weight:700;white-space:nowrap}.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.up{color:var(--up)}.dn{color:var(--dn)}
button{font:inherit;font-weight:700;border:0;border-radius:14px;min-height:48px;padding:0 18px;background:var(--acc);color:#fff}button:disabled{opacity:.5}.w{width:100%;margin-top:14px}.g{background:var(--chip);color:var(--fg)}.s{min-height:44px;font-size:14px;margin-top:10px}.c .warn{font-size:14px;margin-top:4px}.r .p{margin:0!important}#msg{margin:10px 2px 0}#msg:empty{display:none}`;

const JS = `const $=s=>document.querySelector(s),msg=(t,c)=>{const m=$('#msg');m.textContent=t;m.className=c||'m'};
const u8=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0)),b64=b=>btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\\+/g,'-').replace(/\\//g,'_').replace(/=+$/,'');
const post=async(p,o)=>{const r=await fetch(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)}),j=await r.json().catch(()=>({}));if(!r.ok)throw Error(j.error||'서버 오류 '+r.status);return j};
const INAPP='앱 안에서 열린 화면이라 지문을 쓸 수 없습니다. 오른쪽 위 ⋮ 메뉴에서 크롬(브라우저)으로 열어 주세요.';
const why=e=>e.name==='NotAllowedError'?'지문 확인이 취소됐습니다.':e.name==='NotSupportedError'||e.name==='TypeError'&&!window.PublicKeyCredential||/Web Authentication service/.test(e.message)?INAPP:e.message;let busy=false;
async function act(b){busy=true;b.disabled=true;msg('지문을 확인하는 중…');try{const op=b.dataset.op,id=b.dataset.id||'',c=await post('/app/ch',{op,id});
const k=await navigator.credentials.get({publicKey:{challenge:new TextEncoder().encode(c.ch),rpId:location.hostname,userVerification:'required',timeout:90000}}),r=k.response;
await post('/app/do',{op,id,t:c.t,cred:{id:k.id,authData:b64(r.authenticatorData),clientData:b64(r.clientDataJSON),sig:b64(r.signature)}});location.replace('/app')}catch(e){msg(why(e),'bad');b.disabled=false;busy=false}}
async function enroll(b){busy=true;b.disabled=true;try{const q=new URLSearchParams(location.hash.slice(1)),k=await navigator.credentials.create({publicKey:{challenge:crypto.getRandomValues(new Uint8Array(32)),rp:{id:location.hostname,name:'모의 자동매매'},user:{id:crypto.getRandomValues(new Uint8Array(16)),name:'폰',displayName:'폰'},pubKeyCredParams:[{type:'public-key',alg:-7}],authenticatorSelection:{residentKey:'required',userVerification:'required'},timeout:90000}});
await post('/app/enroll',{x:q.get('x'),n:q.get('n'),s:q.get('s'),id:k.id,spki:b64(k.response.getPublicKey())});history.replaceState(null,'','/app/enroll');msg('등록됐습니다. 이제 지문으로 로그인하세요.','ok');b.remove();$('#go').hidden=false}catch(e){msg(why(e),'bad');b.disabled=false}busy=false}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b||busy)return;b.id==='enroll'?enroll(b):b.dataset.op&&act(b)});
if(/; wv\\)/.test(navigator.userAgent)&&$('#msg')&&!$('#msg').textContent)msg(INAPP,'warn');       // 텔레그램 등 앱 안 브라우저(WebView)는 패스키가 안 된다(2026-12-26 실측)
const every=+document.body.dataset.every;if(every)setInterval(()=>{if(!busy&&!document.hidden)location.reload()},every*1000);`;

function html(body, every = 0) {
  const n = crypto.randomUUID();
  return new Response(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#0c0e13"><title>모의 자동매매</title><style nonce="${n}">${CSS}</style><body data-every="${every}">${body}<script nonce="${n}">${JS}</script></body></html>`, {
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex',
      'Content-Security-Policy': `default-src 'none'; style-src 'nonce-${n}'; script-src 'nonce-${n}'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` },
  });
}
const LOGIN = '<h1>모의 자동매매</h1><div class="c"><div class="m">등록한 폰의 지문으로 엽니다.</div><button class="w" data-op="login">지문으로 로그인</button><div id="msg" role="status"></div></div>';
const ENROLL = '<h1>이 폰 등록</h1><div class="c"><div class="m">한 번만 하면 됩니다.</div><button class="w" id="enroll">지문으로 등록</button><div id="msg" role="status"></div><button class="w" id="go" data-op="login" hidden>지문으로 로그인</button></div>';

const won = (x) => (Number.isFinite(+x) && x !== null ? Math.round(+x).toLocaleString('en-US') : '-');
/** 상태 화면. hb 가 없거나 묵었으면 켜짐으로 말하지 않는다. */
export function view(hb, cmds, now, esc) {
  const a = hb && hb.app, age = hb ? Math.max(0, Math.round((now - hb.t) / 60000)) : null, fresh = !!hb && now - hb.t < STALE_MS;
  if (!a) return `<h1>모의 자동매매</h1><div class="c"><div class="r"><h2>태블릿</h2><span class="p warn">상태 없음</span></div><div class="m">${hb ? '태블릿은 살아 있지만 새 프로그램이 아직 아닙니다. 태블릿에서 설치 명령을 실행하세요.' : '태블릿 신호를 받은 적이 없습니다.'}</div><div id="msg" role="status"></div></div>`;
  const on = a.auto === 'execute', tog = cmds.find((c) => c.op !== 'cancel'), held = a.plans.filter((p) => ['entering', 'held', 'exiting'].includes(p.status)).length;
  const [pill, cls, note] = !fresh ? ['태블릿 응답 없음', 'bad', `마지막 신호 ${age}분 전. 마지막으로 받은 상태는 ${on ? '켜짐' : '꺼짐'}입니다.`]
    : a.killed ? ['긴급 정지', 'bad', '주문이 안 나갑니다. 해제는 태블릿에서 합니다.']
      : on && a.server ? ['켜짐', 'ok', '평일 09:05~15:15, 5분마다 점검하고 모의 주문을 냅니다.']
        : on ? ['켜짐 · 점검 멈춤', 'warn', '태블릿의 주문 점검이 꺼져 있습니다.'] : ['꺼짐', '', '사고파는 주문이 모두 멈춰 있습니다(손절 포함).'];
  const wait = tog && `<div class="warn">${OPS[tog.op]} 요청을 보냈습니다. 태블릿이 받을 때까지 보통 1~2분 걸립니다.</div>`;
  const want = tog ? tog.op === 'on' : on;                                                   // 보낸 요청이 있으면 그 반대를 누를 수 있게
  const btn = want ? `${held ? `<div class="warn">끄면 보유 중 ${held}건의 손절·목표 매도도 멈춥니다.</div>` : ''}<button class="w g" data-op="off">자동매매 끄기</button>`
    : fresh && !a.killed ? '<button class="w" data-op="on">자동매매 켜기</button>' : '';
  const plans = a.plans.map((p) => `<div class="i"><div class="r"><b>${esc(p.name || p.sym)}</b><span class="p">${esc(p.ko)}</span></div><div class="m">진입 ${won(p.low)}~${won(p.high)}원 · ${won(p.qty)}주<br>손절 ${won(p.stop)} · 목표 ${won(p.target)} · ${esc(String(p.until || '').slice(5))}까지</div>${p.blocked ? `<div class="warn">매수 막힘: ${esc(p.blocked)}</div>` : ''}${
    p.status !== 'wait' ? '' : p.cancel || cmds.some((c) => c.op === 'cancel' && c.id === p.id) ? '<div class="warn">취소 요청됨</div>' : `<button class="s g" data-op="cancel" data-id="${esc(p.id)}">계획 취소</button>`}</div>`).join('');
  const done = a.done.map((p) => `<div class="i r"><span>${esc(p.name || p.sym)}<br><span class="m">${esc(p.why || p.ko)}</span></span><b class="${p.R > 0 ? 'up' : p.R < 0 ? 'dn' : ''}">${p.R === null || p.R === undefined ? '-' : (p.R > 0 ? '+' : '') + (+p.R).toFixed(2) + 'R'}</b></div>`).join('');
  return `<h1>모의 자동매매</h1><div class="c"><div class="r"><h2>자동매매</h2><span class="p ${cls}">${pill}</span></div><div class="m">${note}</div>${wait || ''}${btn}<div id="msg" class="m" role="status">${a.last && !tog && now - a.last.n < 3600e3 ? esc(a.last.text) : ''}</div></div>
<div class="c"><div class="r"><h2>진행 중</h2><span class="m">${a.plans.length}건</span></div>${plans || '<div class="m">없습니다. 새 계획은 태블릿에서 적습니다.</div>'}</div>
<div class="c"><h2>최근 결과</h2>${done || '<div class="m">아직 끝난 계획이 없습니다.</div>'}</div><div class="m">태블릿 신호 ${age}분 전</div>`;
}
