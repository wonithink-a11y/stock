#!/usr/bin/env node
/**
 * 가격 정의 regular_session_close_v2 회귀 — 네트워크 없음.
 * 핀하는 것: 현지 날짜가 지난 봉만 확정 · 기준 지수를 모르면 예외 · 날짜·값·배율이 이상하면 보류 ·
 * 확인된 권리 조정만 보정하고 원본을 남김 · EPS·BPS 의 시점 · PER/PBR 의 0 이하 처리 · 보류의 업종 중간값 연쇄.
 *
 *   node scripts/test-price-basis.js
 */
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const PB = require('../lib/priceBasis');
const { fillPerRelativeBySectorMedian } = require('./collect');

let n = 0;
const ok = (c, m) => { n++; assert.ok(c, m); };
const eq = (a, b, m) => { n++; assert.deepStrictEqual(a, b, m); };
const throws = (f, re, m) => { n++; assert.throws(f, re, m); };
const kst = (s) => new Date(`${s}+09:00`);
const est = (s) => new Date(`${s}-05:00`);
const edt = (s) => new Date(`${s}-04:00`);
const bar = (date, close, o = {}) => ({ date, open: close, high: close + 10, low: close - 10, close, volume: 1000, ...o });
const idx = (...d) => d.map((x) => bar(x, 3000));
const asOf = (b, days, now) => PB.marketAsOf(b, idx(...days), now).date;

// 1~3 한국: 장중 · 마감 직후 · 애프터마켓 뒤에는 전 거래일, 자정이 지나면 그날
const K = ['20261223', '20261224', '20261228'];
for (const t of ['10:00:00', '15:31:00', '17:00:00', '20:30:00', '23:59:59']) eq(asOf('KOSPI', K, kst(`2026-12-28T${t}`)), '20261224', `한국 ${t}`);
eq(asOf('KOSDAQ', K, kst('2026-12-29T00:10:00')), '20261228', '서울 자정 뒤 확정');
// 8 수능일(늦은 마감)도 같은 규칙
eq(asOf('KOSPI', ['20261118', '20261119'], kst('2026-11-19T17:00:00')), '20261118', '수능일 저녁');
// 5~7 미국: 장중 · 마감 직후 · 자정 뒤 · 서머타임 전후 · 조기 폐장 · 휴장
eq(asOf('US', ['20261210', '20261211'], est('2026-12-11T10:00:00')), '20261210', '뉴욕 장중');
eq(asOf('US', ['20261210', '20261211'], est('2026-12-11T16:20:00')), '20261210', '뉴욕 마감 20분 뒤');
eq(asOf('US', ['20261210', '20261211'], est('2026-12-12T00:10:00')), '20261211', '뉴욕 자정 뒤');
eq(asOf('US', ['20261029', '20261030'], edt('2026-10-30T23:30:00')), '20261029', '서머타임 중 23:30(UTC 는 다음 날)');
eq(asOf('US', ['20261030', '20261102'], est('2026-11-02T23:30:00')), '20261030', '서머타임 끝난 뒤 23:30');
eq(asOf('US', ['20261125', '20261127'], est('2026-11-27T13:30:00')), '20261125', '조기 폐장일 13:30');
eq(asOf('US', ['20261124', '20261125'], est('2026-11-26T12:00:00')), '20261125', '추수감사절 휴장');
// 9 주말 · 5일 · 6일 연휴
eq(asOf('KOSPI', ['20261211'], kst('2026-12-13T12:00:00')), '20261211', '주말');
eq(asOf('KOSPI', ['20261211'], kst('2026-12-16T12:00:00')), '20261211', '5일');
throws(() => asOf('KOSPI', ['20261211'], kst('2026-12-17T12:00:00')), /멈춤/, '6일이면 사람이 확인');
// 11 지수 없음 · 오늘 봉뿐
throws(() => PB.marketAsOf('KOSPI', [], kst('2026-12-28T10:00:00')), /확정된 봉이 없다/);
throws(() => asOf('KOSPI', ['20261228'], kst('2026-12-28T10:00:00')), /확정된 봉이 없다/);

