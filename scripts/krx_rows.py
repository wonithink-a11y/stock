#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""krx_rows.py — 하루치 전 종목 시세를 공공데이터포털(금융위원회)에서 받아 옛 KRX Open API 와 같은 모양으로 돌려준다.

KRX Open API 는 2027-01-29 에 끝난다(공지 2026-12-14). 읽는 쪽 7개가 KRX 항목 이름(ISU_CD·TDD_CLSPRC…)을 쓰므로
이름을 여기서 되돌려 계산 코드는 그대로 둔다. 2026-12-21 등 여러 날 전 종목 대조에서 값이 같았다.

갱신: 다음 영업일 13시(KST) 이후. 아직 없는 날·휴장일은 빈 목록 — 둘은 응답만으로 구분되지 않는다.
키: DATA_GO_KR_API_KEY (무료, 하루 1만 건/서비스). 키가 주소에 들어가므로 예외 메시지에 주소를 싣지 않는다.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://apis.data.go.kr/1160100/"
STOCK = "GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3"
PRODUCT = "GetSecuritiesProductInfoService_V3/"
PATHS = {   # 옛 KRX 경로 -> (새 기능, 추가 조건)
    "sto/stk_bydd_trd": (STOCK, {"mrktCls": "KOSPI"}),
    "sto/ksq_bydd_trd": (STOCK, {"mrktCls": "KOSDAQ"}),
    "etp/etf_bydd_trd": (PRODUCT + "getETFPriceInfo_V3", {}),
    "etp/etn_bydd_trd": (PRODUCT + "getETNPriceInfo_V3", {}),
    "gen/gold_bydd_trd": ("GetGeneralProductInfoService_V3/getGoldPriceInfo_V3", {}),
    "drv/opt_bydd_trd": ("GetDerivativeProductInfoService_V3/getOptionsPriceInfo_V3", {"likeItmsNm": "코스피"}),
    "drv/all_futures": ("GetDerivativeProductInfoService_V3/getStockFuturesPriceInfo_V3", {}),   # 지수·금리·통화·주식선물 전부
    "drv/fut_bydd_trd": ("GetDerivativeProductInfoService_V3/getStockFuturesPriceInfo_V3", {"likeItmsNm": "코스피200 F"}),
}
FIELDS = {"ISU_NM": "itmsNm", "TDD_CLSPRC": "clpr", "CMPPREVDD_PRC": "vs", "FLUC_RT": "fltRt", "TDD_OPNPRC": "mkp",
          "TDD_HGPRC": "hipr", "TDD_LWPRC": "lopr", "ACC_TRDVOL": "trqu", "ACC_TRDVAL": "trPrc", "MKTCAP": "mrktTotAmt",
          "LIST_SHRS": "lstgStCnt", "MKT_NM": "mrktCtg", "INVSTASST_NETASST_TOTAMT": "nPptTotAmt",
          "SETL_PRC": "stmPrc", "IMP_VOLT": "iptVlty", "NAV": "nav", "IDX_IND_NM": "bssIdxIdxNm", "OBJ_STKPRC_IDX": "bssIdxClpr",
          "SPOT_PRC": "sptPrc", "ACC_OPNINT_QTY": "opnint"}
OPTIONS = {"코스피200": "코스피200 옵션", "미니코스피200": "미니코스피200 옵션",
           "코스피200 위클리M": "코스피200 위클리(월) 옵션", "코스피200 위클리": "코스피200 위클리(목) 옵션"}
FIRST_DAY = "20200102"   # 이 소스의 첫 자료(2026-12-22 실측). 그 앞은 research/strategy-lab/data/krx-raw 등 보관본
DAY_SUFFIX = {"코스피200", "미니코스피200", "코스닥150", "미국달러", "3년국채", "10년국채"}   # KRX 이름에 (주간)이 붙는 상품
PAGE = 5000
_reached = False      # 이 실행에서 한 번이라도 답을 받았는가


