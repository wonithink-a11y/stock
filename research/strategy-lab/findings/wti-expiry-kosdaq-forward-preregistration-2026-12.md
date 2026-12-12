---
track: kr
factor: wti-expiry-kosdaq
date: 2026-12-12
lane: C
verdict: PREREGISTERED
criteria_version: RP-2.0
conditions: 2026-12 만기부터 60개월 · 단일 칸 · 단측 p ≤ 0.05 · 중간 값 비공개
reason: 신호: (미측정) · 경제성: (미측정). WTI 만기 창의 코스닥 약세(탐색 통과)가 앞으로도 나타나는가.
---

# WTI 만기 창 코스닥 약세 — forward 확인 사전등록

탐색: `quarter-slot-wti-expiry-explore-results-2026-12.md`. 원인(원유 만기 vs 월 하순)은 구분되지 않은 채로, **아래 날짜 규칙 자체**를 검정한다.

- 만기일 D = 매월 25일 전 3번째 ^GSPC 거래일(25일 휴장이면 직전 거래일에서 3거래일 전).
- 대상일 = 미국 D 다음의 첫 코스닥 거래일, D+1 다음의 첫 코스닥 거래일.
- 시작: 2026-12 만기(첫 대상일 2026-12-22 예정). 그 전 자료는 쓰지 않는다. ^KQ11 야후 일봉.
- 판정(60개월 뒤 1회): 대상일 평균 < 나머지 날 평균, Welch 단측 p ≤ 0.05 **그리고** 2일 숏 평균 − 5bp > 0 → 확인됨. 아니면 REJECT.
- 코드 `run_wti_expiry_forward.py` 는 60개월 전에는 건수만 내고 거부한다. 점수·매매 불연결.

동결: 규칙·문턱·기간을 바꾸지 않는다.
