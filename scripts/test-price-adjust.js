const assert = require('assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { adjustedRecPrice, epsUsable } = require('../lib/priceAdjust');
const { adjustForSplits, getPerformance } = require('../lib/recommendationTracker');

const c = [{ d: '20261102', c: 101 }, { d: '20261104', c: 103 }, { d: '20261105', c: 100.8 }];
assert.strictEqual(adjustedRecPrice(872.58, '2026-11-05', c), 100.8);   // 10:1 분할 → 조정 종가
assert.strictEqual(adjustedRecPrice(103, '2026-11-07', c), 103);        // 주말 추천 = 앞 거래일 종가
assert.strictEqual(adjustedRecPrice(100, '2026-10-01', c), null);       // 일봉 범위 밖

assert.strictEqual(epsUsable(83.77, 124.75, 6.45), false);   // Sandisk
assert.strictEqual(epsUsable(83.77, 12.475, 6.45), true);
assert.strictEqual(epsUsable(50, 2, null), true);

const log = path.join(os.tmpdir(), `reco-test-${process.pid}.json`);
fs.writeFileSync(log, JSON.stringify([{ id: '1', ticker: 'X', recommendedDate: '2026-11-05', priceAtRecommendation: 872.58, status: 'open' }]));
adjustForSplits({ X: c }, log);
const [p] = getPerformance({ X: 83.77 }, { logPath: log });
assert.strictEqual(p.priceAtRecommendation, 100.8);
assert.strictEqual(p.priceOriginal, 872.58);
assert.strictEqual(p.changePct, -16.89);
adjustForSplits({}, log);   // 일봉이 없어지면 앞서 조정한 값을 지키고 되돌리지 않는다
assert.strictEqual(getPerformance({ X: 83.77 }, { logPath: log })[0].priceAtRecommendation, 100.8);
fs.unlinkSync(log);
console.log('OK price-adjust');
