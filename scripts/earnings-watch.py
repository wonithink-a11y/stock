#!/usr/bin/env python3
"""새 실적이 나온 회사만 다시 판정하는 '살펴볼 명단' (국내 12월 결산, 기록·알림 전용 — 추천·주문 아님).

  python scripts/earnings-watch.py [--msg 파일]     # Actions(earnings-watch.yml)가 평일 아침 1회
  알림 전송은 scripts/breakout-scan.py --notify 파일 을 같이 쓴다.

조건은 놀이터 checklist-quality-cheap-2027-01.md 의 '④에서 배당 뺌'. 그 시험은 해마다 5월 말 한 번 뽑은 것이라
공시마다 판정하는 이 기록과 다른 전략이다 — 성과를 섞지 않는다(GPT 토론 2회, 2027-01-02).

  예비  '손익 30% 변동' 공시의 감사 전 숫자로 잰 것(유동비율은 직전 보고서 값). 관찰용.
  통과  사업보고서로 모든 조건 충족. PER 은 이때와 4월 전체 재판정 때만 잰다 — 올랐다고 빼지 않는다.
  주의  누적 영업이익이 전년 같은 기간보다 줄었다(첫 번째).   탈락  두 보고서 연속 줄었다.
  표시만: 부채·유동비율 이탈, 순이익 > 영업이익 2배(일회성 의심). 탈락 조건이 아니다.

값이 없으면 통과시키지 않는다. 전년 비교는 같은 보고서 안의 전년 칸으로만 한다(연결·별도가 섞이지 않게).
받은 숫자는 data/earnings-watch/accounts.jsonl 에 쌓고 매일은 목록에서 접수번호가 새로운 회사만 받는다 — Actions 에서 DART 는 초당 20KB 라
전 회사(약 195MB)를 매일 받으면 30분 제한에 걸린다(2027-01-02 실측). 첫 자료는 PC 에서 채웠다.
상태 docs/data/earnings-watch.json · 바뀐 기록 data/earnings-watch/log.jsonl(덧붙이기만).
ponytail: 12월 결산만. 다른 결산월(약 2%)은 보고서 순서가 달라 뺐다 — 필요하면 결산월별로 연도를 맞춘다.
"""
import json
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "research/sandbox"), str(ROOT / "research/strategy-lab")]
STATE = ROOT / "docs/data/earnings-watch.json"
LOG = ROOT / "data/earnings-watch/log.jsonl"
CACHE = ROOT / "data/earnings-watch/accounts.jsonl"     # 첫 줄 = 한 번이라도 물어본 회사, 나머지 = 회사·연도·보고서별 값
UNIVERSE = ROOT / "data/backfill/universe/a1a/current.jsonl"
KST = timezone(timedelta(hours=9))
QUARTERS = ("11013", "11012", "11014")       # 1분기 · 반기 · 3분기
QNAME = {"11013": "1분기", "11012": "상반기", "11014": "1~3분기"}
MIN_MCAP, MIN_VAL, MIN_COVER = 5e10, 1e8, 2000
OVERLAP = 10                                  # 공시 목록을 다시 보는 날 수
CHUNK = 50


# ───────── 판정(네트워크 없음) ─────────
def num(s):
    s = str(s or "").replace(",", "").strip()
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None


