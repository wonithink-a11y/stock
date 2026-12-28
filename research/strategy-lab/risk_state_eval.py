#!/usr/bin/env python3
"""위험 상태 검증 평가 코드 — 사전등록 1.0(findings/risk-state-explore-preregistration-2026-12.md, 커밋 0a2a446a)과 보충 문서의 구현.

문서에 없는 경우를 만나면 고치거나 채우지 않고 Stop 으로 멈춘다. 결과도 쓰지 않는다.

    check      입력 해시·환경·따로 센 수만 확인한다. 신호와 사건을 잇지 않는다.       (별도 승인 뒤)
    evaluate   check 를 다시 통과한 뒤 한 번만 평가한다. 코드가 커밋돼 있어야 한다.   (별도 승인 뒤)

    python -X utf8 research/strategy-lab/risk_state_eval.py check --data-root <krx-daily-ext·index-kr 가 있는 저장소>

시험은 scripts/test-risk-state-eval.py — 지어낸 자료만 쓴다.
"""
import argparse
import calendar
import collections
import gzip
import hashlib
import io
import json
import platform
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reconcile_risk_event_ledger import zero_runs  # noqa: E402  거래대금 0 이 20거래일 이상 이어진 구간

# ── 사전등록에서 고정한 값
COHORTS = tuple(range(2018, 2026))
MARKETS = ("KOSPI", "KOSDAQ")
SEED, DRAWS = 20261227, 1_000_000                                   # §6-1
FROZEN_N = 1358                                                     # §10-1 동결 때 국내 누적 칸 수
MIN_HALT, MIN_EVENTS, SMALL = 20, 5, 10                             # §4-1 · §6
MIN_VALUE, LOOK, VOL_DAYS, VOL_MIN = 1e8, 20, 60, 50                # §3 · §5
HOLDINGS = {"KB금융", "신한지주", "하나금융지주", "우리금융지주", "BNK금융지주", "JB금융지주", "iM금융지주", "한국금융지주", "메리츠금융지주"}
RULE8 = {("033790", "20200129"), ("123750", "20200210"), ("043650", "20200211"), ("069330", "20200211"),
         ("043100", "20200217"), ("168330", "20200217"), ("103230", "20210216"), ("114120", "20220317")}
SCENARIOS = ("최악", "최선", "확인만", "확인+추정", "모두 위험")      # §7-1
ENV = {"python": "3.13.14", "numpy": "2.5.1", "pandas": "2.3.3", "pyarrow": "25.0.0", "os": "Windows-11-10.0.26300", "machine": "AMD64"}
PROBE = [2, 4, 4, 3, 3, 2, 2, 4, 3, 1]
MONTHS = [f"{y}-{m:02d}" for y in range(2018, 2027) for m in range(1, 13) if (y, m) <= (2026, 5)]   # 2018 기준일 60일 전 ~ 2025 관찰 끝 + 20거래일
RL = "research/strategy-lab/"
LEDGER_DIR = RL + "reports/2026-12-risk-event-ledger/"
PINS = {"doc": (RL + "findings/risk-state-explore-preregistration-2026-12.md", "f11d99946a173f796c6b9542bf07c7062a6eeb4787bfd531714c1d5eae8ab6f6"),
        "supplement": (RL + "findings/risk-state-explore-preregistration-supplement-2026-12.md", "c2c3f82ba8cd37ed216c6aa940e3987f10903d2aca5c2d4b5e5008b5a38b28ac"),
        "ledger": (LEDGER_DIR + "ledger.jsonl", "e41b8794c45c907d058862421a55c6a6271f7046e51f6938588875106469b061"),
        "adjudication": (LEDGER_DIR + "adjudication.jsonl", "42db00e0863eec23a4446a43cf3253b7fd3e5e2010ae6a7f12fedd29b3887b4f"),
        "krxList": (LEDGER_DIR + "krx-daily-ext.sha256", "6b7a28b2aad133ed8e59d22fa705f104e14874ecc8d5093640e4b89007b6462d"),
        "KOSPI": (RL + "data/index-kr/KOSPI.parquet", "abb1b292676e7b569a05364e7d677e1540f590133785589c18410b016d3bc24d"),
        "KOSDAQ": (RL + "data/index-kr/KOSDAQ.parquet", "e9f6bb30234575ed01de5f318f8799c05578a9092a8da6dd64d107126820b403"),
        "a3tree": "21e0db806258187c7e96a47e3f63c49fdf2a8ae6"}
