# autotrader — 내 API 키로 돌리는 전략 교체형 자동매매 (한국투자증권)

전략을 파일 하나로 갈아끼우고, 모의투자와 실계좌를 같은 코드 경로로 돌린다. **기본은 항상 dry-run(주문 없음)** 이다.
설계 근거: `docs/control/autotrader-설계-2026-09-19.md`

> **이 프로그램은 수익을 보장하지 않는다.** 전략의 좋고 나쁨과 무관하게, 버그·API 변경·체결 차이로 손실이 날 수 있다.
> 실계좌 경로는 만든 쪽(Claude)이 실계좌로 시험하지 못했다 — 모의·가짜 브로커로만 검증됐다. **소액·낮은 한도로 시작한다.**

## 1. 빠른 시작 (모의투자)

```bash
# 1) 키는 저장소 루트 .env (gitignore) 또는 환경변수에만 넣는다 — 코드·설정 파일·커밋에 절대 넣지 않는다
KIS_VTS_APP_KEY=...        # 모의투자 앱키
KIS_VTS_APP_SECRET=...
KIS_VTS_ACCOUNT_NO=12345678-01

# 2) 설정 복사 (autotrader.local.json 은 gitignore)
cp autotrader/config.example.json autotrader/autotrader.local.json
cp autotrader/targets.example.json autotrader/targets.local.json     # 예시 전략용 목표 비중

# 3) 점검 → dry-run → (원하면) 모의 주문
python -m autotrader check-config
python -m autotrader run                 # 주문 없음, 계획·위험 검사 결과만 출력
python -m autotrader run --execute       # 모의투자 계좌에 실제 주문
```

## 2. 내 전략 만들기

`autotrader/strategies/_template.py` 를 `내전략.py` 로 복사하고 `decide(ctx)` 에서 **`Intent` 목록**을 돌려준다.
설정 파일에 `"strategy": "내전략"`, `"params": {...}` 를 적으면 끝이다.

```python
class MyStrategy(Strategy):
    name = "my_strategy"; markets = ["KR"]
    def decide(self, ctx):
        if "005930" not in ctx.positions("KR"):
            return [Intent("005930", "BUY", 1, market="KR", order_type="market", reason="예시")]
        return []
STRATEGY = MyStrategy
```

전략은 **브로커를 직접 부르지 않는다.** 주문은 엔진이 위험 검사를 거쳐 낸다 — 전략 버그가 한도를 뚫을 수 없다.
`ctx` 로 쓸 수 있는 것: `positions(market)` · `cash(market)` · `quote(symbol, market)` · `now` · `params` · `state`(실행 사이에 유지).
국내 지정가는 **호가단위**를 전략이 맞춰야 한다(안 맞으면 KIS 가 거절하고 그 실행이 중단된다). 시장가는 그런 걱정이 없다.

## 3. 안전장치 (엔진이 강제)

| 장치 | 내용 |
|---|---|
| dry-run 기본 | `--execute` 없으면 주문이 안 나간다 |
| 허용 종목 | `symbol_allowlist` 에 없는 종목은 거부, 목록이 비면 `--execute` 자체가 막힘 |
| 금액 한도 | 주문당 · 일일(원장 누적, 실행이 달라도 합산) · 실행당 주문 수 · 종목당 보유금액. 기본값이 보수적이다 |
| 가격 밴드 | 지정가가 직전 시세에서 ±5% 를 넘으면 거부(호가 착오 방지) |
| 공매도·신용 없음 | 가진 수량 이상 매도 거부, 현금 초과 매수 거부 |
| 킬 스위치 | `python -m autotrader kill` — 주문 **직전마다** 다시 확인. 해제 `resume` |
| 원격 킬(태블릿) | **엔진이 도는 기기의 상태 폴더만 본다 — PC 웹의 킬 버튼은 태블릿에 안 닿는다.** 태블릿은 Workers 의 요청을 매분 가져가 `kill-all`(기본+모든 프로필)을 켠다. 요청: PC `scripts/kill-tablet.ps1`, 폰은 정지 링크(아래). 해제는 태블릿에서 `resume-all` 뿐 |
| 우리 주문만 취소 | 원장에 주문번호가 있는 것만 취소. 수동으로 낸 주문은 안 건드리고 그 종목은 건너뜀 |
| 주문 무재시도 | 주문 실패는 재시도 없이 그 실행을 중단(중복 주문 방지) |
| 시크릿 | 키는 환경변수/.env 에서만. 로그·리포트에 안 남고, 토큰·원장·상태는 `autotrader/state/`(gitignore) |