// 한국 봉 만들기: 네이버(애프터마켓이 섞인 종가)와 Yahoo(정규장)
const days = ['20260911', '20260914', '20260915', '20260916', '20260917'];
const nav = days.map((d, i) => bar(d, 1000 + i * 100, { close: 1005 + i * 100, high: 1300 + i * 100 }));
const yah = days.map((d, i) => bar(d, 1000 + i * 100, { volume: 7 }));
let r = PB.confirmKR(nav, yah, '20260916');
eq(r.status, 'confirmed');
eq(r.candles.map((c) => c.close), [1005, 1100, 1200, 1300], '09-14 전은 네이버, 뒤는 정규장. 기준일 뒤 봉은 버림');
eq([r.candles[1].high, r.candles[1].volume], [1110, 1000], '고가는 정규장, 거래량은 네이버');
eq(r.audit, [], '보정이 없으면 원본 기록도 없다');
// 10·12 보류
eq(PB.confirmKR(nav.slice(0, 3), yah, '20260916').reason, 'date', '네이버 봉이 늦음');
eq(PB.confirmKR(nav, yah.slice(0, 3), '20260916').reason, 'missing', 'Yahoo 봉이 늦음');
eq(PB.confirmKR(nav, yah.map((c) => ({ ...c, high: c.close - 1 })), '20260916').reason, 'invalid', '종가가 고가보다 높음');
eq(PB.confirmUS([bar('20261210', 50)], '20261211').reason, 'date', '미국 종목 봉이 하루 늦음');
for (const bad of [0, NaN, null, -1]) eq(PB.confirmUS([bar('20261211', 50, { close: bad })], '20261211').reason, 'invalid', `종가 ${bad}`);
eq(PB.confirmUS([bar('20261210', 50), bar('20261211', 51), bar('20261214', 99)], '20261211').candles.length, 2, '진행 중인 봉은 버림');
// 거래정지: 네이버는 시·고·저가 0, Yahoo 는 봉이 없다
const halt = nav.map((c, i) => (i === 3 ? { ...c, open: 0, high: 0, low: 0, close: 1205, volume: 0 } : c));
eq(PB.confirmKR(halt, yah.filter((c) => c.date !== '20260916'), '20260916').candles[3].close, 1205, '거래정지일은 네이버 종가');

// 13 권리 조정: 09-16 에 KRX 0.5025, Yahoo 0.5 (주가 10만원대)
const D = ['20260914', '20260915', '20260916', '20260917'];
const raw = [100000, 102000, 51000, 52000];
const kr = D.map((d, i) => bar(d, i < 2 ? Math.round(raw[i] * 0.5025) : raw[i], { close: 1 + (i < 2 ? Math.round(raw[i] * 0.5025) : raw[i]) }));
const yh = D.map((d, i) => bar(d, i < 2 ? raw[i] * 0.5 : raw[i]));
const adj = [{ date: '20260916', krx: 0.5025, yahoo: 0.5 }];
r = PB.confirmKR(kr, yh, '20260917', adj);
eq(r.candles.map((c) => c.close), [50250, 51255, 51000, 52000], '공식 종가 × 공식 배율');
eq(r.audit, [{ from: '20260914', to: '20260915', factor: 1.005, d: ['20260914', '20260915'], yahooClose: [50000, 51000] }], '원본 Yahoo 종가 보존');
// 14 모르는 배율은 보정하지 않는다
eq(PB.confirmKR(kr, yh, '20260917').reason, 'adjustment', '확인된 사건 없음');
eq(PB.confirmKR(kr, yh, '20260917', [{ ...adj[0], date: '20260917' }]).reason, 'adjustment', '날짜가 다른 사건');
eq(PB.confirmKR(kr, yh, '20260917', [{ ...adj[0], krx: 0.52 }]).reason, 'adjustment', '크기가 다른 사건');
eq(PB.confirmKR(nav, yah.map((c) => ({ ...c, open: c.open * 1.01, high: c.high * 1.02 })), '20260916').reason, 'adjustment', '최신 봉의 배율이 1 이 아님');
// 실제 등록 목록: 형식과 기준일 뒤 사건인지
const A = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'config', 'price-adjustments.json'), 'utf-8')).byTicker;
for (const [t, es] of Object.entries(A)) for (const e of es) ok(/^[0-9A-Z]{6}$/.test(t) && /^\d{8}$/.test(e.date) && e.krx > 0 && e.yahoo > 0 && e.note, `조정 목록 ${t}`);

