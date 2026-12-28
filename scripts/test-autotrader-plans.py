#!/usr/bin/env python3
"""autotrader 직접매매 계획 카드(plan_trader) 회귀 — 키·네트워크 없이 돈다.

핀하는 것: 입력 검증(허용 종목·순서·한도·자본 없음) · 수량 = 자본×위험% ÷ (진입 상단−손절) · 상태 전이(진입은 하루 한 번,
당일물 미체결은 다음 날 대기로, 다른 전략 몫 수량은 안 센다, 청산 시도 하루 3번) · 엔진을 거쳐 시장가 주문 + 원장에 계획 id ·
실계좌면 주문 없음 · 장 밖이면 주문 없음 · 허용 종목 밖은 엔진이 거부 · 체결가로 R 배수(모르면 None) · 웹은 지문 재확인 뒤에만
보고·입력하고 plans.json 만 쓴다 · 웹 입력은 텔레그램 조작 알림으로 · run_at 범위 표기.

    python scripts/test-autotrader-plans.py
"""
import socket
import io
import contextlib
import json
import math
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ---- 격리: 이 시험은 실제 키·.env·바깥 서버를 쓰지 않는다. 2026-12-28 에 run-due 시험이 저장소 .env 의 모의계좌 키와
# 텔레그램으로 접속하던 것을 찾았다. 새는 길이 다시 생기면 연결 전에 끊고 시험을 실패시킨다.
FAKE = {"KIS_VTS_APP_KEY": "FAKE-APP-KEY", "KIS_VTS_APP_SECRET": "FAKE-APP-SECRET", "KIS_VTS_ACCOUNT_NO": "00000000-99",
        "TELEGRAM_BOT_TOKEN": "000000:FAKE-BOT-TOKEN", "TELEGRAM_TRADE_CHAT_ID": "FAKE-CHAT"}
LEAKS, OURS = [], set()                                     # 막은 시도 · 이 시험이 직접 연 포트
for _k in [k for k in os.environ if k.upper().startswith(("KIS_", "TELEGRAM_", "UPBIT_", "BITHUMB_", "AUTOTRADER_")) or k.upper().endswith("_PROXY")]:
    del os.environ[_k]
os.environ.update(FAKE)
_listen = socket.socket.listen


def _own_listen(sock, *a):
    _listen(sock, *a)
    OURS.add(sock.getsockname()[1])


def _seal(event, args):
    """파이썬 감사 훅 — 연결·이름 조회·파일 열기를 하기 직전에 불린다."""
    what = None
    if event in ("socket.connect", "socket.sendto") and isinstance(args[1], tuple) and not (args[1][0] in ("127.0.0.1", "::1") and args[1][1] in OURS):
        what = f"연결 {args[1][0]}:{args[1][1]}"
    elif event == "socket.getaddrinfo" and args[0] not in (None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0"):
        what = f"이름 조회 {args[0]}"
    elif event == "open" and isinstance(args[0], (str, os.PathLike)):
        f = Path(os.path.abspath(args[0]))
        if f.name == ".env" or (ROOT / "autotrader" in f.parents and (f.suffix == ".json" or "state" in f.parts) and "profiles.example" not in f.parts):
            what = f"실제 설정 {f.name}"
    elif event == "subprocess.Popen":
        what = "다른 프로그램 실행"
    if what:
        LEAKS.append(what)
        raise PermissionError(f"시험 격리: {what} 을(를) 막았다")


socket.socket.listen = _own_listen
sys.addaudithook(_seal)

from autotrader import cli, config, notify, web                               # noqa: E402
from autotrader import web_auth as A                                          # noqa: E402
from autotrader.broker import FakeBroker                                      # noqa: E402
from autotrader.config import due_slots, expand_run_at, load_profile, normalize_config, validate_config   # noqa: E402
from autotrader.engine import KST, Ledger, run_once                           # noqa: E402
from autotrader.models import Position                                        # noqa: E402
from autotrader.plans import (MAX_EXIT_TRIES, build_plan, fills_by_plan, load_plans, outcome, save_plans,   # noqa: E402
                              size_qty, step, summarize)
from autotrader.strategy import load_strategy                                 # noqa: E402

config._read_env_file = lambda p, env: None                 # .env 는 열지 않는다. 키는 위의 가짜뿐


def _no_service():
    raise OSError("시험에는 이 PC 의 계좌·시세 서비스가 없다")


web._fetch_accounts = web._fetch_intraday = _no_service


def check_sealed():
    """격리가 확인되지 않으면 한 건도 돌리지 않는다."""
    if cli.load_env() != FAKE:
        sys.exit("중단: 시험용 가짜 키가 아닌 인증정보가 보인다 — 시험을 돌리지 않았다")      # 값은 찍지 않는다
    # 문서용 주소·없는 경로로 차단이 살아 있는지 본다(차단이 고장 나도 실제 것에 닿지 않는다)
    for bad in (lambda: socket.create_connection(("192.0.2.1", 443), timeout=1), lambda: socket.create_connection(("127.0.0.1", 9), timeout=1),
                lambda: socket.getaddrinfo("example.invalid", 443), lambda: open(ROOT / "scripts" / "없는폴더" / ".env", encoding="utf-8")):
        try:
            bad()
        except PermissionError:
            continue
        except OSError:
            pass
        sys.exit("중단: 외부 연결·.env 차단이 동작하지 않는다 — 시험을 돌리지 않았다")
    LEAKS.clear()


FAILS, COUNT = [], [0]


def ck(name, cond):
    COUNT[0] += 1
    if not cond:
        FAILS.append(name)
    print(("ok   " if cond else "FAIL ") + name)


PAPER = {"KIS_VTS_APP_KEY": "k", "KIS_VTS_APP_SECRET": "s", "KIS_VTS_ACCOUNT_NO": "12345678-01"}
PROF = {"strategy": "plan_trader", "mode": "paper", "markets": ["KR"], "symbol_allowlist": ["005930", "000660"],
        "params": {"capital": 10_000_000}, "risk": {"KR": {"max_order_value": 5_000_000, "max_position_value": 5_000_000,
                                                          "max_daily_value": 20_000_000}},
        "auto": "execute", "run_at": ["09:05-15:15/5"]}
FORM = {"symbol": "005930", "entryLow": "70000", "entryHigh": "71000", "stop": "68000", "target": "78000", "riskPct": "1",
        "validDays": "14", "invalidation": "20일선 이탈", "thesis": "t", "tag": "눌림"}


def phone_switch_tests():
    """폰에서 켜고 끄기(2026-12-26): 계획 화면의 단추·재확인 뒤 돌아가기·사설망 주소."""
    import http.server
    import threading
    import time
    import urllib.request
    from urllib.parse import urlencode
    from autotrader.config import kill_file
    now, t = datetime.now(KST), [time.time()]
    with tempfile.TemporaryDirectory() as td:
        main_p, pd, sd = Path(td) / "main.json", Path(td) / "profiles", Path(td) / "st"
        pd.mkdir(); sd.mkdir()
        main_p.write_text(json.dumps({**PROF, "strategy": "target_weights", "params": {}, "state_dir": str(sd)}), encoding="utf-8")
        (pd / "pl.json").write_text(json.dumps(PROF), encoding="utf-8")
        cfg = json.loads(main_p.read_text(encoding="utf-8"))
        store, secret = A.AuthStore(sd / "web_auth.json"), A.new_totp_secret()
        store.save({"password": A.hash_password("x" * 12), "totpSecret": secret, "sessGen": 0})
        app = web.WebApp(normalize_config(cfg), sd, store, A.Sessions(clock=lambda: t[0]), A.Lockout(), clock=lambda: t[0], secure_cookie=False,
                         require_reauth=True, profiles=web._profile_loader(normalize_config(cfg), main_p))
        tok = app.sessions.create()
        h, csrf = {"Cookie": f"at_sess={tok}"}, app.sessions.get(tok)["csrf"]
        get = lambda: app.handle("GET", "/plans?p=pl", h, b"", "1.1.1.1")[2].decode()                               # noqa: E731
        post = lambda path, **f: app.handle("POST", path, h, urlencode({"csrf": csrf, "p": "pl", **f}).encode(), "1.1.1.1")   # noqa: E731
        auto = lambda: load_profile(main_p, "pl")["auto"]                                                        # noqa: E731
        beat = lambda at: (sd / "run_due.json").write_text(json.dumps({"at": at.isoformat(), "execute": True}), encoding="utf-8")   # noqa: E731
        beat(now)
        ck("스위치: 재확인 전에는 못 끈다", b"reauth" in post("/plans", op="auto-off")[2] and auto() == "execute")
        ck("재확인 화면이 보던 계획 화면을 기억한다", 'name="next" value="/plans?p=pl"' in get())
        r = post("/reauth", code=A.totp_now(secret, t[0]), next="/plans?p=pl")
        ck("재확인 뒤 계획 화면으로 돌아간다", r[0] == 303 and r[1]["Location"] == "/plans?p=pl")
        for bad in ("https://evil.test/", "//evil.test", "/plans?p=pl\r\nX: 1", "/plans?p=../x"):
            t[0] += 60
            ck(f"재확인 뒤 다른 곳으로 안 보낸다 {bad[:12]!r}", post("/reauth", code=A.totp_now(secret, t[0]), next=bad)[1]["Location"] == "/details")
        ck("스위치: 켜져 있으면 끄기 단추만", 'value="auto-off"' in get() and 'value="auto-on"' not in get())
        ck("스위치: 끄면 꺼지고 안내가 뜬다", "껐습니다" in unquote(post("/plans", op="auto-off")[1]["Location"]) and auto() == "off"
           and due_slots(load_profile(main_p, "pl"), now.replace(hour=10, minute=0), []) == [])
        ck("스위치: 꺼져 있으면 켜기 단추만", 'value="auto-on"' in get() and 'value="auto-off"' not in get())
        ck("스위치: 다시 켜진다", post("/plans", op="auto-on")[0] == 303 and auto() == "execute")
        ck("스위치: 위조 요청(CSRF)은 거부", post("/plans", op="auto-off", csrf="x")[0] == 403 and auto() == "execute")
        psd = Path(load_profile(main_p, "pl")["state_dir"])
        save_plans(psd, [{"id": "a", "symbol": "005930", "entryLow": 1, "entryHigh": 2, "stop": 0.5, "target": 4, "qty": 1, "validUntil": "2099-01-01"}])
        (psd / "strategy_plan_trader.json").write_text(json.dumps({"plans": {"a": {"status": "held"}}}), encoding="utf-8")
        ck("스위치: 보유 중이면 손절도 멈춘다고 알린다", "보유 중 1건의 손절" in get())
        kill_file(load_profile(main_p, "pl")).write_text("x", encoding="utf-8")
        ck("스위치: 긴급 정지면 켜기·끄기 대신 상세로", "상세에서 해제" in get() and 'value="auto-o' not in get())
        kill_file(load_profile(main_p, "pl")).unlink()
        post("/plans", op="auto-off")
        (sd / "run_due.json").unlink()
        ck("스위치: 점검이 안 도는 기기(PC)는 켜기 단추가 없고 요청도 거부", "이 기기는 주문 안 함" in get() and 'value="auto-on"' not in get()
           and post("/plans", op="auto-on")[0] == 404 and auto() == "off")

    class Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()

        def log_message(self, *a):
            pass
    with socket.socket() as x:
        x.bind(("127.0.0.1", 0)); port = x.getsockname()[1]
    OURS.add(port)                                          # 서버를 열기 전·닫은 뒤에도 이 포트로 확인한다
    addr = [""]
    with contextlib.redirect_stdout(io.StringIO()):
        threading.Thread(target=web.listen_tailnet, args=(Ok, port, 0.05, lambda: addr[0]), daemon=True).start()

        def up():
            try:
                return urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).status == 200
            except OSError:
                return False
        time.sleep(0.2); a0 = up()
        addr[0] = "127.0.0.1"; time.sleep(0.4); a1 = up()
        addr[0] = ""; time.sleep(1.0); a2 = up()
    ck("사설망: 주소가 생기면 열고 사라지면 닫는다", (a0, a1, a2) == (False, True, False))
    keep = web.socket.socket
    try:
        class S:
            def __init__(self, *a): pass
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def connect(self, a): pass
            def getsockname(self): return ("192.168.0.9", 1)
        web.socket.socket = S
        ck("사설망: 공유기 주소는 열지 않는다", web.tailnet_ip() == "")
    finally:
        web.socket.socket = keep