모든 실행은 `autotrader/state/runs/<시각>.json` 리포트와 `ledger.jsonl`(주문 기록 — 보내기 전 `intent` 부터, 종류는 `engine.py` 머리말) 을 남긴다. `python -m autotrader status`.

**주문 결과를 모를 때**(응답이 끊기거나 보내는 도중 꺼짐): 다시 보내지 않고 '불명'으로 둔다. 증권사 주문내역·체결·잔고로 확실해질 때만 저절로 풀리고, 시간이 지났다고 풀지 않는다. 앱에서 직접 취소·정정한 주문은 저절로 우리 것으로 보지 않고 확인을 청한다.
그동안 그 종목은 새 매수를 안 한다. 매수가 불명이면 손절은 나간다. 매도가 불명이면 손절도 다시 내지 않고 30분마다 긴급 알림이 온다.
알림을 받으면 증권사 앱에서 확인하고 `python -m autotrader --profile <이름> resolve`(목록) → `resolve <번호> --none`(접수 안 됨) 또는 `--order-no <주문번호>`(접수됨).
업비트·빗썸에는 아직 없다.

## 4. 실전 전환 (전부 사용자가 직접) — 체크리스트

1. **모의로 충분히 돌린다.** 전략이 낸 주문, 체결, 미체결 처리를 모의에서 관찰한다.
2. KIS Open API **실전 앱키**를 발급한다. 가능하면 **주문 권한만, IP 제한 포함**. 키 이름은 시세용 `KIS_APP_KEY` 와 섞이지 않게
   `KIS_LIVE_APP_KEY` / `KIS_LIVE_APP_SECRET` / `KIS_LIVE_ACCOUNT_NO` 를 쓴다.
3. **실전 TR_ID 를 공식 예제와 대조한다.** — 2026-09-22 대조 완료: TR_ID 13개 일치, 주문 본문 2건 수정
   (docs/control/autotrader-실전TRID-대조-2026-09-22.md). 남은 것은 새 본문을 모의 주문으로 확인하는 것뿐.
   `autotrader/kis.py` 의 `TR_IDS` 표를 KIS 공식 저장소(`koreainvestment/open-trading-api`, `examples_user/`)와 맞춰 보고,
   해외 매도의 `SLL_TYPE` 필드도 확인한다. 맞으면 설정의 `"live": {"tr_ids_reviewed": true}` 로 표시한다.
4. 설정 `"mode": "live"` 로 바꾸고 **먼저 `--execute` 없이 dry-run** — 실전 키로 잔고·시세 조회만 확인한다(읽기 전용).
5. 한도를 **아주 작게** 잡는다(`risk`). 실계좌 `--execute` 는 아래 셋이 **모두** 있어야 열린다:
   - 설정 `"live": {"enabled": true, "tr_ids_reviewed": true}`
   - 환경변수 `AUTOTRADER_ALLOW_LIVE=I-ACCEPT-REAL-TRADES` (설정 파일만 고쳐서는 못 켠다 — 서비스 환경에만 둔다)
   - 실행 인자 `--execute`
6. 며칠 관찰한 뒤 한도를 올린다. **킬 스위치 사용법을 미리 익혀 둔다.**

하나라도 빠지면 실행이 거부된다(조용히 강등하지 않는다). `python -m autotrader check-config` 가 무엇이 빠졌는지 알려 준다.

## 5. 서버(VM)에서 자동으로 돌리기

`deploy/autotrader.service` / `.timer` 는 5분마다 `run-due` 를 부른다 — **프로필(§8)의 예약 시각이 된 것만** 돈다. **dry-run 으로 배포**된다:

```bash
sudo cp deploy/autotrader.service deploy/autotrader.timer /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl enable --now autotrader.timer                 # 먼저 dry-run 으로 로그 확인(~/collector-venv/logs/autotrader.log)
sudo systemctl edit autotrader.service                       # 주문을 켜려면 ExecStart 를 비우고 run-due --execute 로,
                                                             # 실전이면 Environment=AUTOTRADER_ALLOW_LIVE=... 도 여기에만
```

`--execute` 를 붙여도 주문은 프로필 파일에 `"auto": "execute"` 인 프로필만 나간다. VM 에는 GitHub 자격증명을 두지 않는다(프로젝트 규칙) —
`state/` 는 VM 로컬이고 커밋되지 않는다. 코드 갱신은 매일 06:30 `collector-pull` 이 한다.

## 6. 한계 (정직하게)

