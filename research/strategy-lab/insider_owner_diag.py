#!/usr/bin/env python3
"""insider_owner_parse 의 1,000건 샘플 진단 — 수익률·백테스트 없음. 미커밋 초안.

    python research/strategy-lab/insider_owner_diag.py            # 파싱·분류·PIT·동일인·폐지 진단
    python research/strategy-lab/insider_owner_diag.py corrections  # 정정 보고의 원본 탐색(소량 추가 호출)
"""
from __future__ import annotations

import collections
import gzip
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import insider_owner_parse as P  # noqa: E402

SCR, REPO = P.SCR, P.REPO
OUT = SCR / "diag.json"
OK_KINDS = ("OPEN_BUY", "OPEN_SELL")


def d(s):
    return datetime.strptime(s, "%Y%m%d")


def ticker_years():
    """A2a ∪ A2b 에 나타난 ticker 의 마지막 연도(상장 지속 여부)와 처음 연도."""
    rng = {}
    for sub in ("a2a", "a2b"):
        for f in sorted((REPO / "data" / "backfill" / "price" / sub).glob("[0-9][0-9][0-9][0-9].jsonl.gz")):
            y = int(f.name[:4])
            seen = set()
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    m = re.search(r'"ticker":\s*"([0-9A-Z]{6})"', line)
                    if m:
                        seen.add(m[1])
            for t in seen:
                a = rng.setdefault(t, [y, y])
                a[0], a[1] = min(a[0], y), max(a[1], y)
    return rng


