#!/usr/bin/env python3
"""krx_rows.py 회귀 — 공공데이터포털 응답을 KRX 모양으로 되돌리는 규칙(네트워크 없음)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import krx_rows as k  # noqa: E402

S = {"basDt": "20261221", "srtnCd": "0218L0", "itmsNm": "가", "clpr": "100", "vs": "-5", "fltRt": "-.5", "mrktTotAmt": "9"}
r = k.convert("sto/stk_bydd_trd", S)
assert (r["ISU_CD"], r["BAS_DD"], r["TDD_CLSPRC"], r["FLUC_RT"], r["MKTCAP"]) == ("0218L0", "20261221", "100", "-0.50", "9"), r
F = {**S, "prdCtg": "파생 선물 코스피200 (주간)", "clpr": "0", "sptPrc": "813.95", "opnint": "7"}
f = k.convert("drv/fut_bydd_trd", F)
assert (f["PROD_NM"], f["MKT_NM"], f["TDD_CLSPRC"], f["ACC_OPNINT_QTY"]) == ("코스피200 선물", "정규", "", "7"), f
assert k.convert("drv/fut_bydd_trd", {**F, "prdCtg": "파생 선물 코스피200 (야간)"})["MKT_NM"] == "야간"
assert k.convert("drv/fut_bydd_trd", {**F, "prdCtg": "파생 선물 미니코스피200 (주간)"})["PROD_NM"] != "코스피200 선물"


def fake(pages, total):
    calls = []

    def call(func, params, tries=4):
        calls.append(params["pageNo"])
        i = params["pageNo"] - 1
        return {"totalCount": total, "items": {"item": pages[i]} if i < len(pages) else ""}
    k._call = call
    return calls


def fails(ymd):
    try:
        k.krx_rows("sto/stk_bydd_trd", ymd)
    except RuntimeError:
        return True


c = fake([[S, S], [S]], 3)
assert len(k.krx_rows("sto/stk_bydd_trd", "20261221")) == 3 and c == [1, 2], "여러 쪽을 이어 받는다"
fake([], 0)
assert k.krx_rows("sto/stk_bydd_trd", "20261225") == [], "휴장일은 빈 목록"
fake([[S, S]], 3)
assert fails("20261221"), "중간에 끊기면 부분 자료를 돌려주지 않는다"
fake([[S]], 1)
assert fails("20261222"), "다른 날의 답은 거부한다(교훈 81)"
print("krx_rows OK")