- 실전 TR_ID·해외 매도 `SLL_TYPE`·시세 TR 은 2026-09-22 공식 예제와 대조했다(§4-3). 조회 TR 이 틀리면 조회가 실패할 뿐이지만 **주문 TR 이 틀리면 거절되거나 다른 동작일 수 있다.**
- 해외는 나스닥(NASD)만. 국내 주문 취소는 지원하지 않는다(KRX 당일물 — 장 마감에 소멸, 남은 미체결이 있으면 그 종목은 그날 건너뜀).
- 잔고 기준 정합(브로커가 정본)이지만 부분체결·정정·호가단위·거래정지 종목 등은 전략이 다룬다.
- 선물·옵션은 이 프로그램 범위가 아니다(기존 RV20 선물 자동화는 별도 경로로 돈다). 크립토는 업비트 원화 마켓 시장가만(§11).
- 예제 전략 `target_weights` 는 구조를 보여주는 예시다 — 수익성을 검증한 전략이 아니다.

## 7. 폰에서 보는 웹 화면 (읽기 전용)

VM 에서 돌리고 폰으로 본다. **보기만 가능**하다(주문·킬 스위치 버튼 없음). 설치는 `docs/control/autotrader-웹화면-설치-가이드.md`(초등학생용 순서 안내).

- `python -m autotrader snapshot` — 브로커를 읽기 전용으로 조회해 `state/snapshot.json` 갱신(5분 타이머 `autotrader-snapshot`)
- `python -m autotrader serve` — 127.0.0.1:8787 웹 서버(HTTPS·주소는 **기존 nginx** 가 `/autotrader/` 경로로 넘겨준다 — `--base-path /autotrader`, 예시 `deploy/nginx-autotrader.location.example`). **KIS 키를 못 읽는다**(유닛이 `.env` 접근 차단)
- `python -m autotrader web-setup` — 비밀번호(12자 이상)와 인증앱(TOTP) 등록. 비밀번호는 화면에 안 보이게 입력, 인증앱 키는 그때 한 번만 출력
- 노출: 로그인 전 = 로그인 폼뿐 · 로그인 후 = 요약 + 상세(보유·잔고·주문, 계좌번호는 어디에도 안 나옴). 로그인은 비밀번호 + 인증앱 한 번,
  **30일 유지**(설정 `web.session_hours`, 기본 720 · 세션은 `state/web_sessions.json` 에 토큰 해시만 — 웹 재시작에도 유지).
  **패스키가 있으면 조작(켜기·끄기·실행·킬 해제)과 금액 보기(상세·실계좌 요약, 5분)는 전부 지문**이고 인증앱 코드는 거부한다.
  킬 켜기만 확인 없이 즉시. 패스키가 없으면 예전처럼 인증앱 코드. 금액 보기 재확인을 끄려면 `web.require_reauth_for_details: false`.
  **전 기기 로그아웃**(폰 분실 등, 재시작 불필요): `cd ~/collector && ~/collector-venv/bin/python3 -m autotrader --config ~/collector-venv/autotrader/autotrader.local.json logout-all`.
  `web-setup --reset`·`passkey-reset` 도 모든 로그인을 끊는다(세션 세대 — 보안 재검토 N3). 요약 첫 화면도 재확인 전에는 금액·보유를 숨긴다(N2).
- **로그인 알림**: `python -m autotrader notify-logins`(유닛 `autotrader-notify`)가 로그인 기록을 읽어 텔레그램으로 알린다 — 성공 즉시, 실패는 묶어서, 시간당 상한. **토큰은 이 프로세스만** 가진다(웹 프로세스는 못 봄). `--test` 로 연결 확인.
- 잠금: 같은 IP 5번 실패 15분 · 전체 20번/시간 실패 30분 · 유휴 15분 로그아웃 · 쿠키 HttpOnly/Secure/SameSite=Lax(11-01 Strict→Lax — 모니터링 화면 링크로 들어올 때 로그인이 풀려 보이던 것. 상태 변경은 POST+CSRF+지문)
- 한계: 패스키(지문) 인증은 아직 없다(다음 단계). 인터넷에 열리는 주소이므로 인증 코드의 결함이 가장 큰 위험이다 —
  회귀 `scripts/test-autotrader-web.py`(52건)와 변이 테스트로 핀했지만 외부 보안 검토는 받지 않았다.

## 8. 프로필 — 키와 전략을 바꿔 끼우기