def ready_tests(now):
    """5단계(2026-12-25): 태블릿에서 켜기 전 점검 — 하나라도 걸리면 auto 를 안 바꾼다."""
    from datetime import timedelta
    from autotrader import plans_ready as R
    from autotrader.strategies import plan_trader as PT
    ex = json.loads((ROOT / "autotrader" / "profiles.example" / "plans.json").read_text(encoding="utf-8"))
    ck("예시 계획 프로필: 모의·주문 꺼짐·40/15/60·절반 매도", ex["mode"] == "paper" and ex["auto"] == "dry" and validate_config(ex) == []
       and ex["params"]["gates"] == {"max_exposure_pct": 40, "max_drawdown_pct": 15, "max_vol_pct": 60} and ex["params"]["exit_rule"] == "half_trend")
    keep, vol = PT.ROOT, R.gates.kospi_vol
    with tempfile.TemporaryDirectory() as td:
        try:
            PT.ROOT = Path(td)
            for rel in ("ui/data/macro.json", "docs/data/prices.json"):
                (PT.ROOT / rel).parent.mkdir(parents=True)
                (PT.ROOT / rel).write_text('{"a": 1}', encoding="utf-8")
            R.gates.kospi_vol = lambda m, d: 45.0 if m else None
            main_p, pd = Path(td) / "main.json", Path(td) / "profiles"
            main_p.write_text(json.dumps({**PROF, "state_dir": str(Path(td) / "st")}), encoding="utf-8")
            pd.mkdir()
            put = lambda d, n="plans": (pd / f"{n}.json").write_text(json.dumps(d), encoding="utf-8")            # noqa: E731
            auto = lambda n="plans": json.loads((pd / f"{n}.json").read_text(encoding="utf-8"))["auto"]           # noqa: E731
            put(ex)
            sf = Path(load_profile(main_p, "plans")["state_dir"]) / "snapshot.json"
            sf.parent.mkdir(parents=True, exist_ok=True)
            snap = lambda at, kr: sf.write_text(json.dumps({"at": at.isoformat(), "markets": {"KR": kr}}), encoding="utf-8")   # noqa: E731
            ck("켜기 점검: 계좌 조회 기록이 없으면 막음", any("기록이 없다" in x for x in R.problems(main_p, now)))
            snap(now, {"error": "KisError: 41100000 모의투자 신청내역을 확인하세요."})
            ck("켜기 점검: 모의 계좌 오류면 막음", len(R.problems(main_p, now)) == 1 and "41100000" in R.problems(main_p, now)[0])
            snap(now - timedelta(minutes=16), {"cash": 1})
            ck("켜기 점검: 묵은 조회면 막음", any("묵었다" in x for x in R.problems(main_p, now)))
            snap(now, {"cash": 1})
            ck("켜기 점검: 다 맞으면 통과", R.problems(main_p, now) == [])
            put({**PROF, "auto": "execute"}, "other")
            ck("켜기 점검: 다른 프로필이 주문 켜짐이면 막음", any("other" in x for x in R.problems(main_p, now)))
            put({**PROF, "auto": "dry"}, "other")
            (sf.parent / "KILL").write_text("x", encoding="utf-8")
            ck("켜기 점검: 긴급 정지면 막고, 풀지 않는다", any("긴급 정지" in x for x in R.problems(main_p, now)) and (sf.parent / "KILL").exists())
            ck("켜기: 막히면 auto 그대로", R.main([str(main_p), "--enable"]) == 1 and auto() == "dry")
            (sf.parent / "KILL").unlink()
            (PT.ROOT / "ui/data/macro.json").unlink()
            ck("켜기 점검: 지수 자료가 없으면 막음", any("코스피" in x for x in R.problems(main_p, now)))
            (PT.ROOT / "ui/data/macro.json").write_text('{"a": 1}', encoding="utf-8")
            snap(datetime.now(KST), {"cash": 1})
            ck("켜기: 통과하면 plans 만 execute", R.main([str(main_p), "--enable"]) == 0 and auto() == "execute" and auto("other") == "dry")
            put({**ex, "mode": "live"})
            ck("켜기 점검: 실계좌 프로필은 막음", R.problems(main_p, now) != [])
        finally:
            PT.ROOT, R.gates.kospi_vol = keep, vol


