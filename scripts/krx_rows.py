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

BASE = "https://apis.data.go.kr/1160100/"
STOCK = "GetStockSecuritiesInfoService_V3/getStockPriceInfo_V3"
PRODUCT = "GetSecuritiesProductInfoService_V3/"
PATHS = {   # 옛 KRX 경로 -> (새 기능, 추가 조건)
    "sto/stk_bydd_trd": (STOCK, {"mrktCls": "KOSPI"}),
    "sto/ksq_bydd_trd": (STOCK, {"mrktCls": "KOSDAQ"}),
    "etp/etf_bydd_trd": (PRODUCT + "getETFPriceInfo_V3", {}),
    "etp/etn_bydd_trd": (PRODUCT + "getETNPriceInfo_V3", {}),
    "gen/gold_bydd_trd": ("GetGeneralProductInfoService_V3/getGoldPriceInfo_V3", {}),
    "drv/fut_bydd_trd": ("GetDerivativeProductInfoService_V3/getStockFuturesPriceInfo_V3", {"likeItmsNm": "코스피200 F"}),
}
FIELDS = {"ISU_NM": "itmsNm", "TDD_CLSPRC": "clpr", "CMPPREVDD_PRC": "vs", "FLUC_RT": "fltRt", "TDD_OPNPRC": "mkp",
          "TDD_HGPRC": "hipr", "TDD_LWPRC": "lopr", "ACC_TRDVOL": "trqu", "ACC_TRDVAL": "trPrc", "MKTCAP": "mrktTotAmt",
          "LIST_SHRS": "lstgStCnt", "NAV": "nav", "IDX_IND_NM": "bssIdxIdxNm", "OBJ_STKPRC_IDX": "bssIdxClpr",
          "SPOT_PRC": "sptPrc", "ACC_OPNINT_QTY": "opnint"}
PAGE = 5000
_reached = False      # 이 실행에서 한 번이라도 답을 받았는가


def _call(func, params, tries=6):
    """GitHub 서버에서는 요청의 약 30%가 시간 초과되고, 12대 중 3대는 끝까지 안 된다(2026-12-22 실측).
    그래서 짧게 여러 번 묻고, 한 번도 답을 못 받은 채 다 쓰면 작업을 끝낸다 — notify-failure.yml 이 다른 서버에서 다시 돌린다."""
    global _reached
    key = urllib.parse.unquote(os.environ.get("DATA_GO_KR_API_KEY", "").strip())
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
    """공공데이터 한 행 → KRX 항목 이름."""
    out = {"BAS_DD": str(r["basDt"]), "ISU_CD": r["srtnCd"]}
    for krx, pub in FIELDS.items():
        if pub in r:
            out[krx] = r[pub] if krx in ("ISU_NM", "IDX_IND_NM") else _num(r[pub])
    if out.get("FLUC_RT"):
        out["FLUC_RT"] = "%.2f" % float(out["FLUC_RT"])
    if path == "drv/fut_bydd_trd":
        cat = r["prdCtg"]                 # '파생 선물 코스피200 (주간)'
        out["PROD_NM"] = "코스피200 선물" if " 코스피200 (" in cat else cat
        out["MKT_NM"] = "야간" if cat.endswith("(야간)") else "정규"
        for k in ("TDD_CLSPRC", "TDD_OPNPRC", "TDD_HGPRC", "TDD_LWPRC"):
            if float(out.get(k) or 0) == 0:
                out[k] = ""               # 거래 없음 — KRX 는 빈 칸, 여기는 0 으로 준다
    return out


def krx_rows(path, ymd):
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