// 재무 공시 상태: 가격일과 접수일을 비교한다(점수 계산일이 아니다)
{
const V = ['20261116000123'];
const rp = (v, price, through = '20261228', got = '20261228') => PB.reportPit(v, price, through, got).status;
eq(PB.reportPit(V, '20261224', '20261228', '20261228'), { status: 'filed', filed: '20261116' });
eq([rp(V, '20261115'), rp(V, '20261116'), rp(V, '20261117')], ['future', 'filed', 'filed'], '접수 전날 불가 · 당일부터 가능');
eq([rp([], '20261224'), rp(undefined, '20261224')], ['unverified', 'unverified'], '접수 기록이 없으면 받은 시각으로 대신하지 않는다');
eq([rp(V, '20261224', '20261223'), rp(V, '20261224', null)], ['unverified', 'unverified'], '접수 목록을 가격일까지 확인하지 못함');
const A = ['20260316000001', '20261215000002']; // 원본 3-16, 정정 12-15
eq([rp(A, '20261214', '20261228', '20261115'), rp(A, '20261214', '20261228', '20261228')], ['filed', 'future'], '정정 접수 전: 정정 전에 받은 값만 쓸 수 있다');
eq([rp(A, '20261224', '20261228', '20261115'), rp(A, '20261224', '20261228', '20261228')], ['stale', 'filed'], '정정 접수 뒤: 정정 뒤에 받은 값만 쓸 수 있다');
eq(PB.reportPit(A, '20261224', '20261228', '20261228').filed, '20261215', '정정이 있으면 정정 접수일을 적는다');
// 네이버 분기
const R = { '2025.12': A, '2026.06': ['20260814000001'], '2026.09': V };
const qp = (p, price) => PB.quarterPit(p, R, price, '20261228', '20261228').status;
eq(PB.quarterPit('2026.09.', R, '20261224', '20261228', '20261228'), { status: 'filed', filed: '20261116', period: '2026.09' });
eq([qp('2026.12.', '20261224'), qp('2026.06.', '20261224'), qp('2026.06.', '20261110'), qp(null, '20261224')], ['unverified', 'stale', 'filed', 'missing'], '추정치 분기 · 옛 분기 · 새 보고서 전 · 기간 없음');
// 항목별: EPS·BPS 가 확인돼도 사업보고서 항목은 따로 판정한다
const F = { _source: 'DART 2025 사업보고서', roe: 10, roeHistory5y: [1, 2, 3, 4, 5], debtRatio: null };
let an = PB.annualPit(F, R, '20261224', '20261228', '20261115');
eq([an.roe.status, an.roeHistory5y.status, 'debtRatio' in an], ['stale', 'stale', false], '값이 없는 항목은 판정하지 않는다');
an = PB.annualPit(F, R, '20261201', '20261228', '20261115');
eq([an.roe.status, an.roeHistory5y.status, an.roeHistory5y.period], ['filed', 'unverified', '2022.12'], '5년 ROE 는 3년 전 보고서도 확인돼야 한다');
eq(PB.annualPit({ ...F, roeHistory5y: [3, 4, 5] }, R, '20261201', '20261228', '20261115').roeHistory5y.status, 'filed', '3년치는 최근 보고서 하나');
eq(PB.annualPit({ roe: 10 }, R, '20261201', '20261228', '20261115').roe.status, 'unverified', '출처가 없으면 미확인');
// 미국: SEC 값과 맞은 항목만
const U = PB.usPit({ epsTtm: 5, bvps: 10, roe: 3, sectorPer: null }, { epsTtm: { v: 5, filed: '20261101', period: '2026-09-30' }, bvps: { v: 9, filed: '20261101' }, roe: { v: 3, filed: '20261226' } }, '20261224');
eq(Object.fromEntries(Object.entries(U).map(([k, x]) => [k, x.status])), { epsTtm: 'filed', bvps: 'unverified', roe: 'future' }, '값이 바뀌면 옛 대조는 무효');
}
// 16 PER·PBR
eq([PB.ratio(183700, 31809), PB.ratio(100, 0), PB.ratio(100, -5), PB.ratio(100, null), PB.ratio(null, 5)], [5.78, null, null, null, null]);

// 업종 중간값 연쇄: 보류 종목은 점수에 안 들어가고, 넣었을 때 달라지는 값은 따로 나온다
const st = (t, per, sec = 'bio') => ({ ticker: t, market: 'KR', fundamental: { sectorType: sec }, valuation: { per, perRelative: null } });
let s = [st('A', 10), st('B', 20), st('C', 30), st('D', 7, 'airline')];
let f = fillPerRelativeBySectorMedian(s, [{ key: 'KR|bio', per: 40 }]);
eq([f.medians, s[0].valuation.perRelative, s[3].valuation.perRelative], [{ 'KR|bio': 20 }, 0.5, null], '점수용 중간값은 확정 종목만, 표본 3 미만은 없음');
eq(f.alt, { A: 0.4, B: 0.8, C: 1.2 }, '보류를 넣은 중간값 25 로 잰 값');
s = [st('A', 10), st('B', 20), st('C', 30)];
eq(fillPerRelativeBySectorMedian(s).alt, {}, '보류가 없으면 빈칸');

console.log(`test-price-basis: ok (${n})`);
