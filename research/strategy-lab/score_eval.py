#!/usr/bin/env python3
"""점수체계 평가 계약 E1 공용 평가 도구 (KR, A5 PIT 패널, 지평 d20). 계약: findings/score-evaluation-contract-preregistration-2026-12.md (문서가 우선).

이 파일은 *도구*다. 모델 목록·검정 칸·K 가산은 각 평가의 사전등록이 정하고, 이 도구는 바꾸지 않는다.
    python research/strategy-lab/score_eval.py --selftest                 # 합성 데이터만, 저장소 데이터 안 읽음
    python research/strategy-lab/score_eval.py --models M0,M1,M2          # 실제 평가 — 사전등록 동결 커밋 뒤에만(칸 수 = 사전등록)
    python research/strategy-lab/score_eval.py --models M0,M1 --sens      # + 폐지(EXIT) 결측 민감도(0/-50/-100%)
실제 평가 뒤 사람이 할 일: `trials.py log --sample kr --lane E --cells <칸 수>` · findings 결과 파일 작성(표준 열·reason 첫머리 '신호/경제성').

계약 §2 모집단(null 산출과 같은 필터)에서만 잰다. 영분포 json 의 모집단 행 수가 다르면 중단한다(패널이 바뀌면 영분포를 새로 만든다).
구현 세부(계약에 없는 것): 반도체 제외 줄·유동성(dv20) 진단은 분류·가격 파일이 이 도구에 연결돼 있지 않아 '미산출'로 표시한다(통과로 간주하지 않음).
"""
import argparse, glob, gzip, hashlib, json, math, sys
from pathlib import Path
import numpy as np
from scipy.stats import rankdata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score_eval_null as N                      # PANEL·SEGS·TOPN·LAG·MINN·nw_t 재사용(문턱 산출과 같은 정의)
import run_score_candidates_shadow as S          # raw_axes·model_score 재사용(점수 후보 정의와 같은 값)

COSTS = (0.0015, 0.0030, 0.0050)                 # 15/30/50bp, 1차 = 30bp
SCEN = (0.0, -0.5, -1.0)                         # EXIT 결측 민감도
METRICS = ("ic", "top20", "q5q1", "trend")
NULL_JSON = N.OUT / "null-thresholds.json"
PERIODS = {"2016~23": ("", "2023-12-31"), "2024": ("2023-12-31", "2024-12-31"), "2025~": ("2024-12-31", "9999")}


def load_rows(include_exit=False):
    """날짜 -> [(ticker, fin, c(dict 3축), fwd 또는 None)] — 계약 §2 필터. include_exit 이면 EXIT 행(fwd=None)도 포함."""
    by, tot, kept = {}, 0, 0
    h = hashlib.sha256()
    for f in sorted(glob.glob(str(N.PANEL / "*.jsonl.gz"))):
        h.update(Path(f).read_bytes())
        for line in gzip.open(f, "rt", encoding="utf-8"):
            r = json.loads(line)
            if "_meta" in r:
                continue
            tot += 1
            c = r.get("c") or {}
            st = (r.get("fwdStatus") or {}).get("d20")
            ok = st == "OK" and (r.get("fwd") or {}).get("d20") is not None
            if not (r.get("listingStatus") in ("ACTIVE", "DELISTED") and r.get("tradingState") == "NORMAL" and r.get("fin") is not None and c.get("valuation") is not None
                    and c.get("technical") is not None and (ok or (include_exit and st == "EXIT"))):
                continue
            if ok:
                kept += 1                                                          # 영분포와 같은 기준: 날짜당 ≥30 필터 전, OK 행만
            by.setdefault(r["d"], []).append((r["t"], r["fin"], {k: c.get(k) for k in ("fundamental", "valuation", "technical")},
                                              r["fwd"]["d20"] if ok else None))
    return {d: v for d, v in by.items() if sum(1 for x in v if x[3] is not None) >= N.MINN}, tot, h.hexdigest(), kept