프로필 = **키 묶음 + 전략 + 한도 + 예약 시각**을 이름 하나로 묶은 JSON 파일이다. 기본 설정 파일 옆 `profiles/<이름>.json`
(VM: `~/collector-venv/autotrader/profiles/`). 여러 개를 동시에 둘 수 있고, 각자 원장·킬 스위치·토큰·전략 상태가 따로다
(`state/profiles/<이름>/`). 웹 화면에 프로필마다 카드가 한 장씩 뜬다.

```bash
python3 -m autotrader new-profile samsung --strategy target_weights --key-prefix KIS_VTS      # 파일 생성(auto=off)
python3 -m autotrader profiles                                                              # 목록·키 유무·마지막 예약 실행
python3 -m autotrader --profile samsung run                                                 # 손으로 한 번(dry-run)
python3 -m autotrader --profile samsung kill                                                # 이 프로필만 킬 스위치
```

| 키 | 뜻 |
|---|---|
| `key_prefix` | 키 묶음. `KIS_VTS2` 면 `.env` 의 `KIS_VTS2_APP_KEY` / `KIS_VTS2_APP_SECRET` / `KIS_VTS2_ACCOUNT_NO` 를 쓴다. **키를 바꾸려면 .env 에 새 이름으로 넣고 여기만 바꾼다.** 시세용 `KIS_APP_KEY` 는 고를 수 없다 |
| `strategy` · `params` | 전략 파일 이름(`strategies/<이름>.py`)과 그 설정. **전략을 바꾸려면 여기만 바꾼다** |
| `auto` | `off`(예약 실행 안 함) · `dry`(예약 시각에 주문 없이 계획만) · `execute`(예약 시각에 주문 — 타이머에도 `--execute` 가 있어야) |
| `run_at` · `days` | 예약 시각 KST 목록(`["09:10","15:00"]`) · `weekdays`(기본) 또는 `daily`. 예약 뒤 20분 안에만 돈다 |
| `mode` · `markets` · `symbol_allowlist` · `risk` · `live` | §1~§4 와 같다 |

- 같은 회차는 한 번만 돈다(성공·실패 무관, 실행 **전에** 기록 — 재시도로 중복 주문을 내지 않는다).
- 주문 접수·오류·실행 거부는 텔레그램(`TELEGRAM_CHAT_ID`)으로 요약이 온다. 깨진 프로필 파일은 하루 한 번 알린다.
- 공휴일은 모른다 — 장이 닫힌 날 국내 주문은 KIS 가 거절하고 그 회차가 오류로 끝난다(다음 회차에 영향 없음).
- 같은 계좌를 여러 프로필이 쓰면, 서로의 미체결 주문을 "남의 주문"으로 보고 그 종목을 건너뛴다(안전 쪽).

### 8-1. 무한매수법 프로필 (`strategies/infinite_buying.py`)

옛 러너(`research/strategy-lab/run_infinite_buying_daily.py --mode vts`)와 **같은 엔진·같은 계약**이다. 2026-09-22 VM 에서
같은 계좌·같은 상태로 dry-run 해 8건(TQQQ·SOXL 각 4건)의 가격·수량이 옛 러너와 완전히 같음을 확인했다.

```json
"strategy": "infinite_buying",
"params": {"rules_file": "/home/ubuntu/collector-venv/infbuy/_rules.local.json", "tickers": ["TQQQ", "SOXL"],
           "seed_usd": 50000, "splits": 40, "import_state_dir": "/home/ubuntu/collector-venv/infbuy/state"},
"markets": ["US"], "symbol_allowlist": ["TQQQ", "SOXL"], "run_at": ["23:35"],
"risk": {"US": {"max_order_value": 3000, "max_daily_value": 10000, "max_orders_per_run": 20, "price_band_pct": 30,
                "max_position_value": 60000, "allow_sell": true}}
```

- `run_at` 은 **미국 정규장 안**이어야 한다 — KIS 모의투자는 개장 전 해외 주문을 `40570000 모의투자 장시작전` 으로 거절한다
  (2026-09-28 21:30 첫 실주문 회차 실측). 23:35 KST 는 서머타임(개장 22:30)·표준시(23:30) 둘 다 장중이다.
