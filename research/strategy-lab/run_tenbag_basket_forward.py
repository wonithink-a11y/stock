#!/usr/bin/env python
"""50만원씩 10종목 3년 바구니 forward 기록기. 사전등록 findings/tenbag-basket-forward-preregistration-2026-12.md (문서가 우선). 주문 없음.

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 research/strategy-lab/run_tenbag_basket_forward.py --signal 2026-12-29 --bridge [--dry-run]
  ... --signal 2027-04-30      # 정식 묶음(4월 마지막 거래일만). 같은 신호일은 두 번 기록하지 않는다
  ... --status                 # 묶음별 현재 값(판정 아님)
  ... --judge                  # 2030-05-31 전에는 거부
  ... --selftest
시세(krx-daily-ext)는 collect_krx_daily_ext.py, 재무는 quarterly-multi(11011)·fundamentals-full 을 먼저 갱신한다.
"""
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "scripts")]
import multibagger_3y_explore as mb  # noqa: E402

RECORDS = HERE / "reports" / "2026-12-tenbag-basket-forward" / "records.jsonl"
JUDGE_YEARS, JUDGE_AFTER, ALPHA, N = (2027, 2028, 2029), "2030-05-31", .025, 10
KST = timezone(timedelta(hours=9))


def panel():
    sys.path.insert(0, str(mb.LAB))
    import krx_daily_panel as kp
    dates, tick, M, _, _ = kp.build()
    keep = dates >= "2016-02-01"
    R, VAL, MC = (M[k][keep] for k in ("R", "VAL", "MCAP"))
    trade = ~np.isnan(R)
    P = np.exp(np.cumsum(np.log1p(np.clip(np.nan_to_num(kp.clean_returns(R)), -.9999, None)), 0))
    return dates[keep], tick, P, VAL, MC.astype(float), trade


def universe(pn, s, fin):
    """신호일 인덱스 s 의 무리(규칙 열 포함). multibagger_3y_explore.cohorts 와 같은 정의 — 다음 날 거래 여부만 아직 모른다."""
    dates, tick, P, VAL, MC, trade = pn
    A, B = fin
    day, ds, fy = dates[s], f"{dates[s]:%Y%m%d}", dates[s].year - 1
    f = pd.read_parquet(mb.LAB / f"data/krx-daily-ext/{day:%Y-%m}.parquet", columns=["BAS_DD", "ISU_CD", "ISU_NM", "market"])
    f = f[f.BAS_DD.astype(str) == ds]
    info = {str(a): (str(b), c) for a, b, c in zip(f.ISU_CD, f.ISU_NM, f.market)}
    v20 = np.nanmean(np.where(trade[s - 19:s + 1], VAL[s - 19:s + 1], np.nan), 0)
    w = max(0, s - 249)
    PP = np.where(trade[w:s + 1], P[w:s + 1], np.nan)
    out = []
    for j in np.flatnonzero(trade[s] & (MC[s] >= 5e10) & (MC[s] <= 1e12) & (v20 >= 1e8)):
        t = tick[j]
        n, mk = info.get(t, ("", None))
        if not t.endswith("0") or "스팩" in n or "기업인수목적" in n or n.endswith("리츠"):
            continue
        a, b = A.get((t, fy)), B.get((t, fy))
        a, b = (a if a and a[1] <= ds else None), (b if b and b[1] <= ds else None)
        hi, lo = np.nanmax(PP[:, j]), np.nanmin(PP[:, j])
        old = np.isfinite(MC[w, j]) and MC[w, j] > 0 and s - w >= 200
        out.append({"t": t, "name": n, "mk": mk, "j": j, "mcap": MC[s, j], "dd": P[s, j] / hi - 1, "pos": (P[s, j] - lo) / (hi - lo) if hi > lo else np.nan,
                    "iss": np.log(MC[s, j] / MC[w, j]) - np.log(P[s, j] / P[w, j]) if old else np.nan,
                    "g": a[2] / a[3] - 1 if a and a[3] and a[3] > 0 and a[2] > 0 else np.nan, "op": a[4] if a and a[4] is not None else np.nan,
                    "psr": MC[s, j] / a[2] if a and a[2] > 0 else np.nan, "run": mb.runway_ok(*b[2:]) if b else None})
    d = pd.DataFrame(out)
    k = d[["g", "op", "psr", "iss", "dd", "pos"]].notna().all(axis=1) & d["run"].notna()
    return mb.rules(d[k]).reset_index(drop=True), len(d)


def groups(u):
    safe, kq = u.F3 & u.F4 & u.F5, u.mk == "KOSDAQ"
    return {"Q": u.Q, "KQ_Q": u.Q & kq, "KQ_GROW": safe & u.F2 & kq, "KQ_DIP": safe & u.F1 & kq}


def draw(day, group, codes):
    return sorted(codes, key=lambda c: hashlib.sha256(f"tenbag|{day}|{group}|{c}".encode()).hexdigest())[:N]


