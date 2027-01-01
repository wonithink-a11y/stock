"""10배 도달 종목의 출발점과 매출·주식 수 분해(놀이터, 판정 아님). 쓰는 법: python nasdaq_tenbag_anatomy.py <임시 폴더> — 원자료는 저장소에 올리지 않는다."""
import sys,csv,json;import numpy as np,pandas as pd
sys.path.insert(0,'research/strategy-lab');import nasdaq_safe_filter as q
f,n=q.load();print(f.columns.tolist())
g=f[f.priced].copy()
def px(r):
    m=M[r.s];s=m['via'].get(str(r.y),r.s);h=[(x['date'][:10],float(x['adjClose']),float(x['close'])) for x in csv.DictReader(open(q.PX/f'{s}.csv',encoding='utf-8')) if x.get('close') and float(x['adjClose'] or 0)>0]
    d0=q.nc.DAYS[r.y][1];pre=[x for x in h if x[0]<=d0];w=[x for x in h if d0<x[0]<=q.END[r.y]];b=w[0][1]
    pk=max(w,key=lambda x:x[1]);i=w.index(pk);lo=min(x[1] for x in w[:i+1])/b
    first10=next((x[0] for x in w if x[1]>=10*b),None)
    return dict(px0=pre[-1][2],dd=pre[-1][1]/max(x[1] for x in pre[-252:])-1,m12=(pre[-1][1]/pre[-252][1]-1) if len(pre)>=252 else np.nan,pkd=pk[0],first10=first10,lo=lo,sym=s,hold10=sum(x[1]>=10*b for x in w))
M=json.loads((q.PX/'_match.json').read_text(encoding='utf-8'))
g=g.join(pd.DataFrame([px(r) for r in g.itertuples()],index=g.index))
g['name']=g['name'].str[:38]
g['rg']=pd.to_numeric(g.rev)/pd.to_numeric(g.rev0)-1;g['cashm']=pd.to_numeric(g.cash)/pd.to_numeric(g.mcap if 'mcap' in g else np.nan) if 'mcap' in g else np.nan
g.to_pickle(sys.argv[1]+'/ten.pkl')
pd.set_option('display.width',250)
c=['y','s','sym','name','sector','peak','ret','px0','dd','m12','lo','first10','pkd','hold10','c1','c2','c3','rev','rg']+(['mcap'] if 'mcap' in g else [])
t=g[g.peak>=10].sort_values(['y','peak']);print(t[c].round(2).to_string())
print('5~10배',g[(g.peak>=5)&(g.peak<10)][['y','s','name','sector','peak','ret']].round(1).to_string())
print(g.groupby('y').size().to_dict())

# ── 특징별 비율
S=sys.argv[1];g=pd.read_pickle(S+'/ten.pkl');g['t']=g.peak>=10
g['loss']=pd.to_numeric(g.op)<=0;g['low']=g.px0<3;g['deep']=g.dd<=-.5;g['small']=g.mcap<1.5e8;g['HC']=g.sector.eq('Health Care');g['Tech']=g.sector.eq('Technology');g['rup']=g.rg>=.25
for c in('unsafe','loss','low','deep','small','HC','Tech','rup'):
    if c=='unsafe': g[c]=g.judged&~g.safe
    a=g[g[c]];b=g[~g[c]];print(f"{c:7} 10배중 {g[g.t][c].mean():.0%} 전체중 {g[c].mean():.0%} | 있을때 10배 {a.t.mean():.1%} −70% {(a.ret<=-.7).mean():.0%} n{len(a)} | 없을때 10배 {b.t.mean():.1%} −70% {(b.ret<=-.7).mean():.0%}")
a=g[g.loss.fillna(False)&g.deep&g.small];print('적자+반토막+작음',len(a),'10배',round(a.t.mean()*100,1),'5배',round((a.peak>=5).mean()*100,1),'−70%',round((a.ret<=-.7).mean()*100),'평균',round(a.ret.mean()*100),'중앙',round(a.ret.median()*100))
print(a.groupby('y').agg(n=('t','size'),t=('t','sum'),bad=('ret',lambda x:round((x<=-.7).mean(),2)),mean=('ret','mean'),med=('ret','median')).round(2))
t=g[g.t];print('도중 최저 중앙',t.lo.median(),'−30% 넘게 먼저 빠짐',(t.lo<=.7).sum(),'/',len(t),'끝까지 10배',(t.ret>=9).sum(),'최고가 1년 안',[])
t=t.assign(mo=[(pd.Timestamp(a)-pd.Timestamp(f'{y}-04-28')).days/30.4 for a,y in zip(t.first10,t.y)]);print('10배까지 달',t.mo.round(0).sort_values().tolist())
print('회사 수',t.cik.nunique(),t.y.value_counts().to_dict())