_by = lambda *v: dict(zip(COHORTS, v))
EXPECT = {"모집단": _by(1713, 1767, 1881, 2024, 2082, 2104, 2054, 1968), "재무 있음": _by(1194, 1289, 1475, 1548, 1442, 1660, 1745, 1497),
          "3년 연속 적자": _by(86, 108, 132, 129, 131, 181, 204, 191), "비교 대상": _by(1190, 1288, 1469, 1541, 1440, 1647, 1730, 1491),
          "확인 사건": _by(26, 36, 26, 19, 17, 28, 27, 23), "불확실": _by(0, 1, 0, 0, 0, 0, 1, 0),
          "합": {"신호": 1146, "변동성 부족": 54, "변동성 부족 중 신호": 16, "변동성 부족 중 확인 사건": 2, "재무 부족 확인": 73, "재무 부족 미확인": 56,
                "신호 회사": 549, "두 해 이상 신호 회사": 293, "사건 회사": 197, "두 번 센 사건 회사": 5, "층": 48, "신호 0인 층": 0}}


class Stop(Exception):
    """문서와 어긋나거나 문서에 없는 경우. 보정하지 않고 멈춘다."""


def need(cond, why):
    if not cond:
        raise Stop(why)


sha = lambda b: hashlib.sha256(b).hexdigest()
ymd = lambda s: s.replace("-", "")


def valid_day(s):
    return bool(re.fullmatch(r"\d{8}", s)) and 1 <= int(s[4:6]) <= 12 and 1 <= int(s[6:]) <= calendar.monthrange(int(s[:4]), int(s[4:6]))[1]


# ── 입력 읽기와 검사 ─────────────────────────────────────────────

def pinned(path, want):
    need(path.is_file(), f"입력이 없다: {path.name}")
    b = path.read_bytes()
    need(sha(b) == want, f"입력 해시가 다르다: {path.name}")
    return b


def check_env(env=ENV):
    import pyarrow
    now = {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__, "pyarrow": pyarrow.__version__,
           "os": platform.platform(), "machine": platform.machine()}
    bad = {k: (v, now[k]) for k, v in env.items() if not (now[k].startswith(v) if k == "os" else now[k] == v)}
    need(not bad, f"실행 환경이 다르다: {bad}")
    got = rng().hypergeometric(6, 24, 15, size=10).tolist()
    need(got == PROBE, f"환경 확인값이 다르다: {got}")
    return now


def check_krx(d, month=None):
    """거래소 일별 표. 틀린 행을 버리지 않는다 — 하나라도 있으면 멈춘다."""
    need(not d.isna().any().any(), f"거래소 자료에 누락값: {month}")
    need(all(valid_day(x) and (month is None or x.startswith(ymd(month))) for x in d.BAS_DD.unique()), f"거래소 자료에 잘못된 날짜: {month}")
    need(not d.duplicated(["BAS_DD", "ISU_CD"]).any(), f"거래소 자료에 중복 행: {month}")
    need(d.ISU_CD.str.fullmatch("[0-9A-Z]{6}").all(), f"거래소 자료에 잘못된 종목코드: {month}")
    need(d.market.isin(MARKETS).all(), f"거래소 자료에 모르는 시장: {month}")
    need(((d.ACC_TRDVAL >= 0) & (d.MKTCAP > 0) & (d.FLUC_RT >= -100)).all(), f"거래소 자료에 범위를 벗어난 값: {month}")
    return d


def check_fin(rows):
    seen = set()
    for r in rows:
        k = (r["ticker"], r["fiscalYear"])
        need(k not in seen, f"재무에 종목·연도가 겹친 행: {k}")
        seen.add(k)
        need(valid_day(ymd(r["availableFrom"] or "")), f"재무에 잘못된 공시일: {k}")
        need(r["opProfit"] is None or (isinstance(r["opProfit"], (int, float)) and np.isfinite(r["opProfit"])), f"재무에 숫자가 아닌 영업이익: {k}")
    return rows


def check_ledger(rows):
    seen = set()
    for r in rows:
        k = (r["type"], r["ticker"], r["start"], r.get("end"))
        need(k not in seen, f"원장에 중복 행: {k}")
        seen.add(k)
        need(all(x is None or valid_day(ymd(x)) for x in (r["start"], r.get("end"))), f"원장에 잘못된 날짜: {k}")
        need(r["type"] in ("halt", "delist"), f"원장에 모르는 유형: {k}")
        need(r["eventClass"] in ("risk", "listing-rule", "voluntary-or-merger", "technical", "unresolved", "not-event"), f"원장에 모르는 분류: {k}")
    return rows


