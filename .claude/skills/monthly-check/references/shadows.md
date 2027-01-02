# forward 그림자 목록

CLAUDE.md 상태 블록(2026-10-25 기준) 에서 옮긴 표. 명령은 저장소 루트에서, 경로는 `research/strategy-lab/` 기준.
판정 시점은 사전등록 값이며 코드가 그 전 `--judge` 를 거부한다. 표가 낡았을 수 있으니 의심되면 각 스크립트 docstring 과 대조한다.

| # | 이름 | 명령 | 기록 위치 (커밋) | 판정 시점 |
|---|---|---|---|---|
| 1 | 부분 익절 | `run_partial_exit_shadow.py` | `reports/2026-09-partial-exit-shadow/observations.jsonl` | 12코호트·300건 1회, INCONCLUSIVE 면 24코호트 1회 |
| 2 | O2b | `futures/run_close_open_shadow.py` | 해당 observations.jsonl | 셀별 250 신호일 (≈2027-09~2028-01) |
| 3 | ETF 종가→시가 | `run_etf_close_open_shadow.py` (KRX 증분 포함) | `reports/2026-09-etf-shadow/observations.jsonl` | 위와 같음 (사전등록 c42e17dc) |
| 4 | M2 미국 야간 | `run_us_overnight_shadow.py` | `reports/2026-09-us-overnight-shadow/observations.jsonl` | 250 거래일 (≈2027-10) |
| 5 | 뉴스 | `run_news_shadow.py` | `reports/2026-10-news-shadow/observations.jsonl` | 양쪽 각 150건 (≈6개월) |
| 6 | 업종 부상 | `run_sector_rise_study.py --forward` (월별 `--forward-report`) | `reports/2026-10-sector-rise-forward/events.jsonl` | 기록 전용 |
| 7 | 업종 촉매 · 거래대금 | `collect_dart_event_titles.py --update` 후 `run_sector_catalyst_study.py --forward-report` · `run_sector_volume_confirm.py --forward-report` | 각 reports | 12개월 뒤 월별 1회 |
| 8 | 업종 ETF 연계 | ETF 증분 후 `run_sector_etf_study.py --forward-report` | 각 reports | 사전등록 53e2f7ef |
| 9 | 분기 실적 급변 B | `run_quarterly_growth_shadow.py --mature` · `--report` (시즌 직후 `--collect 2026Q3`) | `reports/2026-10-quarterly-growth-shadow/` | 만기 ≥300건 ∧ 분기 코호트 ≥4 (≈2027-11~12) |
| 10 | 연속 상승 7일 | `run_streak7_shadow.py` | `reports/2026-10-streak7-forward/observations.jsonl` | 성숙 500건·24개월 `--judge` |
| 11 | 52주 저점 × 실적 | `low52_fundamental_paths.py --forward` | `reports/2026-10-low52-forward/` | 12·18개월(≈2028-01·07) 중간, 24개월 최종 |
| 12 | 야간 후보 3칸 | `run_night_forward.py --fa1` · ETF 증분 후 `--fb` | `reports/2026-10-night-forward/` | FA1 300건·12개월, FB 250일·12개월(판정 때 분배락 정정 참고값 자동 병기 — 판정 불사용), FF ≈2029-01 |
| 13 | 쿨라마기 돌파 | `qullamaggie_breakout.py --forward` | `reports/2026-10-qb-forward/` | 닫힌 거래 60건·24개월 |
| 14 | 업종 모멘텀 국면 | `run_sector_momentum_forward.py` | `reports/2026-10-sector-momentum-forward/` | 12개월(조기는 p<0.001만) · 24개월 최종 ≈2028-11 |
| 15 | 결합 순위 h5 | `run_combined_rank_shadow.py` (패널 재구성 수 분) | `reports/2026-10-combined-rank-shadow/` | 마지막 성숙 신호일 ≥ 2027-10-13 |
| 16 | 수익성 팩터 | `run_quality_forward.py` | `reports/2026-10-quality-forward/` | 12개월(≈2027-12) · 24개월 ≈2028-12 |
| 17 | 횡보 국면 M **(중단 2026-12-29 — 건너뛴다)** | 없음. 재료인 업종지수 20개를 KRX 에서만 받아 왔고 자동 수집이 금지돼 새 기록을 만들 수 없다. 다른 출처로 바꾸면 사전등록과 다른 시험이다 | `reports/2026-10-sideways-regime-forward/` (signal 1건 보존, outcome 0) | 판정 없음(REJECT 아님). KRX 허락이나 같은 지수의 허용된 출처가 생기면 재개 검토 |
| 18 | 장중 뉴스 1분 | `run_news_minute_forward.py --sync` 후 인자 없이 | `reports/2026-10-news-minute-forward/` | 갈래별 150건·6개월 |
| 19 | 마감 30분 약세 | `run_close_weakness_forward.py --sync` 후 인자 없이 | `reports/2026-10-close-weakness-forward/` | 250 성숙일 (≈2027-10). 분봉은 VM 에만 쌓이니 월 1회 이상 |
| 20 | 무한매수 하락일 2배 | `run_infbuy_dip_shadow.py` | `reports/2026-09-infbuy-dip-shadow/observations.jsonl` | 2028-09-29 |
| 21 | 업비트 신규 상장 숏 | `run_upbit_listing_forward.py` (자주 돌릴수록 누락 감소) | `reports/2026-10-upbit-listing-forward/` | 상장일 60 또는 2027-10-19 ∧ 30 |
| 22 | 미국 목표가 큰 변경 | `collect_us_price_targets.py` (≈3분) 후 `run_us_target_change_forward.py` | `reports/2026-10-us-target-change-forward/` | UP_L·DN_L 각 150 (≈2027-05~06) |
| 23 | 업종 그룹별 A5 점수 IC | `run_sector_ic_forward.py` (A5 증분 뒤, 점수 날짜 > 2026-10-02 ∧ 20일 실현분) | `reports/2026-10-sector-ic-forward/observations.jsonl` | 기록 전용 — 몇 달 뒤에도 같은 업종이 계속 약할 때만 새 사전등록 후보 |
| 24 | 스테이블코인 발행량 → BTC | `run_stablecoin_supply_forward.py` (DefiLlama·바이낸스 공개, 수 초 — 자주 돌릴수록 '처음 본 값'이 정확) | `reports/2026-10-stablecoin-supply-forward/` | S1 40건∧6개월 · S7 20건∧12개월, 연장 1회 |
| 25 | 바이낸스 신규 상장 7일 약세 | `run_binance_listing_forward.py` (data-api 공개, 약 1~2분 — 자주 돌려도 됨) | `reports/2026-10-binance-listing-forward/` | 성숙 상장일 40 ∧ 6개월, 연장 1회(80) |
| 26 | 코인베이스 프리미엄 z ≤ −2 → BTC 24h | `run_coinbase_premium_negz_forward.py` (코인베이스·바이낸스 공개, 약 10초) | `reports/2026-10-coinbase-premium-negz-forward/` | 성숙 사건 40 ∧ 6개월(≈2027-04~), 연장 1회(80) |
| 27 | VIX 기간구조 T2 (미국) | `run_vix_term_t2_forward.py` (Yahoo 공개, 수 초 — 자주 돌려도 됨) | `reports/2026-10-vix-term-t2-forward/` | 성숙 250거래일 ∧ 12개월(≈2027-11), 연장 1회(500·24개월) |
| 28 | 기타법인 순매수 강도 ETC10 (국내) | A2a·A4 증분 뒤 `run_etc_flow_forward.py` (약 5분) | `reports/2026-10-etc-flow-forward/` | 성숙 신호월 24 ∧ 24개월(≈2028-10), 연장 1회(48·48개월) |
| 29 | 정적 VI 근사 VU (국내 장중 +10% → 종가) | `run_kr_static_vi_forward.py sync` (VM 타이머 vi-forward 가 매일 계산 → `/research-data/_status` 에서 받기, 수 초) | `reports/2026-11-kr-static-vi-forward/` | 관측일 100 ∧ 2027-05-03, 연장 1회(200 ∧ 2027-11-01) ※ 해석 시 함께 본다: shortable2 REJECT(11-01) — 공매도 거래대금 일 1억원 이상 종목(VU 의 32.4%)만 남기면 TRAIN t −1.84 로 문턱 미달 |
| 30 | VIX·실현변동성 사다리 (나스닥·반도체 3배, 코스닥 2배) | `run_vix_ladder_forward.py` (Yahoo 공개, 수 초 — 자주 돌릴수록 좋음) | `reports/2026-11-vix-ladder-forward/observations.jsonl` | 닫힌 사건 12 ∧ 2027-11-02 이후 `--judge` 1회(그 전 거부). 현재 11-02 사건 진행 중(체결 2칸) |
| 31 | 바이낸스 신규 상장 꼬리 조건(첫날 급등 → 7일 꼬리) | `run_binance_listing_tail_forward.py` (#25 다음, data-api 공개, 약 1분) | `reports/2026-11-binance-listing-tail-forward/` | 성숙 80 ∧ 주 칸 30 ∧ 6개월, 연장 1회(160·60) |
| 32 | 바이낸스 무기한 크기·손절 칸(+30% 손절·급등 건너뜀·2%) | `run_binance_listing_perp_sizing_forward.py` (#25 events.json 재사용, 일 파일·fapi 공개, 수 초) | `reports/2026-11-binance-listing-perp-sizing-forward/` | 무기한 성숙 40 ∧ 6개월, 마감 2027-11-30(미달 시 INCONCLUSIVE). **2026-11-14 현재 사건 19건 전부 무기한 없음(토큰화 주식형) — 쌓이지 않으면 INCONCLUSIVE 로 끝남** |
| 33 | 파이프라인 반증 깃발 변별력 (점수 상위 후보에 단 LLM 반증 깃발 → 20거래일 초과수익) | `python -m pipeline judge` (저장소 루트, 읽기 전용, 수 초 — 기록은 `pipeline.yml` 이 평일 20:40 에 자동으로 쌓는다. 여기서는 **건수·G0 상태만** 본다) | `data/pipeline/events/` · `diagnostics/` · `baseline/` (Actions 커밋) | 표본 시작(G0 통과 다음 날, 코드가 정함) 365일 ∧ 깃발 사건 60 ∧ 40주에 1회, 1,095일 마감. 사전등록 f7c22327 · 코드 a2d0f7f8 |
| 34 | 급락 후 반등·데드캣 (8개 지수, 20일 −20% ∧ 252일 고점 −30% 새 사건 → 63일 초과수익) | `run_drop_events_forward.py` (yfinance 공개, 약 30초 — 자주 돌려도 됨. #35 와 같은 스크립트 한 번) | `reports/2026-11-drop-events-forward/` (events·outcomes·baseline·cohort) | 성숙 wave ≥ 7 ∧ 24개월 1회, 최종 60개월(그때 wave < 7 이면 표본 부족 종결). 사전등록 b39a4a05 · 코드 d1e339a6. 드문 사건이라 기록 위주 |
| 35 | 연속 하락 셀 C (12개 지수, 5일 연속 하락 ∧ −10% 새 사건 → 21일 초과수익) | `run_drop_events_forward.py` (#34 와 같은 실행) | 위와 같은 폴더 | 성숙 wave ≥ 7 ∧ 12개월 1회, 최종 36개월. 사전등록 b39a4a05 · 코드 d1e339a6 |
| 36 | VIX 한국 지수 R1 (VIX ≤14 현금 / ≥20 매수 → 코스피·코스닥, 보유 대비) | `run_vix_kr_inv_forward.py` (yfinance 공개, 수 초 — 자주 돌려도 됨. #37 과 같은 실행) | `reports/2026-11-vix-kr-inv-forward/observations.jsonl` | 성숙 250거래일 ∧ 12개월 1회, 연장 500·24개월. 판정 불가 = 현금 날 10일 미만. 사전등록 b39a4a05 · 코드 d1e339a6 |
| 37 | VIX 인버스 B (VIX ≥20 SVXY 매수 / ≤16 현금, 보유 대비) | `run_vix_kr_inv_forward.py` (#36 과 같은 실행) | 위와 같은 폴더 | 위와 같음. 판정 불가 = 진입 3회 미만(관측 시작 때 이미 매수 상태면 새 진입이 있어야 센다). 사전등록 b39a4a05 · 코드 d1e339a6 |
| 38 | 미국 국채 월말 효과 (IEF 마지막 3거래일 월 초과 — 확인 단계 forward) | `run_ust_month_end_forward.py` (yfinance 공개, 수 초 — 월 1회면 충분. 월이 끝난 뒤 돌린다) | `reports/2026-11-ust-month-end-forward/observations.jsonl` | 완결 월 ≥ 48 ∧ 48개월(≈2030-11) 1회, INCONCLUSIVE 면 72개월 1회 연장. 확인됨 = 평균 E > 5bp ∧ 순열 p ≤ 0.05. 사전등록 bf2c52d6 · 코드 03087e2d |
| 39 | 월말 달러 (월중 나스닥 부호 → 마지막 거래일 달러 반대 베팅, 확인 단계 forward) | `run_dollar_month_end_forward.py` (yfinance 공개, 수 초 — 월 1회면 충분. 월이 끝난 뒤 돌린다, 첫 관측 2026-11 은 12-01 이후) | `reports/2026-11-dollar-month-end-forward/observations.jsonl` | 완결 월 ≥ 36 ∧ 36개월(≈2029-11) 1회, INCONCLUSIVE 면 60개월 1회 연장. 확인됨 = 평균 E > 5bp ∧ 순열 p ≤ 0.05, REJECT = 평균 E ≤ 0. 탐색(INFORMATION)은 2000~2020 재현·2021~ 반대(−9.95bp). 사전등록 20fa8023 · 코드 bf684dfb(blob c8205cd9) |
| 40 | RP-2.0 연구 정책 1개월 점검 (2026-12-24 한 번) | `python research/strategy-lab/trials.py count <표본>` + 장부 `idea-ledger.jsonl` 의 탐색 통과·확인 통과 수 | 탐색 통과 → 확인 통과 비율 ~5% 면 BH 10%→5% 로 되돌림, 15% 넘으면 유지(docs/연구정책-RP-2.1.md §6) | 2026-12-24 점검함: 확인 0/3 이나 한 계열·건수 부족, 10% 유지 권고(결정은 사용자) — docs/control/RP점검-1개월-2026-12-24.md. 다음 2028-01 |
| 41 | 국내 TOM 월말·월초 forward 확인(C) — 2026-12 부터 36개월 | `python research/strategy-lab/tom_index_explore.py --forward` (야후, 수 초. 판정은 2029-12 이후 `--judge`) | 코스피·코스닥 TOM 4일 일평균 − 나머지, Welch 단측 p ≤ 0.05 (tom-kr-forward-prereg-2026-11.md) | — |
| 42 | 코스닥 긴 연휴 직전 거래일 forward 확인(C) — 2026-12 부터 60개월·사건 ≥8 | `python research/strategy-lab/holiday_index_explore.py --forward` (야후, 수 초) | 연휴 직전 하루 수익 vs 평소, Welch 단측 p ≤ 0.05 (holiday-kosdaq-forward-prereg-2026-11.md) | — |

## 메모

- 실행 위치: 대부분 로컬 PC. #18·#19 는 VM `~/collector-venv/news`·`~/minute-raw` 에서 `--sync` 로 복사해 온다(`ssh stock-new`, hostname 은 `stock`).
- #15: `model_h5.txt` sha256 이 freeze.json 과 다르면 기록을 거부한다. 재학습 금지.
- 점수 후보 3종(`run_score_candidates_shadow.py --snapshot`)은 **매달** A5 갱신 뒤(#54 가 같은 파일을 쓴다).
- 일부 그림자는 Actions 가 자동으로 쌓는다(급등 군집 `clusters.jsonl` 은 market-movers 워크플로). 손으로 돌리지 않는다.
- 이 표가 CLAUDE.md 와 어긋나면 CLAUDE.md 가 정본이다. 새 forward 를 사전등록하면 여기에 한 행 추가한다.
| 43 | LETF 마감 반전 forward(C) — 사건 t ≥ 2026-11-30, |SMH 야간|≥3% 날 하이닉스·삼성 다음 날 반전 | `python research/strategy-lab/run_letf_reversal_forward.py` (야후, 수 초) → `reports/2026-11-letf-reversal-forward/` 커밋 | 1차 사건일 ≥60 ∧ 2027-08-30 · 최종 ≥120 ∧ 2028-05-30, 단측 t 2.0/1.75 (letf-close-reversal-forward-preregistration-2026-11.md) | — |
| 44 | WTI 만기 창 코스닥 약세 forward(C) — 2026-12 만기부터 60개월 | `python research/strategy-lab/run_wti_expiry_forward.py` (야후, 수 초, 기록 파일 없음) | — | 60개월 뒤 `--judge` 1회 (wti-expiry-kosdaq-forward-preregistration-2026-12.md) |
| 45 | 코스닥 둘째 목요일 강세 forward(C, 사후 관찰 규칙) — 2027-01 부터 60개월 | `python research/strategy-lab/run_kosdaq_expiry_day_forward.py` (야후, 수 초, 기록 파일 없음) | — | 60개월 뒤 `--judge` 1회 (kosdaq-expiry-day-forward-preregistration-2026-12.md) |
| 46 | 점수 v1 vs v2 상위 20 (KR·US) | `run_score_engine_v2_shadow.py --snapshot` (A2a·스코어링 갱신 뒤, 직전 스냅샷에서 28일 지난 날만 추가·성숙분 종가 기록) | `reports/2026-12-score-engine-v2-forward/` | 성숙 스냅샷 ≥12 ∧ 2027-12-31 이후 ∧ 갈린 종목 ≥60 (시장별), 못 채우면 "구분 불능" — 사전등록 b0a5863f |
| 47 | 쇠퇴 종목 안 매출 성장 IC (국내) | A2a 증분 뒤 `run_decline_revgrowth_forward.py` (건수만 출력, A3 사업연도 2026 반영 확인 — 2027-05 점검까지) | `reports/2026-12-decline-revgrowth-forward/records.jsonl` | 판정 달 12(p<0.001 조기, 2027-01~ 신호) · 24 최종(p<0.05) · INCONCLUSIVE 면 36. 2026-09~12 는 다리 칸. 사전등록 0dc871ef |
| 48 | 네 무리 순위평균 C4 IC·저PSR 대비 IC 증분 (국내) | A2a 증분 뒤 `run_four_cluster_combo_forward.py` (건수만 출력, A3·A3c 사업연도 2026 반영 확인 — 2027-05 점검까지) | `reports/2026-12-four-cluster-combo-forward/records.jsonl` | 칸 F1·F2 따로, 칸마다 α/2: 판정 달 12(p<0.0005 조기, 2027-01~ 신호) · 24 최종(p<0.025) · INCONCLUSIVE 면 36. 2026-09~12 는 다리 칸. 사전등록 a2bbc938 |
| 49 | 신생 기업(상장 5년) 안 40규칙(성장%+영업이익률%) IC (국내) | A2a 증분 뒤 `run_young_rule40_forward.py` (건수만 출력, A3·A1a 사업연도 2026 반영 확인 — 2027-05 점검까지) | `reports/2026-12-young-rule40-forward/records.jsonl` | 칸 F1 하나, NW t(지연 6): 판정 달 12(p<0.001 조기, 2027-01~ 신호) · 24 최종(p<0.05) · INCONCLUSIVE 면 36. 2026-09~12 는 다리 칸. 사전등록 b44e24ad |
| 50 | 임원 단독 장내매수 60일 forward(C, 국내) | `python research/strategy-lab/run_insider_solo60_forward.py` (건수만, 수집은 토요일 05:17 `insider-forward` 작업이 자동) — 수집일이 최근인지, 달마다 사건이 늘었는지만 본다 | `reports/2026-12-insider-solo60-forward/`(Actions 커밋) | 접수월 2026-10~2028-03 18개월 고정 → 2028-07 무렵 `--judge` 1회, 연장 없음. 단순 t·NW(3) 둘 다 p≤0.05 ∧ 비용 뒤>0. 사전등록 7c01d7a9 |
| 51 | 유니콘·텐배거·가치 가상 장부 9개 forward(국내) | `python scripts/picks_paper.py judge` (12개월 전에는 닫힌 달 수만) — 갱신은 `picks` 작업이 매일 자동. 볼 것: `picks/paper.json` 의 asOf 가 최근인지, 이번 달 장부가 첫 거래일에 열렸는지 | `research/company-reports/picks/paper.json`(Actions 커밋) | 닫힌 달 12개 → 2028-01 첫 거래일 뒤 1회. 두 모델 각각 양측 t ≥ 2.593. 중간 값으로 규칙·지시문을 안 고친다. 사전등록 `picks-paper-forward-preregistration-2026-12.md` |
| 52 | 50만원씩 10종목 3년 바구니(C, 국내) — 안전+쌈+작음 전체 vs 무리 | 평소: `collect_krx_daily_ext.py` 뒤 `run_tenbag_basket_forward.py --status` (진행 값만). **2027·2028·2029 년 5월 점검**: 재무(quarterly-multi 11011·fundamentals-full, DART 대량이라 사용자 확인) 갱신 뒤 `--signal <4월 마지막 거래일>` 한 번 | `reports/2026-12-tenbag-basket-forward/records.jsonl` | 2030-05-31 이후 `--judge` 1회. F1 12개월 반토막 비율·F2 월수익, 각 α 0.025. 2026-12-29 묶음은 다리(판정 제외). 사전등록 59914032 |
| 53 | 매출·이익 급증 공시 다음 날 매수 60일(C, 국내) | `python research/strategy-lab/run_earnings_notice_b60_forward.py` (건수만, 수집은 토요일 07:23 `earnings-notice-forward` 작업이 자동) — 수집일이 최근인지, 2월에 사건이 수십 건 이상 늘었는지만 본다 | `reports/2027-01-earnings-notice-b60-forward/`(Actions 커밋) | 접수 2027-01-01~2029-12-31 3년 고정 → 2030-04 무렵 `--judge` 1회(A2a·A2b 갱신 뒤), 연장 없음. 진입 주 묶음 p≤0.05 ∧ 비용 뒤>0 ∧ 세 해 중 두 해 양. 사전등록 619a47cf |
| 54 | 업종 안 비교 점수 forward(KR, 2027-01-02 동결) | 스냅샷은 점수 후보 3종 `--snapshot` 이 만든다. 개월 수 확인 `python research/strategy-lab/run_score_sector_neutral_forward.py` | `reports/2027-01-sector-neutral-score/` (판정 뒤 results.json, `git add -f`) | 성숙 36개월(≈2030-02) `--judge` 1회 (score-sector-neutral-forward-preregistration-2027-01.md) |