def account(rows):
    """주요계정 한 회사·한 보고서 → 값. 연결이 있으면 연결, 없으면 별도."""
    fs = "CFS" if any(r["fs_div"] == "CFS" and r["sj_div"] == "IS" for r in rows) else "OFS"
    rows = [r for r in rows if r["fs_div"] == fs]

    def g(name, col, sj):
        r = next((r for r in rows if r["sj_div"] == sj and r["account_nm"].replace(" ", "").startswith(name)), None)
        return num(r.get(col)) if r else None
    o = {"rcept": rows[0]["rcept_no"], "fs": fs, "ca": g("유동자산", "thstrm_amount", "BS"), "cl": g("유동부채", "thstrm_amount", "BS"),
         "li": g("부채총계", "thstrm_amount", "BS"), "eq": g("자본총계", "thstrm_amount", "BS")}
    if rows[0]["reprt_code"] == "11011":
        o |= {"rev": g("매출액", "thstrm_amount", "IS"), "op": g("영업이익", "thstrm_amount", "IS"),
              "ni": g("당기순이익", "thstrm_amount", "IS"), "ni1": g("당기순이익", "frmtrm_amount", "IS"), "ni2": g("당기순이익", "bfefrmtrm_amount", "IS")}
    else:       # 1분기는 누적 칸이 비어 있을 수 있다 — 그때는 석 달 값이 곧 누적이다
        add = lambda a, b: v if (v := g("영업이익", a, "IS")) is not None else g("영업이익", b, "IS") if rows[0]["reprt_code"] == "11013" else None  # noqa: E731
        o |= {"cum": add("thstrm_add_amount", "thstrm_amount"), "cum0": add("frmtrm_add_amount", "frmtrm_amount")}
    return o


def report(nm):
    """공시 제목 → (연도, 보고서 코드). 12월 결산의 정기보고서가 아니면 None. 정정도 같은 보고서다."""
    m = re.search(r"(사업|반기|분기)보고서\s*\((\d{4})\.(\d\d)\)", nm)
    c = m and {("사업", "12"): "11011", ("분기", "03"): "11013", ("반기", "06"): "11012", ("분기", "09"): "11014"}.get((m[1], m[3]))
    return (int(m[2]), c) if c else None


def todo(filed, cache, asked, corp, year):
    """받아야 할 (연도, 코드) → 회사들. 목록에 새 접수번호가 있거나, 처음 보는 회사면 최근 2년 연간과 올해·작년 분기 전부."""
    jobs = {}
    for t, no, nm in filed:
        k = report(nm)
        if t in corp and k and k[0] >= year - 2 and no > cache.get((t, *k), {}).get("rcept", ""):
            jobs.setdefault(k, set()).add(corp[t])
    for co in set(corp.values()) - asked:
        for k in [(year - 2, "11011"), (year - 1, "11011")] + [(y, c) for y in (year - 1, year) for c in QUARTERS]:
            jobs.setdefault(k, set()).add(co)
    return jobs


