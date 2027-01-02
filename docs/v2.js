// v2 화면(구조·그래픽만) — 주소에 ?v=2 가 있을 때만 켜진다. 자료·점수·화면 내용은 index.html 것을 그대로 쓴다.
// 되돌리기: index.html 의 <script src="v2.js"> 한 줄과 이 파일·design/v2.css 를 지운다. 백업 태그 site-v1-2027-01-02.
(() => {
  if (new URLSearchParams(location.search).get('v') !== '2') return;
  document.documentElement.dataset.v2 = '';
  document.head.insertAdjacentHTML('beforeend', '<link rel="stylesheet" href="design/v2.css?v=2">');
  document.getElementById('updated').insertAdjacentHTML('beforebegin', '<a class="v2-old" href="./">기존 화면</a>');

  const label = Object.fromEntries(NAV_GROUPS.flatMap(g => g[2]));
  const t = ids => ids.split(' ').map(id => [id, label[id]]);
  // 탭 → [묶음 이름, 화면들]. '더보기'의 화면은 전부 여기 어딘가에 있다.
  const SEG = {
    today: [['오늘', t('home day today events news mreport yt')]],
    stock: [['고르기', t('scores picks a5 holdings live')], ['기록', t('reco breakout disclosures opinions rr')]],
    market: [['흐름', t('sector flows regime supply cycle')], ['기관', t('holders us13f')], ['ETF·크립토', t('etfwatch etf crypto cryptolab')]],
    lab: [['리서치', [['lab', '리서치 홈']]], ['검증·기타', t('backtest research links')]],
  };
  const names = { today: '오늘', stock: '종목', market: '시장', lab: '리서치', trade: '내 매매' };
  NAV_GROUPS.splice(0, NAV_GROUPS.length, ...Object.keys(names).map(k => [k, names[k], (SEG[k] || []).flatMap(s => s[1])]));
  NAV_GROUPS.forEach(g => g[2].forEach(x => TAB_IDS.add(x[0])));
  NAV_ICON.lab = '<path d="M9 3h6"/><path d="M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/><path d="M7.5 15h9"/>';
  if (NAV_HIDDEN.rr) NAV_HIDDEN.rr = 'opinions';   // 공개 사이트에서 숨는 화면 → 대신 켤 메뉴
  if (state.tab === 'more') state.tab = 'lab';

  const segLast = {};
  window.renderNav = () => {
    const g = NAV_GROUPS.find(x => x[2].some(y => y[0] === state.tab)) || NAV_GROUPS[0];
    const on = NAV_HIDDEN[state.tab] || state.tab, segs = SEG[g[0]];
    const seg = segs.find(s => s[1].some(y => y[0] === on)) || segs[0];
    lastSub[g[0]] = on; segLast[g[0] + seg[0]] = on;
    const btn = y => `<button data-tab="${y[0]}"${y[0] === on ? ' class="active" aria-current="page"' : ''}>${y[1]}</button>`;
    const chips = navShown(seg[1]);
    document.getElementById('pgTitle').textContent = g[1];
    document.getElementById('nav').innerHTML = NAV_GROUPS.map(x => x[0] === 'trade' ? `<a href="${TRADE_URL}" target="_blank" rel="noopener noreferrer">${navIcon(x[0])}<span>${x[1]}</span></a>`
      : `<button data-navgroup="${x[0]}"${x[0] === g[0] ? ' class="active" aria-current="page"' : ''}>${navIcon(x[0])}<span>${x[1]}</span></button>`).join('');
    document.getElementById('subnav').innerHTML = (segs.length > 1 ? `<div class="v2-seg">${segs.map(s => `<button data-tab="${segLast[g[0] + s[0]] || s[1][0][0]}"${s === seg ? ' class="on" aria-current="true"' : ''}>${s[0]}</button>`).join('')}</div>` : '')
      + (chips.length > 1 ? `<div class="v2-chips">${chips.map(btn).join('')}</div>` : '');
    document.getElementById('side').innerHTML = NAV_GROUPS.filter(x => x[2].length).map(x => `<div><div class="grp">${x[1]}</div>${navShown(x[2]).map(btn).join('')}</div>`).join('');
  };

  const homeV1 = renderHome;
  const parse = () => { const d = document.createElement('div'); d.innerHTML = homeV1(); return d; };
  const sec = (d, title) => [...d.querySelectorAll('.hx > section')].find(s => s.querySelector('h2')?.textContent === title);
  window.renderHome = () => {
    const d = parse(), a = sec(d, '오른 종목 · 내린 종목'), b = sec(d, '외국인 코스피 순매수');
    if (a && b) { const hero = document.createElement('div'); hero.className = 'v2-hero'; a.before(hero); hero.append(a, b); }   // 핵심 숫자 둘만 한 판에
    const ai = sec(d, '세 AI 검토'), rv = dayP.rev;
    if (ai && rv) ai.innerHTML = `<div class="hx-h"><h2>세 AI 검토</h2><button data-goto="lab">${rv.date.slice(5).replace('-', '.')} 전체 ›</button></div>`   // 긴 목록은 리서치 탭으로
      + rv.groups.map(g => `<button class="hx-c" data-goto="lab"><span>${esc(g.n)}</span><span class="muted">${g.items.length}곳</span></button>`).join('');
    sec(d, '다가오는 일정')?.querySelectorAll('.hx-e').forEach((x, i) => { if (i > 2) x.remove(); });
    return d.innerHTML;
  };

  const PAGES = [['research/', '후보 비교', '유니콘·텐배거·가치 후보'], ['research/paper.html', '가상 장부', ''], ['research/watch.html', '관찰 목록', ''],
    ['research/industry-map.html', '산업지도', ''], ['research/reports.html', '리포트', '종목·섹터·세 AI'], ['paper-trading/', '모의투자', '']];
  const renderV1 = render;
  window.render = () => {
    if (state.tab !== 'lab') return renderV1();
    const ai = sec(parse(), '세 AI 검토');
    document.getElementById('content').innerHTML = `<div class="v2-lab"><section class="card">${PAGES.map(([h, n, s]) => `<a class="hx-e" href="${h}"><span><b>${n}</b>${s ? ` <span class="muted">${s}</span>` : ''}</span><span class="muted" aria-hidden="true">›</span></a>`).join('')}</section><div class="hx">${ai ? ai.outerHTML : '<p class="muted">불러오는 중…</p>'}</div></div>`;
  };

  renderNav();
  render();
})();