def main():
    S = json.loads((SCR / "sample.json").read_text(encoding="utf-8"))
    res = {"n_sample": len(S)}
    parsed, fails = {}, collections.defaultdict(list)
    for x in S:
        f = SCR / "raw" / f"{x['rcept_no']}.xml"
        if not f.exists():
            fails["no_raw"].append(x["rcept_no"]); continue
        try:
            o = P.parse(f.read_bytes())
        except Exception as e:                                   # noqa: BLE001
            fails["parse_exception"].append((x["rcept_no"], repr(e)[:80])); continue
        if not o["title"] or "소유상황보고서" not in o["title"]:
            fails["not_owner_report"].append(x["rcept_no"]); continue
        if not o["rows"]:
            fails["no_rows"].append(x["rcept_no"]); continue
        bad = [r for r in o["rows"] if r["chg_date"] is None or r["delta"] is None or r["before"] is None and r["after"] is None]
        if bad and len(bad) == len(o["rows"]):
            fails["rows_unreadable"].append(x["rcept_no"]); continue
        parsed[x["rcept_no"]] = (x, o)
    res["parse_ok"] = len(parsed)
    res["parse_fail"] = {k: len(v) for k, v in fails.items()}
    res["parse_fail_examples"] = {k: v[:4] for k, v in fails.items()}
    res["parse_success_rate"] = len(parsed) / len(S)

    # 연도별·양식버전별 실패율
    by_y = collections.defaultdict(lambda: [0, 0])
    for x in S:
        y = x["rcept_dt"][:4]; by_y[y][0] += 1
        if x["rcept_no"] not in parsed:
            by_y[y][1] += 1
    res["fail_by_year"] = {y: {"n": a, "fail": b, "rate": round(b / a, 3)} for y, (a, b) in sorted(by_y.items())}
    ver = collections.Counter()
    for no, (x, o) in parsed.items():
        raw = (SCR / "raw" / f"{no}.xml").read_bytes()
        m = re.search(rb'<FORMULA-VERSION[^>]*>([^<]+)<', raw)
        ver[m[1].decode() if m else "?"] += 1
    res["form_versions"] = dict(ver)
    ver_fail = collections.Counter()
    for k, v in fails.items():
        for it in v:
            no = it[0] if isinstance(it, tuple) else it
            f = SCR / "raw" / f"{no}.xml"
            if f.exists():
                m = re.search(rb'<FORMULA-VERSION[^>]*>([^<]+)<', f.read_bytes())
                ver_fail[m[1].decode() if m else "?"] += 1
    res["form_versions_failed"] = dict(ver_fail)

    # 거래 행 수준: 사유 어휘·분류·부호 일관성·합산 일관성
    rows = []
    for no, (x, o) in parsed.items():
        for r in o["rows"]:
            rows.append((no, x, o, r))
    res["n_rows"] = len(rows)
    voc = collections.Counter(r["reason"] for *_, r in rows)
    res["reason_vocab_n"] = len(voc)
    res["reason_top"] = voc.most_common(40)
    code_text = collections.defaultdict(collections.Counter)
    for *_, r in rows:
        code_text[r["reason_code"]][r["reason"]] += 1
    res["reason_code_to_text_multi"] = {c: dict(t) for c, t in code_text.items() if len(t) > 1}
    cls = collections.Counter(P.classify(r["reason"]) for *_, r in rows)
    res["class_rows"] = dict(cls)
    res["class_other_share"] = cls["OTHER"] / max(1, len(rows))
    res["other_reasons"] = collections.Counter(r["reason"] for *_, r in rows if P.classify(r["reason"]) == "OTHER").most_common(25)
    # 부호 일관성: 사유 말미 (+)/(-) 와 증감 부호
    sign_mm, sign_n = [], 0
    for no, x, o, r in rows:
        m = re.search(r"\(([+\-])\)\s*$", r["reason"])
        if m and r["delta"] not in (None, 0):
            sign_n += 1
            if (m[1] == "+") != (r["delta"] > 0):
                sign_mm.append((no, r["reason"], r["delta"]))
    res["sign_check"] = {"n": sign_n, "mismatch": len(sign_mm), "examples": sign_mm[:6]}
    ob = [(no, r) for no, x, o, r in rows if P.classify(r["reason"]) == "OPEN_BUY"]
    os_ = [(no, r) for no, x, o, r in rows if P.classify(r["reason"]) == "OPEN_SELL"]
    res["open_buy_delta_nonpos"] = sum(1 for _, r in ob if (r["delta"] or 0) <= 0)
    res["open_sell_delta_nonneg"] = sum(1 for _, r in os_ if (r["delta"] or 0) >= 0)
    res["open_buy_rows"], res["open_sell_rows"] = len(ob), len(os_)
    cons = [r for *_, r in rows if r["before"] is not None and r["after"] is not None and r["delta"] is not None]
    res["sum_check"] = {"n": len(cons), "mismatch": sum(1 for r in cons if abs(r["before"] + r["delta"] - r["after"]) > 0.5)}
    res["price_missing_open"] = sum(1 for _, r in ob + os_ if r["price"] is None)

    # PIT 필드 확보율·지연
    lag = []
    cov = collections.Counter()
    for no, x, o, r in rows:
        cov["rows"] += 1
        cov["chg_date"] += r["chg_date"] is not None
        cov["delta"] += r["delta"] is not None
        cov["reason"] += bool(r["reason"])
    for no, (x, o) in parsed.items():
        cov["filings"] += 1
        cov["rcept_dt"] += bool(x["rcept_dt"]); cov["rcept_no"] += bool(x["rcept_no"]); cov["stock_code"] += bool(x["stock_code"].strip())
        cov["person_name"] += bool(o["meta"].get("IFR_NM", {}).get("t", "").strip("-"))
        cov["person_id2"] += bool(o["meta"].get("IFR_ID2", {}).get("t", "").strip("-"))
    for no, x, o, r in rows:
        if r["chg_date"]:
            lag.append((d(x["rcept_dt"]) - d(r["chg_date"])).days)
    lag.sort()
    n = len(lag)
    res["pit_coverage"] = dict(cov)
    res["lag_days"] = {"n": n, "neg": sum(1 for v in lag if v < 0), "median": lag[n // 2], "p90": lag[int(n * .9)], "p99": lag[int(n * .99)],
                       "gt10": sum(1 for v in lag if v > 10) / n, "gt90": sum(1 for v in lag if v > 90) / n, "gt365": sum(1 for v in lag if v > 365) / n}
    # 거래일 > 접수일 (미래 변동일) 같은 이상
    res["chg_after_rcept"] = res["lag_days"]["neg"]

    # 동일인 식별
    nm_match = sum(1 for no, (x, o) in parsed.items() if o["meta"].get("IFR_NM", {}).get("t") == x["flr_nm"])
    res["person_name_eq_list_flr"] = {"n": len(parsed), "eq": nm_match}
    pk = collections.Counter()
    for no, (x, o) in parsed.items():
        m = o["meta"]; pk[(x["corp_code"], m.get("IFR_NM", {}).get("t"), m.get("IFR_ID2", {}).get("t"))] += 1
    res["person_keys"] = {"distinct": len(pk), "multi_filing_persons": sum(1 for v in pk.values() if v > 1)}
    # 보고자 구분·관계
    res["reporter_type"] = dict(collections.Counter(o["meta"].get("IFR_TP", {}).get("t") for _, (x, o) in parsed.items()))
    res["staff_registered"] = dict(collections.Counter(o["meta"].get("STF_RYN", {}).get("t") for _, (x, o) in parsed.items()))
    res["report_kind"] = dict(collections.Counter(o["meta"].get("RPT_DST", {}).get("t") for _, (x, o) in parsed.items()))
    res["meta_codes"] = dict(collections.Counter(c for _, (x, o) in parsed.items() for c in o["meta"]).most_common(40))

    # 정정
    corr = [x for x in S if "정정" in x["report_nm"]]
    res["corrections_in_sample"] = {"n": len(corr), "parsed": sum(1 for x in corr if x["rcept_no"] in parsed)}
    res["report_nm_variants"] = dict(collections.Counter(x["report_nm"] for x in S))

    # 폐지 종목
    ty = ticker_years()
    cur_year = max(v[1] for v in ty.values())
    stat = collections.Counter()
    delist_examples = []
    for x in S:
        sc = x["stock_code"].strip()
        if not sc:
            stat["no_stock_code"] += 1; continue
        if sc not in ty:
            stat["not_in_price_universe"] += 1
            if len(delist_examples) < 6: delist_examples.append((x["corp_name"], sc, x["rcept_dt"]))
            continue
        last = ty[sc][1]
        stat["delisted_by_cutoff" if last < cur_year - 0 else "alive"] += 1
        if last < cur_year and len(delist_examples) < 12:
            delist_examples.append((x["corp_name"], sc, x["rcept_dt"], f"last_price_year {last}"))
    res["delist_check"] = dict(stat)
    res["delist_examples"] = delist_examples
    res["sample_corp_cls"] = dict(collections.Counter(x["corp_cls"] for x in S))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("n_sample", "parse_ok", "parse_success_rate", "parse_fail", "n_rows", "class_rows", "class_other_share", "sign_check", "sum_check", "lag_days", "delist_check")}, ensure_ascii=False, indent=1, default=list))


