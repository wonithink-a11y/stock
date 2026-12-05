---
name: crash-check
description: 급락한 날 점검 절차 — 원인(1차 출처) · forward 관측 갱신 · 모의 계좌 손익 · 데이터 공백 · 규칙상 할 일을 한 장으로. 사용자가 /crash-check 로 부를 때만 쓴다. 예측이 아니다.
disable-model-invocation: true
---

# 급락 점검

출처: 11-22 급락 점검(docs/control/세션인수인계-2026-11-22.md)을 순서표로 옮긴 것.
**예측하지 않는다.** 검증을 통과한 하락 선행 신호는 없다(ZBT·외국인 수급·RSI2·실질금리·상관 가속 모두 REJECT/동행).
"더 빠질까"에는 "모른다"로 답하고, 규칙이 정한 일만 보고한다. 실계좌는 Claude 가 켜지 않는다(절대 규칙 1·실매매 🔴).

## 순서 (걸린 것만 보고, 결과 한 장)

1. **얼마나 빠졌나 — 숫자만**
   `python scripts/market-close-facts.py us` (한국장이면 `kr`) — 지수·VIX·금리·환율·상승/하락 종목 수.
   국내 폭: `docs/data/market-breadth.json`(adv20·above200 의 이력 중 위치), 매크로: `docs/data/macro.json`.
2. **원인 — 1차 출처로만**
   fact pack 의 뉴스 제목은 후보일 뿐. 연준 발표·SEC 공시(8-K)·회사 IR·정부 발표 원문을 브라우저로 확인한다.
   못 찾으면 "언론 보도 수준, 1차 출처 미확인"이라고 적는다(11-22 에 3건이 그랬다).
3. **규칙이 정한 일 — 이미 있는 규칙만**
   `python scripts/vix-inverse-check.py` — VIX 사다리 상태(20·25·30·35 칸). 이 규칙도 OOS 미통과(p 0.071)라 모의 전용.
   그 밖에 "급락했으니 산다/판다"는 규칙은 없다 → "규칙상 할 일 없음"이 정상 답이다.
4. **forward 관측 갱신 — 해당 장 마감 뒤**
   `research/strategy-lab/` 의 `run_vix_ladder_forward.py` · `run_vix_kr_inv_forward.py` · `run_drop_events_forward.py`
   (필요하면 `run_vix_term_t2_forward.py`). 기록만 한다 — 중간 값으로 규칙을 고치지 않는다. 커밋하고 push 까지(11-22 에 push 빠짐).
5. **모의 계좌 손익**
   `research/strategy-lab/build_ui_feed.py`(약 2분, KIS 모의 조회) → `ui/data/positions.json`. 시세 기준 시점(어느 날 종가)을 같이 적는다.
6. **데이터 공백 — 멈춘 것 찾기**
   positions.json·equity-history 갱신일, 태블릿 엔진 하트비트, VIX 사다리 엔진 마지막 봉, 오늘 Actions 실패.
   멈춘 게 있으면 원인·복구 명령을 적는다(복구 실행은 정형 운영이면 바로, 아니면 확인).

## 보고 형식
```
급락 점검 YYYY-MM-DD
숫자     지수 −x% · VIX y · 폭 adv20 z(이력 n백분위)
원인     … (1차 출처 링크 / 미확인)
규칙     VIX 사다리 k칸 · 그 밖에 할 일 없음
forward  갱신 커밋 abc1234 (push 완료)
모의     평가손 … (기준 시점)
공백     없음 / …
```

## 함정 (12-04 첫 실행에서 확인)
- 이 PC 는 IPv6 연결이 막혀 있어 파이썬이 몇 분씩 멈췄다 → 12-05 IPv4 우선 설정(`netsh interface ipv6 set prefixpolicy ::ffff:0:0/96 46 4`)으로 해결, 래퍼 불필요. 다시 느려지면 `netsh interface ipv6 show prefixpolicies` 에서 46 인지 본다.
- `build_ui_feed.py` 는 느리다 — KIS 모의서버가 체결내역 한 페이지(15건)에 4~9초, 90일치 수십 페이지(12-04 실측). 백그라운드로 25분 제한을 두고 돌린다.
- 장중 실행이면 `kr` 숫자는 잠정치(`regularSessionEnded: false`)다. forward 갱신(4번)은 반드시 마감 뒤.
- 공백은 `gh run list` 실패 목록까지 본다 — 12-04 엔 `Refresh strategy selections` 가 리밸런싱일 누락으로 실패해 있었다.

## 안 하는 것
- 바닥·추가 하락 확률, 목표 지수, "지금 사라/팔라".
- 새 지표를 즉석에서 만들어 판단 근거로 쓰기 — 궁금하면 놀이터(S)로, 신호로 쓰려면 사전등록 먼저.