def gate_tests(p, now):
    """4단계(2026-12-25): 위험 관문 3개 + 절반 매도·추세 이탈. 경계값까지."""
    import math
    from datetime import date
    from autotrader import gates as G, stockcard
    from autotrader.strategies import plan_trader as PT
    d0, d1 = "2026-09-28", "2026-09-29"

    # 절반 매도·추세 이탈 — 계획에 exit 가 적힌 것만
    q = {**p, "exit": "half_trend"}
    yes, no = (lambda *_: True), (lambda *_: False)
    s = {"status": "held", "heldQty": 33, "entryRef": 70500}
    ck("절반: 목표에 닿으면 33주 중 16주만", step(q, s, 33, 78000, d0, None, yes) == ("SELL", 16, "목표 절반"))
    ck("절반: 팔리면 17주 보유로 계속", step(q, s, 17, 78500, d0, None, no) is None and s["status"] == "held" and s["heldQty"] == 17 and s["halfDay"] == d0)
    ck("절반: 목표 위에 있어도 또 팔지 않는다", step(q, s, 17, 79000, d1, None, no) is None)
    ck("실현 손익 누적 16 × 7,500", s["realized"] == 16 * 7500)
    sh = json.loads(json.dumps(s))
    ck("추세 이탈: 나머지 전부", step(q, s, 17, 76000, d1, None, yes) == ("SELL", 17, "절반 매도 뒤 추세 이탈"))
    ck("추세 이탈: 팔리면 종료", step(q, s, 0, 76000, d1, None, yes) is None and s["status"] == "done" and s["realized"] == 16 * 7500 + 17 * 5500)
    ck("절반 뒤에도 손절은 살아 있다", step(q, sh, 17, 68000, d1, None, no) == ("SELL", 17, "절반 매도 뒤 손절"))
    ck("절반 전에는 추세가 꺾여도 안 판다(손절이 맡는다)", step(q, {"status": "held", "heldQty": 33}, 33, 72000, d0, None, yes) is None)
    ck("1주는 나눌 수 없어 목표에서 전부", step(q, {"status": "held", "heldQty": 1}, 1, 78000, d0) == ("SELL", 1, "목표"))
    sp = {"status": "held", "heldQty": 33}
    step(q, sp, 33, 78000, d0)
    ck("절반 주문이 일부만 체결(5주)되면 남은 11주만 더", step(q, sp, 28, 78000, d0) == ("SELL", 11, "목표 절반") and sp["heldQty"] == 28)
    sx = {"status": "held", "heldQty": 33}
    n = sum(1 for _ in range(5) if step(q, sx, 33, 78000, d0))
    ck("절반이 계속 안 팔려도 그날 손절 몫은 남는다", n == MAX_EXIT_TRIES - 1 and step(q, sx, 33, 67000, d0) == ("SELL", 33, "손절"))
    ck("exit 가 없는 옛 계획은 그대로 전부 매도", step(p, {"status": "held", "heldQty": 33}, 33, 78000, d0, None, yes) == ("SELL", 33, "목표"))
    hcfg = normalize_config({**PROF, "state_dir": "x", "params": {"capital": 10_000_000, "exit_rule": "half_trend"}})
    ck("규칙은 저장할 때 계획에 박힌다", build_plan(FORM, hcfg, now, 0)[0]["exit"] == "half_trend" and "exit" not in p)

    # 설정 검사
    V = lambda pr: validate_config({**PROF, "params": {"capital": 1, **pr}})                            # noqa: E731
    ck("관문 설정: 정상 통과", V({"gates": {"max_exposure_pct": 60, "max_drawdown_pct": 6, "max_vol_pct": 40, "drawdown_reset": "2026-10-01"}}) == [])
    ck("관문 설정: 오타·0·문자·참거짓·100 초과·날짜 형식은 오류", all(V({"gates": x}) for x in
       ({"max_exposure": 60}, {"max_vol_pct": 0}, {"max_vol_pct": "40"}, {"max_vol_pct": True}, {"max_exposure_pct": 101}, {"drawdown_reset": "10/1"}, 5))
       and V({"exit_rule": "half"}) != [])

    # 관문 순수 계산
    B = lambda g, ex=0, add=0, dd=0.0, vol=10.0: G.block_reason(g, 10_000_000, ex, add, dd, vol)          # noqa: E731
    ck("노출: 한도와 같으면 통과, 1원 넘으면 막음", B({"max_exposure_pct": 60}, 4_000_000, 2_000_000) is None and "총 노출" in B({"max_exposure_pct": 60}, 4_000_000, 2_000_001))
    ck("낙폭: 닿으면 막음", B({"max_drawdown_pct": 6}, dd=5.99) is None and "낙폭" in B({"max_drawdown_pct": 6}, dd=6.0))
    ck("변동성: 닿으면 막음", B({"max_vol_pct": 40}, vol=39.9) is None and "변동성" in B({"max_vol_pct": 40}, vol=40.0))
    ck("모르면 막는다(셋 다)", all(B(g, ex=None, dd=None, vol=None) for g in ({"max_exposure_pct": 60}, {"max_drawdown_pct": 6}, {"max_vol_pct": 40})))
    ck("적지 않은 관문은 보지 않는다", B({}, None, 0, None, None) is None)
    stt = {}
    ck("낙폭: 최고 손익에서 잰다", G.drawdown(stt, 0, 1e7) == 0 and G.drawdown(stt, 1e6, 1e7) == 0 and abs(G.drawdown(stt, 450_000, 1e7) - 5.0) < 1e-9)
    ck("낙폭: 시세를 모르면 최고점을 안 건드린다", G.drawdown(stt, None, 1e7) is None and stt["peakPnl"] == 1e6)
    ck("낙폭: 처음부터 잃어도 잡힌다", abs(G.drawdown({}, -600_000, 1e7) - 6.0) < 1e-9)
    ck("낙폭: 푸는 날짜를 적으면 그때부터 다시, 한 번만", G.drawdown(stt, 450_000, 1e7, "2026-10-01") == 0 and G.drawdown(stt, 0, 1e7, "2026-10-01") > 0)
    bk = G.book([{**p, "id": "a"}, {**p, "id": "b", "symbol": "000660"}, {**p, "id": "c"}],
                {"a": {"status": "held", "heldQty": 10, "entryRef": 70000}, "b": {"status": "entering", "entryRef": 71000}, "c": {"status": "done", "realized": -5000}},
                {"005930": 72000})
    ck("장부: 보유 평가 + 진입 주문 + 실현 손익", bk == {"exposure": 720_000 + 33 * 71000, "pnl": 20_000 - 5000})
    ck("장부: 보유 시세를 모르면 전부 모름", G.book([p], {p["id"]: {"status": "held", "heldQty": 1}}, {}) == {"exposure": None, "pnl": None})

    def macro(day="2026-09-25", n=21, step_=0.01):
        v = [100.0]
        for i in range(n - 1):
            v.append(v[-1] * math.exp(step_ if i % 2 else -step_))
        return {"series": {"krKospi": {"history": [{"date": "x", "value": x, "asOf": day} for x in v]}}}
    td_ = date(2026, 9, 28)
    ck("변동성 계산: ±1% 를 번갈아 20일 = 연 16.3%", abs(G.kospi_vol(macro(), td_) - 0.01 * math.sqrt(20 / 19 * 252) * 100) < 1e-6)
    ck("변동성: 날이 모자라거나 묵었거나 미래면 모름", G.kospi_vol(macro(n=20), td_) is None and G.kospi_vol(macro("2026-09-22"), td_) is None
       and G.kospi_vol(macro("2026-09-29"), td_) is None and G.kospi_vol(None, td_) is None and G.kospi_vol(macro("2026-09-23"), td_) is not None)

    # 엔진을 거친 흐름(가짜 브로커, 임시 자료)
    strat, keep = load_strategy("plan_trader"), PT.ROOT
    with tempfile.TemporaryDirectory() as td:
        PT.ROOT = Path(td)
        (PT.ROOT / "ui" / "data").mkdir(parents=True); (PT.ROOT / "docs" / "data").mkdir(parents=True)
        mf, pf = PT.ROOT / "ui" / "data" / "macro.json", PT.ROOT / "docs" / "data" / "prices.json"
        mf.write_text(json.dumps(macro()), encoding="utf-8")

        def run(name, gates_, plans_, state=None, quotes=None, held=(), mins=0, **over):
            sd = Path(td) / name
            c = normalize_config({**PROF, "state_dir": str(sd), "params": {"capital": 10_000_000, **({"gates": gates_} if gates_ else {})}, **over})
            save_plans(sd, plans_)
            if state is not None:
                (sd / "strategy_plan_trader.json").write_text(json.dumps(state), encoding="utf-8")
            fb = FakeBroker(positions={"KR": [Position(a, "KR", n_, 1.0, 1.0) for a, n_ in held]}, cash={"KR": 5e7}, quotes=quotes or {"005930": 70500, "000660": 70500})
            rep = run_once(c, fb, strat, execute=True, env=PAPER, now=now.replace(minute=mins))
            return fb, rep, json.loads((sd / "strategy_plan_trader.json").read_text(encoding="utf-8"))
        try:
            two = [{**p, "id": "a"}, {**p, "id": "b", "symbol": "000660"}]                              # 하나에 33 × 70,500 = 자본의 23.3%
            fb, rep, js = run("exp", {"max_exposure_pct": 40}, two)
            ck("같은 점검에서 앞선 매수도 노출로 센다(둘째만 막음)", [x["symbol"] for x in fb.placed] == ["005930"] and js["plans"]["b"]["status"] == "wait"
               and "총 노출 47%" in js["plans"]["b"]["blocked"]["why"] and len(rep["notes"]) == 1)
            fb, rep, js = run("exp", {"max_exposure_pct": 40}, two, held=[("005930", 33)], mins=5)
            ck("막힌 계획은 같은 날 다시 알리지 않는다", fb.placed == [] and "notes" not in rep)
            fb, rep, js = run("exp", {"max_exposure_pct": 50}, two, held=[("005930", 33)], mins=10)
            ck("풀리면 같은 날 바로 산다", [x["symbol"] for x in fb.placed] == ["000660"] and "blocked" not in js["plans"]["b"])
            fb, _, js = run("vol", {"max_vol_pct": 16}, two)
            ck("변동성 한도 이상이면 둘 다 막음", fb.placed == [] and abs(js["gate"]["vol"] - 16.3) < 0.1)
            mf.unlink()
            fb, _, _ = run("nov", {"max_vol_pct": 90}, two)
            ck("지수 파일이 없으면 막음", fb.placed == [])
            fb, _, _ = run("off", None, two)
            ck("관문을 안 적으면 지금까지와 같다", len(fb.placed) == 2)
            hs = {"plans": {"a": {"status": "held", "heldQty": 33, "entryRef": 70500}}}
            all3 = {"max_exposure_pct": 1, "max_drawdown_pct": 0.1, "max_vol_pct": 1}
            fb, _, _ = run("sell", all3, two[:1], hs, {"005930": 67000}, [("005930", 33)])
            ck("관문이 셋 다 걸려도 손절은 나간다", [x["side"] for x in fb.placed] == ["SELL"])
            fb, _, js = run("dd", {"max_drawdown_pct": 1}, two, hs, {"005930": 67000 + 1100, "000660": 70500}, [("005930", 33)])
            ck("낙폭은 평가 손실까지 본다: 33 × 2,400 = 0.8% → 통과", len(fb.placed) == 1 and abs(js["gate"]["dd"] - 0.792) < 1e-6)
            fb, _, js = run("dd2", {"max_drawdown_pct": 0.7}, two, hs, {"005930": 68100, "000660": 70500}, [("005930", 33)])
            ck("낙폭 한도를 넘으면 새 매수 막음", fb.placed == [] and js["plans"]["b"]["status"] == "wait")
            fb, _, js = run("unk", {"max_exposure_pct": 90}, two, hs, {"000660": 70500}, [("005930", 33)])
            ck("보유 종목 시세를 모르면 새 매수 막음", fb.placed == [] and js["gate"]["exposurePct"] is None)
            fb, _, js = run("none", {"max_drawdown_pct": 6}, two[:1], hs, {"005930": 75000}, [("005930", 33)])
            ck("살 것이 없어도 최고점은 갱신", js["peakPnl"] == 33 * 4500)

            # 추세 이탈 — 저장소 일봉으로
            hh = {"plans": {"a": {"status": "held", "heldQty": 17, "entryRef": 70500, "halfDay": "2026-09-25", "halfLeft": 0}}}

            def bars(last, day):
                pf.write_text(json.dumps({"byTicker": {"005930": {"c": [75000] * 19 + [last], "d": ["20260901"] * 19 + [day]}}}), encoding="utf-8")
                stockcard._cache.clear()
                return run("tr", None, [{**q, "id": "a"}], hh, {"005930": 74000}, [("005930", 17)])[0].placed
            ck("종가가 20일 평균 아래면 나머지 매도", [(x["side"], x["qty"]) for x in bars(74900, "20260925")] == [("SELL", 17)])
            ck("종가가 평균과 같거나 위면 보유", bars(75000, "20260925") == [])
            ck("절반 판 날보다 앞선 종가로는 판단하지 않는다", bars(70000, "20260924") == [])
            hh["plans"]["a"]["halfDay"] = "2026-09-18"
            ck("묵은 일봉으로는 판단하지 않는다", bars(70000, "20260922") == [])
            stp = web._plan_gates({"params": {"gates": {"max_exposure_pct": 60, "max_vol_pct": 40}}}, {"gate": {"at": "2026-09-28T10:00+09:00", "exposurePct": 61.0, "vol": None}})
            ck("화면: 넘은 것은 빨강, 모르는 것은 '모름', 안 켠 것은 없음", 'class="bad">61.0%' in stp and "모름" in stp and "낙폭" not in stp and web._plan_gates({"params": {}}, {}) == "")
        finally:
            PT.ROOT = keep
            stockcard._cache.clear()
    ex = json.loads((ROOT / "autotrader" / "profiles.example" / "plans.json").read_text(encoding="utf-8"))      # 이 PC 의 실제 프로필은 읽지 않는다
    ck("예시 계획 프로필은 모의이고 설정 오류가 없다", ex["mode"] == "paper" and validate_config(ex) == [])
    gsrc = "".join((ROOT / "autotrader" / f).read_text(encoding="utf-8") for f in ("engine.py", "risk.py"))
    ck("다른 전략이 쓰는 엔진·위험 검사는 이 관문을 모른다", "gates" not in gsrc)


