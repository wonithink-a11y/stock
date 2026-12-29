#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""달력 회귀 — KRX 지수 경로가 되살아나지 않고, 낡거나 잘린 달력을 거부한다(네트워크 없음)."""
import importlib.util
import json
import tempfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load(rel):
    spec = importlib.util.spec_from_file_location("m", REPO / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


for rel in ("scripts/build-calendar.py", "research/strategy-lab/macro_common.py",
            ".github/workflows/calendar.yml", ".github/workflows/macro-regime-ui.yml"):
    src = (REPO / rel).read_text(encoding="utf-8")
    assert "get_index_ohlcv" not in src and "secrets.KRX" not in src, rel

mc = load("research/strategy-lab/macro_common.py")
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "calendar.json"
    p.write_text(json.dumps({"tradingDays": ["2026-12-24", "2026-12-28"]}), encoding="utf-8")
    assert mc.load_kr_calendar(p, date(2027, 1, 11))[-1] == "2026-12-28"
    try:
        mc.load_kr_calendar(p, date(2027, 1, 12))
    except RuntimeError:
        pass
    else:
        raise AssertionError("15일째 멈춘 달력을 받아들였다")

bc = load("scripts/build-calendar.py")
seed = json.loads((REPO / "config/backfill/calendar-kr-seed.json").read_text(encoding="utf-8"))["tradingDays"]
for to, ok in (("20261120", True), ("20261228", False)):   # 기준 파일은 2026-11-13 까지
    bc.TO, bc.fails = to, []
    bc.validate(seed, *bc.build(seed))
    assert (not bc.fails) == ok, (to, bc.fails)
print("OK test-kr-calendar")
