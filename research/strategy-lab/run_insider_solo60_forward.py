#!/usr/bin/env python3
"""임원 단독 장내매수 60일 forward 확인. 사전등록: findings/insider-solo60-forward-preregistration-2026-12.md (7c01d7a9, 문서가 코드보다 우선).

    python research/strategy-lab/run_insider_solo60_forward.py            # 달마다 사건 건수·성숙 달 수만 (수익은 계산하지 않는다)
    python research/strategy-lab/run_insider_solo60_forward.py --judge    # 18개월이 다 지난 뒤 1회. 그 전에는 거부
    python research/strategy-lab/run_insider_solo60_forward.py --collect  # 주간 Actions(insider-forward.yml) 전용 — 새 보고서만 받아 저장
    python research/strategy-lab/run_insider_solo60_forward.py --selftest

수집은 매번 2026-08-01 부터의 목록을 다시 받아 처리 안 된 것만 연다 — 한 주를 건너뛰어도 다음 실행이 메운다.
보고자 이름·생년월일은 저장하지 않는다(INSIDER_HASH_KEY 를 섞은 해시만). 키가 바뀌면 같은 사람을 못 알아보므로 거부한다.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

REPORT = HERE / "reports" / "2026-12-insider-solo60-forward"
REPORTS, PROCESSED = REPORT / "reports.jsonl", REPORT / "processed.csv"
STATUS = REPO / "docs" / "data" / "insider-forward.json"
OUT = HERE / "findings" / "insider-solo60-forward-results.json"
KST = timezone(timedelta(hours=9))
LEAD_IN, FIRST, LAST = "20260801", "20261001", "20280331"
N_MONTHS, HOLD, NW_LAG, ALPHA, MIN_MONTH_EVENTS, FAIL_MAX = 18, 60, 3, 0.05, 5, 0.05
RETRY_DAYS, BUDGET_MIN, GATE_MIN, DOWN_RUN = 14, 300, 50, 20
FROZEN = {"insider_owner_explore.py": "1b3837efcddf4a17", "insider_owner_parse.py": "c5770014dda98f5a"}   # 줄바꿈 LF 기준 sha256 앞 16자


def check_frozen():
    for f, h in FROZEN.items():
        if hashlib.sha256((HERE / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16] != h:
            raise SystemExit(f"{f} 가 등록 때와 다르다 - 중단")


def read_jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()] if p.exists() else []


def read_processed():
    if not PROCESSED.exists():
        return {}
    with open(PROCESSED, encoding="utf-8", newline="") as f:
        return {r["rcept_no"]: r for r in csv.DictReader(f)}


# ───────── 수집 ─────────
def digest(key, *parts):
    return hmac.new(key.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()[:16]


def slim(x, meta, rows, key):
    """원문 해석 결과 → 저장할 것만. 장내매수·매도 행이 없으면 None. 이름·식별번호는 해시로만."""
    from insider_owner_parse import classify
    keep = [{k: r[k] for k in ("reason", "chg_date", "delta", "price")} for r in rows if classify(r["reason"]) in ("OPEN_BUY", "OPEN_SELL")]
    if not keep:
        return None
    nm = re.sub(r"\s+", "", meta.get("IFR_NM") or "").replace("(주)", "").replace("주식회사", "")      # insider_owner_explore.norm_key 와 같다
    return {"rcept_no": x["rcept_no"], "rcept_dt": x["rcept_dt"], "corp_code": x["corp_code"], "stock_code": x["stock_code"].strip(),
            "report_nm": x["report_nm"], "who": digest(key, x["corp_code"], nm, meta.get("IFR_ID2") or ""),
            "tp": meta.get("IFR_TP"), "stf": meta.get("STF_RYN"), "rows": keep}


def as_reports(slims):
    """저장한 것 → 탐색 코드가 읽는 모양."""
    return [{"rcept_no": r["rcept_no"], "rcept_dt": r["rcept_dt"], "corp_code": r["corp_code"], "stock_code": r["stock_code"], "report_nm": r["report_nm"],
             "meta": {"IFR_NM": r["who"], "IFR_ID2": "", "IFR_TP": r["tp"], "STF_RYN": r["stf"]}, "rows": r["rows"]} for r in slims]


def windows(a, b):
    """[a, b] 를 달 단위로(목록 조회는 3개월까지)."""
    out, d, end = [], datetime.strptime(a, "%Y%m%d").date(), datetime.strptime(b, "%Y%m%d").date()
    while d <= end:
        nxt = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
        out.append((f"{d:%Y%m%d}", f"{min(nxt - timedelta(days=1), end):%Y%m%d}"))
        d = nxt
    return out


def list_reports(K, end):
    import insider_owner_parse as P
    out = {}
    for a, b in windows(LEAD_IN, end):
        got, pg, tp, total = {}, 1, 1, 0
        while pg <= tp:
            r = P.call("list.json", K, bgn_de=a, end_de=b, pblntf_detail_ty="D002", page_count=100, page_no=pg)
            j = r.json() if r is not None else {"status": "network"}
            if j.get("status") == "013":
                break
            if j.get("status") != "000":
                raise SystemExit(f"목록 조회 실패 {a}~{b} {pg}쪽: {j.get('status')}")
            tp, total = int(j["total_page"]), int(j["total_count"])
            got.update({x["rcept_no"]: x for x in j["list"]})
            pg += 1
        if len(got) != total or any(not a <= x["rcept_dt"] <= b for x in got.values()):
            raise SystemExit(f"목록이 요청과 다르다 {a}~{b}: {len(got)}/{total}건")
        out.update(got)
    recent = f"{datetime.strptime(end, '%Y%m%d').date() - timedelta(days=14):%Y%m%d}"
    if not any(x["rcept_dt"] >= recent for x in out.values()):
        raise SystemExit("최근 2주 보고서가 0건이다 - 응답을 믿지 않는다")
    return out


def final_kind(kind, dt, today):
    """못 읽은 새 보고서는 2주 동안 적지 않고 다음 주에 다시 받는다."""
    return kind if kind in ("trade", "none") or (today - datetime.strptime(dt, "%Y%m%d").date()).days > RETRY_DAYS else None


def collect():
    from insider_owner_collect import fetch_one
    import insider_owner_parse as P
    check_frozen()
    K, hk = os.environ.get("DART_API_KEY") or P.key(), os.environ.get("INSIDER_HASH_KEY")
    if not hk:
        raise SystemExit("INSIDER_HASH_KEY 없음")
    old = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
    if old.get("keyCheck", digest(hk, "check")) != digest(hk, "check"):
        raise SystemExit("INSIDER_HASH_KEY 가 바뀌었다 - 같은 사람을 알아볼 수 없어 중단")
    today = datetime.now(KST).date()
    end = min(f"{today - timedelta(days=1):%Y%m%d}", LAST)
    listed, done = list_reports(K, end), read_processed()
    todo = sorted(n for n in listed if n not in done)
    print(f"목록 {len(listed)}건 · 처리됨 {len(done)} · 받을 것 {len(todo)}", flush=True)
    new, trades, seen, waiting, run_down, stop, t0 = [], [], collections.Counter(), 0, 0, None, time.time()
    for i, no in enumerate(todo):
        if time.time() - t0 > BUDGET_MIN * 60:
            stop = "시간"; break
        x, res = listed[no], fetch_one(K, no)
        if res[0] == "quota":
            stop = "DART 하루 한도"; break
        kind = res[0]
        if kind == "ok":
            try:
                o = P.parse(res[1])
                if not o["title"] or "소유상황보고서" not in o["title"] or not o["rows"]:
                    raise ValueError
                s = slim(x, {k: v.get("t") for k, v in o["meta"].items()}, o["rows"], hk)
                kind = "trade" if s else "none"
                if s:
                    trades.append(s)
            except Exception:                           # noqa: BLE001 — 원문 하나가 깨져도 나머지는 받는다(비율은 아래 게이트)
                kind = "parse"
        seen[kind] += 1
        run_down = run_down + 1 if kind == "other" else 0
        if run_down >= DOWN_RUN:
            raise SystemExit("DART 원문이 연속 20건 안 열린다 - 저장하지 않고 중단")
        fk = final_kind(kind, x["rcept_dt"], today)
        if fk:
            new.append((no, x["rcept_dt"], fk))
        else:
            waiting += 1
        if (i + 1) % 500 == 0:
            print(f"  {i + 1}/{len(todo)} {dict(seen)} {(time.time() - t0) / 60:.0f}분", flush=True)
    n = sum(seen.values())
    if n >= GATE_MIN and (seen["parse"] > n * .05 or seen["e014"] > n * .10):
        raise SystemExit(f"못 읽은 보고서가 너무 많다 {dict(seen)} - 저장하지 않고 중단")
    left = len(todo) - n
    REPORT.mkdir(parents=True, exist_ok=True)
    with open(REPORTS, "a", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(s, ensure_ascii=False) + "\n" for s in trades)
    head = not PROCESSED.exists()
    with open(PROCESSED, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerows(([("rcept_no", "rcept_dt", "kind")] if head else []) + new)
    kinds = collections.Counter(r["kind"] for r in done.values()) + collections.Counter(k for _, _, k in new)
    STATUS.write_text(json.dumps({
        "what": "임원 장내매수 확인 시험 수집 현황(건수만, 성과 없음)", "updatedAt": datetime.now(KST).isoformat(timespec="seconds"),
        "completeThrough": old.get("completeThrough", LEAD_IN) if left else f"{today - timedelta(days=1):%Y%m%d}",
        "listed": len(listed), "kinds": dict(sorted(kinds.items())), "retryNextWeek": waiting, "left": left, "stopped": stop,
        "keyCheck": digest(hk, "check")}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: 새 보고서 {n} {dict(seen)} · 다음 주 재시도 {waiting} · 남음 {left}{f' ({stop})' if stop else ''}")


# ───────── 건수·판정 ─────────
def build_events(slims, dates):
    import insider_owner_explore as E
    E.START, E.END = LEAD_IN, LAST
    ev, _, buy_days, _ = E.build(as_reports(slims), dates)
    return [e for e in ev if e["dt"] >= FIRST and e["person"] and e["n30"] < 2], buy_days


def mature_months(days):
    """그 달의 마지막 날 접수분까지 60거래일 뒤 종가가 있는 달."""
    import bisect
    out = []
    for a, b in windows(FIRST, LAST):
        if b < days[-1] and bisect.bisect_right(days, b) + HOLD < len(days):       # 진입 = b 다음 거래일
            out.append(a[:6])
    return out


def trading_days():
    return sorted(d.replace("-", "") for d in json.loads((REPO / "data" / "backfill" / "calendar.json").read_text(encoding="utf-8"))["tradingDays"])


def counts():
    days = trading_days()
    ev, _ = build_events(read_jsonl(REPORTS), days)
    st = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
    print(f"수집 {st.get('completeThrough')} 까지 · 종류 {st.get('kinds')} · 남음 {st.get('left')}")
    print(f"단독 매수 사건 {len(ev)}건:", dict(sorted(collections.Counter(e['dt'][:6] for e in ev).items())))
    print(f"다 지난 달 {len(mature_months(days))}/{N_MONTHS} (거래일 {days[-1]} 까지) · 판정은 18개가 되면 --judge 1회")


def verdict_of(m):
    """달 평균(bp) 시계열 → 판정. 사전등록 4절."""
    from decline_revgrowth_explore import one_sided
    from run_decline_revgrowth_forward import nw_t
    import insider_owner_explore as E
    t, p = one_sided(m)
    nt, np_ = nw_t(m, NW_LAG)
    mean = float(sum(m) / len(m))
    ok = p is not None and p <= ALPHA and np_ <= ALPHA and mean - E.COST_BP > 0        # np_ 가 nan 이면 거짓
    return {"verdict": "SUPPORTED" if ok else "REJECT" if mean <= 0 else "NOT_SUPPORTED", "meanBp": round(mean, 1), "netBp": round(mean - E.COST_BP, 1),
            "t": t, "p": p, "nwT": nt, "nwP": np_}


def judge():
    import numpy as np
    check_frozen()
    selftest()
    if len(mature_months(trading_days())) < N_MONTHS:
        counts()
        raise SystemExit("아직 18개월이 안 됐다 - 수익은 계산하지 않는다")
    rel = [p.relative_to(REPO).as_posix() for p in (Path(__file__).resolve(), REPORTS, PROCESSED)]
    if subprocess.run(["git", "status", "--porcelain", "--", *rel], cwd=REPO, capture_output=True, text=True).stdout.strip():
        raise SystemExit("코드나 기록이 커밋되지 않았다 - 판정하지 않는다")
    if OUT.exists():
        raise SystemExit("판정 결과가 이미 있다 - 판정은 한 번이다")
    st = json.loads(STATUS.read_text(encoding="utf-8"))
    if st["left"] or st["completeThrough"] < LAST:
        raise SystemExit("2028-03-31 접수분까지 수집이 끝나지 않았다")
    P = [r["kind"] for r in read_processed().values() if r["rcept_dt"] >= FIRST]
    bad = sum(k not in ("trade", "none") for k in P) / len(P)
    if bad > FAIL_MAX:
        raise SystemExit(f"못 읽은 보고서 {bad:.1%} > 5% - 다시 받은 뒤 판정한다")
    import insider_owner_explore as E
    dates, tick, C, V = E.load_prices()
    if len(mature_months(dates)) < N_MONTHS:
        raise SystemExit(f"가격이 {dates[-1]} 까지뿐이다 - A2a 갱신 뒤 다시")
    ev, buy_days = build_events(read_jsonl(REPORTS), dates)
    df, flow = E.outcomes(ev, E.Market(dates, tick, C, V), buy_days, (20, HOLD))
    ks = kospi(dates[df["s"].min()], dates[-1])
    ks = np.array([ks.get(d, np.nan) for d in dates])
    s = df["s"].to_numpy()
    df["k"] = df[f"raw{HOLD}"] - (ks[s + 1 + HOLD] / ks[s + 1] - 1)
    if df["k"].isna().any():
        raise SystemExit("코스피 종가가 빈 날이 있다 - 판정하지 않는다")
    g = df.groupby("month")
    full = int((g.size() >= MIN_MONTH_EVENTS).sum())
    m = (g[f"x{HOLD}"].mean() * 1e4).sort_index()
    main = verdict_of(m.to_numpy())
    if full < N_MONTHS:
        main["verdict"] = "INCONCLUSIVE"
    kbp = float(g["k"].mean().mean() * 1e4)
    from decline_revgrowth_explore import semi_set
    cut = lambda q: E.cell(df[q], HOLD)
    res = {"prereg": "7c01d7a9", **main, "months": int(len(m)), "fullMonths": full, "events": len(df), "flow": dict(flow), "failShare": round(bad, 4), "monthly": m.round(1).to_dict(),
           "vsKospiBp": round(kbp, 1), "vsKospiNetBp": round(kbp - E.COST_BP, 1), "beatsKospi": kbp - E.COST_BP > 0,
           "recordOnly": {"all": E.cell(df, HOLD), "h20": E.cell(df, 20), "officer": cut(df["officer"]), "majorHolder": cut(~df["officer"]),
                          "exSemis": cut(~df["t"].isin(semi_set())), **{y: cut(df["dt"].str[:4] == y) for y in ("2026", "2027", "2028")}}}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "recordOnly"}, ensure_ascii=False, indent=1, default=float))


def kospi(a, b):
    import importlib.util
    sp = importlib.util.spec_from_file_location("mcf", REPO / "scripts" / "market-close-facts.py")
    mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
    f = lambda s: date(int(s[:4]), int(s[4:6]), int(s[6:]))
    return {f"{d:%Y%m%d}": v for d, v in mod.naver_closes("^KS11", f(a), f(b)).items()}


# ───────── selftest ─────────
def selftest():
    import numpy as np
    import pandas as pd
    import insider_owner_explore as E
    check_frozen()
    x = lambda no, dt, corp="C1", nm="보고서": {"rcept_no": no, "rcept_dt": dt, "corp_code": corp, "stock_code": "0218L0 ", "report_nm": nm}
    row = lambda rs="장내매수(+)", d=10.0, cd="20261001": {"reason": rs, "chg_date": cd, "delta": d, "price": 1.0, "before": 0, "after": 1, "kind": "보통주", "reason_code": "1"}
    meta = lambda nm="홍 길동", i="700101", tp="개인(국내)": {"IFR_NM": nm, "IFR_ID2": i, "IFR_TP": tp, "STF_RYN": "등기임원", "STF_PSM": "대표"}
    # 1) 이름·식별번호가 새지 않고, 같은 사람은 같은 해시, 회사가 다르면 다른 해시
    a, b = slim(x("1", "20261001"), meta(), [row(), row("신규선임(+)")], "k"), slim(x("2", "20261002"), meta("홍길동"), [row()], "k")
    assert a["who"] == b["who"] != slim(x("3", "20261001", "C2"), meta(), [row()], "k")["who"] and len(a["rows"]) == 1 and a["stock_code"] == "0218L0"
    assert not re.search("길동|700101|대표", json.dumps(a, ensure_ascii=False)) and slim(x("4", "20261001"), meta(), [row("증여(+)")], "k") is None
    # 2) 목록 창·재시도·성숙 달
    w = windows("20260801", "20261015")
    assert w == [("20260801", "20260831"), ("20260901", "20260930"), ("20261001", "20261015")] and len(windows(FIRST, LAST)) == N_MONTHS
    T = date(2026, 12, 26)
    assert final_kind("e014", "20261220", T) is None and final_kind("e014", "20261201", T) == "e014" and final_kind("none", "20261225", T) == "none"
    days = pd.bdate_range("2026-06-01", "2028-12-29").strftime("%Y%m%d").tolist()
    i = days.index("20261102")                                                     # 10월 접수분의 마지막 진입일
    assert mature_months(days[:i + HOLD]) == [] and mature_months(days[:i + HOLD + 1]) == ["202610"] and len(mature_months(days)) == N_MONTHS
    # 3) 앞 구간은 묶기·30일 창에만 쓰고 표본에 넣지 않는다
    S = [slim(x(str(n), dt, c), meta(nm, nm), [row(cd=dt)], "k") for n, (dt, c, nm) in enumerate((
        ("20260928", "A", "가"), ("20261005", "A", "가"),       # 9월 사건의 재보고 → 새 사건 아님
        ("20260925", "B", "나"), ("20261006", "B", "다"),       # 30일 안에 두 사람 → 단독 아님
        ("20261007", "C", "라"), ("20280403", "D", "마")))]     # C 만 표본, 2028-04 는 밖
    ev, bd = build_events(S, days)
    assert [e["corp"] for e in ev] == ["C"] and bd[days.index("20261005")] == {"0218L0"}
    # 4) 판정 갈래
    rng = np.random.default_rng(0)
    z = rng.normal(0, 1, N_MONTHS); z = (z - z.mean()) / z.std(ddof=1)
    assert verdict_of(293 + 327 * z)["verdict"] == "SUPPORTED" and verdict_of(40 + 327 * z)["verdict"] == "NOT_SUPPORTED" and verdict_of(-5 + 327 * z)["verdict"] == "REJECT"
    assert verdict_of(20 + 5 * z)["verdict"] == "NOT_SUPPORTED", "비용을 못 넘으면 통과가 아니다"
    trend = np.sort(z) * 327 + 160                                                 # 이웃 달이 닮으면 단순 t 만 통과한다
    r = verdict_of(trend)
    assert r["p"] <= ALPHA < r["nwP"] and r["verdict"] == "NOT_SUPPORTED", r
    assert E.COST_BP == 33.5 and E.LIQ_MIN == 1e8 and E.DEDUP_TD == 21 and E.CLUSTER_DAYS == 30
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for o in ("--collect", "--judge", "--selftest"):
        ap.add_argument(o, action="store_true")
    a = ap.parse_args()
    collect() if a.collect else judge() if a.judge else selftest() if a.selftest else counts()