def main():
    now = datetime(2026, 9, 28, 10, 0, tzinfo=KST)
    cfg = normalize_config({**PROF, "state_dir": "x"})

    # ---- 입력 검증·수량
    p, err = build_plan(FORM, cfg, now, 0)
    ck("수량 = 자본×1% ÷ (진입 상단 − 손절) = 100,000 ÷ 3,000 = 33주", p and p["qty"] == 33 and size_qty(1e7, 1, 71000, 68000) == 33)
    ck("만료일 = 오늘 + 14일", p and p["validUntil"] == "2026-10-12")
    ck("자본 없으면 거부", build_plan(FORM, {**cfg, "params": {}}, now, 0)[0] is None)
    ck("허용 종목 밖이면 거부", "허용 종목" in build_plan({**FORM, "symbol": "035720"}, cfg, now, 0)[1])
    ck("손절 ≥ 진입이면 거부", build_plan({**FORM, "stop": "70500"}, cfg, now, 0)[0] is None)
    ck("목표 ≤ 진입이면 거부", build_plan({**FORM, "target": "70500"}, cfg, now, 0)[0] is None)
    ck("위험 비율 5% 초과 거부", build_plan({**FORM, "riskPct": "6"}, cfg, now, 0)[0] is None)
    ck("주문당 한도 초과면 입력 단계에서 거부", "주문당 한도" in build_plan({**FORM, "riskPct": "5"}, cfg, now, 0)[1])
    ck("수량 0 이면 거부", build_plan({**FORM, "riskPct": "0.01", "stop": "10000"}, cfg, now, 0)[0] is None)
    ck("숫자가 아니면 거부", build_plan({**FORM, "stop": "abc"}, cfg, now, 0)[0] is None)
    ck("살아 있는 계획 20개면 거부", build_plan(FORM, cfg, now, 20)[0] is None)
    ck("진입 상단 비우면 하단과 같게", build_plan({**FORM, "entryHigh": ""}, cfg, now, 0)[0]["entryHigh"] == 70000)

    # ---- run_at 범위
    ex = expand_run_at(["09:05-15:15/5"])
    ck("09:05-15:15/5 → 75회", len(ex) == 75 and ex[0] == "09:05" and ex[-1] == "15:15")
    ck("단일 시각과 섞어 쓸 수 있다", expand_run_at(["08:00", "09:00-09:10/5"]) == ["08:00", "09:00", "09:05", "09:10"])
    ck("5분 미만 간격은 설정 오류", validate_config({**PROF, "run_at": ["09:05-15:15/3"]}) != [])
    ck("범위 표기는 설정 통과", validate_config(PROF) == [])
    ck("범위 안 예약이 돈다", due_slots({**cfg, "auto": "execute"}, now, []) and "2026-09-28 10:00" in due_slots({**cfg, "auto": "execute"}, now, []))

    # ---- 상태 전이
    d0, d1 = "2026-09-28", "2026-09-29"
    s = {"status": "wait"}
    ck("구간 밖이면 아무것도 안 함", step(p, s, 0, 72000, d0) is None and s["status"] == "wait")
    ck("구간 안이면 진입 매수", step(p, s, 0, 70500, d0) == ("BUY", 33, "진입") and s["status"] == "entering")
    ck("체결 전에는 기다린다", step(p, s, 0, 70500, d0) is None and s["status"] == "entering")
    ck("당일물 미체결은 다음 날 대기로", step(p, s, 0, 72000, d1) is None and s["status"] == "wait")
    s2 = {"status": "wait"}
    step(p, s2, 0, 70500, d0)
    step(p, s2, 0, 72000, d0)
    ck("진입 시도는 하루 한 번", s2["status"] == "entering")
    s3 = {"status": "wait"}
    step(p, s3, 10, 70500, d0)                                  # 계좌에 다른 전략 몫 10주가 이미 있다
    ck("다른 전략 몫은 안 센다(10주 → 43주 = 33주 체결)", step(p, s3, 43, 70500, d0) is None and s3["heldQty"] == 33)
    ck("손절가 아래면 계획 몫만 매도", step(p, s3, 43, 67900, d0) == ("SELL", 33, "손절") and s3["status"] == "exiting")
    ck("매도 체결되면 종료", step(p, s3, 10, 67000, d0) is None and s3["status"] == "done")
    s4 = {"status": "held", "heldQty": 33}
    ck("목표가 이상이면 매도", step(p, s4, 33, 78100, d0) == ("SELL", 33, "목표"))
    s5 = {"status": "held", "heldQty": 33}
    tries = 0
    for _ in range(MAX_EXIT_TRIES + 2):
        r = step(p, s5, 33, 67000, d0)                          # 매도가 안 맞는 상황(휴장일 등)
        tries += 1 if r else 0
    ck(f"청산 시도는 하루 {MAX_EXIT_TRIES}번까지", tries == MAX_EXIT_TRIES)
    ck("다음 날 다시 청산 시도", step(p, s5, 33, 67000, d1) == ("SELL", 33, "손절"))
    ck("손절·목표 사이면 보유 유지", step(p, {"status": "held", "heldQty": 33}, 33, 72000, d0) is None)
    ck("지금 청산 요청이면 매도", step({**p, "closeReq": True}, {"status": "held", "heldQty": 33}, 33, 72000, d0)[2] == "지금 청산 요청")
    s6 = {"status": "held", "heldQty": 33}
    ck("계좌에서 사라지면 종료(수동 매도)", step(p, s6, 0, 72000, d0) is None and s6["status"] == "done")
    s7 = {"status": "wait"}
    ck("만료일 지나면 만료", step(p, s7, 0, 70500, "2026-10-13") is None and s7["status"] == "expired")
    s8 = {"status": "wait"}
    ck("취소 요청이면 취소", step({**p, "cancel": True}, s8, 0, 70500, d0) is None and s8["status"] == "cancelled")
    s9 = {"status": "exiting", "heldQty": 33, "preExitQty": 33, "sellQty": 33}
    ck("일부만 팔렸으면 남은 수량으로 다시 판단", step(p, s9, 13, 67000, d0) == ("SELL", 13, "손절"))

    phone_switch_tests()
    ready_tests(now)
    gate_tests(p, now)

    # ---- R 배수
    rows = [{"kind": "order", "executed": True, "orderNo": "1", "side": "BUY", "reason": f"plan:{p['id']} 진입"},
            {"kind": "order", "executed": True, "orderNo": "2", "side": "SELL", "reason": f"plan:{p['id']} 손절"},
            {"kind": "order", "executed": True, "orderNo": "3", "side": "BUY", "reason": "다른 전략"}]
    book = {"fills": {"1": {"qty": 33, "price": 70500}, "2": {"qty": 33, "price": 67000}, "3": {"qty": 1, "price": 1}}}
    fb = fills_by_plan(rows, book)
    o = outcome(p, fb[p["id"]])
    ck("R = (67,000 − 70,500) ÷ (70,500 − 68,000) = −1.40", abs(o["R"] + 1.4) < 1e-9 and len(fb) == 1)
    ck("청산 체결을 모르면 R 은 None(0 아님)", outcome(p, {"BUY": fb[p["id"]]["BUY"]})["R"] is None)
    sm = summarize([1.0, -1.0, 2.0, -1.4])
    ck("통계: 기대값·−1R 초과 손실·표본 부족", abs(sm["expectancy"] - 0.15) < 1e-9 and sm["worseThan1R"] == 1 and not sm["enough"])

    # ---- 엔진을 거친 실제 흐름(가짜 브로커)
    strat = load_strategy("plan_trader")
    with tempfile.TemporaryDirectory() as td:
        sdir = Path(td) / "st"
        c = normalize_config({**PROF, "state_dir": str(sdir)})
        save_plans(sdir, [p])
        fb = FakeBroker(cash={"KR": 50_000_000}, quotes={"005930": 70500})
        rep = run_once(c, fb, strat, execute=True, env=PAPER, now=now)
        ck("진입 구간이면 시장가 매수 접수", len(fb.placed) == 1 and fb.placed[0]["side"] == "BUY" and fb.placed[0]["qty"] == 33
           and rep["placed"][0]["orderType"] == "market")
        ck("원장에 계획 id 가 남는다", Ledger(sdir).rows()[-1]["reason"] == f"plan:{p['id']} 진입")
        fb2 = FakeBroker(positions={"KR": [Position("005930", "KR", 33, 70500.0, 67000.0)]}, cash={"KR": 1e7}, quotes={"005930": 67000})
        run_once(c, fb2, strat, execute=True, env=PAPER, now=now.replace(minute=5))
        ck("다음 점검: 보유 확인 → 손절가 아래라 매도", [x["side"] for x in fb2.placed] == ["SELL"] and fb2.placed[0]["qty"] == 33)
        fb3 = FakeBroker(cash={"KR": 1e7}, quotes={"005930": 70500})
        save_plans(sdir, [{**p, "id": "x2"}])
        run_once(c, fb3, strat, execute=True, env=PAPER, now=now.replace(hour=15, minute=20))
        ck("장 마감 무렵(15:15 이후)엔 주문 없음", fb3.placed == [])
        run_once(c, fb3, strat, execute=True, env=PAPER, now=now.replace(hour=9, minute=0))
        ck("개장 직후(09:05 전)엔 주문 없음", fb3.placed == [])
        save_plans(sdir, [{**p, "id": "x3", "symbol": "035720"}])          # 웹을 거치지 않고 파일을 고친 경우
        fb4 = FakeBroker(cash={"KR": 1e7}, quotes={"035720": 70500})
        rep4 = run_once(c, fb4, strat, execute=True, env=PAPER, now=now)
        ck("허용 종목 밖은 엔진이 거부(파일을 고쳐도 주문 안 나감)", fb4.placed == [] and rep4["rejected"])
        lv = normalize_config({**PROF, "mode": "live", "state_dir": str(sdir), "live": {"enabled": True, "tr_ids_reviewed": True}})
        save_plans(sdir, [{**p, "id": "x4"}])
        fb5 = FakeBroker(cash={"KR": 1e7}, quotes={"005930": 70500})
        fb5.mode = "live"                                   # 실제 KIS 브로커의 mode 는 설정 mode 에서 온다(kis.make_broker)
        rep5 = run_once(lv, fb5, strat, execute=True, env={"KIS_LIVE_APP_KEY": "k", "KIS_LIVE_APP_SECRET": "s",
                                                           "KIS_LIVE_ACCOUNT_NO": "1", "AUTOTRADER_ALLOW_LIVE": "I-ACCEPT-REAL-TRADES"}, now=now)
        ck("실계좌 모드면 전략이 거부 — 주문 없음", fb5.placed == [] and rep5["status"] == "strategy-error")

    # ---- 웹
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        main_p = td / "autotrader.local.json"
        base = {"strategy": "target_weights", "mode": "paper", "markets": ["KR"], "symbol_allowlist": ["005930"]}
        main_p.write_text(json.dumps({**base, "state_dir": str(td / "state")}), encoding="utf-8")
        (td / "profiles").mkdir()
        (td / "profiles" / "pl.json").write_text(json.dumps(PROF), encoding="utf-8")
        (td / "profiles" / "tw.json").write_text(json.dumps({**base, "auto": "off"}), encoding="utf-8")
        sdir = td / "state"
        store = A.AuthStore(sdir / "web_auth.json")
        store.save({"password": A.hash_password("pw-long-enough-1"), "totpSecret": A.new_totp_secret()})
        clk = [now.timestamp()]
        mc = normalize_config({**base, "state_dir": str(sdir)})
        app = web.WebApp(mc, sdir, store, A.Sessions(clock=lambda: clk[0]), A.Lockout(clock=lambda: clk[0]),
                         clock=lambda: clk[0], secure_cookie=False, require_reauth=True, profiles=web._profile_loader(mc, main_p))
        tok = app.sessions.create()
        csrf = app.sessions.get(tok)["csrf"]
        h = {"Cookie": f"at_sess={tok}"}
        get = lambda q: app.handle("GET", "/plans" + q, h, b"", "1.1.1.1")                         # noqa: E731
        post = lambda b: app.handle("POST", "/plans", h, b.encode(), "1.1.1.1")                    # noqa: E731
        form = "&".join(f"{k}={v}" for k, v in FORM.items())
        ck("로그인 없이 404", app.handle("GET", "/plans?p=pl", {}, b"", "1.1.1.1")[0] == 404)
        ck("계획 전략이 아닌 프로필은 404", get("?p=tw")[0] == 404)
        ck("재확인 전에는 재인증 화면", "한 번 더 확인" in get("?p=pl")[2].decode())
        post(f"csrf={csrf}&p=pl&op=new&{form}")
        pl = load_profile(main_p, "pl")
        ck("재확인 전 입력은 저장 안 됨", load_plans(Path(pl["state_dir"])) == [])
        app.sessions.mark_reauth(tok)
        page = get("?p=pl")[2].decode()
        ck("재확인 뒤 계획 화면", "새 계획" in page and "10,000,000원" in page)
        ck("CSRF 없으면 403", post(f"p=pl&op=new&{form}")[0] == 403)
        st, hd, _ = post(f"csrf={csrf}&p=pl&op=new&{form}")
        saved = load_plans(Path(pl["state_dir"]))
        ck("입력 → plans.json 에 저장·수량 계산", st == 303 and len(saved) == 1 and saved[0]["qty"] == 33)
        ck("안내 문구는 서버가 낸 것만", "33" in get("?p=pl&m=" + hd["Location"].split("m=")[1])[2].decode()
           and "가짜" not in get("?p=pl&m=%EA%B0%80%EC%A7%9C")[2].decode())
        post(f"csrf={csrf}&p=pl&op=new&{form.replace('005930', '035720')}")
        ck("허용 종목 밖 입력은 저장 안 됨", len(load_plans(Path(pl["state_dir"]))) == 1)
        post(f"csrf={csrf}&p=pl&op=cancel&id={saved[0]['id']}")
        ck("취소 요청은 플래그만(전략이 처리)", load_plans(Path(pl["state_dir"]))[0].get("cancel") is True)
        ck("없는 계획 id 는 404", post(f"csrf={csrf}&p=pl&op=cancel&id=nope")[0] == 404)
        ck("모르는 조작은 404", post(f"csrf={csrf}&p=pl&op=place")[0] == 404)
        log = (sdir / "web_login.log").read_text(encoding="utf-8").splitlines()
        msgs = notify.build_messages(log)
        ck("웹 입력은 텔레그램 조작 알림으로", any("매매 계획 추가" in m for m in msgs) and any("매매 계획 취소" in m for m in msgs))
        home = app.handle("GET", "/", h, b"", "1.1.1.1")[2].decode()
        ck("요약 화면에 계획 링크(계획 프로필만: 맨 위 바로가기 + 카드 버튼)", home.count("/plans?p=") == 2)

    card_tests(now)
    switch_tests(now)
    ck(f"격리: 외부 연결·.env·실제 설정에 닿으려는 시도 0건{sorted(set(LEAKS)) or ''}", not LEAKS)
    print(f"\n{COUNT[0] - len(FAILS)}/{COUNT[0]} 통과")
    if FAILS:
        print("실패:", *FAILS, sep="\n  ")
        sys.exit(1)


