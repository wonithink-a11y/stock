#!/usr/bin/env python3
"""실적 급변·전망 공시 다음 날 사기 — E 탐색. 사전등록 findings/earnings-notice-explore-prereg-2027-01.md (결과 보고 바꾸지 않는다).

  LAB_ROOT=<자료가 있는 저장소>/research/strategy-lab python -X utf8 earnings_notice_explore.py selftest | check | run
  check 는 가격을 읽지 않는다(분류 일치율·건수). run 은 사전등록·코드 커밋 뒤 한 번만.
"""
import json
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect_dart_earnings_notices as N  # noqa: E402

OUT = HERE / "findings" / "earnings-notice-explore-results-2027-01.json"
HS, TAIL, COST, SEED = (60, 252), 756, .00335, 20270102
ERAS = {"2016~23": (2016, 2023), "2024": (2024, 2024), "2025~": (2025, 2026)}


def group(v):
    """당기·전기 값 → 'A' / 'B' / ''. 영업이익을 모르면 None."""
    if v is None or v.get("op") is None or v.get("op0") is None:
        return None
    if v["op0"] <= 0:
        return "A" if v["op"] > 0 else ""
    if v.get("rev") is None or not v.get("rev0") or v["rev0"] <= 0:
        return None
    return "B" if v["op"] >= 1.3 * v["op0"] and v["rev"] >= 1.2 * v["rev0"] else ""


def body(no):
    p = N.C.BODY / f"{no}.json"
    return json.load(open(p, encoding="utf-8")).get("text") if p.exists() else None


def panel():
    """(종목, 연도) → 당기·전기 매출·영업이익 (연간 보고서, 연결 우선)."""
    P = {}
    for l in open(N.LAB / "data/quarterly-multi/quarterly-multi-panel-11011.jsonl", encoding="utf-8"):
        r = json.loads(l)
        rv, op, k = r.get("revenue") or {}, r.get("op_income") or {}, (r["ticker"], r["year"])
        q = 0 if r["fsDiv"] == "CFS" else 1
        if rv.get("cur") is not None and (k not in P or q < P[k][0]):
            P[k] = (q, {"rev": rv["cur"], "rev0": rv.get("prev"), "op": op.get("cur"), "op0": op.get("prev")})
    return {k: v[1] for k, v in P.items()}


