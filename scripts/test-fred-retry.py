#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fred() 재시도 회귀 — 일시적 403 은 넘기고, 계속 실패하면 예외를 올린다(네트워크 없음)."""
import importlib.util
import urllib.error
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CSV = "observation_date,VIXCLS\n2026-12-17,20.38\n2026-12-18,.\n"

for path in ("scripts/fetch_macro.py", "research/strategy-lab/macro_common.py"):
    spec = importlib.util.spec_from_file_location("m", REPO / path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls, waits = [], []
    m.time = type("T", (), {"sleep": staticmethod(waits.append)})

    def flaky(url, fails):
        calls.append(url)
        if len(calls) <= fails:
            raise OSError("HTTP Error 403: Forbidden")
        return CSV

    m.http_get = lambda url: flaky(url, 2)
    assert m.fred("VIXCLS") == [("2026-12-17", 20.38)] and len(calls) == 3 and waits == [5, 15], path
    calls.clear()
    m.http_get = lambda url: flaky(url, 99)
    try:
        m.fred("VIXCLS")
    except OSError:
        assert len(calls) == 4, path
    else:
        raise AssertionError(f"{path}: 계속 실패하면 예외여야 한다")
    calls.clear()

    def gone(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    m.http_get = gone
    try:
        m.fred("WILL5000IND")
    except urllib.error.HTTPError:
        assert len(calls) == 1, f"{path}: 404 는 재시도하지 않는다"
    else:
        raise AssertionError(path)
print("fred 재시도 회귀 통과")
