"""tenbag_basket_kr.py 검산 — 폐지 명단 대조·단순 반복 재계산·3배 종목 수별 손익.
  python tenbag_basket_kr_check.py <--dump 로 저장한 pkl> data/backfill/universe/a1b/delisted.jsonl"""
import pandas as pd,numpy as np,json,sys
from collections import Counter
d=pd.read_pickle(sys.argv[1]); t=lambda c:d[c].eq(True); k=d.known
safe=k&t("F3")&t("F4")&t("F5"); R={"U":k,"safe":safe,"safeG":safe&t("F2"),"Q":k&t("Q"),"F2":k&t("F2"),"F1":k&t("F1"),"bad":k&~t("F5")&~t("F4")}
for n,m in R.items():
    g=d[m]; y=((g.groupby("y").end.mean()-1)*100).round(1)
    print(n,"해별평균",y.to_dict(),"평균",y.mean().round(1),"2023뺌",y[:-1].mean().round(1),"| -70%이하 중 폐지",f"{int((g.off&(g.end<=.3)).sum())}/{int((g.end<=.3).sum())}", "폐지",int(g.off.sum()),"부실",int(g.bad_off.sum()),"폐지종목 끝값 중앙",g.end[g.off].median().round(2))
rng=np.random.default_rng(3)
for n in("U","safe","Q"):
    a=[];h=[]
    for y,g in d[R[n]].groupby("y"):
        for _ in range(3000):
            v=rng.choice(g.end.to_numpy(),10,replace=False); a.append(v.mean()*.99665); h.append((v>=3).sum())
    a=np.array(a);h=np.array(h)
    print(n,"단순반복 평균만원",round((a.mean()-1)*500),"손실%",round((a<1).mean()*100,1),*(f"| 3배 {q}개: 비율{(c:=(h==q) if q<2 else (h>=2)).mean()*100:.0f}% 손실{(a[c]<1).mean()*100:.0f}% 중앙{(np.median(a[c])-1)*500:+.0f}만" for q in(0,1,2)))
L={}
for l in open(sys.argv[2],encoding="utf-8"):
    r=json.loads(l); L[r.get("ticker") or r.get("code")]=r
o=d[d.off].drop_duplicates("t"); f=[x for x in o.t if x in L]
print("사라진 회사",len(o),"명단에 있음",len(f),"없음",[(x,n) for x,n in zip(o.t,o.name) if x not in L][:20])
key=[c for c in next(iter(L.values())) if "eason" in c or "사유" in c]; print(key)
if key: print("safe",Counter(L[x][key[0]] for x in d[safe&d.off].drop_duplicates("t").t if x in L).most_common(12)); print("U",Counter(L[x][key[0]] for x in d[k&d.off].drop_duplicates("t").t if x in L).most_common(12))
print(d[safe&d.bad_off][["y","t","name","end"]].to_string())
