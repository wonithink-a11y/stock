// 폰 페이지 화면 — 서버가 그리는 상태(view)와 브라우저에서 도는 코드(client). 인증·저장은 phone.js.
// 오늘 후보·주석·변동폭은 공개 화면(GitHub Pages)에 있는 파일을 브라우저가 직접 읽는다 — 태블릿·서버 부담 없음, 무료 CPU 한도와 무관.
const PAGES = 'https://wonithink-a11y.github.io';
export const STALE_MS = 12 * 60e3;
export const LABEL = { login: '로그인', rule: '규칙 바꾸기', on: '자동매매 켜기', off: '자동매매 끄기', cancel: '계획 취소', close: '지금 청산', kill: '긴급 정지', resume: '긴급 정지 해제', new: '새 계획 저장', watch: '관망', unwatch: '관망 끝내기', reject: '기각', fav: '관심종목 추가', unfav: '관심종목 빼기' };
export const REASONS = { valuation: '가격이 비싸다', chart: '차트가 안 좋다', 'already-held': '이미 들고 있다', rebuttal: '반증을 보고 접었다', size: '자금·한도', other: '기타' };   // 태블릿 plans.REJECT_REASONS 와 같게

const CSS = `:root{color-scheme:dark;--bg:#0E1116;--s1:#151A21;--s2:#1B212A;--s3:#252C37;--line:rgba(255,255,255,.08);--ln2:rgba(255,255,255,.16);--fg:#E8ECF2;--t2:#A3ACBA;--mut:#8490A1;--up:#FF6B72;--dn:#6AA6FF;--acc:#9A8CFF;--ok:#3DD68C;--warn:#F2B134;--bad:#FF6B72}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0 auto;max-width:560px;padding:0 0 calc(88px + env(safe-area-inset-bottom));background:var(--bg);color:var(--fg);font:14px/1.5 Pretendard,system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
h1,h2,h3{margin:0;font-weight:600}h1{font-size:20px}h2{font-size:15px}h3{font-size:13px;margin:16px 0 4px;color:var(--mut)}b{font-weight:600}
button,input,select{font:inherit;color:inherit}button{border:0;background:none;cursor:pointer}button:disabled{opacity:.45;cursor:default}:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.ic{width:20px;height:20px;flex:none;fill:none;stroke:currentColor;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}
.top{display:flex;align-items:center;min-height:64px;padding:0 4px 0 16px}.top>div{flex:1;min-width:0}.ib{display:grid;place-items:center;width:48px;height:48px;padding:0;flex:none}.ib.k{color:var(--bad)}.top .bk{margin-left:-16px}
.pad,.lone{padding:0 16px}.lone{padding-top:48px}.hero{font-size:28px;font-weight:600;line-height:1.25}
.c{margin:20px 0 0;padding:12px 16px 16px;background:var(--s1);border-block:1px solid var(--line)}.lone .c{margin:16px 0;border:1px solid var(--line);border-radius:8px}
.r{display:flex;justify-content:space-between;align-items:center;gap:12px}.r>:last-child{text-align:right}#books .r>:last-child{white-space:nowrap}.i{border-top:1px solid var(--line);padding:12px 0}.i:last-child{padding-bottom:0}h2+.i,.r+.i:first-of-type{margin-top:8px}
.m{color:var(--mut);font-size:13px}.nm{font-size:15px;font-weight:600}.k3{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.k3 b{display:block;font-size:17px}
.p{display:inline-block;padding:2px 8px;border-radius:4px;background:var(--s3);font-size:13px;font-weight:600;white-space:nowrap}.p.t{font-size:12px;margin:4px 4px 0 0}.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.up{color:var(--up)}.dn{color:var(--dn)}
.go{display:flex;justify-content:space-between;align-items:center;gap:12px;width:100%;min-height:48px;padding:8px 0;text-align:left}
.w{display:flex;align-items:center;justify-content:center;gap:8px;width:100%;min-height:52px;margin-top:12px;padding:0 16px;border-radius:8px;background:var(--fg);color:var(--bg);font-size:16px;font-weight:600}.g{background:var(--s3);color:var(--fg)}.x{background:rgba(255,107,114,.12);color:var(--bad)}
.s{min-height:44px;margin:12px 8px 0 0;padding:0 16px;border-radius:8px;font-weight:600}.s:not(.g):not(.x){background:var(--fg);color:var(--bg)}.r .s{margin:0;flex:none}
.seg{display:grid;grid-auto-flow:column;grid-auto-columns:1fr;gap:2px;margin:8px 0;padding:2px;border-radius:8px;background:var(--s2)}.seg button{min-height:44px;padding:0 2px;border-radius:6px;color:var(--t2)}.seg [aria-pressed=true]{background:var(--s3);color:var(--fg);font-weight:600;opacity:1;box-shadow:inset 0 0 0 1px var(--ln2)}
label{display:block;font-size:13px;color:var(--mut);margin-top:12px}input,select{width:100%;min-height:48px;margin-top:4px;padding:0 12px;border:1px solid var(--ln2);border-radius:8px;background:var(--s2);font-size:16px;color:var(--fg)}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}.find{display:grid;grid-template-columns:1fr auto;gap:8px}.find button{margin:4px 0 0}
summary{list-style:none;cursor:pointer;min-height:44px}summary::-webkit-details-marker{display:none}summary.mo{display:flex;align-items:center;color:var(--t2)}
.fl{padding:8px 16px 0}.fl h2{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:8px}.fl h2 span{font-weight:400;color:var(--mut);font-size:13px;text-align:right}.n3,.n4{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.n4{grid-template-columns:repeat(4,1fr)}
.nd{display:grid;align-content:center;gap:2px;min-height:68px;padding:8px 4px;border-radius:8px;background:var(--s1);box-shadow:inset 0 0 0 1px var(--line);text-align:center}.nd span{font-size:13px;color:var(--t2)}.nd em{font-style:normal;font-size:12px;font-weight:600;color:var(--acc)}.nd[aria-pressed=true]{background:var(--s2);box-shadow:inset 0 0 0 2px var(--acc)}
.wire{display:block;width:100%;height:28px}.box{margin-top:8px;padding:12px;border-radius:8px;background:var(--s1);box-shadow:inset 0 0 0 1px var(--line)}.box .r+.r{margin-top:8px;padding-top:8px;border-top:1px solid var(--line)}.box .k3{margin-bottom:8px}
svg.ch,svg.ld{display:block;width:100%}svg text{font:500 11px system-ui,"Malgun Gothic",sans-serif}
#msg{margin:12px 0}#msg:empty{display:none}body:has(nav) #msg{position:fixed;z-index:2;left:16px;right:16px;top:72px;pointer-events:none;max-width:528px;margin:0 auto;padding:12px 16px;border-radius:8px;background:var(--s3);box-shadow:0 8px 24px rgba(0,0,0,.5);font-size:14px}
nav{position:fixed;left:0;right:0;bottom:0;display:flex;justify-content:center;background:var(--s1);border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom)}nav button{display:grid;justify-items:center;gap:2px;flex:1;max-width:112px;min-height:60px;padding:8px 0;font-size:12px;color:var(--mut)}nav button[aria-current]{color:var(--fg);font-weight:600}`;

