---
track: kr
factor: kosdaq-second-thursday
date: 2026-12-12
lane: C
verdict: PREREGISTERED
criteria_version: RP-2.0
conditions: 2027-01 부터 60개월 · 단일 칸 · 단측 p ≤ 0.05 · 사후 관찰에서 나온 규칙
reason: 신호: (미측정) · 경제성: (미측정). 코스닥 둘째 목요일 강세(사후 관찰)가 앞으로도 나타나는가.
---

# 코스닥 둘째 목요일 강세 — forward 확인 사전등록

**사후 관찰에서 나온 규칙이다**(`option-expiry-week-explore-results-2026-12.md`, 반대 방향을 시험하다가 봤다).

- 대상일 = 매월 둘째 목요일(휴장이면 직전 거래일). ^KQ11 야후 일봉.
- 시작 2027-01 (2026-12-10 은 이미 지났다). 60개월 뒤 1회.
- 대상일 평균 > 나머지 날 평균, Welch 단측 p ≤ 0.05 그리고 대상일 평균 − 5bp > 0 → 확인됨. 아니면 REJECT.
- `run_kosdaq_expiry_day_forward.py` 는 그 전에는 건수만 낸다. 점수·매매 불연결.

동결: 규칙·문턱·기간을 바꾸지 않는다.
