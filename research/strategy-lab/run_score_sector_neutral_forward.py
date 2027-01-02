#!/usr/bin/env python3
"""업종 안 비교 점수 forward 판정기.

사전등록: findings/score-sector-neutral-forward-preregistration-2027-01.md (문서가 코드보다 우선한다).
새 기록을 만들지 않는다 — 점수 후보 스냅샷(reports/2026-10-score-candidates-shadow/snapshots.jsonl)을 읽는다.

  python run_score_sector_neutral_forward.py            # 성숙한 개월 수만 (수익은 읽어도 쓰지 않는다)
  python run_score_sector_neutral_forward.py --judge    # 36개월 전에는 거부
  python run_score_sector_neutral_forward.py --selftest
"""
import argparse
import collections
import gzip
import json
import math
import statistics
import sys

import numpy as np

import run_score_candidates_shadow as C

OUT = C.HERE / "reports" / "2027-01-sector-neutral-score"
SECTORS = OUT / "sectors.json"
SECTORS_SHA256 = "2fafb6fe3067e947567e5379dda6bfc5cecdc543f41a2a45765b94e4d38f6e46"
PREREG = C.HERE / "findings" / "score-sector-neutral-forward-preregistration-2027-01.md"
START_AFTER = "2027-01-02"
MONTHS = 36
TOP = 0.2
GUARD = -0.10          # D(%p/월) 문턱
B, SEED = 10_000, 20270102


def load_snapshots(path=None):
    """동결일 뒤 스냅샷 중 달마다 마지막 날. 중복 날짜·정의 해시가 어긋나면 중단."""
    seen, last = set(), {}
    for line in (path or C.SNAP_PATH).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        s = json.loads(line)
        if s["date"] in seen:
            raise SystemExit(f"스냅샷 날짜 중복 {s['date']} - 중단")
        seen.add(s["date"])
        if s.get("defSha256") != C.EXPECTED_DEF_SHA256 or s.get("reference"):
            raise SystemExit(f"{s['date']}: 정의 해시가 다르거나 참고용 스냅샷 - 중단")
        if s["date"] > START_AFTER and s["date"] > last.get(s["date"][:7], {}).get("date", ""):
            last[s["date"][:7]] = s
    return [last[m] for m in sorted(last)]


def arms(scores, sectors):
    """scores: {티커: fin}(업종표에 있는 것만). -> (현행 상위, 후보 상위)."""
    group = collections.defaultdict(list)
    for t, s in scores.items():
        group[sectors[t]].append(s)
    med = {k: statistics.median(v) for k, v in group.items()}
    cur = C.select_lists(list(scores.items()), TOP)["top"]
    neu = C.select_lists([(t, round(s - med[sectors[t]], 6)) for t, s in scores.items()], TOP)["top"]
    return cur, neu


def month_value(snap, fwd, sectors):
    """fwd: {티커: (status, d20, fin)}. 성숙 전이면 None."""
    pop = {r[0]: r[4] for r in snap["rows"]}
    if any(fwd.get(t, ("FUTURE",))[0] == "FUTURE" for t in pop):
        return None
    scores = {t: s for t, s in pop.items() if t in sectors}
    ret = {t: fwd[t][1] for t in scores if fwd[t][0] == "OK" and fwd[t][1] is not None}
    scores_ok = {t: s for t, s in scores.items() if t in ret}
    cur_all, neu_all = arms(scores, sectors)                 # 상위 목록은 수익을 보기 전 전체 모집단에서
    mean = sum(ret.values()) / len(ret)
    out = {"date": snap["date"], "n": len(scores_ok), "unmapped": len(pop) - len(scores),
           "finChanged": sum(1 for t, s in pop.items() if fwd[t][2] != s)}
    for name, top in (("cur", cur_all), ("neu", neu_all)):
        got = [ret[t] for t in top if t in ret]
        out[name] = 100 * (sum(got) / len(got) - mean)
        out[name + "Abs"] = 100 * sum(got) / len(got)
        out[name + "Missing"] = dict(collections.Counter(fwd[t][0] for t in top if t not in ret))
    return out


