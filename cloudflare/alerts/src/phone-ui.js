// 폰 페이지 화면 — 서버가 그리는 상태(view)와 브라우저에서 도는 코드(client). 인증·저장은 phone.js.
// 오늘 후보·주석·변동폭은 공개 화면(GitHub Pages)에 있는 파일을 브라우저가 직접 읽는다 — 태블릿·서버 부담 없음, 무료 CPU 한도와 무관.
const PAGES = 'https://wonithink-a11y.github.io';
const STALE_MS = 12 * 60e3;
export const LABEL = { login: '로그인', rule: '규칙 바꾸기', on: '자동매매 켜기', off: '자동매매 끄기', cancel: '계획 취소', close: '지금 청산', kill: '긴급 정지', resume: '긴급 정지 해제', new: '새 계획 저장', watch: '관망', unwatch: '관망 끝내기', reject: '기각', fav: '관심종목 추가', unfav: '관심종목 빼기' };
export const REASONS = { valuation: '가격이 비싸다', chart: '차트가 안 좋다', 'already-held': '이미 들고 있다', rebuttal: '반증을 보고 접었다', size: '자금·한도', other: '기타' };   // 태블릿 plans.REJECT_REASONS 와 같게

const CSS = `:root{--bg:#0c0e13;--fg:#f2f4f7;--card:#161a22;--mut:#8a93a3;--line:rgba(255,255,255,.07);--chip:#212734;--acc:#3b82f6;--acct:#7fb0ff;--up:#f04452;--dn:#5b9bff;--ok:#2fca8b;--bad:#f5616a;--warn:#f5b73b}
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0 auto;max-width:560px;padding:20px 16px calc(96px + env(safe-area-inset-bottom));background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;font-variant-numeric:tabular-nums;word-break:keep-all;overflow-wrap:anywhere}
h1{font-size:22px;margin:4px 0 16px}h2{font-size:17px;margin:0 0 4px}h3{font-size:14px;margin:14px 0 4px;color:var(--mut)}.c{background:var(--card);border-radius:18px;padding:18px;margin:0 0 12px}
.seg{display:grid;grid-template-columns:repeat(4,1fr);gap:4px;margin:14px 0 6px;background:var(--chip);border-radius:12px;padding:4px}.seg button{margin:0;padding:10px 2px;font-size:14px;background:none;color:var(--fg);border-radius:9px}.seg button[aria-pressed=true]{background:var(--acc);color:#fff;opacity:1}.seg button:disabled:not([aria-pressed=true]){color:var(--mut);opacity:.6}
.r{display:flex;justify-content:space-between;align-items:center;gap:12px}.r>:last-child{text-align:right}#books .r>:last-child{white-space:nowrap}.i{border-top:1px solid var(--line);padding:12px 0}.i:last-child{padding-bottom:0}h2+.i,.r+.i:first-of-type{margin-top:8px}.m{color:var(--mut);font-size:14px}
.p{display:inline-block;padding:4px 12px;border-radius:99px;background:var(--chip);font-size:14px;font-weight:700;white-space:nowrap}.p.t{padding:2px 9px;font-size:12px;margin:2px 4px 0 0}.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.up{color:var(--up)}.dn{color:var(--dn)}.c .warn{font-size:14px}
button,input,select{font:inherit}button{font-weight:700;border:0;border-radius:14px;min-height:48px;padding:0 18px;background:var(--acc);color:#fff}button:disabled{opacity:.45}.w{width:100%;margin-top:14px}.g{background:var(--chip);color:var(--fg)}.x{background:rgba(245,97,106,.14);color:var(--bad)}.s{min-height:44px;font-size:14px;margin:10px 8px 0 0}.r .s{margin:0;flex:none}
:focus-visible{outline:2px solid var(--acct);outline-offset:2px}
label{display:block;font-size:14px;color:var(--mut);margin-top:12px}input,select{width:100%;min-height:48px;margin-top:4px;padding:0 14px;border:1px solid var(--line);border-radius:12px;background:var(--bg);color:var(--fg)}.two{display:grid;grid-template-columns:1fr 1fr;gap:10px}
summary{list-style:none;cursor:pointer;min-height:44px}summary::-webkit-details-marker{display:none}
#msg{margin:0 2px 12px}#msg:empty{display:none}nav{position:fixed;left:0;right:0;bottom:0;background:var(--bg);border-top:1px solid var(--line);padding:6px 16px calc(6px + env(safe-area-inset-bottom));display:flex;justify-content:center}nav button{flex:1;max-width:187px;background:none;color:var(--mut)}nav button[aria-current]{color:var(--acct)}`;