def events():
    P, L, cnt = panel(), N.listing(), Counter()
    out, seen, alld = [], set(), defaultdict(list)
    for r in sorted(L, key=lambda r: (r["filed"], r["no"])):
        f = r["filed"]
        y = f // 10000
        alld[r["t"]].append(date(y, f // 100 % 100, f % 100))
        if (r["k"], r["t"], y) in seen:
            cnt["같은 해 중복"] += 1
            continue
        if r["k"] == "P":
            v = P.get((r["t"], y - 1)) if f // 100 % 100 <= 4 else None
            if group(v) is None:
                b = body(r["no"])
                v = N.parse_p(b) if b else None
            g = group(v)
            if g is None:
                cnt["손익 숫자 없음"] += 1
                continue
        else:
            b = body(r["no"])
            d = N.parse_g(b) if b else {"full": False, "rev": None}
            if not d["full"] or d["rev"] is None or int(d["end"].replace("-", "")) < f:
                cnt["전망 숫자·1년 기간 없음"] += 1
                continue
            base = (P.get((r["t"], int(d["end"][:4]) - 1)) or {}).get("rev")
            if not base or base <= 0:
                cnt["전망 직전 매출 없음"] += 1
                continue
            g = "C" if d["rev"] >= 1.2 * base else ""
        seen.add((r["k"], r["t"], y))
        cnt[r["k"] + (g or "-")] += 1
        if g:
            out.append({"t": r["t"], "filed": f, "g3": g, "src": r["src"]})
    return pd.DataFrame(out), alld, cnt


def check():
    import random
    P = panel()
    rows = random.Random(SEED).sample([r for r in N.listing() if r["k"] == "P"], 300)
    c, bad = Counter(), []
    for r in rows:
        if r["filed"] // 100 % 100 > 4:
            continue
        a, b = group(P.get((r["t"], r["filed"] // 10000 - 1))), group(N.parse_p(body(r["no"]) or ""))
        c["본문 못 읽음" if b is None else "패널 없음" if a is None else "일치" if a == b else "다름"] += 1
        if a is not None and b is not None and a != b:
            bad.append((r["t"], r["filed"], a, b))
    rate = c["일치"] / (c["일치"] + c["다름"])
    print(dict(c), f"일치율 {rate:.1%} (기준 95%)", bad[:10])
    ev, _, cnt = events()
    print(dict(cnt))
    print(ev.groupby([ev.filed // 10000, "g3"]).size().unstack().to_string())
    return rate


def year_test(x, y):
    """연도 평균의 (평균, 단측 p, 연도별). 5건 미만인 해 제외."""
    from scipy import stats
    s = pd.Series(np.asarray(x, float)).groupby(np.asarray(y)).agg(["mean", "size"])
    m = s[s["size"] >= 5]["mean"]
    if len(m) < 5:
        return float("nan"), 1.0, m
    return float(m.mean()), float(stats.t.sf(m.mean() / (m.std(ddof=1) / np.sqrt(len(m))), len(m) - 1)), m


def tail(arr, delisted, t, d0):
    """신호일 다음 시가 → 756거래일 (최고 배수, 끝 배수). 안 찼고 폐지도 아니면 None."""
    a = arr.get(t)
    i = int(a[0].searchsorted(d0, side="right"))
    if i >= len(a[0]) or (i + TAIL > len(a[0]) and t not in delisted):
        return None
    c = a[2][i:i + TAIL] / a[1][i]
    return float(c.max()), float(c[-1])


def rates(x):
    x = np.array([v for v in x if v is not None])
    return None if not len(x) else {"n": len(x), "peak3": float((x[:, 0] >= 3).mean()), "peak5": float((x[:, 0] >= 5).mean()),
                                    "peak10": float((x[:, 0] >= 10).mean()), "loss70": float((x[:, 1] <= .3).mean()), "mean": float(x[:, 1].mean() - 1), "median": float(np.median(x[:, 1]) - 1)}


def tails(ev, d, arr, delisted, alld):
    """사건과 대조(같은 칸 최대 5종목)의 3년 꼬리."""
    rng, el = np.random.default_rng(SEED), d[d.elig]
    row = {(t, i): (a, b) for t, i, a, b in zip(el.t, el.di, el.dv3, el.rq5)}
    need = set(ev.dstar)
    key = defaultdict(list)
    for t, i, a, b in zip(el.t, el.di, el.dv3, el.rq5):
        if i in need:
            key[(i, a, b)].append(t)
    E, Ctl = [], []
    for t, i in zip(ev.t, ev.dstar):
        x = tail(arr, delisted, t, i)
        if x is None:
            continue
        d0 = date(i // 10000, i // 100 % 100, i % 100)
        pool = [q for q in key[(i, *row[(t, i)])] if q != t and not any(0 <= (d0 - e).days < 60 for e in alld.get(q, ()))]
        if len(pool) < 3:
            continue
        E.append(x)
        Ctl += [tail(arr, delisted, q, i) for q in rng.choice(pool, min(5, len(pool)), replace=False)]
    return {"event": rates(E), "control": rates(Ctl)}


def run():
    for p in (Path(__file__), HERE / "collect_dart_earnings_notices.py", HERE / "findings/earnings-notice-explore-prereg-2027-01.md"):
        rel = str(Path(p).resolve())
        if subprocess.run(["git", "ls-files", "--error-unmatch", rel], cwd=HERE, capture_output=True).returncode or \
                subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel], cwd=HERE).returncode:
            sys.exit(f"{Path(p).name} 커밋 전이거나 수정 중")
    if OUT.exists():
        sys.exit("이미 연 결과")
    if check() < .95:
        sys.exit("분류 일치율 미달 — 실행하지 않는다")
    import disclosure_score_ab as ab
    import order_contract_size as oc
    from decline_revgrowth_explore import semi_set
    from trials import bh_with_prior, count

    class Every:
        def __contains__(self, _):
            return True
    ab.REPO = N.LAB.parents[1]
    d, arr, delisted = ab.load_panel_a(Every())
    ev, alld, cnt = events()
    last = int(d.di.max())
    print("패널", len(d), "종목", len(arr), "끝", last, flush=True)
    semi, prior = semi_set(), count("kr")
    res = {"end": last, "counts": dict(cnt), "cells": {}, "tails": {}, "excluded": {}}
    ret20 = {(t, i): r for t, i, r, e in zip(d.t, d.di, d.ret20, d.elig) if e}
    for g in "ABC":
        e = ev[ev.g3 == g].reset_index(drop=True)
        for h in HS:
            r, c = oc.matched_info(e, d, arr, delisted, alld, h, seed=SEED)
            x = e.join(r, how="inner")
            m, p, ym = year_test(x["info"], x.entry_year)
            b = ym.to_numpy()[np.random.default_rng(SEED).integers(0, max(len(ym), 1), (10000, max(len(ym), 1)))].mean(1) if len(ym) else [np.nan]
            f = lambda q: None if not len(q) else float(q["info"].mean())  # noqa: E731
            res["cells"][f"{g}{h}"] = {
                "n": len(x), "years": len(ym), "info": m, "net": m - COST, "p": p, "ci": [float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))],
                "gross": float(x.g.mean()), "gross_median": float(x.g.median()), "wins": float((ym > 0).mean()), "by_year": {int(k): round(float(v), 4) for k, v in ym.items()},
                "eras": {k: f(x[x.entry_year.between(*v)]) for k, v in ERAS.items()}, "era_n": {k: int(x.entry_year.between(*v).sum()) for k, v in ERAS.items()},
                "ex_semi": f(x[~x.t.isin(semi)]), "listed_only": f(x[x.src == "dart"]), "excluded": c}
        ds = [int(arr[t][0][k]) if t in arr and (k := int(arr[t][0].searchsorted(f, side="right")) - 1) >= 0 else 0 for t, f in zip(e.t, e.filed)]
        e["dstar"] = ds
        e = e[[(t, i) in ret20 for t, i in zip(e.t, e.dstar)]]
        res["tails"][g] = tails(e, d, arr, delisted, alld) | {"ret20_before": float(np.mean([ret20[(t, i)] for t, i in zip(e.t, e.dstar)]))}
    k = list(res["cells"])
    adj, ok, m = bh_with_prior([res["cells"][c]["p"] for c in k], prior=prior)
    for c, a, o in zip(k, adj, ok):
        v = res["cells"][c]
        v |= {"bh_p": float(a), "pass": bool(o and v["net"] > 0),
              "forward_candidate": bool(v["net"] > 0 and v["p"] <= .05 and v["wins"] >= .7 and all(x is not None and x > 0 for x in v["eras"].values()))}
    res |= {"family": m, "verdict": "탐색 통과" if any(v["pass"] for v in res["cells"].values()) else "REJECT"}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


def selftest():
    assert group({"op": 1, "op0": -1}) == "A" and group({"op": -1, "op0": -3}) == "" and group({"op": None, "op0": 1}) is None
    assert group({"op": 13, "op0": 10, "rev": 120, "rev0": 100}) == "B" and group({"op": 13, "op0": 10, "rev": 119, "rev0": 100}) == ""
    assert group({"op": 13, "op0": 10, "rev": 120, "rev0": None}) is None
    m, p, ym = year_test([.1, .2, .1, .2, .1] * 6, np.repeat(range(2016, 2022), 5))
    assert abs(m - .14) < 1e-9 and p < .01 and len(ym) == 6
    assert year_test([.1] * 4 + [.2] * 5, [1] * 4 + [2] * 5)[1] == 1.0
    a = {"X": (np.arange(1000), np.ones(1000), np.r_[np.ones(500), np.full(500, 4.)])}
    assert tail(a, set(), "X", 0) == (4.0, 4.0) and tail(a, set(), "X", 600) is None and tail(a, {"X"}, "X", 600) == (4.0, 4.0)
    N.selftest()
    print("selftest 통과")


if __name__ == "__main__":
    {"selftest": selftest, "check": check, "run": run}[sys.argv[1]]()
