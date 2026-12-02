"""놀이터(S, 판정 아님): 미국 적립식 매수 시점 실험 묶음 (밤샘 2026-12-03).

공통: 매 거래일 1달러가 쌓인다. 기준 = 매일 종가에 전부 매수. 매수일이 아닌 날은 현금 대기
(이자 0 — 개인이 계좌에 그냥 두는 경우; --interest 면 ^IRX). 값 = 기간 끝 평가액 / 기준 − 1.
10년 창(1년 간격)의 중앙·최악·최고·이긴 비율. 대상 SPY·QQQ·IWM·^GSPC(1970~).

  weekday   요일 하나만(그 주 쌓인 돈 전부)
  monthday  한 달에 한 번: 첫 거래일·15일 이후 첫 거래일·마지막 거래일
  openclose 매일 시가 매수 vs 매일 종가 매수
  lumpsum   목돈(1년치)을 첫날 전부 vs 6·12·24개월 분할 — 36개월 뒤 평가액, 시작월 굴리기
실행: python research/sandbox/dca_timing_lab_us.py <실험> [--interest]
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

D = Path(__file__).resolve().parents[1] / "strategy-lab" / "data" / "us-daily"
SYMS = ["SPY", "QQQ", "IWM", "^GSPC"]
IRX = pd.read_parquet(D / "^IRX.parquet")["close"] / 100 / 252
INTEREST = "--interest" in sys.argv


def load(sym):
    d = pd.read_parquet(D / f"{sym}.parquet").dropna(subset=["close"])
    if sym == "^GSPC":
        d = d[d.index >= "1970-01-01"]
    adj = d["adjclose"] / d["close"] if d["adjclose"].notna().all() else 1.0
    return pd.DataFrame({"open": d["open"] * adj, "close": d["close"] * adj}).dropna()


def invest(px, mask, rate):
    """px·mask·rate 는 같은 길이 배열. 매일 1달러, mask 날 쌓인 현금 전부 매수."""
    sh = cash = 0.0
    for i in range(len(px)):
        cash = cash * (1 + rate[i]) + 1.0
        if mask[i]:
            sh += cash / px[i]
            cash = 0.0
    return sh * px[-1] + cash


def rate_of(idx):
    if not INTEREST:
        return np.zeros(len(idx))
    return IRX.reindex(idx).ffill().fillna(0).to_numpy()


def windows(df, variants, years=10):
    """variants: {이름: fn(df창) -> (가격배열, mask)}. 기준 = 종가·매일."""
    n = 252 * years
    out = []
    for s in range(0, len(df) - n, 252):
        w = df.iloc[s:s + n]
        r = rate_of(w.index)
        c = w["close"].to_numpy()
        base = invest(c, np.ones(len(w), bool), r)
        row = {}
        for k, fn in variants.items():
            px, m = fn(w)
            # 기간 끝 평가는 종가로 통일(시가 매수도 마지막 날 종가로 평가)
            v = invest(px, m, r)
            row[k] = (v / px[-1] * c[-1] if px is not c else v) / base - 1
        out.append(row)
    return pd.DataFrame(out)


def fmt_table(t):
    """'횟수' 가 든 행은 숫자, 나머지는 %."""
    return t.apply(lambda r: r.map(lambda v: f"{v:.1f}" if "횟수" in r.name else f"{v:+.1%}"), axis=1).to_string()


def summarize(name, w):
    t = pd.DataFrame({"10년창 중앙": w.median(), "최악": w.min(), "최고": w.max(), "이긴비율": (w > 0).mean()})
    print(f"\n== {name} · 10년창 {len(w)}개")
    print(t.to_string(float_format=lambda x: f"{x:+.2%}"))


def exp_weekday():
    names = ["월", "화", "수", "목", "금"]
    v = {names[k]: (lambda w, k=k: (w["close"].to_numpy(), (w.index.dayofweek == k))) for k in range(5)}
    for s in SYMS:
        summarize(s, windows(load(s), v))


def exp_monthday():
    def mk(kind):
        def fn(w):
            ym = w.index.to_period("M")
            s = pd.Series(range(len(w)), index=w.index)
            if kind == "첫날":
                pick = s.groupby(ym).min()
            elif kind == "마지막날":
                pick = s.groupby(ym).max()
            else:
                pick = s[w.index.day >= 15].groupby(ym[w.index.day >= 15]).min()
            m = np.zeros(len(w), bool)
            m[pick.to_numpy()] = True
            return w["close"].to_numpy(), m
        return fn
    v = {k: mk(k) for k in ("첫날", "15일", "마지막날")}
    for s in SYMS:
        summarize(s, windows(load(s), v))


def exp_openclose():
    v = {"시가매수": lambda w: (w["open"].to_numpy(), np.ones(len(w), bool))}
    for s in SYMS:
        df = load(s)
        if s == "^GSPC":
            df = df[df.index >= "1985-01-01"]   # 옛 지수 시가는 전일 종가 복사본이 섞인다
        summarize(s, windows(df, v))


def exp_lumpsum():
    """목돈 L = 252달러(1년치)를 시작일에 가짐. 일시금 vs k개월 균등 분할(남은 돈은 현금 대기).
    36개월(756거래일) 뒤 평가액 비교. 시작일은 21거래일 간격."""
    H = 756
    for s in SYMS:
        df = load(s)
        c = df["close"].to_numpy()
        rr = rate_of(df.index)
        res = {k: [] for k in (6, 12, 24)}
        for st in range(0, len(c) - H, 21):
            lump = 252 / c[st] * c[st + H - 1]
            for k in res:
                n = 21 * k
                sh = cash = 0.0
                cash = 252.0
                per = 252.0 / n
                for i in range(n):
                    cash *= 1 + rr[st + i]
                    buy = min(per, cash) if i < n - 1 else cash
                    sh += buy / c[st + i]
                    cash -= buy
                val = sh * c[st + H - 1] + cash
                res[k].append(val / lump - 1)
        t = pd.DataFrame({f"{k}개월 분할": pd.Series(v) for k, v in res.items()})
        summ = pd.DataFrame({"중앙(분할/일시금−1)": t.median(), "최악": t.min(), "최고": t.max(),
                             "분할이 이긴 비율": (t > 0).mean()})
        print(f"\n== {s} · 시작 {len(t)}회(월 간격) · 3년 뒤 평가")
        print(summ.to_string(float_format=lambda x: f"{x:+.2%}"))


def exp_trend():
    """전일 종가가 200일 이동평균 아래일 때만 / 위일 때만 매수(쌓인 돈 전부)."""
    def mk(below):
        def fn(w):
            m = (w["c1"] < w["ma200"]) if below else (w["c1"] >= w["ma200"])
            return w["close"].to_numpy(), m.to_numpy()
        return fn
    for s in SYMS:
        df = load(s)
        df["c1"] = df["close"].shift(1)
        df["ma200"] = df["close"].rolling(200).mean().shift(1)
        df = df.dropna()
        summarize(s, windows(df, {"200일선 아래만": mk(True), "200일선 위만": mk(False)}))


def exp_vix():
    """전일 VIX ≥ 20·25·30 인 날만 매수. VIX 1990~."""
    vix = pd.read_parquet(D / "^VIX.parquet")["close"]
    for s in SYMS:
        df = load(s)
        df["v1"] = vix.reindex(df.index).ffill().shift(1)
        df = df.dropna()
        v = {f"VIX≥{t}": (lambda w, t=t: (w["close"].to_numpy(), (w["v1"] >= t).to_numpy())) for t in (20, 25, 30)}
        print(f"  {s} VIX 날 비율: " + ", ".join(f"≥{t} {(df['v1'] >= t).mean():.0%}" for t in (20, 25, 30)))
        summarize(s, windows(df, v))


def exp_lev():
    """일간 2배 합성(2r − (차입 ^IRX + 보수 0.95%)/252) 매일 적립 vs 1배 매일 적립.
    값 = 2배 평가액 / 1배 평가액 − 1. 적립 계좌의 최대 낙폭(평가액 / 누적 납입)도 같이 본다."""
    for s in SYMS:
        df = load(s)
        r = df["close"].pct_change().fillna(0)
        irx = IRX.reindex(df.index).ffill().fillna(0)
        lev = (1 + 2 * r - (irx + 0.0095 / 252)).cumprod()
        n = 2520
        rows = []
        for st in range(0, len(df) - n, 252):
            sl = slice(st, st + n)
            p1, p2 = df["close"].to_numpy()[sl], lev.to_numpy()[sl]
            def path(p):
                sh = np.cumsum(1.0 / p)
                val = sh * p
                paid = np.arange(1, len(p) + 1)
                return val[-1], (val / paid).min() - 1
            v1, dd1 = path(p1)
            v2, dd2 = path(p2)
            rows.append({"2배/1배−1": v2 / v1 - 1, "1배 최악 원금대비": dd1, "2배 최악 원금대비": dd2})
        t = pd.DataFrame(rows)
        print(f"\n== {s} · 10년창 {len(t)}개")
        print(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max(),
                            "양수 비율": (t > 0).mean()}).to_string(float_format=lambda x: f"{x:+.1%}"))


def exp_trendhold():
    """매일 1달러 적립. 전일 종가 < 200일선이면 보유분 전부 그날 종가에 팔고 현금 보유(새 돈도 현금),
    전일 종가 ≥ 200일선이면 현금 전부 매수. 거래 비용 편도 5bp. 기준 = 매일 적립·보유.
    원금대비 최악(평가액/누적 납입 − 1)도 같이."""
    for s in SYMS:
        df = load(s)
        c = df["close"].to_numpy()
        above = (df["close"].shift(1) >= df["close"].rolling(200).mean().shift(1)).to_numpy()
        rr = rate_of(df.index)
        n = 2520
        rows = []
        for st in range(200, len(c) - n, 252):
            sh = cash = sh0 = 0.0
            dd = dd0 = 0.0
            trades = 0
            for k, i in enumerate(range(st, st + n)):
                cash = cash * (1 + rr[i]) + 1.0
                sh0 += 1.0 / c[i]
                if above[i]:
                    if cash > 0:
                        sh += cash * (1 - 5e-4) / c[i]
                        cash = 0.0
                elif sh > 0:
                    cash += sh * c[i] * (1 - 5e-4)
                    sh = 0.0
                    trades += 1
                paid = k + 1
                dd = min(dd, (sh * c[i] + cash) / paid - 1)
                dd0 = min(dd0, sh0 * c[i] / paid - 1)
            v = sh * c[st + n - 1] + cash
            v0 = sh0 * c[st + n - 1]
            rows.append({"추세/보유−1": v / v0 - 1, "보유 최악 원금대비": dd0, "추세 최악 원금대비": dd,
                         "매도 횟수/년": trades / 10})
        t = pd.DataFrame(rows)
        print(f"\n== {s} · 10년창 {len(t)}개")
        print(fmt_table(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max()})))


def exp_fx():
    """원화 투자자: 매일 1만원 적립(원화 현금 대기, 이자 0). 기준 = 매일 그날 환율로 SPY 매수.
    변형 = 전일 USDKRW < 그 200일선(원화 강세)일 때만 쌓인 원화 전부 매수 / 반대(원화 약세)만.
    평가는 원화(마지막 날 환율). KRW=X 2003~."""
    fx = pd.read_parquet(D / "KRW=X.parquet")["close"]
    for s in ["SPY", "QQQ", "IWM"]:
        df = load(s)
        df["fx"] = fx.reindex(df.index).ffill()
        df["fx1"] = df["fx"].shift(1)
        df["fxma"] = df["fx"].rolling(200).mean().shift(1)
        df = df.dropna()
        df = df[(df["fx"] > 500) & (df["fx"] < 3000)]   # 야후 환율 이상치 방어
        df["krw_px"] = df["close"] * df["fx"]
        def mk(strong):
            def fn(w):
                m = (w["fx1"] < w["fxma"]) if strong else (w["fx1"] >= w["fxma"])
                return w["krw_px"].to_numpy(), m.to_numpy()
            return fn
        n = 2520
        out = []
        for st in range(0, len(df) - n, 252):
            w = df.iloc[st:st + n]
            px = w["krw_px"].to_numpy()
            z = np.zeros(len(w))
            base = invest(px, np.ones(len(w), bool), z)
            out.append({k: invest(*mk(v)(w), z) / base - 1 for k, v in (("원화강세만", True), ("원화약세만", False))})
        summarize(f"{s} (원화, {df.index[0]:%Y}~)", pd.DataFrame(out))


def exp_takeprofit():
    """매일 1달러 적립. 계좌 수익률(평가액/이번 회차 투입원금 − 1) ≥ T 이면 전량 매도(편도 5bp),
    현금은 다음 날부터 다시 매일 적립하듯 '현금 → 매일 1/20씩 재투입'(20거래일에 나눠 다시 산다).
    T = 10·20·50%. 기준 = 매일 적립 보유. 세금 없음(국내 해외주식 양도세 22% 를 넣으면 더 불리)."""
    for s in SYMS:
        df = load(s)
        c = df["close"].to_numpy()
        n = 2520
        rows = []
        for st in range(0, len(c) - n, 252):
            row = {}
            base = np.sum(1.0 / c[st:st + n]) * c[st + n - 1]
            for T in (0.10, 0.20, 0.50):
                sh = cash = 0.0
                cost = 0.0      # 이번 회차 투입 원금
                pend = 0.0      # 재투입 대기 현금
                step = 0.0
                sells = 0
                for i in range(st, st + n):
                    cash += 1.0
                    if pend > 0:
                        x = min(step, pend)
                        pend -= x
                        cash += x
                    sh += cash * (1 - 5e-4) / c[i]
                    cost += cash
                    cash = 0.0
                    if cost > 0 and sh * c[i] / cost - 1 >= T:
                        pend += sh * c[i] * (1 - 5e-4)
                        step = pend / 20
                        sh = cost = 0.0
                        sells += 1
                v = sh * c[st + n - 1] + pend
                row[f"+{int(T*100)}% 익절"] = v / base - 1
                row[f"+{int(T*100)}% 매도횟수"] = sells
            rows.append(row)
        t = pd.DataFrame(rows)
        print(f"\n== {s} · 10년창 {len(t)}개")
        print(fmt_table(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max()})))


def exp_rebal():
    """60/40(SPY/IEF, 2002~) 매일 1달러 적립. A = 새 돈으로만 비중 맞추기(모자란 쪽 매수, 매도 없음).
    B = 새 돈 60/40 고정 + 연 1회(첫 거래일) 매도 포함 리밸런싱(매매분 편도 5bp).
    C = 새 돈 60/40 고정, 리밸런싱 없음. 값 = 기준 C 대비, 원금대비 최악도."""
    a = load("SPY")["close"]
    b = load("IEF")["close"]
    df = pd.concat({"a": a, "b": b}, axis=1).dropna()
    n = 2520
    rows = []
    for st in range(0, len(df) - n, 252):
        w = df.iloc[st:st + n]
        pa, pb = w["a"].to_numpy(), w["b"].to_numpy()
        first = ~w.index.year.duplicated()
        out = {}
        for mode in ("C", "A", "B"):
            sa = sb = 0.0
            dd = 0.0
            for i in range(n):
                va, vb = sa * pa[i], sb * pb[i]
                if mode == "A":
                    tot = va + vb + 1.0
                    need_a = max(0.0, 0.6 * tot - va)
                    xa = min(1.0, need_a)
                    sa += xa / pa[i]
                    sb += (1.0 - xa) / pb[i]
                else:
                    sa += 0.6 / pa[i]
                    sb += 0.4 / pb[i]
                    if mode == "B" and first[i] and i > 0:
                        va, vb = sa * pa[i], sb * pb[i]
                        tgt = 0.6 * (va + vb)
                        tr = abs(va - tgt)
                        tot = va + vb - 2 * tr * 5e-4
                        sa, sb = 0.6 * tot / pa[i], 0.4 * tot / pb[i]
                dd = min(dd, (sa * pa[i] + sb * pb[i]) / (i + 1) - 1)
            out[mode] = (sa * pa[-1] + sb * pb[-1], dd)
        rows.append({"새돈비중맞춤/고정−1": out["A"][0] / out["C"][0] - 1,
                     "연1회리밸/고정−1": out["B"][0] / out["C"][0] - 1,
                     "고정 최악 원금대비": out["C"][1], "새돈맞춤 최악": out["A"][1], "연1회 최악": out["B"][1]})
    t = pd.DataFrame(rows)
    print(f"\n== SPY/IEF 60/40 · {df.index[0]:%Y}~ · 10년창 {len(t)}개")
    print(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max()}).to_string(
        float_format=lambda x: f"{x:+.2%}"))


def exp_valueavg():
    """가치 평균법(월 단위, 예산 같게). 매달 21달러가 예비 계좌로 들어온다(이자 0).
    목표 평가액 V_m = 21 × Σ_{k<m} (1+g)^k, g = 월 0.6%. 매달 말 (V_m − 현재 평가액)만큼 예비금에서 매수
    (예비금 한도, 음수면 매도 없음 / 매도 허용 두 갈래). 기준 = 매달 말 21달러 정액 매수.
    값 = 10년 끝(평가액+예비금) / 기준 − 1."""
    g = 0.006
    for s in SYMS:
        m = load(s)["close"].resample("ME").last().dropna().to_numpy()
        n = 120
        rows = []
        for st in range(0, len(m) - n, 12):
            p = m[st:st + n]
            base = np.sum(21.0 / p) * p[-1]
            row = {}
            for sell in (False, True):
                sh = res = 0.0
                for k in range(n):
                    res += 21.0
                    tgt = 21.0 * ((1 + g) ** (k + 1) - 1) / g
                    x = tgt - sh * p[k]
                    if x > 0:
                        x = min(x, res)
                    elif not sell:
                        x = 0.0
                    sh += x / p[k]
                    res -= x
                row["매도허용" if sell else "매수만"] = (sh * p[-1] + res) / base - 1
                row[("매도허용" if sell else "매수만") + " 끝 예비금비율"] = res / (sh * p[-1] + res)
            rows.append(row)
        t = pd.DataFrame(rows)
        print(f"\n== {s} · 10년창 {len(t)}개")
        print(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max(),
                            "이긴비율": (t > 0).mean()}).to_string(float_format=lambda x: f"{x:+.1%}"))


def exp_levtrend():
    """2배 합성(차입 IRX + 보수 0.95%) × 200일선(기초지수 기준) 매도/재매수 적립 vs 1배 매일 적립 보유.
    갈래: 1배 보유(기준) · 2배 보유 · 1배+200일선 · 2배+200일선. 편도 5bp, 현금 이자 0."""
    for s in ["^GSPC", "SPY", "QQQ"]:
        df = load(s)
        c = df["close"]
        r = c.pct_change().fillna(0)
        irx = IRX.reindex(df.index).ffill().fillna(0)
        p2 = (1 + 2 * r - (irx + 0.0095 / 252)).cumprod().to_numpy()
        p1 = c.to_numpy()
        above = (c.shift(1) >= c.rolling(200).mean().shift(1)).to_numpy()
        n = 2520
        rows = []
        for st in range(200, len(p1) - n, 252):
            def run(p, trend):
                sh = cash = 0.0
                dd = 0.0
                for k, i in enumerate(range(st, st + n)):
                    cash += 1.0
                    if not trend or above[i]:
                        if cash > 0:
                            sh += cash * (1 - 5e-4) / p[i]
                            cash = 0.0
                    elif sh > 0:
                        cash += sh * p[i] * (1 - 5e-4)
                        sh = 0.0
                    dd = min(dd, (sh * p[i] + cash) / (k + 1) - 1)
                return sh * p[st + n - 1] + cash, dd
            b, bdd = run(p1, False)
            row = {"1배 보유 최악 원금대비": bdd}
            for name, p, tr in (("2배 보유", p2, False), ("1배+200일선", p1, True), ("2배+200일선", p2, True)):
                v, d = run(p, tr)
                row[name + " /기준−1"] = v / b - 1
                row[name + " 최악 원금대비"] = d
            rows.append(row)
        t = pd.DataFrame(rows)
        print(f"\n== {s} · 10년창 {len(t)}개")
        print(pd.DataFrame({"중앙": t.median(), "최악": t.min(), "최고": t.max(),
                            "양수비율": (t > 0).mean()}).to_string(float_format=lambda x: f"{x:+.1%}"))


def exp_schd():
    """SCHD(2011-10~) 매일 적립 vs SPY 매일 적립(배당 재투자, adjclose)."""
    a, b = load("SCHD")["close"], load("SPY")["close"]
    df = pd.concat({"schd": a, "spy": b}, axis=1).dropna()
    for yrs in (5, 10):
        n = 252 * yrs
        out = []
        for st in range(0, len(df) - n, 63):
            w = df.iloc[st:st + n]
            v = {k: np.sum(1.0 / w[k].to_numpy()) * w[k].iloc[-1] for k in ("schd", "spy")}
            out.append(v["schd"] / v["spy"] - 1)
        t = pd.Series(out)
        print(f"SCHD/SPY−1 · {yrs}년 창 {len(t)}개(분기 간격): 중앙 {t.median():+.1%} · 최악 {t.min():+.1%} · 최고 {t.max():+.1%} · SCHD 이긴 비율 {(t > 0).mean():.0%}")


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    print(f"(현금 이자: {'^IRX' if INTEREST else '0'})")
    {"weekday": exp_weekday, "monthday": exp_monthday, "openclose": exp_openclose,
     "lumpsum": exp_lumpsum, "trend": exp_trend, "vix": exp_vix, "lev": exp_lev,
     "trendhold": exp_trendhold, "fx": exp_fx,
     "takeprofit": exp_takeprofit, "rebal": exp_rebal,
     "valueavg": exp_valueavg, "levtrend": exp_levtrend, "schd": exp_schd}[sys.argv[1]]()