def corrections():
    """정정 보고의 원본 탐색: 같은 회사·보고자 120일 이내 일반 보고서와 (사유, 증감) 일치 여부."""
    K = P.key()
    S = json.loads((SCR / "sample.json").read_text(encoding="utf-8"))
    corr = [x for x in S if "정정" in x["report_nm"]][:30]
    out = []
    for x in corr:
        b = (d(x["rcept_dt"]) - __import__("datetime").timedelta(days=150)).strftime("%Y%m%d")
        L = P.call("list.json", K, corp_code=x["corp_code"], bgn_de=b, end_de=x["rcept_dt"], pblntf_detail_ty="D002", page_count=100).json().get("list", [])
        same = [y for y in L if y["flr_nm"] == x["flr_nm"] and y["rcept_no"] != x["rcept_no"]]
        out.append({"corr": x["rcept_no"], "n_same_person_prior": len(same), "prior_nonnormal": sum(1 for y in same if "정정" in y["report_nm"]),
                    "prior_nos": [y["rcept_no"] for y in same[:6]]})
    (SCR / "corrections.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out[:3], ensure_ascii=False))
    print("원본 후보 있음", sum(1 for o in out if o["n_same_person_prior"]), "/", len(out))


def _load_parsed():
    S = json.loads((SCR / "sample.json").read_text(encoding="utf-8"))
    out = {}
    for x in S:
        f = SCR / "raw" / f"{x['rcept_no']}.xml"
        if f.exists():
            out[x["rcept_no"]] = (x, P.parse(f.read_bytes()))
    return S, out


def extras():
    """이름 불일치 원인 · 시세 부합(사유 분류 검증, 수익률 아님) · 가격 없는 종목 · 정정 원본 비교."""
    S, parsed = _load_parsed()
    res = {}
    # 1) 이름 불일치 유형
    def norm(n):
        return re.sub(r"[\s()（）]|주식회사|\(주\)|㈜", "", n or "")
    mm = [(x["flr_nm"], o["meta"].get("IFR_NM", {}).get("t")) for no, (x, o) in parsed.items() if o["meta"].get("IFR_NM", {}).get("t") != x["flr_nm"]]
    res["name_mismatch"] = {"n": len(mm), "equal_after_norm": sum(1 for a, b in mm if norm(a) == norm(b)), "examples": mm[:12]}
    # 2) 가격 없는 종목: 연도 분포
    ty = ticker_years()
    miss = [x for no, (x, o) in parsed.items() if x["stock_code"].strip() not in ty]
    res["not_in_price_universe"] = {"n": len(miss), "by_year": dict(collections.Counter(x["rcept_dt"][:4] for x in miss)),
                                     "by_cls": dict(collections.Counter(x["corp_cls"] for x in miss)),
                                     "code_prefix9": sum(1 for x in miss if x["stock_code"].startswith("9")),
                                     "examples": [(x["corp_name"], x["stock_code"], x["rcept_dt"]) for x in miss[:10]]}
    # 3) 시세 부합: 사유별로 단가가 변동일 전후 종가 범위 안에 드는 비율
    tick = {x["stock_code"].strip() for no, (x, o) in parsed.items()}
    close = collections.defaultdict(dict)
    for sub in ("a2a", "a2b"):
        for f in sorted((REPO / "data" / "backfill" / "price" / sub).glob("[0-9][0-9][0-9][0-9].jsonl.gz")):
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    m = re.search(r'"ticker":\s*"([0-9A-Z]{6})"', line)
                    if m and m[1] in tick:
                        r = json.loads(line); close[m[1]][r["date"]] = r["close"]
    def fit(code, dt, price):
        c = close.get(code)
        if not c or price is None: return None
        ds = sorted(k for k in c)
        d0 = f"{dt[:4]}-{dt[4:6]}-{dt[6:]}"
        near = [k for k in ds if abs((d(k.replace('-', '')) - d(dt)).days) <= 6]
        if not near: return None
        lo, hi = min(c[k] for k in near), max(c[k] for k in near)
        return lo * 0.9 <= price <= hi * 1.1
    byc = collections.defaultdict(lambda: [0, 0, 0])
    for no, (x, o) in parsed.items():
        for r in o["rows"]:
            k = P.classify(r["reason"]) if P.classify(r["reason"]) in ("OPEN_BUY", "OPEN_SELL", "BLOCK", "OTC", "OPTION", "COMP", "ISSUE", "ROLE") else ("OTHER:" + r["reason"] if r["reason"] in ("기타(+)", "기타(-)", "대여(-)") else "OTHER_rest")
            v = fit(x["stock_code"].strip(), r["chg_date"], r["price"])
            byc[k][0] += 1
            if v is not None:
                byc[k][1] += 1; byc[k][2] += bool(v)
    res["price_fit_by_class"] = {k: {"rows": a, "testable": b, "fit": c, "fit_rate": round(c / b, 3) if b else None} for k, (a, b, c) in byc.items()}
    # 장내매수 중 시세와 안 맞는 건(분류 오류 후보)
    bad = []
    for no, (x, o) in parsed.items():
        for r in o["rows"]:
            if P.classify(r["reason"]) == "OPEN_BUY" and fit(x["stock_code"].strip(), r["chg_date"], r["price"]) is False:
                bad.append((no, x["corp_name"], r["chg_date"], r["price"])) 
    res["open_buy_price_misfit"] = {"n": len(bad), "examples": bad[:8]}
    OUT2 = SCR / "diag-extras.json"
    OUT2.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=list), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1, default=list)[:6000])


