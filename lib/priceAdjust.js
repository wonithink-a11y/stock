/**
 * priceAdjust.js — 주식 분할·증자로 기준이 달라진 값을 걸러낸다 (2027-01-02, Sandisk −90% 표시에서 시작).
 */

// 추천 때 저장한 가격이 분할 반영 일봉 어디에도 없으면, 추천일의 조정 종가를 돌려준다.
// 일봉에 있으면 저장값 그대로, 추천일이 일봉 범위 밖이면 null(판단 불가).
// candles: [{ d:'YYYYMMDD', c }] 과거→최신
// ponytail: 18% 넘게 어긋나야 잡는다 — 장중에 돌린 실행의 가격이 종가와 15%까지 어긋난 적이 있다(2026-07~12 실측).
// 그보다 작은 권리락과, 일봉 범위(약 250거래일)보다 오래된 추천은 지나간다.
function adjustedRecPrice(stored, date, candles) {
  const key = String(date).replace(/-/g, '');
  const near = (candles || []).filter((x) => x.d <= key).slice(-5);
  if (!near.length || !(stored > 0)) return null;
  return near.some((x) => Math.abs(Math.log(x.c / stored)) <= Math.log(1.18)) ? stored : near[near.length - 1].c;
}

// 주당순이익으로 만든 PER 이 제공처 PER 과 3배 넘게 어긋나면 그 EPS 는 쓰지 않는다
// (분할 전 주식 수 기준이거나 통화가 다르다 — 2027-01-02 TTD·SNDK·PDD 에서 10배 안팎).
function epsUsable(price, eps, providerPer) {
  if (!(price > 0) || !(eps > 0)) return false;
  return !(providerPer > 0) || Math.abs(Math.log(price / eps / providerPer)) <= Math.log(3);
}

module.exports = { adjustedRecPrice, epsUsable };