def div(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def peers(annual, px, sec):
    """업종 기준: PER = 흑자 회사 시총 합 ÷ 순이익 합, 영업이익률 = 단순 평균. 각 회사의 그날까지 최신 연간 값."""
    b = {}
    for t, (_, a) in annual.items():
        p = px.get(t)
        if not p or p["mcap"] < MIN_MCAP or p["val"] < MIN_VAL:
            continue
        s = b.setdefault(sec[t], [0., 0., 0, []])
        if a["ni"] and a["ni"] > 0:
            s[0], s[1], s[2] = s[0] + p["mcap"], s[1] + a["ni"], s[2] + 1
        m = div(a["op"], a["rev"])
        if m is not None and -1 <= m <= 1:
            s[3].append(m)
    return {k: {"per": v[0] / v[1], "opm": sum(v[3]) / len(v[3]), "n": v[2]} for k, v in b.items() if v[1] > 0 and v[3]}


def judge(a, p, pe):
    """연간 값 a · 시세 p · 업종 기준 pe → (못 맞춘 조건, 숫자). 값이 없으면 못 맞춘 것이다."""
    roe, debt, cur, opm = div(a["ni"], a.get("eqp") or a["eq"]), div(a["li"], a["eq"]), div(a["ca"], a["cl"]), div(a["op"], a["rev"])
    per = div(p["mcap"], a["ni"]) if p else None
    have = lambda *v: all(x is not None for x in v)  # noqa: E731
    C = {"시총 500억·거래대금 1억": bool(p) and p["mcap"] >= MIN_MCAP and p["val"] >= MIN_VAL,
         "ROE 15% 초과": have(roe) and roe > .15, "부채비율 50% 미만": have(debt) and debt < .5, "유동비율 200% 초과": have(cur) and cur > 2,
         "3년 연속 흑자": have(a["ni"], a["ni1"], a["ni2"]) and min(a["ni"], a["ni1"], a["ni2"]) > 0,
         "이익 안 줄어듦": have(a["ni"], a["ni1"]) and a["ni"] >= a["ni1"],
         "영업이익률 업종 평균 이상": have(opm) and bool(pe) and opm >= pe["opm"],
         "PER 업종 평균의 75% 이하": have(per) and bool(pe) and per <= .75 * pe["per"]}
    r = lambda v, k: None if v is None else round(v, k)  # noqa: E731
    return [k for k, v in C.items() if not v], {"roe": r(roe, 3), "debt": r(debt, 3), "cur": r(cur, 2), "opm": r(opm, 3), "per": r(per, 1),
                                               "iper": pe and round(pe["per"], 1), "iopm": pe and round(pe["opm"], 3), "peers": pe and pe["n"]}


NI_RULES = {"ROE 15% 초과", "3년 연속 흑자", "이익 안 줄어듦", "PER 업종 평균의 75% 이하"}


def parent(rows):
    """상세 재무제표 → 모회사 주주 몫 순이익 3년과 자본(과거 시험과 같은 정의). 없으면 전체 값."""
    def g(ids, sj, col):
        for i in ids:
            r = next((r for r in rows if r["sj_div"] in sj and r["account_id"] == "ifrs-full_" + i), None)
            if r and (v := num(r.get(col))) is not None:
                return v
    ni, eq = ("ProfitLossAttributableToOwnersOfParent", "ProfitLoss"), ("EquityAttributableToOwnersOfParent", "Equity")
    cols = ("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")
    v, eqp, tot = [g(ni, ("IS", "CIS"), c) for c in cols], g(eq, ("BS",), "thstrm_amount"), g(eq[1:], ("BS",), "thstrm_amount")
    if eqp and tot and abs(eqp / tot - 1) > .01 and g(ni[:1], ("IS", "CIS"), cols[0]) is None:
        # 다른 주주 몫이 있는데 주주 몫 순이익이 표준 이름이 아니다 — 이름으로 찾고, 없으면 모르는 값으로 둔다(전체 순이익을 쓰면 비츠로테크 ROE 2.6% 가 16.5% 로 통과한다)
        r = next((r for r in rows if r["sj_div"] in ("IS", "CIS") and not r["account_id"].startswith("ifrs") and re.match(r"지배.*(지분|귀속|순이익)", r["account_nm"].strip())
                  and "포괄" not in r["account_nm"]), {})
        v = [num(r.get(c)) for c in cols]
    return dict(zip(("ni", "ni1", "ni2"), v)) | {"eqp": eqp}


def down(q):
    """누적 영업이익이 전년 같은 기간보다 줄었나. 비교할 값이 없으면 None."""
    return None if q["cum"] is None or q["cum0"] is None else q["cum"] < q["cum0"]


def trend(qs):
    """새 사업보고서 뒤의 분기 보고서들(오래된 것부터) → 통과/주의/탈락."""
    d = [down(q) for q in qs]
    return "통과" if not d or not d[-1] else "탈락" if len(d) > 1 and d[-2] else "주의"


def flags(a, q):
    """탈락 조건이 아닌 표시."""
    x, o = q or a, []
    if (v := div(x["li"], x["eq"])) is not None and v >= .5:
        o.append(f"부채비율 {v:.0%}")
    if (v := div(x["ca"], x["cl"])) is not None and v <= 2:
        o.append(f"유동비율 {v:.0%}")
    if a["ni"] and a["op"] is not None and a["ni"] > 2 * max(a["op"], 0):
        o.append("순이익이 영업이익의 2배 초과(일회성 의심)")
    return o


def parse_notice(text, filed):
    """30% 공시 본문 → 결산연도와 숫자(원). 하나라도 못 읽으면 None. 2025년까지 서식엔 결산기간이 없다 — 접수 연도의 앞 해로 본다."""
    import collect_dart_earnings_notices as N
    end = re.search(r"종료일\s*(\d{4})-(\d\d)-\d\d", text)
    parts = re.split(r"\d\.\s*재무현황", text, maxsplit=1)
    if (end and end[2] != "12") or len(parts) < 2:
        return None
    u = [N.UNIT[m[1]] if (m := re.search(r"단위\s*[:：]?\s*(조원|십억원|억원|백만원|천원|원)", p)) else None for p in parts]
    p = N.parse_p(text)
    f = lambda s, name, unit: (v * unit if (m := re.search(r"-\s*" + name + r"\s*" + N.NUM, s)) and (v := N._n(m[1])) is not None else None) if unit else None  # noqa: E731
    o = {"rev": p["rev"], "op": p["op"], "ni": f(parts[0], "당기순이익", u[0]), "li": f(parts[1], "부채총계", u[1]), "eq": f(parts[1], "자본총계", u[1])}
    return None if None in o.values() else {"year": int(end[1]) if end else filed // 10000 - 1, **o}


def step(old, annual, quarter, px, sec, notices, today, refine=None):
    """지난 상태 + 오늘 자료 → (새 상태, 바뀐 것). 접수번호가 바뀐 회사만 다시 판정한다."""
    first, pe = not old, peers(annual, px, sec)
    newest = max(y for y, _ in annual.values())
    sweep = old.get("sweep") if old else None
    resweep = not first and today.month >= 4 and today.day + 31 * (today.month - 4) >= 5 and newest == today.year - 1 and sweep != newest
    seen, names, ch = dict(old.get("seen", {})), {k: dict(v) for k, v in old.get("names", {}).items()}, []
    for t, (y, a) in annual.items():
        qs = [q for c in QUARTERS if (q := quarter.get((t, y + 1, c)))]
        key, was = [a["rcept"], qs[-1]["rcept"] if qs else None, y], seen.get(t)
        if was and was[2] > y:                  # 오늘 응답에서 새 보고서가 빠졌다 — 옛 것으로 되돌리지 않는다
            continue
        redo = resweep and y == newest
        if was == key and not redo:
            continue
        n = names.get(t, {})
        if not was or was[0] != a["rcept"] or redo:
            bad, v = judge(a, px.get(t), pe.get(sec[t]))
            if refine and not set(bad) - NI_RULES and (a["fs"] == "CFS" or a["ni"] is None) and (more := refine(t, y, a["fs"])):
                a = {**a, **more}               # 순이익 말고 다 맞춘 회사만 모회사 주주 몫으로 다시 잰다
                bad, v = judge(a, px.get(t), pe.get(sec[t]))
            ann = {"year": y, "ok": not bad, "fails": bad, "fs": a["fs"], "rcept": a["rcept"], **v}
        elif n.get("annual"):
            ann = n["annual"]
        else:                                   # 연간에서 이미 떨어진 회사의 분기 보고서
            seen[t] = key
            continue
        seen[t] = key
        st, fl = (trend(qs) if ann["ok"] else None), flags(a, qs[-1] if qs else None)
        pre = n.get("pre") if n.get("pre") and n["pre"]["year"] > y else None
        before = (n.get("status"), n.get("flags", []))
        if st or n.get("status") or n.get("pre"):
            q = qs[-1] if qs else None
            rec = {"status": st if ann["ok"] else "탈락", "flags": fl, "annual": ann, "pre": pre,
                   "quarter": q and {"name": next(QNAME[c] for c in reversed(QUARTERS) if (t, y + 1, c) in quarter), "rcept": q["rcept"],
                                     "opYoY": round(q["cum"] / q["cum0"] - 1, 3) if q["cum"] is not None and (q["cum0"] or 0) > 0 else None},
                   "price": px.get(t), "since": n.get("since") if n.get("status") == (st or "탈락") else f"{today:%Y-%m-%d}"}
            wait = n.get("pre") and n["pre"]["ok"] and not pre and not ann["ok"]
            if before != (rec["status"], fl) or wait:
                ch.append({"t": t, "from": n.get("status") or ("예비" if n.get("pre") else None), "to": rec["status"], **rec})
            names[t] = rec
            if not ann["ok"] and not pre:       # 기록은 로그에 남는다. 떨어진 회사를 명단에 계속 두지 않는다
                names.pop(t)
    for x in notices:
        t, v = x["t"], x.get("v")
        if t not in annual or not v or v["year"] <= annual[t][0]:
            continue
        y, a = annual[t]
        qs = [q for c in QUARTERS if (q := quarter.get((t, y + 1, c)))]
        last = qs[-1] if qs else a
        bad, w = judge({**v, "ni1": a["ni"], "ni2": a["ni1"], "ca": last["ca"], "cl": last["cl"]}, px.get(t), pe.get(sec[t]))
        n = names.get(t, {})
        if bad and n.get("status") not in ("통과", "주의"):
            continue
        pre = {"year": v["year"], "ok": not bad, "fails": bad, "no": x["no"], "filed": x["filed"], **w}
        names[t] = {**n, "pre": pre, "price": n.get("price") or px.get(t)}
        ch.append({"t": t, "from": n.get("status"), "to": "예비 통과" if not bad else "예비 탈락", "pre": pre, "price": px.get(t)})
    return {"sweep": newest if resweep or (first and today.month >= 5) else sweep, "seen": seen, "names": names}, ch


def line(c, nm):
    """알림 한 건."""
    v, pc = c["pre"] if c["to"].startswith("예비") else c["annual"], lambda x: "-" if x is None else f"{x:.0%}"
    o = f"· {nm} ({c['t']}) {c['from'] or '새로'} → {c['to']}\n  {v['year']}년 기준 ROE {pc(v['roe'])} · PER {v['per'] or '-'} (업종 {v['iper'] or '-'}) · 부채 {pc(v['debt'])}"
    if v["fails"]:
        o += "\n  못 맞춘 조건: " + ", ".join(v["fails"])
    if c.get("quarter") and c["quarter"]["opYoY"] is not None:
        o += f"\n  {c['quarter']['name']} 영업이익 {c['quarter']['opYoY']:+.0%} (전년 같은 기간)"
    if c.get("flags"):
        o += "\n  표시: " + ", ".join(c["flags"])
    return o + f"\n  https://dart.fss.or.kr/dsaf001/main.do?rcpNo={v['no'] if 'no' in v else (c.get('quarter') or v)['rcept']}"


# ───────── 수집 ─────────
def dart(key, corps, year, code, api="fnlttMultiAcnt", **more):
    """주요계정 100곳씩(또는 상세 재무제표 한 곳). 키가 주소에 있으므로 예외 문구를 그대로 내지 않는다."""
    url = f"https://opendart.fss.or.kr/api/{api}.json?" + urllib.parse.urlencode({"crtfc_key": key, "corp_code": ",".join(corps), "bsns_year": year, "reprt_code": code, **more})
    for k in range(4):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                j = json.load(r)
            if j["status"] in ("000", "013"):
                return j.get("list", [])
            err = "상태 " + j["status"]
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
            if isinstance(e, json.JSONDecodeError) and k:       # 한 회사 때문에 묶음 전체가 오류 화면으로 온다(2027-01-02 실측) — 반씩 나눠 그 회사만 뺀다
                if len(corps) == 1:
                    print(f"DART 가 답하지 못한 회사 {corps[0]} ({year} {code})")
                    return []
                h = len(corps) // 2
                return dart(key, corps[:h], year, code, api, **more) + dart(key, corps[h:], year, code, api, **more)
        time.sleep(3 * (k + 1))
    raise SystemExit(f"DART 주요계정 {year} {code} 실패: {err}")


def periodic(key, a, b):
    """[a, b] 정기공시 목록 → (종목코드, 접수번호, 제목). 건수가 안 맞으면 중단."""
    from insider_owner_parse import call
    got, pg, tp, total = {}, 1, 1, 0
    while pg <= tp:
        r = call("list.json", key, bgn_de=a, end_de=b, pblntf_ty="A", page_count=100, page_no=pg)
        j = r.json() if r is not None else {"status": "network"}
        if j.get("status") != "000":            # 열흘 동안 정기공시가 0건(013)인 적은 없다 — 이것도 믿지 않는다
            raise SystemExit(f"정기공시 목록 실패 {a}~{b} {pg}쪽: {j.get('status')}")
        tp, total = int(j["total_page"]), int(j["total_count"])
        got.update({x["rcept_no"]: x for x in j["list"]})
        pg += 1
    if len(got) != total or any(not a <= x["rcept_dt"] <= b for x in got.values()):
        raise SystemExit(f"정기공시 목록이 요청과 다르다: {len(got)}/{total}건")
    return [((x.get("stock_code") or "").strip(), x["rcept_no"], x["report_nm"]) for x in got.values()]


def load_cache():
    if not CACHE.exists():
        return set(), {}
    head, *L = map(json.loads, open(CACHE, encoding="utf-8"))
    return set(head["asked"]), {(r.pop("t"), r.pop("y"), r.pop("c")): r for r in L}


def save_cache(asked, cache, year):
    i = lambda o: {k: i(v) if isinstance(v, dict) else int(v) if isinstance(v, float) and v.is_integer() else v for k, v in o.items()}  # noqa: E731
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"asked": sorted(asked)}) + "\n")
        for (t, y, c), r in sorted(cache.items()):
            if y >= year - 2:
                f.write(json.dumps({"t": t, "y": y, "c": c, **i(r)}, ensure_ascii=False, separators=(",", ":")) + "\n")