def model_fns():
    d = json.loads((HERE / "reports" / "2026-10-score-candidates-shadow" / "candidate-models.v1.json").read_text(encoding="utf-8"))
    aw = d["axisWeights"]
    return {m["id"]: (lambda t, fin, c, m=m: S.model_score(m, fin, S.raw_axes(c, aw))) for m in d["models"]}


def per_date(rows, fn, scen=None):
    """한 날짜 -> dict(ic, top20, q5q1, trend, top, n). rows: (t, fin, c, fwd). scen 이 있으면 fwd None(EXIT) 행의 수익을 scen 으로 채워 상위 20 에 포함."""
    sc = [(t, fn(t, fin, c), f) for t, fin, c, f in rows]
    sc = [(t, s, f) for t, s, f in sc if s is not None and (f is not None or scen is not None)]
    if len(sc) < N.MINN:
        return None
    sc.sort(key=lambda x: (-round(x[1], 6), x[0]))                          # 점수 내림차순, 동점 티커 오름차순
    f = np.array([x[2] if x[2] is not None else scen for x in sc], dtype=float)
    n = len(sc); pop = np.mean([x[2] for x in sc if x[2] is not None])      # 벤치마크 = 적격 등가중(결측 제외)
    rk = np.arange(n, 0, -1, dtype=float)                                   # 순위 점수(상위가 큼) — 정렬 위치 기반
    out = dict(n=n, top=[x[0] for x in sc[:N.TOPN]], top20=float(f[:N.TOPN].mean() - pop))
    q = (np.arange(n) * 5) // n                                             # 0 = 최상위 분위
    qm = np.array([f[q == k].mean() - pop for k in range(5)])               # 인덱스 0 = 최상위
    out["q5q1"] = float(qm[0] - qm[4]); out["trend"] = float(qm @ np.array([2, 1, 0, -1, -2.0]) / 10.0)
    fr = rankdata(f); out["ic"] = float(np.corrcoef(rk, fr)[0, 1]) if scen is None else float("nan")
    return out


def series(by, fn, scen=None):
    ds, vals, tops = [], [], []
    for d in sorted(by):
        r = per_date(by[d], fn, scen)
        if r:
            ds.append(d); vals.append(r); tops.append(set(r["top"]))
    turn = [1 - len(a & b) / N.TOPN for a, b in zip(tops[1:], tops[:-1])]
    return ds, {m: np.array([v[m] for v in vals]) for m in METRICS}, float(np.mean(turn)) if turn else float("nan")


def diff(sa, sb):
    return {m: sa[m] - sb[m] for m in METRICS}


def seg_stats(ds, S_, seg):
    a, b = N.SEGS[seg]; idx = [i for i, d in enumerate(ds) if a < d <= b]
    out = {}
    for m in METRICS:
        x = S_[m][idx]; out[m] = (float(x.mean()), float(N.nw_t(x[None, :])[0]), len(idx)) if len(idx) >= 10 else (None, None, len(idx))
    return out