- `import_state_dir` 는 옛 러너의 회차(T)를 **처음 한 번만** 이어받는다. 이후엔 프로필 상태만 쓴다.
- 한도는 기본값(주문당 $300·가격밴드 5%)으로는 전부 거부된다 — 위처럼 넓힌다(큰수 매도가 시세보다 +15% 안팎).
- **옛 러너 타이머(`infinite-buying-vts`)와 둘 다 주문을 켜지 않는다** — 같은 계좌에 같은 주문이 두 번 나간다.
  프로필로 옮기면 `sudo systemctl disable --now infinite-buying-vts.timer` 후 프로필 `auto` 를 올린다.
  (서로의 미체결은 "남의 주문"으로 보고 그 종목을 건너뛰긴 하지만, 그건 겹침을 늦게 막는 장치이지 막는 방법이 아니다.)
- 모의투자는 LOC 를 못 받아 지정가로 낸다 — 이 숫자는 전략 판정용이 아니다(판정 정본은 옛 러너 `--mode paper`).
- MOC(역전 첫날 매도)는 autotrader 에 없는 주문이라 건너뛰고 상태에 `skippedMOC` 로 남긴다 — **실전에서는 규칙과 다르다**.
- **실계좌 초안** `autotrader/profiles.example/infbuy-live.json`(11-06, auto off · live 꺼짐 · 종목당 $5,000 · 주문 $300·일 $1,000).
  모의 회차를 이어받지 않는다(T=0). 주문 1건 ≈ seed/80 이라 seed 가 작으면 0주·반올림 오차 — 파일 `_설명` 참고. 켜기는 §4·§9.
- **체결 원장(실현손익)이 비면** 조회 전용 진단·되살리기: `python -m autotrader --config … --profile infbuy fills-sync --days 60`.
  `fills.json` 의 `sync` 에 매 동기화의 조회 기간·받은 행·맞춘 행·오류·주문번호 표본이 남는다(스냅샷은 최근 7일 주문만 다시 묻는다).

## 9. 웹 화면에서 조작하기 — 모의는 바로, 실계좌는 서버가 허락한 것만

상세 화면의 "조작" 칸: 자동 끄기·dry-run·주문 켜기, 지금 실행, 킬 스위치. 웹은 **요청 파일만** 쓰고(키 없음) 주문은 `run-due` 가 낸다.
킬 켜기 말고는 매번 새 인증앱 코드가 필요하고, 모든 조작은 텔레그램으로 즉시 온다.

**실계좌 프로필을 웹에서 켜려면 서버에서 먼저 한 번**(전부 사용자가 한다):

1. 실전 키를 `.env` 에 `KIS_LIVE_APP_KEY` / `_APP_SECRET` / `_ACCOUNT_NO`(또는 원하는 접두사)로 넣는다.
2. 실전 TR_ID 를 공식 문서와 대조한다(§4-3).
3. 프로필 파일에 아래를 적는다. **한도는 작게** — 웹이 뚫렸을 때의 손실 상한이 이 값이다(웹은 한도·종목·키를 못 바꾼다).
   ```json
   "mode": "live", "key_prefix": "KIS_LIVE", "web_live_allowed": true, "auto": "off",
   "live": {"enabled": true, "tr_ids_reviewed": true},
   "risk": {"US": {"max_order_value": 300, "max_daily_value": 1000, ...}}
   ```
4. `sudo systemctl edit autotrader.service` 에 `Environment=AUTOTRADER_ALLOW_LIVE=I-ACCEPT-REAL-TRADES` 와 `run-due --execute`.

그 뒤로는 웹에서 켜고 끈다. 실계좌 **주문 켜기**와 주문 상태의 **지금 실행**에는 인증앱 코드 + 확인 문구 `실계좌주문` 이 필요하다.
끄기·킬 스위치는 문구 없이 된다. `web_live_allowed` 가 없는 실전 프로필은 웹에서 끄기만 된다.
실계좌 프로필을 연결하면 그 보유·손익이 웹 화면에 보인다(계좌번호는 안 보인다).

### 9-1. 패스키(지문) — 실계좌 주문 켜기를 피싱에서 지킨다

인증앱 코드는 가짜 로그인 화면이 받아서 그대로 중계하면 뚫린다. 패스키는 브라우저가 **주소(도메인)에 묶어** 서명하므로
가짜 사이트에서는 서명 자체가 안 나온다. 그래서 **패스키가 하나라도 등록되면 실계좌 주문 켜기·실행은 패스키로만** 된다.

- 서버 준비(한 번): `~/collector-venv/bin/pip install "webauthn>=2.2,<3"`, 기본 설정 `web` 에
  `"rp_id": "wonithink-stock.duckdns.org", "origin": "https://wonithink-stock.duckdns.org"` → `sudo systemctl restart autotrader-web`