def prices(today):
    """가장 최근 5거래일 → 마지막 날 시총·종가, 5일 평균 거래대금."""
    from krx_rows import krx_rows
    days, d = [], today
    for _ in range(16):
        d -= timedelta(days=1)
        if d.weekday() >= 5:
            continue
        mk = [krx_rows(p, f"{d:%Y%m%d}") for p in ("sto/stk_bydd_trd", "sto/ksq_bydd_trd")]
        if all(mk):
            days.append((f"{d:%Y-%m-%d}", {r["ISU_CD"]: r for x in mk for r in x}))
        if len(days) == 5:
            break
    if len(days) < 5 or len(days[0][1]) < MIN_COVER:
        raise SystemExit(f"시세가 모자란다: {len(days)}일")
    return days[0][0], {t: {"date": days[0][0], "close": num(r["TDD_CLSPRC"]), "mcap": num(r["MKTCAP"]) or 0,
                            "val": sum(num(x[t]["ACC_TRDVAL"]) or 0 for _, x in days if t in x) / 5} for t, r in days[0][1].items()}


def load_notices(key, old, today, name):
    import run_earnings_notice_b60_forward as E
    N = E.N
    end, start = today - timedelta(days=1), today - timedelta(days=OVERLAP)
    rows = [r for r in E.listing(key, f"{start:%Y%m%d}", f"{end:%Y%m%d}") if r["k"] == "P" and r["t"] in name]
    done = set(old.get("notices", []))
    with tempfile.TemporaryDirectory() as tmp:
        N.C.BODY, calls = Path(tmp), [0]
        new = []
        for r, b in N.C.pmap(lambda r: N.C.fetch(key, r["no"], calls), [r for r in rows if r["no"] not in done], 2):
            r["v"] = parse_notice(b["text"], r["filed"]) if b["text"] else None
            new.append(r)
    # 본문을 못 읽은 공시는 끝낸 것으로 치지 않는다 — 열흘 동안 다시 받는다
    return sorted(new, key=lambda r: r["no"]), sorted((done & {r["no"] for r in rows}) | {r["no"] for r in new if r["v"]})


