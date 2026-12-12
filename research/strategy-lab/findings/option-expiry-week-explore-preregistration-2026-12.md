---
track: multi
factor: option-expiry-week
date: 2026-12-12
lane: E
verdict: PREREGISTERED
criteria_version: RP-2.0
conditions: 9칸 (국내 3 × 코스피·코스닥, 미국 3) · 방향 아래 고정 · BH 10% (격자 + 누적 K)
reason: 신호: (미측정) · 경제성: (미측정). 옵션 만기 주·만기일의 지수 수익이 다른 날과 다른가.
---

# 옵션 만기 주 효과 — 탐색 사전등록

출처: https://quantifiedstrategies.substack.com/p/the-options-expiration-week-effect-aa2 · https://chartinglens.com/blog/options-expiration-week-stock-returns · https://www.cxoadvisory.com/calendar-effects/trading-around-option-expiration-days (미국 주장, 서로 엇갈림). 현실적 기대: REJECT.

- 국내(KOSPI200 옵션, 1997-07-01~2026-11-30): 만기일 = 둘째 목요일(휴장이면 직전 거래일). ① 매월 만기 주(그 주 월요일~만기일) ② 3·6·9·12월 만기 주 ③ 만기일 하루. 주장 방향 = **약세**. ^KS11, ^KQ11(2000-10~).
- 미국(^GSPC 1983-04-01~2026-11-30): 셋째 금요일(휴장이면 직전 거래일). ④ 만기 주 = **강세** ⑤ 3·6·9·12월 만기 주 = **약세** ⑥ 만기 다음 주 = **약세**. 출처 표본과 겹치므로 탐색일 뿐.
- 검정: 대상일 일수익 평균 vs 나머지 날, Welch 단측. 탐색 통과 = BH 10%(kr 누적 K · us 누적 K) ∧ 방향 ∧ 표본 앞·뒤 절반 같은 방향. 그 외 REJECT.
- 비용: ETF 왕복 5bp. 약세 칸은 대상 구간 숏, 강세 칸은 롱 — 구간당 net = 방향 × 구간 평균 누적수익 − 5bp.

동결: 이 커밋 뒤 창·문턱·칸을 바꾸지 않는다.