- 등록: 폰 화면 → "🔑 패스키(지문) 관리" → 인증앱 코드 → "이 기기로 패스키 등록". 여러 기기 등록 가능. 등록은 텔레그램으로 알린다.
- 등록 코드(서버): `cd ~/collector && ~/collector-venv/bin/python3 -m autotrader --config ~/collector-venv/autotrader/autotrader.local.json passkey-enroll`
- 삭제는 **서버에서만**: 같은 명령의 끝을 `passkey-reset` 으로 (웹에서 지울 수 있으면 공격자가 지우고 코드 방식으로 되돌린다).
- 폰을 잃어버리면 서버에서 `passkey-reset` 후 새 폰으로 다시 등록한다. 로그인은 여전히 비밀번호 + 인증앱 코드다.

## 10. 직접매매 계획 카드 — `plan_trader` (모의투자 전용, 국내)

웹 `/plans` 에서 진입 구간·손절·목표·1회 손실 %를 적으면, 5분마다 현재가를 보고 **모의투자 계좌에서** 시장가로 사고판다.
결과는 실제 체결가 기준 R 배수로 쌓인다(종료 30건 전엔 판단하지 않는다). 설계: `docs/control/직접매매-계획카드-설계-2026-09-27.md` §10.

프로필 예(`profiles/plans.json`):
```json
{"strategy": "plan_trader", "mode": "paper", "key_prefix": "KIS_VTS", "markets": ["KR"],
 "symbol_allowlist": ["005930", "000660"], "params": {"capital": 10000000},
 "risk": {"KR": {"max_order_value": 5000000, "max_position_value": 5000000, "max_daily_value": 20000000}},
 "auto": "off", "run_at": ["09:05-15:15/5"], "days": "weekdays"}
```
- `run_at` 의 `"HH:MM-HH:MM/분"` 은 그 사이를 분 간격으로 편다(5~60분).
- 수량 = floor(capital × 위험% ÷ (진입 상단 − 손절)). 허용 종목 밖·한도 초과 계획은 **입력 단계에서** 거부한다.
- **계획만(주문 없음)**: 태블릿에서 `bash autotrader/termux/setup-plans.sh --plan-only`. 잠금 파일 `autotrader/state/PLAN_ONLY` 가 있는 동안
  계획 계산·계좌 조회는 되고 매수·매도·취소는 **모든 프로필·증권사의 전송 함수가 거부**한다. 폰·웹·프로필 수정·재부팅·코드 갱신으로는 안 풀리고, 사람이 파일을 지워야 풀린다.
  손절 매도도 막히므로 보유가 없을 때 쓴다. 계산 결과는 `/plans` 실행 기록의 '주문 없음' 회차로 본다. 조건이 맞은 계획은 '진입 조건 충족(주문 안 함)'·
  '청산 조건 충족(주문 안 함)'으로 뜨고(그날만), 저장되는 상태도 대기·보유 그대로다. '진입 주문'·'청산 주문'은 잠그기 전에 실제로 낸 주문뿐이다.
  풀고 자동매매를 다시 켜면 조건이 맞는 계획은 같은 날이라도 다음 점검에서 바로 주문한다 — 풀기 전에 남은 계획부터 확인한다.
- 실계좌(`mode: live`)면 전략이 오류로 끝난다 — 주문 없음. 전환은 별도 결정.
- 5분 폴링이라 손절이 늦고 갭은 못 막는다. 화면의 '−1R 보다 크게 잃은 건'이 그 비용이다.
- **종목 분석 카드**: `/plans` 에서 종목명을 조회하면 현재가·52주·ATR·PBR·증권사 목표가와 규칙 계산값(손절 = 진입 상단 − 3×ATR,
  목표 = +1.5×손절폭 — 연구 변형 C, 검증 결과를 화면에 같이 적는다)이 뜨고 폼에 채워진다. "미리보기"는 저장 없이 점검만. 투자 자문 아님.

### 전략 스위치 (요약 화면 맨 위)
프로필마다 상태(꺼짐 · 계획만 · 주문 켜짐 · 주문 대기 · 킬 ON)와 **켜기/끄기 버튼 하나**(지문). 주문은 **서버 허용(타이머 `--execute`,
전 프로필 공통 · 한 번만 켠다) × 그 프로필 '주문 켜짐'** 일 때만 나간다. 서버 허용 상태는 run-due 가 5분마다 남기는 `state/run_due.json`
으로 보인다(12분 넘게 안 바뀌면 '타이머 멈춤?'). 실계좌 프로필은 여기서 켜지 않는다(상세 화면 — 확인 문구). 페이퍼 엔진(PBR 등) 슬리브는
별도 엔진이라 상태만 보인다.

