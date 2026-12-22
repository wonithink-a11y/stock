#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CAPE CSV 해석 회귀 — 빈 칸·0 은 값이 아니다(네트워크 없음)."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("m", Path(__file__).resolve().parent / "fetch_macro.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
head = "Date,SP500,Earnings,PE10\n"
rows = "".join(f"{2000 + i // 12}-{i % 12 + 1:02d}-01,1,,{20 + i}\n" for i in range(24))
out = m.parse_cape(head + "1871-01-01,4,0.4,0\n" + rows + "2002-01-01,1,,\n")
assert len(out) == 24 and out[0] == ("2000-01-01", 20.0) and out[-1] == ("2001-12-01", 43.0)
try:
    m.parse_cape(head + "2026-12-01,1,,38.3\n")
except RuntimeError:
    pass
else:
    raise AssertionError("행이 부족하면 실패해야 한다")
print("CAPE 해석 회귀 통과")
