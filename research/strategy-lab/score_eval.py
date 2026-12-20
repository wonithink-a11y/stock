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


def quintile_of_rank(r, n):
    """오름차순 순위 r(0=최저) → 분위 0~4(4=최상위). score_eval_null.null_series 의 `q = (r * 5) // n` 과 같은 식(동결본, 보정·반올림 없음)."""
    return (np.asarray(r) * 5) // n


def per_date(rows, fn, scen=None):
    """한 날짜 -> dict(ic, top20, q5q1, trend, top{티커:편입비중}, n). rows: (t, fin, c, fwd). scen 이 있으면 fwd None(EXIT) 행의 수익을 scen 으로 채움.
    동점(점수 6자리 반올림 기준)은 무작위로 깼을 때의 기댓값으로 처리한다: 동점 묶음의 위치 구간과 버킷(상위 20·분위)의 겹침 비율만큼 편입(명세 §4). 영분포의 난수 순위와 같은 의미."""
    sc = [(t, fn(t, fin, c), f) for t, fin, c, f in rows]
    sc = [(t, round(s_, 6), f) for t, s_, f in sc if s_ is not None and (f is not None or scen is not None)]
    if len(sc) < N.MINN:
        return None
    if len({x[0] for x in sc}) != len(sc):
        raise SystemExit("중단: 한 날짜에 티커 중복 — 패널 확인 필요")
    sc.sort(key=lambda x: (-x[1], x[0]))                                    # 점수 내림차순(동점 안의 순서는 의미 없음 — 아래서 균등 처리)
    n = len(sc); sv = np.array([x[1] for x in sc]); f = np.array([x[2] if x[2] is not None else scen for x in sc], dtype=float)
    pop = np.mean([x[2] for x in sc if x[2] is not None])                  # 벤치마크 = 적격 등가중(결측 제외)
    brk = np.flatnonzero(np.diff(sv) != 0) + 1
    gs = np.zeros(n, dtype=int); ge = np.full(n, n, dtype=int)             # 각 위치가 속한 동점 묶음 [gs, ge)
    for a, b in zip(np.r_[0, brk], np.r_[brk, n]):
        gs[a:b] = a; ge[a:b] = b

    def weights(lo, hi):                                                    # 위치 구간 [lo,hi) 에 대한 기대 편입 비중(0~1)
        return np.maximum(0, np.minimum(hi, ge) - np.maximum(lo, gs)) / (ge - gs)

    w20 = weights(0, N.TOPN)
    q = quintile_of_rank(np.arange(n - 1, -1, -1), n)                       # 위치 i(0=최고점) ↔ 오름차순 순위 n-1-i, 4 = 최상위(영분포와 같은 방향)
    qm = []
    for k in range(5):
        idx = np.flatnonzero(q == k); w = weights(idx[0], idx[-1] + 1)
        qm.append((w * f).sum() / w.sum() - pop)
    qm = np.array(qm)
    out = dict(n=n, top={sc[i][0]: float(w20[i]) for i in np.flatnonzero(w20 > 0)}, top20=float((w20 * f).sum() / N.TOPN - pop),
               q5q1=float(qm[4] - qm[0]), trend=float(qm @ np.array([-2, -1, 0, 1, 2.0]) / 10.0))
    out["ic"] = float("nan") if scen is not None else (0.0 if np.ptp(sv) == 0 else float(np.corrcoef(rankdata(sv), rankdata(f))[0, 1]))  # 점수 동점은 평균 순위(스피어만), 전부 동점이면 정보 없음 = 0
    return out


