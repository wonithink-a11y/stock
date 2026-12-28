"""한국투자증권(KIS) Open API 어댑터 — 국내(KR)·해외 나스닥(US), 모의/실전 겸용.

★ 실전 TR_ID 는 2026-09-22 KIS 공식 저장소(open-trading-api @b4e6249)와 대조해 **13개 전부 일치**했다
   (docs/control/autotrader-실전TRID-대조-2026-09-22.md). 같은 대조에서 주문 본문 2건(해외 거래소 코드 D1·국내
   EXCG_ID_DVSN_CD D2)을 공식대로 고쳤다. 실전 주문에는 여전히 사용자 확인(`live.tr_ids_reviewed`) 게이트가 걸려 있다.
★ 주문은 재시도하지 않는다(중복 매수의 대가가 조회 실패보다 훨씬 크다). 조회만 EGW00201/EGW00215/EGW00300 에서 재시도.
★ 실전 주문은 어댑터도 한 번 더 잠근다: `orders_enabled` 가 True 로 만들어진 인스턴스만 실주문을 낸다
   (CLI 가 게이트를 통과한 `--execute` 실행에만 True 를 준다).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .broker import Broker
from .config import REPO_ROOT, key_names, refuse_if_plan_only, state_dir
from .models import Intent, OpenOrder, Position

KST = timezone(timedelta(hours=9))

DOMAINS = {
    "paper": "https://openapivts.koreainvestment.com:29443",
    "live": "https://openapi.koreainvestment.com:9443",
}

# (시장, 용도) -> (모의 TR_ID, 실전 TR_ID). 실전 값은 공식 예제와 대조 완료(모듈 docstring).
TR_IDS: Dict[Tuple[str, str], Tuple[str, str]] = {
    ("KR", "buy"): ("VTTC0012U", "TTTC0012U"),
    ("KR", "sell"): ("VTTC0011U", "TTTC0011U"),
    ("KR", "balance"): ("VTTC8434R", "TTTC8434R"),
    ("KR", "ccld"): ("VTTC0081R", "TTTC0081R"),
    ("KR", "price"): ("FHKST01010100", "FHKST01010100"),
    ("US", "buy"): ("VTTT1002U", "TTTT1002U"),
    ("US", "sell"): ("VTTT1001U", "TTTT1006U"),
    ("US", "cancel"): ("VTTT1004U", "TTTT1004U"),
    ("US", "balance"): ("VTTS3012R", "TTTS3012R"),
    ("US", "nccs"): ("VTTS3018R", "TTTS3018R"),
    ("US", "psamount"): ("VTTS3007R", "TTTS3007R"),
    ("US", "ccnl"): ("VTTS3035R", "TTTS3035R"),             # 체결내역 — 모의는 2026-09-22 실측, 실전은 V→T 유도(조회 전용)
    ("US", "price"): ("HHDFS00000300", "HHDFS00000300"),
}
QUOTE_KEYS = {("KR", "price"), ("US", "price")}       # 모의/실전 구분 없는 시세 TR

PATHS = {
    ("KR", "order"): "/uapi/domestic-stock/v1/trading/order-cash",
    ("KR", "balance"): "/uapi/domestic-stock/v1/trading/inquire-balance",
    ("KR", "ccld"): "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
    ("KR", "price"): "/uapi/domestic-stock/v1/quotations/inquire-price",
    ("US", "order"): "/uapi/overseas-stock/v1/trading/order",
    ("US", "cancel"): "/uapi/overseas-stock/v1/trading/order-rvsecncl",
    ("US", "balance"): "/uapi/overseas-stock/v1/trading/inquire-balance",
    ("US", "nccs"): "/uapi/overseas-stock/v1/trading/inquire-nccs",
    ("US", "psamount"): "/uapi/overseas-stock/v1/trading/inquire-psamount",
    ("US", "ccnl"): "/uapi/overseas-stock/v1/trading/inquire-ccnl",
    ("US", "price"): "/uapi/overseas-price/v1/quotations/price",
}

_RETRYABLE = {"EGW00201", "EGW00215", "EGW00300"}   # 00215 = 원장(계좌) 초당 건수 초과 — 조회(GET)만 재시도
_LAST: Dict[Tuple[str, str], float] = {}   # (도메인, 계좌) → 마지막 요청 시각. 같은 계좌의 여러 프로필 클라이언트가 간격을 이어 쓴다
MAX_PAGES = 100
US_EXCHANGE = "NASD"          # 잔고·미체결 조회용 — 실전에서 NASD 는 '미국 전체'(공식 예제 inquire_balance/nccs)
US_QUOTE_EXCHANGES = ("NAS", "AMS", "NYS")    # 시세용 코드가 다르다. 앞에서부터 값이 나올 때까지
# 주문·취소·매수가능은 **종목의 거래소 코드**를 따로 준다(공식 예제 overseas_stock/order: NASD·NYSE·AMEX).
# 시세에서 값이 나온 거래소를 주문 코드로 바꿔 쓴다. SOXL(NYSE Arca)은 KIS 분류로 AMEX(2026-09-22 실전 TR 대조 D1).
US_ORDER_EXCHANGE = {"NAS": "NASD", "AMS": "AMEX", "NYS": "NYSE"}


class KisError(RuntimeError):
    pass


def tr_id(market: str, purpose: str, mode: str) -> str:
    pair = TR_IDS[(market, purpose)]
    return pair[0] if mode == "paper" else pair[1]


def _i(x, default=0) -> int:
    try:
        return int(float(str(x).strip() or default))
    except (TypeError, ValueError):
        return default


def _f(x, default=0.0) -> float:
    try:
        return float(str(x).strip() or default)
    except (TypeError, ValueError):
        return default


class KisClient:
    def __init__(self, mode: str, key: str, secret: str, account: str, token_dir: Path,
                 http: Optional[Callable] = None, sleep: Callable[[float], None] = time.sleep,
                 min_interval: Optional[float] = None):
        if mode not in ("paper", "live"):
            raise ValueError("mode 는 paper|live")
        if not (key and secret and account):
            raise KisError("앱키·시크릿·계좌번호가 필요하다")
        self.mode = mode
        self.key, self.secret = key, secret
        acc = account.split("-", 1)
        self.cano, self.prdt = acc[0], (acc[1] if len(acc) > 1 else "01")
        self.base = DOMAINS[mode]
        self.token_file = Path(token_dir) / f"token_{mode}.json"
        self._http = http or self._default_http
        self._sleep = sleep
        self._min = min_interval if min_interval is not None else (1.2 if mode == "paper" else 0.2)
        self._token: Optional[str] = None

    @staticmethod
    def _default_http(method, url, **kw):
        import requests
        return requests.request(method, url, **kw)

    def _request(self, method, url, **kw):
        k = (self.base, self.cano)                     # 프로필이 바뀌어도 같은 계좌면 간격이 이어진다(2026-10-19 EGW00215)
        wait = _LAST.get(k, 0.0) + self._min - time.monotonic()
        if wait > 0:
            self._sleep(wait)
        _LAST[k] = time.monotonic()
        return self._http(method, url, **kw)

    def _get_token(self) -> str:
        if self._token:
            return self._token
        if self.token_file.exists():
            try:
                c = json.loads(self.token_file.read_text(encoding="utf-8"))
                exp = datetime.strptime(c["expiresAt"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
                if exp - timedelta(minutes=10) > datetime.now(KST) and c.get("appKeyTail") == self.key[-4:]:
                    self._token = c["accessToken"]
                    return self._token
            except (ValueError, KeyError, OSError):
                pass
        for attempt in range(2):
            r = self._request("POST", self.base + "/oauth2/tokenP",
                              data=json.dumps({"grant_type": "client_credentials",
                                               "appkey": self.key, "appsecret": self.secret}),
                              headers={"content-type": "application/json"}, timeout=20)
            body = r.json()
            # 같은 앱키로 다른 작업(스냅샷·다른 러너)이 방금 받았으면 "1분당 1회"로 거절된다 — 발급은 주문이 아니라 한 번 기다려도 안전
            if attempt == 0 and "1분당" in str(body.get("error_description", "")):
                self._sleep(61)
                continue
            break
        if r.status_code != 200 or "access_token" not in body:
            raise KisError("토큰 발급 실패: " + str(body.get("error_description", body.get("msg1", "")))[:200])
        self._token = body["access_token"]
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        self.token_file.write_text(json.dumps({
            "accessToken": self._token, "expiresAt": body.get("access_token_token_expired", ""),
            "appKeyTail": self.key[-4:]}, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            pass
        return self._token

    def headers(self, tr: str, extra: Optional[dict] = None) -> dict:
        h = {"content-type": "application/json; charset=utf-8", "authorization": "Bearer " + self._get_token(),
             "appkey": self.key, "appsecret": self.secret, "tr_id": tr, "custtype": "P"}
        if extra:
            h.update(extra)
        return h

    def get(self, market: str, purpose: str, params: dict, label: str, retries: int = 3,
            extra_headers: Optional[dict] = None):
        """조회(GET). EGW00201/00300·전송 오류는 재시도한다. (response, body) 반환."""
        tr = tr_id(market, purpose, self.mode)
        url = self.base + PATHS[(market, purpose)]
        for attempt in range(retries):
            try:
                r = self._request("GET", url, headers=self.headers(tr, extra_headers), params=params, timeout=20)
            except Exception as e:                      # noqa: BLE001 — 전송 오류
                if attempt >= retries - 1:
                    raise KisError(f"{label}: 전송 실패 {e}") from e
                self._sleep(self._min * (attempt + 1))
                continue
            body = r.json()
            if r.status_code == 200 and body.get("rt_cd") == "0":
                return r, body
            if body.get("msg_cd") in _RETRYABLE and attempt < retries - 1:
                self._sleep(self._min * (attempt + 1))
                continue
            raise KisError(f"{label}: {body.get('msg_cd')} {body.get('msg1')}")
        raise KisError(f"{label}: 재시도 소진")

    def post(self, market: str, purpose: str, payload: dict, label: str, tr_purpose: Optional[str] = None) -> dict:
        """주문·취소(POST). **재시도하지 않는다.**"""
        refuse_if_plan_only()
        tr = tr_id(market, tr_purpose or purpose, self.mode)
        r = self._request("POST", self.base + PATHS[(market, purpose)], headers=self.headers(tr),
                          data=json.dumps(payload), timeout=20)
        body = r.json()
        if r.status_code != 200 or body.get("rt_cd") != "0":
            e = KisError(f"{label}: {body.get('msg_cd')} {body.get('msg1')}")
            # 확실한 거절만 거절이다. 서버 오류·알 수 없는 응답은 접수됐을 수도 있어 엔진이 주문내역으로 확인한다
            e.rejected = (r.status_code == 200 and bool(body.get("rt_cd"))) or body.get("msg_cd") in _RETRYABLE
            raise e
        return body

    def paginate(self, market: str, purpose: str, params: dict, label: str, list_key: str,
                 cursor: Tuple[str, str], req_cursor: Tuple[str, str]) -> List[dict]:
        """연속조회를 끝까지 따라간다. 상한에 걸리면 잘린 목록을 전체인 척 돌려주지 않고 실패시킨다."""
        rows: List[dict] = []
        extra = None
        p = dict(params)
        for page in range(1, MAX_PAGES + 1):
            r, body = self.get(market, purpose, p, f"{label}(page {page})", extra_headers=extra)
            out = body.get(list_key) or []
            rows += [out] if isinstance(out, dict) else out
            if (r.headers.get("tr_cont") or "").strip() not in ("F", "M"):
                return rows
            extra = {"tr_cont": "N"}
            p = {**p, req_cursor[0]: body.get(cursor[0], ""), req_cursor[1]: body.get(cursor[1], "")}
        raise KisError(f"{label}: {MAX_PAGES}페이지에서 안 끝났다 — 부분 결과를 돌려주지 않는다")


class KisBroker(Broker):
    name = "kis"
    tracks_orders = True

    def __init__(self, client: KisClient, orders_enabled: bool = False):
        self.c = client
        self.mode = client.mode
        self.orders_enabled = orders_enabled
        self._us_excg: Dict[str, str] = {}             # 종목 -> 주문용 거래소 코드(시세 조회가 채운다)

    def us_order_exchange(self, symbol: str) -> str:
        """해외 주문·취소·매수가능에 쓸 거래소 코드. 모르면 시세로 확인하고, 그래도 모르면 **추측하지 않고** 실패한다."""
        if symbol not in self._us_excg:
            self.quote(symbol, "US")
        if symbol not in self._us_excg:
            raise KisError(f"{symbol}: 거래소를 확인하지 못했다(NAS·AMS·NYS 시세 모두 없음) — 주문하지 않는다")
        return self._us_excg[symbol]

    # ---------------------------------------------------------------- 조회
    def positions(self, market: str) -> List[Position]:
        if market == "KR":
            params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "AFHR_FLPR_YN": "N", "OFL_YN": "",
                      "INQR_DVSN": "02", "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N",
                      "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00", "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""}
            rows = self.c.paginate("KR", "balance", params, "국내 잔고", "output1",
                                   ("ctx_area_fk100", "ctx_area_nk100"), ("CTX_AREA_FK100", "CTX_AREA_NK100"))
            return [Position((r.get("pdno") or "").strip(), "KR", _i(r.get("hldg_qty")), _f(r.get("pchs_avg_pric")),
                             _f(r.get("prpr")), (r.get("prdt_name") or "").strip())
                    for r in rows if _i(r.get("hldg_qty")) > 0]
        params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "OVRS_EXCG_CD": US_EXCHANGE,
                  "TR_CRCY_CD": "USD", "CTX_AREA_FK200": "", "CTX_AREA_NK200": ""}
        rows = self.c.paginate("US", "balance", params, "해외 잔고", "output1",
                               ("ctx_area_fk200", "ctx_area_nk200"), ("CTX_AREA_FK200", "CTX_AREA_NK200"))
        return [Position((r.get("ovrs_pdno") or "").strip(), "US", _i(r.get("ovrs_cblc_qty")), _f(r.get("pchs_avg_pric")),
                         _f(r.get("now_pric2")), (r.get("ovrs_item_name") or "").strip())
                for r in rows if _i(r.get("ovrs_cblc_qty")) > 0]

    def cash(self, market: str, ref_symbol: Optional[str] = None) -> float:
        if market == "KR":
            params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "AFHR_FLPR_YN": "N", "OFL_YN": "",
                      "INQR_DVSN": "02", "UNPR_DVSN": "01", "FUND_STTL_ICLD_YN": "N",
                      "FNCG_AMT_AUTO_RDPT_YN": "N", "PRCS_DVSN": "00", "CTX_AREA_FK100": "", "CTX_AREA_NK100": ""}
            _, body = self.c.get("KR", "balance", params, "국내 예수금")
            s = (body.get("output2") or [{}])[0]
            # 예수금이 둘이다 — D+0(dnca_tot_amt)와 D+2(prvs_rcdl_excc_amt). 보수적으로 작은 쪽을 쓴다.
            return float(min(_i(s.get("dnca_tot_amt")), _i(s.get("prvs_rcdl_excc_amt"))))
        if not ref_symbol:
            raise KisError("해외 주문가능 금액은 기준 종목(ref_symbol)이 필요하다")
        px = self.quote(ref_symbol, "US")
        params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "OVRS_EXCG_CD": self.us_order_exchange(ref_symbol),
                  "OVRS_ORD_UNPR": f"{px:.2f}", "ITEM_CD": ref_symbol}
        _, body = self.c.get("US", "psamount", params, "해외 매수가능")
        return _f((body.get("output") or {}).get("ord_psbl_frcr_amt"))

    def fills(self, market: str, start: str, end: str) -> List[dict]:
        """기간(YYYYMMDD) 체결내역 — 주문번호별 **누적** 체결수량·평균체결가. 계좌 단위라 호출부가 우리 주문번호로 거른다."""
        return [{k: o[k] for k in ("orderNo", "symbol", "side", "qty", "price", "day")} for o in self.orders(market, start, end) if o["qty"] > 0]

    def orders(self, market: str, start: str, end: str) -> List[dict]:
        """기간의 모든 주문(미체결·거절 포함). 체결 조회와 같은 요청이다(체결구분 00 = 전체).

        취소 전표도 원주문과 같은 방향·수량의 한 줄로 온다(2026-12-28 모의 실측: cncl_yn=Y, orgn_odno=원주문번호). 버리지 않고
        orig·cancel·left(잔량)를 붙여 넘긴다 — 무엇이 우리 주문인지는 엔진이 가른다. 해외는 실측 전이라 붙이지 않는다.
        """
        if market == "KR":
            params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "INQR_STRT_DT": start, "INQR_END_DT": end,
                      "SLL_BUY_DVSN_CD": "00", "PDNO": "", "CCLD_DVSN": "00", "INQR_DVSN": "00",
                      "INQR_DVSN_3": "00", "ORD_GNO_BRNO": "", "ODNO": "", "INQR_DVSN_1": "",
                      "CTX_AREA_FK100": "", "CTX_AREA_NK100": "", "EXCG_ID_DVSN_CD": "KRX"}
            rows = self.c.paginate("KR", "ccld", params, "국내 체결", "output1",
                                   ("ctx_area_fk100", "ctx_area_nk100"), ("CTX_AREA_FK100", "CTX_AREA_NK100"))
            q, px, oq = "tot_ccld_qty", "avg_prvs", "ord_qty"
        else:
            params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "PDNO": "%", "ORD_STRT_DT": start,
                      "ORD_END_DT": end, "SLL_BUY_DVSN": "00", "CCLD_NCCS_DVSN": "00", "OVRS_EXCG_CD": "%",
                      "SORT_SQN": "DS", "ORD_DT": "", "ORD_GNO_BRNO": "", "ODNO": "",
                      "CTX_AREA_NK200": "", "CTX_AREA_FK200": ""}
            rows = self.c.paginate("US", "ccnl", params, "해외 체결", "output",
                                   ("ctx_area_fk200", "ctx_area_nk200"), ("CTX_AREA_FK200", "CTX_AREA_NK200"))
            q, px, oq = "ft_ccld_qty", "ft_ccld_unpr3", "ft_ord_qty"
        return [{"orderNo": (r.get("odno") or "").strip(), "symbol": (r.get("pdno") or "").strip(),
                 "side": "SELL" if r.get("sll_buy_dvsn_cd") == "01" else "BUY", "qty": _i(r.get(q)),
                 "price": _f(r.get(px)), "day": (r.get("ord_dt") or "").strip(), "ordQty": _i(r.get(oq)),
                 "at": (r.get("dmst_ord_dt") or r.get("ord_dt") or "").strip() + (r.get("thco_ord_tmd") or r.get("ord_tmd") or "").strip(),
                 **({"orig": (r.get("orgn_odno") or "").strip().lstrip("0"), "cancel": r.get("cncl_yn") == "Y", "left": _i(r.get("rmn_qty"))}
                    if market == "KR" else {})}
                for r in rows]

    def open_orders(self, market: str) -> List[OpenOrder]:
        if market == "KR":
            today = datetime.now(KST).strftime("%Y%m%d")
            params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "INQR_STRT_DT": today, "INQR_END_DT": today,
                      "SLL_BUY_DVSN_CD": "00", "PDNO": "", "CCLD_DVSN": "02", "INQR_DVSN": "00",
                      "INQR_DVSN_3": "00", "ORD_GNO_BRNO": "", "ODNO": "", "INQR_DVSN_1": "",
                      "CTX_AREA_FK100": "", "CTX_AREA_NK100": "", "EXCG_ID_DVSN_CD": "KRX"}
            rows = self.c.paginate("KR", "ccld", params, "국내 미체결", "output1",
                                   ("ctx_area_fk100", "ctx_area_nk100"), ("CTX_AREA_FK100", "CTX_AREA_NK100"))
            return [OpenOrder((r.get("odno") or "").strip(), (r.get("pdno") or "").strip(), "KR",
                              "SELL" if r.get("sll_buy_dvsn_cd") == "01" else "BUY",
                              _i(r.get("ord_qty")), _i(r.get("tot_ccld_qty")), _f(r.get("ord_unpr")))
                    for r in rows if _i(r.get("rmn_qty")) > 0 and r.get("cncl_yn") != "Y"]
        params = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "OVRS_EXCG_CD": US_EXCHANGE, "SORT_SQN": "DS",
                  "CTX_AREA_FK200": "", "CTX_AREA_NK200": ""}
        rows = self.c.paginate("US", "nccs", params, "해외 미체결", "output",
                               ("ctx_area_fk200", "ctx_area_nk200"), ("CTX_AREA_FK200", "CTX_AREA_NK200"))
        return [OpenOrder((r.get("odno") or "").strip(), (r.get("pdno") or "").strip(), "US",
                          "SELL" if r.get("sll_buy_dvsn_cd") == "01" else "BUY",
                          _i(r.get("ft_ord_qty")), _i(r.get("ft_ccld_qty")), _f(r.get("ft_ord_unpr3")))
                for r in rows]

    def quote(self, symbol: str, market: str) -> float:
        if market == "KR":
            _, body = self.c.get("KR", "price", {"FID_COND_MRKT_DIV_CODE": "J", "FID_INPUT_ISCD": symbol},
                                 f"국내 시세({symbol})")
            return _f((body.get("output") or {}).get("stck_prpr"))
        # 시세 TR 은 거래소를 정확히 줘야 한다 — SOXL 같은 NYSE Arca 상장 ETF 는 NAS 로 물으면 빈 값(0)이 온다
        # (2026-09-22 VM 실측). 주문·잔고의 NASD 는 그대로 통한다. 나스닥 → 아멕스(Arca) → 뉴욕 순으로 묻는다.
        for excd in US_QUOTE_EXCHANGES:
            _, body = self.c.get("US", "price", {"AUTH": "", "EXCD": excd, "SYMB": symbol},
                                 f"해외 시세({symbol} {excd})")
            px = _f((body.get("output") or {}).get("last"))
            if px > 0:
                self._us_excg[symbol] = US_ORDER_EXCHANGE[excd]
                return px
        return 0.0

    # ---------------------------------------------------------------- 주문
    def _guard_orders(self, dry_run: bool) -> None:
        if dry_run:
            return
        if not self.orders_enabled:
            raise KisError("이 브로커 인스턴스는 주문이 잠겨 있다(orders_enabled=False) — 실행 게이트를 통과한 --execute 에서만 열린다")

    def place(self, intent: Intent, dry_run: bool = True) -> dict:
        bad = intent.validate()
        if bad:
            raise ValueError(bad)
        if intent.order_type == "loc" and self.mode != "live":
            raise KisError("loc(LOC) 는 실전 전용이다 — 모의투자는 지정가만 받는다")
        payload = self._order_payload(intent)
        if dry_run:
            return {"dryRun": True, "symbol": intent.symbol, "side": intent.side, "qty": intent.qty,
                    "mode": self.mode, "payload": {k: v for k, v in payload.items() if k not in ("CANO",)}}
        self._guard_orders(dry_run)
        purpose = "buy" if intent.side == "BUY" else "sell"
        body = self.c.post(intent.market, "order", payload,
                           f"{intent.side} 주문({intent.symbol} {intent.qty})", tr_purpose=purpose)
        out = body.get("output") or {}
        return {"dryRun": False, "orderNo": (out.get("ODNO") or "").strip(), "symbol": intent.symbol,
                "side": intent.side, "qty": intent.qty, "market": intent.market,
                "orderTime": (out.get("ORD_TMD") or "").strip()}

    def _order_payload(self, it: Intent) -> dict:
        base = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "PDNO": it.symbol, "ORD_QTY": str(int(it.qty))}
        if it.market == "KR":
            # 거래소 구분(KRX)은 공식 예제가 [필수] 로 표시한다(넥스트레이드 이후). 매도유형 01 = 일반매도(D2).
            kr = {**base, "EXCG_ID_DVSN_CD": "KRX", "SLL_TYPE": "01" if it.side == "SELL" else "", "CNDT_PRIC": ""}
            if it.order_type == "market":
                return {**kr, "ORD_DVSN": "01", "ORD_UNPR": "0"}
            return {**kr, "ORD_DVSN": "00", "ORD_UNPR": str(int(round(it.limit_price)))}
        dvsn = "34" if it.order_type == "loc" else "00"
        # 해외 매도유형: 매도 "00", 매수 "" (공식 예제 overseas_stock/order 그대로)
        return {**base, "OVRS_EXCG_CD": self.us_order_exchange(it.symbol), "OVRS_ORD_UNPR": f"{it.limit_price:.2f}",
                "CTAC_TLNO": "", "MGCO_APTM_ODNO": "", "SLL_TYPE": "00" if it.side == "SELL" else "",
                "ORD_SVR_DVSN_CD": "0", "ORD_DVSN": dvsn}

    def cancel(self, order: OpenOrder, dry_run: bool = True) -> dict:
        if order.market != "US":
            raise KisError("국내 주문 취소는 지원하지 않는다(당일물 — 장 마감에 소멸)")
        payload = {"CANO": self.c.cano, "ACNT_PRDT_CD": self.c.prdt, "OVRS_EXCG_CD": self.us_order_exchange(order.symbol),
                   "PDNO": order.symbol, "ORGN_ODNO": order.order_no, "RVSE_CNCL_DVSN_CD": "02",
                   "ORD_QTY": str(order.remaining), "OVRS_ORD_UNPR": "0", "MGCO_APTM_ODNO": "",
                   "ORD_SVR_DVSN_CD": "0"}
        if dry_run:
            return {"dryRun": True, "orderNo": order.order_no, "payload": payload}
        self._guard_orders(dry_run)
        self.c.post("US", "cancel", payload, f"취소({order.symbol} {order.order_no})")
        return {"dryRun": False, "orderNo": order.order_no}


def make_broker(cfg: dict, env: Dict[str, str], execute: bool, repo_root: Path = REPO_ROOT,
                http: Optional[Callable] = None) -> KisBroker:
    """설정의 mode·key_prefix 에 맞는 키로 브로커를 만든다. 주문 잠금 해제(orders_enabled)는 --execute 일 때만."""
    mode = cfg["mode"]
    keys = key_names(cfg)
    # 토큰은 앱키 단위로 공유한다 — 프로필마다 따로 받으면 같은 키의 "1분당 1회" 발급 제한에 서로 걸린다.
    sdir = state_dir(cfg, repo_root)
    main_state = sdir.parent.parent if cfg.get("profile") else sdir
    tok_dir = main_state / "tokens" / hashlib.sha256(env[keys[0]].encode()).hexdigest()[:12]
    client = KisClient(mode, env[keys[0]], env[keys[1]], env[keys[2]], tok_dir, http=http)
    return KisBroker(client, orders_enabled=execute)