def main(msg):
    from tenbag_nonfin_sector import group
    import collect_dart_earnings_notices as N
    key, now = N.C.cdt.load_env()["DART_API_KEY"], datetime.now(KST)
    today, old = now.date(), json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    U = [u for u in map(json.loads, open(UNIVERSE, encoding="utf-8")) if u.get("corp") and u.get("fiscalMonth") == "12월" and u["ticker"].endswith("0")
         and not re.search(r"스팩|기업인수목적|리츠$", u["name"])]
    name, sec = {u["ticker"]: u["name"] for u in U}, {u["ticker"]: group(u["sector"]) for u in U}
    corp, Y, (asked, cache) = {u["ticker"]: u["corp"] for u in U}, today.year, load_cache()
    start = today - timedelta(days=OVERLAP)
    if old:                                     # 오래 멈췄다 돌면 멈춘 동안도 본다(목록은 석 달까지)
        start = max(min(start, datetime.fromisoformat(old["updatedAt"]).date() - timedelta(days=3)), today - timedelta(days=85))
    jobs, got = todo(periodic(key, f"{start:%Y%m%d}", f"{today:%Y%m%d}"), cache, asked, corp, Y), 0
    print("받을 보고서", {f"{y}-{c}": len(v) for (y, c), v in sorted(jobs.items())}, flush=True)
    for (y, c), cs in sorted(jobs.items()):
        cs, by = sorted(cs), {}
        for _, L in N.C.pmap(lambda x: dart(key, x, y, c), [cs[i:i + CHUNK] for i in range(0, len(cs), CHUNK)], 2):
            for r in L:
                if r["bsns_year"] != str(y) or r["reprt_code"] != c:
                    raise SystemExit(f"DART 가 다른 보고서를 줬다: {r['bsns_year']} {r['reprt_code']}")
                by.setdefault(r["stock_code"], []).append(r)
        for t, L in by.items():
            a = account(L)
            if t in name and a["rcept"] > cache.get((t, y, c), {}).get("rcept", ""):
                cache[(t, y, c)], got = a, got + 1
    asked |= set(corp.values())
    annual = {t: (y, cache[(t, y, "11011")]) for t in name for y in (Y - 2, Y - 1) if (t, y, "11011") in cache}
    quarter = {k: v for k, v in cache.items() if k[2] != "11011"}
    cover = {}
    for _, y, c in cache:
        cover[f"{y}-{c}"] = cover.get(f"{y}-{c}", 0) + 1
    print("새로 받은 보고서", got, "· 쌓인 회사 수", cover, flush=True)
    if len(annual) < MIN_COVER:
        raise SystemExit(f"연간 자료가 {len(annual)}곳뿐이다 - 쓰지 않는다")
    if old and today.month > 4:                 # 새 연간을 안 낸 회사는 비교할 분기가 없다 — 지난 상태 그대로
        annual = {t: v for t, v in annual.items() if v[0] == Y - 1}
    pdate, px = prices(today)
    notices, done = load_notices(key, old, today, name)
    n = [0]

    def refine(t, y, fs):
        r = cache[(t, y, "11011")]
        if "p" not in r:
            n[0] += 1
            time.sleep(.1)
            L = dart(key, [corp[t]], y, "11011", "fnlttSinglAcntAll", fs_div=fs)
            r["p"] = parent(L) if L else {}
        return r["p"]
    new, ch = step(old, annual, quarter, px, sec, notices, today, refine)
    print("상세 재무제표 확인", n[0], "곳")
    for t, n in new["names"].items():
        n["name"] = name.get(t, n.get("name"))
    out = {"what": "실적이 새로 나온 회사만 다시 판정하는 살펴볼 명단(조건 통과 기록, 추천 아님)", "updatedAt": now.isoformat(timespec="seconds"), "priceDate": pdate,
           "reports": cover, "unreadNotices": sum(not r["v"] for r in notices), **new, "notices": done}
    with open(STATE, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    save_cache(asked, cache, Y)
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        for c in ch:
            f.write(json.dumps({"at": now.isoformat(timespec="seconds"), "seed": not old, "name": name[c["t"]], **c}, ensure_ascii=False) + "\n")
    print(f"시세 {pdate} · 새 30% 공시 {len(notices)}(못 읽음 {sum(not r['v'] for r in notices)}) · 바뀐 것 {len(ch)}")
    text = "\n".join(line(c, name[c["t"]]) for c in ch)
    print(text)
    if msg and ch and old:                      # 첫 실행은 명단을 채울 뿐 바뀐 것이 아니다
        Path(msg).write_text(f"📋 실적 확인 — 살펴볼 명단 {len(ch)}곳 바뀜\n(조건 통과 기록, 매수 추천 아님)\n{text}\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--msg") + 1] if "--msg" in sys.argv else None)
