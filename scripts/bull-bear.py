#!/usr/bin/env python3
"""한 종목을 Claude·Gemini·GPT 가 따로 강세·약세 검토하고 목표가·손절가와 근거를 낸다 → 계산식과 나란히. 조회·기록 전용(점수·주문에 닿지 않는다).

  python scripts/bull-bear.py collect 티쓰리 비츠로셀      # 국내 이름 또는 나스닥 기호(FSLR). 자료 → research/company-reports/bullbear/<날짜>/<종목>.md
  (Claude 는 그 .md 와 prompts/bullbear.v2.txt 만 읽고 <종목>.claude.json 을 쓴다 — 다른 답과 .base.json 을 먼저 보지 않는다)
  python scripts/bull-bear.py ask gemini 티쓰리 ...        # Gemini 무료 등급
  python scripts/bull-bear.py ask gpt 티쓰리 ...           # scripts/gpt-review.py (이 PC 전용, 무료 한도 비공개)
  python scripts/bull-bear.py build [날짜]                 # 검사 + 비교 자료 → build-research-pages.py 가 화면으로
  python scripts/bull-bear.py --selftest

세 AI 는 같은 자료·같은 질문을 받고, 계산식 값(ATR 손절·목표, 적정 주가 범위)은 자료에서 뺀다 — 보여 주면 따라 쓴다.
계산식: 손절 = 종가 − 3×ATR14, 목표 = 종가 + 1.5×손절폭(picks_paper.levels). 1년 값의 비교 상대는 초과이익 모델(company-report.valuation).
누가 맞았는지는 아직 모른다 — 기준가·날짜가 남으므로 60거래일 뒤 어느 쪽에 먼저 닿았는지 셀 수 있다.
"""
import datetime as dt
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_s = importlib.util.spec_from_file_location("company_report", HERE / "company-report.py")
cr = importlib.util.module_from_spec(_s)
_s.loader.exec_module(cr)
BOX, VER = cr.HERE / "bullbear", "v2"        # v2(2027-01-02): 손절은 하루 평균 변동폭 2배 밖, 1년 값에 지금 배수 금지. 첫 3종목은 v1
WHO = {"claude": "Claude", "gemini": "Gemini", "gpt": "GPT"}
_P = lambda **k: {"type": "OBJECT", "required": list(k), "properties": k}  # noqa: E731
_S, _N = {"type": "STRING"}, {"type": "NUMBER", "nullable": True}
SCHEMA = _P(stance={"type": "STRING", "enum": ["긍정", "중립", "신중", "부정"]}, summary=_S, bull=cr._LIST, bear=cr._LIST,
            target3m=_P(price=_N, basis=_S), stop3m=_P(price=_N, basis=_S),
            value1y=_P(metric={"type": "STRING", "enum": ["EPS", "BPS"]}, base=_N, baseWhy=_S, multiple=_N, multipleWhy=_S), wrongIf=_S)