## 11. 업비트 실계좌 — 코인베이스 프리미엄 C24 (`coinbase_premium`, broker `upbit`)

설계: `docs/control/코인베이스프리미엄-실계좌연결-설계-2026-10-30.md`. 규칙은 모의 슬리브(사전등록 4f6eace)와 같다 —
z ≥ +2 정시에 KRW-BTC 시장가 매수, 신호 +24시간 뒤 첫 실행에서 시장가 매도, 30분 넘게 늦으면 진입 안 함.
신호 함수는 `research/strategy-lab/run_coinbase_premium_paper.py` 를 그대로 불러 쓴다(회귀가 같은 진입 시각을 핀).
**판정 정본은 모의 원장이다** — 이 프로필은 실제 체결 비용 기록이다. **켜기(실주문)는 사용자만.**

- 업비트에는 모의투자가 없다 → `mode` 는 `live` 고정. 주문 없이 보려면 `auto: "dry"`.
- 포지션은 **체결 확인 뒤에만** 생긴다(원장 clientId → 업비트 체결량). 매도는 **이 전략이 산 수량만** — 계좌의 개인 BTC 는 안 건드린다.
- 주문마다 업비트 `identifier`(`cbprem-YYYYMMDDHH-buy` 등, KST)를 보낸다 — 같은 값은 거래소가 다시 안 받는다(중복 주문 방지).
- 웹 실현손익은 이 프로필 체결만 센다(업비트는 시작 보유를 원가에 안 넣는다). 거래별 bp 는 상태 파일 `strategy_coinbase_premium.json` 의 `trades`.
- 청산이 신호 +26시간을 넘기면·체결 0·계좌에 BTC 가 모자라면 텔레그램 `매매•보안` 방에 "알림" 줄이 온다.

**켜는 순서 (전부 사용자, VM)**

1. 업비트 → Open API 키 발급: 권한 **자산조회·주문조회·주문하기만**(출금·입금 체크 금지), 허용 IP `129.225.145.14`.
2. `~/collector-venv/.env` 에 `UPBIT_TRADE_ACCESS_KEY=…` · `UPBIT_TRADE_SECRET_KEY=…` (조회용 `UPBIT_ACCESS_KEY` 와 별개).
3. 프로필 `~/collector-venv/autotrader/profiles/cbprem.json` — 처음엔 `auto: "dry"`:
   ```json
   {"strategy": "coinbase_premium", "broker": "upbit", "mode": "live", "key_prefix": "UPBIT_TRADE",
    "markets": ["UPBIT"], "symbol_allowlist": ["KRW-BTC"], "auto": "dry",
    "run_at": ["00:02-23:02/60"], "days": "daily", "params": {"notional_krw": 1000000},
    "risk": {"UPBIT": {"max_order_value": 1500000, "max_daily_value": 3000000, "max_orders_per_run": 1,
                       "max_position_value": 1500000, "allow_sell": true}},
    "live": {"enabled": false, "tr_ids_reviewed": false}, "web_live_allowed": true}
   ```
   - `max_order_value` 는 **매도에도** 걸린다 — 24시간 사이 BTC 가 올라 매도 금액이 한도를 넘으면 청산이 거부된다. 그래서 1회 금액의 1.5배.
   - `max_position_value` 는 계좌의 **KRW-BTC 전체** 평가액(개인 보유 포함)에 걸린다 — 개인 BTC 가 있으면 그 평가액 + 150만원으로 둔다.
   - 매수에는 원화가 1회 금액 + 수수료(약 0.05%)만큼 있어야 한다.
4. 키 확인(주문 안 만듦 — 업비트 '주문 생성 테스트'):
   `cd ~/collector && ~/collector-venv/bin/python3 -m autotrader --config ~/collector-venv/autotrader/autotrader.local.json --profile cbprem upbit-probe`
   → 세 줄 모두 `ok` 면 프로필 `live.tr_ids_reviewed: true`.
5. 며칠 dry-run: `state/profiles/cbprem/strategy_coinbase_premium.json` 의 `log` 가 모의 슬리브 로그(`cbprem-paper/runs.jsonl`)와 같은 시각을 보는지 대조.
6. 프로필 `live.enabled: true` · `autotrader.service` 환경에 `AUTOTRADER_ALLOW_LIVE=I-ACCEPT-REAL-TRADES`(§4·§9) — 타이머는 이미 `run-due --execute`.
7. 웹 → 지문(패스키) → 이 프로필 **주문 켜기**. 끄기·킬 스위치는 웹에서 바로.

