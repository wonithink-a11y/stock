"""놀이터(판정 아님): 미국 빅테크 4사 분기 설비투자 증가율 → 국내 반도체·전력 층의 k분기 뒤 매출 증가율(시장 중앙값 대비).
비교: 투자액 계열을 원형으로 민 값들 중 |상관| 이 실제 이상인 비율. 네트워크 없음."""
import datetime as dt, gzip, json, sys
from pathlib import Path
import numpy as np, pandas as pd
R = Path(__file__).resolve().parents[1] / "strategy-lab"; sys.path.insert(0, str(R))
import layer_money_flow_explore as m
CIK = {"MSFT": 789019, "GOOGL": 1652044, "AMZN": 1018724, "META": 1326801}
TAGS = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")


def quarterly(facts):
    """누적(연초~) 현금흐름을 3개월 값으로. 같은 기간이면 먼저 공시된 값."""
    v = {}
    for t in TAGS:
        for f in facts.get(t, {}).get("units", {}).get("USD", []):
            if f.get("start"):
                v.setdefault((pd.Timestamp(f["start"]), pd.Timestamp(f["end"])), f["val"])
    q = {}
    for (s, e), x in sorted(v.items()):
        d = (e - s).days
        if 80 <= d <= 100:
            q[e] = x
        elif 170 <= d <= 380:
            p = [(e2, y) for (s2, e2), y in v.items() if s2 == s and 80 <= (e - e2).days <= 100]
            if p:
                q.setdefault(e, x - p[0][1])
    return pd.Series({pd.Timestamp(k.date() - dt.timedelta(days=15)).to_period("Q"): x for k, x in q.items()}).sort_index()


cap = pd.DataFrame({n: quarterly(json.load(gzip.open(R / f"data/us-pit/raw/edgar_facts/{c}.json.gz"))["facts"]["us-gaap"]) for n, c in CIK.items()}).loc["2015Q1":]
print("결측 분기", cap.isna().sum().to_dict(), "끝", cap.index[-1], "빈 분기", [str(i) for i in cap.index[cap.isna().any(axis=1)]]); tot = cap.dropna().sum(axis=1)
tot = tot.reindex(pd.period_range(tot.index[0], tot.index[-1], freq="Q")); u = (tot / tot.shift(4) - 1).dropna()
print("4사 합 최근(10억달러)", (tot.tail(6) / 1e9).round(1).to_dict()); print("증가율", u.tail(6).round(2).to_dict())
files = [R / f"data/quarterly-multi/quarterly-multi-panel-{r}.jsonl" for r in ("11013", "11012", "11014", "11011")] + [R / "data/quarterly-multi/recent-2026/panel-recent.jsonl"]
G = m.growth(json.loads(l) for f in files for l in open(f, encoding="utf-8")).loc["2016Q1":]; mk = G.median(axis=1)
names = {(x["id"], i): x["name"] + " " + l["name"] for x in json.loads((m.ROOT / "config/industryMap.json").read_text(encoding="utf-8"))["maps"] for i, l in enumerate(x["layers"])}
L, _ = m.layers(); out = []
for k, ts in L.items():
    if k[0] not in ("semi", "power") or len(ts) < 2:
        continue
    d = G.reindex(columns=ts).median(axis=1) - mk
    for lag in range(5):
        x = pd.concat([u, d.shift(-lag)], axis=1).dropna(); a, b = x.to_numpy().T; r = np.corrcoef(a, b)[0, 1]
        sh = [np.corrcoef(np.roll(a, s), b)[0, 1] for s in range(4, len(a) - 3)]
        e = x.index.year <= 2022; ra, rb = (np.corrcoef(a[z], b[z])[0, 1] for z in (e, ~e))
        out.append({"layer": names[k], "lag": lag, "r": round(r, 2), "r2022": round(ra, 2), "r2023on": round(rb, 2), "nOn": int((~e).sum()), "shiftP": round((sum(abs(z) >= abs(r) for z in sh) + 1) / (len(sh) + 1), 2), "n": len(x)})
T = pd.DataFrame(out); print(T.pivot(index="layer", columns="lag", values="r")); [print(c, T.pivot(index="layer", columns="lag", values=c), sep="\n") for c in ("shiftP", "r2022", "r2023on")]; print(T.n.min(), T.n.max(), "칸", len(T))
(Path(__file__).with_name("us-capex-kr-layers-2026-12.json")).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