def _data_root(td: Path) -> Path:
    """종목 카드용 가짜 저장소 데이터 — 30일, 종가 100→129, 고저 ±2."""
    d = td / "repo"
    (d / "docs" / "data").mkdir(parents=True)
    (d / "ui" / "data").mkdir(parents=True)
    c = [100 + i for i in range(30)]
    days = [f"202609{i + 1:02d}" for i in range(30)]
    w = lambda rel, obj: (d / rel).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")   # noqa: E731
    w("docs/data/prices.json", {"byTicker": {
        "005930": {"name": "삼성전자", "market": "KR", "d": days, "o": c, "h": [x + 2 for x in c], "l": [x - 2 for x in c], "c": c, "v": c},
        "009150": {"name": "삼성전기", "market": "KR", "d": days, "o": c, "h": c, "l": c, "c": c, "v": c},
        "AAPL": {"name": "Apple", "market": "US", "d": days, "o": c, "h": c, "l": c, "c": c, "v": c}}})
    w("docs/data/trade-levels.json", {"byTicker": {"005930": {"atr14": 4.0, "asOf": days[-1]}}})
    w("docs/data/stock-context.json", {"targets": {"byTicker": {"005930": {"status": "ok", "median": 140, "brokers": 5, "lastDate": days[-1]}}}})
    res = [{"ticker": f"{i:06d}", "market": "KR", "breakdown": {"valuation": {"detail": {"pbr": {"raw": 1.0 + i}}}}} for i in range(1, 7)]
    res.append({"ticker": "005930", "market": "KR", "totalScore": 60, "grade": "B", "dataCoverage": {"overall": 0.9},
                "breakdown": {"valuation": {"detail": {"pbr": {"raw": 2.0}}}}})
    w("docs/data/latest.json", {"results": res})
    w("docs/data/sector-strength.json", {"stocks": [{"t": f"{i:06d}", "g": "반도체"} for i in range(1, 7)] + [{"t": "005930", "g": "반도체"}]})
    w("docs/data/eps-ttm.json", {"updatedAt": "2026-09-30T20:30:00+09:00", "pending": 0, "items": {
        "005930": {"flags": ["discontinued_ops"], "asOf": "20260814", "filings": 42,
                   "ttm": {"eps": 20, "epsCont": 10, "ageDays": 30, "late": False, "periods": ["2025Q3", "2025Q4", "2026Q1", "2026Q2"]},
                   "annual": {"fy": 2025, "eps": 6, "epsCont": 6, "f": "20260310"},
                   "yearly": [{"y": 2024, "d": "20241230", "price": 100, "ttmEps": 5, "per": 20, "annEps": 4, "annPer": 25},
                              {"y": 2025, "d": "20251230", "price": 130, "ttmEps": 8, "per": 16.25, "annEps": 6, "annPer": 21.67,
                               "attr": {"lnP": 0.262364, "lnEps": 0.470004, "lnPer": -0.20764}}]},
        "009150": {"flags": [], "asOf": "20260814", "filings": 42,
                   "ttm": {"eps": 0.5, "epsCont": 0.5, "ageDays": 30, "late": False, "periods": ["2025Q3", "2025Q4", "2026Q1", "2026Q2"]}, "yearly": []}}})
    w("docs/data/contract-liab.json", {"updatedAt": "2026-10-19T21:20:00+09:00", "withValue": 2, "count": 3, "items": {
        "005930": {"fy": 2025, "cl": 3e10, "clPrev": 1e10, "revPrev": 1e11, "dcl": 0.2, "f": "20260310", "pct": 100.0, "q": 5, "peers": 2},
        "009150": {"reason": "no_cl_row"}}})
    w("ui/data/positions.json", {"strategies": {"pbr_value_v1_combined": {"positions": [{"symbol": "005930", "status": "OPEN"}]}}})
    return d


