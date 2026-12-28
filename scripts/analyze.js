/**
 * analyze.js
 *
 * data/inputs.json(collect.js 산출물)을 받아:
 *  1. 시장 국면 판단 (환율은 자동 수집값으로 덮어씀) - 한국 시장 대상
 *  2. 관심종목 스코어링 (KR: criteria.json / US: criteria-us.json)
 *  3. 보유종목 포트폴리오 신호
 *  4. B등급 이상 추천 이력 기록 + 성과 갱신
 *  5. 대시보드용 JSON(docs/data/*)과 백테스트용 일별 스냅샷(docs/data/history/) 저장
 *
 * [v2.1] 일별 스냅샷에 그 시점의 시장 국면(regimeGrade/regimeScore)을 함께 기록합니다.
 *        backtester 의 국면 조건부 분석("우호 국면에서만 진입했다면 승률은?")에 사용됩니다.
 *        ⚠️ 반드시 '그날 판단된 국면'이어야 합니다(사후 국면을 넣으면 look-ahead bias).
 */

const fs = require('fs');
const path = require('path');
const { scoreStock } = require('../lib/scoringEngine');
const { score } = require('../lib/scoringEngine');
const { loadPolicies } = require('../lib/loadPolicies');
const { getState } = require('../lib/stateStore');
const { validate } = require('../lib/validator');
const { evaluateRegime } = require('../lib/marketRegimeEngine');
const { evaluateHolding } = require('../lib/portfolioAdvisor');
const { recordRecommendation, getPerformance } = require('../lib/recommendationTracker');
const { loadCriteria } = require('../lib/loadCriteria');
const axisBasis = require('../lib/a5/axisBasis');
const { BASIS_ID } = require('../lib/priceBasis');

const ROOT = path.join(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'docs', 'data');
const HISTORY_DIR = path.join(OUT_DIR, 'history');
const RECO_PATH = path.join(OUT_DIR, 'recommendations-log.json');

function loadJson(p, fallback) {
  if (!fs.existsSync(p)) return fallback;
  return JSON.parse(fs.readFileSync(p, 'utf-8'));
}
function saveJson(p, data) {
  fs.writeFileSync(p, JSON.stringify(data, null, 2), 'utf-8');
}

