"""네이버 일봉 요청 수를 3,000 이하로 묶는다.

2026-12-30 무렵부터 fchart.stock.naver.com 은 count 가 3,000 을 넘으면 HTTP 403 을 준다
(2027-01-02 실측: 3000 정상, 3001 거절). 그 전에는 더 크게 요청해도 최근 3,000행만 왔으므로
묶어도 받는 행은 같다. pykrx 는 '시작일부터 오늘까지의 달력 일수'를 count 로 보내
2018년 이전에서 시작하는 요청이 전부 거절됐다.
"""
NAVER_MAX_COUNT = 3000


def cap_pykrx():
    """pykrx 의 네이버 요청 함수를 감싼다. 여러 번 불러도 한 번만 감싼다."""
    from pykrx.website.naver.core import Sise
    if getattr(Sise.fetch, "_capped", False):
        return
    orig = Sise.fetch

    def fetch(self, ticker, count, timeframe="day"):
        return orig(self, ticker, min(int(count), NAVER_MAX_COUNT), timeframe)

    fetch._capped = True
    Sise.fetch = fetch
