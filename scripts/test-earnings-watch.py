#!/usr/bin/env python3
"""earnings-watch 판정 회귀 — 네트워크 없음."""
import importlib.util
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sp = importlib.util.spec_from_file_location("ew", HERE / "earnings-watch.py")
w = importlib.util.module_from_spec(sp)
sp.loader.exec_module(w)

good = {"rcept": "a1", "fs": "OFS", "ca": 300, "cl": 100, "li": 100, "eq": 500, "rev": 1000, "op": 150, "ni": 120, "ni1": 100, "ni2": 50}
Q = lambda r, cum, cum0=100, **k: {"rcept": r, "fs": "OFS", "ca": 300, "cl": 100, "li": 100, "eq": 500, "cum": cum, "cum0": cum0, **k}  # noqa: E731
px = {"A": {"mcap": 6e10, "val": 2e8}, "B": {"mcap": 9e11, "val": 2e8}}
scale = lambda a, k: {n: v * k if n in ("ca", "cl", "li", "eq", "rev", "op", "ni", "ni1", "ni2") else v for n, v in a.items()}  # noqa: E731
A = scale(good, 1e8)                                                # PER 5
B = {**scale(good, 1e8), "rcept": "b1", "op": 50e8, "li": 400e8}    # PER 75, 부채 80%
sec = {"A": "x", "B": "x"}
run = lambda old, an, qu=None, no=(), d=date(2026, 12, 1), **k: w.step(old, an, qu or {}, px, sec, no, d, **k)  # noqa: E731

pe = w.peers({"A": (2025, A), "B": (2025, B)}, px, sec)["x"]
assert w.judge(A, px["A"], pe)[0] == [] and "부채비율 50% 미만" in w.judge(B, px["B"], pe)[0]
for k in ("ca", "cl", "li", "eq", "rev", "op", "ni", "ni1", "ni2"):     # 값이 하나라도 없으면 통과하지 못한다
    assert w.judge({**A, k: None}, px["A"], pe)[0], k
assert w.judge(A, None, pe)[0] and w.judge(A, px["A"], None)[0]

assert [w.trend(x) for x in ([], [Q("1", 110)], [Q("1", 90)], [Q("1", 90), Q("2", 95)], [Q("1", 90), Q("2", 100)], [Q("1", 120), Q("2", 90)])] == ["통과", "통과", "주의", "탈락", "통과", "주의"]

an = {"A": (2025, A), "B": (2025, B)}
s0, c0 = run({}, an)
assert [(c["t"], c["to"]) for c in c0] == [("A", "통과")] and set(s0["seen"]) == {"A", "B"}
assert run(s0, an) == (s0, [])                                      # 새 보고서가 없으면 아무것도 안 바뀐다
px["A"]["mcap"] = 9e12
assert run(s0, an)[1] == []                                         # 주가만 올라서는 빠지지 않는다
q1 = {("A", 2026, "11013"): Q("q1", 90)}
s1, c1 = run(s0, an, q1)
assert [(c["from"], c["to"]) for c in c1] == [("통과", "주의")] and s1["names"]["A"]["annual"] == s0["names"]["A"]["annual"]
s2, c2 = run(s1, an, {**q1, ("A", 2026, "11012"): Q("q2", 95)})
assert c2[0]["to"] == "탈락" and s2["names"]["A"]["status"] == "탈락"
assert run(s2, an, {**q1, ("A", 2026, "11012"): Q("q2", 95), ("A", 2026, "11014"): Q("q3", 130)})[1][0]["to"] == "통과"
assert run(s0, an, {("A", 2026, "11013"): Q("q1", 110, li=400)})[1][0]["flags"] == ["부채비율 80%"]
assert run(s2, {"A": (2024, {**A, "rcept": "old"})})[1] == []       # 새 보고서가 응답에서 빠져도 옛 것으로 되돌리지 않는다
px["A"]["mcap"] = 6e10

pr = {"year": 2026, "rev": 1200e8, "op": 200e8, "ni": 150e8, "li": 100e8, "eq": 600e8}
n = lambda no, v: [{"t": "A", "no": no, "filed": 20270220, "v": v}]  # noqa: E731
s3, c3 = run(s0, an, no=n("n1", pr), d=date(2027, 2, 21))
assert c3[0]["to"] == "예비 통과" and s3["names"]["A"]["status"] == "통과"
assert run(s0, an, no=n("n2", {**pr, "ni": 90e8}), d=date(2027, 2, 21))[1][0]["to"] == "예비 탈락"
assert run({**s0, "names": {}}, an, no=n("n3", {**pr, "ni": 90e8}), d=date(2027, 2, 21))[1] == []   # 명단에 없고 조건도 못 맞추면 조용히
sb, _ = run({**s0, "names": {}}, an, no=n("n1", pr), d=date(2027, 2, 21))
assert sb["names"]["A"]["pre"]["ok"]
bad26 = {**A, "rcept": "a2", "ni": 80e8, "ni1": 120e8, "ni2": 100e8}
s4, c4 = run(sb, {**an, "A": (2026, bad26)}, d=date(2027, 3, 20))
assert c4[0]["from"] == "예비" and c4[0]["to"] == "탈락" and "A" not in s4["names"]
ok26 = {"A": (2026, {**A, "rcept": "a2"}), "B": (2026, {**B, "rcept": "b2"})}
s5, c5 = run(s0, ok26, d=date(2027, 3, 20))
assert c5 == [] and s5["names"]["A"]["annual"]["year"] == 2026      # 통과 → 통과는 알리지 않는다
px["A"]["mcap"] = 9e12
s6, c6 = run(s5, ok26, d=date(2027, 4, 6))
assert s6["sweep"] == 2026 and c6[0]["to"] == "탈락" and run(s6, ok26, d=date(2027, 4, 7))[1] == []   # 4월 전체 재판정은 한 번
px["A"]["mcap"] = 6e10