def verdict(cur, neu):
    a, b = np.array(cur), np.array(neu)
    rng = np.random.default_rng(SEED)
    i = rng.integers(0, len(a), (B, len(a)))
    r = float(b.std(ddof=1) / a.std(ddof=1))
    r_up = float(np.percentile(b[i].std(axis=1, ddof=1) / a[i].std(axis=1, ddof=1), 95))
    d = float((b - a).mean())
    d_lo, d_up = (float(x) for x in np.percentile((b - a)[i].mean(axis=1), [5, 95]))
    v = "KEEP 후보" if r_up < 1 and d >= GUARD else "REJECT" if r >= 1 or d_up < GUARD else "INCONCLUSIVE"
    return {"verdict": v, "R": r, "Rupper": r_up, "D": d, "Dlower": d_lo, "Dupper": d_up}


def panel_fwd(date):
    out = {}
    with gzip.open(C.SCORES_DIR / f"{date[:4]}.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r.get("d") == date:
                out[r["t"]] = ((r.get("fwdStatus") or {}).get("d20"), (r.get("fwd") or {}).get("d20"), r.get("fin"))
    return out


def run(judge):
    if C.sha256_lf(SECTORS) != SECTORS_SHA256:
        raise SystemExit("업종표 해시가 동결값과 다르다 - 중단")
    sectors = json.loads(SECTORS.read_text(encoding="utf-8"))
    months = []
    for s in load_snapshots():
        m = month_value(s, panel_fwd(s["date"]), sectors)
        if m:
            months.append(m)
    print(f"성숙한 달 {len(months)} / {MONTHS}")
    if not judge:
        return 0
    if len(months) < MONTHS:
        print("판정 조건 전 - 거부")
        return 2
    for p in (PREREG, SECTORS, C.Path(__file__).resolve()):
        if not C.committed_clean(p):
            print(f"{p.name} 가 커밋되지 않았거나 수정 중 - 거부")
            return 2
    months = months[:MONTHS]
    res = verdict([m["cur"] for m in months], [m["neu"] for m in months])
    res["absStd"] = {k: float(np.std([m[k + "Abs"] for m in months], ddof=1)) for k in ("cur", "neu")}
    (OUT / "results.json").write_text(json.dumps({"result": res, "months": months}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))
    return 0


def selftest():
    sectors = {f"{i:06d}": ("A" if i < 10 else "B") for i in range(20)}
    scores = {t: (50 + i if i < 10 else i) for i, t in enumerate(sorted(sectors))}   # A 업종이 통째로 점수가 높다
    cur, neu = arms(scores, sectors)
    assert cur == ["000009", "000008", "000007", "000006"], cur
    assert sorted(neu) == ["000008", "000009", "000018", "000019"], neu           # 업종마다 2개씩
    snap = {"date": "2027-01-29", "rows": [[t, 0, 0, 0, s] for t, s in scores.items()] + [["999999", 0, 0, 0, 99]]}
    fwd = {t: ("OK", 0.01 * int(t), s) for t, s in scores.items()}
    fwd["999999"] = ("OK", 5.0, 99)
    fwd["000009"] = ("HALTED", None, scores["000009"])
    m = month_value(snap, fwd, sectors)
    assert m["unmapped"] == 1 and m["n"] == 19 and m["curMissing"] == {"HALTED": 1}, m
    assert month_value(snap, {**fwd, "000001": ("FUTURE", None, 51)}, sectors) is None
    rng = np.random.default_rng(0)
    a = rng.normal(0, 2, 36)
    assert verdict(a, a * 0.4 + 0.1)["verdict"] == "KEEP 후보"
    assert verdict(a, a * 2)["verdict"] == "REJECT"
    assert verdict(a, a * 0.4 - 5)["verdict"] == "REJECT"
    assert C.sha256_lf(SECTORS) == SECTORS_SHA256, "업종표 해시"
    load_snapshots()        # 실제 스냅샷 파일이 검사를 통과하는지
    print("selftest OK - run_score_sector_neutral_forward")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    sys.exit(selftest() if a.selftest else run(a.judge))
