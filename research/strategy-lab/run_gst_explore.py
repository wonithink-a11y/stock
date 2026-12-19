#!/usr/bin/env python3
"""슬기식 G→S→T 점수 과거 탐색(E 레인) — 사전등록 findings/gst-score-explore-prereg-2026-12.md 의 코드.

    python research/strategy-lab/run_gst_explore.py --dry-run   # 한 달 신호의 건수만(수익 계산 안 함)
    python research/strategy-lab/run_gst_explore.py             # 전체 실행 -> reports/2026-12-gst-explore/

G 합성·PIT·수익 계산은 run_quality_forward.py(해시 a7ca0a2c37)를 그대로 부른다(재구현 없음).
PBR 은 reports/2026-08-21-a5-valuation-precheck/valuation-panel.jsonl (null 은 결측, 기본값 없음).
상수(0.5·30·60·33.5bp)는 사전등록 값이다 — 결과를 보고 바꾸지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_quality_forward as q  # noqa: E402
import trials  # noqa: E402

PANEL = HERE / "reports" / "2026-08-21-a5-valuation-precheck" / "valuation-panel.jsonl"
OUT = HERE / "reports" / "2026-12-gst-explore"
G_FRAC, TOP_N, KEEP_RANK, COST_RT = 0.5, 30, 60, 0.00335
START = "2016-01"
SUB_START = "2016-04"          # 기록 전용: 2016-01~03 은 FY2015 공시 전이라 모집단이 작다(참고 계산과 같은 이유)
PERIODS = {"2016~23": ("2016-01", "2023-12"), "2024": ("2024-01", "2024-12"), "2025~": ("2025-01", "2099-12")}
Q_BH, SAMPLE = 0.10, "kr"
DEF = "gst-explore: pop=quality pop(>=2of3) & pbr>0; G=top floor(0.5n) comp; S=pbr asc; GS30,S30,GST30(keep rank<=60); cost 33.5bp x new/30 cell only"
DEF_HASH = hashlib.sha256(DEF.encode()).hexdigest()[:10]


def load_pbr():
    out = {}
    with open(PANEL, encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if d.get("pbr") is not None and d["pbr"] > 0:
                out.setdefault(d["asOf"], {})[d["ticker"]] = float(d["pbr"])
    return out


def order(keys, key):
    return sorted(keys, key=lambda t: (key[t], t))


def build_cells(sig, pbr, prev_gst):
    """신호 s 의 모집단·셀 구성. 수익은 읽지 않는다."""
    comp = {p[0]: p[4] for p in sig["pop"] if p[0] in pbr}
    n = len(comp)
    n_g = math.floor(G_FRAC * n)
    by_comp = order(comp, {t: -round(comp[t], 9) for t in comp})
    gpass = set(by_comp[:n_g])
    s_rank = order(comp, pbr)                                   # 모집단 PBR 오름차순
    gs_rank = [t for t in s_rank if t in gpass]                 # G 통과 안에서 PBR 오름차순
    s30, gs30 = s_rank[:TOP_N], gs_rank[:TOP_N]
    pos = {t: i + 1 for i, t in enumerate(gs_rank)}
    keep = [t for t in (prev_gst or []) if pos.get(t, 10 ** 9) <= KEEP_RANK]
    gst = keep + [t for t in gs_rank if t not in set(keep)][: TOP_N - len(keep)]
    return {"pop": list(comp), "n": n, "n_g": n_g, "s30": s30, "gs30": gs30, "gst30": gst,
            "n_scored_g": len(sig["pop"]), "comp": comp}


def rep(cur, prev):
    return 0.0 if prev is None or not cur else len(set(cur) - set(prev)) / len(cur)


def main():
    dry = "--dry-run" in sys.argv
    trading_days, month_first = q.load_calendar()
    C, V = q.load_prices(2015)
    a3 = q.load_a3()
    semi = q.semi_set()
    pbr_all = load_pbr()
    months = [m for m in sorted(month_first) if m >= START and month_first[m] in pbr_all]
    miss = [m for m in sorted(month_first) if START <= m <= max(pbr_all)[:7] and month_first[m] not in pbr_all]
    print(f"신호 달 {len(months)}개 ({months[0]} ~ {months[-1]}), 패널 asOf 불일치 달 {len(miss)}: {miss[:5]}")
    allm = sorted(month_first)
    rows, prev = [], None
    for m in months:
        s = month_first[m]
        nxt = allm[allm.index(m) + 1] if allm.index(m) + 1 < len(allm) else None
        if nxt is None or not (q.date_ready(C, s) and q.date_ready(C, month_first[nxt])):
            break
        sig = q.build_signal(s, C, V, a3)
        c = build_cells(sig, pbr_all[s], prev["gst30"] if prev else None)
        if dry:
            print(f"{m}: G채점 {c['n_scored_g']} -> PBR 포함 {c['n']} · G통과 {c['n_g']} · GS30 {len(c['gs30'])} · S30 {len(c['s30'])} · GST30 {len(c['gst30'])}")
            return
        exit_ = month_first[nxt]
        entry = trading_days[trading_days.index(s) + 1]
        ret, flags = q.stock_returns(C, c["pop"], entry, exit_)
        r = pd.Series(ret)
        bench = float(r.mean())
        keep_x = [t for t in c["pop"] if t not in semi]
        bx = float(r[keep_x].mean())
        g = {k: float(r[c[k]].mean()) for k in ("s30", "gs30", "gst30")}
        gx = {k: (float(r[[t for t in c[k] if t not in semi]].mean()) if any(t not in semi for t in c[k]) else np.nan) for k in g}
        rp = {k: rep(c[k], prev[k] if prev else None) for k in g}
        pb = pd.Series({t: pbr_all[s][t] for t in c["pop"]})
        rows.append({
            "month": m, "signal": s, "n_scored_g": c["n_scored_g"], "n_pop": c["n"], "n_g": c["n_g"], "n_gs30": len(c["gs30"]),
            "bench": bench, "s30": g["s30"], "gs30": g["gs30"], "gst30": g["gst30"],
            "gs_rep": rp["gs30"], "s_rep": rp["s30"], "gst_rep": rp["gst30"],
            "d1_gross": g["gs30"] - g["s30"], "d1_net": g["gs30"] - g["s30"] - rp["gs30"] * q.COST_RT,
            "d2_gross": g["gst30"] - bench, "d2_net": g["gst30"] - bench - rp["gst30"] * q.COST_RT,
            "gs_ex": g["gs30"] - bench, "s_ex": g["s30"] - bench, "t_effect": g["gs30"] - g["gst30"],
            "d1_xsemi": gx["gs30"] - gx["s30"], "d2_xsemi": gx["gst30"] - bx,
            "ic_pbr": float((-pb).rank().corr(r[pb.index].rank())),
            "semi_gst": sum(t in semi for t in c["gst30"]), "lastAvail": flags["lastAvail"], "noPrice": flags["noPrice"],
        })
        prev = c
    df = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT / "monthly.csv", index=False, float_format="%.6f")
    summ = {"def": DEF_HASH, "months": len(df), "first": rows[0]["signal"], "last": rows[-1]["signal"],
            "panel_asof_mismatch": miss, "pop_median": float(df.n_pop.median()),
            "pbr_cover_of_gscored_mean": float((df.n_pop / df.n_scored_g).mean()),
            "lastAvail_total": int(df.lastAvail.sum()), "noPrice_total": int(df.noPrice.sum())}
    prior = trials.count(SAMPLE)
    cells = {"D1": "d1", "D2": "d2"}
    pv = []
    for name, k in cells.items():
        mean_n, t_n, p_n = q.t_one_sided(df[f"{k}_net"])
        mean_g, t_g, p_g = q.t_one_sided(df[f"{k}_gross"])
        rp_mean = float(df["gs_rep" if k == "d1" else "gst_rep"].mean())
        summ[name] = {"gross": {"mean": mean_g, "t": t_g, "p": p_g}, "net": {"mean": mean_n, "t": t_n, "p": p_n},
                      "rep_mean": rp_mean, "breakeven_rt_bp": mean_g / rp_mean * 1e4 if rp_mean > 0 else None}
        pv.append(p_n)
    adj, ok, m_fam = trials.bh_with_prior(pv, SAMPLE, Q_BH, prior)
    for (name, _), a, o in zip(cells.items(), adj, ok):
        summ[name]["bh_adj_p"], summ[name]["bh_pass"] = a, bool(o and summ[name]["net"]["mean"] > 0)
    summ["bh_family"], summ["prior_kr"] = m_fam, prior

    def per(d):
        o = {}
        for pn, (a, b) in PERIODS.items():
            x = d[(d.month >= a) & (d.month <= b)]
            o[pn] = {"months": int(len(x))}
            for col in ("d1_gross", "d1_net", "d2_gross", "d2_net", "gs_ex", "s_ex", "t_effect", "d1_xsemi", "d2_xsemi", "ic_pbr"):
                mm, tt, _ = q.t_one_sided(x[col].dropna())
                o[pn][col] = {"mean": mm, "t": tt}
        return o

    summ["periods"] = per(df)
    sub = df[df.month >= SUB_START]
    summ["sub_2016_04"] = {"months": int(len(sub)), "note": "기록 전용 — 판정은 전 구간",
                           "D1_net": dict(zip(("mean", "t", "p"), q.t_one_sided(sub["d1_net"]))),
                           "D2_net": dict(zip(("mean", "t", "p"), q.t_one_sided(sub["d2_net"])))}
    (OUT / "summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"완료 {len(df)}달 -> {OUT}")


if __name__ == "__main__":
    main()
