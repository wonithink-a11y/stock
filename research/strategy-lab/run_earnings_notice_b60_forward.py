#!/usr/bin/env python3
"""매출·이익 급증 공시 다음 날 매수 60일 forward 확인. 사전등록 findings/earnings-notice-b60-forward-preregistration-2027-01.md (619a47cf, 문서가 코드보다 우선).

    python research/strategy-lab/run_earnings_notice_b60_forward.py             # 해마다 공시·사건 건수만 (수익은 계산하지 않는다)
    python research/strategy-lab/run_earnings_notice_b60_forward.py --judge     # 3년이 다 지난 뒤 1회. 그 전에는 거부
    python research/strategy-lab/run_earnings_notice_b60_forward.py --collect   # 주간 Actions(earnings-notice-forward.yml) 전용
    python research/strategy-lab/run_earnings_notice_b60_forward.py --selftest
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import collect_dart_earnings_notices as N  # noqa: E402

REPORT = HERE / "reports" / "2027-01-earnings-notice-b60-forward" / "notices.jsonl"
STATUS = REPO / "docs" / "data" / "earnings-notice-forward.json"
OUT = HERE / "findings" / "earnings-notice-b60-forward-results.json"
KST = timezone(timedelta(hours=9))
LEAD_IN, FIRST, LAST = 20261101, 20270101, 20291231
HOLD, COST, SEED, ALPHA, YEARS = 60, .00335, 20270102, .05, (2027, 2028, 2029)
MIN_EVENTS, MIN_YEAR, NO_BODY_MAX, CENSORED_MAX = 300, 50, .05, .01
OVERLAP, RETRY = 14, 35          # 지난 목록을 다시 보는 날 수 · 숫자를 못 읽은 본문을 다시 받는 날 수
FROZEN = {"collect_dart_earnings_notices.py": "51cf44e5fa765e7c", "earnings_notice_explore.py": "d10633ce07d569ae", "order_contract_size.py": "5842c2c4816e9ab6",
          "disclosure_score_ab.py": "256a82b1cfc7ed6e", "supply_mcap_flow.py": "4f1f97fdb7cff632"}   # 줄바꿈 LF 기준 sha256 앞 16자


def check_frozen():
    for f, h in FROZEN.items():
        if hashlib.sha256((HERE / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16] != h:
            raise SystemExit(f"{f} 가 등록 때와 다르다 - 중단")


def to_date(i):
    return date(i // 10000, i // 100 % 100, i % 100)


def read():
    return [json.loads(x) for x in open(REPORT, encoding="utf-8")] if REPORT.exists() else []


# ───────── 수집 ─────────
def listing(key, a, b):
    """[a, b] 거래소공시 가운데 손익(P)·전망(G) 원본. 쪽수·건수가 안 맞으면 중단."""
    from insider_owner_parse import call
    from run_insider_solo60_forward import windows
    out, n = {}, 0
    for s, e in windows(str(a), str(b)):
        got, pg, tp, total = {}, 1, 1, 0
        while pg <= tp:
            r = call("list.json", key, bgn_de=s, end_de=e, pblntf_ty="I", page_count=100, page_no=pg)
            j = r.json() if r is not None else {"status": "network"}
            if j.get("status") == "013":
                break
            if j.get("status") != "000":
                raise SystemExit(f"목록 조회 실패 {s}~{e} {pg}쪽: {j.get('status')}")
            tp, total = int(j["total_page"]), int(j["total_count"])
            got.update({x["rcept_no"]: x for x in j["list"]})
            pg += 1
        if len(got) != total or any(not s <= x["rcept_dt"] <= e for x in got.values()):
            raise SystemExit(f"목록이 요청과 다르다 {s}~{e}: {len(got)}/{total}건")
        n += total
        out.update(got)
    if not n:
        raise SystemExit("거래소공시가 0건이다 - 응답을 믿지 않는다")
    return [{"no": x["rcept_no"], "t": t, "filed": int(x["rcept_dt"]), "k": k} for x in out.values()
            if (k := N.kind_of(x["report_nm"])) and re.fullmatch(r"[0-9A-Z]{6}", t := (x.get("stock_code") or "").strip())]


def unread(r):
    from earnings_notice_explore import group
    return r["k"] == "P" and group(r.get("v")) is None


def collect():
    check_frozen()
    key = N.C.cdt.load_env()["DART_API_KEY"]
    old = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
    today = datetime.now(KST).date()
    end = min(int(f"{today - timedelta(days=1):%Y%m%d}"), LAST)
    a = max(LEAD_IN, int(f"{to_date(old['completeThrough']) - timedelta(days=OVERLAP):%Y%m%d}")) if old else LEAD_IN
    rows = {r["no"]: r for r in read()}
    fresh = [r for r in listing(key, a, end) if r["no"] not in rows]
    rows.update({r["no"]: r for r in fresh})
    todo = [r for r in rows.values() if unread(r) and ("body" not in r or (today - to_date(r["filed"])).days <= RETRY)]
    with tempfile.TemporaryDirectory() as tmp:          # 본문은 남기지 않는다. 캐시가 없어야 못 읽은 것을 다음 주에 다시 받는다
        N.C.BODY = Path(tmp)
        calls = [0]
        for r, b in N.C.pmap(lambda r: N.C.fetch(key, r["no"], calls), todo, 2):
            r["body"], r["v"] = bool(b["text"]), N.parse_p(b["text"]) if b["text"] else None
    bad = sum(unread(r) for r in todo)
    if len(todo) >= 50 and bad > .1 * len(todo):        # 탐색 때 못 읽은 비율은 약 1%
        raise SystemExit(f"못 읽은 공시가 너무 많다 {bad}/{len(todo)} - 저장하지 않고 중단")
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sorted(rows.values(), key=lambda r: r["no"])), encoding="utf-8", newline="\n")
    STATUS.write_text(json.dumps({"what": "매출·이익 급증 공시 확인 시험 수집 현황(건수만, 성과 없음)", "updatedAt": datetime.now(KST).isoformat(timespec="seconds"),
                                  "completeThrough": end, "notices": dict(Counter(r["k"] for r in rows.values())), "unread": sum(map(unread, rows.values())),
                                  "events": dict(Counter(str(e["filed"] // 10000) for e in events(rows.values())))},
                                 ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{a}~{end} 새 공시 {len(fresh)} · 본문 {len(todo)} · 못 읽음 {bad}")


# ───────── 사건·판정 ─────────
def events(rows, g="B"):
    """종목·달력연도마다 숫자를 읽은 첫 손익 공시가 무리 g 인 것."""
    from earnings_notice_explore import group
    out, seen = [], set()
    for r in sorted(rows, key=lambda r: (r["filed"], r["no"])):
        k = (r["t"], r["filed"] // 10000)
        if r["k"] != "P" or not FIRST <= r["filed"] <= LAST or unread(r) or k in seen:
            continue
        seen.add(k)
        if group(r["v"]) == g:
            out.append({"t": r["t"], "filed": r["filed"]})
    return out


def mature(days):
    """마지막 접수일 다음 거래일부터 60번째 거래일의 가격이 있는가."""
    return sum(d > LAST for d in days) >= HOLD


def trading_days():
    return sorted(int(d.replace("-", "")) for d in json.loads((REPO / "data/backfill/calendar.json").read_text(encoding="utf-8"))["tradingDays"])


def verdict_of(info, di):
    """사건 초과 수익·진입일 → 판정. 사전등록 4절."""
    import numpy as np
    import pandas as pd
    from scipy import stats
    y, di = np.asarray(info, float), np.asarray(di, int)
    wk = pd.to_datetime(pd.Series(di).astype(str)).dt.to_period("W").astype(str)
    m, G = float(y.mean()), wk.nunique()
    s = pd.Series(y - m).groupby(wk).sum()
    t = m / (float(np.sqrt(G / (G - 1) * (s ** 2).sum())) / len(y))
    p, yr = float(stats.t.sf(t, G - 1)), pd.Series(y).groupby(np.minimum(di // 10000, YEARS[-1])).agg(["mean", "size"])
    full = len(y) >= MIN_EVENTS and all(yr["size"].get(k, 0) >= MIN_YEAR for k in YEARS)
    ok = p <= ALPHA and m - COST > 0 and (yr["mean"] > 0).sum() >= 2
    return {"verdict": "INCONCLUSIVE" if not full else "SUPPORTED" if ok else "REJECT" if m <= 0 else "NOT_SUPPORTED",
            "n": len(y), "weeks": int(G), "info": m, "net": m - COST, "t": float(t), "p": p,
            "byYear": {int(k): [round(float(v["mean"]), 4), int(v["size"])] for k, v in yr.iterrows()}}


def counts():
    st = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
    print(f"수집 {st.get('completeThrough')} 까지 · 공시 {st.get('notices')} · 못 읽음 {st.get('unread')}")
    print("급증 사건(해마다):", dict(Counter(e["filed"] // 10000 for e in events(read()))), "· 판정은 2030-04 무렵 --judge 1회")


def judge():
    check_frozen()
    selftest()
    if not mature(trading_days()):
        counts()
        raise SystemExit("아직 3년이 안 됐다 - 수익은 계산하지 않는다")
    rel = [p.relative_to(REPO).as_posix() for p in (Path(__file__).resolve(), REPORT, STATUS)]
    if subprocess.run(["git", "status", "--porcelain", "--", *rel], cwd=REPO, capture_output=True, text=True).stdout.strip():
        raise SystemExit("코드나 기록이 커밋되지 않았다 - 판정하지 않는다")
    if OUT.exists():
        raise SystemExit("판정 결과가 이미 있다 - 판정은 한 번이다")
    if json.loads(STATUS.read_text(encoding="utf-8"))["completeThrough"] < LAST:
        raise SystemExit("2029-12-31 접수분까지 수집이 끝나지 않았다")
    rows = read()
    P = [r for r in rows if r["k"] == "P" and r["filed"] >= FIRST]
    if sum(not r.get("body") for r in P) > NO_BODY_MAX * len(P):
        raise SystemExit("본문을 못 받은 공시가 5% 를 넘는다 - 다시 받은 뒤 판정한다")
    import pandas as pd
    import disclosure_score_ab as ab
    import order_contract_size as oc
    from decline_revgrowth_explore import semi_set
    from run_insider_solo60_forward import kospi

    class Every:
        def __contains__(self, _):
            return True
    d, arr, delisted = ab.load_panel_a(Every())
    days = sorted(int(x) for x in d.di.unique())
    if not mature(days):
        raise SystemExit(f"가격이 {days[-1]} 까지뿐이다 - A2a 갱신 뒤 다시")
    alld = defaultdict(list)
    for r in rows:
        alld[r["t"]].append(to_date(r["filed"]))

    def cell(g, h):
        e = pd.DataFrame(events(rows, g))
        r, c = oc.matched_info(e, d, arr, delisted, alld, h, seed=SEED)
        return e.join(r, how="inner"), c
    x, c = cell("B", HOLD)
    if c.get("censored", 0) > CENSORED_MAX * (len(x) + c.get("censored", 0)):
        raise SystemExit(f"가격이 끊긴 사건 {c['censored']}건이 폐지 자료에 없다 - A2b 갱신 뒤 판정한다")
    main = verdict_of(x["info"], x.di)
    ks, pos = {int(k): v for k, v in kospi(str(days[max(0, days.index(int(x.di.min())) - 1)]), str(days[-1])).items()}, {v: i for i, v in enumerate(days)}
    vs = x.g - [ks[days[pos[i] + HOLD - 1]] / ks[days[pos[i] - 1]] - 1 for i in x.di]      # 진입 전날 종가 → 청산일 종가
    semi = semi_set()
    rec = {"median": float(x["info"].median()), "win": float((x["info"] > 0).mean()), "gross": float(x.g.mean()), "grossMedian": float(x.g.median()),
           "exSemis": float(x[~x.t.isin(semi)]["info"].mean())}
    for g, h in (("A", 60), ("A", 252), ("B", 252)):
        q, k = cell(g, h)
        rec[f"{g}{h}"] = {"n": len(q), "info": float(q["info"].mean()), "excluded": k}
    res = {"prereg": "619a47cf", **main, "excluded": c, "vsKospiNet": float(vs.mean() - COST), "beatsKospi": bool(vs.mean() - COST > 0), "recordOnly": rec}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "recordOnly"}, ensure_ascii=False, indent=1))


def selftest():
    import numpy as np
    check_frozen()
    N.selftest()
    v = lambda rev, op, op0=10: {"rev": rev, "rev0": 100, "op": op, "op0": op0}  # noqa: E731
    R = lambda no, t, f, v, k="P": {"no": str(no), "t": t, "filed": f, "k": k, "v": v, "body": True}  # noqa: E731
    rows = [R(1, "A", 20261230, v(130, 20)), R(2, "A", 20270210, v(130, 20)), R(3, "A", 20270801, v(130, 20)), R(4, "A", 20280210, v(130, 20)),   # 앞 구간 · 사건 · 같은 해 중복 · 다음 해
            R(5, "B", 20270211, None), R(6, "B", 20270212, v(120, 13)), R(7, "C", 20270213, v(119, 13)), R(8, "D", 20270214, v(90, 5, -3)),
            R(9, "E", 20300102, v(130, 20)), R(10, "F", 20270215, None, "G")]
    assert [(e["t"], e["filed"]) for e in events(rows)] == [("A", 20270210), ("B", 20270212), ("A", 20280210)]
    assert [e["t"] for e in events(rows, "A")] == ["D"] and [unread(r) for r in rows].count(True) == 1
    assert not mature([20291228] + [20300000 + i for i in range(1, 60)]) and mature([20300000 + i for i in range(1, 61)])
    rng = np.random.default_rng(0)
    di = np.array([y * 10000 + 200 + k for y in YEARS for k in range(1, 29) for _ in range(6)])
    z = rng.normal(0, .25, len(di))
    z -= z.mean()
    f = lambda y, i=di: verdict_of(y, i)["verdict"]  # noqa: E731
    assert f(z + .06) == "SUPPORTED" and f(z - .01) == "REJECT" and f(z + .003) == "NOT_SUPPORTED"
    assert f(np.full(len(di), .003) + z * .001) == "NOT_SUPPORTED", "비용을 못 넘으면 통과가 아니다"
    one = np.where(di // 10000 == 2028, .3, -.02) + z * .1
    assert verdict_of(one, di)["info"] > COST and f(one) == "NOT_SUPPORTED", "한 해만 좋으면 통과가 아니다"
    assert f(z[:200] + .1, di[:200]) == "INCONCLUSIVE" and verdict_of(z, np.where(di > 20290227, 20300102, di))["byYear"].keys() == set(YEARS)
    print("selftest ok")


if __name__ == "__main__":
    {"": counts, "--collect": collect, "--judge": judge, "--selftest": selftest}[" ".join(sys.argv[1:])]()
