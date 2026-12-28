#!/usr/bin/env python3
"""build-filing-dates.py — DART 목록 해석과 SEC 값 대조(네트워크 없음)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sp = importlib.util.spec_from_file_location("bfd", ROOT / "scripts/build-filing-dates.py")
B = importlib.util.module_from_spec(sp)
sp.loader.exec_module(B)

r = lambda code, nm, no: {"stock_code": code, "report_nm": nm, "rcept_no": no}   # noqa: E731
got = B.parse_kr([r("0218L0", "[기재정정]사업보고서 (2025.12)", "20261215000001"), r("0218L0", "사업보고서 (2025.12)", "20260316000009"),
                  r("0218L0", "사업보고서 (2025.12)", "20260316000009"), r("0218L0", "[첨부추가]분기보고서 (2026.09)", "20261116000001"),
                  r("999999", "분기보고서 (2026.09)", "20261116000002"), r("0218L0", "주요사항보고서", "20261117000001")], {"0218L0"})
assert got == {"0218L0": {"2025.12": ["20260316000009", "20261215000001"], "2026.09": ["20261116000001"]}}, got


def usd(rows, unit="USD"):
    return {"units": {unit: [dict(zip(("start", "end", "val", "filed"), x)) for x in rows]}}


Y = lambda v24, v25, late=None: [("2024-01-01", "2024-12-31", v24, "2025-02-10"), ("2025-01-01", "2025-12-31", v25, "2026-02-10"),   # noqa: E731
                                 ("2025-01-01", "2025-12-31", late or v25, "2027-02-10")]
facts = {"NetIncomeLoss": usd(Y(80, 100) + [("2026-01-01", "2026-03-31", 30, "2026-05-01")]),
         "StockholdersEquity": usd([(None, "2024-12-31", 400, "2025-02-10"), (None, "2025-12-31", 500, "2026-02-10"), (None, "2026-03-31", 520, "2026-05-01")]),
         "Liabilities": usd([(None, "2025-12-31", 250, "2026-02-10")]), "Assets": usd([(None, "2025-12-31", 750, "2026-02-10")]),
         "Revenues": usd(Y(1000, 1100)),
         "EarningsPerShareDiluted": usd(Y(8, 10, 99) + [("2025-01-01", "2025-03-31", 2, "2025-05-01"), ("2026-01-01", "2026-03-31", 3, "2026-05-01")], "USD/shares")}
f = {"epsTtm": 11, "bvps": 52, "roe": 20.0, "roeHistory5y": [20.0, 20.0], "debtRatioRaw": 50.0, "revenueGrowthYoY": 12.0, "buybackOrDividendHistory": False}
v = B.verify_us(facts, f, "2026-12-04")
assert v["epsTtm"] == {"v": 11, "period": "2026-03-31", "filed": "20260501"}, v     # 10 + 3 − 2, 나중(2027) 접수값 99 는 보지 않는다
assert v["bvps"]["filed"] == "20260501" and v["roe"] == {"v": 20.0, "period": "2025-12-31", "filed": "20260210"}, v
assert v["roeHistory5y"]["v"] == [20.0, 20.0] and v["debtRatioRaw"]["filed"] == "20260210", v
assert "revenueGrowthYoY" not in v and "buybackOrDividendHistory" not in v, "맞지 않는 값(10% 인데 12%)·근거 없는 '없음'은 미확인"
assert "roeHistory5y" not in B.verify_us(facts, {**f, "roeHistory5y": [25.0, 20.0]}, "2026-12-04"), "5년치 중 하나라도 다르면 미확인"
assert B.verify_us(facts, f, "2026-04-30")["roe"] and "bvps" not in B.verify_us(facts, f, "2026-04-30"), "받은 날 뒤의 보고서는 근거가 아니다"

d = json.loads((ROOT / "config/filing-dates.json").read_text(encoding="utf-8"))
assert all(len(n) == 14 and n.isdigit() for p in d["kr"].values() for x in p.values() for n in x), "접수번호 14자리"
assert d["krCheckedThrough"] >= "20261227" and set(d["krValueAsOf"]) >= {"default"}
print("test-filing-dates: ok")