def _call(func, params, tries=6):
    """GitHub 서버에서는 요청의 약 30%가 시간 초과되고, 12대 중 3대는 끝까지 안 된다(2026-12-22 실측).
    그래서 짧게 여러 번 묻고, 한 번도 답을 못 받은 채 다 쓰면 작업을 끝낸다 — notify-failure.yml 이 다른 서버에서 다시 돌린다."""
    global _reached
    key = os.environ.get("DATA_GO_KR_API_KEY", "").strip()
    env = Path(__file__).resolve().parent.parent / ".env"
    if not key and env.exists():          # 이 PC 에서 직접 돌릴 때
        key = next((x.split("=", 1)[1].strip().strip("\"'") for x in env.read_text(encoding="utf-8").splitlines()
                    if x.startswith("DATA_GO_KR_API_KEY=")), "")
    key = urllib.parse.unquote(key)
    if not key:
        raise RuntimeError("DATA_GO_KR_API_KEY 가 없다")
    url = BASE + func + "?" + urllib.parse.urlencode({"serviceKey": key, "resultType": "json", **params})
    for k in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                res = json.loads(r.read().decode("utf-8"))["response"]
            if res["header"]["resultCode"] != "00":
                raise ValueError("resultCode %s %s" % (res["header"]["resultCode"], res["header"].get("resultMsg")))
            _reached = True
            return res["body"]
        except Exception as e:            # noqa: BLE001
            code = getattr(e, "code", None)
            if k == tries - 1 or code in (400, 401, 403):
                msg = "공공데이터 %s 실패: %s %s" % (func.split("/")[-1], type(e).__name__, code or e)
                if not _reached:
                    raise SystemExit(msg) from None      # except Exception 에 묻혀 '성공'으로 끝나지 않게
                raise RuntimeError(msg) from None
            time.sleep(2 * (k + 1))


def _num(v):
    """'.39' → '0.39', '-.5' → '-0.5' (KRX 표기)."""
    return re.sub(r"^(-?)\.", r"\g<1>0.", str(v)) if v not in (None, "") else ""


def convert(path, r):
    """공공데이터 한 행 → KRX 항목 이름. 파생은 주간(정규)만 있다 — 야간 행은 이 소스에 없다."""
    out = {"BAS_DD": str(r["basDt"]), "ISU_CD": r["srtnCd"]}
    for krx, pub in FIELDS.items():
        if pub in r:
            out[krx] = r[pub] if krx in ("ISU_NM", "IDX_IND_NM", "MKT_NM") else _num(r[pub])
    if out.get("FLUC_RT"):
        out["FLUC_RT"] = "%.2f" % float(out["FLUC_RT"])
    if "stLstgCnt" in r:                  # ETF·ETN 은 상장좌수 항목 이름이 다르다
        out["LIST_SHRS"] = r["stLstgCnt"]
    if path.startswith("drv/"):
        cat = r["prdCtg"].split(" ", 2)[2]    # '파생 선물 코스피200 (주간)' → '코스피200 (주간)'
        if path == "drv/opt_bydd_trd":
            out["PROD_NM"] = OPTIONS.get(cat, cat)
            out["RGHT_TP_NM"] = "CALL" if " C " in r["itmsNm"] else "PUT"
            out["ISU_NM"] += " (정규)"
        else:
            base = cat.replace(" (주간)", "").replace(" (야간)", "")
            out["PROD_NM"] = base + " 선물"
            out["MKT_NM"] = "야간" if cat.endswith("(야간)") else "정규"
            out["ISU_NM"] = re.sub(r"\(\s*\d+\)$", "", out["ISU_NM"])      # 주식선물 이름 끝의 승수 '(  10)' — KRX 에는 없다
            if base in DAY_SUFFIX:
                out["ISU_NM"] += " (야간)" if out["MKT_NM"] == "야간" else " (주간)"
        prices = ("TDD_CLSPRC", "TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC")
        for k in prices + ("CMPPREVDD_PRC", "SPOT_PRC", "SETL_PRC", "IMP_VOLT"):
            if out.get(k):
                out[k] = max("%.2f" % float(out[k]), out[k], key=len)     # 자릿수만 맞춘다 — 96.705 를 자르지 않는다
        if float(out["TDD_CLSPRC"] or 0) == 0:    # 거래 없음 — KRX 는 빈 칸, 여기는 0 으로 준다
            for k in prices + ("CMPPREVDD_PRC",):
                out[k] = ""
    return out


def krx_rows(path, ymd):
    if ymd < FIRST_DAY:                   # 빈 목록을 돌려주면 휴장일로 기록된다
        raise ValueError("%s: 공공데이터포털 자료는 %s 부터다" % (ymd, FIRST_DAY))
    func, extra = PATHS[path]
    rows, page = [], 1
    while True:
        body = _call(func, {"basDt": ymd, "numOfRows": PAGE, "pageNo": page, **extra})
        got = (body.get("items") or {}).get("item") or []
        rows += got if isinstance(got, list) else [got]
        if len(rows) >= int(body["totalCount"]):
            break
        if not got:
            raise RuntimeError("공공데이터 %s %s: %d/%s 행에서 끊겼다" % (path, ymd, len(rows), body["totalCount"]))
        page += 1
    bad = {str(r["basDt"]) for r in rows} - {ymd}
    if bad:                               # 교훈 81 — 요청한 날의 답인지 본다
        raise RuntimeError("공공데이터 %s: %s 를 물었는데 %s 가 왔다" % (path, ymd, sorted(bad)[:3]))
    return [convert(path, r) for r in rows]
