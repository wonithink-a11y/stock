#!/usr/bin/env python
"""SEC 결제불이행(Fails-to-Deliver) 파일에서 종목 가격을 꺼낸다. PRICE = 결제일 전날 종가(무조정), 불이행이 있던 날만 있다.

  python -X utf8 research/sandbox/sec_ftd.py <저장 폴더> <202104b,202404a,...> <기호,기호,...>
접속 연락처는 .env 의 SEC_USER_AGENT(사용자가 넣음). 값은 출력하지 않는다.
"""
import io
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ENV = Path("C:/Users/User/projects/stock/.env")
URL = "https://www.sec.gov/files/data/fails-deliver-data/cnsfails{}.zip"


def agent():
    return next(l.split("=", 1)[1].strip().strip("\"'") for l in open(ENV, encoding="utf-8-sig") if l.startswith("SEC_USER_AGENT"))


def sec_get(url, dest):
    """SEC 파일을 받아 저장(있으면 그대로). 초당 10회 제한보다 훨씬 느리게."""
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        b = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": agent()}), timeout=300).read()
        assert zipfile.is_zipfile(io.BytesIO(b)), url
        dest.write_bytes(b)
        time.sleep(1)
    return dest


def rows(half, folder):
    """(결제일, CUSIP, 기호, 이름, 가격)"""
    z = zipfile.ZipFile(sec_get(URL.format(half), folder / f"{half}.zip"))
    for l in z.read(z.namelist()[0]).decode("latin-1").splitlines()[1:]:
        p = l.split("|")
        if len(p) >= 6 and p[0].isdigit():
            try:
                yield p[0], p[1], p[2], p[4], float(p[5])
            except ValueError:
                pass  # 가격 없음(".")


if __name__ == "__main__":
    folder, syms = Path(sys.argv[1]), set(sys.argv[3].split(","))
    cus = {}
    for h in sys.argv[2].split(","):
        got = [r for r in rows(h, folder) if r[2] in syms or r[1] in cus]
        for r in got:
            cus.setdefault(r[1], r[2])
            print(h, *r)
        print(h, "줄", len(got), flush=True)
