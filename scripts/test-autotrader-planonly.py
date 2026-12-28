#!/usr/bin/env python3
"""계획만(PLAN_ONLY) 잠금 회귀 — 가짜 증권사, 네트워크·키 없음.

핀하는 것: 잠그면 계획 계산·조회는 되고 주문 요청(POST)은 0건 — 매수·손절 매도·취소, KIS 국내·해외·업비트·빗썸, 예약·직접 실행 ·
같은 조건에서 잠금만 풀면 주문이 나간다(시험이 헛돌지 않는다는 증거) · 폰·웹·설정 수정으로 안 풀린다 · 도중에 잠겨도 불명 주문을 안 남긴다 ·
상태값과 화면: 조건만 맞은 것은
대기·보유 그대로 두고 '…조건 충족(주문 안 함)', 실제 주문·부분 체결은 전과 같다 · 설치 스크립트: 먼저 잠그고, 자동 시작·반복 실행에서 --execute 를 빼고, 잠긴 채 옵션 없이 돌리면 주문을 안 켠다.

    python scripts/test-autotrader-planonly.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
LEAKS = []


def _seal(event, args):
    if (event == "socket.connect" and isinstance(args[1], tuple)) or event == "socket.getaddrinfo" or (
            event == "open" and isinstance(args[0], (str, os.PathLike)) and Path(os.fspath(args[0])).name == ".env"):
        LEAKS.append(event)
        raise PermissionError("시험 격리: 바깥 연결·.env 를 막았다")


sys.addaudithook(_seal)
from autotrader import bithumb, cli, config, engine, kis, phone, upbit, web   # noqa: E402
from autotrader.config import load_profile, state_dir, web_set_auto           # noqa: E402
from autotrader.models import Intent, OpenOrder                               # noqa: E402
from autotrader.plans import load_plans, save_plans                           # noqa: E402

bad = 0
KST = engine.KST


def ck(name, ok):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + name)


class Clock(datetime):
    at = datetime(2027, 1, 4, 10, 0, tzinfo=KST)                              # 월요일 장중

    @classmethod
    def now(cls, tz=None):
        return cls.at


cli.datetime = engine.datetime = kis.datetime = web.datetime = Clock
ENV = {"KIS_VTS_APP_KEY": "FAKE-KEY", "KIS_VTS_APP_SECRET": "FAKE-SECRET", "KIS_VTS_ACCOUNT_NO": "00000000-99"}
cli.load_env = lambda: dict(ENV)
CALLS, MKT = [], {"px": 100, "qty": 0}


class Resp:
    status_code, headers = 200, {}

    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def fake_http(self, method, url, **kw):
    """증권사 서버 자리. post() 보다 아래라서 잠금을 지나간 요청은 전부 여기 남는다."""
    if "tokenP" in url:
        return Resp({"access_token": "T", "access_token_token_expired": "2099-01-01 00:00:00"})
    CALLS.append((method, url.rsplit("/", 1)[-1]))
    out = {"stck_prpr": str(MKT["px"]), "last": "70"} if "price" in url else {"ODNO": str(len(CALLS)), "ORD_TMD": "100000"}
    held = [{"pdno": "005930", "hldg_qty": str(MKT["qty"]), "pchs_avg_pric": "100"}] if "balance" in url else []
    return Resp({"rt_cd": "0", "output": [] if "ccnl" in url or "nccs" in url else out, "output1": held,
                 "output2": [{"dnca_tot_amt": "9000000", "prvs_rcdl_excc_amt": "9000000"}]})


kis.KisClient._request = fake_http
posts = lambda: [c for c in CALLS if c[0] != "GET"]                           # noqa: E731

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    config.PLAN_ONLY = lock = td / "PLAN_ONLY"
    main_p, pd = td / "main.json", td / "profiles"
    pd.mkdir()
    ex = json.loads((ROOT / "autotrader/profiles.example/plans.json").read_text(encoding="utf-8"))
    ex["params"].pop("gates")                                                 # 지수 자료 없이 돌린다
    main_p.write_text(json.dumps({**ex, "strategy": "target_weights", "params": {}, "state_dir": str(td / "st")}), encoding="utf-8")
    put = lambda auto: (pd / "plans.json").write_text(json.dumps({**ex, "auto": auto}), encoding="utf-8")   # noqa: E731
    prof = lambda: load_profile(main_p, "plans")                              # noqa: E731
    put("execute")
    sd = state_dir(prof())
    PLAN = {"id": "p1", "symbol": "005930", "entryLow": 90, "entryHigh": 110, "stop": 80, "target": 200, "qty": 3, "validUntil": "2099-01-01"}

    def reset(px=100, qty=0, st=None):
        shutil.rmtree(sd, ignore_errors=True)
        sd.mkdir(parents=True)
        save_plans(sd, [PLAN])
        if st:
            (sd / "strategy_plan_trader.json").write_text(json.dumps({"plans": {"p1": st}}), encoding="utf-8")
        MKT.update(px=px, qty=qty)
        CALLS.clear()

    def go(*a):
        """실제 명령 그대로 — 예약 실행(run-due --execute)이나 직접 실행."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(["--config", str(main_p), *a])
        runs = sorted((sd / "runs").glob("*.json"))
        return code, json.loads(runs[-1].read_text(encoding="utf-8")) if runs else {}, out.getvalue()

    HELD = {"status": "held", "heldQty": 3, "entryRef": 100, "entryDay": "2027-01-04"}
    for ko, side, args in (("진입 매수", "BUY", {}), ("손절 매도", "SELL", {"px": 70, "qty": 3, "st": dict(HELD)})):
        lock.unlink(missing_ok=True)
        reset(**args)
        _, r, _ = go("run-due", "--execute")
        ck(f"{ko}: 잠금이 없으면 주문이 나간다(시험이 헛돌지 않는다)", posts() == [("POST", "order-cash")] and [x["side"] for x in r["placed"]] == [side])
        lock.write_text("x", encoding="utf-8")
        reset(**args)
        code, r, _ = go("run-due", "--execute")
        ck(f"{ko}: 잠그면 계획은 나오고 주문 요청은 0건", code == 0 and r["status"] == "ok" and not r["execute"] and [x["side"] for x in r["planned"]] == [side]
           and not r["placed"] and posts() == [] and len(CALLS) > 2 and engine.Ledger(sd).rows() == [])
        for i in range(1, 80):                                                # 하루 종일 + 다음 날
            Clock.at += timedelta(minutes=5 if i != 60 else 60 * 19)
            go("run-due", "--execute")
        ck(f"{ko}: 5분마다 79번 더 돌아도 0건", posts() == [] and len(list((sd / "runs").glob("*.json"))) > 60)
        Clock.at = datetime(2027, 1, 4, 10, 0, tzinfo=KST)
    ck("서버 주문 허용 표시도 꺼짐", json.loads((td / "st" / "run_due.json").read_text(encoding="utf-8"))["execute"] is False)
    reset()
    code, r, out = go("--profile", "plans", "run", "--execute")
    ck("직접 실행(run --execute)은 거부하고 이유를 말한다", code == 2 and "계획만" in out and CALLS == [])
    code, r, _ = go("--profile", "plans", "run")
    ck("주문 없는 직접 실행은 된다", code == 0 and r["planned"] and posts() == [])
    go("--profile", "plans", "snapshot")
    ck("잔고 조회(snapshot)는 된다", (sd / "snapshot.json").exists() and posts() == [])

    # ---- 주문을 보내는 함수 자체 — 브로커가 주문 허용으로 만들어졌어도
    def refused(fn, *a):
        try:
            fn(*a)
        except config.PlanOnly as e:
            return e.rejected is True
        return False

    class Client:                                                             # 업비트·빗썸 클라이언트 자리
        def __init__(self):
            self.sent = []

        def __getattr__(self, name):
            if name in ("place_order", "cancel_order"):
                return lambda *a, **k: (self.sent.append(name), {"uuid": "u", "order_id": "u"})[1]
            raise AttributeError(name)

    kb = kis.make_broker(prof(), ENV, True)
    us = Intent("TQQQ", "SELL", 1, market="US", order_type="limit", limit_price=70.0)
    kr = [Intent("005930", s, 1, market="KR", order_type="market") for s in ("BUY", "SELL")]
    uo = OpenOrder("7", "TQQQ", "US", "BUY", 2, 0, 70.0)
    uc, bc = Client(), Client()
    ub, bb = upbit.UpbitBroker(uc, orders_enabled=True), bithumb.BithumbBroker(bc, orders_enabled=True)
    coin = lambda m: Intent("KRW-BTC", "SELL", 0.1, market=m, order_type="market")      # noqa: E731
    cases = [("KIS 국내 매수", kb.place, kr[0]), ("KIS 국내 매도", kb.place, kr[1]), ("KIS 해외 매도", kb.place, us), ("KIS 해외 취소", kb.cancel, uo),
             ("업비트 주문", ub.place, coin("UPBIT")), ("업비트 취소", ub.cancel, uo), ("빗썸 주문", bb.place, coin("BITHUMB")), ("빗썸 취소", bb.cancel, uo)]
    for ko, fn, x in cases:
        n = len(posts()) + len(uc.sent) + len(bc.sent)
        locked = refused(fn, x, False) and len(posts()) + len(uc.sent) + len(bc.sent) == n
        lock.unlink()
        fn(x, False)
        ck(f"{ko}: 잠그면 거부·전송 0, 풀면 1건", locked and len(posts()) + len(uc.sent) + len(bc.sent) == n + 1)
        lock.write_text("x", encoding="utf-8")

    # ---- 풀리지 않는다
    N = int(Clock.at.timestamp() * 1000)
    reset()
    msg = phone.apply(main_p, [{"n": N, "op": "on", "id": ""}], Clock.at)
    ck("폰 '켜기'는 거부하고 이유를 알린다", "계획만" in msg[0] and prof()["auto"] == "dry" and not (sd / "control.json").exists())
    ck("웹에서 켜기도 거부", "계획만" in (web_set_auto(prof(), "execute", Clock.at) or "") and web_set_auto(prof(), "dry", Clock.at) is None)
    (sd / "control.json").write_text('{"auto": "execute"}', encoding="utf-8")
    go("run-due", "--execute")
    ck("요청 파일·프로필 파일을 execute 로 고쳐도 0건", prof()["auto"] == "dry" and posts() == [] and load_plans(sd))
    web_set_auto(prof(), "off", Clock.at)
    ck("끄기는 된다(점검도 멈춤)", prof()["auto"] == "off")
    keep, config.PLAN_ONLY = config.PLAN_ONLY, td / "main.json" / "PLAN_ONLY"      # 폴더 자리에 파일 — 확인할 수 없는 상태
    real, config.os.lstat = os.lstat, lambda p: (_ for _ in ()).throw(PermissionError())
    ck("잠금을 확인할 수 없으면 잠긴 것으로 본다", config.plan_only())
    config.os.lstat, config.PLAN_ONLY = real, keep

    # ---- 상태값과 화면: 조건만 맞은 것과 실제 주문을 가른다
    T0, D1 = datetime(2027, 1, 4, 10, 0, tzinfo=KST), "2027-01-04"
    BUY_KO, SELL_KO = "진입 조건 충족(주문 안 함)", "청산 조건 충족(주문 안 함)"

    def see(at=T0, px=None, qty=None):
        """그 시각에 예약 실행 한 번(상태는 매번 파일에서 다시 읽는다) → (저장된 상태, 폰·웹 표시, 이번에 새로 계획한 방향)."""
        Clock.at = at
        MKT.update({k: v for k, v in (("px", px), ("qty", qty)) if v is not None})
        _, r, _ = go("run-due", "--execute")
        s = json.loads((sd / "strategy_plan_trader.json").read_text(encoding="utf-8"))["plans"]["p1"]
        return s, shown(at), [x["side"] for x in r["planned"]]

    def shown(at):
        v = phone.status(main_p, at)
        ko = (v["plans"] + v["done"])[0]["ko"]
        html = web.render_plans(prof(), sd, "t").decode("utf-8")
        words = {k for k in (BUY_KO, SELL_KO, "진입 주문", "청산 주문") if k in html}
        return ko if words <= {ko} and (ko in html) else f"폰 {ko} / 웹 {words}"

    lock.write_text("x", encoding="utf-8")
    min5 = lambda n: T0 + timedelta(minutes=5 * n)                            # noqa: E731
    next_day = T0 + timedelta(days=1)
    reset()
    s, ko, side = see()
    ck("진입 조건: 상태는 대기, 주문 흔적 없음, 화면은 '주문 안 함'", s["status"] == "wait" and not {"entryDay", "preQty", "entryRef"} & set(s) and ko == BUY_KO
       and side == ["BUY"] and s["met"] == {"side": "BUY", "day": D1, "at": "10:00", "why": "진입", "px": 100.0})
    s, ko, side = see(min5(1), px=150)
    ck("진입 조건: 같은 날에는 한 번만 세고 표시는 남는다(재시작 뒤에도)", side == [] and ko == BUY_KO and s["met"]["at"] == "10:00")
    s, ko, side = see(next_day)
    ck("다음 날 조건이 안 맞으면 '대기'", ko == "대기" and s["status"] == "wait")
    see(next_day + timedelta(minutes=5), px=100)
    save_plans(sd, [{**PLAN, "cancel": True}])
    ck("조건이 맞은 당일에도 계획을 취소할 수 있다", see(next_day + timedelta(minutes=10))[1] == "취소")

    reset(px=70, qty=3, st=dict(HELD))
    s, ko, side = see()
    ck("손절 조건: 상태는 보유 그대로, 청산 시도로 세지 않는다", s["status"] == "held" and s["heldQty"] == 3 and not {"exitTries", "exitDay", "preExitQty", "sellQty", "realized"} & set(s)
       and ko == SELL_KO and side == ["SELL"] and s["met"]["why"] == "손절")
    for i in range(1, 6):
        s, ko, side = see(min5(i))
    ck("손절 조건: 여러 번 점검해도 그대로", s["status"] == "held" and s["heldQty"] == 3 and ko == SELL_KO and side == [])
    reset(px=250, qty=3, st=dict(HELD))
    save_plans(sd, [{**PLAN, "exit": "half_trend"}])
    s, ko, _ = see()
    ck("목표 절반: 판 것으로 적지 않는다", s["met"]["why"] == "목표 절반" and ko == SELL_KO and not {"half", "halfDay"} & set(s) and s["heldQty"] == 3)
    s, ko, side = see(min5(1), px=70)
    ck("같은 날 다른 청산 조건이 맞으면 새로 적는다", s["met"]["why"] == "손절" and s["met"]["at"] == "10:05" and side == ["SELL"])

    # 잠그기 전에 실제로 낸 주문
    ENT = {"status": "entering", "entryDay": D1, "preQty": 0, "entryRef": 100}
    reset(st=dict(ENT))
    s, ko, _ = see()
    ck("실제 진입 주문(미체결)은 '진입 주문' 그대로", ko == "진입 주문" and s == ENT)
    s, ko, _ = see(min5(1), qty=1)
    ck("실제 진입의 부분 체결은 '보유' 1주", ko == "보유" and s["status"] == "held" and s["heldQty"] == 1)
    EXIT = {**HELD, "status": "exiting", "exitTries": {D1: 1}, "exitDay": D1, "exitReason": "손절", "exitRef": 70, "preExitQty": 3, "sellQty": 3}
    reset(px=70, qty=3, st=dict(EXIT))
    s, ko, side = see()
    ck("실제 청산 주문(미체결)은 '청산 주문' 그대로", ko == "청산 주문" and s == EXIT and side == [])
    s, ko, _ = see(min5(1), qty=1)
    ck("실제 청산의 부분 체결도 그날은 '청산 주문' 그대로", ko == "청산 주문" and s == EXIT)
    for i in range(3):
        s, ko, _ = see(next_day + timedelta(minutes=5 * i))
    ck("다음 날: 팔린 2주만 한 번 반영하고, 남은 1주는 '주문 안 함'", s["status"] == "held" and s["heldQty"] == 1 and s["realized"] == -60 and ko == SELL_KO)
    reset(px=70, qty=0, st=dict(EXIT))
    s, ko, _ = see()
    ck("실제 청산이 다 체결되면 '종료'", ko == "종료" and s["realized"] == -90)

    # 노출 한도: 오늘 조건이 맞은 계획도 산 것으로 치고 재지만, 화면의 노출은 실제 값
    body = {**ex, "auto": "execute", "params": {**ex["params"], "capital": 1000, "gates": {"max_exposure_pct": 40}}}
    (pd / "plans.json").write_text(json.dumps(body), encoding="utf-8")
    reset(px=100, qty=0)
    see()
    save_plans(sd, [PLAN, {**PLAN, "id": "p2", "symbol": "000660"}])
    see(min5(1))
    v = json.loads((sd / "strategy_plan_trader.json").read_text(encoding="utf-8"))
    ck("계획만에서도 총 노출 한도를 지킨 계획만 나온다", v["plans"]["p2"].get("blocked") and "met" not in v["plans"]["p2"]
       and "blocked" not in v["plans"]["p1"] and v["gate"]["exposurePct"] == 0)
    put("execute")

    # 잠금이 없으면 전과 같다
    reset()
    see()
    lock.unlink()
    ck("잠금이 없으면 화면은 전과 같은 말만 쓴다", shown(T0) == "대기")
    s, ko, _ = see(min5(1))
    ck("푼 뒤 주문이 나가면 '진입 주문'", ko == "진입 주문" and s["status"] == "entering" and len(posts()) == 1)
    s, ko, _ = see(min5(2), px=70, qty=3)
    ck("잠금이 없으면 청산도 전과 같다", ko == "청산 주문" and s["status"] == "exiting" and s["exitTries"] == {D1: 1} and len(posts()) == 2)
    Clock.at = T0

    # ---- 주문을 보내기 직전에 잠긴 경우
    reset()
    place = kis.KisBroker.place
    kis.KisBroker.place = lambda self, it, dry_run=True: (lock.write_text("x", encoding="utf-8"), place(self, it, dry_run))[1]
    _, r, _ = go("run-due", "--execute")
    kis.KisBroker.place = place
    rows = engine.Ledger(sd).rows()
    ck("도중에 잠기면 보내지 않고, 결과 모르는 주문으로도 남기지 않는다", posts() == [] and [x["kind"] for x in rows] == ["intent", "error"] and not engine.unresolved(rows))


