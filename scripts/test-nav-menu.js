// 대시보드 메뉴(5개)와 '한눈에' 계산 — docs/index.html 에서 구간을 그대로 떼어 돌린다.
const fs = require('fs'), assert = require('assert'), path = require('path');
const h = fs.readFileSync(path.join(__dirname, '..', 'docs', 'index.html'), 'utf8');
const cut = (a, b) => { const i = h.indexOf(a), j = h.indexOf(b, i); assert.ok(i > 0 && j > i, a); return h.slice(i, j); };

const nav = new Function('LIVE_SERVER', 'RR_LOCAL', cut('const TRADE_URL', 'const NAV_ICON') + '; return { NAV_GROUPS, MORE, NAV_HIDDEN, navShown, TRADE_URL };')(false, false);
assert.deepStrictEqual(nav.NAV_GROUPS.map(g => g[1]), ['오늘', '종목', '시장', '내 매매', '더보기']);
const ids = nav.NAV_GROUPS.flatMap(g => g[2].map(t => t[0]));
assert.strictEqual(new Set(ids).size, ids.length, '같은 화면이 두 메뉴에 있다');
const drawn = new Set([...cut('function render() {', 'renderStockModal();').matchAll(/state\.tab === '(\w+)'\) el\.innerHTML/g)].map(m => m[1]).concat('backtest'));   // backtest = 마지막 else
assert.deepStrictEqual([...drawn].filter(k => !ids.includes(k)), [], '메뉴에서 갈 수 없는 화면');
assert.deepStrictEqual(ids.filter(k => !drawn.has(k)), [], '메뉴에는 있는데 그리는 코드가 없는 화면');
for (const [k, to] of Object.entries(nav.NAV_HIDDEN)) assert.ok(ids.includes(k) && ids.includes(to) && !nav.NAV_HIDDEN[to], k);
assert.ok([...h.matchAll(/data-goto="(\w+)"/g)].every(m => ids.includes(m[1])), '없는 화면으로 가는 버튼');

const { homeTiles, homeEvents, secRank } = new Function(cut('// <home-calc>', '// </home-calc>') + '; return { homeTiles, homeEvents, secRank };')();
const t = homeTiles([{ n: 'a', v: 60 }, { n: 'b', v: 30 }, { n: 'c', v: 10 }, { n: 'z', v: 0 }], 300, 200);
assert.deepStrictEqual(t.map(x => x.n), ['a', 'b', 'c']);
t.forEach((x, i) => { assert.ok(Math.abs(x.w * x.h / 100 - [60, 30, 10][i]) < 1e-9, '넓이 = 값'); assert.ok(x.x >= 0 && x.x + x.w <= 100 + 1e-9 && x.y + x.h <= 100 + 1e-9); });
assert.deepStrictEqual(homeTiles([], 300, 200), []);
const ev = homeEvents([{ date: '2026-12-25', title: '지남', scope: 'macro' }, { date: '2026-12-29', title: '배당락일', scope: 'watch', market: 'KR', name: 'B' }, { date: '2026-12-28', title: '배당락일', scope: 'watch', market: 'KR', name: 'A' },
  { date: '2026-12-29', title: '배당락일', scope: 'watch', market: 'KR', name: 'C' }, { date: '2026-12-28', title: '실적', scope: 'watch', market: 'US', name: 'X' }], '2026-12-26', 5);
assert.deepStrictEqual(ev.map(e => [e.date, e.names.length]), [['2026-12-28', 1], ['2026-12-29', 2]]);
const rk = secRank({ groups: [{ group: 'a', capRet: { '1d': -0.02 } }, { group: 'b', capRet: { '1d': 0.04 } }, { group: 'c', capRet: { '1d': null } }, { group: 'd' }], capBenchmark: { '1d': 0.01 } }, '1d');
assert.deepStrictEqual(rk.map(x => [x.n, x.w]), [['b', 50], ['시장 전체', 12.5], ['a', 25]], '큰 순 · 시장 줄 제자리 · 값 없는 업종 제외');
assert.deepStrictEqual(secRank({}, '1d'), []);
console.log('OK 메뉴 5개 · 화면', ids.length);