def check(a, price, evidence, atr=None, nd=0):
    """AI 답 하나 → (정리한 답, 문제 목록). 형식이 틀리면 ValueError, 말이 안 되는 가격은 지우고 이유를 남긴다."""
    bad = []
    if a.get("stance") not in STANCES or any(len(a.get(k) or []) != 3 for k in ("bull", "bear")) or not a.get("wrongIf"):
        raise ValueError("형식이 다르다(종합 판단·강세 3·약세 3·틀릴 조건)")
    for k, ok, why in (("target3m", lambda p: p > price, "목표가가 현재가보다 높지 않음"), ("stop3m", lambda p: 0 < p < price, "손절가가 현재가보다 낮지 않음")):
        p = a[k]["price"]
        if p is not None and not ok(p):
            bad.append(f"{why}({p:,.{nd}f}) — 뺌")
            a[k]["price"] = None
    v, have = a["value1y"], {n.replace(",", "") for n in cr.dg.numbers(evidence)}
    v["price"] = round(v["base"] * v["multiple"], nd or None) if v["base"] and v["multiple"] and v["base"] > 0 and v["multiple"] > 0 else None
    v["baseInData"] = v["base"] is not None and f"{v['base']:g}" in {f"{float(n):g}" for n in have if re.fullmatch(r"\d+\.?\d*", n)}
    if v["price"] and not v["baseInData"]:
        bad.append(f"1년 값의 {v['metric']} {v['base']:,}은 자료에 없는 숫자(AI 추정)")
    s = a["stop3m"]["price"]
    if s and atr and price - s < 1.95 * atr:
        bad.append(f"손절폭이 하루 평균 변동폭의 {(price - s) / atr:.1f}배뿐 — 평소 출렁임에도 걸릴 수 있음")
    if v["price"] and abs(v["price"] / price - 1) < .01:
        bad.append("1년 값이 현재가와 같음 — 지금 배수를 그대로 곱해 새 정보가 없음")
    text = " ".join([a["summary"], *a["bull"], *a["bear"], a["target3m"]["basis"], a["stop3m"]["basis"], v["baseWhy"], v["multipleWhy"]])
    own = {f"{x:g}" for x in (a["target3m"]["price"], a["stop3m"]["price"], v["price"], v["multiple"]) if x}
    if atr:          # 변동폭의 2배와 그만큼 뺀 가격은 질문이 시킨 계산이다
        A = round(atr, nd)
        own |= {f"{round(x, nd):g}" for x in (A * 2, price - A * 2, price - s if s else 0)}
    if nd:           # 달러는 24.10 처럼 끝자리 0 까지 적는다
        own |= {f"{float(x):.2f}" for x in own | have if re.fullmatch(r"\d+(\.\d+)?", x)}
        own |= {f"{float(x) * 100:g}" for x in have if re.fullmatch(r"\d+\.\d", x)} | {f"{round(float('.' + x) * 1e4)}" for x in re.findall(r"\d\.(\d+)억", evidence)}      # 6.7백만 → 670만, 1.17억 → 1억 1,700만
    # 보고서의 백만원·천원을 억 원으로 바꿔 쓴 것은 지어낸 숫자가 아니다
    for n, u in re.findall(r"([\d,]+)(백만원|천원)", evidence):
        own.add(f"{round(int(n.replace(',', '') or 0) / (100 if u == '백만원' else 100000)):g}")
    a["unsourced"] = [n for n in cr.unsourced(text, evidence) if n.replace(",", "") not in own and not re.fullmatch(r"D\d+|20\d\d|200", n)]      # 연도·날짜·200일선은 주장이 아니다
    for tag, n in (("N", evidence.count("\n[N") + evidence.startswith("[N")), ("D", evidence.count("\n[D")), ("F", evidence.count("\n[F"))):
        miss = sorted({int(x) for x in re.findall(rf"\b{tag}(\d+)\b", text) if not 1 <= int(x) <= n})
        if miss:
            bad.append("없는 출처 번호 " + ", ".join(f"[{tag}{x}]" for x in miss))
    return a, bad


STANCES = ("긍정", "중립", "신중", "부정")