R = lambda sj, i, nm, *v: {"sj_div": sj, "account_id": i, "account_nm": nm, **dict(zip(("thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"), v))}  # noqa: E731
L = [R("BS", "ifrs-full_Equity", "자본총계", "4875"), R("BS", "ifrs-full_EquityAttributableToOwnersOfParent", "지배", "2587"), R("CIS", "ifrs-full_ProfitLoss", "당기순이익", "426", "415", "223"),
     R("CIS", "ifrs-full_ComprehensiveIncomeAttributableToOwnersOfParent", "지배기업지분", "64")]
own = R("CIS", "-표준계정코드 미사용-", "지배기업의 소유주지분", "66", "82", "-8")
assert w.parent(L + [R("CIS", "-표준계정코드 미사용-", "비지배지분", "360"), own]) == {"ni": 66, "ni1": 82, "ni2": -8, "eqp": 2587}
assert w.parent(L) == {"ni": None, "ni1": None, "ni2": None, "eqp": 2587}                    # 못 찾으면 전체 순이익으로 대신하지 않는다
assert w.parent([L[2], R("BS", "ifrs-full_Equity", "자본총계", "4875")])["ni"] == 426          # 다른 주주가 없으면 전체가 곧 주주 몫
r = run({}, {**an, "A": (2025, {**A, "fs": "CFS"})}, refine=lambda *_: {"ni": 120e8, "ni1": 100e8, "ni2": -1, "eqp": 500e8})
assert r[1] == []                                                   # 모회사 주주 몫이 적자면 통과 아님
for c in c0 + c1 + c3 + c4:
    assert "dart.fss.or.kr" in w.line(c, "가나다")

row = lambda fs, sj, nm, **k: {"rcept_no": "1", "reprt_code": k.pop("rc", "11013"), "fs_div": fs, "sj_div": sj, "account_nm": nm, **k}  # noqa: E731
a = w.account([row("OFS", "IS", "영업이익", thstrm_amount="5"), row("CFS", "IS", "영업이익", thstrm_amount="1,000", thstrm_add_amount="", frmtrm_amount="900"), row("CFS", "BS", "부채총계", thstrm_amount="-")])
assert (a["fs"], a["cum"], a["cum0"], a["li"]) == ("CFS", 1000, 900, None)
assert w.account([row("OFS", "IS", "영업이익", rc="11012", thstrm_amount="5")])["cum"] is None     # 반기는 석 달 값을 누적으로 쓰지 않는다

T = ("2. 결산기간 당해사업연도 직전사업연도 - 시작일 2025-01-01 2024-01-01 - 종료일 2025-12-31 2024-12-31 3. 변동내용(단위:천원) - 매출액 229 197 31 15.9 - - 영업이익 19 12 7 58 - "
     "- 당기순이익 -15 9 6 69 - 4. 재무현황(단위:원) - 자산총계 268 237 - 부채총계 68 50 - 자본총계 199 186")
assert w.parse_notice(T, 20260220) == {"year": 2025, "rev": 229e3, "op": 19e3, "ni": -15e3, "li": 68, "eq": 199}
assert w.parse_notice(T.replace("2025-12-31", "2025-06-30"), 20260220) is None and w.parse_notice(T.replace("자본총계 199", "자본총계 -"), 20260220) is None
OLD = T.replace("2. 결산기간 당해사업연도 직전사업연도 - 시작일 2025-01-01 2024-01-01 - 종료일 2025-12-31 2024-12-31 3.", "2.").replace("4. 재무현황", "3. 재무현황")
assert w.parse_notice(OLD, 20250220)["year"] == 2024 and w.parse_notice(OLD, 20250220)["eq"] == 199

assert [w.report(x) for x in ("사업보고서 (2026.12)", "[기재정정]분기보고서 (2026.03)", "반기보고서 (2026.06)", "분기보고서 (2026.09)", "사업보고서 (2026.06)", "감사보고서 (2026.12)")] == \
    [(2026, "11011"), (2026, "11013"), (2026, "11012"), (2026, "11014"), None, None]
have, corp = {("A", 2026, "11014"): {"rcept": "20261110000001"}}, {"A": "1", "B": "2"}
F = [("A", "20261110000001", "분기보고서 (2026.09)"), ("Z", "20270315000009", "사업보고서 (2026.12)")]
assert w.todo(F, have, {"1", "2"}, corp, 2027) == {}                # 이미 받은 접수번호·명단 밖 회사는 안 받는다
assert w.todo(F + [("A", "20270315000001", "사업보고서 (2026.12)")], have, {"1", "2"}, corp, 2027) == {(2026, "11011"): {"1"}}
assert w.todo(F + [("A", "20261201000001", "[기재정정]분기보고서 (2026.09)")], have, {"1", "2"}, corp, 2027) == {(2026, "11014"): {"1"}}
assert all(v == {"2"} for v in w.todo([], have, {"1"}, corp, 2027).values()) and len(w.todo([], have, {"1"}, corp, 2027)) == 8   # 새 상장사는 전부
import tempfile  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    w.CACHE = Path(d) / "x/accounts.jsonl"
    assert w.load_cache() == (set(), {})
    w.save_cache({"2", "1"}, {("A", 2025, "11011"): {**A, "p": {"ni": 1.0, "ni1": None}}, ("A", 2020, "11011"): A}, 2027)
    assert w.load_cache() == ({"1", "2"}, {("A", 2025, "11011"): {**A, "p": {"ni": 1, "ni1": None}}})
print("OK earnings-watch")
