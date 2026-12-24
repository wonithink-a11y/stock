#!/usr/bin/env python3
"""내부자 소유상황보고 장내매수 — E 탐색 분석 (사전등록 findings/insider-owner-explore-prereg-2026-12.md, 479affaf 가 이 코드보다 우선한다).

    python research/strategy-lab/insider_owner_explore.py --selftest   # 가짜 자료로 계산부 점검
    python research/strategy-lab/insider_owner_explore.py --counts     # 사건 건수만(수익률 계산 안 함)
    python research/strategy-lab/insider_owner_explore.py --run        # 수집 완료 ∧ 이 파일이 커밋된 상태에서만. 결과 json 저장

사전등록 문장에 없는 세부는 여기서 결과 전에 고정한다:
  a. 신호일 s = 접수일 이하의 마지막 거래일, 진입 = 접수일 다음 거래일 종가, 청산 = 진입 h거래일 뒤 종가.
  b. 같은 사건 = 첫 접수 신호일부터 21거래일 이내의 재보고(기준점은 첫 접수일, 밀리지 않는다).
  c. 클러스터 = [접수일−30일, 접수일](달력일, 당일 포함)에 장내매수 보고를 낸 서로 다른 보고자 키 ≥ 2. 보고자 유형은 가리지 않는다(등록문에 제한 없음).
     재보고도 보고로 센다(중복 제거 전 보고 기준).
  d. 판정 대상 = 보고자 구분 '개인(국내)'. 임원이면 등기·비등기, 아니면('-') 개인 주요주주다.
  e. 대조 = 신호일의 유동 종목 중 그날 장내매수 보고(유형 불문)가 없는 종목. 3분위·5분위 경계는 신호일 유동 종목 전체에서 각각 잰다.
  f. 두 지평 칸은 같은 사건 집합을 쓴다(h60 청산일 종가가 있는 접수일까지).
  g. 판정 p = 월 평균 초과(gross)의 단측 t(등록문 5·6항), 통과는 조정 p ≤ 0.10 ∧ net > 0 ∧ 사건 ≥ 5 ∧ 월 ≥ 30.
개인 이름·식별번호는 결과 파일에 쓰지 않는다.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import gzip
import json
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
from decline_revgrowth_explore import boot_ci, one_sided  # noqa: E402
from insider_owner_parse import classify  # noqa: E402
from run_decline_revgrowth_forward import nw_t  # noqa: E402

SRC = HERE / ".cache" / "insider-owner"
OUT = HERE / "findings" / "insider-owner-explore-results-2026-12.json"
PRICE_DIRS = (REPO / "data" / "backfill" / "price" / "a2a", REPO / "data" / "backfill" / "price" / "a2b")
START, END = "20160104", "20260930"
DEDUP_TD, CLUSTER_DAYS, LIQ_MIN, LIQ_W, MOM_W = 21, 30, 1e8, 20, 20
MIN_CTRL, MIN_MONTHS, MIN_EVENTS, COST_BP, Q = 5, 30, 5, 33.5, 0.10
HS = (20, 60)
CELLS = [("solo", 20), ("solo", 60), ("cluster", 20), ("cluster", 60)]


# ───────── 자료 ─────────
def _read(path):
    rows = []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            rows.append((d["ticker"], d["date"].replace("-", ""), d["close"], d["volume"]))
    return pd.DataFrame(rows, columns=["t", "d", "c", "v"])


def load_prices():
    fs = [f for b in PRICE_DIRS for f in sorted(b.glob("20[0-9][0-9].jsonl.gz")) if int(f.name[:4]) >= 2015]
    with ProcessPoolExecutor(4) as ex:
        df = pd.concat(list(ex.map(_read, fs)), ignore_index=True).drop_duplicates(["t", "d"])
    dates, tick = np.sort(df["d"].unique()), np.sort(df["t"].unique())
    C, V = (np.full((len(dates), len(tick)), np.nan) for _ in range(2))
    i, j = np.searchsorted(dates, df["d"]), np.searchsorted(tick, df["t"])
    C[i, j], V[i, j] = df["c"].astype(float), df["v"].astype(float)
    C[C <= 0] = np.nan
    return list(dates), list(tick), C, V


def load_reports():
    return [json.loads(l) for l in open(SRC / "rows.jsonl", encoding="utf-8") if l.strip()]


# ───────── 사건 (순수 함수) ─────────
def norm_key(r):
    m = r["meta"]
    nm = re.sub(r"\s+", "", m.get("IFR_NM") or "").replace("(주)", "").replace("주식회사", "")
    return r["corp_code"], nm, m.get("IFR_ID2") or ""


def candidates(reports):
    """보고서 → 장내매수·장내매도 후보. 정정 보고서의 이미 있는 행은 버린다."""
    seen, out, st = set(), {"OPEN_BUY": [], "OPEN_SELL": []}, collections.Counter()
    for r in sorted(reports, key=lambda x: (x["rcept_dt"], x["rcept_no"])):
        k, corr = norm_key(r), "정정" in r["report_nm"]
        amt = {"OPEN_BUY": [], "OPEN_SELL": []}
        for x in r["rows"]:
            rk = (k, x["chg_date"], x["reason"], x["delta"])
            if corr and rk in seen:
                st["correctionRowsDropped"] += 1
                continue
            seen.add(rk)
            c = classify(x["reason"])
            st["rows_" + c] += 1
            if c in amt and x["delta"] and (x["delta"] > 0) == (c == "OPEN_BUY"):
                amt[c].append((abs(x["delta"]), x["price"]))
        for c, a in amt.items():
            if a:
                st["reports_" + c] += 1
                if corr:
                    st["correctionReports_" + c] += 1
                m = r["meta"]
                out[c].append({"dt": r["rcept_dt"], "corp": r["corp_code"], "t": r["stock_code"], "key": k, "shares": a,
                               "person": (m.get("IFR_TP") or "").startswith("개인(국내)"), "type": m.get("IFR_TP"),
                               "officer": (m.get("STF_RYN") or "") in ("등기임원", "비등기임원")})
    return out, st


def sig_index(dates, dt):
    return bisect.bisect_right(dates, dt) - 1


def dedup(cands, dates):
    """같은 (회사, 보고자)의 첫 접수부터 21거래일 안 재보고는 같은 사건."""
    anchor, out = {}, []
    for c in cands:                                   # 접수일 순
        s = sig_index(dates, c["dt"])
        if c["key"] in anchor and s - anchor[c["key"]] <= DEDUP_TD:
            continue
        anchor[c["key"]] = s
        out.append(dict(c, s=s))
    return out


def people_30d(cands):
    """corp -> [(dt, key)] 접수일 순. count(corp, dt) = 30일 창의 서로 다른 보고자 수."""
    by = collections.defaultdict(list)
    for c in cands:
        by[c["corp"]].append((c["dt"], c["key"]))

    def count(corp, dt):
        lo = (date(int(dt[:4]), int(dt[4:6]), int(dt[6:])) - timedelta(days=CLUSTER_DAYS)).strftime("%Y%m%d")
        return len({k for d, k in by.get(corp, []) if lo <= d <= dt})
    return count


# ───────── 수익 (순수 함수) ─────────
class Market:
    def __init__(self, dates, tick, C, V):
        self.dates, self.ti, self.C, self.V = dates, {t: j for j, t in enumerate(tick)}, C, V
        T, N = C.shape
        ok, idx = ~np.isnan(C), np.arange(T)[:, None]
        self.last = np.maximum.accumulate(np.where(ok, idx, -1), axis=0)
        self.next = np.minimum.accumulate(np.where(ok, idx, T)[::-1], axis=0)[::-1]
        self.cols = np.arange(N)

    def ret(self, entry, exit_):
        """전 종목 수익. 진입가 없으면 첫 종가, 청산가 없으면 마지막 종가, 둘 다 없으면 0(noPrice)."""
        a, b = self.next[entry], self.last[exit_]
        ok = (a <= exit_) & (b >= entry)
        r = np.zeros(len(a))
        r[ok] = self.C[b[ok], self.cols[ok]] / self.C[a[ok], self.cols[ok]] - 1
        return r, ~ok

    def liquid(self, s):
        """-> (유동 여부, 거래대금 3분위, 직전 20일 수익 5분위). s 뒤 가격은 읽지 않는다."""
        if s < max(LIQ_W - 1, MOM_W):
            n = len(self.cols)
            return np.zeros(n, bool), np.zeros(n, int), np.zeros(n, int)
        dv = (self.C[s - LIQ_W + 1:s + 1] * self.V[s - LIQ_W + 1:s + 1]).mean(axis=0)     # 하루라도 결측이면 nan
        mom = self.C[s] / self.C[s - MOM_W] - 1
        with np.errstate(invalid="ignore"):
            liq = (self.V[s] > 0) & (dv >= LIQ_MIN) & ~np.isnan(mom)
        out = []
        for x, k in ((dv, 3), (mom, 5)):
            g = np.full(len(x), -1)
            rk = pd.Series(x[liq]).rank(method="first").to_numpy()
            g[liq] = np.ceil(rk * k / max(liq.sum(), 1)).astype(int) - 1
            out.append(g)
        return liq, out[0], out[1]


def outcomes(events, M, buy_days, horizons):
    """사건마다 초과 수익. buy_days: 신호일 → 그날 장내매수 보고가 있는 종목 집합(대조에서 뺀다)."""
    st, rows = collections.Counter(), []
    by = collections.defaultdict(list)
    for e in events:
        by[e["s"]].append(e)
    T, hmax = len(M.dates), max(horizons)
    for s, evs in sorted(by.items()):
        if s + 1 + hmax >= T:
            st["afterLastAllowed"] += len(evs)
            continue
        liq, g3, g5 = M.liquid(s)
        ctrl_ok = liq.copy()
        for t in buy_days.get(s, ()):
            if t in M.ti:
                ctrl_ok[M.ti[t]] = False
        R = {h: M.ret(s + 1, s + 1 + h) for h in horizons}
        for e in evs:
            j = M.ti.get(e["t"])
            if j is None:
                st["noTicker"] += 1; continue
            if not liq[j]:
                st["illiquid"] += 1; continue
            c = ctrl_ok & (g3 == g3[j]) & (g5 == g5[j])
            if c.sum() < MIN_CTRL:
                st["fewControls"] += 1; continue
            st["used"] += 1
            row = {"dt": e["dt"], "s": s, "month": e["dt"][:6], "t": e["t"], "j": j, "nCtrl": int(c.sum()), **{k: e.get(k) for k in ("person", "officer", "n30", "netBuyers", "shares")}}
            for h in horizons:
                r, bad = R[h]
                row[f"raw{h}"], row[f"x{h}"] = r[j], r[j] - r[c].mean()
                st[f"noPrice{h}"] += int(bad[j])
            rows.append(row)
    return pd.DataFrame(rows), st


def cell(df, h):
    if len(df) == 0:
        return {"events": 0, "months": 0}
    m = df.groupby("month")[f"x{h}"].mean() * 1e4
    t, p = one_sided(m)
    tn, pn = one_sided(m - COST_BP)
    nt, np_ = nw_t(m.to_numpy(), 3)
    r1 = lambda x: None if x is None or not np.isfinite(x) else round(float(x), 1)
    ci = boot_ci(m)
    return {"events": int(len(df)), "stocks": int(df["t"].nunique()), "months": int(len(m)), "grossBp": r1(m.mean()), "grossCI95": ci and [r1(v) for v in ci],
            "netBp": r1(m.mean() - COST_BP), "breakevenBp": r1(m.mean()), "t": t, "p": p, "tNet": tn, "pNet": pn, "nwT": nt, "nwP": np_,
            "eventMeanBp": r1(df[f"x{h}"].mean() * 1e4), "eventMedianBp": r1(df[f"x{h}"].median() * 1e4), "rawMeanBp": r1(df[f"raw{h}"].mean() * 1e4),
            "winRate": round(float((df[f"x{h}"] > 0).mean()), 3)}


def split(df):
    return {"solo": df[df["n30"] < 2], "cluster": df[df["n30"] >= 2]}


def judge(df, prior):
    from trials import bh_with_prior
    parts = split(df)
    res = {f"{g}_h{h}": cell(parts[g], h) for g, h in CELLS}
    ps = [c.get("p") if c.get("p") is not None and c["months"] >= MIN_MONTHS else 1.0 for c in res.values()]
    adj, ok, m = bh_with_prior(ps, prior=prior, q=Q)
    for c, a, o in zip(res.values(), adj, ok):
        judged = c["months"] >= MIN_MONTHS
        c.update(adjP=a, passed=bool(o and judged and c["netBp"] > 0 and c["events"] >= MIN_EVENTS), judged=judged)
    v = "EXPLORE_PASS" if any(c["passed"] for c in res.values()) else ("REJECT" if any(c["judged"] for c in res.values()) else "INCONCLUSIVE")
    return v, res, m


def pack(df, hs=HS):
    return {f"{g}_h{h}": cell(d, h) for g, d in {**split(df), "all": df}.items() for h in hs} if len(df) else {}


def tercile_pack(df, x):
    q = pd.qcut(x.rank(method="first"), 3, labels=["low", "mid", "high"])
    return {k: pack(df[q == k]) for k in ("low", "mid", "high")}


# ───────── 실행 ─────────
def build(reports, dates):
    cands, st = candidates(reports)
    buys = [c for c in cands["OPEN_BUY"] if START <= c["dt"] <= END]
    sells = [c for c in cands["OPEN_SELL"] if START <= c["dt"] <= END]
    nb, ns = people_30d(buys), people_30d(sells)
    buy_days = collections.defaultdict(set)
    for c in buys:
        buy_days[sig_index(dates, c["dt"])].add(c["t"])
    ev, sv = dedup(buys, dates), dedup(sells, dates)
    for e in ev:
        e["n30"] = nb(e["corp"], e["dt"]); e["netBuyers"] = e["n30"] - ns(e["corp"], e["dt"])
    for e in sv:
        e["n30"] = ns(e["corp"], e["dt"]); e["netBuyers"] = nb(e["corp"], e["dt"]) - e["n30"]
    return ev, sv, buy_days, st


def counts(ev, sv, st):
    P = [e for e in ev if e["person"]]
    return {"rows": dict(st), "buyEvents": len(ev), "sellEvents": len(sv), "judgeEvents": len(P), "judgeCluster": sum(e["n30"] >= 2 for e in P),
            "judgeOfficer": sum(e["officer"] for e in P), "nonJudgeByType": dict(collections.Counter(e["type"] for e in ev if not e["person"])),
            "judgeByYear": dict(sorted(collections.Counter(e["dt"][:4] for e in P).items()))}


def guard():
    n = lambda f: {json.loads(l)["rcept_no"] for l in open(SRC / f, encoding="utf-8") if l.strip()}
    left = len(n("list.jsonl") - n("rows.jsonl") - n("fail.jsonl"))
    if left:
        raise SystemExit(f"수집이 {left}건 남았다 - 실행하지 않는다")
    rel = Path(__file__).resolve().relative_to(REPO).as_posix()
    if subprocess.run(["git", "status", "--porcelain", "--", rel], cwd=REPO, capture_output=True, text=True).stdout.strip():
        raise SystemExit("이 파일이 커밋되지 않았다 - 실행하지 않는다")
    if OUT.exists():
        raise SystemExit("결과 파일이 이미 있다 - 다시 실행하면 새 시도다")
    return subprocess.run(["git", "log", "-1", "--format=%h", "--", rel], cwd=REPO, capture_output=True, text=True).stdout.strip()


def run():
    from decline_revgrowth_explore import semi_set
    from krx_daily_panel import build as krx_panel
    from trials import count
    code = guard()
    dates, tick, C, V = load_prices()
    M = Market(dates, tick, C, V)
    ev, sv, buy_days, st = build(load_reports(), dates)
    allx, st_all = outcomes(ev, M, buy_days, HS)
    J = allx[allx["person"]].copy()
    prior = count("kr")
    verdict, cells, fam = judge(J, prior)
    st_j = outcomes([e for e in ev if e["person"]], M, buy_days, HS)[1]
    res = {"prereg": "479affaf", "code": code, "priorK": prior, "priorKInPrereg": 644, "family": fam, "verdict": verdict, "judge": cells,
           "counts": counts(ev, sv, st), "judgeFlow": dict(st_j), "allFlow": dict(st_all), "priceDates": [dates[0], dates[-1]],
           "lastEventDate": J["dt"].max(), "eventsPerMonth": round(len(J) / J["month"].nunique(), 1), "ctrlMedian": float(J["nCtrl"].median())}

    rec, y = {}, J["dt"].str[:4].astype(int)
    for k, m in {"2016~23": y <= 2023, "2024": y == 2024, "2025~": y >= 2025, "TRAIN16_20": y <= 2020, "VALID21_22": (y >= 2021) & (y <= 2022), "TEST23~": y >= 2023}.items():
        rec[k] = pack(J[m])
    rec["exSemis"] = pack(J[~J["t"].isin(semi_set())])
    rec["officer"], rec["majorHolder"] = pack(J[J["officer"]]), pack(J[~J["officer"]])
    rec["nonPerson"] = pack(allx[~allx["person"]])
    rec["netBuyers"] = {k: pack(J[m]) for k, m in {"<=0": J["netBuyers"] <= 0, "1": J["netBuyers"] == 1, "2": J["netBuyers"] == 2, ">=3": J["netBuyers"] >= 3}.items()}
    amt = pd.Series([sum(q * (p or C[s, j]) for q, p in sh) for sh, s, j in zip(J["shares"], J["s"], J["j"])], index=J.index)
    rec["amountTercile"] = tercile_pack(J, amt)
    rec["amountMedianKRW"] = float(amt.median())
    kd, kt, KM, _, _ = krx_panel()
    kd, kt = [d.strftime("%Y%m%d") for d in kd], {t: i for i, t in enumerate(kt)}
    kdi = {d: i for i, d in enumerate(kd)}
    cap = pd.Series([KM["MCAP"][kdi[dates[s]], kt[t]] if dates[s] in kdi and t in kt else np.nan for s, t in zip(J["s"], J["t"])], index=J.index)
    has = cap.notna()
    rec["capMissing"] = int((~has).sum())
    rec["capTercile"] = tercile_pack(J[has], cap[has])
    x120, st120 = outcomes([e for e in ev if e["person"]], M, buy_days, (120,))
    rec["h120"], rec["h120Flow"] = pack(x120, (120,)), dict(st120)
    sx, sst = outcomes(sv, M, buy_days, HS)
    rec["sell"], rec["sellFlow"] = pack(sx[sx["person"]]), dict(sst)
    res["recordOnly"] = rec
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("verdict", "family", "judge", "judgeFlow", "lastEventDate")}, ensure_ascii=False, indent=1, default=float))


# ───────── selftest ─────────
def selftest():
    dates = pd.bdate_range("2016-01-04", periods=900).strftime("%Y%m%d").tolist()
    T, N = len(dates), 300
    rng = np.random.default_rng(1)
    r = rng.normal(0, 0.01, (T, N))
    tick = [f"{i:06d}" for i in range(N)]
    mk = lambda nm, dt, i, rows, tp="개인(국내)", rn="보고서", stf="등기임원", id_="700101", no="0": {
        "rcept_no": dt + no, "rcept_dt": dt, "corp_code": f"C{i}", "stock_code": tick[i] if i < N else "999999", "report_nm": rn,
        "meta": {"IFR_NM": nm, "IFR_ID2": id_, "IFR_TP": tp, "STF_RYN": stf}, "rows": rows}
    B = lambda d=100.0, cd="20160101", rs="장내매수(+)": {"reason": rs, "chg_date": cd, "delta": d, "price": None}
    # 1) 정정·사유·부호
    reps = [mk("김 가", dates[30], 1, [B()], no="1"), mk("김가", dates[31], 1, [B()], rn="[기재정정]보고서", no="2"),
            mk("김가", dates[32], 1, [B(), B(50.0)], rn="[기재정정]보고서", no="3"), mk("이나", dates[33], 2, [B(rs="기타(+)"), B(-5.0, rs="장내매도(-)")])]
    c, st = candidates(reps)
    assert [x["dt"] for x in c["OPEN_BUY"]] == [dates[30], dates[32]] and st["correctionRowsDropped"] == 2, "정정 중복 행"
    assert len(c["OPEN_SELL"]) == 1 and c["OPEN_BUY"][0]["key"] == c["OPEN_BUY"][1]["key"], "사유·이름 정규화"
    # 2) 21거래일 묶기(기준점 = 첫 접수일)
    c, _ = candidates([mk("김가", dates[k], 1, [B(cd=dates[k])]) for k in (30, 45, 51, 52, 60)])
    assert [e["s"] for e in dedup(c["OPEN_BUY"], dates)] == [30, 52], "21거래일 이내는 같은 사건"
    # 3) 클러스터: 30일 창 양끝 포함, 같은 사람은 1명
    f = people_30d([{"corp": "A", "dt": d, "key": k} for d, k in (("20200101", 1), ("20200131", 2), ("20200131", 2), ("20200302", 3))])
    assert f("A", "20200131") == 2 and f("A", "20200301") == 1 and f("A", "20200302") == 1 and f("B", "20200131") == 0
    # 4) 수익 규칙·미래 불사용
    C = 1000 * np.exp(np.cumsum(r, 0)); V = np.full((T, N), 1e6)
    C[41:, 5] = np.nan; C[31, 6] = np.nan; V[30, 7] = 0; C[31:, 8] = np.nan
    M = Market(dates, tick, C, V)
    x, bad = M.ret(31, 51)
    assert abs(x[0] - (C[51, 0] / C[31, 0] - 1)) < 1e-12 and abs(x[5] - (C[40, 5] / C[31, 5] - 1)) < 1e-12
    assert abs(x[6] - (C[51, 6] / C[32, 6] - 1)) < 1e-12 and x[8] == 0 and bad[8] and bad.sum() == 1
    liq, g3, g5 = M.liquid(30)
    assert not liq[7] and liq.sum() == N - 1 and np.bincount(g3[liq]).tolist() == [99, 100, 100] and set(g5[liq]) == set(range(5))
    C2 = C.copy(); C2[31:] *= 7
    l2 = Market(dates, tick, C2, V).liquid(30)
    assert all((a == b).all() for a, b in zip((liq, g3, g5), l2)), "신호일 뒤 가격을 읽는다"
    # 5) 심은 효과 회수: 접수 다음 날 종가 뒤 20일에 +5%, 접수 다음 날까지의 상승은 잡지 않는다
    reps, r2 = [], r.copy()
    for n, s in enumerate(range(25, T - 70, 5)):
        i = int(rng.integers(0, N))
        reps.append(mk(f"P{n}", dates[s], i, [B(cd=dates[s])], no=str(n), id_=str(n)))
        if n % 3 == 0:
            reps.append(mk(f"Q{n}", dates[s], i, [B(cd=dates[s])], no=f"{n}q", id_=f"q{n}"))
        r2[s + 1, i] += 0.30                                          # 진입 종가 이전의 급등(잡히면 안 됨)
        r2[s + 2:s + 22, i] += 0.05 / 20
    reps.append(mk("없음", dates[40], N, [B()]))
    reps.append(mk("법인", dates[40], 3, [B()], tp="국내법인", stf="-"))
    reps.append(mk("끝", dates[T - 61], 4, [B()]))
    M = Market(dates, tick, 1000 * np.exp(np.cumsum(r2, 0)), V)
    ev, sv, bd, _ = build(reps, dates)
    df, st = outcomes(ev, M, bd, HS)
    assert st["noTicker"] == 1 and st["afterLastAllowed"] == 1 and st["used"] == len(df)
    v, cells, fam = judge(df[df["person"]], prior=0)
    assert fam == 4 and v == "EXPLORE_PASS" and cells["cluster_h20"]["events"] > 50 and cells["solo_h20"]["events"] > 90
    assert all(300 < cells[k]["grossBp"] < 800 for k in ("solo_h20", "cluster_h20")), cells
    v0, c0, _ = judge(df[df["person"]].assign(x20=lambda d: rng.normal(0, .1, len(d)), x60=lambda d: rng.normal(0, .1, len(d))), prior=877)
    assert v0 == "REJECT", "효과가 없으면 통과하지 않는다"
    assert judge(df[df["person"]].head(20), prior=0)[0] == "INCONCLUSIVE", "30개월 미만은 판정 불가"
    assert cells["solo_h20"]["netBp"] == round(cells["solo_h20"]["grossBp"] - COST_BP, 1)
    assert json.dumps(pack(df)) and "Q0" not in json.dumps(cells)
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ("--selftest", "--counts", "--run"):
        ap.add_argument(a, action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    elif a.counts:
        days = sorted(d.replace("-", "") for d in json.loads((REPO / "data" / "backfill" / "calendar.json").read_text(encoding="utf-8"))["tradingDays"])
        e, s, _, st = build(load_reports(), days)
        print(json.dumps(counts(e, s, st), ensure_ascii=False, indent=1))
    elif a.run:
        run()
    else:
        ap.print_help(); sys.exit(1)