## 12. 빗썸 실계좌 — 크립토 목표 비중 (`crypto_weights`, broker `bithumb`, 2026-11-01)

설계·공식 문서 확인: `docs/control/빗썸-autotrader-어댑터-설계-2026-11-01.md`(§6). 업비트(§11)와 같은 전략·웹·킬 스위치를 쓰고, 다른 점만 적는다.

- 프로필: `"broker": "bithumb"`, `"markets": ["BITHUMB"]`, `"mode": "live"`, `"key_prefix": "BITHUMB_TRADE"`(→ `BITHUMB_TRADE_ACCESS_KEY` / `_SECRET_KEY`, 조회용 `BITHUMB_ACCESS_KEY` 는 못 고른다), 전략 `params.market: "BITHUMB"`, 한도는 `risk.BITHUMB`.
- 시장가만: 매수 = 총액(`order_type price`), 매도 = 수량(`market`). 주문 식별자 `client_order_id`(우리 `clientId`)를 보내고, 보내기 전에 같은 값의 주문이 있으면 안 보낸다.
- **빗썸에는 주문 생성 '테스트'가 없다.** `bithumb-probe` 대신 `upbit-probe` 명령이 빗썸 프로필도 받는다(`--profile`) — 잔고·대기 주문 조회만 확인한다.
- **켜기 전 필수 — 소액 실검증(P2, 사용자 직접)**: 빗썸에 5,000~10,000원을 입금해 ① 시장가 매수 1회 → 전량 매도 1회(빗썸 앱 또는 `--execute` 1회) ② 같은 `client_order_id` 로 두 번 보내 거절되는지 ③ 결과(주문 조회 응답 원문, 키 가린 것)를 Claude 에게 보여 줘 어댑터 파싱을 맞춘다. 확인 전에는 `live.tr_ids_reviewed` 를 켜지 않는다. 그다음 업비트와 같은 순서(dry-run → `live.enabled` → 패스키 켜기).

### 12-1. 한 바구니 프로필 초안 (`autotrader/profiles.example/cw-upbit.json`, `cw-bithumb.json`)

후보 80개(거래대금 상위·경고·스테이블 제외) 중 **최근 30일 평균 거래대금 상위 30개**를 거래대금 비례로 담고 한 코인은 기타의 15% 까지. `auto: dry` · `live.enabled: false` 라 주문은 안 나간다.
쓰려면 VM 에서 `cp autotrader/profiles.example/cw-upbit.json ~/collector-venv/autotrader/profiles/` 로 복사한 뒤 `capital_krw`(이 전략의 자본, 5,000~10,000,000원 안)를 정한다. 코인당 주문은 최소 5,000원(그 아래는 안 낸다).
빗썸은 `BITHUMB_TRADE_ACCESS_KEY/_SECRET_KEY` 가 `.env` 에 있어야 dry-run 이 돈다. 후보 목록은 생성 시점 기준이라 가끔 갱신한다.

## 13. 규칙 자동매매 — `rule_basket` (모의투자 전용, 국내, 2026-12-26)

연구 쪽이 매달 만드는 종목표(`selection.json`)대로 모의계좌에서 같은 금액씩 사고, 표에서 빠지면 판다. 지금은 PBR 결합 하나(프로필 `rule-pbr`, 투자금 1,000만 원).

- 켜고 끄기: 폰 `/app` '규칙' 탭(꺼짐 → 계획만 → 모의 주문, 지문). 실계좌는 설정·전략·폰 서버 세 곳에서 막혀 있다.
- 종목표 기준일(월 첫 거래일)부터 14일 안에만 새로 산다. 한 번에 5건, 한 종목은 하루 한 번. 지난 주문의 체결을 모르면 그 종목은 건너뛴다.
- 이 규칙이 산 수량만 센다. 직접매매 계획과 같은 종목은 서로 피한다(계획 쪽이 계좌 수량 차이로 체결을 세기 때문).
- 백테스트와 다른 점: 시가 단일가가 아니라 장중 시장가이고, 종목표가 나온 날 뒤에 산다. 화면 수익은 비용 빼기 전이다.
- 규칙 추가: `strategies/rule_basket.py` 의 `RULES` 에 한 줄 + `termux/repo-data.sh`(파일)·`run-loop.sh`·`setup-plans.sh`(프로필 이름) + `profiles.example/`. 시험 `scripts/test-autotrader-rules.py`.