def series(by, fn, scen=None):
    ds, vals, tops = [], [], []
    for d in sorted(by):
        r = per_date(by[d], fn, scen)
        if r:
            ds.append(d); vals.append(r); tops.append(r["top"])
    turn = [1 - sum(min(w, b.get(t, 0.0)) for t, w in a.items()) / N.TOPN for a, b in zip(tops[1:], tops[:-1])]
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
    rng = np.random.default_rng(seed); n = len(x); nb = -(-n // block)        # 블록 수 = ceil(n/block)
    st = rng.integers(0, n - block + 1, size=(reps, nb))                       # 상한 포함(마지막 날짜도 뽑힘)
    m = np.array([np.concatenate([x[s:s + block] for s in row])[:n].mean() for row in st])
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
    g["thin"] = any(st[s][m][0] is None for s in N.SEGS for m in METRICS)        # 구간 표본 <10일 → INCONCLUSIVE
    if kind == "model":                                                           # 절대 성과 칸만 비용·시기를 낸다(B-2·B-3)
        per = {}
        for name, (a, b) in PERIODS.items():
            idx = [i for i, d in enumerate(ds) if a < d <= b]
            per[name] = float(S_["top20"][idx].mean()) if idx else None
        g["periodSameSign"] = all(v is not None for v in per.values()) and (all(v > 0 for v in per.values()) or all(v < 0 for v in per.values()))
        g["periods"] = per
        g["net"] = {f"{int(c*1e4)}bp": g["top20"]["mean"] - c for c in COSTS}
    return g, st


def verdict(g, bh_pass):
    """실행 명세 §2 대응표(초안 §5.1~5.6 → 동결본 §5 칸). 절대 성과 모델 칸만. ROBUST 는 독립 표본(C) 필요 → 부여 안 함.
    5.1 예측력 = IC 신호통과 · 5.2 단조성 = Q5-Q1 ∧ 추세 · 5.3 상위 성과 = top20 · 5.5 시기 안정 = 시기 세 칸 top20 부호 동일 · 5.6 경제성 = 30bp net > 0."""
    ok = {m: bool(g[m]["sig"] and bh_pass.get(m, False)) for m in METRICS}
    c = {"5.1": ok["ic"], "5.2": ok["q5q1"] and ok["trend"], "5.3": ok["top20"], "5.5": bool(g["periodSameSign"]), "5.6": g["net"]["30bp"] > 0}
    if g["thin"]:
        return "INCONCLUSIVE", c
    if not c["5.1"]:
        return "REJECT", c
    if not (c["5.2"] and c["5.3"] and c["5.5"] and c["5.6"]):
        return "INFORMATION", c
    return "ECONOMIC", c


def evaluate(by, fns, null, pairs, prior):
    res, allp, keys = {}, [], []
    for name, fn in fns.items():
        ds, S_, turn = series(by, fn); g, st = gates(ds, S_, null, "model")
        ds0, S0, _ = series(by, fn, 0.0)                                      # 계약 §5-3: 통과 조건 = EXIT 행을 수익 0%로 포함한 상위 20 (명세 §2)
        if ds0 != ds:
            raise SystemExit("중단: 판정용 시리즈와 신호 시리즈의 날짜가 다르다")
        g["net"] = {f"{int(c*1e4)}bp": float(S0["top20"].mean()) - c for c in COSTS}; g["gross0"] = float(S0["top20"].mean())
        res[name] = dict(g=g, st=st, turn=turn, ci=boot_ci(S_["top20"]), ds=ds, S=S_)
    for a, b in pairs:
        assert res[a]["ds"] == res[b]["ds"]; ds = res[a]["ds"]; d_ = diff(res[a]["S"], res[b]["S"]); g, st = gates(ds, d_, null, "diff")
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
        if "-" in k:                                                               # 차이 칸: 종합 판정 없음, 칸별 증분 신호통과만
            r["verdict"] = "증분(칸별)"; r["clauses"] = {m: bool(r["g"][m]["sig"] and bh[k].get(m, False)) for m in METRICS}
        else:
            r["verdict"], r["clauses"] = verdict(r["g"], bh[k])
    return res, mfam


def report(res, mfam, tot, pop, sha):
    print(f"패널 sha256 {sha} · 패널 행 {tot:,} → 모집단 {pop:,}({pop/tot:.1%}) · BH 가족 크기 {mfam}(이번 칸 + 누적 K)")
    for k, r in res.items():
        g = r["g"]; print(f"\n[{k}] 판정 {r['verdict']} · 조항 {r['clauses']}" + (f" · 상위20 교체율 {r['turn']:.3f}" if r["turn"] is not None else ""))
        for m in METRICS:
            x = g[m]; print(f"  {m:6s} 평균 {x['mean']:+.5f} t {x['t']:+.2f} 신호게이트 {x['sig']} BH조정p {x.get('bh_adj',1):.4f}")
        if "net" in g:
            print(f"  top20 순초과(20일) 15/30/50bp: " + " / ".join(f"{v*1e4:+.1f}bp" for v in g["net"].values()) + f" · [net 은 EXIT 0% 포함] OK 모집단 gross 부트스트랩 90% 구간 [{r['ci'][0]*1e4:+.1f},{r['ci'][1]*1e4:+.1f}]bp")
            print(f"  시기 세 칸 top20 평균: " + ", ".join(f"{p} {v*1e4:+.1f}bp" for p, v in g["periods"].items() if v is not None) + f" · 부호 일치 {g['periodSameSign']}")
    print("\n미산출(명세 §5): 반도체 제외 줄 · dv20 진단 · 60일 지평 · 단기 트랙(패널에 d1·d5 없음)")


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
    r_t = per_date(tie["2020-01-01"], lambda t, fin, c: fin)                         # 전부 동점: 상위 20 기대 수익 = 전체 평균 → 초과 0, 편입 비중 20/40
    assert abs(r_t["top20"]) < 1e-12 and len(r_t["top"]) == 40 and all(abs(w - 0.5) < 1e-12 for w in r_t["top"].values())
    # 경계 동점: 점수 [3]x10, [2]x10(경계에 걸침 위치 10~19 뿐 아니라 20 에서 끊김), 1 x 20 -> 상위 20 = 3 묶음 10 + 2 묶음 10 전부
    tt = [(f"{j:06d}", 3.0 if j < 10 else 2.0 if j < 40 else 1.0, {"valuation": 1, "technical": 1}, 0.0 if j < 10 else 0.03) for j in range(70)]
    r_b = per_date(tt, lambda t, fin, c: fin)                                       # 2점 묶음 30개 중 10칸만 상위 → 비중 1/3
    assert abs(sum(r_b["top"].values()) - 20) < 1e-9 and abs(r_b["top"]["000010"] - 10 / 30) < 1e-12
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
    # B-4 경계값: 평가 코드 분위 크기 == 영분포 식 `(r*5)//n` 의 분위 크기 (n=30~120 전부, 5의 배수 아닌 경우 포함)
    for n in range(30, 121):
        nullq = (np.arange(n) * 5) // n                                            # 영분포 식(score_eval_null.py 같은 줄)
        evq = quintile_of_rank(np.arange(n - 1, -1, -1), n)                        # 평가 코드: 위치 i ↔ 순위 n-1-i
        assert [int((nullq == k).sum()) for k in range(5)] == [int((evq == k).sum()) for k in range(5)], n
        assert evq[0] == 4 and evq[-1] == 0                                        # 최고점 = 4(최상위), 최저점 = 0
    # B-4 방향: 점수가 높을수록 수익이 높으면 q5q1·trend·top20 모두 양수, 반대면 음수
    up = [(f"{j:06d}", 100.0 - j, {"valuation": 1, "technical": 1}, 0.001 * (60 - j)) for j in range(60)]
    r1 = per_date(up, lambda t, fin, c: fin); r2 = per_date([(a, 100.0 - fin, c, f) for a, fin, c, f in up], lambda t, fin, c: fin)
    assert r1["q5q1"] > 0 and r1["trend"] > 0 and r1["top20"] > 0 and r2["q5q1"] < 0 and r2["trend"] < 0 and r2["top20"] < 0
    # B-1 판정 대응표: 각 갈래
    def G(ic=True, q=True, tr=True, t20=True, per=True, net=0.01, thin=False):
        g = {"ic": {"sig": ic}, "q5q1": {"sig": q}, "trend": {"sig": tr}, "top20": {"sig": t20}, "periodSameSign": per, "net": {"30bp": net}, "thin": thin}
        return g
    bh_all = {m: True for m in METRICS}
    assert verdict(G(ic=False), bh_all)[0] == "REJECT"
    assert verdict(G(), {**bh_all, "ic": False})[0] == "REJECT"                      # 신호게이트 통과해도 BH 미통과면 5.1 미달
    assert verdict(G(q=False), bh_all)[0] == "INFORMATION" and verdict(G(tr=False), bh_all)[0] == "INFORMATION"
    assert verdict(G(t20=False), bh_all)[0] == "INFORMATION" and verdict(G(per=False), bh_all)[0] == "INFORMATION"
    assert verdict(G(net=-0.001), bh_all)[0] == "INFORMATION"                         # 5.6 미달
    assert verdict(G(), bh_all)[0] == "ECONOMIC" and verdict(G(thin=True), bh_all)[0] == "INCONCLUSIVE"
    # B-2: 차이 칸은 비용·시기를 내지 않는다, 모델 칸은 낸다
    rs, _ = evaluate(big, {"A": fn["A"], "B": lambda t, fin, c: -fin}, null, [("A", "B")], prior=0)
    assert "net" not in rs["A-B"]["g"] and "net" in rs["A"]["g"] and rs["A-B"]["verdict"] == "증분(칸별)"
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true"); ap.add_argument("--models", default="M0,M1,M2"); ap.add_argument("--sens", action="store_true"); ap.add_argument("--allow-other", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit()
    null = json.loads(NULL_JSON.read_text(encoding="utf-8"))
    if a.models != "M0,M1,M2" and not a.allow_other:
        sys.exit("중단: E2 는 --models M0,M1,M2 고정(20칸). 다른 구성은 --allow-other(사전등록 밖).")
    by, tot, sha, pop = load_rows(include_exit=True)
    if pop != null["population"] or tot != null["panelRows"]:
        sys.exit(f"중단: 패널/모집단이 영분포와 다르다(모집단 {pop:,} ≠ 영분포 {null['population']:,}). 영분포를 새로 산출·동결한 뒤 다시.")
    from trials import count as _kcount
    tl = HERE / "trial-log.jsonl"
    if not a.allow_other and (_kcount("kr") != 644 or (tl.exists() and "E2 M0" in tl.read_text(encoding="utf-8"))):
        sys.exit(f"중단: 누적 K(kr)={_kcount('kr')} ≠ 사전등록 값 644 이거나 E2 기록이 이미 있다(문턱이 달라진다). 재실행은 --allow-other 와 사후(post_hoc) 표기.")
    mf = model_fns(); names = a.models.split(",")
    fns = {n: mf[n] for n in names}
    pairs = [(n, names[0]) for n in names[1:]]
    res, mfam = evaluate(by, fns, null, pairs, None)
    report(res, mfam, tot, pop, sha)
    if a.sens:
        print("\n[EXIT 결측 민감도] 상위20 20일 초과 gross → 30bp 차감 net — 시나리오 0 / -50% / -100% (판정은 0%)")
        for n in names:
            gs_ = [np.mean(series(by, fns[n], sc_)[1]["top20"]) for sc_ in SCEN]
            print(" ", n, " / ".join(f"{g_*1e4:+.1f}→{(g_-0.003)*1e4:+.1f}bp" for g_ in gs_))
