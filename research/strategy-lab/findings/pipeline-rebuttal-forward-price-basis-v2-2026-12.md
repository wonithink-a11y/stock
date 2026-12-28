---
track: kr
factor: pipeline-rebuttal-forward
date: 2026-12-28
verdict: PREREGISTERED
criteria_version: research-only
conditions: ["원 등록 pipeline-rebuttal-forward-preregistration-2026-11.md(f7c22327)는 그대로 둔다 — 이 문서는 두 번째 표본을 더할 뿐이다", "표본 = 가격 정의 regular_session_close_v2 로 기록된 사건만", "두 표본을 합치거나 좋은 쪽을 고르지 않는다"]
reason: >-
  신호: (미측정) · 경제성: (미측정). 가격 정의가 바뀌어(정규장 종가만) 후보 선별·기준선 깃발의 입력이 달라진다.
  원래 표본을 고치지 않고 같은 규칙의 새 표본을 따로 센다. 사용자 결정(2026-12-28).
---

# 반증 깃발 forward — 가격 정의 v2 표본 부속 등록 (2026-12-28)

> 새 정의로 기록된 사건이 0건인 때에 쓴다. 이 커밋 뒤 아래를 바꾸지 않는다.

| | price_basis_v1 (원 표본) | regular_session_close_v2 (새 표본) |
|---|---|---|
| 사건 | payload 에 `priceBasis` 가 없는 후보 | `priceBasis == "regular_session_close_v2"` 인 후보 |
| 표본 시작 | 원 등록 §2 그대로(바꾸지 않는다) | G0 통과 뒤 **새 정의로 기록된 첫 후보일** |
| 판정 조건·문턱·지표·비용·난수 씨 | 원 등록 §3~§5 | 같다(표본 시작일만 위 날짜로 센다) |
| 판정 | 따로 1회 | 따로 1회 |

- G0(운영 품질)은 인용·기록률·점검 가능 비율이라 가격과 무관하다. 원 등록의 판정 갈래를 그대로 쓰고 창을 다시 잡지 않는다.
- 사건(`episode_starts`)은 전체 로그에서 센다 — 옛 정의 때부터 이어진 후보는 새 표본의 사건이 아니다. 옛 정의로 기록된 기준일에는 새 정의 후보를 쓰지 않는다.
- 옛 표본은 전환일 뒤로 새 사건이 늘지 않는다. **등록 때 표본 사건이 3건이라 판정 조건(깃발 60건)을 채울 수 없고, 1,095일 마감에 INCONCLUSIVE 로 닫힐 것이 거의 확실하다.** 그대로 둔다.
- 옛 사건의 만기 수익은 전환 뒤 `prices.json`(새 정의)으로 재진다. 진입·청산이 같은 파일의 값이라 한 사건 안에서 정의가 섞이지는 않는다. 그런 기록에는 `priceBasis` 가 붙는다.
- 두 표본의 비교는 두 판정이 모두 끝난 뒤 기록 전용으로만 적는다.
- 후보 규칙 CR-1.0 은 같다. 보류 종목이 많은 날 후보를 내지 않는 관문(`candidates.gateStop`)이 더해졌고, 막힌 날 수를 결과에 적는다.

코드: `pipeline/judge.py` `run(..., basis=)` · 회귀 `scripts/test-pipeline-judge.py`.