/* 브라우저에서 돈다 — 바깥 변수를 쓰지 않는다(글자로 바꿔 보낸다). 데이터는 전부 textContent 로만 넣는다 */
function client() {
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const INAPP = '앱 안에서 열린 화면이라 지문을 쓸 수 없습니다. 오른쪽 위 ⋮ 메뉴에서 크롬(브라우저)으로 열어 주세요.';
  const D = JSON.parse(($('#d') || {}).textContent || '{}');
  let busy = false;
  const msg = (t, c) => { const m = $('#msg'); m.textContent = t; m.className = c || 'm'; };
  const b64 = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const why = (e) => (e.name === 'NotAllowedError' ? '지문 확인이 취소됐습니다.' : e.name === 'NotSupportedError' || (e.name === 'TypeError' && !window.PublicKeyCredential) || /Web Authentication service/.test(e.message) ? INAPP : e.message);
  async function post(p, o) {
    const r = await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(o) }), j = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(j.error || '서버 오류 ' + r.status);
    return j;
  }
  async function act(b, op, id) {
    if (busy) return;
    busy = true; b.disabled = true; msg((b.ariaLabel || b.textContent).trim() + ': 지문을 확인하는 중…');
    try {
      const c = await post('/app/ch', { op, id });
      const k = await navigator.credentials.get({ publicKey: { challenge: new TextEncoder().encode(c.ch), rpId: location.hostname, userVerification: 'required', timeout: 90000 } }), r = k.response;
      await post('/app/do', { op, id, t: c.t, cred: { id: k.id, authData: b64(r.authenticatorData), clientData: b64(r.clientDataJSON), sig: b64(r.signature) } });
      if (location.pathname === '/app') { if (op === 'fav') location.hash = 'fav'; else if (op === 'new' || (op === 'login' && !location.hash.startsWith('#fav'))) location.hash = 'trade'; location.reload(); } else location.replace('/app');
    } catch (e) { msg(why(e), 'bad'); b.disabled = false; busy = false; }
  }
  async function enroll(b) {
    if (busy) return;
    busy = true; b.disabled = true;
    try {
      const q = new URLSearchParams(location.hash.slice(1)), rnd = (n) => crypto.getRandomValues(new Uint8Array(n));
      const k = await navigator.credentials.create({ publicKey: { challenge: rnd(32), rp: { id: location.hostname, name: '모의 자동매매' }, user: { id: rnd(16), name: '폰', displayName: '폰' }, pubKeyCredParams: [{ type: 'public-key', alg: -7 }], authenticatorSelection: { residentKey: 'required', userVerification: 'required' }, timeout: 90000 } });
      await post('/app/enroll', { x: q.get('x'), n: q.get('n'), s: q.get('s'), id: k.id, spki: b64(k.response.getPublicKey()) });
      history.replaceState(null, '', '/app/enroll'); msg('등록됐습니다. 이제 지문으로 로그인하세요.', 'ok'); b.remove(); $('#go').hidden = false;
    } catch (e) { msg(why(e), 'bad'); b.disabled = false; }
    busy = false;
  }

  // ---- 화면 이동. 관심(fav)은 종목 화면의 둘째 칸, 조정(order)은 종목에서 들어가는 화면
  const tabs = $$('[data-tab]'), cur = () => { const w = location.hash.slice(1).split('=')[0]; return w === 'fav' || w === 'ai' ? 'cand' : tabs.some((t) => t.dataset.tab === w) ? w : 'trade'; };
  function show() {
    let c = cur(); if (c === 'order' && !S.c) c = 'buy';
    const sub = /^#(fav|ai)/.test(location.hash) ? location.hash.slice(1).split('=')[0] : 'cand';
    msg(''); tabs.forEach((t) => { t.hidden = t.dataset.tab !== c; });
    $$('nav [data-go]').forEach((b) => (b.dataset.go === (c === 'order' ? 'buy' : c) ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
    if (c === 'cand') { $$('[data-sub]').forEach((e) => { e.hidden = e.dataset.sub !== sub; }); $$('#subs button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.go === sub)); ({ cand, ai, fav })[sub](); }
    if (c === 'trade') books();
    if (c === 'buy') flow();
    if (c === 'order') order();
  }

  // ---- 만들기 도구
  const h = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids.filter((x) => x !== '' && x !== null && x !== undefined)); return e; };
  const sv = (tag, at, ...kids) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(at)) e.setAttribute(k, v); e.append(...kids); return e; };
  const btn = (cls, f, ...kids) => { const e = h('button', cls, ...kids); e.type = 'button'; e.onclick = () => f(e); return e; };
  const won = (x) => Math.round(x).toLocaleString('en-US');
  const px = (x) => (x === null || x === undefined ? '-' : won(x)), sg = (x, u, k) => (x === null || x === undefined ? '-' : (x > 0 ? '+' : x < 0 ? '−' : '') + (k ? Math.abs(x).toFixed(k) : won(Math.abs(x))) + u);
  const row2 = (a, b, c) => h('div', 'r', h('span', 'm', a), h('b', c || '', b)), dir = (x) => (x > 0 ? 'up' : x < 0 ? 'dn' : 'm');
  const quote = (q) => h('span', '', h('b', 'nm', px(q && q.px)), h('br', ''), h('span', q ? dir(q.pct) : 'm', !q ? '시세 없음' : q.halt ? '거래정지' : sg(q.pct, '%', 2)));

  // ---- 자료: 공개 화면 파일(한 번만) · 종목 한 장(서버 경유 시세·일봉)
  const memo = {}, once = (k, f) => (memo[k] ||= f().catch((e) => { delete memo[k]; throw e; }));
  const file = (f) => once(f, async () => { const r = await fetch(D.data + f + '?t=' + Math.floor(Date.now() / 6e5)); if (!r.ok) throw Error('HTTP ' + r.status); return r.json(); });
  const api = async (p) => { const r = await fetch(p), j = await r.json(); if (!r.ok) throw Error(j.error || 'HTTP ' + r.status); return j; };
  const stock = (c) => once('s' + c + Math.floor(Date.now() / 6e4), () => api('/app/stock?c=' + c));
  let NM = null, CD = {};                                                    // 이름→코드, 코드→이름
  const names = () => file('a5-latest.json').then((j) => { if (NM) return; NM = {}; j.items.forEach((x) => { NM[x.n] = x.t; CD[x.t] = x.n; }); $('#favn').replaceChildren(...j.items.map((x) => { const o = h('option', ''); o.value = x.n; o.label = x.t; return o; })); });
  const allow = new Set(D.allow), CAT = {};

  /** 고를 종목 목록 [{c, n, sub, sig}] */
  const LIST = {
    cand: async () => (await file('pipeline/latest.json')).today.filter((x) => D.decided[x.signalId] !== 'reject').map((x) => ({ c: x.ticker, n: x.name || x.ticker, sub: '오늘 후보 ' + x.rank + '위 · 점수 ' + x.finalScore, sig: x.signalId })),
    ai: async () => {
      const j = await file('../research/paper.json'); await names(); const m = {};
      const rows = j.start ? j.books.map((b) => ({ cat: b.cat, who: b.who, names: b.legs.map((l) => l.n) })) : j.next;
      for (const r of rows) if (r.who !== 'rule') for (const n of r.names) { const x = (m[n] ||= { c: NM[n], n, cat: [], who: [] }); if (!x.cat.includes(j.cats[r.cat])) x.cat.push(j.cats[r.cat]); const w = r.who === 'claude' ? 'Claude' : 'Gemini'; if (!x.who.includes(w)) x.who.push(w); }
      return Object.values(m).filter((x) => x.c).sort((a, b) => b.who.length - a.who.length).map((x) => { CAT[x.c] = x.cat; return { c: x.c, n: x.n, sub: x.cat.join('·') + ' · ' + (x.who.length > 1 ? 'Claude와 Gemini 둘 다 선택' : x.who[0] + ' 선택') }; });
    },
    mine: async () => (await api('/app/fav')).favs.map((x) => ({ c: x.c, n: x.n, sub: '내 관심종목' })),
  };

  // ---- 종목: 오늘 후보
  let loaded = false;
  async function cand() {
    const box = $('#cand'); if (!box || loaded) return;
    loaded = true; box.textContent = '불러오는 중…';
    try {
      const v = await file('pipeline/latest.json'), eps = Object.fromEntries((v.episodes || []).map((e) => [e.signalId, e])), day = String(v.asOf || '');
      const q = await api('/app/px?c=' + v.today.map((x) => x.ticker).join(',')).catch(() => ({}));
      $('#asof').textContent = '기준일 ' + day.slice(4, 6) + '-' + day.slice(6);
      box.replaceChildren(...v.today.map((x) => item(x, eps[x.episodeSignalId] || {}, q[x.ticker])));
    } catch (e) { loaded = false; box.textContent = '후보를 불러오지 못했습니다(' + e.message + '). 탭을 다시 눌러 주세요.'; }
  }
  const buyBtn = (src, x) => (allow.has(x.c) ? btn('s', () => choose(src, x), '이 종목 사기') : h('div', 'm', '모의 매매 허용 목록에 없는 종목이라 아직 살 수 없습니다.'));
  function item(x, ep, q) {
    const th = ep.thesis, rb = ep.rebuttal, hit = ((rb || {}).invalidations || []).filter((i) => i.triggeredAt).length, dec = D.decided[x.signalId] || (D.watch.includes(x.ticker) ? 'watch' : '');
    const pill = (t, c) => h('span', 'p t ' + (c || ''), t), flag = rb && { none: ['반증 없음', ''], caution: ['반증 주의', 'warn'], 'thesis-weak': ['논리 약함', 'bad'] }[rb.flag];
    const pills = h('div', '', x.isNew ? pill('새 후보') : '', flag ? pill(...flag) : pill('주석 없음'), hit ? pill('무효 조건 ' + hit, 'bad') : '', dec ? pill({ approve: '계획 저장됨', reject: '기각함', watch: '관망 중' }[dec], dec === 'watch' ? 'warn' : dec === 'approve' ? 'ok' : '') : '');
    const body = h('div', ''), li = (t, sub) => h('div', 'i', t, sub ? h('div', 'm', '“' + sub + '”') : '');
    const why2 = h('select', ''); why2.setAttribute('aria-label', '기각 사유'); why2.append(...Object.entries(D.reasons).map(([k, t]) => { const o = h('option', '', t); o.value = k; return o; }));
    const rej = h('div', '', why2, btn('s x', (e) => act(e, 'reject', JSON.stringify({ sig: x.signalId, reason: why2.value })), '이 사유로 기각')); rej.hidden = true;
    body.append(buyBtn('cand', { c: x.ticker, n: x.name, sig: x.signalId, sub: '오늘 후보 ' + x.rank + '위 · 점수 ' + x.finalScore }),
      ...(dec === 'watch' ? [] : [btn('s g', (e) => act(e, 'watch', JSON.stringify({ sig: x.signalId, note: '' })), '관망')]), btn('s g', () => { rej.hidden = !rej.hidden; }, '기각'), rej);
    if (th) body.append(h('h3', '', '논리'), ...(th.claims || []).map((c) => li(c.claim, c.quote)));
    if (rb && (rb.counters || []).length) body.append(h('h3', '', '반증'), ...rb.counters.map((c) => li(c.claim, c.quote)));
    if (rb && (rb.invalidations || []).length) body.append(h('h3', '', '이게 보이면 논리가 깨진 것'), ...rb.invalidations.map((i) => h('div', 'i', i.text, i.triggeredAt ? h('span', 'bad', ' 닿음 ' + i.triggeredAt) : '')));
    if (th || rb) body.append(h('div', 'm', 'AI 주석(' + String(ep.asOf || '').slice(4).replace(/(..)/, '$1-') + ' 기준) — 매매 신호가 아닙니다.'));
    return h('details', 'i', h('summary', '', h('div', 'r', h('span', '', h('b', 'nm', x.rank + '. ' + (x.name || x.ticker)), h('br', ''), h('span', 'm', '점수 ' + x.finalScore)), quote(q)), pills), body);
  }
  // ---- 종목: AI 선택
  let aid = false;
  async function ai() {
    const box = $('#ais'); if (!box || aid) return; aid = true;
    try {
      const L = await LIST.ai(), q = await api('/app/px?c=' + L.map((x) => x.c).join(',')).catch(() => ({}));
      box.replaceChildren(...L.map((x) => h('details', 'i', h('summary', '', h('div', 'r', h('span', '', h('b', 'nm', x.n), h('br', ''), h('span', 'm', x.sub)), quote(q[x.c]))), buyBtn('ai', x), btn('s g', (e) => act(e, 'fav', x.c), '관심종목 추가'))));
    } catch (e) { aid = false; box.textContent = 'AI 선택을 불러오지 못했습니다(' + e.message + ').'; }
  }

  // ---- 가상 장부(PB-1.0) — 공개 화면의 요약 파일을 읽기만 한다. 모의계좌 성적과 섞지 않는다
  let bk = false;
  async function books() {
    const box = $('#books'); if (!box || bk) return; bk = true;
    const WHO = { claude: 'Claude 5종목', gemini: 'Gemini 5종목', rule: '규칙 후보 25종목' }, md = (d) => d.slice(5).replace('-', '.');
    const p = (x) => h('b', x > 0 ? 'up' : x < 0 ? 'dn' : '', sg(x, '%', 1)), line = (n, x) => h('div', 'r', h('span', '', n), h('span', '', p(x.total), h('span', 'm', ' 이번 달 ' + sg(x.month, '%', 1))));
    try {
      const j = await file('../research/paper.json'), out = [];
      $('#bkd').textContent = j.start ? md(j.day) + ' 종가' : '시작 전';
      if (!j.start) out.push(h('div', 'i', '2027년 1월 첫 거래일 시가에 시작합니다. 장부 9개, 각 1,000만 원입니다.'));
      for (const [k, name] of Object.entries(j.cats)) {
        if (!j.start) { out.push(h('details', 'i', h('summary', '', h('div', 'r', h('b', '', name), h('span', 'm', '최근 선택'))), ...j.next.filter((x) => x.cat === k).map((x) => h('div', '', h('h3', '', WHO[x.who]), x.names.join(', '))))); continue; }
        const bs = j.books.filter((x) => x.cat === k);
        out.push(h('details', 'i', h('summary', '', h('b', '', name), ...bs.map((x) => line(WHO[x.who], x))), ...bs.filter((x) => x.legs.length).map((x) => h('div', '', h('h3', '', WHO[x.who] + ' 보유'),
          ...x.legs.map((l) => h('div', 'r', h('span', '', l.n, h('span', 'm', l.px ? ' 산 값 ' + px(l.px) : ''), l.hit ? h('span', 'p t warn', md(l.hit[0]) + ' ' + l.hit[1] + ' 닿음') : ''), l.r === null ? h('span', 'm', '못 삼, 현금') : p(l.r))),
          h('div', 'm', '손절·목표를 지켰다면 누적 ' + sg(x.totalX, '%', 1))))));
      }
      if (j.start) out.push(h('div', 'i', ...j.bench.map((x) => line(x.n, x))), h('div', 'm', md(j.start) + ' 시작부터 누적, 비용 뺀 값입니다. 갈래를 누르면 보유 종목이 보입니다.'));
      box.replaceChildren(...out);
    } catch (e) { bk = false; box.replaceChildren(h('div', 'warn', '장부를 불러오지 못했습니다(' + e.message + ').')); }
  }

  // ---- 종목: 관심
  async function fav() {
    const box = $('#favs'), q = /^#fav=([0-9A-Z,]+)$/.exec(location.hash);
    if (q && !$('#favq').value) $('#favq').value = q[1];
    names().catch(() => {});
    try {
      const r = await fetch('/app/fav'), j = await r.json(); if (!r.ok) throw Error(j.error);
      const hit = (c) => ((j.day || {}).hits || []).filter((x) => x.c === c).map((x) => x.t.slice(0, 2) + ':' + x.t.slice(2) + ' ' + { S: '손절', T: '목표', U: '+10%', D: '−10%' }[x.k]);
      $('#favc').textContent = j.favs.length + '개';
      box.replaceChildren(...(j.favs.length ? j.favs.map((x) => favItem(x, hit(x.c))) : [h('div', 'm', '없습니다. 위에서 종목을 추가하세요.')]));
      const y = j.day;
      $('#favd').textContent = y ? '1분 감시 ' + y.last.t.slice(0, 2) + ':' + y.last.t.slice(2) + ' · 오늘 ' + y.recorded + '/' + y.minutes + '분 기록' + (y.delayMid === null ? '' : ' · 시세 지연 보통 ' + y.delayMid + '초') : '오늘 1분 감시 기록이 아직 없습니다(평일 09:00~15:30).';
    } catch (e) { box.replaceChildren(h('div', 'warn', '관심종목을 불러오지 못했습니다(' + e.message + ').')); }
  }
  function favItem(x, hit) {
    const body = h('div', ''), more = h('div', 'm', '불러오는 중…'), del = h('button', 's g', '빼기'); let got = false;
    del.type = 'button'; del.onclick = () => act(del, 'unfav', x.c);
    body.append(row2('잠정 손절', px(x.s)), row2('잠정 목표', px(x.t)), row2('넣은 날 가격', px(x.base) + ' (' + new Date(x.at + 324e5).toISOString().slice(5, 10) + ')'), more, D.live ? buyBtn('mine', { c: x.c, n: x.n, sub: '내 관심종목' }) : '', del);
    const e = h('details', 'i', h('summary', '', h('div', 'r', h('span', '', h('b', 'nm', x.n), h('br', ''), h('span', 'm', x.c)), quote(x)), h('div', '', ...hit.map((t) => h('span', 'p t warn', t)))), body);
    e.addEventListener('toggle', async () => {
      if (!e.open || got) return; got = true;
      try {
        const j = await stock(x.c); if (j.error) throw Error(j.error);
        more.className = ''; more.replaceChildren(row2('시가총액', j.mcap || '-'), row2('PER / PBR', (j.per || '-') + ' / ' + (j.pbr || '-')), row2('52주', (j.lo52 || '-') + ' ~ ' + (j.hi52 || '-')), row2('외국인 5일', sg(j.foreign5, '주')), row2('기관 5일', sg(j.inst5, '주')),
          ...(j.fin.length ? [h('h3', '', '매출 / 영업이익 (억 원)'), ...j.fin.map((f) => row2(f.y, px(f.sales) + ' / ' + (f.op < 0 ? '−' + won(-f.op) : px(f.op))))] : []));
      } catch (z) { got = false; more.textContent = '자료를 받지 못했습니다. 접었다 다시 펼쳐 주세요.'; }
    });
    return e;
  }
  const code = (v) => (NM && NM[v]) || (/^[0-9A-Z]{6}$/.test(v.toUpperCase()) ? v.toUpperCase() : '');
  if ($('#favb')) $('#favb').onclick = () => {
    const v = $('#favq').value.trim(), codes = v.split(',').map((s) => code(s.trim()));
    if (!v || codes.some((c) => !c)) return msg('종목 이름을 목록에서 고르거나 6자리 코드를 넣으세요.', 'warn');
    if (codes.length > 20) return msg('한 번에 20개까지 추가할 수 있습니다.', 'warn');
    act($('#favb'), 'fav', [...new Set(codes)].join(','));
  };

  // ---- 매수: 종목 → 크기 → 매도 방법 → 확인. 매도 방법은 태블릿 설정이 정하므로 지금은 '절반+추세' 하나만 열려 있다
  const STY = [['안정', 0.5, 5e5], ['균형', 1, 1e6], ['공격', 2, 2e6]], SRC = [['cand', '오늘 후보', '점수 상위 20'], ['ai', 'AI 선택', '두 AI가 고름'], ['mine', '내가 찾음', '검색·관심']];
  const MET = [['목표 매도', '1.5배에 전부'], ['손절만', '목표 없이'], ['절반+추세', '절반 팔고 따라감'], ['작게 보유', '손절 없이']];
  // 성적 출처: findings/growth-exit-explore-results-2026-12 (2017-08~2026-08, 비용 뺀 값). 이 종목의 성적이 아니다
  const REC = { grow: ['매출이 30% 넘게 늘어난 종목 묶음', '0.7%', '▼ 25.3%', '−1.7%', '2.5% · ▼ 40.3%'], all: ['전체 종목 묶음', '1.3%', '▼ 25.8%', '−1.5%', '2.7% · ▼ 36.5%'] };
  const S = { src: 'cand', c: '', n: '', sub: '', sig: '', sty: 0 }, f = $('#plan'), LIM = Math.min((D.limits || {}).max_order_value || Infinity, (D.limits || {}).max_position_value || Infinity);
  function choose(src, x) { Object.assign(S, { src, c: x.c, n: x.n, sub: x.sub || '', sig: x.sig || '' }); if (cur() === 'buy') flow(); else { location.hash = 'buy'; scrollTo(0, 0); } }
  /** 수량. 태블릿은 riskPct 로 다시 센다(plans.size_qty) — 금액 한도에 걸리면 그 수량이 나오는 riskPct 를 보낸다 */
  function size(hi, st, k) {
    const d = hi - st, [, rk, cap] = STY[k], cnt = (r) => Math.floor(D.cap * r / 100 / d), most = Math.floor(Math.min(cap, LIM) / hi);
    if (!(d > 0) || most < 1) return { q: 0, r: rk };
    const r = cnt(rk) > most ? +((most + 0.5) * d / D.cap * 100).toFixed(4) : rk, q = cnt(r);
    return q > most ? { q: 0, r } : { q, r };
  }
  const base = (j) => { const hi = j.q && j.q.px, st = hi && j.atr ? Math.round(hi - 3 * j.atr) : 0; return st > 0 ? { lo: Math.round(hi * 0.99), hi, st, tg: Math.round(hi + 1.5 * (hi - st)) } : null; };   // 규칙 계산값: 태블릿 stockcard.levels 와 같은 식
  const wire = (a, b, na, nb) => { const x = (n, i) => 351 / n * (i + 0.5) - 4, y = x(na, a), p = (v, on) => sv('path', { d: `M${y} 0C${y} 16 ${v} 12 ${v} 28`, fill: 'none', stroke: on ? 'var(--acc)' : 'var(--ln2)', 'stroke-width': on ? 2.5 : 1 }); return sv('svg', { class: 'wire', viewBox: '0 0 343 28', preserveAspectRatio: 'none', 'aria-hidden': 'true' }, ...Array.from({ length: nb }, (_, i) => i).filter((i) => i !== b).map((i) => p(x(nb, i))), p(x(nb, b), 1)); };
  const node = (on, t, sub, f, em, off) => { const e = btn('nd', f, em ? h('em', '', em) : '', h('b', '', t), h('span', '', sub)); e.setAttribute('aria-pressed', on); e.disabled = !!off; return e; };
  let turn = 0;
  async function flow() {
    const box = $('#flow'); if (!box) return;
    const me = ++turn, src = S.src, step1 = [h('h2', '', '어떤 종목'), h('div', 'n3', ...SRC.map(([k, t, d]) => node(k === src, t, d, () => { Object.assign(S, { src: k, c: '' }); flow(); })))];
    const say = (t) => { if (me === turn) box.replaceChildren(...step1, h('div', 'box m', t)); };
    if (box.dataset.k !== src + S.c) { box.dataset.k = ''; say('불러오는 중…'); }              // 종목이 바뀌면 앞 종목의 가격과 등록 단추를 먼저 지운다
    let L; try { L = await LIST[src](); await names().catch(() => {}); } catch (e) { return say('목록을 불러오지 못했습니다(' + e.message + '). 다시 눌러 주세요.'); }
    if (me !== turn) return;
    if (S.c && !L.some((x) => x.c === S.c)) L = [{ c: S.c, n: S.n, sub: S.sub, sig: S.sig }, ...L];
    const can = L.filter((x) => allow.has(x.c)), pick = can.find((x) => x.c === S.c) || can[0];
    const sel = h('select', ''); sel.setAttribute('aria-label', '종목 고르기'); sel.append(...L.map((x) => { const o = h('option', '', x.n + (allow.has(x.c) ? '' : ' (모의 허용 목록 밖)')); o.value = x.c; o.disabled = !allow.has(x.c); return o; }));
    sel.onchange = () => choose(src, L.find((x) => x.c === sel.value));
    if (L.length) step1.push(sel);
    if (src === 'mine') { const q = h('input', ''), go = () => { const c = code(q.value.trim()); if (!c) return msg('종목 이름을 목록에서 고르거나 6자리 코드를 넣으세요.', 'warn'); if (!allow.has(c)) return msg('모의 매매 허용 목록에 없는 종목이라 아직 살 수 없습니다.', 'warn'); choose('mine', { c, n: CD[c] || c, sub: '직접 찾음' }); }; q.setAttribute('list', 'favn'); q.setAttribute('aria-label', '종목명 또는 코드'); q.placeholder = '종목명 또는 코드'; q.autocomplete = 'off'; q.onkeydown = (e) => { if (e.key === 'Enter') go(); }; step1.push(h('div', 'find', q, btn('s g', go, '찾기'))); }
    if (!pick) return say(src === 'mine' ? '종목명이나 코드를 넣어 찾으세요.' : '지금 살 수 있는 종목이 없습니다.');
    Object.assign(S, { c: pick.c, n: pick.n, sub: pick.sub, sig: pick.sig || '' }); sel.value = pick.c;
    let j; try { j = await stock(pick.c); } catch (e) { return say('시세를 받지 못했습니다(' + e.message + '). 다시 골라 주세요.'); }
    if (me !== turn) return;
    const b = base(j); if (!b || (j.q || {}).halt) return say((j.q || {}).halt ? '거래정지 종목입니다.' : '가격이나 변동폭 자료가 모자라 손절가를 계산할 수 없습니다.');
    const k = S.sty, z = size(b.hi, b.st, k), grow = src === 'ai' && (CAT[pick.c] || []).some((x) => x !== '가치투자'), R = REC[grow ? 'grow' : 'all'], half = z.q > 1 ? Math.floor(z.q / 2) : z.q, lose = z.q * (b.hi - b.st);
    const go = btn('w', (e) => act(e, 'new', JSON.stringify({ symbol: pick.c, entryLow: String(b.lo), entryHigh: String(b.hi), stop: String(b.st), target: String(b.tg), riskPct: String(z.r), validDays: '14', invalidation: '', thesis: '', tag: STY[k][0], ...(pick.sig ? { sig: pick.sig } : {}) })), fp(), z.q ? '지문으로 모의 매수 등록' : '1주 값이 고른 금액보다 큽니다'); go.disabled = !z.q;
    box.dataset.k = src + pick.c;
    box.replaceChildren(...step1, h('div', 'box r', h('span', '', h('b', 'nm', S.n), h('br', ''), h('span', 'm', S.sub)), quote(j.q)),
      wire(SRC.findIndex((x) => x[0] === src), S.sty, 3, 3), h('h2', '', '얼마나 크게', h('span', '', '10번 연속 손절되면 최대 −' + ((1 - (1 - STY[S.sty][1] / 100) ** 10) * 100).toFixed(0) + '%')),
      h('div', 'n3', ...STY.map(([t, r, c], i) => node(i === S.sty, t, h('span', '', '최대 ' + c / 1e4 + '만 원', h('br', ''), '손실 ' + r + '%까지'), () => { S.sty = i; flow(); }))),
      wire(S.sty, 2, 3, 4), h('h2', '', '언제 파나', h('span', '', '손절 ' + won(b.st) + '원')), h('div', 'n4', ...MET.map(([t, d], i) => node(i === 2, t, d, () => {}, i === 2 ? '' : '준비 중', i !== 2))),
      h('div', 'box', h('div', 'k3', ...[['연 수익', R[1]], ['최대 하락', R[2]], ['최근 32개월', R[3]]].map(([a, v]) => h('div', '', h('span', 'm', a), h('b', '', v)))), h('div', 'm', R[0] + '에서 이 방법을 쓴 과거 성적. 손절 없이 보유하면 ' + R[4] + '.')),
      wire(2, 0, 4, 1), h('h2', '', '이렇게 삽니다'),
      h('div', 'box', row2('매수', z.q + '주 · 약 ' + won(z.q * b.hi) + '원'), row2('살 가격', won(b.lo) + '~' + won(b.hi) + '원, 14일 안'), row2('손절 ' + won(b.st) + '원', '−' + won(lose) + '원', 'dn'), row2('목표 ' + won(b.tg) + '원에서 ' + (z.q > 1 ? half + '주' : '전부'), '+' + won(half * (b.tg - b.hi)) + '원', 'up'), z.q > 1 ? row2('나머지 ' + (z.q - half) + '주', '20일 평균 아래로 내려가면 매도') : ''),
      ...(D.mine.includes(S.c) ? [h('div', 'warn', '이 종목은 이미 진행 중인 계획이 있습니다.')] : []), D.live === 'on' ? '' : h('div', 'warn', '자동매매가 멈춰 있어 등록만 되고 사지는 않습니다.'), btn('w g', () => { location.hash = 'order'; scrollTo(0, 0); }, '차트 보고 가격 조정'), go);
  }
  const fp = () => sv('svg', { class: 'ic', 'aria-hidden': 'true' }, sv('use', { href: '#i-fp' }));

  // ---- 조정: 차트에 손절·목표를 얹고 가격을 고친다
  let J = null, sty2 = 0;
  async function order() {
    if (!f) return;
    if (J && J.c === S.c) return check();
    f.reset(); J = null; sty2 = S.sty; $('#otitle').textContent = S.n; $('#osub').textContent = S.c + ' · ' + S.sub; $('#chart').replaceChildren(h('div', 'pad m', '불러오는 중…')); $('#psave').disabled = true;
    const c = S.c; let j; try { j = await stock(c); } catch (e) { return msg('시세를 받지 못했습니다(' + e.message + ').', 'bad'); }
    if (c !== S.c) return; J = { ...j, c, sig: S.sig }; const b = base(j), hi = (j.q || {}).px;
    $('#opx').replaceChildren(h('span', 'hero', px(hi)), ' ', h('span', dir((j.q || {}).pct), sg((j.q || {}).pct, '%', 2)));
    if (b) { f.entryLow.value = b.lo; f.entryHigh.value = b.hi; f.stop.value = b.st; f.target.value = b.tg; }
    check();
  }
  function chart(k, L) {
    const W = 375, H = 248, R = 64, lo = Math.min(L.st, ...k.map((x) => x[1])) * 0.99, hi = Math.max(L.tg, ...k.map((x) => x[0])) * 1.01, y = (v) => 8 + (hi - v) / (hi - lo) * (H - 16), w = (W - R - 12) / k.length, e = [];
    const box = (a, b, c) => sv('rect', { x: 0, y: y(a), width: W - R, height: Math.max(0, y(b) - y(a)), fill: c, 'fill-opacity': 0.12 });
    e.push(box(L.tg, L.hi, 'var(--up)'), box(L.hi, L.st, 'var(--dn)'));
    k.forEach(([h1, l1, c1, o1], i) => { const x = 12 + i * w + w / 2, c = c1 >= o1 ? 'var(--up)' : 'var(--dn)'; e.push(sv('line', { x1: x, x2: x, y1: y(h1), y2: y(l1), stroke: c }), sv('rect', { x: x - w * 0.34, width: w * 0.68, y: y(Math.max(o1, c1)), height: Math.max(1, Math.abs(y(o1) - y(c1))), fill: c })); });
    let last = -99; for (const [v, c, t] of [[L.tg, 'var(--up)', '목표'], [L.hi, 'var(--fg)', '매수'], [L.st, 'var(--dn)', '손절']]) { const at = Math.max(y(v), last + 30); last = at; e.push(sv('line', { x1: 0, x2: W - R, y1: y(v), y2: y(v), stroke: c }), sv('text', { x: W - R + 6, y: at - 2, fill: c }, t), sv('text', { x: W - R + 6, y: at + 11, fill: c }, won(v))); }
    return sv('svg', { class: 'ch', viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `최근 ${k.length}일 일봉. 매수 ${won(L.hi)}, 손절 ${won(L.st)}, 목표 ${won(L.tg)}` }, ...e);
  }
  function check() {
    const n = (k) => { const v = f[k].value.trim().replace(/,/g, ''); return /^\d+(\.\d+)?$/.test(v) ? +v : NaN; }, [lo, hi, st, tg] = ['entryLow', 'entryHigh', 'stop', 'target'].map(n), out = []; let err = '';
    if ([lo, hi, st, tg].some((x) => !(x > 0))) err = '가격을 숫자로 채우세요.';
    else if (!(st < lo && lo <= hi && hi < tg)) err = '순서가 맞아야 합니다: 손절 < 살 가격 아래 ≤ 살 가격 위 < 목표';
    const z = err ? { q: 0 } : size(hi, st, sty2); if (!err && z.q < 1) err = '수량이 0주입니다. 손절 폭을 줄이거나 더 큰 크기를 고르세요.';
    $$('[data-sl]').forEach((b) => b.setAttribute('aria-pressed', st === Math.round(hi * (1 - b.dataset.sl / 100)))); $$('[data-rr]').forEach((b) => b.setAttribute('aria-pressed', tg === Math.round(hi + b.dataset.rr * (hi - st)))); $$('[data-sty]').forEach((b) => b.setAttribute('aria-pressed', +b.dataset.sty === sty2));
    if (err) out.push(h('div', 'warn', err));
    else {
      const p = J.q.px, a = J.atr && (hi - st) / J.atr;
      out.push(row2('수량', z.q + '주 · 약 ' + won(z.q * hi) + '원'), row2('손절되면', '−' + won(z.q * (hi - st)) + '원', 'dn'), row2('목표에 닿으면(절반 매도)', '+' + won((z.q > 1 ? Math.floor(z.q / 2) : z.q) * (tg - hi)) + '원', 'up'));
      if (p > hi) out.push(h('div', 'm', '지금 가격이 살 가격보다 높습니다. ' + won(hi) + '원 이하로 내려와야 삽니다.'));
      if (a && a < 1) out.push(h('div', 'warn', '손절 폭이 하루 평균 변동폭의 ' + a.toFixed(1) + '배입니다. 평소 흔들림만으로 팔릴 수 있습니다.'));
    }
    $('#pcheck').replaceChildren(...out); $('#psave').disabled = !!err;
    if (J && J.k.length && !(err && !z.r)) $('#chart').replaceChildren(chart(J.k, { hi, st, tg })); else if (J && !J.k.length) $('#chart').replaceChildren(h('div', 'pad m', '일봉을 받지 못했습니다.'));
    return { lo, hi, st, tg, z };
  }
  if (f) {
    f.addEventListener('submit', (e) => e.preventDefault()); f.addEventListener('input', () => { if (J) check(); });
    f.addEventListener('click', (e) => {
      const d = (e.target.closest('button') || { dataset: {} }).dataset, hi = +f.entryHigh.value.replace(/,/g, ''); if (!J || !(d.sl || d.rr || d.sty)) return;
      if (d.sty) sty2 = +d.sty;
      if (d.sl) { const r = (+f.target.value - hi) / (hi - +f.stop.value), st = Math.round(hi * (1 - d.sl / 100)); f.stop.value = st; if (r > 0 && Number.isFinite(r)) f.target.value = Math.round(hi + r * (hi - st)); }
      if (d.rr) f.target.value = Math.round(hi + d.rr * (hi - +f.stop.value));
      check();
    });
    $('#psave').onclick = () => { const v = check(), t = (k) => f[k].value.trim(); if (!$('#psave').disabled && J.c === S.c) act($('#psave'), 'new', JSON.stringify({ symbol: J.c, entryLow: String(v.lo), entryHigh: String(v.hi), stop: String(v.st), target: String(v.tg), riskPct: String(v.z.r), validDays: t('validDays'), invalidation: t('invalidation'), thesis: t('thesis'), tag: STY[sty2][0], ...(J.sig ? { sig: J.sig } : {}) })); };
  }

  document.addEventListener('click', () => { if (!busy) msg(''); }, true);
  document.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.id === 'enroll') enroll(b); else if (b.dataset.go) { location.hash = b.dataset.go; scrollTo(0, 0); } else if (b.dataset.pane) { $$('[data-pane]').forEach((x) => x.setAttribute('aria-pressed', x === b)); $$('[data-in]').forEach((x) => { x.hidden = x.dataset.in !== b.dataset.pane; }); } else if (b.dataset.op) act(b, b.dataset.op, b.dataset.id || '');
  });
  if (tabs.length) { addEventListener('hashchange', show); show(); setInterval(() => { if (!busy && !document.hidden && ['trade', 'rule', 'log'].includes(cur()) && !$('details[open]') && !$('[data-in="res"]:not([hidden])')) location.reload(); }, 30000); }
  if (/; wv\)/.test(navigator.userAgent) && $('#msg') && !$('#msg').textContent) msg(INAPP, 'warn');       // 텔레그램 등 앱 안 브라우저(WebView)는 패스키가 안 된다(2026-12-26 실측)
}