def ttm(codes):
    """최근 4분기 합 영업이익(억)과 기준 분기 — 네이버. 못 재면 None."""
    import picks
    now, f = datetime.now(KST), picks.finances(codes)
    r = {c: picks.latest(f[c], None) if c in f else {} for c in codes}
    fresh = picks.fresh_quarter(now)
    return {c: x.get("op4") if (x.get("year") or "") >= fresh else None for c, x in r.items()}


def read():
    return [json.loads(x) for x in RECORDS.read_text(encoding="utf-8").splitlines() if x.strip()] if RECORDS.exists() else []


def snapshot(day, bridge, dry):
    pn = panel()
    dates = pn[0]
    if pd.Timestamp(day) not in dates:
        sys.exit(f"{day} 시세가 없다 — collect_krx_daily_ext.py 먼저(마지막 {dates[-1].date()})")
    s = int(dates.get_loc(pd.Timestamp(day)))
    if not bridge:
        y = pd.Timestamp(day).year
        same = dates[(dates.year == y) & (dates.month == 4)]
        if y not in JUDGE_YEARS or not len(same) or same[-1] != pd.Timestamp(day) or dates[-1] <= same[-1]:
            sys.exit("정식 묶음은 2027~2029 년 4월 마지막 거래일만(다음 거래일 시세까지 받은 뒤)")
    if any(r["signal"] == day for r in read()):
        sys.exit(f"{day} 는 이미 기록했다")
    u, n_all = universe(pn, s, mb.load_fin())
    if len(u) < 800:                       # 과거 해마다 1,030~1,401 — 재무 갱신이 덜 된 자료를 굳히지 않는다
        sys.exit(f"무리 {len(u)}종목뿐 — 재무 자료를 확인")
    g = {k: u.t[m].tolist() for k, m in groups(u).items()}
    rec = {"signal": day, "bridge": bridge, "at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"), "n_all": n_all, "U": u.t.tolist()}
    if bridge:
        op = ttm(sorted({c for v in g.values() for c in v}))
        rec["dropped_ttm"] = {k: [c for c in v if not (op[c] or 0) > 0] for k, v in g.items()}
        rec["op_ttm"] = {c: v for c, v in op.items()}
        g = {k: [c for c in v if (op[c] or 0) > 0] for k, v in g.items()}
    rec |= {"groups": g, "basket": {k: draw(day, k, v) for k, v in g.items()}}
    show = {c for v in rec["basket"].values() for c in v}
    rec["names"] = {r.t: r["name"] for _, r in u.iterrows() if r.t in show}
    if bridge:
        import picks
        rec["events"] = {c: picks.corp_events(c) for c in sorted(show)}
    print({k: len(v) for k, v in g.items()}, "U", len(u), "코스닥 U", int((u.mk == "KOSDAQ").sum()))
    for k, v in rec["basket"].items():
        print(f"\n[{k}]")
        for c in v:
            r = u[u.t == c].iloc[0]
            print(f"  {c} {r['name']} · {r.mk} · 시총 {r.mcap / 1e8:,.0f}억 · 고점 대비 {r.dd:+.0%} · 매출 {r.g:+.0%} · 시총/매출 {r.psr:.2f} · 최근 4분기 영업이익 {rec.get('op_ttm', {}).get(c)}억 · 공시 {rec.get('events', {}).get(c)}")
    if not dry:
        RECORDS.parent.mkdir(parents=True, exist_ok=True)
        with open(RECORDS, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def paths(pn, rec, codes):
    """(종목, 월 0..36) 배수. 진입 = 신호 다음 거래일 종가. 다리 묶음은 2027-01 첫 거래일."""
    dates, tick, P, _, _, trade = pn
    e = int(np.searchsorted(dates, pd.Timestamp("2027-01-01"))) if rec["bridge"] else int(dates.get_loc(pd.Timestamp(rec["signal"]))) + 1
    if e >= len(dates):
        return None
    ix = {t: j for j, t in enumerate(tick)}
    d = pd.DataFrame({"s": e - 1, "j": [ix[c] for c in codes], "y": int(rec["signal"][:4])})
    d = d[trade[e, d.j.to_numpy()]].reset_index(drop=True)          # 진입일에 거래 없는 종목은 못 산다
    last = np.where(trade.any(0), len(dates) - 1 - trade[::-1].argmax(0), -1)
    if rec["bridge"]:                                             # paths 는 신호 달을 0 으로 센다 — 1월 진입이면 12월이 0
        assert dates[e].month == 1 and dates[e - 1].month == 12
    X, _ = mb.paths(dates, P, last, d.assign(gone=False))
    return d, X, P[-1, d.j] / P[e, d.j]


def status():
    pn = panel()
    print("시세", pn[0][-1].date(), "— 진행 상황일 뿐 판정이 아니다")
    for r in read():
        for k, v in {"전체 U": r["U"], **r["groups"], **{f"{k} 10종목": b for k, b in r["basket"].items()}}.items():
            z = paths(pn, r, v)
            print(r["signal"], k, "아직 진입 전" if z is None else f"{len(z[2])}종목 평균 {z[2].mean() - 1:+.1%} · 반토막 이하 {(z[2] <= .5).mean():.1%} · 3배 이상 {(z[2] >= 3).sum()}")


def perm_p(loss, y, q, n=10000, seed=20261231):
    """해마다 U 에서 Q 와 같은 수를 뽑아 손실 종목 수를 센다. 단측 p = 뽑은 수 ≤ 실제."""
    rng, tot = np.random.default_rng(seed), np.zeros(n)
    for v in np.unique(y):
        m = y == v
        tot += rng.hypergeometric(int(loss[m].sum()), int((~loss[m]).sum()), int(q[m].sum()), n)
    return float((1 + (tot <= loss[q].sum()).sum()) / (n + 1))


def judge():
    rs = {int(r["signal"][:4]): r for r in read() if not r["bridge"]}
    today = f"{datetime.now(KST):%Y-%m-%d}"
    if today < JUDGE_AFTER or set(rs) != set(JUDGE_YEARS):
        sys.exit(f"판정 불가 — {JUDGE_AFTER} 이후 한 번. 정식 묶음 {len(rs)}/3")
    pn = panel()
    D, XS, Q = [], [], []
    for y in JUDGE_YEARS:
        d, X, _ = paths(pn, rs[y], rs[y]["U"])
        qs = set(rs[y]["groups"]["Q"])
        D.append(d), XS.append(X), Q.append(np.array([pn[1][j] in qs for j in d.j]))
    d, X, q = pd.concat(D, ignore_index=True), np.concatenate(XS), np.concatenate(Q)
    assert np.isfinite(X[:, 12]).all(), "12개월이 안 찬 묶음"
    loss, y = X[:, 12] <= .5, d.y.to_numpy()
    by = {int(v): [round(float(loss[(y == v) & q].mean()) * 100, 2), round(float(loss[y == v].mean()) * 100, 2)] for v in JUDGE_YEARS}
    p1 = perm_p(loss, y, q)
    df = (mb.calendar(d, X, pd.Series(q)) - mb.calendar(d, X, pd.Series(True, index=d.index))).loc["2027-05":"2030-04"]
    assert len(df) == 36, f"월 {len(df)}/36"
    t2, p2 = mb.nw(df)
    print("진입일 거래 없어 뺀 종목", sum(len(rs[v]["U"]) for v in JUDGE_YEARS) - len(d))
    print(json.dumps({"F1": {"p": p1, "Q_vs_U%": by, "pass": p1 <= ALPHA and all(a < b for a, b in by.values())},
                      "F2": {"diff_bp": round(df.mean() * 1e4, 1), "t": round(t2, 2), "p": p2, "pass": p2 <= ALPHA}}, ensure_ascii=False, indent=1))


def selftest():
    a = draw("2027-04-30", "Q", [f"{i:06d}" for i in range(50)])
    assert len(set(a)) == 10 and a == draw("2027-04-30", "Q", [f"{i:06d}" for i in range(49, -1, -1)]) and a != draw("2027-04-30", "KQ_Q", [f"{i:06d}" for i in range(50)])
    y = np.repeat([1, 2, 3], 1000)
    q = np.tile(np.arange(1000) < 150, 3)
    lose = np.tile(np.arange(1000) % 20 == 0, 3)
    assert perm_p(lose & ~q, y, q) < .001 and perm_p(lose, y, q) > .3
    if "--full" in sys.argv:                 # 탐색 코드의 2023 묶음을 그대로 재현하는가
        pn, fin = panel(), mb.load_fin()
        s = int(np.flatnonzero((pn[0].year == 2023) & (pn[0].month == 4))[-1])
        u, _ = universe(pn, s, fin)
        u = u[pn[5][s + 1, u.j.to_numpy()]]
        assert len(u) == 1395 and int(u.Q.sum()) == 230, (len(u), int(u.Q.sum()))
        r = {"bridge": False, "signal": f"{pn[0][s]:%Y-%m-%d}"}
        d, X, _ = paths(pn, r, u.t[u.Q].tolist())
        assert round((X[:, 12] <= .5).mean() * 100, 1) == 1.7 and round((X[:, 36].mean() - 1) * 100, 1) == 40.7
    print("selftest 통과")


if __name__ == "__main__":
    a = sys.argv
    if "--selftest" in a:
        selftest()
    elif "--judge" in a:
        judge()
    elif "--status" in a:
        status()
    elif "--signal" in a:
        snapshot(a[a.index("--signal") + 1], "--bridge" in a, "--dry-run" in a)
    else:
        print(__doc__)