# ---- 설치 스크립트(가짜 태블릿 폴더 · 바깥 명령은 전부 가짜)
def bash():
    if os.name != "nt":
        return shutil.which("bash")
    git = Path(shutil.which("git") or "")                                     # System32 의 bash 는 WSL 이라 쓰지 않는다
    return next((str(b) for d in git.parents for b in (d / "bin" / "bash.exe",) if b.exists()), None)


with tempfile.TemporaryDirectory() as td:
    home, bn = Path(td) / "home", Path(td) / "bin"
    st, log, boot = home / "stock", Path(td) / "log.txt", home / ".termux/boot/start-loop.sh"
    shutil.copytree(ROOT / "autotrader", st / "autotrader", ignore=shutil.ignore_patterns("state", "profiles", "__pycache__", "*.local.json"))
    shutil.copy(st / "autotrader/config.example.json", st / "autotrader/autotrader.local.json")
    boot.parent.mkdir(parents=True)
    bn.mkdir()
    BOOT = "#!/bin/sh\ntermux-wake-lock\nbash ~/stock/autotrader/termux/run-loop.sh --execute &\n"
    boot.write_bytes(BOOT.encode("utf-8"))
    lockf, L = st / "autotrader/state/PLAN_ONLY", log.as_posix()
    note = f'[ -e "{lockf.as_posix()}" ] && K=locked || K=open; echo "$K $(basename "$0") $*" >> "{L}"\n'
    for n, body in {"git": "", "curl": "exit 22", "pkill": "", "pgrep": 'echo "1 bash run-loop.sh"', "nohup": "", "sleep": "",
                    "python": f'case "$*" in *plans_ready*) exec "{Path(sys.executable).as_posix()}" "$@";; esac'}.items():
        (bn / n).write_bytes(f"#!/bin/bash\n{note}{body}\n".encode("utf-8"))
        (bn / n).chmod(0o755)

    def setup(*a):
        log.write_text("", encoding="utf-8")
        r = subprocess.run([bash(), "-c", f'export PATH="$(cd "{bn.as_posix()}" && pwd):$PATH" HOME="{home.as_posix()}"; bash "$HOME/stock/autotrader/termux/setup-plans.sh" "$@"', "x", *a],
                           capture_output=True, text=True, encoding="utf-8", timeout=60, env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        return r.returncode, r.stdout + r.stderr, log.read_text(encoding="utf-8").splitlines()

    loops = lambda lg: [x for x in lg if " nohup " in x]                      # noqa: E731
    auto = lambda: json.loads((st / "autotrader/profiles/plans.json").read_text(encoding="utf-8"))["auto"]      # noqa: E731
    code, out, lg = setup("--plan-onl")
    ck("설치: 모르는 옵션(오타)이면 아무것도 안 하고 끝난다", code == 2 and lg == [] and not lockf.exists())
    code, out, lg = setup("--plan-only")
    ck("설치 --plan-only: 다른 명령보다 먼저 잠근다", code == 0 and lockf.exists() and lg and all(x.startswith("locked ") for x in lg))
    ck("설치 --plan-only: 반복 실행을 --execute 없이 띄운다", len(loops(lg)) == 1 and "run-loop.sh" in loops(lg)[0] and "--execute" not in loops(lg)[0])
    ck("설치 --plan-only: 재부팅 자동 시작에서도 --execute 를 뺀다", boot.read_text(encoding="utf-8") == BOOT.replace(" --execute", ""))
    ck("설치 --plan-only: 계획 점검은 '주문 없이'로 켜진다", auto() == "dry" and json.loads(
        (st / "autotrader/state/profiles/plans/control.json").read_text(encoding="utf-8"))["auto"] == "dry")
    bak = home / ".termux/start-loop.sh.bak"
    ck("설치: 백업은 자동 시작 폴더 밖에 둔다(그 안의 파일은 재부팅 때 다 돈다)", [x.name for x in boot.parent.iterdir()] == ["start-loop.sh"]
       and bak.read_text(encoding="utf-8") == BOOT)
    bak.unlink()
    boot.with_name("start-loop.sh.bak").write_bytes(BOOT.encode("utf-8"))      # 예전 설치가 남긴 자리
    code, out, lg = setup("--plan-only")
    ck("설치 --plan-only: 다시 돌려도 같다", code == 0 and lockf.exists() and "--execute" not in boot.read_text(encoding="utf-8") + "".join(loops(lg)))
    ck("설치: 자동 시작 폴더에 남은 옛 백업을 밖으로 옮긴다", [x.name for x in boot.parent.iterdir()] == ["start-loop.sh"] and bak.read_text(encoding="utf-8") == BOOT)
    code, out, lg = setup()
    ck("잠긴 채 옵션 없이 돌리면 주문을 안 켜고 반복 실행도 안 건드린다", code == 1 and "계획만 상태" in out and not loops(lg) and auto() == "dry" and lockf.exists())
    lockf.unlink()
    ready = st / "autotrader/plans_ready.py"
    ready.write_text(ready.read_text(encoding="utf-8").replace("    out = []\n", "    return []\n", 1), encoding="utf-8")      # 켜기 전 점검은 통과한 것으로 친다
    code, out, lg = setup()
    ck("기존 방식(옵션 없음)은 그대로: 모의 주문 켜짐으로 띄운다", code == 0 and auto() == "execute" and loops(lg)[0].endswith("run-loop.sh --execute")
       and boot.read_text(encoding="utf-8") == BOOT)

ck("바깥 연결·.env 접근 0", LEAKS == [])
print("실패", bad)
sys.exit(1 if bad else 0)