def corr_compare():
    """정정 보고 17건: 같은 보고자의 이전 보고서(최대 4건)를 받아 행 집합이 겹치는지(= 중복 집계 위험) 비교."""
    import datetime as dtm
    K = P.key()
    S, parsed = _load_parsed()
    out = []
    for no, (x, o) in parsed.items():
        if "정정" not in x["report_nm"]:
            continue
        b = (d(x["rcept_dt"]) - dtm.timedelta(days=200)).strftime("%Y%m%d")
        L = P.call("list.json", K, corp_code=x["corp_code"], bgn_de=b, end_de=x["rcept_dt"], pblntf_detail_ty="D002", page_count=100).json().get("list", [])
        prior = [y for y in L if y["flr_nm"] == x["flr_nm"] and y["rcept_no"] < x["rcept_no"]][:4]
        keyset = lambda rows: {(r["chg_date"], r["reason"], r["delta"]) for r in rows}
        mine, found = keyset(o["rows"]), 0
        ov = []
        for y in prior:
            r = P.call("document.xml", K, rcept_no=y["rcept_no"])
            try:
                import io, zipfile
                z = zipfile.ZipFile(io.BytesIO(r.content)); oo = P.parse(z.read(z.namelist()[0]))
            except Exception:
                continue
            ov.append({"no": y["rcept_no"], "name": y["report_nm"][:6], "overlap": len(mine & keyset(oo["rows"])), "n_orig": len(oo["rows"]), "n_corr": len(o["rows"])})
        out.append({"corr": no, "n_prior": len(prior), "cmp": ov})
    (SCR / "corr-compare.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    has = [o for o in out if any(c["overlap"] > 0 for c in o["cmp"])]
    print("정정", len(out), "이전 보고 있음", sum(1 for o in out if o["n_prior"]), "행 겹침 있음", len(has))
    print(json.dumps(out[:5], ensure_ascii=False)[:1500])


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    {"corrections": corrections, "extras": extras, "corr_compare": corr_compare}.get(a, main)()
