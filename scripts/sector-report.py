"""섹터(네이버 테마·업종) 하나 → AITAS-IS 섹터 보고서(Gemini 무료 등급). 조회·참고 전용.

  python scripts/sector-report.py 의료AI
  python scripts/sector-report.py 보안          # 이름에 '보안'이 든 테마가 여럿이면 후보를 보여주고 끝낸다
  python scripts/sector-report.py --list        # 테마·업종 이름 전부

자료: 네이버 테마/업종 소속 종목(시세·시총·당일 등락) + 종목별 연간 재무(picks.py 캐시 재사용) + 60일·1년 수익률 + 매크로(docs/data/macro.json).
최선호주는 소속 종목 안에서만 고르게 한다. 결과: research/company-reports/YYYY-MM-DD-섹터-<이름>.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("picks", ROOT / "scripts" / "picks.py")
pk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pk)
cr, dg, get, num, fmt = pk.cr, pk.dg, pk.get, pk.num, pk.fmt


def groups():
    """[(종류, no, 이름, 종목 수, 당일 등락%)] 테마 + 업종."""
    out = []
    for kind in ("theme", "industry"):
        page, total = 1, 1
        while (page - 1) * 100 < total:              # 끝 페이지 너머는 빈 목록이 아니라 404 다
            d = get(f"https://m.stock.naver.com/api/stocks/{kind}?page={page}&pageSize=100")
            total = d["totalCount"]
            out += [(kind, x["no"], x["name"], x["totalCount"], x["changeRate"]) for x in d["groups"]]
            page += 1
    return out


def pick_group(name, gs):
    key = name.replace(" ", "").lower()
    exact = [g for g in gs if g[2].replace(" ", "").lower() == key]
    part = [g for g in gs if key in g[2].replace(" ", "").lower()]
    hit = exact[:1] or (part if len(part) == 1 else [])
    if not hit:
        lst = "\n".join(f"  {g[2]} ({'테마' if g[0] == 'theme' else '업종'}, {g[3]}종목)" for g in part[:20]) or "  (없음 — --list 로 이름 확인)"
        sys.exit(f"'{name}' 섹터를 하나로 정하지 못했다. 정확한 이름으로 다시 실행:\n{lst}")
    return hit[0]


def members(kind, no):
    st = get(f"https://m.stock.naver.com/api/stocks/{kind}/{no}?page=1&pageSize=100")["stocks"]
    return {s["itemCode"]: {"name": s["stockName"], "price": num(s["closePrice"]), "cap": num(s["marketValue"]),
                            "chg": num(s["fluctuationsRatio"])} for s in st if s.get("stockEndType") == "stock"}


def med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sector", nargs="?")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--model", default=dg.MODEL)
    a = ap.parse_args()
    gs = groups()
    if a.list or not a.sector:
        print("\n".join(f"{'테마' if g[0] == 'theme' else '업종'} · {g[2]} ({g[3]})" for g in gs))
        return
    kind, no, gname, _, gchg = pick_group(a.sector, gs)
    mem = members(kind, no)
    fin = pk.finances(list(mem))
    m = {c: pk.metrics(f) for c, f in fin.items()}
    rows = []
    for c, s in sorted(mem.items(), key=lambda kv: -(kv[1]["cap"] or 0)):
        x, p = m.get(c, {}), pk.price_ctx(c)
        s.update(p)
        rows.append(f"- {s['name']}({c}) · 시총 {fmt(s['cap'])}억 · {fmt(s['price'])}원 · 오늘 {fmt(s['chg'], 2)}% · "
                    f"매출 {fmt(x.get('rev'))}억({x.get('year')}) · 성장 {fmt(x.get('growth'), 1)}% · 2년 연평균 {fmt(x.get('cagr2'), 1)}% · "
                    f"영업이익률 {fmt(x.get('opm'), 1)}%(전년 {fmt(x.get('opm_prev'), 1)}) · ROE {fmt(x.get('roe'), 1)} · "
                    f"PER {fmt(x.get('per'), 1)} · PBR {fmt(x.get('pbr'), 2)} · 부채비율 {fmt(x.get('debt'))} · "
                    f"60일 {fmt(p.get('ret60'), 1)}% · 1년 {fmt(p.get('ret250'), 1)}% · 고점 대비 {fmt(p.get('fromHigh'), 1)}%")
    vals = list(m.values())
    agg = (f"종목 {len(mem)} · 재무 있음 {len(m)} · 시총 합 {fmt(sum(s['cap'] or 0 for s in mem.values()))}억 · 오늘 섹터 등락 {gchg}% · "
           f"중앙값: 매출 성장 {med([v['growth'] for v in vals])}% · 영업이익률 {med([v['opm'] for v in vals])}% · "
           f"PER(양수) {med([v['per'] for v in vals if v['per'] and v['per'] > 0])} · PBR {med([v['pbr'] for v in vals])} · "
           f"60일 {med([s.get('ret60') for s in mem.values()])}% · 1년 {med([s.get('ret250') for s in mem.values()])}% · "
           f"흑자 기업 {sum(1 for v in vals if (v['opm'] or 0) > 0)}/{len(vals)}")
    macro = json.loads((ROOT / "docs/data/macro.json").read_text(encoding="utf-8"))["indicators"]
    mac = "\n".join(f"- {i['key']}: {i.get('display')} ({i.get('asOf')})" for i in macro)
    now = dt.datetime.now(pk.KST)
    evidence = f"## 섹터 집계\n{agg}\n\n## 소속 종목(시총 순)\n" + "\n".join(rows) + f"\n\n## 매크로(docs/data/macro.json)\n{mac}"
    user = (pk.BASE / "prompts" / "sector.v1.txt").read_text(encoding="utf-8")
    guard = cr.GUARD.format(now=f"{now:%Y-%m-%d %H:%M}", status="") + "- 최선호주는 [자료]의 소속 종목 안에서만 고른다.\n"
    full = guard + "\n" + user + f"\n\n[분석 대상 섹터] {gname} (네이버 {'테마' if kind == 'theme' else '업종'})\n\n[자료]\n{evidence}"
    report, extras, usage = cr.ask(full, a.model)
    extra = cr.unsourced(report, evidence)
    tail = (f"\n\n---\n자료에 없는 숫자 {len(extra)}개(모델이 계산·추정했거나 틀린 값 — 검증 안 됨): {', '.join(extra) or '없음'}"
            f"\n\n생성: {now:%Y-%m-%d %H:%M} KST · {a.model} · 프롬프트 sector.v1 · 토큰 {usage.get('totalTokenCount')} · 자료 네이버 금융")
    path = pk.BASE / f"{now:%Y-%m-%d}-섹터-{gname.replace('/', '·')}.md"
    path.write_text(f"# 섹터: {gname}\n\n" + report + tail + cr.appendix(evidence), encoding="utf-8")
    keep = ("rev", "growth", "cagr2", "opm", "opm_prev", "roe", "per", "pbr", "debt", "year")
    cr.save_data(path, {"kind": "sector", "name": gname, "asOf": f"{now:%Y-%m-%d %H:%M}", "sectorChg": gchg, "unsourced": extra,
                        "members": [{"code": c, **s, **{k: m.get(c, {}).get(k) for k in keep}}
                                    for c, s in sorted(mem.items(), key=lambda kv: -(kv[1]["cap"] or 0))], **extras})
    print(path)


if __name__ == "__main__":
    main()
