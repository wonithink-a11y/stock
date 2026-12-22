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

g = k.convert("drv/all_futures", {**F, "prdCtg": "파생 선물 금양", "itmsNm": "금양       F 202504 (  10)", "clpr": "96.5", "sptPrc": "96.705"})
assert (g["PROD_NM"], g["ISU_NM"], g["TDD_CLSPRC"], g["SPOT_PRC"]) == ("금양 선물", "금양       F 202504 ", "96.50", "96.705"), g
o = k.convert("drv/opt_bydd_trd", {**S, "prdCtg": "파생 옵션 코스피200 위클리M", "itmsNm": "코스피위클리M P 2612W3   612.5", "iptVlty": "128"})
assert (o["PROD_NM"], o["RGHT_TP_NM"], o["ISU_NM"], o["IMP_VOLT"]) == ("코스피200 위클리(월) 옵션", "PUT", "코스피위클리M P 2612W3   612.5 (정규)", "128.00"), o
try:
    k.krx_rows("sto/stk_bydd_trd", "20191230")
    raise AssertionError("2020 앞은 빈 목록이 아니라 오류여야 한다")
except ValueError:
    pass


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

# 연결이 전혀 안 되면 except Exception 으로 못 삼키는 종료, 한 번이라도 됐으면 일반 예외. 키는 메시지에 없다
import importlib  # noqa: E402
import os  # noqa: E402

k = importlib.reload(k)
os.environ["DATA_GO_KR_API_KEY"] = "SECRETKEY"
k.time.sleep = lambda s: None


def down(url, timeout):
    raise k.urllib.error.URLError("timed out")


k.urllib.request.urlopen = down
for reached, want in ((False, SystemExit), (True, RuntimeError)):
    k._reached = reached
    try:
        k.krx_rows("sto/stk_bydd_trd", "20261221")
        raise AssertionError("실패해야 한다")
    except (SystemExit, RuntimeError) as e:
        assert type(e) is want and "SECRETKEY" not in str(e), repr(e)
print("krx_rows OK")