function main() {
  const inputs = loadJson(path.join(ROOT, 'data', 'inputs.json'), null);
  if (!inputs) {
    console.error('data/inputs.json이 없습니다. 먼저 scripts/collect.js를 실행하세요.');
    process.exit(1);
  }
  // 가격 정의가 확정된 입력만 점수를 만든다. 옛 형식(정의 표시 없음)은 장중·애프터마켓 가격이 섞여 있을 수 있다.
  if ((inputs.priceBasis || {}).id !== BASIS_ID) {
    console.error(`가격 정의가 ${BASIS_ID} 가 아닙니다(${(inputs.priceBasis || {}).id}). 저장하지 않습니다.`);
    process.exit(1);
  }
  const priceBasis = inputs.priceBasis;
  const priceMeta = (s) => ({ priceProvider: s.meta.priceProvider, fetchedAt: s.meta.fetchedAt, priceStatus: s.meta.priceStatus,
                              finance: s.valuation.finance });

  const criteriaKR = loadCriteria('KR').criteria;
  const criteriaUS = loadCriteria('US').criteria;
  const criteriaFor = (market) => (market === 'US' ? criteriaUS : criteriaKR);
  const macro = loadJson(path.join(ROOT, 'config', 'macroInput.json'));
  const holdingsConfig = loadJson(path.join(ROOT, 'config', 'holdings.json'), { holdings: [] });

  fs.mkdirSync(HISTORY_DIR, { recursive: true });

  // 1. 국면 판단 (환율 자동값 반영) - 한국 시장 기준. 미국 종목 신호에도 참고로 함께 표시됩니다.
  if (inputs.fx && inputs.fx.usdKrwLevel) {
    macro.fx.usdKrwLevel = inputs.fx.usdKrwLevel;
    if (inputs.fx.usdKrw20dChangePct !== null) macro.fx.usdKrw20dChangePct = inputs.fx.usdKrw20dChangePct;
  }
  const regime = evaluateRegime(macro);
  saveJson(path.join(OUT_DIR, 'regime.json'), {
    updatedAt: inputs.collectedAt,
    grade: regime.grade,
    score: regime.regimeScore,
    action: regime.action,
    specialFlags: regime.specialFlags,
    macroUsed: macro,
  });

  // 2. 관심종목 스코어링 (시장별 기준 적용)
  const watchlist = loadJson(path.join(ROOT, 'config', 'watchlist.json'), { groupLabels: {} });
  const policiesByMarket = { KR: loadPolicies('KR'), US: loadPolicies('US') };
  // SB-1.0 게이트4 — 선언 basis와 다른 축 집합으로 채점된 종목을 다른 모델과 나란히
  // 내보내지 않는다. KR_4AXIS·US_3AXIS는 이미 확정된 모델(2026-08-11)이라 여기서는
  // 매일 도는 이 경로에 잇기만 한다. onMismatch: withhold — 스탬프만 남기는 안은
  // SB-1.0이 이미 기각했다(43건 전부에 붙는 경고는 아무도 안 읽는다, 실측 근거).
  const scoreBasisModel = {
    KR: axisBasis.resolveModel(policiesByMarket.KR.analysis.scoreBasis, 'KR_4AXIS'),
    US: axisBasis.resolveModel(policiesByMarket.US.analysis.scoreBasis, 'US_3AXIS'),
  };
  const results = inputs.stocks.map((s) => {
    const market = s.market || s.meta.market || 'KR';
    const r = scoreStock(s, criteriaFor(market));
    const axisScores = {};
    for (const [axis, b] of Object.entries(r.breakdown)) axisScores[axis] = b.score;
    const basis = axisBasis.basisOf(axisScores, criteriaFor(market).categoryWeights);
    const model = scoreBasisModel[market] || scoreBasisModel.KR;
    if (!axisBasis.matchesModel(basis, model)) return null;   // 다른 모델 — withhold
    return { ...r, market, basis, axisModel: model.id, currentPrice: s.meta.currentPrice, lastDate: s.meta.lastDate,
             ...priceMeta(s), groups: s.meta.groups || [], flows: (s.supplyDemand && s.supplyDemand.flows) || [] };
  }).filter(Boolean);
  const basisWithheldCount = inputs.stocks.length - results.length;
  results.sort((a, b) => (b.totalScore ?? -1) - (a.totalScore ?? -1));
  saveJson(path.join(OUT_DIR, 'latest.json'), {
    updatedAt: inputs.collectedAt,
    priceBasis,
    regime: { grade: regime.grade, score: regime.regimeScore },
    groupLabels: watchlist.groupLabels || {},
    results,
  });
// 2-c. [STEP6] V2 엔진 병행 실행 — latest.json(V1)은 그대로 두고 latest-v2.json에 별도 저장.
  //  종목 1건 실패가 전체를 막지 않도록 fail-soft. state 파일 없는 종목은 initState(NORMAL·감점 0)로
    //  정상 처리되는 것이 의도된 경로다(§12-5).
  const v2Results = [];
  const v2Errors = [];
  const finalWithHeld = {}; // 보류 종목까지 넣은 업종 중간값으로 다시 잰 점수(달라지는 종목만) — 후보 관문이 순위 변화를 본다
  for (const s of inputs.stocks) {
    const market = s.market || s.meta.market || 'KR';
    const policies = policiesByMarket[market] || policiesByMarket.KR;
    try {
      const stockDataV2 = {
        ticker: s.ticker, name: s.name,
        dataCutoff: s.meta.lastDate || inputs.collectedAt,
        state: getState(s.ticker),
        fundamental: s.fundamental, valuation: s.valuation,
        technical: s.technical, supplyDemand: s.supplyDemand,
      };
      const envelope = score(stockDataV2, policies.criteria, policies);
      const alt = (inputs.perRelativeAlt || {})[s.ticker];
      if (alt !== undefined) {
        const valuation = { ...s.valuation, perRelative: alt };
        finalWithHeld[s.ticker] = score({ ...stockDataV2, valuation }, policies.criteria, policies).result.finalScore;
      }
      const violations = validate(envelope, policies, { mode: 'lenient' });
      v2Results.push({ ...envelope, market, price: { lastDate: s.meta.lastDate, ...priceMeta(s) }, _diagnostics: violations.length ? { violations } : undefined });
    } catch (err) {
      v2Errors.push({ ticker: s.ticker, market, message: err.message, code: err.errorCode || null });
    }
  }
  saveJson(path.join(OUT_DIR, 'latest-v2.json'), {
    updatedAt: inputs.collectedAt,
    engineVersion: v2Results[0]?.meta?.engineVersion || null,
    priceBasis,
    finalWithHeld,
    results: v2Results,
    _diagnostics: { errors: v2Errors, errorCount: v2Errors.length, resultCount: v2Results.length },
  });

   // 2-b. [신규] 대시보드 차트·스파크라인용 일봉 시계열 (collect.js v3의 stocks[].candles)
  // 2-b. [신규] 대시보드 차트·스파크라인용 일봉 시계열 (collect.js v3의 stocks[].candles)
  //  - compact 형태(d/o/h/l/c/v)를 종목별 열 배열로 변환해 파일 크기를 더 줄입니다.
  //  - candles가 없는(구버전 collect.js) 종목은 건너뜁니다 → 대시보드는 스파크라인만 '-' 표시.
  const priceByTicker = {};
  let priceCount = 0;
  for (const s of inputs.stocks) {
    const c = Array.isArray(s.candles) ? s.candles : [];
    if (!c.length) continue;
    priceByTicker[s.ticker] = {
      name: s.name,
      market: s.market || (s.meta && s.meta.market) || 'KR',
      d: c.map((x) => x.d),
      o: c.map((x) => x.o),
      h: c.map((x) => x.h),
      l: c.map((x) => x.l),
      c: c.map((x) => x.c),
      v: c.map((x) => x.v),
    };
    priceCount++;
  }
  saveJson(path.join(OUT_DIR, 'prices.json'), {
    updatedAt: inputs.collectedAt,
    priceBasis: priceBasis.id,
    asOf: priceBasis.asOf,
    tickers: priceCount,
    byTicker: priceByTicker,
  });
  // 배율로 맞춘 구간의 Yahoo 원본 종가(나머지 종목은 원본 = 저장값)
  saveJson(path.join(OUT_DIR, 'price-audit.json'), { updatedAt: inputs.collectedAt, priceBasis: priceBasis.id, byTicker: inputs.priceAudit || {} });

  // 3. 포트폴리오 신호
  const inputByTicker = Object.fromEntries(inputs.stocks.map((s) => [s.ticker, s]));
  const holdings = holdingsConfig.holdings
    .map((h) => {
      const stockInput = inputByTicker[h.code];
      if (!stockInput) {
        console.warn(`[경고] 보유종목 ${h.code}가 watchlist에 없어 신호를 계산할 수 없습니다. watchlist.json에 추가하세요.`);
        return null;
      }
      const market = stockInput.market || 'KR';
      const currentPrice = stockInput.meta.currentPrice ?? h.avgPrice;
      const result = evaluateHolding(
        { ticker: h.code, name: h.name, quantity: h.quantity, avgPrice: h.avgPrice, currentPrice },
        stockInput,
        regime,
        criteriaFor(market)
      );
      return { ...result, market };
    })
    .filter(Boolean);
  saveJson(path.join(OUT_DIR, 'portfolio.json'), { updatedAt: inputs.collectedAt, marketRegime: regime.grade, holdings });

  // 4. 추천 이력: B등급(65점) 이상 신규 기록 + 전체 성과 갱신. 공시일이 확인되지 않은 재무가 든 점수는 기록하지 않는다.
  for (const r of results) {
    if (r.totalScore !== null && r.totalScore >= 65 && r.dataCoverage.sufficient && r.currentPrice && r.finance.verified) {
      recordRecommendation(
        { ticker: r.ticker, name: r.name, priceAtRecommendation: r.currentPrice, score: r.totalScore, grade: r.grade, note: r.market,
          priceDate: r.lastDate, priceBasis: priceBasis.id },
        RECO_PATH
      );
    }
  }
  const currentPrices = Object.fromEntries(results.filter((r) => r.currentPrice).map((r) => [r.ticker, r.currentPrice]));
  const marketByTicker = Object.fromEntries(results.map((r) => [r.ticker, r.market]));
  const performance = getPerformance(currentPrices, { onlyOpen: true, logPath: RECO_PATH }).map((p) => ({
    ...p,
    market: marketByTicker[p.ticker] || 'KR',
  }));
  saveJson(path.join(OUT_DIR, 'recommendations.json'), { updatedAt: inputs.collectedAt, performance });

  // 5. 백테스트용 일별 스냅샷 (입력 데이터 원본 + 종가 + 벤치마크 종가 + 그날의 시장 국면)
  const today = new Date().toISOString().slice(0, 10);
  saveJson(path.join(HISTORY_DIR, `${today}.json`), {
    date: today,
    priceBasis,
    regimeGrade: regime.grade, // [v2.1] 국면 조건부 백테스트용
    regimeScore: regime.regimeScore, // [v2.1] 국면 점수(연속값) - 추후 구간 분석용
    kospiClose: inputs.kospiClose,
    spxClose: inputs.spxClose ?? null,
    stocks: inputs.stocks.map((s) => ({
      ticker: s.ticker,
      name: s.name,
      market: s.market || 'KR',
      close: s.meta.currentPrice,
      priceDate: s.meta.lastDate,
      stockData: { ticker: s.ticker, name: s.name, fundamental: s.fundamental, valuation: s.valuation, technical: s.technical, supplyDemand: s.supplyDemand },
    })),
  });

  // 알림용: 직전 결과 보관 후 이번 결과로 교체
  const prevPath = path.join(OUT_DIR, 'previous.json');
  const latestForDiff = { results: results.map((r) => ({ ticker: r.ticker, name: r.name, totalScore: r.totalScore, grade: r.grade, warnings: r.warnings })) };
  const lastSaved = loadJson(path.join(OUT_DIR, 'current-summary.json'), null);
  if (lastSaved) saveJson(prevPath, lastSaved);
  saveJson(path.join(OUT_DIR, 'current-summary.json'), latestForDiff);

  if (priceBasis.held.length) console.log(`가격·재무 보류 ${priceBasis.held.length}건: ${priceBasis.held.map((h) => `${h.ticker}(${h.reason})`).join(' ')}`);
  console.log(`분석 완료: 종목 ${results.length}건(게이트4 withhold ${basisWithheldCount}건), 국면 ${regime.grade}(${regime.regimeScore}점), 보유신호 ${holdings.length}건, 시계열 ${priceCount}종목 → prices.json`);
}

main();