/* 브라우저에서 돈다 — 바깥 변수를 쓰지 않는다(글자로 바꿔 보낸다). 데이터는 전부 textContent 로만 넣는다 */
function client() {
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const INAPP = '앱 안에서 열린 화면이라 지문을 쓸 수 없습니다. 오른쪽 위 ⋮ 메뉴에서 크롬(브라우저)으로 열어 주세요.';
  const D = JSON.parse(($('#d') || {}).textContent || '{}');
  let busy = false, editing = false;
  const msg = (t, c) => { const m = $('#msg'); m.textContent = t; m.className = c || 'm'; if (t && m.scrollIntoView) m.scrollIntoView({ block: 'center' }); };
  const b64 = (b) => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const why = (e) => (e.name === 'NotAllowedError' ? '지문 확인이 취소됐습니다.' : e.name === 'NotSupportedError' || (e.name === 'TypeError' && !window.PublicKeyCredential) || /Web Authentication service/.test(e.message) ? INAPP : e.message);
  async function post(p, o) {
    const r = await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(o) }), j = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(j.error || '서버 오류 ' + r.status);
    return j;
  }
  async function act(b, op, id) {
    if (busy) return;
    busy = true; b.disabled = true; msg('지문을 확인하는 중…');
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

  // ---- 탭
  const tabs = $$('[data-tab]');
  function show() {
    const want = location.hash.slice(1).split('=')[0], cur = tabs.some((t) => t.dataset.tab === want) ? want : 'trade';
    tabs.forEach((t) => { t.hidden = t.dataset.tab !== cur; });
    $$('[data-go]').forEach((b) => (b.dataset.go === cur ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current')));
    if (cur === 'cand') cand();
    if (cur === 'fav') fav();
    if (cur === 'trade') books();
  }

  // ---- 후보
  const h = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids.filter((x) => x !== '' && x !== null && x !== undefined)); return e; };
  const won = (x) => Math.round(x).toLocaleString('en-US');
  let LV = {}, loaded = false;
  async function cand() {
    const box = $('#cand');
    if (!box || loaded) return;
    loaded = true; box.textContent = '불러오는 중…';
    try {
      const get = async (f) => { const r = await fetch(D.data + f + '?t=' + Math.floor(Date.now() / 6e5)); if (!r.ok) throw Error('HTTP ' + r.status); return r.json(); };
      const [v, l] = await Promise.all([get('pipeline/latest.json'), get('trade-levels.json')]);
      LV = l.byTicker || {}; const allow = new Set(D.allow);
      $('#names').replaceChildren(...D.allow.filter((t) => LV[t]).map((t) => { const o = h('option', ''); o.value = t; o.label = LV[t].name; return o; }));
      const eps = Object.fromEntries((v.episodes || []).map((e) => [e.signalId, e])), day = String(v.asOf || '');
      $('#asof').textContent = '점수 상위 ' + v.today.length + ' · 기준일 ' + day.slice(4, 6) + '-' + day.slice(6);
      box.replaceChildren(...v.today.map((x) => item(x, eps[x.episodeSignalId] || {}, allow.has(x.ticker))));
    } catch (e) { loaded = false; box.textContent = '후보를 불러오지 못했습니다(' + e.message + '). 탭을 다시 눌러 주세요.'; }
  }
  function item(x, ep, ok) {
    const th = ep.thesis, rb = ep.rebuttal, hit = ((rb || {}).invalidations || []).filter((i) => i.triggeredAt).length, dec = D.decided[x.signalId] || (D.watch.includes(x.ticker) ? 'watch' : '');
    const pill = (t, c) => h('span', 'p t ' + (c || ''), t), flag = rb && { none: ['반증 없음', ''], caution: ['반증 주의', 'warn'], 'thesis-weak': ['논리 약함', 'bad'] }[rb.flag];
    const pills = h('div', '', x.isNew ? pill('새 후보') : '', flag ? pill(...flag) : pill('주석 없음'), hit ? pill('무효 조건 ' + hit, 'bad') : '', dec ? pill({ approve: '계획 저장됨', reject: '기각함', watch: '관망 중' }[dec], dec === 'watch' ? 'warn' : dec === 'approve' ? 'ok' : '') : '');
    const body = h('div', ''), li = (t, sub) => h('div', 'i', t, sub ? h('div', 'm', '“' + sub + '”') : '');
    const b = (t, cls, f) => { const e = h('button', cls, t); e.type = 'button'; e.onclick = () => f(e); return e; };
    const why2 = h('select', ''); why2.setAttribute('aria-label', '기각 사유'); why2.append(...Object.entries(D.reasons).map(([k, t]) => { const o = h('option', '', t); o.value = k; return o; }));
    const rej = h('div', '', why2, b('이 사유로 기각', 's x', (e) => act(e, 'reject', JSON.stringify({ sig: x.signalId, reason: why2.value })))); rej.hidden = true;
    body.append(ok ? b('계획 적기', 's', () => open(x.ticker, x.signalId, x.name)) : h('div', 'warn', '이 계정의 허용 종목이 아닙니다.'),
      dec === 'watch' ? '' : b('관망', 's g', (e) => act(e, 'watch', JSON.stringify({ sig: x.signalId, note: '' }))), b('기각', 's g', () => { rej.hidden = !rej.hidden; }), rej);
    if (th) body.append(h('h3', '', '논리'), ...(th.claims || []).map((c) => li(c.claim, c.quote)));
    if (rb && (rb.counters || []).length) body.append(h('h3', '', '반증'), ...rb.counters.map((c) => li(c.claim, c.quote)));
    if (rb && (rb.invalidations || []).length) body.append(h('h3', '', '이게 보이면 논리가 깨진 것'), ...rb.invalidations.map((i) => h('div', 'i', i.text, i.triggeredAt ? h('span', 'bad', ' 닿음 ' + i.triggeredAt) : '')));
    if (th || rb) body.append(h('div', 'm', 'AI 주석(' + String(ep.asOf || '').slice(4).replace(/(..)/, '$1-') + ' 기준) — 매매 신호가 아닙니다.'));
    return h('details', 'i', h('summary', '', h('div', 'r', h('span', '', x.rank + '. ', h('b', '', x.name || x.ticker), h('span', 'm', ' ' + x.ticker)), h('span', '', String(x.finalScore))), pills), body);
  }

  // ---- 가상 장부(PB-1.0) — 공개 화면의 요약 파일을 읽기만 한다. 모의계좌 성적과 섞지 않는다
  let bk = false;
  async function books() {
    const box = $('#books'); if (!box || bk) return; bk = true;
    const WHO = { claude: 'Claude 5종목', gemini: 'Gemini 5종목', rule: '규칙 후보 25종목' }, md = (d) => d.slice(5).replace('-', '.');
    const p = (x) => h('b', x > 0 ? 'up' : x < 0 ? 'dn' : '', sg(x, '%', 1)), line = (n, x) => h('div', 'r', h('span', '', n), h('span', '', p(x.total), h('span', 'm', ' 이번 달 ' + sg(x.month, '%', 1))));
    try {
      const r = await fetch(D.data + '../research/paper.json?t=' + Math.floor(Date.now() / 6e5)); if (!r.ok) throw Error('HTTP ' + r.status);
      const j = await r.json(), out = [];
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

  // ---- 관심종목
  let NM = null;
  const px = (x) => (x === null || x === undefined ? '-' : won(x)), sg = (x, u, k) => (x === null || x === undefined ? '-' : (x > 0 ? '+' : x < 0 ? '−' : '') + (k ? Math.abs(x).toFixed(k) : won(Math.abs(x))) + u);
  const row2 = (a, b) => h('div', 'r', h('span', 'm', a), h('span', '', b));
  async function fav() {
    const box = $('#favs'), q = /^#fav=([0-9A-Z,]+)$/.exec(location.hash);
    if (q && !$('#favq').value) $('#favq').value = q[1];
    if (!NM) { NM = {}; fetch(D.data + 'a5-latest.json').then((r) => r.json()).then((j) => { j.items.forEach((x) => { NM[x.n] = x.t; }); $('#favn').replaceChildren(...j.items.map((x) => { const o = h('option', ''); o.value = x.n; o.label = x.t; return o; })); }).catch(() => { NM = null; }); }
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
    body.append(row2('잠정 손절', px(x.s)), row2('잠정 목표', px(x.t)), row2('넣은 날 가격', px(x.base) + ' (' + new Date(x.at + 324e5).toISOString().slice(5, 10) + ')'), more, del);
    const e = h('details', 'i', h('summary', '', h('div', 'r', h('span', '', h('b', '', x.n), h('span', 'm', ' ' + x.c)), h('span', '', px(x.px), h('br', ''), h('span', x.pct > 0 ? 'up' : x.pct < 0 ? 'dn' : 'm', x.halt ? '거래정지' : sg(x.pct, '%', 2)))), h('div', '', ...hit.map((t) => h('span', 'p t warn', t)))), body);
    e.addEventListener('toggle', async () => {
      if (!e.open || got) return; got = true;
      try {
        const j = await (await fetch('/app/stock?c=' + x.c)).json(); if (j.error) throw Error(j.error);
        more.className = ''; more.replaceChildren(row2('시가총액', j.mcap || '-'), row2('PER / PBR', (j.per || '-') + ' / ' + (j.pbr || '-')), row2('52주', (j.lo52 || '-') + ' ~ ' + (j.hi52 || '-')), row2('외국인 5일', sg(j.foreign5, '주')), row2('기관 5일', sg(j.inst5, '주')),
          ...(j.fin.length ? [h('h3', '', '매출 / 영업이익 (억 원)'), ...j.fin.map((f) => row2(f.y, px(f.sales) + ' / ' + (f.op < 0 ? '−' + won(-f.op) : px(f.op))))] : []));
      } catch (z) { got = false; more.textContent = '자료를 받지 못했습니다. 접었다 다시 펼쳐 주세요.'; }
    });
    return e;
  }
  if ($('#favb')) $('#favb').onclick = () => {
    const v = $('#favq').value.trim(), codes = v.split(',').map((s) => s.trim()).filter(Boolean).map((s) => (NM && NM[s]) || s.toUpperCase());
    if (!codes.length || codes.some((c) => !/^[0-9A-Z]{6}$/.test(c))) return msg('종목 이름을 목록에서 고르거나 6자리 코드를 넣으세요.', 'warn');
    if (codes.length > 20) return msg('한 번에 20개까지 추가할 수 있습니다.', 'warn');
    act($('#favb'), 'fav', [...new Set(codes)].join(','));
  };

  // ---- 새 계획
  const f = $('#plan'), F = ['symbol', 'entryLow', 'entryHigh', 'stop', 'target', 'riskPct', 'validDays', 'invalidation', 'thesis', 'tag'];
  let sig = '';
  function fill(t) {                                                    // 규칙 계산값(태블릿 stockcard.levels 와 같은 식): 진입 −1%~현재가, 손절 3×변동폭, 목표 1.5배
    const l = LV[t]; if (!l || !l.atr14) return;
    const hi = Math.round(l.price), lo = Math.round(l.price * 0.99), st = Math.round(hi - 3 * l.atr14); if (st <= 0) return;
    f.entryLow.value = lo; f.entryHigh.value = hi; f.stop.value = st; f.target.value = Math.round(hi + 1.5 * (hi - st));
  }
  function open(t, s, name) {
    editing = true; sig = s || ''; f.hidden = false; f.reset(); f.symbol.value = t || ''; f.symbol.readOnly = !!s;
    $('#ptitle').textContent = '새 계획' + (name ? ' · ' + name : ''); if (t) fill(t); check(); f.scrollIntoView({ block: 'start' });
  }
  function check() {
    const v = Object.fromEntries(F.map((k) => [k, f[k].value.trim().replace(/,/g, '')])), n = (k) => (/^\d+(\.\d+)?$/.test(v[k]) ? +v[k] : NaN), out = [], l = LV[v.symbol = v.symbol.toUpperCase()];
    if (!v.entryHigh) v.entryHigh = v.entryLow;
    const [lo, hi, st, tg, rk] = ['entryLow', 'entryHigh', 'stop', 'target', 'riskPct'].map(n); let err = '';
    if (!D.allow.includes(v.symbol)) err = '허용 종목의 6자리 코드를 넣으세요.';
    else if ([lo, hi, st, tg, rk].some((x) => !(x > 0))) err = '가격과 손실 한도를 숫자로 채우세요.';
    else if (!(st < lo && lo <= hi && hi < tg)) err = '순서가 맞아야 합니다: 손절 < 진입 하단 ≤ 진입 상단 < 목표';
    else if (rk > 5) err = '1회 손실 한도는 5% 이하입니다.';
    const q = err ? 0 : Math.floor(D.cap * rk / 100 / (hi - st)), val = q * hi, lim = Math.min(D.limits.max_order_value || Infinity, D.limits.max_position_value || Infinity);
    if (!err && q < 1) err = '수량이 0주입니다. 손절 폭을 줄이거나 손실 한도를 올리세요.';
    if (!err && val > lim) err = '주문 금액 ' + won(val) + '원이 한도 ' + won(lim) + '원을 넘습니다. 손실 한도 %를 낮추세요.';
    if (l) out.push(['m', l.name + ' · 종가 ' + won(l.price) + '원 (' + l.asOf.slice(4, 6) + '-' + l.asOf.slice(6) + ')']);
    if (err) out.push(['warn', err]);
    else {
      out.push(['', q + '주 · 약 ' + won(val) + '원 · 손절되면 약 −' + won(q * (hi - st)) + '원 · 손익비 1:' + ((tg - hi) / (hi - st)).toFixed(2)]);
      if (l && l.price >= lo && l.price <= hi) out.push(['warn', '종가가 진입 구간 안입니다. 자동매매가 켜져 있으면 다음 점검에 바로 살 수 있습니다.']);
      if (l && l.atr14) { const k = (hi - st) / l.atr14; out.push([k < 1 ? 'warn' : 'm', '손절 폭은 하루 평균 변동폭의 ' + k.toFixed(1) + '배' + (k < 1 ? '입니다. 평소 흔들림만으로 걸릴 수 있습니다.' : '')]); }
    }
    $('#pcheck').replaceChildren(...out.map(([c, t]) => h('div', c, t))); $('#psave').disabled = !!err;
    return v;
  }
  if (f) {
    f.addEventListener('submit', (e) => e.preventDefault());
    f.addEventListener('input', (e) => { if (e.target === f.symbol && f.symbol.value.length === 6) fill(f.symbol.value.toUpperCase()); check(); });
    $('#psave').onclick = () => { const v = check(); if (!$('#psave').disabled) act($('#psave'), 'new', JSON.stringify({ ...v, ...(sig ? { sig } : {}) })); };
    $('#pclose').onclick = () => { f.hidden = true; editing = false; };
    $('#pnew').onclick = () => open('', '', '');
  }

  document.addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    if (b.id === 'enroll') enroll(b); else if (b.dataset.go) { location.hash = b.dataset.go; scrollTo(0, 0); } else if (b.dataset.op) act(b, b.dataset.op, b.dataset.id || '');
  });
  if (tabs.length) { addEventListener('hashchange', show); show(); setInterval(() => { if (!busy && !editing && !document.hidden && !$('#books details[open],#rules details[open]') && !/^#(cand|fav)/.test(location.hash)) location.reload(); }, 30000); }
  if (/; wv\)/.test(navigator.userAgent) && $('#msg') && !$('#msg').textContent) msg(INAPP, 'warn');       // 텔레그램 등 앱 안 브라우저(WebView)는 패스키가 안 된다(2026-12-26 실측)
}

export function html(body, data) {
  const n = crypto.randomUUID();
  return new Response(`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#0c0e13"><title>모의 자동매매</title><style nonce="${n}">${CSS}</style><body>${body}${
    data ? `<script type="application/json" id="d">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>` : ''}<script nonce="${n}">const __name=(f)=>f;(${client})();</script></body></html>`, {         // __name: 배포 묶음이 함수 이름을 지키려고 넣는 도우미 — 브라우저에는 없다
    headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff', 'X-Robots-Tag': 'noindex',
      'Content-Security-Policy': `default-src 'none'; style-src 'nonce-${n}'; script-src 'nonce-${n}'; connect-src 'self' ${PAGES}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'` },
  });
}
export const LOGIN = '<h1>모의 자동매매</h1><div class="c"><div class="m">등록한 폰의 지문으로 엽니다.</div><button class="w" data-op="login">지문으로 로그인</button></div><div id="msg" role="status"></div>';
export const ENROLL = '<h1>이 폰 등록</h1><div class="c"><div class="m">한 번만 하면 됩니다.</div><button class="w" id="enroll">지문으로 등록</button><button class="w" id="go" data-op="login" hidden>지문으로 로그인</button></div><div id="msg" role="status"></div>';

const has = (x) => x !== null && x !== undefined && Number.isFinite(+x);
const won = (x) => (has(x) ? Math.round(+x).toLocaleString('en-US') : '-');
const signed = (x, f) => (x > 0 ? '+' : x < 0 ? '−' : '') + f(Math.abs(x)), dir = (x) => (x > 0 ? 'up' : x < 0 ? 'dn' : '');
/** 브라우저 코드가 쓰는 값 */
export const clientData = (a) => ({ data: `${PAGES}/stock/data/`, allow: a.allow || [], cap: a.cap, limits: a.limits || {}, decided: a.decided || {}, watch: (a.watch || []).map((w) => w.sym), reasons: REASONS });

/** 상태 화면. hb 가 없거나 묵었으면 켜짐으로 말하지 않는다. */
export function view(hb, cmds, now, esc, kill = null) {
  const a = hb && hb.app, age = hb ? Math.max(0, Math.round((now - hb.t) / 60000)) : null, fresh = !!hb && now - hb.t < STALE_MS, MSG = '<div id="msg" role="status"></div>';
  const BOOKS = `<div class="c"><div class="r"><h2>가상 장부</h2><span class="m" id="bkd"></span></div><div class="m">유니콘·텐배거·가치. 계산만 하고 주문은 내지 않습니다.</div><div id="books" class="list"><div class="m">불러오는 중…</div></div></div>`;
  const FAV = `<section data-tab="fav" hidden><div class="c"><h2>관심종목 추가</h2><label>종목 이름이나 코드(여러 개는 쉼표로)<input id="favq" list="favn" autocomplete="off"></label><datalist id="favn"></datalist><button type="button" class="w" id="favb">지문으로 추가</button></div>
<div class="c"><div class="r"><h2>내 관심종목</h2><span class="m" id="favc"></span></div><div id="favs" class="list"><div class="m">불러오는 중…</div></div></div><div class="m" id="favd"></div><div class="m">손절·목표는 넣은 날 가격과 평소 변동폭으로 계산한 잠정값입니다. 지금은 기록만 하고 알림은 보내지 않습니다.</div></section>`;
  if (!a) return `<h1>모의 자동매매</h1>${MSG}<section data-tab="trade"><div class="c"><div class="r"><h2>태블릿</h2><span class="p warn">상태 없음</span></div><div class="m">${hb ? '태블릿은 살아 있지만 새 프로그램이 아직 아닙니다. 태블릿에서 설치 명령을 실행하세요.' : '태블릿 신호를 받은 적이 없습니다.'}</div></div>${BOOKS}</section>${FAV}<nav aria-label="화면"><button data-go="trade">매매</button><button data-go="fav">관심</button></nav>`;
  const v2 = a.v >= 2, on = a.auto === 'execute', tog = cmds.find((c) => c.op === 'on' || c.op === 'off'), res = cmds.find((c) => c.op === 'resume'), held = a.plans.filter((p) => ['entering', 'held', 'exiting'].includes(p.status)).length;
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
  const wait = sent.length ? `<div class="c"><div class="warn">${esc(sent.join(', '))} 요청을 보냈습니다. 태블릿이 받을 때까지 보통 1~2분 걸립니다.</div></div>` : '';
  const last = a.last && !sent.length && now - a.last.n < 3600e3 ? `<div class="c m">${esc(a.last.text)}</div>` : '';
  const toggle = a.killed ? '' : want ? `${held ? `<div class="warn">끄면 보유 중 ${held}건의 손절·목표 매도도 멈춥니다.</div>` : ''}<button class="w g" data-op="off">자동매매 끄기</button>`
    : fresh ? '<button class="w" data-op="on">자동매매 켜기</button>' : '';
  const stop = a.killed ? (v2 && fresh && !res ? '<button class="w g" data-op="resume">긴급 정지 해제</button><div class="m">해제해도 자동매매는 꺼진 상태로 남습니다.</div>' : v2 ? '' : '<div class="m">해제는 태블릿에서 합니다.</div>')
    : kill ? '' : '<button class="w x" data-op="kill">긴급 정지</button>';
  const gates = (a.gates || []).length ? `<div class="c"><h2>위험 관문</h2>${a.gates.map((g) => `<div class="i r"><span>${esc(g.ko)}</span><span class="${has(g.cur) ? (+g.cur >= g.max ? 'bad' : '') : 'm'}">${has(g.cur) ? `${(+g.cur).toFixed(1)}%` : '아직 안 잼'} <span class="m">한도 ${esc(g.max)}%</span></span></div>`).join('')}</div>` : '';
  const plans = a.plans.map((p) => {
    const act = p.status === 'wait' ? (p.cancel || asked('cancel', p.id) ? '<div class="warn">취소 요청됨</div>' : `<button class="s g" data-op="cancel" data-id="${esc(p.id)}">계획 취소</button>`)
      : v2 && ['held', 'exiting'].includes(p.status) ? (p.close || asked('close', p.id) ? `<div class="warn">청산 요청됨${on && !a.killed ? ' · 다음 점검(장중)에 팝니다' : ' · 자동매매를 켜야 팔립니다'}</div>` : `<button class="s x" data-op="close" data-id="${esc(p.id)}">지금 청산</button>`) : '';
    return `<div class="i"><div class="r"><b>${esc(p.name || p.sym)}</b><span class="p">${esc(p.ko)}</span></div><div class="m">진입 ${won(p.low)}~${won(p.high)}원 · ${has(p.held) && p.status !== 'wait' ? `보유 ${won(p.held)}/` : ''}${won(p.qty)}주${p.half ? ' · 절반 팖' : ''}<br>손절 ${won(p.stop)} · 목표 ${won(p.target)} · ${esc(String(p.until || '').slice(5))}까지</div>${p.blocked ? `<div class="warn">매수 막힘: ${esc(p.blocked)}</div>` : ''}${act}</div>`;
  }).join('');
  const pos = a.pos && a.pos.map((p) => { const g = has(p.px) && has(p.avg) && +p.avg ? (p.px - p.avg) * p.qty : null; return `<div class="i r"><span><b>${esc(p.name || p.sym)}</b><br><span class="m">${won(p.qty)}주 · 평균 ${won(p.avg)}</span></span><span>${won(p.px)}원<br><span class="${dir(g)}">${g === null ? '-' : `${signed(g, won)}원 (${signed((p.px / p.avg - 1) * 100, (x) => x.toFixed(1))}%)`}</span></span></div>`; }).join('');
  const orders = (a.orders || []).map((o) => `<div class="i r"><span><b class="${o.side === 'BUY' ? 'up' : 'dn'}">${o.side === 'BUY' ? '매수' : '매도'}</b> ${esc(o.name || o.sym)} ${won(o.qty)}주<br><span class="m">${esc(o.at)} · ${esc(o.why)}</span></span><span class="${o.st === '실패' ? 'bad' : ''}">${esc(o.st)}${has(o.px) ? `<br><span class="m">${won(o.px)}원</span>` : ''}</span></div>`).join('');
  const done = a.done.map((p) => `<div class="i r"><span>${esc(p.name || p.sym)}<br><span class="m">${esc(p.why || p.ko)}</span></span><b class="${dir(p.R)}">${has(p.R) ? `${signed(+p.R, (x) => x.toFixed(2))}R` : '-'}</b></div>`).join('');
  const watch = (a.watch || []).map((w) => `<div class="i r"><span><b>${esc(w.name || w.sym)}</b><br><span class="m">${esc(w.at)}부터${w.note ? ` · ${esc(w.note)}` : ''}</span></span><button class="s g" data-op="unwatch" data-id="${esc(JSON.stringify({ sig: w.sig }))}">끝내기</button></div>`).join('');
  const none = (t) => `<div class="m">${t}</div>`, old = none('태블릿을 업데이트하면 보입니다.');
  const field = (name, label, attr = '') => `<label>${label}<input name="${name}" autocomplete="off" ${attr}></label>`, num = 'inputmode="decimal"';
  return `<h1>모의 자동매매</h1>${MSG}${wait}${last}
<section data-tab="trade"><div class="c"><div class="r"><h2>내 계획 자동매매</h2><span class="p ${cls}">${pill}</span></div><div class="m">${note}</div>${toggle}${stop}</div>
<div class="c"><div class="r"><h2>진행 중인 계획</h2><span class="m">${a.plans.length}건</span></div>${plans || none('없습니다. 후보 탭에서 새 계획을 적을 수 있습니다.')}</div>
<div class="c"><div class="r"><h2>모의계좌 보유</h2><span class="m">${esc(a.posAt || '')}</span></div>${!v2 ? old : pos === null || pos === undefined ? none('모의 계좌 조회 기록이 없습니다.') : pos || none('없습니다.')}</div>${BOOKS}${gates}<div class="m">태블릿 신호 ${age}분 전</div></section>
<section data-tab="cand" hidden>${!v2 ? `<div class="c">${old}</div>` : `<form class="c" id="plan" hidden><div class="r"><h2 id="ptitle">새 계획</h2><button type="button" class="s g" id="pclose">닫기</button></div>
${field('symbol', '종목코드', 'maxlength="6" list="names" autocapitalize="characters"')}<datalist id="names"></datalist><div class="two">${field('entryLow', '진입 하단', num)}${field('entryHigh', '진입 상단', num)}${field('stop', '손절가', num)}${field('target', '목표가', num)}${field('riskPct', '1회 손실 한도 %', `${num} value="1"`)}${field('validDays', '진입 대기 일수', 'inputmode="numeric" value="14"')}</div>
${field('thesis', '근거 한 줄 (선택)', 'maxlength="200"')}${field('invalidation', '무효 조건 (선택)', 'maxlength="200"')}${field('tag', '분류 (선택)', 'maxlength="20"')}<div class="m">미리 채운 가격은 규칙 계산값입니다(손절 = 하루 변동폭의 3배, 목표 = 손절 폭의 1.5배). 고칠 수 있습니다.</div><h3>점검</h3><div id="pcheck"></div><button type="button" class="w" id="psave" disabled>지문으로 저장</button></form>
<div class="c"><div class="r"><h2>오늘 후보</h2><span class="m" id="asof"></span></div><div id="cand" class="list"></div><button type="button" class="w g" id="pnew">종목코드로 직접 적기</button></div>
<div class="c"><h2>관망</h2>${watch || none('없습니다.')}</div>`}</section>
<section data-tab="rule" hidden id="rules">${rules}<div class="m">규칙이 매달 고른 종목을 모의계좌로 사고팝니다. 실계좌는 아직 막혀 있습니다.</div></section>
${FAV}<section data-tab="log" hidden><div class="c"><h2>주문 기록</h2>${!v2 ? old : orders || none('아직 낸 주문이 없습니다.')}</div><div class="c"><h2>최근 결과</h2>${done || none('아직 끝난 계획이 없습니다.')}</div></section>
<nav aria-label="화면"><button data-go="trade">매매</button><button data-go="cand">후보</button><button data-go="rule">규칙</button><button data-go="fav">관심</button><button data-go="log">기록</button></nav>`;
}
