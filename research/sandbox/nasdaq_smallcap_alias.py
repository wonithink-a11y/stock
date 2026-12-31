#!/usr/bin/env python
"""명단 기호 → 나중에 바뀐 기호 후보(금융 제외). 가격 결과는 보지 않는다.

후보 순서: 명단 무렵(4·5월) 결제불이행 파일에서 그 기호였던 CUSIP 의 다른 기호 → SEC 현재 기호 → 발행사(CUSIP 앞 6자리)가 같은 다른 기호.
맞는지는 수집기가 '명단일 종가 2% 안'으로 가른다. 결제불이행 파일은 먼저 받아 둔다(sec_ftd.sec_get).

  python -X utf8 research/sandbox/nasdaq_smallcap_alias.py <us-pit/raw 폴더> <출력 json>
"""
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sec_ftd as sf  # noqa: E402

MAX = 3
KNOWN = {"HEC": ["TALK"], "QRTEA": ["QVCGA"], "ME": ["MEHCQ"], "SPKE": ["VIA"]}   # 자료에 안 나오는 개명(손으로 적음 — 쓰일지는 가격 일치가 정한다)


def scan(p):
    """{(CUSIP, 기호): 줄 수} — 파일 하나."""
    return p.stem, Counter((r[1], r[2]) for r in sf.rows(p.stem, p.parent))


def main():
    raw, dst = Path(sys.argv[1]), Path(sys.argv[2])
    f = pd.read_parquet(raw / "nasdaq_small_fin.parquet")
    f = f[~(pd.to_numeric(f.sic, errors="coerce").between(6000, 6999) | f.sector.eq("Finance"))]
    now = pd.read_parquet(raw / "nasdaq_small_events_meta.parquet").set_index("cik").tickers
    with ProcessPoolExecutor(6) as ex:
        S = dict(ex.map(scan, sorted((raw / "sec_ftd").glob("*.zip"))))
    by, iss = defaultdict(Counter), defaultdict(Counter)
    for c in S.values():
        for (cu, s), n in c.items():
            by[cu][s] += n
            iss[cu[:6]][s] += n
    out = {}
    for s, g in f.groupby("s"):
        cus = Counter()
        for y in g.y:
            for h in ("04a", "04b", "05a", "05b"):
                cus.update({cu: n for (cu, t), n in S.get(f"{y}{h}", {}).items() if t == s})
        a = [t for cu in cus for t, _ in by[cu].most_common()]
        a += [t for k in g.cik.dropna().unique() for t in now.get(k, "").split(",")]
        a += [t for cu in cus for t, _ in iss[cu[:6]].most_common()]
        bad = lambda t: (len(t) == 5 and t[-1] in "WURPON") or (t.startswith(s) and t[-1] != "Q")   # noqa: E731  신주인수권·우선주
        a = [t for t in dict.fromkeys(KNOWN.get(s, []) + a) if t and t.isalpha() and t not in (s, s + "Q") and not bad(t)][:MAX]
        if a:
            out[s] = a
    dst.write_text(json.dumps(out, indent=0), encoding="utf-8")
    print("파일", len(S), "기호", f.s.nunique(), "후보 있음", len(out))


if __name__ == "__main__":
    main()