# ── 매출·주식 수 배수(SEC companyfacts)
import urllib.request
import time
sys.path.insert(0,'research/sandbox');import sec_ftd
t=g[g.t].sort_values(['y','peak'])
REV=['RevenueFromContractWithCustomerExcludingAssessedTax','Revenues','RevenueFromContractWithCustomerIncludingAssessedTax','SalesRevenueNet']
C={}
def facts(c):
    if c not in C:
        r=urllib.request.Request(f'https://data.sec.gov/api/xbrl/companyfacts/CIK{int(c):010d}.json',headers={'User-Agent':sec_ftd.agent()})
        C[c]=json.loads(urllib.request.urlopen(r,timeout=40).read())['facts'];time.sleep(.3)
    return C[c]
def ttm(f,day):
    """day 까지 접수된 공시의 가장 최근 12개월 매출(연간+누적−전년누적)"""
    best=None
    for k in REV:
        u=f.get('us-gaap',{}).get(k,{}).get('units',{}).get('USD',[])
        u=[x for x in u if x['filed']<=day and 'start' in x]
        d={}
        for x in sorted(u,key=lambda x:x['filed']): d[(x['start'],x['end'])]=x['val']
        D=lambda a,b:(pd.Timestamp(b)-pd.Timestamp(a)).days
        an=[(e,s,v) for (s,e),v in d.items() if 340<D(s,e)<380]
        if not an: continue
        e,s,v=max(an);out=(e,v)
        for (s2,e2),v2 in d.items():
            if 0<=D(e,s2)<10 and D(s2,e2)<290 and e2>out[0]:
                pv=[v3 for (s3,e3),v3 in d.items() if abs(D(s3,s2)-365)<12 and abs(D(e3,e2)-365)<12]
                if pv: out=(e2,v+v2-pv[0])
        if best is None or out[0]>best[0]: best=out
    return best
def sh(f,day):
    u=f.get('dei',{}).get('EntityCommonStockSharesOutstanding',{}).get('units',{}).get('shares',[])
    d={}
    for x in u:
        if x['filed']<=day: d.setdefault((x['end'],x['filed']),[]).append(x['val'])
    if not d: return None
    k=max(d);return k[0],sum(set(d[k]))
for r in t.itertuples():
    try:
        f=facts(r.cik);d0=q.nc.DAYS[r.y][1];a,b=ttm(f,d0),ttm(f,r.pkd);s0,s1=sh(f,d0),sh(f,r.pkd)
        rv=b[1]/a[1] if a and b and a[1]>0 else None
        print(r.y,r.sym,r.pkd,'최고',round(r.peak,1),'매출',a,b,'매출배',rv and round(rv,2),'주식배',s0 and s1 and round(s1[1]/s0[1],2),s0,s1)
    except Exception as e: print(r.y,r.sym,type(e).__name__,str(e)[:80])

# ── 값이 2배가 된 다음 거래일에 샀다면
o=[]
for r in g[g.peak>=2].itertuples():
    w=[(x['date'][:10],float(x['adjClose'])) for x in csv.DictReader(open(q.PX/f'{r.sym}.csv',encoding='utf-8')) if float(x['adjClose'] or 0)>0]
    w=[x for x in w if q.nc.DAYS[r.y][1]<x[0]<=q.END[r.y]];i=next((i for i,x in enumerate(w) if x[1]>=2*w[0][1]),None)
    if i is not None and i+1<len(w): o.append((r.y,r.t,w[-1][1]/w[i+1][1]-1,w[min(i+253,len(w)-1)][1]/w[i+1][1]-1))
d=pd.DataFrame(o,columns=['y','ten','end','r12']);print('2배 뒤',len(d),int(d.ten.sum()),d[['end','r12']].agg(['mean','median']).round(3).to_dict(),'−50% 이하',round((d.end<=-.5).mean(),2))