def collect(names, day):
    import picks_paper
    d = BOX / day
    d.mkdir(parents=True, exist_ok=True)
    for q in names:
        if us := re.fullmatch(r"[A-Z]{1,5}", q):
            import us_company
            now, status, sec, bars, raw = us_company.collect(cr, q)
            code, name, market, file = q, raw["name"], "나스닥", raw["name"].replace(" ", "")
        else:
            code, name, market = cr.find_stock(q)
            now, status, sec, _, raw = cr.collect(code)
            bars, file = picks_paper.bars_of("item", code, f"{now - dt.timedelta(days=420):%Y-%m-%d}", now), name
        base = bars[-1][4]
        stop, target = picks_paper.levels(bars, base)
        atr = (base - stop) / picks_paper.STOP_ATR if stop else None
        sec["코드 계산 지표(완성된 일봉만, 오늘 진행 중인 봉 제외)"] += (f"\n하루 평균 변동폭(14일, 달러) | {atr:.2f}" if us else f"\n하루 평균 변동폭(14일, 원) | {atr:.0f}") if atr else ""
        head = f"# {name} ({code}, {market})\n기준 {now:%Y-%m-%d %H:%M} KST · 현재가 = {bars[-1][0]} " + (f"나스닥 종가 {base:,.2f}달러. 모든 가격은 달러(센트까지), 재무는 백만 달러" if us else f"KRX 종가 {base:,.0f}원") + "\n\n"
        (d / f"{file}.md").write_text(head + "\n\n".join(f"## {k}\n{v}" for k, v in sec.items() if not k.startswith("적정 주가 범위")) + "\n", encoding="utf-8")
        raw |= {"name": name, "code": code, "market": market, "asOf": f"{now:%Y-%m-%d %H:%M}", "base": base, "baseDate": bars[-1][0], "formula": {"stop": stop, "target": target}, "atr": atr, "promptV": VER}
        (d / f"{file}.base.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        print(d / f"{file}.md")


def ask(who, names, day):
    for n in names:
        f = BOX / day / f"{n}.md"
        v = json.loads((BOX / day / f"{n}.base.json").read_text(encoding="utf-8")).get("promptV", "v1")
        q = (cr.HERE / "prompts" / f"bullbear.{v}.txt").read_text(encoding="utf-8")
        if who == "gemini":
            key = cr.dg.load_env().get("GEMINI_API_KEY") or sys.exit("GEMINI_API_KEY 없음(.env)")
            out, _ = cr.dg.gemini(q + "\n[자료]\n" + f.read_text(encoding="utf-8"), key, schema=SCHEMA, temperature=0.3)
            out["model"] = cr.dg.MODEL
        else:
            r = subprocess.run([sys.executable, str(HERE / "gpt-review.py"), "-", f.relative_to(cr.ROOT).as_posix()], capture_output=True,
                               input=(q + "\n[자료] 현재 폴더의 .md 파일 하나 전체. 위 [출력] 모양이 앞의 '최대 8개' 형식보다 우선합니다. 파일·줄 번호 대신 [N]·[D]·[F] 번호를 쓰세요.\n").encode())
            t = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")       # 윈도우 줄바꿈이면 아래 구분선을 못 찾는다
            if r.returncode:
                sys.exit(f"{n}: GPT 실패\n{r.stderr.decode('utf-8', 'replace')[-800:]}")
            body, _, tail = t.rpartition("\n---\n")
            m = re.search(r"\{.*\}", body, re.S)
            if not m:
                sys.exit(f"{n}: GPT 가 JSON 으로 답하지 않았다:\n{t[:1500]}")
            out = json.loads(m[0])
            if not any(out[k]["price"] for k in ("target3m", "stop3m")) and "자료" in out["summary"]:
                sys.exit(f"{n}: GPT 가 자료를 못 읽었다 — 저장하지 않음. 다시 묻는다: {out['summary']}")
            out["model"] = (re.search(r"model: (\S+)", tail) or [0, "미확인"])[1]
            print(n, tail.strip())
        (BOX / day / f"{n}.{who}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(who, n, "끝", flush=True)


def us_score(code, latest):
    """대시보드 점수(미국 큰 회사 5백여 곳만) — 갈래마다 100점 만점이라 국내 전 종목 점수와 모양이 다르다."""
    L = sorted((x for x in latest["results"] if x["market"] == "US" and x.get("totalScore") is not None), key=lambda x: -x["totalScore"])
    k = next((i for i, x in enumerate(L) if x["ticker"] == code), None)
    if k is None:
        return {"score": None}
    return {"score": {"f": L[k]["totalScore"], "c": [L[k]["breakdown"][b]["score"] for b in ("fundamental", "valuation", "technical")], "r": k + 1}, "full": 100, "scoreAsOf": latest["updatedAt"][:10], "scoreN": len(L)}


def context(day):
    """그날의 명단 판정과 점수 — 두 파일은 계속 바뀌므로 처음 만들 때 한 번만 떠서 남긴다."""
    f = BOX / day / "context.json"
    out = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    todo = {r["code"]: r for r in (json.loads(b.read_text(encoding="utf-8")) for b in (BOX / day).glob("*.base.json")) if r["code"] not in out}      # 이미 뜬 종목은 안 건드린다
    if todo:
        load = lambda n: json.loads((cr.ROOT / "docs/data" / n).read_text(encoding="utf-8"))
        watch, a5 = load("earnings-watch.json")["names"], load("a5-latest.json")
        by = {x["t"]: {k: x[k] for k in ("f", "c", "r")} for x in a5["items"]}
        for c, raw in todo.items():
            if raw.get("cur") == "USD":
                out[c] = {"watch": raw["watch"]} | us_score(c, load("latest.json"))
                continue
            w = watch.get(c)
            out[c] = {"watch": w and {k: w[k] for k in ("status", "flags", "annual")}, "score": by.get(c), "scoreAsOf": a5["asOf"], "scoreN": a5["count"]}
        f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def build(day):
    ctx = context(day)
    for f in sorted((BOX / day).glob("*.base.json")):
        n = f.name.removesuffix(".base.json")
        raw, ev, ais = json.loads(f.read_text(encoding="utf-8")), (BOX / day / f"{n}.md").read_text(encoding="utf-8"), {}
        nf = BOX / day / f"{n}.notes.json"          # 자료와 손으로 대조해 찾은 오류 {"gpt": ["…"]} — 코드가 못 잡는 것
        notes = json.loads(nf.read_text(encoding="utf-8")) if nf.exists() else {}
        for who in WHO:
            p = BOX / day / f"{n}.{who}.json"
            if p.exists():
                a, bad = check(json.loads(p.read_text(encoding="utf-8")), raw["base"], ev, raw.get("atr") or (raw["base"] - raw["formula"]["stop"]) / 3 if raw["formula"]["stop"] else None, 2 if raw.get("cur") == "USD" else 0)
                bad += notes.get(who, [])
                ais[who] = {**a, "problems": bad}
                print(n, who, a["stance"], "문제:", bad or "없음", "· 자료에 없는 숫자:", a["unsourced"] or "없음")
        out = cr.HERE / f"{day}-{n}-bullbear.md"
        out.write_text(f"# {n} ({raw['code']}) — 세 AI 강세·약세\n" + cr.appendix(ev.partition("\n\n")[2]), encoding="utf-8")
        st = [a["stance"] for a in ais.values()]
        cr.save_data(out, {"kind": "bullbear", "prompt": "bullbear", **raw, "ctx": ctx.get(raw["code"], {}), "ai": ais, "stance": st[0] if len(set(st)) == 1 else None})


def selftest():
    ev = "[N1] 가\n[N2] 나\nEPS | 1,234\nBPS | 5,000.5"
    good = lambda **k: {"stance": "중립", "summary": "s", "bull": ["a [N1]"] * 3, "bear": ["b"] * 3, "target3m": {"price": 12000, "basis": "12,000원"}, "stop3m": {"price": 9000, "basis": "x"},  # noqa: E731
                        "value1y": {"metric": "EPS", "base": 1234, "baseWhy": "", "multiple": 10, "multipleWhy": ""}, "wrongIf": "w", **k}
    a, bad = check(good(), 10000, ev)
    assert bad == [] and a["value1y"]["price"] == 12340 and a["unsourced"] == [], (a, bad)
    a, bad = check(good(target3m={"price": 9500, "basis": ""}, stop3m={"price": 11000, "basis": ""}), 10000, ev)
    assert a["target3m"]["price"] is None and a["stop3m"]["price"] is None and len(bad) == 2
    a, bad = check(good(summary="영업이익 777억 [N7]", value1y={"metric": "EPS", "base": 1500, "baseWhy": "", "multiple": 10, "multipleWhy": ""}), 10000, ev)
    assert a["unsourced"] == ["777"] and "없는 출처 번호 [N7]" in bad and any("1,500" in b for b in bad), (a, bad)
    assert any("새 정보가 없음" in b for b in check(good(), 12300, ev)[1])
    u, bad = check(good(target3m={"price": 42.5, "basis": "38.10달러 위"}, stop3m={"price": 30.1, "basis": "30.10달러"}, value1y={"metric": "EPS", "base": 2.1, "baseWhy": "", "multiple": 15, "multipleWhy": ""}), 34.14, "[N1] 가\n종가 | 38.1\nEPS | 2.10", 1.39, 2)
    assert u["value1y"]["price"] == 31.5 and u["unsourced"] == [] and bad == [], (u, bad)      # 달러는 센트까지
    assert any("1.0배뿐" in b for b in check(good(), 10000, ev, 1000)[1]) and not check(good(), 10000, ev, 400)[1]
    a, _ = check(good(value1y={"metric": "EPS", "base": None, "baseWhy": "적자", "multiple": None, "multipleWhy": ""}), 10000, ev)
    assert a["value1y"]["price"] is None
    try:
        check(good(bull=["a"]), 10000, ev)
    except ValueError:
        print("selftest ok")
    else:
        raise AssertionError("강세 근거가 하나인데 통과했다")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    c, *r = sys.argv[1:] or [""]
    today = f"{dt.datetime.now(cr.KST):%Y-%m-%d}"
    if c == "ask" and re.fullmatch(r"20\d\d-\d\d-\d\d", r[-1] if r else ""):
        today = r.pop()          # 다른 날 모은 자료에 이어서 묻기
    if c == "--selftest":
        selftest()
    elif c == "collect" and r:
        collect(r, today)
    elif c == "ask" and r[1:] and r[0] in ("gemini", "gpt"):
        ask(r[0], r[1:], today)
    elif c == "build":
        build(r[0] if r else today)
    else:
        sys.exit(__doc__)
