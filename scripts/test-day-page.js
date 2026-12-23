// '하루' 화면의 순수 계산 검사 — docs/index.html 의 `// <day-calc>` ~ `// </day-calc>` 구간을 그대로 떼어 돌린다.
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'docs/index.html'), 'utf8');
const src = html.split('// <day-calc>')[1].split('// </day-calc>')[0].replace(/^[^\n]*\n/, '');
const { dayPages, dayTimeline, dayAhead } = new Function(src + '\nreturn { dayPages, dayTimeline, dayAhead };')();

const pg = dayPages(['2026-12-18-us.md', '2026-12-21-kr.md', '2026-12-21-us.md', '2026-12-22-kr.md', '2026-12-22-us.md', 'x.md']);
assert.deepStrictEqual(pg.map(p => [p.day, p.kr || '', p.us || '']), [
  ['2026-12-23', '', '2026-12-22-us.md'],                       // 한국장 전 아침: 간밤 미국장만
  ['2026-12-22', '2026-12-22-kr.md', '2026-12-21-us.md'],
  ['2026-12-21', '2026-12-21-kr.md', '2026-12-18-us.md'],       // 월요일은 금요일 미국장을 이어받는다
]);
const ev = (timeKST, text) => ({ timeKST, text });
const s = { causes: [{ evidence: [ev('2026-12-23T13:00', 'b'), ev('2026-12-23T15:58', '마감 뒤')] },
  { evidence: [ev('2026-12-23T09:33', 'a'), { ...ev('2026-12-23T13:00', 'c') }, ev('2026-12-22T10:00', '전날'), ev('2026-12-23T00:00', '시각 모름')] }] };
assert.deepStrictEqual(dayTimeline(s, null, '2026-12-23').map(x => x.hm + x.text), ['09:33a', '13:00b']);
assert.deepStrictEqual(dayTimeline(null, null, '2026-12-23'), []);
const nw = (h, title) => ({ pubKST: `2026-12-23T${h}+09:00`, title, link: 'u' });
const news = { news: { items: [nw('09:06', '코스피 반등 시험대 - 가'), nw('09:40', '코스피 외국인 매수에 5300선 회복 - 나'), nw('09:44', '코스피 장 초반 5300선 회복 - 다'),
  nw('09:49', '[특징주] 어느회사 코스닥 상장 첫날 5300선 회복 - 라'), nw('09:35', '외국인 매도에 코스피 장중 5300선 붕괴 - 전날재탕'), nw('13:13', '코스피 5300 찍고 5180선으로 - 마'), nw('15:40', '코스피 장 끝 - 바')] } };
assert.deepStrictEqual(dayTimeline(s, news, '2026-12-23').map(x => x.hm + x.source), ['09:33', '09:44다', '13:00', '13:13마']);
const kr = { events: [ev('2026-12-23T22:30', 'PCE'), ev('2026-12-23T10:00', '지난 일정')] }, us = { events: [ev('2026-12-23T22:30', 'PCE(중복)'), ev('2026-12-24', '조기 마감')] };
assert.deepStrictEqual(dayAhead('2026-12-23', kr, us).map(x => x.text), ['PCE', '조기 마감']);
console.log('OK test-day-page');