def boot_ci(x, reps=1000, seed=N.SEED, block=4):
    rng = np.random.default_rng(seed); n = len(x); nb = max(n // block, 1)
    st = rng.integers(0, max(n - block, 1), size=(reps, nb))
    m = np.array([np.concatenate([x[s:s + block] for s in row]).mean() for row in st])
    return float(np.percentile(m, 5)), float(np.percentile(m, 95))


def pval(t):
    return 0.5 * math.erfc(t / math.sqrt(2)) if t is not None else 1.0


def gates(ds, S_, null, kind):
    """계약 §5 항목 게이트. kind='model'(영분포 문턱 적용) / 'diff'(문턱 동일 적용, 차이 시계열). 반환 dict."""
    st = {seg: seg_stats(ds, S_, seg) for seg in N.SEGS}
    g = {}
    for m in METRICS:
        mean, t, _ = st["ALL"][m]
        nl = null["segments"]
        sig = (mean is not None and mean > nl["ALL"][m]["mean_p95"] and t > nl["ALL"][m]["t_p95"]
               and all(st[s][m][0] is not None and st[s][m][0] > 0 for s in ("TRAIN", "VALID", "TEST"))
               and st["TEST"][m][0] > nl["TEST"][m]["mean_p95"])
        g[m] = dict(mean=mean, t=t, sig=bool(sig), p=pval(t))
    per = {}
    for name, (a, b) in PERIODS.items():
        idx = [i for i, d in enumerate(ds) if a < d <= b]
        per[name] = float(S_["top20"][idx].mean()) if idx else None
    g["periodSameSign"] = all(v is not None for v in per.values()) and (all(v > 0 for v in per.values()) or all(v < 0 for v in per.values()))
    g["periods"] = per
    g["net"] = {f"{int(c*1e4)}bp": g["top20"]["mean"] - c for c in COSTS}
    return g, st


def verdict(g, bh_pass):
    """계약 §5 종합 매핑. ROBUST 는 독립 표본(C) 재현이 필요해 이 도구는 부여하지 않는다."""
    ok = {m: g[m]["sig"] and bh_pass.get(m, False) for m in METRICS}
    if not ok["ic"]:
        return "REJECT"
    if ok["q5q1"] and ok["trend"] and ok["top20"] and g["periodSameSign"]:
        return "ECONOMIC" if g["net"]["30bp"] > 0 else "INFORMATION"
    return "INFORMATION"


def evaluate(by, fns, null, pairs, prior):
    res, allp, keys = {}, [], []
    for name, fn in fns.items():
        ds, S_, turn = series(by, fn); g, st = gates(ds, S_, null, "model")
        res[name] = dict(g=g, st=st, turn=turn, ci=boot_ci(S_["top20"]), ds=ds, S=S_)
    for a, b in pairs:
        ds = res[a]["ds"]; d_ = diff(res[a]["S"], res[b]["S"]); g, st = gates(ds, d_, null, "diff")
        res[f"{a}-{b}"] = dict(g=g, st=st, turn=None, ci=boot_ci(d_["top20"]), ds=ds, S=d_)
    for k, r in res.items():
        for m in METRICS:
            allp.append(r["g"][m]["p"]); keys.append((k, m))
    from trials import bh_with_prior
    adj, passed, mfam = bh_with_prior(allp, "kr" if prior is None else None, 0.10, prior)
    bh = {}
    for (k, m), a, p in zip(keys, adj, passed):
        bh.setdefault(k, {})[m] = p
        res[k]["g"][m]["bh_adj"] = a
    for k, r in res.items():
        r["verdict"] = verdict(r["g"], bh[k])
    return res, mfam


def report(res, mfam, tot, pop, sha):
    print(f"패널 sha256 {sha[:16]}… · 패널 행 {tot:,} → 모집단 {pop:,}({pop/tot:.1%}) · BH 가족 크기 {mfam}(이번 칸 + 누적 K)")
    for k, r in res.items():
        g = r["g"]; print(f"\n[{k}] 판정 {r['verdict']} · 회전율(상위20 교체율) {r['turn'] if r['turn'] is None else round(r['turn'],3)}")
        for m in METRICS:
            x = g[m]; print(f"  {m:6s} 평균 {x['mean']:+.5f} t {x['t']:+.2f} 신호게이트 {x['sig']} BH조정p {x.get('bh_adj',1):.4f}")
        print(f"  top20 순초과(20일) 15/30/50bp: " + " / ".join(f"{v*1e4:+.1f}bp" for v in g["net"].values()) + f" · 부트스트랩 90% 구간 gross [{r['ci'][0]*1e4:+.1f},{r['ci'][1]*1e4:+.1f}]bp")
        print(f"  시기 세 칸 top20 평균: " + ", ".join(f"{p} {v*1e4:+.1f}bp" for p, v in g["periods"].items() if v is not None) + f" · 부호 일치 {g['periodSameSign']}")
    print("\n미산출(연결 안 됨): 반도체 제외 줄 · dv20 유동성 진단 — 결과 파일에 '미산출'로 적을 것(통과 아님)")


def selftest():
    rng = np.random.default_rng(1)
    def synth(strength, ndates=60, n=200):
        by = {}
        for i in range(ndates):
            d = f"{2017 + i // 12}-{i % 12 + 1:02d}-15"
            z = rng.normal(size=n); fwd = strength * z * 0.05 + rng.normal(0, 0.08, n)
            by[d] = [(f"{j:06d}", float(z[j]), {"fundamental": None, "valuation": 25.0, "technical": 10.0}, float(fwd[j])) for j in range(n)]
        return by
    fn = {"A": lambda t, fin, c: fin}
    strong, rand = synth(1.0), synth(0.0)
    ds, Sg, _ = series(strong, fn["A"]); ds2, Sr, _ = series(rand, fn["A"])
    assert Sg["ic"].mean() > 0.3 and Sg["top20"].mean() > 0.04 and Sg["trend"].mean() > 0   # 강한 신호
    assert abs(Sr["ic"].mean()) < 0.05                                                       # 난수 신호
    assert all(abs(v) < 1e-12 for v in diff(Sg, Sg)["ic"])                                  # 같은 모델의 차이 = 0
    # 동점은 티커 오름차순
    tie = {"2020-01-01": [(f"{j:06d}", 1.0, {"valuation": 1.0, "technical": 1.0}, 0.01 * j) for j in range(40)]}
    assert per_date(tie["2020-01-01"], lambda t, fin, c: fin)["top"][0] == "000000"
    # EXIT 민감도: 결측 행을 상위에 넣으면 -100% 가정에서 top20 이 낮아진다
    ex = [(f"{j:06d}", 100.0 - j, {"valuation": 1, "technical": 1}, 0.02 if j > 0 else None) for j in range(60)]
    a, b = per_date(ex, lambda t, fin, c: fin, 0.0)["top20"], per_date(ex, lambda t, fin, c: fin, -1.0)["top20"]
    assert b < a - 0.03
    # 게이트·판정: 가짜 영분포(낮은 문턱)로 강한 신호 = ECONOMIC, 난수 = REJECT
    seg = {k: {m: {"mean_p95": 0.001, "t_p95": 1.7} for m in METRICS} for k in N.SEGS}
    null = {"segments": seg}
    # 합성 날짜가 구간(TRAIN~TEST)에 걸치도록 날짜 범위를 늘려 평가
    big = {}
    for i, (d, v) in enumerate(synth(1.0, ndates=100).items()):
        big[f"{2017 + i // 12}-{i % 12 + 1:02d}-15"] = v
    res, m = evaluate(big, fn, null, [], prior=0)
    assert res["A"]["verdict"] in ("ECONOMIC", "INFORMATION") and res["A"]["g"]["ic"]["sig"], res["A"]["g"]["ic"]
    bigr = {f"{2017 + i // 12}-{i % 12 + 1:02d}-15": v for i, v in enumerate(synth(0.0, ndates=100).values())}
    resr, _ = evaluate(bigr, fn, null, [], prior=0)
    assert resr["A"]["verdict"] in ("REJECT", "INFORMATION")
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true"); ap.add_argument("--models", default="M0,M1,M2"); ap.add_argument("--sens", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit()
    null = json.loads(NULL_JSON.read_text(encoding="utf-8"))
    by, tot, sha, pop = load_rows()
    if pop != null["population"] or tot != null["panelRows"]:
        sys.exit(f"중단: 패널/모집단이 영분포와 다르다(모집단 {pop:,} ≠ 영분포 {null['population']:,}). 영분포를 새로 산출·동결한 뒤 다시.")
    mf = model_fns(); names = a.models.split(",")
    fns = {n: mf[n] for n in names}
    pairs = [(n, names[0]) for n in names[1:]]
    res, mfam = evaluate(by, fns, null, pairs, None)
    report(res, mfam, tot, pop, sha)
    if a.sens:
        byx = load_rows(include_exit=True)[0]
        print("\n[EXIT 결측 민감도] 상위20 순초과(20일) — 시나리오 0 / -50% / -100%")
        for n in names:
            print(" ", n, " / ".join(f"{np.mean(series(byx, fns[n], s)[1]['top20'])*1e4:+.1f}bp" for s in SCEN))