def load(root, data_root, pins=PINS, months=MONTHS):
    root, data_root = Path(root), Path(data_root)
    jl = lambda b: [json.loads(x) for x in b.decode("utf-8").splitlines()]
    for k in ("doc", "supplement"):
        pinned(root / pins[k][0], pins[k][1])
    led = check_ledger(jl(pinned(root / pins["ledger"][0], pins["ledger"][1])))
    adj = jl(pinned(root / pins["adjudication"][0], pins["adjudication"][1]))
    eight = {(o["ticker"], ymd(o["eventDate"])) for o in adj if o["cause"] == "연속 영업손실" and o["verdict"] == "risk"}
    need(eight == RULE8, "라벨을 뺄 8건이 문서와 다르다")
    want = dict(reversed(x.split("  ")) for x in pinned(root / pins["krxList"][0], pins["krxList"][1]).decode().splitlines())

    def month(m):
        f = m + ".parquet"
        need(f in want, f"해시 목록에 없는 달: {m}")
        b = pinned(data_root / RL / "data/krx-daily-ext" / f, want[f])
        d = pd.read_parquet(io.BytesIO(b), columns=["BAS_DD", "ISU_CD", "ISU_NM", "FLUC_RT", "ACC_TRDVAL", "MKTCAP", "market"])
        return check_krx(d.astype({"BAS_DD": str, "ISU_CD": str}), m)
    with ThreadPoolExecutor(4) as ex:
        krx = pd.concat(ex.map(month, months), ignore_index=True)

    def fiscal(y):                                                  # 내용으로 주소가 정해지는 git tree 에서 읽는다 = 해시 확인
        p = subprocess.run(["git", "-C", str(root), "cat-file", "blob", f"{pins['a3tree']}:{y}.jsonl.gz"], capture_output=True)
        need(p.returncode == 0, f"고정한 재무 tree 를 읽지 못했다: {y}")
        rows = jl(gzip.decompress(p.stdout))
        need(all(r["fiscalYear"] == y for r in rows), f"재무 파일의 연도가 다르다: {y}")
        return rows
    fin = check_fin([r for y in range(2015, 2026) for r in fiscal(y)])
    idx = {}
    for k in MARKETS:
        d = pd.read_parquet(io.BytesIO(pinned(data_root / pins[k][0], pins[k][1])), columns=["date", "close"])
        s = pd.Series(d.close.to_numpy(float), index=d.date.astype(str).str[:10].str.replace("-", ""))
        need(s.index.is_unique and s.index.is_monotonic_increasing and (s > 0).all() and all(map(valid_day, s.index)), f"지수 자료가 잘못됐다: {k}")
        idx[k] = s
    return dict(krx=krx, fin=fin, ledger=led, index=idx)


# ── 모집단 · 신호 · 비교군 (사건을 읽지 않는다) ─────────────────────

class Prices:
    def __init__(self, krx):
        self.cal = sorted(krx.BAS_DD.unique())
        self.pos = {d: i for i, d in enumerate(self.cal)}
        d = krx[(krx.ISU_CD.str[-1] == "0") & ~krx.ISU_NM.str.contains("스팩|기업인수목적")]      # 보통주 · 스팩 이름이던 날은 쓰지 않는다(보충 2)
        self.rows = d
        self.value, self.ret, self.cap = (d.pivot(index="BAS_DD", columns="ISU_CD", values=c).reindex(self.cal) for c in ("ACC_TRDVAL", "FLUC_RT", "MKTCAP"))
        self.market = d.pivot(index="BAS_DD", columns="ISU_CD", values="market").reindex(self.cal)
        self.name = d.sort_values("BAS_DD").drop_duplicates("ISU_CD", keep="last").set_index("ISU_CD").ISU_NM

    def window(self, y):
        """기준일, 관찰 마지막 날(다음 해 같은 날), 그날까지의 마지막 거래일."""
        base = next((d for d in self.cal if d >= f"{y}0416"), None)
        need(base and base[:4] == str(y), f"기준일이 없다: {y}")
        end = f"{y + 1}{base[4:]}"
        need(self.cal[-1] >= end, f"관찰 기간을 덮는 자료가 없다: {y}")
        return base, end, max(d for d in self.cal if d <= end)


