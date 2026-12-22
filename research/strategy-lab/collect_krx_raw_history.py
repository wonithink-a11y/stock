"""KRX Open API 옛 일별 자료 원본 보관(2010~2019) — 2027-01-29 종료 전에 받아 둔다(2026-12-22 사용자 승인).

공공데이터포털(scripts/krx_rows.py)은 2020-01-02 부터라 그 앞은 여기서만 받을 수 있다. 응답 항목을 전부 글자 그대로 저장한다.

  python research/strategy-lab/collect_krx_raw_history.py            # 수집(재개 가능 — 받은 달은 건너뛴다)
  python research/strategy-lab/collect_krx_raw_history.py --report   # 현황 + 이미 가진 자료와 대조(네트워크 없음)

저장(gitignore): data/krx-raw/<이름>/YYYY-MM.parquet. 한 달의 모든 거래일을 받아야 파일을 쓴다 — 반쪽 달은 없다.
거래일은 코스피200 선물 일봉(.cache/kospi200_daily)에 있는 날. 거래일인데 빈 응답이면 empty.json 에 남긴다(교훈 75).
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "krx-raw"
SETS = {   # 이름: (경로, 첫 달, 끝 달) — 작은 것부터
    "gold": ("gen/gold_bydd_trd", "2014-03", "2019-12"),
    "etn": ("etp/etn_bydd_trd", "2014-11", "2018-12"),
    "stock-kospi": ("sto/stk_bydd_trd", "2010-01", "2015-12"),
    "stock-kosdaq": ("sto/ksq_bydd_trd", "2010-01", "2015-12"),
    "futures": ("drv/fut_bydd_trd", "2010-01", "2019-12"),
    "stock-futures-kospi": ("drv/eqsfu_stk_bydd_trd", "2010-01", "2019-12"),
    "stock-futures-kosdaq": ("drv/eqkfu_ksq_bydd_trd", "2015-08", "2019-12"),
}
WORKERS = 3
stop = threading.Event()
REPO = HERE.parents[1]


def load_key() -> str:
    if os.environ.get("KRX_OPENAPI_KEY"):
        return os.environ["KRX_OPENAPI_KEY"]
    for line in (REPO / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("KRX_OPENAPI_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KRX_OPENAPI_KEY 가 없다(환경변수 또는 .env)")


def fetch(key, path, day):
    for k in range(4):
        if stop.is_set():
            raise RuntimeError("중단됨")
        try:
            req = urllib.request.Request(f"https://data-dbg.krx.co.kr/svc/apis/{path}?basDd={day}",
                                         headers={"AUTH_KEY": key, "User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                rows = json.loads(r.read().decode("utf-8"))["OutBlock_1"]     # 항목이 없으면 오류 응답이다
            if any(r["BAS_DD"] != day for r in rows):
                raise ValueError(f"{day} 를 물었는데 다른 날이 왔다")            # 교훈 81
            return rows
        except Exception as e:                                                # noqa: BLE001
            if getattr(e, "code", None) in (401, 403, 429) or k == 3:         # 한도·권한이면 더 두드리지 않는다
                stop.set()
                raise RuntimeError(f"{path} {day}: {type(e).__name__} {e}") from None
            time.sleep(5 * (k + 1))


def trading_days():
    fs = [HERE / ".cache" / "kospi200_daily" / f"kospi200_{y}.parquet" for y in range(2010, 2020)]
    d = pd.concat([pd.read_parquet(f, columns=["BAS_DD"]) for f in fs]).BAS_DD.astype(str)
    return sorted(d.unique())


def collect():
    key, days, t0, n = load_key(), trading_days(), time.time(), 0
    ep = OUT / "empty.json"
    OUT.mkdir(parents=True, exist_ok=True)
    empty = json.loads(ep.read_text()) if ep.exists() else {}
    with ThreadPoolExecutor(WORKERS) as ex:
        for name, (path, a, b) in SETS.items():
            (OUT / name).mkdir(exist_ok=True)
            for mo in pd.period_range(a, b, freq="M").astype(str):
                f = OUT / name / f"{mo}.parquet"
                want = [d for d in days if d[:6] == mo.replace("-", "")]
                if f.exists() or f"{name}/{mo}" in empty:
                    continue
                got = list(ex.map(lambda d: fetch(key, path, d), want))
                n += len(want)
                none = [d for d, g in zip(want, got) if not g]
                if none:
                    empty[f"{name}/{mo}"] = none
                rows = [r for g in got for r in g]
                if rows:
                    tmp = f.with_suffix(".tmp")
                    pd.DataFrame(rows).to_parquet(tmp, index=False)
                    tmp.replace(f)
                if none:
                    ep.write_text(json.dumps(empty, indent=1))
                if mo.endswith("12"):
                    print(f"{name} ~{mo} · 이번 호출 {n} · {(time.time() - t0) / 60:.0f}분", flush=True)
    print("수집 완료", n)


def num(s):
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")


def load(name, months="20*"):
    return pd.concat([pd.read_parquet(f) for f in sorted((OUT / name).glob(f"{months}.parquet"))], ignore_index=True)


def compare(label, new, old, cols, key):
    old = old.assign(**{k: old[k].astype(str) for k in key})
    m = new.merge(old, on=key, suffixes=("", "_old"), how="outer", indicator=True)
    both = m[m._merge == "both"]
    bad = {c: int((~((num(both[c]) == num(both[c + "_old"])) | (num(both[c]).isna() & num(both[c + "_old"]).isna()))).sum()) for c in cols}
    print(f"대조 {label}: 공통 {len(both):,} · 한쪽만 {m._merge.value_counts().drop('both').to_dict()} · 다른 값 {bad}")


def report():
    days = trading_days()
    ep = OUT / "empty.json"
    empty = json.loads(ep.read_text()) if ep.exists() else {}
    for name, (_, a, b) in SETS.items():
        fs = sorted((OUT / name).glob("20*.parquet"))
        if not fs:
            print(name, "없음")
            continue
        d = pd.concat([pd.read_parquet(f, columns=["BAS_DD"]) for f in fs]).BAS_DD
        want = [x for x in days if a.replace("-", "") <= x[:6] <= b.replace("-", "")]
        none = [x for k, v in empty.items() if k.startswith(name + "/") for x in v]
        miss = sorted(set(want) - set(d) - set(none))
        print(f"{name}: {d.min()}~{d.max()} {d.nunique()}일 {len(d):,}행 · 빈 응답 {len(none)}일 {none[:1]}~{none[-1:]} · 아직 안 받음 {len(miss)}일")
    have = {n for n in SETS if any((OUT / n).glob("20*.parquet"))}
    if {"stock-kospi", "stock-kosdaq"} <= have:
        for n, mk in (("stock-kospi", "KOSPI"), ("stock-kosdaq", "KOSDAQ")):
            mos = {f.stem for f in (OUT / n).glob("20*.parquet")}
            old = pd.concat([pd.read_parquet(f) for f in sorted((HERE / "data/krx-pbr-history/daily").glob("*.parquet")) if f.stem in mos])
            new = load(n)
            compare(n, new, old[old.market == mk], ["TDD_CLSPRC", "FLUC_RT", "ACC_TRDVAL", "MKTCAP"], ["BAS_DD", "ISU_CD"])
            o, h, lo, c = (num(new[x]) for x in ("TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC", "TDD_CLSPRC"))
            t = o > 0
            print(f"  시가 있음 {t.mean():.1%} · 고저 범위를 벗어난 행 {int((t & ((o > h) | (o < lo) | (c > h) | (c < lo))).sum())}")
    if "futures" in have:
        new = load("futures")
        mos = {f.stem.replace("-", "") for f in (OUT / "futures").glob("20*.parquet")}
        old = pd.concat([pd.read_parquet(HERE / f".cache/kospi200_daily/kospi200_{y}.parquet") for y in range(2010, 2020)])
        old = old[old.BAS_DD.astype(str).str[:6].isin(mos)]
        compare("futures(코스피200)", new[new.PROD_NM == "코스피200 선물"], old, ["TDD_CLSPRC", "TDD_OPNPRC", "SETL_PRC", "ACC_TRDVOL"], ["BAS_DD", "ISU_CD", "MKT_NM"])


if __name__ == "__main__":
    report() if "--report" in sys.argv else collect()