export function html(body, data) {
  const n = crypto.randomUUID();
  return new Response(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#0E1116"><title>모의 자동매매</title><style nonce="${n}">${CSS}</style><body>${body}${
    data ? `<script type="application/json" id="d">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>` : ''}<script nonce="${n}">const __name=(f)=>f;(${client})();</script></body></html>`, {         // __name: 배포 묶음이 함수 이름을 지키려고 넣는 도우미 — 브라우저에는 없다
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex',
      'Content-Security-Policy': `default-src 'none'; style-src 'nonce-${n}'; script-src 'nonce-${n}'; connect-src 'self' ${PAGES}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` },
  });
}
export const LOGIN = '<main class="lone"><h1>모의 자동매매</h1><div class="c"><div class="m">등록한 폰의 지문으로 엽니다.</div><button class="w" data-op="login">지문으로 로그인</button></div><div id="msg" role="status"></div></main>';
export const ENROLL = '<main class="lone"><h1>이 폰 등록</h1><div class="c"><div class="m">한 번만 하면 됩니다.</div><button class="w" id="enroll">지문으로 등록</button><button class="w" id="go" data-op="login" hidden>지문으로 로그인</button></div><div id="msg" role="status"></div></main>';

const has = (x) => x !== null && x !== undefined && Number.isFinite(+x);
const won = (x) => (has(x) ? Math.round(+x).toLocaleString('en-US') : '-');
const signed = (x, f) => (x > 0 ? '+' : x < 0 ? '−' : '') + f(Math.abs(x)), dir = (x) => (x > 0 ? 'up' : x < 0 ? 'dn' : '');
/** 브라우저 코드가 쓰는 값. live: '' = 태블릿 상태 없음, 'on' = 지금 주문을 낸다, 'off' = 멈춤 */
export const clientData = (a, fresh = true) => ({ data: `${PAGES}/stock/data/`, allow: a.allow || [], cap: a.cap, limits: a.limits || {}, decided: a.decided || {}, watch: (a.watch || []).map((w) => w.sym), mine: (a.plans || []).map((p) => p.sym), live: a.v >= 2 ? (a.auto === 'execute' && a.server && !a.killed && fresh ? 'on' : 'off') : '', reasons: REASONS });

const ICON = { asset: '<path d="M12 3.500a8.500 8.500 0 108.500 8.500H12z"/><path d="M15.500 3.800a8.500 8.500 0 014.700 4.700h-4.700z"/>', find: '<circle cx="11" cy="11" r="6"/><path d="M16 16l4 4"/>', flow: '<circle cx="12" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="19" r="2"/><path d="M12 7v4M6 17v-3a3 3 0 013-3h6a3 3 0 013 3v3"/>',
  auto: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', log: '<path d="M6 4h12v16H6zM9 9h6M9 13h6"/>', back: '<path d="M15 5l-7 7 7 7"/>', stop: '<path d="M8.300 3.500h7.400l4.800 4.800v7.400l-4.800 4.800H8.300l-4.800-4.800V8.300z"/><path d="M9 12h6"/>',
  fp: '<path d="M6 17c1-1.800 1-3.500 1-5a5 5 0 0110 0c0 2.500-.2 4.500-1 6.500M12 12c0 3.500-.6 6-2 8.500M4 13v-1a8 8 0 0114.500-4.600M20 11.500c0 1.500 0 2.500-.2 3.800"/>' };
const SPRITE = `<svg hidden xmlns="http://www.w3.org/2000/svg">${Object.entries(ICON).map(([k, p]) => `<symbol id="i-${k}" viewBox="0 0 24 24">${p}</symbol>`).join('')}</svg>`;
const ic = (k) => `<svg class="ic" aria-hidden="true"><use href="#i-${k}"/></svg>`;
const NAV = `<nav aria-label="화면">${[['trade', 'asset', '자산'], ['cand', 'find', '종목'], ['buy', 'flow', '매수'], ['rule', 'auto', '자동'], ['log', 'log', '기록']].map(([g, i, t]) => `<button data-go="${g}">${ic(i)}${t}</button>`).join('')}</nav>`;
/** 손절~목표 사이에서 지금 가격의 자리. 스타일 속성은 보안 정책(CSP)이 막으므로 SVG 속성으로 그린다 */
const ladder = (st, tg, avg, px) => { if (![st, tg, px].every(has) || !(+tg > +st)) return ''; const x = (v) => (6 + Math.max(0, Math.min(1, (v - st) / (tg - st))) * 331).toFixed(1), a = has(avg) ? x(avg) : x(px), p = x(px);
  return `<svg class="ld" viewBox="0 0 343 20" role="img" aria-label="손절 ${won(st)}, 현재 ${won(px)}, 목표 ${won(tg)}"><rect x="6" y="8" width="331" height="4" rx="2" fill="var(--s3)"/><rect x="${Math.min(a, p)}" y="8" width="${Math.abs(p - a).toFixed(1)}" height="4" fill="var(--${+px >= +(has(avg) ? avg : px) ? 'up' : 'dn'})"/><rect x="${a - 1}" y="5" width="2" height="10" fill="var(--t2)"/><circle cx="${p}" cy="10" r="5" fill="var(--fg)"/></svg>`; };

/** 상태 화면. hb 가 없거나 묵었으면 켜짐으로 말하지 않는다. */
export function view(hb, cmds, now, esc, kill = null) {
  const a = hb && hb.app, age = hb ? Math.max(0, Math.round((now - hb.t) / 60000)) : null, fresh = !!hb && now - hb.t < STALE_MS, MSG = '<div id="msg" role="status"></div>', v2 = !!a && a.v >= 2;
  const canKill = a && !a.killed && !kill, top = (t, sub = '', back = '') => `<header class="top">${back}<div>${t}${sub ? `<div class="m">${sub}</div>` : ''}</div>${canKill ? `<button class="ib k" data-op="kill" aria-label="긴급 정지">${ic('stop')}</button>` : ''}</header>`;
  const none = (t) => `<div class="m">${t}</div>`, old = none('태블릿을 업데이트하면 보입니다.');
  const BOOKS = `<div class="c"><div class="r"><h2>가상 장부</h2><span class="m" id="bkd"></span></div><div class="m">유니콘·텐배거·가치. 계산만 하고 주문은 내지 않습니다.</div><div id="books" class="list"><div class="m">불러오는 중…</div></div></div>`;
  const FIND = (watch) => `<section data-tab="cand" hidden>${top('<h1>종목</h1>')}<div class="pad"><div class="seg" id="subs" role="group" aria-label="목록">${[['cand', '오늘 후보'], ['ai', 'AI 선택'], ['fav', '관심']].map(([k, t]) => `<button type="button" data-go="${k}">${t}</button>`).join('')}</div></div>
<div data-sub="cand" hidden><div class="c"><div class="r"><h2>점수 상위 20</h2><span class="m" id="asof"></span></div><div id="cand" class="list"></div></div>${watch}</div>
<div data-sub="ai" hidden><div class="c"><h2>Claude와 Gemini가 고른 종목</h2><div id="ais" class="list"><div class="m">불러오는 중…</div></div></div></div>
<div data-sub="fav" hidden><div class="pad"><label for="favq">관심종목 추가(이름이나 코드, 여러 개는 쉼표로)</label><div class="find"><input id="favq" list="favn" autocomplete="off"><button type="button" class="s g" id="favb">추가</button></div></div>
<div class="c"><div class="r"><h2>내 관심종목</h2><span class="m" id="favc"></span></div><div id="favs" class="list"><div class="m">불러오는 중…</div></div></div><div class="pad m"><p id="favd"></p>손절·목표는 넣은 날 가격과 평소 변동폭으로 계산한 잠정값입니다. 지금은 기록만 하고 알림은 보내지 않습니다.</div></div></section><datalist id="favn"></datalist>`;
  const wrap = (body) => `${SPRITE}${body}${MSG}${NAV}`;
  if (!a) { const t = `<div class="c"><div class="r"><h2>태블릿</h2><span class="p warn">상태 없음</span></div><div class="m">${hb ? '태블릿은 살아 있지만 새 프로그램이 아직 아닙니다. 태블릿에서 설치 명령을 실행하세요.' : '태블릿 신호를 받은 적이 없습니다.'}</div></div>`;
    return wrap(`<section data-tab="trade">${top('<h1>모의계좌</h1>')}${t}${BOOKS}</section>${FIND('')}${[['buy', '매수'], ['rule', '자동매매'], ['log', '기록']].map(([k, n]) => `<section data-tab="${k}" hidden>${top(`<h1>${n}</h1>`)}${t}</section>`).join('')}`); }
  const on = a.auto === 'execute', tog = cmds.find((c) => c.op === 'on' || c.op === 'off'), res = cmds.find((c) => c.op === 'resume'), HELD = ['entering', 'held', 'exiting'], held = a.plans.filter((p) => HELD.includes(p.status)).length;
  const asked = (op, id) => cmds.some((c) => c.op === op && c.id === id), others = cmds.filter((c) => !['cancel', 'close'].includes(c.op));
  const [pill, cls, note] = !fresh ? ['태블릿 응답 없음', 'bad', `마지막 신호 ${age}분 전. 마지막으로 받은 상태는 ${a.killed ? '긴급 정지' : on ? '켜짐' : '꺼짐'}입니다.`]
    : a.killed ? ['긴급 정지', 'bad', '계획과 규칙의 주문이 모두 멈춰 있습니다(손절 포함).']
      : on && a.server ? ['켜짐', 'ok', '평일 09:05~15:15, 5분마다 점검하고 모의 주문을 냅니다.']
        : on ? ['켜짐 · 점검 멈춤', 'warn', '태블릿의 주문 점검이 꺼져 있습니다.'] : ['꺼짐', '', '내가 적은 계획의 주문이 모두 멈춰 있습니다(손절 포함).'];
  const rules = !a.rules ? '<div class="c m">태블릿을 업데이트하면 보입니다.</div>' : a.rules.map((r) => {
    const q = cmds.find((c) => c.op === 'rule' && c.id.startsWith(r.id + ':')), cur = q ? q.id.split(':')[1] : r.auto, own = r.items.filter((x) => has(x.qty)), run = r.auto === 'execute' && a.server && !a.killed && !r.killed;
    const [pt, pc] = a.killed || r.killed ? ['긴급 정지', 'bad'] : !fresh ? ['태블릿 응답 없음', 'bad'] : r.auto === 'execute' ? (run ? ['모의 주문', 'ok'] : ['점검 멈춤', 'warn']) : r.auto === 'dry' ? ['계획만', ''] : ['꺼짐', ''];
    const seg = [['off', '꺼짐'], ['dry', '계획만'], ['execute', '모의 주문']].map(([k, t]) => `<button type="button" data-op="rule" data-id="${esc(r.id)}:${k}" aria-pressed="${cur === k}"${cur === k || (k === 'execute' && (a.killed || r.killed || !fresh)) ? ' disabled' : ''}>${t}</button>`).join('');
    const line = (k, v) => `<div class="r"><span class="m">${k}</span><span>${v}</span></div>`;
    const items = r.items.map((x) => { const g = has(x.px) && has(x.avg) && +x.avg ? (x.px / x.avg - 1) * 100 : null;
      return `<div class="i r"><span><b>${esc(x.n)}</b>${has(x.qty) ? `<br><span class="m">${won(x.qty)}주 · 산 값 ${won(x.avg)}</span>` : ''}</span><span>${has(x.qty) ? `<span class="${dir(g)}">${g === null ? '-' : `${signed(g, (y) => y.toFixed(1))}%`}</span>` : ''}${x.why ? `${has(x.qty) ? '<br>' : ''}<span class="${/필요|실패/.test(x.why) ? 'warn' : 'm'}">${esc(x.why)}</span>` : ''}</span></div>`; }).join('');
    return `<div class="c"><div class="r"><h2>${esc(r.ko)}</h2><span class="p ${pc}">${pt}</span></div><div class="m">${esc(r.about)}</div>
<div class="seg" role="group" aria-label="${esc(r.ko)} 단계">${seg}<button type="button" disabled>실계좌</button></div>${q ? '<div class="warn">바꾸는 요청을 보냈습니다. 보통 1~2분 걸립니다.</div>' : ''}${own.length && r.auto === 'execute' ? `<div class="m">끄면 보유 ${own.length}종목의 교체와 매도도 멈춥니다.</div>` : ''}
<h3>현황</h3>${line('투자금', `${won(r.cap)}원`)}${line('누적 수익(비용 빼기 전)', has(r.ret) ? `<b class="${dir(r.ret)}">${signed(+r.ret, (x) => x.toFixed(2))}%</b>` : '아직 없음')}${line('남은 현금', `${won(r.cash)}원`)}${line('종목표', r.day ? `${esc(r.day.slice(5).replace('-', '.'))} 기준 ${r.items.length}종목` : '없음')}${r.why ? `<div class="m">${esc(r.why)}</div>` : ''}
${items ? `<details class="i"><summary>${own.length ? `보유 ${own.length}종목과 예정` : '종목표 보기'}</summary>${items}</details>` : ''}</div>`;
  }).join('') || '<div class="c m">연결된 규칙이 없습니다.</div>';
  const want = tog ? tog.op === 'on' : on;                                                   // 보낸 요청이 있으면 그 반대를 누를 수 있게
  const sent = [...(kill ? ['긴급 정지'] : []), ...others.map((c) => LABEL[c.op])];
  const toggle = a.killed ? '' : want ? `${held ? `<div class="warn">끄면 보유 중 ${held}건의 손절·목표 매도도 멈춥니다.</div>` : ''}<button class="w g" data-op="off">자동매매 끄기</button>`
    : fresh ? '<button class="w" data-op="on">자동매매 켜기</button>' : '';
  const stop = a.killed ? (v2 && fresh && !res ? '<button class="w g" data-op="resume">긴급 정지 해제</button><div class="m">해제해도 자동매매는 꺼진 상태로 남습니다.</div>' : v2 ? '' : '<div class="m">해제는 태블릿에서 합니다.</div>')
    : kill ? '' : '<button class="w x" data-op="kill">긴급 정지</button>';
  const gates = (a.gates || []).length ? `<div class="c"><h2>안전장치</h2>${a.gates.map((g) => `<div class="i r"><span>${esc(g.ko)}</span><span class="${has(g.cur) ? (+g.cur >= g.max ? 'bad' : '') : 'm'}">${has(g.cur) ? `${(+g.cur).toFixed(1)}%` : '아직 안 잼'} <span class="m">한도 ${esc(g.max)}%</span></span></div>`).join('')}</div>` : '';
  const pos = a.pos || [], posOf = (p) => pos.find((x) => x.sym && x.sym === p.sym), gain = (p) => (has(p.px) && has(p.avg) && +p.avg ? (p.px - p.avg) * p.qty : null);
  const money = (p) => { const g = gain(p); return `<span>${won(p.px)}원<br><span class="${dir(g)}">${g === null ? '-' : `${signed(g, won)}원 (${signed((p.px / p.avg - 1) * 100, (x) => x.toFixed(1))}%)`}</span></span>`; };
  const plans = a.plans.map((p) => {
    const act = p.status === 'wait' ? (p.cancel || asked('cancel', p.id) ? '<div class="warn">취소 요청됨</div>' : `<button class="s g" data-op="cancel" data-id="${esc(p.id)}">계획 취소</button>`)
      : v2 && ['held', 'exiting'].includes(p.status) ? (p.close || asked('close', p.id) ? `<div class="warn">청산 요청됨${on && !a.killed ? ' · 다음 점검(장중)에 팝니다' : ' · 자동매매를 켜야 팔립니다'}</div>` : `<button class="s x" data-op="close" data-id="${esc(p.id)}">지금 청산</button>`) : '';
    const q = p.status === 'wait' ? null : posOf(p);
    return `<div class="i"><div class="r"><span><b class="nm">${esc(p.name || p.sym)}</b> <span class="p t">${esc(p.ko)}</span></span>${q ? money(q) : ''}</div>${q ? ladder(p.stop, p.target, q.avg, q.px) : ''}<div class="m">${p.status === 'wait' ? `살 가격 ${won(p.low)}~${won(p.high)}원 · ${esc(String(p.until || '').slice(5))}까지 · ` : ''}${has(p.held) && p.status !== 'wait' ? `보유 ${won(p.held)}/` : ''}${won(p.qty)}주${p.half ? ' · 절반 팖' : ''}<br>손절 ${won(p.stop)} · 목표 ${won(p.target)}</div>${p.blocked ? `<div class="warn">매수 막힘: ${esc(p.blocked)}</div>` : ''}${act}</div>`;
  }).join('');
  const rest = pos.filter((p) => !a.plans.some((q) => q.status !== 'wait' && q.sym && q.sym === p.sym)).map((p) => `<div class="i r"><span><b class="nm">${esc(p.name || p.sym)}</b><br><span class="m">${won(p.qty)}주 · 평균 ${won(p.avg)}</span></span>${money(p)}</div>`).join('');
  const priced = pos.filter((p) => gain(p) !== null), val = priced.reduce((t, p) => t + p.px * p.qty, 0), pl = priced.reduce((t, p) => t + gain(p), 0), known = !!a.pos && priced.length === pos.length;
  const risk = a.plans.filter((p) => HELD.includes(p.status) && has(p.held)).reduce((t, p) => { const q = posOf(p); return q && has(q.px) ? t + (q.px - p.stop) * p.held : NaN; }, 0);
  const todo = [...(sent.length ? [`<div class="i warn">${esc(sent.join(', '))} 요청을 보냈습니다. 태블릿이 받을 때까지 보통 1~2분 걸립니다.</div>`] : []), ...(a.last && !sent.length && now - a.last.n < 3600e3 ? [`<div class="i">${esc(a.last.text)}</div>`] : [])].join('');
  const days = {}; for (const o of a.orders || []) (days[String(o.at).slice(0, 5)] ||= []).push(o);
  const orders = Object.entries(days).map(([d, L]) => `<div class="c"><div class="r"><h2>${esc(d.replace('-', '월 '))}일</h2><span class="m">${L.length}건</span></div>${L.map((o) => `<div class="i r"><span><b class="nm">${esc(o.name || o.sym)}</b> <span class="${o.side === 'BUY' ? 'up' : 'dn'}">${o.side === 'BUY' ? '매수' : '매도'}</span> ${won(o.qty)}주<br><span class="m">${esc(String(o.at).slice(6))} · ${esc(o.why)}</span></span><span class="${o.st === '실패' ? 'bad' : ''}">${esc(o.st)}${has(o.px) ? `<br><span class="m">${won(o.px)}원</span>` : ''}</span></div>`).join('')}</div>`).join('');
  const done = a.done.map((p) => `<div class="i r"><span><b class="nm">${esc(p.name || p.sym)}</b><br><span class="m">${esc(p.why || p.ko)}</span></span><b class="${dir(p.R)}">${has(p.R) ? `${signed(+p.R, (x) => x.toFixed(2))}R` : '-'}</b></div>`).join('');
  const watch = (a.watch || []).map((w) => `<div class="i r"><span><b>${esc(w.name || w.sym)}</b><br><span class="m">${esc(w.at)}부터${w.note ? ` · ${esc(w.note)}` : ''}</span></span><button class="s g" data-op="unwatch" data-id="${esc(JSON.stringify({ sig: w.sig }))}">끝내기</button></div>`).join('');
  const field = (name, label, attr = '') => `<label>${label}<input name="${name}" autocomplete="off" ${attr}></label>`, num = 'inputmode="decimal"', seg = (k, L) => `<div class="seg">${L.map(([v, t]) => `<button type="button" data-${k}="${v}">${t}</button>`).join('')}</div>`;
  return wrap(`<section data-tab="trade">${top('<h1>모의계좌</h1>', fresh ? `태블릿 연결됨 · ${age}분 전` : `<span class="bad">태블릿 응답 없음 · ${age}분 전</span>`)}
<div class="pad"><div class="m">보유 평가액</div><div class="hero">${!v2 || !a.pos ? '-' : `${won(val)}원`}</div><div class="${dir(pl)}">${!v2 ? '태블릿을 업데이트하면 보입니다.' : !a.pos ? '모의 계좌 조회 기록이 없습니다.' : !pos.length ? '보유 종목 없음' : known ? `평가 손익 ${signed(pl, won)}원` : '일부 종목은 가격을 모릅니다.'}</div></div>
<div class="c"><div class="k3"><div><span class="m">보유</span><b>${v2 && a.pos ? `${pos.length}종목` : '-'}</b></div><div><span class="m">진행 중 계획</span><b>${a.plans.length}건</b></div><div><span class="m">모두 손절되면</span><b>${!held ? '없음' : Number.isFinite(risk) ? `−${won(risk)}` : '-'}</b></div></div></div>
<div class="c"><button class="go" data-go="rule"><h2>자동매매</h2><span class="${cls}">${pill}</span></button>${todo}</div>
<div class="c"><div class="r"><h2>내 계획</h2><span class="m">${esc(a.posAt || '')}</span></div>${plans || `${none('진행 중인 계획이 없습니다.')}<button class="w g" data-go="buy">매수할 종목 고르기</button>`}</div>
${rest ? `<div class="c"><h2>그 밖의 보유</h2>${rest}</div>` : ''}${BOOKS}</section>
${FIND(v2 ? `<div class="c"><h2>관망</h2>${watch || none('없습니다.')}</div>` : '')}
<section data-tab="buy" hidden>${top('<h1>매수</h1>', '모의계좌 · 위에서 아래로 고르기')}<div class="fl" id="${v2 ? 'flow' : ''}">${v2 ? '' : old}</div></section>
${!v2 ? '' : `<section data-tab="order" hidden>${top('<h1 id="otitle"></h1>', '<span id="osub"></span>', `<button class="ib bk" data-go="buy" aria-label="매수로 돌아가기">${ic('back')}</button>`)}<form id="plan"><div class="pad" id="opx"></div><div id="chart"></div>
<div class="pad"><h3>손절</h3>${seg('sl', [[3, '−3%'], [5, '−5%'], [7, '−7%'], [10, '−10%']])}<h3>목표(손실의 배수)</h3>${seg('rr', [[1.5, '1.5배'], [2, '2배'], [3, '3배']])}<h3>크기</h3>${seg('sty', [[0, '안정'], [1, '균형'], [2, '공격']])}
<details><summary class="mo">가격 직접 입력</summary><div class="two">${field('entryLow', '살 가격 아래', num)}${field('entryHigh', '살 가격 위', num)}${field('stop', '손절가', num)}${field('target', '목표가', num)}</div>${field('validDays', '기다리는 날수', 'inputmode="numeric" value="14"')}${field('thesis', '사는 이유(선택)', 'maxlength="200"')}${field('invalidation', '이게 보이면 접는다(선택)', 'maxlength="200"')}</details>
<div class="box" id="pcheck"></div><button type="button" class="w" id="psave" disabled>${ic('fp')}지문으로 모의 매수 등록</button></div></form></section>`}
<section data-tab="rule" hidden id="rules">${top('<h1>자동매매</h1>', '모의 전용 · 실계좌는 막혀 있음')}<div class="c"><div class="r"><h2>내 계획</h2><span class="p ${cls}">${pill}</span></div><div class="m">${note}</div>${sent.length ? `<div class="warn">${esc(sent.join(', '))} 요청을 보냈습니다.</div>` : ''}${toggle}${stop}</div>${rules}${gates}</section>
<section data-tab="log" hidden>${top('<h1>기록</h1>')}<div class="pad"><div class="seg"><button type="button" data-pane="ord" aria-pressed="true">주문</button><button type="button" data-pane="res" aria-pressed="false">성과</button></div></div><div data-in="ord">${!v2 ? `<div class="c">${old}</div>` : orders || `<div class="c">${none('아직 낸 주문이 없습니다.')}</div>`}</div><div data-in="res" hidden><div class="c"><h2>최근 결과</h2>${done || none('아직 끝난 계획이 없습니다.')}</div></div></section>`);
}