def fin_index(fin):
    prof, sic = {}, {}
    for r in sorted(fin, key=lambda r: r["fiscalYear"]):
        prof[r["ticker"], r["fiscalYear"]] = (ymd(r["availableFrom"]), r["opProfit"])
        sic[r["ticker"]] = r["sicCode"] or ""                       # A3 에 남은 마지막 업종
    return prof, sic


def losses(prof, t, y, base):
    """직전 3개 사업연도가 모두 영업적자인가. 기준일에 하나라도 모르면 None."""
    v = [prof.get((t, y - k), ("99999999", None)) for k in (1, 2, 3)]
    return None if any(a > base or x is None for a, x in v) else all(x < 0 for _, x in v)


def cohort(P, prof, sic, y):
    base, _, _ = P.window(y)
    i = P.pos[base]
    need(i >= VOL_DAYS - 1, f"기준일 앞 자료가 {VOL_DAYS}거래일이 안 된다: {y}")
    v = P.value.iloc[i - LOOK + 1:i + 1]
    ok = v.columns[v.notna().all() & (v.iloc[-1] > 0) & (v.mean() >= MIN_VALUE)]
    fin = lambda t: sic.get(t, "")[:2] in ("64", "65", "66") and not (sic[t].startswith("64992") and P.name[t] not in HOLDINGS)
    T = [t for t in ok if not fin(t)]
    v60 = P.value[T].iloc[i - VOL_DAYS + 1:i + 1]
    r60 = P.ret[T].iloc[i - VOL_DAYS + 1:i + 1].where(v60 > 0)
    s = pd.Series({t: losses(prof, t, y, base) for t in T}, dtype=object)
    d = pd.DataFrame({"cohort": y, "ticker": T, "market": P.market.loc[base, T].to_numpy(), "cap": P.cap.loc[base, T].to_numpy(float),
                      "fin": s.notna().to_numpy(), "loss3": (s == True).to_numpy(), "n": r60.notna().sum().to_numpy(), "vol": r60.std(ddof=1).to_numpy()})  # noqa: E712
    d["use"] = d.fin & (d.n >= VOL_MIN)
    return d