def card_tests(now):
    from autotrader import stockcard as sc
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root = _data_root(td)
        ck("검색: 코드 정확히", sc.search("005930", root) == [("005930", "삼성전자")])
        ck("검색: 이름 일부 → 여러 개, 해외 제외", [x[0] for x in sc.search("삼성", root)] == ["005930", "009150"]
           and sc.search("Apple", root) == [])
        card = sc.build_card("005930", None, root)
        ck("카드: 현재가 = 마지막 종가, 출처 표시", card["price"] == 129 and card["priceSrc"].startswith("종가"))
        ck("카드: 52주 위치 = (129−98)/(131−98)", abs(card["pos52"] - 31 / 33 * 100) < 1e-9)
        lv = card["levels"]
        ck("규칙: 손절 = 진입 상단 − 3×ATR = 117, 목표 = +1.5×12 = 147", lv["entryHigh"] == 129 and lv["stop"] == 117 and lv["target"] == 147)
        ck("카드: 업종 중앙 PBR(자기 포함 7종목 2,2,3,4,5,6,7 → 4) 기준 가격 = 129×4/2", card["sectorMedianPbr"] == 4.0
           and abs(card["sectorFairPrice"] - 258) < 1e-9)
        ck("카드: PBR 순위(자기보다 싼 종목 0 → 0%)·PBR 슬리브 보유", card["pbrPct"] == 0 and card["pbrSleeve"] is True)
        intra = {"date": "20260928", "atKst": "2026-09-28 10:20:00", "quotes": {"005930": [130, 129]}}
        c2 = sc.build_card("005930", intra, root)
        ck("장중 스냅샷이 있으면 장중가·전일 대비", c2["price"] == 130 and c2["priceSrc"] == "장중 10:20" and abs(c2["chg1d"] - (130 / 129 - 1) * 100) < 1e-9)
        ck("ATR 모르면 손절·목표를 안 만든다", sc.build_card("009150", None, root)["levels"] is None)
        ck("없는 종목은 카드 없음", sc.build_card("000000", None, root) is None)
        e = card["eps"]
        ck("EPS: 기본은 계속영업 TTM EPS 10 · PER = 현재가 129 ÷ 10 = 12.9 · 총 EPS(20)는 따로 → 총 PER 6.45",
           e["status"] == "ok" and e["ttmEps"] == 10 and abs(e["per"] - 12.9) < 1e-9 and e["ttmEpsTotal"] == 20 and abs(e["perTotal"] - 6.45) < 1e-9)
        ck("EPS: 연간 EPS(FY2025 6) 기준 PER 은 비교용으로 따로 = 21.5", e["annual"]["fy"] == 2025 and abs(e["annual"]["per"] - 21.5) < 1e-9)
        yr = e["yearly"]
        ck("연말표: 마지막 줄은 카드의 현재가(129)·현재 TTM(10)으로 만든 '현재' — 전 연말(2025: 130·8) 대비 분해 = 가격 −0.8% = EPS +25% × PER −20.6%",
           yr[-1]["y"] == "now" and yr[-1]["price"] == 129 and abs(yr[-1]["attr"]["lnEps"] - math.log(10 / 8)) < 1e-9
           and abs(yr[-1]["attr"]["lnP"] - math.log(129 / 130)) < 1e-9 and abs(yr[-1]["attr"]["lnP"] - yr[-1]["attr"]["lnEps"] - yr[-1]["attr"]["lnPer"]) < 1e-9)
        ck("연말표: 올해 중간 날짜(9월 등)는 연말이 아니라 뺀다", all(not (str(r["d"]).isdigit() and str(r["d"])[:4] == "2026" and str(r["d"])[4:6] != "12") for r in yr))
        ck("EPS: EPS 가 주가의 1% 미만이면 PER 을 숫자로 안 낸다(0.5/129 < 1%)", sc.build_card("009150", None, root)["eps"].get("per") is None
           and sc.build_card("009150", None, root)["eps"]["perNote"] == "tiny")
        ck("EPS: 파일에 없는 종목은 '수집 중' 상태(0 으로 지어내지 않는다)", sc.eps_block("000001", 100, root)["status"] == "pending")
        ck("EPS: 파일 자체가 없으면 nofile", sc.eps_block("005930", 100, root / "nowhere")["status"] == "nofile")
        lb = card["liab"]
        ck("매출 가시성: 파일 값 그대로(dCL 0.2 · 5분위 · 접수일)", lb["status"] == "ok" and lb["dcl"] == 0.2 and lb["q"] == 5 and lb["f"] == "20260310")
        ck("매출 가시성: 값 없는 종목은 이유만(0 으로 지어내지 않는다)", sc.liab_block("009150", root) == {"status": "none", "reason": "no_cl_row",
           "updatedAt": "2026-10-19T21:20:00+09:00", "withValue": 2, "count": 3})
        ck("매출 가시성: 파일에 없으면 수집 중 · 파일이 없으면 nofile", sc.liab_block("000001", root)["status"] == "pending"
           and sc.liab_block("005930", root / "nowhere")["status"] == "nofile")
        html = web.render_card(card)
        ck("카드 화면: 매출 가시성 절 — +20.0% · 100억 → 300억 · 5분위 · 접수일", "매출 가시성" in html and "+20.0%" in html
           and "100억 → 300억" in html and "5분위 / 5" in html and "2026-03-10" in html)
        ck("카드 화면: 값 없으면 이유 문장", "계약부채·선수금 항목이 없다" in web.render_card(sc.build_card("009150", None, root)))
        ck("계획 저장 때 당시 TTM EPS·PER 도 남긴다", sc.context_for_plan(card)["ttmEps"] == 10 and abs(sc.context_for_plan(card)["ttmPer"] - 12.9) < 1e-9)
        n = sc.checks(card, 128, 129, 128.5, 140)
        ck("점검: 지금 가격이 구간 안이면 경고", any("구간 안" in t for _, t in n))
        ck("점검: 손절 폭이 ATR 1배 미만이면 경고", any(l == "warn" and "평소 흔들림" in t for l, t in n))
        ck("점검: 목표가 52주 고점 위·증권사 목표 위", any("52주" in t for _, t in sc.checks(card, 120, 125, 110, 150))
           and any("증권사" in t for _, t in sc.checks(card, 120, 125, 110, 150)))

        # ---- 웹: 조회·카드·미리보기·저장 때 당시 상태 기록
        main_p = td / "autotrader.local.json"
        base = {"strategy": "target_weights", "mode": "paper", "markets": ["KR"], "symbol_allowlist": ["005930"]}
        main_p.write_text(json.dumps({**base, "state_dir": str(td / "state")}), encoding="utf-8")
        (td / "profiles").mkdir()
        (td / "profiles" / "pl.json").write_text(json.dumps({**PROF, "params": {"capital": 100_000}}), encoding="utf-8")
        sdir = td / "state"
        store = A.AuthStore(sdir / "web_auth.json")
        store.save({"password": A.hash_password("pw-long-enough-1"), "totpSecret": A.new_totp_secret()})
        clk = [now.timestamp()]
        mc = normalize_config({**base, "state_dir": str(sdir)})
        app = web.WebApp(mc, sdir, store, A.Sessions(clock=lambda: clk[0]), A.Lockout(clock=lambda: clk[0]), clock=lambda: clk[0],
                         secure_cookie=False, require_reauth=True, profiles=web._profile_loader(mc, main_p),
                         intraday_fetch=lambda: intra, data_root=root)
        tok = app.sessions.create()
        csrf = app.sessions.get(tok)["csrf"]
        app.sessions.mark_reauth(tok)
        h = {"Cookie": f"at_sess={tok}"}
        from urllib.parse import quote as uq
        page = app.handle("GET", f"/plans?p=pl&q={uq('삼성')}", h, b"", "1.1.1.1")[2].decode()
        ck("웹: 이름 검색 → 목록", "삼성전기" in page and "q=005930" in page)
        page = app.handle("GET", "/plans?p=pl&q=005930", h, b"", "1.1.1.1")[2].decode()
        ck("웹: 한 종목이면 카드 + 장중가 130 기준 규칙값(118·148)이 폼에 채워진다", "규칙 계산값" in page and 'value="118"' in page and 'value="148"' in page
           and "장중 10:20" in page and "투자 자문이 아니라" in page)
        ck("웹: 카드에 'EPS × PER' 절 — 장중가 130 → TTM PER 13.0·계속영업 기준·연간 PER·연말 분해·신호 아님 문구", "EPS × PER" in page and "13.0배" in page
           and "연간 EPS 기준 PER" in page and "EPS +60% × PER -19%" in page and "신호가 아니다" in page and "중단영업" in page)
        ck("웹: 조회어는 이스케이프", "<script>" not in app.handle("GET", "/plans?p=pl&q=%3Cscript%3E", h, b"", "1.1.1.1")[2].decode())
        pl = load_profile(main_p, "pl")
        form = "symbol=005930&entryLow=128&entryHigh=129&stop=117&target=147&riskPct=1&validDays=14"
        page = app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=preview&{form}".encode(), "1.1.1.1")[2].decode()
        ck("미리보기: 저장 안 하고 수량·손절 금액·점검을 보여 준다", load_plans(Path(pl["state_dir"])) == []
           and "수량 83주" in page and "내려와야 산다" in page and 'value="117"' in page)
        page = app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=preview&{form.replace('005930', '035720')}".encode(), "1.1.1.1")[2].decode()
        ck("미리보기: 허용 종목 밖이면 거부 사유", "허용 종목" in page)
        app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=new&{form}".encode(), "1.1.1.1")
        saved = load_plans(Path(pl["state_dir"]))
        ck("저장: 당시 상태(ATR·52주 위치·PBR)를 같이 남긴다", len(saved) == 1 and saved[0]["context"]["atr"] == 4.0
           and saved[0]["context"]["pbrSleeve"] is True and saved[0]["context"]["priceSrc"] == "장중 10:20")
        app.fetch_intraday = lambda: {**intra, "date": "20260925"}
        page = app.handle("GET", "/plans?p=pl&q=005930", h, b"", "1.1.1.1")[2].decode()
        ck("다른 날 장중 스냅샷은 안 쓰고 종가로", "종가 2026-09-30" in page)

        # ---- 파이프라인 후보 → 승인(계획 저장)·거절. 웹은 plans.json·approvals.jsonl 만 쓰고 주문 경로는 그대로다
        from autotrader.plans import load_approvals, origin_for
        sdir_pl = Path(pl["state_dir"])
        ck("후보 파일이 없으면 후보 칸이 없다(기존 화면 그대로)", "오늘 후보" not in page and load_approvals(sdir_pl) == [])
        ck("origin 없는 기존 계획이 그대로 읽힌다", "origin" not in saved[0] and "삼성전자" in page)
        s1, s2 = "cand:20260930:CR-1.0:005930", "cand:20260930:CR-1.0:009150"
        view = {"asOf": "20260930", "today": [
            {"ticker": "005930", "name": "삼성전자", "rank": 1, "finalScore": 91.5, "signalId": s1, "isNew": False, "episodeSignalId": "cand:20260929:CR-1.0:005930"},
            {"ticker": "009150", "name": "삼성전기", "rank": 2, "finalScore": 90.1, "signalId": s2, "isNew": True, "episodeSignalId": s2}],
            "episodes": [{"signalId": "cand:20260929:CR-1.0:005930", "ticker": "005930",
                          "thesis": {"eventId": "thesis:x", "claims": [{"id": "T1", "kind": "growth", "claim": "매출이 <b>늘었다", "quote": "인용문", "evidenceId": "decode:1"}],
                                     "verification": {"claimsTotal": 2, "claimsKept": 1}},
                          "rebuttal": {"eventId": "rebut:x", "flag": "caution", "counters": [{"id": "R1", "targets": "T1", "claim": "반박", "quote": "근거", "evidenceId": "decode:2"}],
                                       "invalidations": [{"id": "I1", "text": "60일선 이탈", "check": {"kind": "close-below-ma", "ma": 60, "days": 5}, "triggeredAt": "2026-09-30", "observed": {}},
                                                         {"id": "I2", "text": "계약 해지", "check": {"kind": "manual"}, "triggeredAt": None, "observed": None}]}}]}
        (root / "docs" / "data" / "pipeline").mkdir()
        (root / "docs" / "data" / "pipeline" / "latest.json").write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
        ck("origin: 이어지는 후보는 사건 첫 날의 주석을 가리킨다", origin_for(view, s1, "005930") == {
            "signalId": s1, "episodeSignalId": "cand:20260929:CR-1.0:005930", "thesisEventId": "thesis:x", "rebuttalEventId": "rebut:x"})
        ck("origin: 종목이 다르거나 오늘 후보가 아니면 없음", origin_for(view, s1, "009150") is None and origin_for(view, "cand:old", "005930") is None)
        page = app.handle("GET", "/plans?p=pl", h, b"", "1.1.1.1")[2].decode()
        ck("후보 목록: 순위·점수·깃발·무효 닿음·허용 종목 아님·새 후보", "오늘 후보" in page and "1. 삼성전자" in page and "91.5" in page
           and "반증 주의" in page and "무효 조건 1" in page and page.count("허용 종목 아님") == 1 and "새 후보" in page)
        ck("후보 목록: 점수·주문에 쓰이지 않는다고 적는다", "점수·순위·주문에 쓰이지 않는다" in page)
        page = app.handle("GET", f"/plans?p=pl&q=005930&sig={uq(s1)}", h, b"", "1.1.1.1")[2].decode()
        ck("후보를 고르면 주석(논리·반증·무효 조건) + 규칙 계산값 폼 + 숨은 signalId", "후보 주석" in page and "인용 대조 통과 1/2" in page
           and "코드가 매일 점검" in page and "닿음 2026-09-30" in page and f'name="signalId" value="{s1}"' in page and 'value="117"' in page)
        ck("주석 글은 이스케이프", "<b>늘었다" not in page and "&lt;b&gt;늘었다" in page)
        ck("오늘 후보가 아닌 sig 는 버린다", 'name="signalId"' not in app.handle("GET", "/plans?p=pl&q=005930&sig=cand:fake", h, b"", "1.1.1.1")[2].decode())
        n0 = len(load_plans(sdir_pl))
        app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=new&signalId={uq(s2)}&{form}".encode(), "1.1.1.1")
        ck("후보와 종목이 다르면 저장 안 함·승인 기록 없음", len(load_plans(sdir_pl)) == n0 and load_approvals(sdir_pl) == [])
        app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=new&signalId={uq(s2)}&{form.replace('005930', '009150')}".encode(), "1.1.1.1")
        ck("허용 종목 밖 후보는 계획이 못 된다(기존 검사)", len(load_plans(sdir_pl)) == n0 and load_approvals(sdir_pl) == [])
        app.clock = lambda: clk[0] + 1                                # 계획 id 가 초 단위다
        app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=new&signalId={uq(s1)}&{form}".encode(), "1.1.1.1")
        got, ap = load_plans(sdir_pl), load_approvals(sdir_pl)
        ck("승인 = 계획 저장 + origin + approvals 한 줄", len(got) == n0 + 1 and got[-1]["origin"]["signalId"] == s1 and got[-1]["origin"]["rebuttalEventId"] == "rebut:x"
           and len(ap) == 1 and ap[0]["decision"] == "approve" and ap[0]["planId"] == got[-1]["id"] and ap[0]["at"].endswith("+09:00"))
        st = app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=reject&signalId={uq(s2)}&reasonCode=rebuttal".encode(), "1.1.1.1")[0]
        ap = load_approvals(sdir_pl)
        ck("거절은 사유 코드와 함께 한 줄(계획은 안 생김)", st == 303 and len(ap) == 2 and ap[1] == {**ap[1], "signalId": s2, "decision": "reject", "reasonCode": "rebuttal"}
           and "planId" not in ap[1] and len(load_plans(sdir_pl)) == n0 + 1)
        ck("모르는 사유·오늘 후보가 아닌 거절은 404", app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=reject&signalId={uq(s2)}&reasonCode=x".encode(), "1.1.1.1")[0] == 404
           and app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&op=reject&signalId=cand:fake&reasonCode=other".encode(), "1.1.1.1")[0] == 404)
        ck("CSRF 없는 거절은 403·기록 없음", app.handle("POST", "/plans", h, f"p=pl&op=reject&signalId={uq(s2)}&reasonCode=other".encode(), "1.1.1.1")[0] == 403
           and len(load_approvals(sdir_pl)) == 2)
        page = app.handle("GET", "/plans?p=pl", h, b"", "1.1.1.1")[2].decode()
        ck("결정한 후보는 목록에 표시", "계획 저장됨" in page and "기각함" in page)

        # ---- 결정 메모·관망(2026-12-25)
        from autotrader import memo as MM
        from autotrader.plans import append_approval, watching
        G = lambda q: app.handle("GET", "/plans?p=pl" + q, h, b"", "1.1.1.1")[2].decode()                   # noqa: E731
        P = lambda b: app.handle("POST", "/plans", h, f"csrf={csrf}&p=pl&{b}".encode(), "1.1.1.1")[0]          # noqa: E731
        rvw = {"reviews": {"cand:20260929:CR-1.0:005930": {"quarter": "2026년 2분기 주당순이익 10원, 1년 전 같은 기간 8원. 25% 증가.",
               "scenarios": [{"id": "P1", "story": "뺀 <i>경로", "watch": "w"}, {"id": "P2", "story": "남은 경로", "watch": "발주"}],
               "findings": [{"id": "P1", "verdict": "contradicts", "basis": "b", "reason": "인용과 다름"}]}}}
        (root / "docs" / "data" / "pipeline" / "review.json").write_text(json.dumps(rvw, ensure_ascii=False), encoding="utf-8")
        page = G(f"&q=005930&sig={uq(s1)}")
        ck("메모: 후보를 고르면 맨 위 한 장 + 버튼 셋", page.index("결정 메모") < page.index("오늘 후보") and "승인 · 모의 계획으로 저장" in page
           and 'value="watch"' in page and 'value="reject"' in page and "결정 메모" not in G(""))
        ck("메모: 검사관이 뺀 실패 가정은 대표로 쓰지 않고 이스케이프", "남은 경로" in page.split("오늘 후보")[0] and "뺀" not in page.split("오늘 후보")[0].split("가장 먼저 의심할 것")[1]
           and "<i>경로" not in page)
        ck("메모: 막힌 이유를 적는다(무효 닿음·반증·검사관)", "확인 필요" in page and "무효 조건에 닿음: 60일선 이탈" in page and "검사관이 뺀 문장 1개" in page)
        ck("메모: 주소의 종목이 후보와 다르면 후보를 따른다", 'name="symbol" value="005930"' in G(f"&q=000660&sig={uq(s1)}"))
        n1, k1 = len(load_plans(sdir_pl)), len(load_approvals(sdir_pl))
        ck("관망: 한 줄 기록, 계획은 안 생기고 메모는 40자", P(f"op=watch&signalId={uq(s2)}&note={uq('<b>실적 확인' + 'ㄱ' * 60)}") == 303
           and len(load_plans(sdir_pl)) == n1 and len(load_approvals(sdir_pl)) == k1 + 1 and load_approvals(sdir_pl)[-1]["decision"] == "watch"
           and len(load_approvals(sdir_pl)[-1]["note"]) == 40)
        page = G("")
        ck("관망 목록·표시, 메모 글 이스케이프", "관망 1" in page and "관망 중" in page and "<b>실적" not in page and "&lt;b&gt;실적" in page)
        ck("관망: 오늘 후보가 아니면 404 · CSRF 없으면 403 · 기록 없음", P("op=watch&signalId=cand:fake") == 404
           and app.handle("POST", "/plans", h, f"p=pl&op=watch&signalId={uq(s1)}".encode(), "1.1.1.1")[0] == 403 and len(load_approvals(sdir_pl)) == k1 + 1)
        vf = root / "docs" / "data" / "pipeline" / "latest.json"
        s9 = "cand:20261001:CR-1.0:009150"
        vf.write_text(json.dumps({**view, "asOf": "20261001", "today": [{**view["today"][1], "signalId": s9}]}, ensure_ascii=False), encoding="utf-8")
        import os as _os
        _os.utime(vf, (2e9, 2e9))                                     # 캐시는 수정 시각으로 갈린다
        ck("다음 날 다시 후보면 관망이 이어진다", "관망 중" in G("") and "부터 관망 중" in G(f"&q=009150&sig={uq(s9)}"))
        vf.write_text(json.dumps({**view, "asOf": "20261001", "today": view["today"][:1]}, ensure_ascii=False), encoding="utf-8")
        _os.utime(vf, (2.1e9, 2.1e9))
        ck("후보에서 빠져도 관망 목록에 남고 끝낼 수 있다", "지금은 후보 아님" in G("") and P(f"op=unwatch&signalId={uq(s2)}") == 303
           and load_approvals(sdir_pl)[-1]["reasonCode"] == "watch-ended" and "관망 1" not in G("") and P(f"op=unwatch&signalId={uq(s2)}") == 404)
        ck("관망 끝냄은 고르는 기각 사유가 아니다", P(f"op=reject&signalId={uq(s1)}&reasonCode=watch-ended") == 404)
        ck("마지막 결정이 이긴다", list(watching([{"signalId": "c:1:A", "decision": "watch"}, {"signalId": "c:2:B", "decision": "watch"},
                                         {"signalId": "c:3:A", "decision": "approve"}])) == ["B"])
        try:
            append_approval(sdir_pl, now, "x", "buy"); bad_dec = False
        except AssertionError:
            bad_dec = True
        ck("모르는 결정은 못 쓴다", bad_dec)

        # 최신 자료 직접 읽기(fresh.py) — 네트워크 없이
        import re as _re
        from autotrader import fresh, stockcard as sc2
        srcs = "".join((ROOT / "autotrader" / f).read_text(encoding="utf-8") for f in ("web.py", "stockcard.py"))
        ck("fresh: 웹이 읽는 저장소 자료를 빠짐없이 받는다", set(_re.findall(r'"((?:docs|ui)/data/[\w/.-]+\.json)"', srcs)) == set(fresh.FILES))
        calls, one = [], fresh.FILES[0]

        def fake(body):
            def get(rel, etag):
                calls.append((rel, etag))
                if rel != one:
                    raise OSError("끊김")
                return body
            return get
        local = sc2._load(one)
        try:
            r1 = fresh.refresh(fake((b'{"asOf": "20991231"}', "e1")))
            ck("fresh: 받은 것이 먼저, 실패한 파일은 이 폴더 것", r1[0] == 1 and len(r1[1]) == len(fresh.FILES) - 1
               and sc2._load(one) == {"asOf": "20991231"} and fresh.FILES[1] not in sc2._remote)
            ck("fresh: 다른 폴더(시험·시연)를 읽을 때는 끼어들지 않는다", sc2._load(one, root) != {"asOf": "20991231"})
            fresh.refresh(fake(None))
            ck("fresh: 안 바뀌면 그대로, 확인표를 보낸다", calls[-len(fresh.FILES)] == (one, "e1") and sc2._load(one)["asOf"] == "20991231")
            for junk in (b"<html>", b"", b"[]", b"{}"):
                fresh.refresh(fake((junk, "e2")))
            ck("fresh: 깨진 응답은 마지막 정상 자료를 덮지 않는다", sc2._load(one)["asOf"] == "20991231" and fresh._etag[one] == "e1")
        finally:
            sc2._remote.clear(); fresh._etag.clear()
        ck("fresh: 비우면 이 폴더 파일로 돌아간다", sc2._load(one) == local)
        fsrc = (ROOT / "autotrader" / "fresh.py").read_text(encoding="utf-8")
        ck("fresh: 키·디스크·주문을 모른다", not any(x in fsrc for x in ("environ", "write_", "open(\"", ".place(", "Authorization", "broker")))

        # 메모 계산: 모르는 것은 세지 않는다 · 한도를 넘으면 위험 절반 · 묵은 자료
        t0 = datetime(2026, 9, 30, 21, 0, tzinfo=KST)
        cfg = normalize_config({**PROF, "state_dir": "x"})
        cd = {"code": "005930", "name": "삼성전자", "price": 71000, "dailyAsOf": "20260930", "ma20": 70000, "ma60": None,
              "levels": {"entryLow": 70000, "entryHigh": 71000, "stop": 68000, "target": 77000}}
        row0, v0 = view["today"][0], {"asOf": "20260930", "today": view["today"], "episodes": []}
        m0 = MM.build(row0, v0, cd, cfg, {"asOfKR": "2026-09-30", "rows": [{"market": "kr", "symbol": "005930", "date": "2026-09-28"}]}, t0)
        ck("메모: 아는 조건만 분모(60일선·분기 모름)", (m0["met"], m0["known"], m0["status"]) == (2, 2, "ready") and m0["orders"])
        ck("메모: 돌파 기록이 묵었으면 '자료 없음'", dict(MM.signals(cd, None, {"asOfKR": "2026-09-20", "rows": []}, t0.date()))["최근 7일 안 추세선 돌파"] is None
           and dict(MM.signals(cd, None, None, t0.date()))["최근 7일 안 추세선 돌파"] is None)
        tight = {**cd, "levels": {"entryLow": 70000, "entryHigh": 71000, "stop": 69800, "target": 74000}}
        m1 = MM.build(row0, v0, tight, cfg, None, t0)
        ck("메모: 1% 로 한도를 넘으면 0.5%", m1["plan"] and m1["plan"]["riskPct"] == 0.5 and m1["form"]["riskPct"] == "0.5")
        ck("메모: 자료가 없으면 계획 불가(승인 버튼 없음)", MM.build(row0, v0, None, cfg, None, t0)["status"] == "blocked"
           and 'value="new"' not in web._plan_memo("", "", row0, MM.build(row0, v0, None, cfg, None, t0), None))
        old = MM.build(row0, v0, cd, cfg, None, datetime(2026, 10, 5, 9, 0, tzinfo=KST))
        ck("메모: 묵은 후보·가격은 확인 필요", old["status"] == "check" and len(old["reasons"]) == 2)
        ck("메모: 주말 하나는 묵은 것이 아니다", MM.build(row0, {**v0, "asOf": "20261002"}, {**cd, "dailyAsOf": "20261002"}, cfg, None, datetime(2026, 10, 5, 8, 0, tzinfo=KST))["status"] == "ready")
        msrc = (ROOT / "autotrader" / "memo.py").read_text(encoding="utf-8")
        ck("메모 모듈은 저장·주문을 모른다", not any(x in msrc for x in (".place(", "broker", "save_plans", "append_approval", "write_text")))
        ck("전략·엔진은 관망 기록을 읽지 않는다", not any("approvals" in f.read_text(encoding="utf-8") for f in
           [ROOT / "autotrader" / "engine.py", *(ROOT / "autotrader").glob("strateg*/*.py"), *(ROOT / "autotrader").glob("strateg*.py")]))
        ck("웹이 쓰는 파일은 plans.json·approvals.jsonl 뿐(상태 폴더)", {f.name for f in sdir_pl.iterdir()} <= {"plans.json", "approvals.jsonl", "web_login.log"})
        src = "".join((ROOT / "autotrader" / f).read_text(encoding="utf-8") for f in ("plans.py",))
        ck("계획 모듈에 주문 호출이 없다", ".place(" not in src and "broker" not in src.replace("브로커", ""))
        sub = (ROOT / "autotrader" / "web.py").read_text(encoding="utf-8")
        ck("웹의 후보·승인 코드에 주문 호출이 없다", ".place(" not in sub[sub.index("def _plan_candidates"):sub.index("def render_plans")]
           and ".place(" not in sub[sub.index("def _plans("):sub.index("def _search(")])


def switch_tests(now):
    """전략 스위치 — 상태 표시(서버 허용 × 프로필 주문)·실전은 버튼 없음·타이머 heartbeat."""
    from datetime import timedelta
    from autotrader.config import web_set_auto
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        main_p = td / "autotrader.local.json"
        base = {"strategy": "target_weights", "mode": "paper", "markets": ["KR"], "symbol_allowlist": ["005930"]}
        main_p.write_text(json.dumps({**base, "state_dir": str(td / "state")}), encoding="utf-8")
        (td / "profiles").mkdir()
        (td / "profiles" / "pl.json").write_text(json.dumps({**PROF, "auto": "off"}), encoding="utf-8")
        (td / "profiles" / "ib.json").write_text(json.dumps({**base, "strategy": "infinite_buying", "markets": ["US"],
                                                             "symbol_allowlist": ["TQQQ"], "auto": "execute"}), encoding="utf-8")
        (td / "profiles" / "lv.json").write_text(json.dumps({**base, "mode": "live", "auto": "dry"}), encoding="utf-8")
        sdir = td / "state"
        profs = [load_profile(main_p, n) for n in ("pl", "ib", "lv")]
        html = web.render_switches(profs, sdir, "c", "", now, True)
        ck("스위치: 타이머 기록 없으면 '모름'", "모름" in html)
        ck("스위치: 전략 이름·상태", "계획 매매" in html and "무한매수" in html and "꺼짐" in html)
        ck("스위치: 서버 허용 없으면 '주문 대기'", "주문 대기" in html)
        ck("스위치: 모의는 버튼(켜기·끄기), 실전은 상세로", html.count('class="pk-act"') == 2 and "상세에서 조작" in html
           and 'value="auto-execute"' in html and 'value="auto-off"' in html)
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "run_due.json").write_text(json.dumps({"at": now.isoformat(), "execute": True}), encoding="utf-8")
        html = web.render_switches(profs, sdir, "c", "", now + timedelta(minutes=3), True)
        ck("스위치: 서버 허용 켜짐 → '주문 켜짐'", 'pill ok">주문 켜짐' in html and "주문 대기" not in html)
        html = web.render_switches(profs, sdir, "c", "", now + timedelta(minutes=30), True)
        ck("스위치: 기록이 30분 묵으면 '타이머 멈춤?' — 켜짐으로 안 읽는다", "타이머 멈춤" in html and 'pill ok">주문 켜짐' not in html)
        ck("스위치: 패스키 없으면 버튼 대신 상세로", 'class="pk-act"' not in web.render_switches(profs, sdir, "c", "", now, False))
        web_set_auto(profs[0], "execute", now)
        ck("웹 켜기 → 다음 로드에서 '주문' 상태", load_profile(main_p, "pl")["auto"] == "execute")
        class A_:
            config, execute = str(main_p), False
        # 회차는 시계에 달렸다 — 언제 돌려도 실행까지 가게 고정하고, 증권사와 텔레그램은 가짜로 받는다
        fakes, sent, out = [], [], io.StringIO()
        keep = cli.make_broker, notify.send_telegram, cli.due_slots

        def fake_broker(cfg, env, execute):
            fakes.append((FakeBroker(cash={"KR": 1e7, "US": 1e4}, quotes={"005930": 70500, "TQQQ": 50}), env, execute))
            return fakes[-1][0]
        cli.make_broker, notify.send_telegram, cli.due_slots = fake_broker, lambda *a, **k: sent.append(a), lambda *a: ["시험"]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                cli.cmd_run_due(A_())
        finally:
            cli.make_broker, notify.send_telegram, cli.due_slots = keep
        ck("run-due: 가짜 증권사·가짜 키로만 돌고 주문은 잠겨 있다", fakes and all(e == FAKE and not x and not b.placed for b, e, x in fakes))
        ck("run-due: 텔레그램은 가짜 방으로만 간다", sent and all(a[:2] == (FAKE["TELEGRAM_BOT_TOKEN"], "FAKE-CHAT") for a in sent))
        ck("run-due: 화면 출력·알림 글에 키·계좌번호가 없다", out.getvalue() and not any(v in out.getvalue() + "".join(a[2] for a in sent) for v in FAKE.values()))
        hb = json.loads((sdir / "run_due.json").read_text(encoding="utf-8"))
        ck("run-due 가 heartbeat 를 남긴다(--execute 여부)", hb["execute"] is False and hb["at"])
        # ---- 새 탭 화면: 로그인 필수, 주문 탭은 재확인 뒤에만
        store = A.AuthStore(sdir / "web_auth.json")
        store.save({"password": A.hash_password("pw-long-enough-1"), "totpSecret": A.new_totp_secret()})
        clk = [now.timestamp()]
        mc = normalize_config({**base, "state_dir": str(sdir)})
        app = web.WebApp(mc, sdir, store, A.Sessions(clock=lambda: clk[0]), A.Lockout(clock=lambda: clk[0]), clock=lambda: clk[0],
                         secure_cookie=False, require_reauth=True, profiles=web._profile_loader(mc, main_p))
        get = lambda path, hh: app.handle("GET", path, hh, b"", "1.1.1.1")                          # noqa: E731
        ck("탭: 로그인 없이는 전부 404", all(get(x, {})[0] == 404 for x in ("/strategies", "/orders", "/log", "/settings")))
        tok = app.sessions.create()
        h = {"Cookie": f"at_sess={tok}"}
        ck("탭: 전략 목록(상태·스위치)", "계획 매매" in get("/strategies", h)[2].decode() and 'class="tabbar"' in get("/strategies", h)[2].decode())
        ck("탭: 기록(실행 목록)", "실행 기록" in get("/log", h)[2].decode())
        ck("탭: 주문은 재확인 전엔 재인증 화면", "한 번 더 확인" in get("/orders", h)[2].decode())
        Ledger(load_profile(main_p, "pl")["state_dir"]).append({"ts": now.isoformat(), "kind": "order", "executed": True, "orderNo": "7",
                                                                 "symbol": "005930", "side": "BUY", "qty": 3, "market": "KR",
                                                                 "reason": "plan:x 진입"})
        app.sessions.mark_reauth(tok)
        page = get("/orders", h)[2].decode()
        ck("탭: 재확인 뒤 주문 기록(매수·접수·사유)", "주문 기록" in page and "매수" in page and "접수" in page and "plan:x 진입" in page)
        home = get("/", h)[2].decode()
        ck("홈: 오늘 숫자·서버 허용·전략 카드·탭 막대", "오늘 실행" in home and "서버 주문 허용" in home and "계획 매매" in home
           and home.count('class="tabbar"') == 1 and 'class="on"' in home)
        ck("탭: 설정에 로그아웃", 'action="/logout"' in get("/settings", h)[2].decode())
        pe = {"updatedAt": "2026-09-25T21:09", "strategies": {"pbr_value_v1_combined": {"positions": [{"status": "OPEN"}, {"status": "CLOSED"}]}}}
        ck("페이퍼 엔진 슬리브는 상태만(버튼 없음)", "pbr_value_v1_combined" in web.render_switches([], sdir, "c", "", now, True, pe)
           and "보유 1종목" in web.render_switches([], sdir, "c", "", now, True, pe))


if __name__ == "__main__":
    check_sealed()
    main()
