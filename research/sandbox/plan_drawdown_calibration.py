"""낙폭 한도 보정(신호 시험 아님, 판정 아님) — **무작위 종목**에 모의 계획 규칙을 붙이면 한 해 최대 낙폭이 얼마나 나오나.

    python -X utf8 research/sandbox/plan_drawdown_calibration.py 0.4 40     # 노출 한도, 해마다 반복 수

규칙: 1회 손실 1% · 손절 3×ATR · 목표 1.5R 에서 절반 · 나머지는 종가 < 20일 평균 · 전날 시총 상위 350 에서 하루 최대 3개 · 폐지 종목 포함.
한계: 종가로만 판단(장중 손절·갭 밀림 없음) · ATR = 1.5 × 14일 평균 절대 등락률(어림) · 해마다 새로 시작 · 비용 매수 9bp + 매도 25bp.
용도는 '아무 실력이 없어도 걸리는 한도'를 피하는 것뿐이다. 수익률은 일부러 안 낸다.
"""
import numpy as np, sys, random, math, time
z=np.load('research/strategy-lab/.cache/krx_daily_panel.npz',allow_pickle=True)
D=z['dates']; i0=int(np.searchsorted(D,np.datetime64('2015-10-01'))); D=D[i0:]
R=z['R'][i0:].astype(float); M=z['MCAP'][i0:].astype(float)
last=np.where(np.isfinite(R),np.arange(len(D))[:,None],-1).max(0)
R0=np.nan_to_num(R,nan=0.); R0=np.clip(R0,-.99,.31); P=np.cumprod(1+R0,0)
def roll(x,n): c=np.cumsum(np.vstack([np.zeros((1,x.shape[1])),x]),0); o=np.full_like(x,np.nan); o[n-1:]=(c[n:]-c[:-n])/n; return o
MA=roll(P,20); ATR=1.5*roll(np.abs(R0),14)
mk=np.array([np.nansum(np.nan_to_num(M[t-1])*R0[t])/np.nansum(M[t-1]) if t else 0. for t in range(len(D))])
V=np.array([np.log1p(mk[t-19:t+1]).std(ddof=1)*math.sqrt(252)*100 if t>=20 else np.nan for t in range(len(D))])
yr=D.astype('datetime64[Y]').astype(int)+1970
uni=[np.argsort(-np.nan_to_num(M[t-1]))[:350] if t else None for t in range(len(D))]
def sim(y,f,vol,rng):
    T=np.flatnonzero(yr==y); cash=1.; pos={}; pk=1.; mdd=0.
    for t in T:
        for j in list(pos):
            q,e,st,tg,h=pos[j]; p=P[t,j]
            if t>=last[j] or p<=st or (h and p<MA[t,j]): cash+=q*p*(1-.0025); del pos[j]
            elif not h and p>=tg: cash+=q/2*p*(1-.0025); pos[j]=(q/2,e,st,tg,1)
        ex=sum(v[0]*P[t,j] for j,v in pos.items()); eq=cash+ex
        pk=max(pk,eq); mdd=max(mdd,1-eq/pk)
        if vol and V[t-1]>=vol: continue
        for _ in range(3):                                  # 하루 최대 3개
            j=int(uni[t][rng.randrange(350)]); a=ATR[t,j]
            if j in pos or not np.isfinite(R[t,j]) or not .004<a<.3: continue
            w=min(.01/(3*a),.3)
            if ex+w>f: continue
            p=P[t,j]; pos[j]=(w/p,p,p*(1-3*a),p*(1+4.5*a),0); cash-=w*1.0009; ex+=w
    return mdd*100
t0=time.time(); f=float(sys.argv[1]); n=int(sys.argv[2])
for vol in (0,60):
    res={y:np.array([sim(y,f,vol,random.Random(y*1000+k)) for k in range(n)]) for y in range(2016,2027)}
    al=np.concatenate(list(res.values())); no26=np.concatenate([v for y,v in res.items() if y<2026])
    pr=lambda a:' '.join(f'{x}%:{(a>=x).mean()*100:.0f}' for x in (6,8,10,12,15,20))
    print(f'노출 {f:.0%} 변동성한도 {vol or "없음"} | 전체 중앙 {np.median(al):.1f} [{pr(al)}] | 2016~23 [{pr(np.concatenate([res[y] for y in range(2016,2024)]))}] | 2024 [{pr(res[2024])}] | 2025~ [{pr(np.concatenate([res[2025],res[2026]]))}]')
    print('   연도별 중앙', {y:round(float(np.median(v)),1) for y,v in res.items()})
if f==.6:
    print('시장 변동성 연도별: 중앙/최고', {y:(round(float(np.nanmedian(V[yr==y]))),round(float(np.nanmax(V[yr==y])))) for y in range(2016,2027)})
    q=V[(yr>=2016)]; print('60 이상인 날 %', {y:round(float((V[yr==y]>=60).mean()*100)) for y in range(2016,2027)}, '40 이상', {y:round(float((V[yr==y]>=40).mean()*100)) for y in range(2016,2027)})
    print('2016~ 상위 20·10·5 퍼센트 선', np.nanpercentile(q,[80,90,95]).round())
print(f'{time.time()-t0:.0f}초')