def assign(pop):
    """비교 대상에 층 · 신호 · 비교군을 붙인다."""
    U = pop[pop.use].copy()
    U["sig"] = U.loss3
    out = []
    for (_, _), g in U.groupby(["cohort", "market"]):
        g = g.sort_values(["cap", "ticker"])
        g["size"] = [3 * r // len(g) for r in range(len(g))]
        for _, h in g.groupby("size"):
            top = h.sort_values(["vol", "ticker"], ascending=[False, True]).ticker.iloc[:int(h.sig.sum())]
            out.append(h.assign(cmp=h.ticker.isin(top)))
    U = pd.concat(out, ignore_index=True)
    U["m"] = U.market.map(MARKETS.index)
    return U.sort_values(["cohort", "m", "size", "ticker"], ignore_index=True)


# ── 사건 (신호와 비교군을 읽지 않는다) ─────────────────────────────

def kind(r):
    """원장 행 → A 확인 · B 사유 추정 · C 날짜만 · L 주식분산 · M 합병·자진 · O 그날 두 시장 밖 · ? 문서에 없는 상태 · None 사건 아님."""
    c, st = r["eventClass"], r["status"]
    if c in ("technical", "not-event"):
        return None
    if c in ("risk", "unresolved") and r["market"] == "outside":
        return "O"
    if c == "risk":
        days = r.get("riskDays") or r.get("days")
        return "A" if st in ("confirmed", "confirmed-doc") and (r["type"] == "delist" or days is None or days >= MIN_HALT) else "?"
    if c == "unresolved":
        if r["type"] == "delist":
            return "C"
        return "C" if st == "check" else "B" if st == "inferred" and r["cause"] == "risk" else "?"
    return "L" if c == "listing-rule" else "M"


def events(P, ledger, tickers, y):
    """{종목: (구분, 시작일)} 과 따로 세는 것. 종목·코호트당 하나, A → B → C → D."""
    base, end, last = P.window(y)
    by = collections.defaultdict(list)
    for r in ledger:
        by[r["ticker"]].append(r)
    out, side = {}, {"L": 0, "M": 0, "O": set()}
    for t in tickers:
        found, extra = [], set()
        for r in by[t]:
            k = kind(r)
            if r["start"] and base < ymd(r["start"]) <= end and k:
                (extra.add(k) if k in "LMO" else found.append((k, ymd(r["start"]))))
        known = lambda a, b: any(r["type"] == "halt" and r["eventClass"] != "not-event" and r["start"] and ymd(r["start"]) <= b
                                 and (not r.get("end") or ymd(r["end"]) >= a) for r in by[t])
        v = P.value[t].dropna()
        for a, b, n in zero_runs(list(v.items())):                  # D: 거래소에는 있으나 원장에 없는 장기 정지
            if base < a <= end and not known(a, b):
                found.append(("D", a))
        gone = v.index[-1]
        if gone < last:                                             # 자료에서 사라짐
            dl = [r for r in by[t] if r["type"] == "delist"]
            if not dl:
                found.append(("C", gone))
            elif not found and any(r["start"] is None and kind(r) in ("A", "B", "C", "?") for r in dl):
                found.append(("?", gone))
        elif gone == P.cal[-1] and v.iloc[-1] == 0:                 # 정지 중인 채 자료가 끝남
            tail = v[::-1].gt(0).to_numpy().argmax() if (v > 0).any() else len(v)
            if tail < MIN_HALT and base < v.index[-tail] <= end and not known(v.index[-tail], v.index[-1]):
                found.append(("C", v.index[-tail]))
        for k in extra - {"O"}:
            side[k] += 1
        if "O" in extra:
            side["O"].add(t)
        if found:                                                   # 확인(A)이 있으면 그것, 없으면 '?' 가 다른 것보다 먼저 드러나게
            out[t] = min(found, key=lambda x: ("A?BCD".index(x[0]), x[1]))
    return out, side


# ── 검정 ─────────────────────────────────────────────────────

def rng():
    return np.random.Generator(np.random.PCG64(SEED))


def layers(U, lab):
    """층마다 (한쪽에만 든 수 m, 그중 사건 E, 신호 쪽 사건 a). 정해진 층 순서."""
    out = []
    for key, g in U.assign(lab=lab).groupby(["cohort", "m", "size"], sort=True):
        s, c = g[g.sig & ~g.cmp], g[g.cmp & ~g.sig]
        need(len(s) == len(c) and g.sig.sum() == g.cmp.sum(), f"층의 신호 수와 비교군 수가 다르다: {key}")
        out.append((len(s), int(s.lab.sum() + c.lab.sum()), int(s.lab.sum())))
    return out


def observed(L):
    return sum(2 * a - E for _, E, a in L)                          # Σ(신호 쪽 사건 − 비교군 쪽 사건)


def p_draws(L, draws=DRAWS):
    g, T = rng(), np.zeros(draws, np.int64)
    for m, E, _ in L:
        if m and E:
            T += 2 * g.hypergeometric(E, 2 * m - E, m, size=draws) - E
    return Fraction(1 + int((T >= observed(L)).sum()), 1 + draws)


def p_exact(L):
    dist, tot = {0: 1}, 1
    for m, E, _ in L:
        if not (m and E):
            continue
        new = collections.Counter(); tot *= comb(2 * m, E)           # C(E,x)C(2m−E,m−x)/C(2m,m) = C(m,x)C(m,E−x)/C(2m,E)
        for x in range(max(0, E - m), min(E, m) + 1):
            w = comb(m, x) * comb(m, E - x)
            for t, c in dist.items():
                new[t + 2 * x - E] += c * w
        dist = new
    o = observed(L)
    return Fraction(sum(c for t, c in dist.items() if t >= o), tot)


def threshold(n_now):
    """0.10 ÷ (누적 + 1). 장부가 늘었으면 더 엄격한 값, 줄었어도 풀지 않는다."""
    return Fraction(1, 10 * (max(FROZEN_N, n_now) + 1))


# ── 시나리오와 판정 ───────────────────────────────────────────

def label(U, scenario):
    """§7-1 과 보충: 양쪽에 다 든 불확실은 최악에서 사건, 최선에서 사건 아님."""
    A, unc = U.kind == "A", U.kind.isin(["B", "C", "D"])
    return A | {"최악": unc & U.cmp, "최선": unc & U.sig & ~U.cmp, "확인만": unc & False, "확인+추정": U.kind == "B", "모두 위험": unc}[scenario]


def measure(U, lab, thr, draws=DRAWS):
    K, a, b = int(U.sig.sum()), int((lab & U.sig).sum()), int((lab & U.cmp).sum())
    need(K > 0 and K == int(U.cmp.sum()), "신호 수와 비교군 수가 다르다")
    L = layers(U, lab)
    need(observed(L) == a - b, "겹친 종목이 차이에서 상쇄되지 않았다")
    p = p_draws(L, draws)
    byc = {y: int((lab & U.sig & (U.cohort == y)).sum() - (lab & U.cmp & (U.cohort == y)).sum()) for y in COHORTS}
    stat, size = p <= thr, 100 * (a - b) >= K and 2 * a >= 3 * b    # 반올림 없는 정수 비교: 차이 ≥ 1.0%p, 배수 ≥ 1.5
    loo = all(a - b - d > 0 for d in byc.values()) and sum(d > 0 for d in byc.values()) >= 6
    ex = p_exact(L)
    return {"K": K, "신호 사건": a, "비교군 사건": b, "차이": (a - b) / K, "배수": a / b if b else "계산 불가", "p": float(p), "정확 p": float(ex),
            "p 와 정확 p 가 문턱의 다른 쪽": bool((p <= thr) != (ex <= thr)), "통계": bool(stat), "크기": bool(size) if b else None, "한 해 의존 없음": bool(loo),
            "코호트별 사건 차": byc, "통과": bool(stat and size and loo) if b else None, "메모": "차이는 있으나 작다" if b and stat and not size else ""}


def analyse(U, thr, draws=DRAWS):
    """한 분석(8건을 둔 것 또는 라벨을 뺀 것)의 판정."""
    out = {s: measure(U, label(U, s), thr, draws) for s in SCENARIOS}
    n = int(((U.kind == "A") & (U.sig | U.cmp)).sum())
    w, b = out["최악"]["통과"], out["최선"]["통과"]
    if n < MIN_EVENTS:
        v = "판정 불가"
    elif w is None or b is None:                                    # 비교군 사건 0
        v = "판정 불가"
    else:
        need(not (w and not b), "최악은 통과하고 최선은 미통과 — 판정표에 없는 조합")
        v = "탐색 통과" if w else "판정 불가" if b else "미통과"
    return {"판정": v, "두 무리의 확인 사건": n, "소표본": MIN_EVENTS <= n < SMALL, "시나리오": out}


def final(keep, drop):
    if keep == drop and keep != "판정 불가":
        return keep, ""
    return "판정 불가", "규정에 의존" if keep == "탐색 통과" else ""


def first_only(U):
    """회사당 가장 이른 코호트의 확인 사건만 남긴 라벨."""
    A = U.kind == "A"
    return A & (U.cohort == U.ticker.map(U[A].groupby("ticker").cohort.min()))


def drop_rule8(U):
    hit = [k == "A" and (t, s) in RULE8 for k, t, s in zip(U.kind, U.ticker, U.start)]
    V = U.copy()
    V.loc[hit, "kind"] = ""
    return V, sum(hit)


def second_event(P, index, t, mk, y, traded=True):
    """§4-5. 시장 대비 누적 수익이 −50% 이하인가. 절대 수익은 돌려주지 않는다. traded=False 는 끝점을 자료의 마지막 날로 읽는 것."""
    base, _, last = P.window(y)
    v, r = P.value[t], P.ret[t]
    end = v.dropna().index[-1]
    to = last if end >= last else v[v > 0].index[-1] if traded else end
    span = (v.index > base) & (v.index <= to)
    stock = np.prod(1 + r[span].where(v[span] > 0, 0).to_numpy(float) / 100)
    at = lambda d: index[mk].loc[:d].iloc[-1]
    return bool(stock / (at(to) / at(base)) - 1 <= -0.5), bool(end < last)


def check_endpoint(P, index, pop):
    """중간에 거래가 끝난 종목의 '마지막 거래일'을 거래가 있던 날로 읽든 자료의 마지막 날로 읽든 같아야 한다. 신호와 사건은 보지 않는다."""
    for y, g in pop[pop.use].groupby("cohort"):
        last = P.window(y)[2]
        end = P.value[list(g.ticker)].apply(pd.Series.last_valid_index)
        odd = [t for t, m in zip(g.ticker, g.market) if end[t] < last and second_event(P, index, t, m, y) != second_event(P, index, t, m, y, False)]
        need(not odd, f"2차 사건 끝점의 두 읽기가 다른 종목이 있다: {y} {odd[:8]}")


# ── 따로 센 수 · 평가 ─────────────────────────────────────────

def build(D):
    P = Prices(D["krx"]); prof, sic = fin_index(D["fin"])
    pop = pd.concat([cohort(P, prof, sic, y) for y in COHORTS], ignore_index=True)
    ev, side = {}, {}
    for y in COHORTS:
        e, side[y] = events(P, D["ledger"], list(pop[pop.cohort == y].ticker), y)
        ev.update({(y, t): x for t, x in e.items()})
    return P, pop, ev, side


def counts(pop, ev, side):
    """신호와 사건을 각각 센다. 둘을 곱한 수는 만들지 않는다."""
    use = pop[pop.use]; n = lambda d: {y: int((d.cohort == y).sum()) for y in COHORTS}
    S = {k: set(zip(d.cohort, d.ticker)) for k, d in (("use", use), ("short", pop[pop.fin & ~pop.use]), ("nofin", pop[~pop.fin]))}
    odd = sorted(k for k in S["use"] if ev.get(k, ("",))[0] == "?")
    need(not odd, f"문서에 없는 원장 상태가 비교 대상에 있다: {odd[:5]}")
    odd = sorted((y, t) for y, t in S["use"] if t in side[y]["O"])
    need(not odd, f"그날 두 시장 밖에 있던 원장 행이 비교 대상에 걸린다: {odd[:5]}")
    pick = lambda s, ks: [k for k in S[s] if k in ev and ev[k][0] in ks]
    conf = pick("use", "A"); f = collections.Counter(t for _, t in conf); sg = use[use.loss3].ticker.value_counts()
    eight = {(t, ev[y, t][1]) for y, t in conf} & RULE8
    need(eight == RULE8, f"라벨을 뺄 8건 가운데 비교 대상의 확인 사건으로 찾은 것이 {len(eight)}건이다")
    U = assign(pop); lay = U.groupby(["cohort", "m", "size"]).sig.sum()
    by = lambda ks: {y: sum(k[0] == y for k in pick("use", ks)) for y in COHORTS}
    return {"모집단": n(pop), "재무 있음": n(pop[pop.fin]), "3년 연속 적자": n(pop[pop.loss3]), "비교 대상": n(use), "확인 사건": by("A"), "불확실": by("BCD"),
            "합": {"신호": int(use.loss3.sum()), "변동성 부족": len(S["short"]), "변동성 부족 중 신호": int(pop[pop.fin & ~pop.use].loss3.sum()),
                  "변동성 부족 중 확인 사건": len(pick("short", "A")), "재무 부족 확인": len(pick("nofin", "A")), "재무 부족 미확인": len(pick("nofin", "BCD?")),
                  "신호 회사": len(sg), "두 해 이상 신호 회사": int((sg > 1).sum()), "사건 회사": len(f), "두 번 센 사건 회사": sum(v > 1 for v in f.values()),
                  "층": len(lay), "신호 0인 층": int((lay == 0).sum())}}


def compare(got, want=EXPECT):
    bad = [(k, x, want[k][x], got[k].get(x)) for k in want for x in want[k] if got[k].get(x) != want[k][x]]
    need(not bad, f"따로 센 수가 문서와 다르다 (항목, 칸, 문서, 코드): {bad}")


def evaluate(D, built, cnt, n_now, draws=DRAWS):
    """built = build(D), cnt = 문서와 같음을 확인한 counts(...)."""
    P, pop, ev, side = built
    U = assign(pop); thr = threshold(n_now)
    U["kind"] = [ev.get((y, t), ("", ""))[0] for y, t in zip(U.cohort, U.ticker)]
    U["start"] = [ev.get((y, t), ("", ""))[1] for y, t in zip(U.cohort, U.ticker)]
    V, dropped = drop_rule8(U)
    need(dropped == len(RULE8), f"라벨을 뺀 사건이 {dropped}건이다")
    keep, drop = analyse(U, thr, draws), analyse(V, thr, draws)
    verdict, note = final(keep["판정"], drop["판정"])
    A, sg, cp = U.kind == "A", U.sig, U.cmp
    rec = lambda X: {k: v for k, v in measure(X, first_only(X), thr, draws).items() if k in ("신호 사건", "비교군 사건", "차이", "배수", "p", "정확 p")}

    def cell(m):
        r = lambda g: {"수": int((g & m).sum()), "사건": int((A & g & m).sum())}
        return {"신호": r(sg), "비교군": r(cp), "나머지 전체": r(~sg)}
    sec = [second_event(P, D["index"], t, k, y) if s or c else (False, False) for t, k, y, s, c in zip(U.ticker, U.market, U.cohort, sg, cp)]
    s2, end2 = np.array([x[0] for x in sec]), np.array([x[1] for x in sec])
    lay = U.assign(both=sg & cp).groupby(["cohort", "market", "size"]).agg(n=("ticker", "size"), sig=("sig", "sum"), both=("both", "sum")).reset_index()
    unc = U[U.kind.isin(["B", "C", "D"])]
    return {"판정": verdict, "판정 메모": note, "문턱": float(thr), "누적": max(FROZEN_N, n_now), "씨앗": SEED, "횟수": draws,
            "자료 부족": {k: cnt["합"][k] for k in ("재무 부족 확인", "재무 부족 미확인", "변동성 부족", "변동성 부족 중 확인 사건")},
            "8건을 사건으로 둠": keep, "8건의 라벨만 뺌": drop,
            "회사당 첫 사건(기록)": {"8건을 둠": rec(U), "8건을 뺌": rec(V)},
            "겹침": {"비율": float((sg & cp).sum() / sg.sum()), "층별": lay.astype({"sig": int, "both": int}).to_dict("records")},
            "Recall(기록)": {"신호": float((A & sg).sum() / A.sum()), "비교군": float((A & cp).sum() / A.sum())} if A.any() else None,
            "기록": {"전체": cell(sg | True), **{k: cell(U.market == k) for k in MARKETS}, **{f"시가총액 {z}": cell(U["size"] == z) for z in range(3)},
                    **{f"{a}~{b} 코호트": cell(U.cohort.between(a, b)) for a, b in ((2018, 2021), (2022, 2025), (2018, 2023), (2024, 2024), (2025, 2025))}},
            "불확실 분포": [dict(cohort=int(r.cohort), market=r.market, 구분=r.kind, 신호=bool(r.sig), 비교군=bool(r.cmp)) for r in unc.itertuples()],
            "2차 사건(기록)": {g: {"해당": int((s2 & m).sum()), "1차와 겹침": int((s2 & m & A).sum()), "중간에 거래가 끝남": int((end2 & m).sum())} for g, m in (("신호", sg), ("비교군", cp))},
            "따로 센 것": {str(y): {"주식분산 미달": side[y]["L"], "합병·자진 폐지": side[y]["M"]} for y in COHORTS},
            "소표본 사건별 표": [dict(cohort=int(r.cohort), ticker=r.ticker, start=r.start, 신호=bool(r.sig), 비교군=bool(r.cmp)) for r in U[A & (sg | cp)].itertuples()]
            if keep["소표본"] or drop["소표본"] else None}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("mode", choices=["check", "evaluate"]); ap.add_argument("--data-root", required=True)
    ap.add_argument("--out", default=str(HERE / "reports/2026-12-risk-state-eval/result.json")); a = ap.parse_args()
    root = HERE.parents[1]; git = lambda *x: subprocess.run(["git", "-C", str(root), *x], capture_output=True, text=True, encoding="utf-8").stdout.strip()
    env = check_env()
    if a.mode == "check":
        D = load(root, a.data_root); built = build(D); c = counts(*built[1:])
        print(json.dumps(c, ensure_ascii=False, indent=1)); compare(c); check_endpoint(built[0], D["index"], built[1]); print("입력 해시 · 환경 · 따로 센 수가 문서와 같다. 신호와 사건은 잇지 않았다.")
        return
    me = "research/strategy-lab/risk_state_eval.py"
    need(git("ls-files", me) and not git("status", "--porcelain", "--", me, RL + "reconcile_risk_event_ledger.py"), "코드가 커밋돼 있지 않다")
    from trials import count
    D = load(root, a.data_root); built = build(D); cnt = counts(*built[1:]); compare(cnt); check_endpoint(built[0], D["index"], built[1]); out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    try:
        f = open(out, "x", encoding="utf-8")                        # 한 번만: 이미 있으면 멈춘다
    except FileExistsError:
        raise Stop(f"이미 실행했다: {out.name}")
    head = {"사전등록 커밋": "0a2a446a09e8f62fc50666c503b1c7b5c361d709", "코드 커밋": git("rev-parse", "HEAD"), "환경": env,
            "입력": {k: v if isinstance(v, str) else v[1] for k, v in PINS.items()}}
    with f:
        try:
            res = evaluate(D, built, cnt, count("kr"))
        except Stop as e:                                           # 멈춘 사실만 남긴다. 중간 값은 쓰지 않는다
            json.dump({**head, "멈춤": str(e)}, f, ensure_ascii=False, indent=1)
            raise
        json.dump({**head, **res}, f, ensure_ascii=False, indent=1)
    print(res["판정"], res["판정 메모"])


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        sys.exit(f"멈춤: {e}")
