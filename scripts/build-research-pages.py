"""research/company-reports 의 리포트를 웹페이지로 — docs/research/ (GitHub Pages 가 그대로 배포한다).

  python scripts/build-research-pages.py
  python scripts/build-research-pages.py --selftest

- 목록: docs/research/index.html · 각 리포트: docs/research/r/<파일 이름>.html
- 리포트 옆 구조화 자료(research/company-reports/data/<이름>.json, picks/<날짜>/*.json)가 있으면 먼저 그림으로 보여준다:
  지표 타일 · 52주 범위 · 주가 선 · 실적 막대 · 수급 막대 · 섹터 산점도 · 온체인 위치 · 전략 비교 · 강점/약점 카드.
  모델이 쓴 전문은 '전체 리포트' 칸, 원자료는 '부록' 칸에 접어 둔다(표 대안).
- 차트는 SVG 를 직접 그린다(의존성 없음). 색은 docs/design/tokens.css 토큰만: 방향 --up(빨강)/--down(파랑)+▲▼ 글리프,
  주 계열 --accent, 참조선 --text-3. 계열 하나인 차트엔 범례 없음. 마우스를 올리면 값(<title>, 선 차트는 십자선).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "research" / "company-reports"
DATA = SRC / "data"
OUT = ROOT / "docs" / "research"
E = html.escape


# ───────────────────────── 마크다운(리포트 전문·부록) ─────────────────────────

def inline(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" rel="noopener">\1</a>', s)
    return re.sub(r"(?<![\"'>=])(https?://[^\s)<]+)", r'<a href="\1" rel="noopener">\1</a>', s)


def md(text):
    out, para, table, lists = [], [], [], 0

    def flush():
        nonlocal para, table, lists
        if para:
            out.append("<p>" + "<br>".join(inline(p) for p in para) + "</p>")
            para = []
        if table:
            rows = [r for r in table if not re.fullmatch(r"\|?[\s:|-]+\|?", r)]
            cells = lambda r: [c.strip() for c in r.strip().strip("|").split("|")]
            head, body = rows[0], rows[1:]
            out.append('<div class="tw"><table><thead><tr>' + "".join(f"<th>{inline(c)}</th>" for c in cells(head))
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells(r)) + "</tr>"
                                                         for r in body) + "</tbody></table></div>")
            table = []
        if lists:
            out.append("</ul>")
            lists = 0

    for line in text.splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            if not table:
                flush()
            table.append(s)
            continue
        if table:
            flush()
        m = re.match(r"(#{1,6})\s+(.*)", s)
        li = re.match(r"(\s*)(?:[-*+]|\d+\.)\s+(.*)", s)
        if not s.strip():
            flush()
        elif m:
            flush()
            n = min(len(m.group(1)) + 1, 6)
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
        elif re.fullmatch(r"-{3,}|\*{3,}", s.strip()):
            flush()
            out.append("<hr>")
        elif li:
            if para:
                flush()
            if not lists:
                out.append("<ul>")
                lists = 1
            depth = len(li.group(1).replace("\t", "  ")) // 2
            out.append(f'<li style="margin-left:{depth * 16}px">{inline(li.group(2))}</li>')
        else:
            if lists:
                flush()
            para.append(s.strip())
    flush()
    return "\n".join(out)


# ───────────────────────── 숫자 ─────────────────────────

def num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?[\d,]+\.?\d*", str(v).replace("+", ""))
    try:
        return float(m.group().replace(",", "")) if m else None
    except ValueError:
        return None


def f0(v, d=0):
    return "-" if v is None else f"{v:,.{d}f}"


def signed(v, d=1, unit="%"):
    if v is None:
        return "-"
    g = "▲" if v > 0 else "▼" if v < 0 else "―"
    return f"{g} {abs(v):,.{d}f}{unit}"


def dcls(v):
    return "" if not v else ("up" if v > 0 else "down")


def nice_ticks(lo, hi, n=4):
    if hi == lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10, 20) if m * mag >= raw)
    t, out = (lo // step) * step, []
    while t <= hi + step * 0.001:
        if t >= lo - step * 0.001:
            out.append(round(t, 10))
        t += step
    return out


def short(v):
    a = abs(v)
    if a >= 1e12:
        return f"{v / 1e12:,.1f}조"
    if a >= 1e8:
        return f"{v / 1e8:,.1f}억"
    if a >= 1e4:
        return f"{v / 1e4:,.0f}만"
    return f"{v:,.0f}" if a >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")


# ───────────────────────── SVG 차트 ─────────────────────────

W = 640


def line_chart(pts, ref=None, ref_name="", h=200, fmt=short, zero=False):
    """pts: [(라벨, 값)] 주 계열(accent 2px). ref: 같은 길이 참조 계열(회색 점선, 끝에 이름). 십자선 툴팁."""
    vals = [v for _, v in pts if v is not None] + [v for v in (ref or []) if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if zero:
        lo, hi = min(lo, 0), max(hi, 0)
    pad = (hi - lo) * 0.06 or 1
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 8, 64, 10, 24
    X = lambda i: L + (W - L - R) * i / (len(pts) - 1)
    Y = lambda v: T + (h - T - B) * (1 - (v - lo) / (hi - lo))
    path = lambda seq: " ".join(f"{'M' if j == 0 or seq[j - 1] is None else 'L'}{X(j):.1f},{Y(v):.1f}"
                                for j, v in enumerate(seq) if v is not None)
    g = "".join(f'<line x1="{L}" x2="{W - R}" y1="{Y(t):.1f}" y2="{Y(t):.1f}" class="grid"/>'
                f'<text x="{W - R + 6}" y="{Y(t) + 4:.1f}" class="ax">{E(fmt(t))}</text>' for t in nice_ticks(lo, hi))
    if zero and lo < 0 < hi:
        g += f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" class="base"/>'
    xl = "".join(f'<text x="{X(i):.1f}" y="{h - 6}" class="ax" text-anchor="{a}">{E(str(pts[i][0]))}</text>'
                 for i, a in ((0, "start"), (len(pts) - 1, "end")))
    s = f'<path d="{path([v for _, v in pts])}" class="ln"/>'
    if ref:
        s = f'<path d="{path(ref)}" class="ref"/>' + s
        last = next((j for j in range(len(ref) - 1, -1, -1) if ref[j] is not None), None)
        if last is not None and ref_name:
            g += f'<text x="{X(last) - 4:.1f}" y="{Y(ref[last]) - 6:.1f}" class="ax" text-anchor="end">{E(ref_name)}</text>'
    li = len(pts) - 1
    s += f'<circle cx="{X(li):.1f}" cy="{Y(pts[li][1]):.1f}" r="4" class="dot"/>'
    data = json.dumps([[str(p[0]), p[1], (ref[i] if ref else None)] for i, p in enumerate(pts)], ensure_ascii=False)
    meta = json.dumps({"L": L, "R": W - R, "T": T, "B": h - B, "n": len(pts), "ref": ref_name})
    return (f'<div class="chart lc" data-d=\'{E(data)}\' data-m=\'{E(meta)}\'><svg viewBox="0 0 {W} {h}" role="img">{g}{xl}{s}'
            f'<line class="xh" y1="{T}" y2="{h - B}" x1="-10" x2="-10"/></svg><div class="tip"></div></div>')


def bar_chart(items, h=170, fmt=short, unit=""):
    """items: [(라벨, 값, 흐리게?)] 세로 막대. 음수는 0선 아래·--down, 양수 --up. 추정치는 흐리게(글자로도 '추정')."""
    vals = [v for _, v, _ in items if v is not None]
    if not vals:
        return ""
    lo, hi = min(0, *vals), max(0, *vals)
    L, R, T, B = 8, 8, 22, 28
    Y = lambda v: T + (h - T - B) * (1 - (v - lo) / ((hi - lo) or 1))
    n, slot = len(items), (W - L - R) / len(items)
    bw = min(56, slot * 0.6)
    out = f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" class="base"/>'
    for i, (lab, v, dim) in enumerate(items):
        cx = L + slot * (i + 0.5)
        out += f'<text x="{cx:.1f}" y="{h - 8}" class="ax" text-anchor="middle">{E(lab)}</text>'
        if v is None:
            out += f'<text x="{cx:.1f}" y="{Y(0) - 6:.1f}" class="ax" text-anchor="middle">자료 없음</text>'
            continue
        y0, y1 = sorted((Y(0), Y(v)))
        cls = ("up" if v > 0 else "down") + (" dim" if dim else "")
        out += (f'<rect x="{cx - bw / 2:.1f}" y="{y0:.1f}" width="{bw:.1f}" height="{max(y1 - y0, 1):.1f}" rx="3" class="b {cls}">'
                f'<title>{E(lab)}: {E(fmt(v))}{unit}</title></rect>'
                f'<text x="{cx:.1f}" y="{(y0 - 6) if v >= 0 else (Y(0) - 6):.1f}" class="vl" text-anchor="middle">{E(fmt(v))}{unit}</text>')
    return f'<div class="chart"><svg viewBox="0 0 {W} {h}" role="img">{out}</svg></div>'


def hbars(items, fmt=lambda v: f"{v:+,.1f}%", lw=150):
    """items: [(라벨, 값)] 가로 막대(0 기준 양방향). 값 글자는 ▲▼ 와 함께 오른쪽."""
    items = [(a, v) for a, v in items if v is not None]
    if not items:
        return ""
    m = max(abs(v) for _, v in items) or 1
    rh, h = 26, 26 * len(items) + 8
    neg = any(v < 0 for _, v in items)
    L, R = lw, 86
    zx = L + ((W - L - R) / 2 if neg else 0)
    span = (W - L - R) / 2 if neg else (W - L - R)
    out = f'<line x1="{zx:.1f}" x2="{zx:.1f}" y1="0" y2="{h}" class="base"/>'
    for i, (lab, v) in enumerate(items):
        y = 4 + i * rh
        w = span * abs(v) / m
        x = zx if v >= 0 else zx - w
        out += (f'<text x="{L - 8}" y="{y + 16}" class="lb" text-anchor="end">{E(lab)}</text>'
                f'<rect x="{x:.1f}" y="{y + 4}" width="{max(w, 1):.1f}" height="16" rx="3" class="b {dcls(v)}"><title>{E(lab)}: {E(fmt(v))}</title></rect>'
                f'<text x="{W - 4}" y="{y + 16}" class="vl" text-anchor="end">{"▲" if v > 0 else "▼" if v < 0 else "―"} {E(fmt(v))}</text>')
    return f'<div class="chart"><svg viewBox="0 0 {W} {h}" role="img">{out}</svg></div>'


def range_bar(lo, hi, cur, lo_lab="", hi_lab="", fmt=short):
    """역대·52주 범위 안에서 현재 위치. 막대는 중립, 현재 점은 accent + 백분위 글자."""
    if None in (lo, hi, cur) or hi <= lo:
        return ""
    pos = max(0, min(1, (cur - lo) / (hi - lo)))
    L, R = 8, 8
    x = L + (W - L - R) * pos
    return (f'<div class="chart"><svg viewBox="0 0 {W} 58" role="img"><rect x="{L}" y="22" width="{W - L - R}" height="8" rx="4" class="track"/>'
            f'<circle cx="{x:.1f}" cy="26" r="8" class="dot"><title>현재 {E(fmt(cur))} · 범위의 {pos * 100:.0f}% 위치</title></circle>'
            f'<text x="{x:.1f}" y="12" class="vl" text-anchor="{"start" if pos < 0.15 else "end" if pos > 0.85 else "middle"}">현재 {E(fmt(cur))} · {pos * 100:.0f}% 위치</text>'
            f'<text x="{L}" y="50" class="ax">{E(lo_lab or fmt(lo))}</text><text x="{W - R}" y="50" class="ax" text-anchor="end">{E(hi_lab or fmt(hi))}</text></svg></div>')


def scatter(pts, xl, yl, h=300):
    """pts: [(x, y, 크기값, 라벨, 이름표시?)] 크기 = 면적 ∝ 크기값. 축 범위는 5~95 백분위로 잘라 극단값은 가장자리에."""
    pts = [p for p in pts if p[0] is not None and p[1] is not None]
    if len(pts) < 3:
        return ""
    q = lambda xs, a: sorted(xs)[int(a * (len(xs) - 1))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1 = min(q(xs, .05), 0), max(q(xs, .95), 0) or 1
    y0, y1 = min(q(ys, .05), 0), max(q(ys, .95), 0) or 1
    L, R, T, B = 44, 12, 12, 34
    X = lambda v: L + (W - L - R) * (min(max(v, x0), x1) - x0) / ((x1 - x0) or 1)
    Y = lambda v: T + (h - T - B) * (1 - (min(max(v, y0), y1) - y0) / ((y1 - y0) or 1))
    smax = max((p[2] or 0) for p in pts) or 1
    g = (f'<line x1="{X(0):.1f}" x2="{X(0):.1f}" y1="{T}" y2="{h - B}" class="base"/>'
         f'<line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" class="base"/>')
    for t in nice_ticks(x0, x1):
        g += f'<text x="{X(t):.1f}" y="{h - B + 14}" class="ax" text-anchor="middle">{t:g}</text>'
    for t in nice_ticks(y0, y1):
        g += f'<text x="{L - 6}" y="{Y(t) + 4:.1f}" class="ax" text-anchor="end">{t:g}</text>'
    g += (f'<text x="{W - R}" y="{h - 4}" class="ax" text-anchor="end">{E(xl)} →</text>'
          f'<text x="{L + 4}" y="{T + 10}" class="ax">↑ {E(yl)}</text>')
    dots, labels = "", ""
    for x, y, s, lab, show in sorted(pts, key=lambda p: -(p[2] or 0)):
        r = 4 + 14 * ((s or 0) / smax) ** 0.5
        dots += f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="{r:.1f}" class="bub"><title>{E(lab)} · {E(xl)} {x:,.1f} · {E(yl)} {y:,.1f}</title></circle>'
        if show:
            labels += f'<text x="{X(x) + r + 3:.1f}" y="{Y(y) + 4:.1f}" class="lb">{E(lab)}</text>'
    return f'<div class="chart"><svg viewBox="0 0 {W} {h}" role="img">{g}{dots}{labels}</svg></div>'


# ───────────────────────── 화면 조각 ─────────────────────────

def tiles(items):
    """[(라벨, 값 글자, 보조 글자, 방향 값|None)]"""
    return '<div class="tiles">' + "".join(
        f'<div class="tile"><div class="tl">{E(a)}</div><div class="tv">{E(b)}</div>'
        f'<div class="ts {dcls(d)}">{E(c)}</div></div>' for a, b, c, d in items) + "</div>"


STANCE = {"긍정": "good", "중립": "", "신중": "warn", "부정": "crit"}


def hero(title, sub, price=None, chg=None, stance=None, summary=None):
    pill = f'<span class="pill {STANCE.get(stance, "")}">종합 판단 · {E(stance)}</span>' if stance else ""
    pr = (f'<div class="price"><span class="big">{E(price)}</span> <span class="{dcls(chg[0])}">{E(chg[1])}</span></div>'
          if price else "")
    return (f'<header class="hero"><div class="meta"><a href="../index.html">← 목록</a> · {E(sub)}</div><h1>{E(title)}</h1>{pr}{pill}'
            + (f'<p class="sum">{E(summary)}</p>' if summary else "") + "</header>")


def panel(title, body, meta=""):
    if not body:
        return ""
    return f'<section class="panel"><h2>{E(title)}<span class="pm">{E(meta)}</span></h2><div class="pb">{body}</div></section>'


def sw(strengths, weaknesses, a="강점", b="약점·위험"):
    if not (strengths or weaknesses):
        return ""
    col = lambda items, cls, icon, name: (f'<div class="sw {cls}"><h3>{icon} {name}</h3><ul>'
                                          + "".join(f"<li>{inline(x)}</li>" for x in items or []) + "</ul></div>")
    return f'<div class="swg">{col(strengths, "good", "✓", a)}{col(weaknesses, "crit", "⚠", b)}</div>'


def T(tid, label):
    """탭 경계 표식 — tabify 가 잘라 탭으로 만든다."""
    return f"\x00{tid}\x01{label}\x00"


def tabify(body):
    """hero 는 탭 위에 두고, 표식마다 탭 하나. JS 가 없으면 전부 펼쳐 보인다."""
    parts = body.split("\x00")
    head, rest = parts[0], parts[1:]
    tabs, panes = "", ""
    for i in range(0, len(rest) - 1, 2):
        tid, label = rest[i].split("\x01")
        tabs += f'<button role="tab" id="t-{tid}" aria-controls="p-{tid}" aria-selected="{"true" if i == 0 else "false"}">{E(label)}</button>'
        panes += f'<section role="tabpanel" id="p-{tid}" aria-labelledby="t-{tid}" class="tp">{rest[i + 1]}</section>'
    return f'{head}<div class="tabs" role="tablist">{tabs}</div>{panes}'


def fin_table_html(f, title):
    if not f or not f.get("rows"):
        return ""
    return (f'<details><summary>{E(title)} (표)</summary><div class="tw"><table><thead><tr><th>항목</th>'
            + "".join(f'<th class="n">{E(h)}</th>' for h in f["heads"]) + "</tr></thead><tbody>"
            + "".join(f'<tr><td>{E(k)}</td>' + "".join(f'<td class="n">{E(str(v))}</td>' for v in vs) + "</tr>" for k, vs in f["rows"].items())
            + "</tbody></table></div></details>")


def full_report(text, tab=False):
    main, sep, appx = text.partition("\n## 부록:")
    out = md(main) if tab else f'<details><summary>전체 리포트 읽기 (모델이 쓴 글)</summary>{md(main)}</details>'
    if sep:
        head, _, tail = appx.partition("\n")
        out += f'<details><summary>부록:{inline(head)}</summary>{md(tail)}</details>'
    return out


# ───────────────────────── 리포트 종류별 화면 ─────────────────────────

def view_company(d, text):
    inf = d.get("infos", {})
    price, chg, pct = num(d.get("price")), num(d.get("change")), num(d.get("pct"))
    bars = d.get("bars") or []
    closes = [b[1] for b in bars]
    ma60 = [sum(closes[i - 59:i + 1]) / 60 if i >= 59 else None for i in range(len(closes))]
    ind = d.get("ind", {})
    an, qu = d.get("annual", {}), d.get("quarter", {})
    yr = lambda h: h.replace("(추정)", "").rstrip(".")
    fin_bars = lambda f, key: [(yr(h), num(v), "(추정)" in h) for h, v in zip(f.get("heads", []), f.get("rows", {}).get(key, []))]
    tr = d.get("trend") or []
    flows = [(n, sum(num(t[i]) or 0 for t in tr)) for n, i in (("외국인", 1), ("기관", 2), ("개인", 3))]
    status = {"OPEN": "장중", "CLOSE": "장마감"}.get(d.get("status"), d.get("status", ""))
    body = hero(f'{d["name"]} ({d["code"]})', f'{d.get("market", "")} · {kind_name(d.get("prompt"))} · {d.get("asOf")} 기준 · {status}',
                f"{f0(price)}원", (chg, f"{signed(chg, 0, '원')} ({signed(pct, 2)})"), d.get("stance"), d.get("summary"))
    body += T("sum", "요약") + tiles([("시가총액", inf.get("시총", "-"), "", None), ("PER", inf.get("PER", "-"), inf.get("추정PER", "") and f"추정 {inf.get('추정PER')}", None),
                   ("PBR", inf.get("PBR", "-"), "", None), ("외국인 소진율", inf.get("외인소진율", "-"), "", None),
                   ("RSI(14일)", f0(ind.get("RSI14"), 1), "70↑ 과열 · 30↓ 침체", None),
                   ("거래량 / 20일 평균", f'{f0(ind.get("직전 거래일 거래량 / 20일 평균"), 2)}배', "직전 거래일", None),
                   ("60거래일 수익", signed(ind.get("60거래일 수익률%"), 1), "", ind.get("60거래일 수익률%")),
                   ("120거래일 수익", signed(ind.get("120거래일 수익률%"), 1), "", ind.get("120거래일 수익률%"))])
    body += sw(d.get("strengths"), d.get("weaknesses"))
    body += panel("52주 범위", range_bar(num(inf.get("52주 최저")), num(inf.get("52주 최고")), price,
                                       f'최저 {inf.get("52주 최저", "")}', f'최고 {inf.get("52주 최고", "")}'), "수정주가 기준")
    body += T("px", "주가·수급") + panel("주가 1년", line_chart([(f"{b[0][2:4]}.{b[0][4:6]}", b[1]) for b in bars[-250:]], ma60[-250:], "60일 평균",
                                       fmt=lambda v: f"{v:,.0f}"), "일봉 종가 · 회색 점선 = 60일 평균")
    body += panel("투자자별 순매수 (최근 10거래일 합계, 주)", hbars(flows, fmt=lambda v: f"{v:+,.0f}주", lw=70),
                  f'{tr[-1][0] if tr else ""}~{tr[0][0] if tr else ""}')
    body += T("fin", "실적") + panel("연간 실적 (억원)", '<div class="duo">' + bar_chart(fin_bars(an, "매출액"), fmt=lambda v: f"{v:,.0f}") .replace('<div class="chart">', '<div class="chart"><div class="ct">매출액</div>', 1)
                  + bar_chart(fin_bars(an, "영업이익"), fmt=lambda v: f"{v:,.0f}").replace('<div class="chart">', '<div class="chart"><div class="ct">영업이익</div>', 1) + "</div>",
                  "흐린 막대 = 증권사 추정치")
    body += panel("분기 매출 (억원)", bar_chart(fin_bars(qu, "매출액"), fmt=lambda v: f"{v:,.0f}"), "흐린 막대 = 추정치")
    body += panel("분기 영업이익률 (%)", bar_chart(fin_bars(qu, "영업이익률"), fmt=lambda v: f"{v:,.1f}", unit="%"), "흑자 ▲빨강 · 적자 ▼파랑")
    body += fin_table_html(an, "연간 재무 전체") + fin_table_html(qu, "분기 재무 전체")
    news = d.get("news") or []
    if news:
        body += T("news", f"뉴스 {len(news)}") + panel("최근 뉴스", '<div class="news">' + "".join(
            f'<a class="row" href="{E(u)}" rel="noopener"><span>{E(t)}</span><span class="tag">{E(o)} · {n[4:6]}.{n[6:8]}</span></a>'
            for n, o, t, u in news) + "</div>", f"{len(news)}건")
        disc = d.get("disc") or []
        if disc:
            body += panel("최근 공시", "".join(f'<div class="row"><span>{E(t)}</span><span class="tag">{E(x[5:])}</span></div>' for x, t in disc), f"{len(disc)}건")
    return tabify(body + T("full", "전체 리포트") + full_report(text, tab=True) + unsourced_note(d))


def view_sector(d, text):
    ms = d.get("members", [])
    med = lambda xs: sorted(xs)[len(xs) // 2] if xs else None
    g = [m["growth"] for m in ms if m.get("growth") is not None]
    o = [m["opm"] for m in ms if m.get("opm") is not None]
    pe = [m["per"] for m in ms if m.get("per") and m["per"] > 0]
    r60 = [m["ret60"] for m in ms if m.get("ret60") is not None]
    prof = sum(1 for x in o if x > 0)
    chg = num(d.get("sectorChg"))
    body = hero(f'섹터: {d["name"]}', f'{len(ms)}종목 · {d.get("asOf")} 기준', None, None, d.get("stance"), d.get("summary"))
    body += T("sum", "요약") + tiles([("오늘 섹터 등락", signed(chg, 2), "", chg), ("흑자 기업", f"{prof}/{len(o)}", f"{prof / len(o) * 100:.0f}%" if o else "", None),
                   ("매출 성장 중앙값", signed(med(g), 1), "최근 연도", med(g)), ("영업이익률 중앙값", f0(med(o), 1) + "%", "", None),
                   ("PER 중앙값", f0(med(pe), 1), "흑자 기업만", None), ("60일 수익 중앙값", signed(med(r60), 1), "", med(r60))])
    body += sw(d.get("strengths"), d.get("weaknesses"), "섹터 강점", "섹터 약점·위험")
    top = {m["code"] for m in ms[:8]}
    body += T("map", "종목 지도") + panel("성장 vs 수익성 — 원 크기 = 시가총액",
                  scatter([(m.get("growth"), m.get("opm"), m.get("cap"), m["name"], m["code"] in top) for m in ms], "매출 성장 %", "영업이익률 %"),
                  "오른쪽 위 = 크면서 돈도 버는 회사 · 이름은 시총 상위 8개")
    body += panel("60일 수익률 (시총 상위 15)", hbars([(m["name"], m.get("ret60")) for m in ms[:15]], lw=130))
    rows = "".join(f'<tr><td>{E(m["name"])}</td><td class="n">{f0(m.get("cap"))}</td><td class="n {dcls(m.get("growth"))}">{signed(m.get("growth"), 1)}</td>'
                   f'<td class="n">{f0(m.get("opm"), 1)}</td><td class="n">{f0(m.get("per"), 1)}</td><td class="n {dcls(m.get("ret60"))}">{signed(m.get("ret60"), 1)}</td></tr>'
                   for m in ms)
    body += T("list", f"소속 종목 {len(ms)}") + panel("소속 종목", '<div class="tw"><table><thead><tr><th>종목</th><th class="n">시총(억)</th><th class="n">매출 성장</th>'
                  f'<th class="n">영업이익률%</th><th class="n">PER</th><th class="n">60일</th></tr></thead><tbody>{rows}</tbody></table></div>', "시총 순")
    return tabify(body + T("full", "전체 리포트") + full_report(text, tab=True) + unsourced_note(d))


def view_btc(d, text):
    oc, dv = d.get("onchain", {}), d.get("deriv", {})
    p30 = oc.get("30일%")
    body = hero("비트코인 (BTC)", f'{d.get("asOf")} 기준 · CoinMetrics·바이낸스', f'${f0(oc.get("가격 USD"))}',
                (p30, f"30일 {signed(p30, 1)}"), d.get("stance"), d.get("summary"))
    flow = oc.get("거래소 순유입 30일 USD(+ 유입 우세, CoinMetrics 추정치·최근 값은 잠정)")
    body += T("sum", "요약") + tiles([("역대 고점 대비", signed(oc.get("역대 고점 대비%"), 1), f'고점 ${f0(oc.get("역대 고점 USD"))}', oc.get("역대 고점 대비%")),
                   ("가격 / 200일선", f0(oc.get("가격/200일선"), 2), "1 아래 = 장기 평균 아래", None),
                   ("MVRV", f0(oc.get("MVRV"), 2), "1 아래 = 평균 매입가보다 쌈", None),
                   ("Puell Multiple", f0(oc.get("Puell Multiple(일 발행액/365일 평균)"), 2), "채굴 수익 / 1년 평균", None),
                   ("펀딩비 30일 평균", f'{oc and dv.get("펀딩비 30일 평균 %(8시간)")}%', "8시간 기준 · +면 롱 우세", None),
                   ("미결제약정 30일", signed(dv.get("미결제약정 30일 변화%"), 1), "바이낸스", dv.get("미결제약정 30일 변화%")),
                   ("거래소 순유입 30일", ("-" if flow is None else short(flow) + "$"), "− = 거래소에서 빠져나감(잠정)", None),
                   ("활성 주소 vs 1년 전", signed(oc.get("활성 주소 30일 평균 vs 1년 전 30일%"), 1), "30일 평균", None)])
    body += sw(d.get("strengths"), d.get("weaknesses"), "강세 요인", "약세 요인·위험")
    zr, pr = d.get("mvrvZRange"), d.get("puellRange")
    body += T("chain", "온체인")
    if zr:
        body += panel("MVRV Z-Score — 2015년 이후 범위 안 위치", range_bar(zr[0], zr[1], zr[2], f"최저 {zr[0]}", f"최고 {zr[1]}",
                                                                      fmt=lambda v: f"{v:.2f}"), "왼쪽 = 역사적 저평가 구간")
    if pr:
        body += panel("Puell Multiple — 역대 범위 안 위치", range_bar(pr[0], pr[1], pr[2], f"최저 {pr[0]}", f"최고 {pr[1]}",
                                                                 fmt=lambda v: f"{v:.2f}"), "왼쪽 = 채굴자 수익 바닥권")
    pz = d.get("price") or []
    body += panel("가격 2년 (USD)", line_chart([(x[0][2:7], x[1]) for x in pz], [x[2] for x in pz], "200일선",
                                             fmt=lambda v: f"{v / 1000:,.0f}k"), "회색 점선 = 200일 이동평균")
    mz = d.get("mvrvZ") or []
    body += panel("MVRV Z-Score 5년 (주간)", line_chart([(x[0][2:7], x[1]) for x in mz], fmt=lambda v: f"{v:.1f}", zero=True),
                  "높을수록 과열, 0 아래는 역사적 저평가")
    st = d.get("strat") or []
    duo = ""
    for y in (1, 3, 5):
        rows = [s for s in st if s["years"] == y]
        duo += (f'<div><div class="ct">{y}년 — 수익률</div>' + hbars([(s["name"], s["ret"]) for s in rows], lw=120)
                + f'<div class="ct">{y}년 — 최대 낙폭(MDD)</div>' + hbars([(s["name"], s["mdd"]) for s in rows], lw=120) + "</div>")
    tbl = "".join(f'<tr><td>{s["years"]}년</td><td>{E(s["name"])}</td><td class="n {dcls(s["ret"])}">{signed(s["ret"], 1)}</td>'
                  f'<td class="n">{s["mdd"]:.1f}%</td><td class="n">{f0(s["sharpe"], 2) if s["sharpe"] is not None else "-"}</td>'
                  f'<td class="n">{f0(s["sortino"], 2) if s["sortino"] is not None else "-"}</td></tr>' for s in st)
    body += T("bt", "전략 비교") + panel("전략 비교 (코드 계산 · 수수료·세금 제외)", f'<div class="trio">{duo}</div><div class="tw"><table><thead><tr><th>기간</th><th>전략</th>'
                  f'<th class="n">수익</th><th class="n">MDD</th><th class="n">Sharpe</th><th class="n">Sortino</th></tr></thead><tbody>{tbl}</tbody></table></div>',
                  "적립식(DCA·VA)은 투입금 대비 수익")
    return tabify(body + T("full", "전체 리포트") + full_report(text, tab=True) + unsourced_note(d))


def unsourced_note(d):
    u = d.get("unsourced") or []
    return (f'<p class="note">자료에 없는 숫자 {len(u)}개(모델이 계산·추정했거나 틀린 값 — 검증 안 됨): {E(", ".join(u)) or "없음"}</p>')


CATS = {"unicorn": "유니콘(고성장)", "tenbagger": "텐배거(소형 고성장)", "value": "가치투자", "young": "신생기업(40 규칙)"}


def mini_fin(f, key, unit=""):
    """연간·분기 표의 한 항목 → 작은 막대. 추정치는 흐리게."""
    if not f or not any(v is not None for v in f.get(key, [])):
        return ""
    items = [(h.replace("(추정)", "E")[2:], v, "(추정)" in h) for h, v in zip(f["heads"], f[key])]
    items = [i for i in items if not (i[2] and i[1] is None)]          # 추정치가 없는 증권사 미커버 종목 — 빈 칸 대신 뺀다
    return bar_chart(items, h=150, fmt=lambda v: f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}", unit=unit)


def first_pick(day):
    """ledger.jsonl → {종목: (처음 고른 날, 그날 가격, 그날 코스닥)} — 이 날짜까지만."""
    led = SRC / "picks" / "ledger.jsonl"
    out = {}
    for line in (led.read_text(encoding="utf-8").splitlines() if led.exists() else []):
        r = json.loads(line)
        if r["date"] <= day and r["code"] not in out:
            out[r["code"]] = (r["date"], r.get("price"), r.get("kosdaq"))
    return out


def pick_card(c, k, sel, names, met, det, first, price_now, kosdaq_now, nth=0, warn=None):
    x, dd = met.get(c, {}), det.get(c, {})
    whos = [w for w in ("claude", "gemini") if any(p["code"] == c for p in sel[w][k])]
    badges = "".join(f'<span class="badge {w}">{"Claude" if w == "claude" else "Gemini"}</span>' for w in whos)
    if len(whos) == 2:
        badges = '<span class="pill good">공동 추천</span>' + badges
    if nth:
        badges += f'<span class="pill">{"첫 선정" if nth == 1 else f"{nth}번째 선정"}</span>'
    if warn is not None:
        badges = f'<span class="pill crit">매출 감소 경고 {signed(warn, 0)}</span>' + badges
    chips = "".join(f'<span class="chip {dcls(v) if sign else ""}">{E(lab)} {E(txt)}</span>' for lab, txt, v, sign in (
        ("매출 성장", signed(x.get("growth"), 0), x.get("growth"), True), ("영업이익률", f0(x.get("opm"), 1) + "%", None, False),
        ("ROE", f0(x.get("roe"), 1), None, False), ("PER", f0(x.get("per"), 1), None, False), ("PBR", f0(x.get("pbr"), 2), None, False))
        if txt not in ("-", "-%"))
    # 주가 변동
    rets = dd.get("ret", {})
    f0d = first.get(c)
    since = ""
    if f0d and f0d[1] and price_now:
        r = (price_now / f0d[1] - 1) * 100
        ex = r - ((kosdaq_now / f0d[2] - 1) * 100) if f0d[2] and kosdaq_now else None
        since = (f'<div class="since">처음 고른 날 {f0d[0][5:]} 이후 <b class="{dcls(r)}">{signed(r, 1)}</b>'
                 + (f' · 코스닥 대비 <b class="{dcls(ex)}">{signed(ex, 1, "%p")}</b>' if ex is not None else "") + "</div>")
    price = ""
    if dd.get("spark"):
        price = ('<div class="sub">주가 1년</div>' + '<div class="rets">' + "".join(
            f'<span class="ret"><span class="rl">{E(n)}</span><b class="{dcls(v)}">{signed(v, 1)}</b></span>' for n, v in rets.items()) + "</div>"
                 + line_chart([(f"{d[2:4]}.{d[4:6]}", v) for d, v in dd["spark"]], h=130, fmt=lambda v: f"{v:,.0f}")
                 + range_bar(dd.get("lo"), dd.get("hi"), dd.get("last"), f'52주 최저 {f0(dd.get("lo"))}', f'최고 {f0(dd.get("hi"))}', fmt=lambda v: f"{v:,.0f}"))
    fin = ""
    an, qu = dd.get("annual"), dd.get("quarter")
    if an or qu:
        fin = ('<div class="sub">실적 추이 (억원 · 흐린 막대 = 추정치)</div><div class="duo">'
               + f'<div><div class="ct">연간 매출</div>{mini_fin(an, "매출액")}</div><div><div class="ct">연간 영업이익</div>{mini_fin(an, "영업이익")}</div>'
               + f'<div><div class="ct">분기 매출</div>{mini_fin(qu, "매출액")}</div><div><div class="ct">분기 영업이익</div>{mini_fin(qu, "영업이익")}</div></div>')
    why = ""
    for w in whos:
        p = next(p for p in sel[w][k] if p["code"] == c)
        nm = "Claude" if w == "claude" else "Gemini"
        why += (f'<details class="why"><summary><span class="badge {w}">{nm}</span> {inline(p.get("thesis", ""))}</summary>'
                + sw(p.get("bull"), p.get("bear"), "상승 근거", "숏 논거") + f'<p class="kill">틀렸다고 볼 신호 · {inline(p.get("kill", ""))}</p></details>')
    return (f'<article class="card"><header><b>{E(names.get(c, c))}</b><span class="meta">{c}</span><span class="bdg">{badges}</span></header>'
            f'<div class="chips">{chips}</div>{since}{price}{fin}{why}</article>')


def view_picks(day, text):
    J = lambda n: json.loads((day / n).read_text(encoding="utf-8")) if (day / n).exists() else {}
    pool, raw, det = J("pool.json"), {w: J(f"{w}.json") for w in ("claude", "gemini")}, J("detail.json")
    names, met, pools = pool.get("names", {}), pool.get("metrics", {}), pool.get("pools", {})
    sel = {w: {k: [p for p in raw[w].get(k, []) if isinstance(p, dict) and p.get("code") in pools.get(k, [])][:5] for k in CATS} for w in raw}
    first = first_pick(day.name)
    led = [json.loads(l) for l in (SRC / "picks" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()] if (SRC / "picks" / "ledger.jsonl").exists() else []
    kosdaq_now = next((r["kosdaq"] for r in reversed(led) if r["date"] == day.name), None)
    led = [r for r in led if r["date"] <= day.name]
    nth = {}                                                  # 종목별 선정된 날 수(두 모델·모든 갈래 합쳐 하루 1번)
    for d, c in {(r["date"], r["code"]) for r in led}:
        nth[c] = nth.get(c, 0) + 1
    body = hero(f"Claude vs Gemini 후보 비교 {day.name}", "같은 후보군에서 두 모델이 갈래마다 5개씩 따로 고른다 · 추적 관찰용")
    tabs, panes = "", ""
    warn = pool.get("warn", {})
    for i, (k, cname) in enumerate(CATS.items()):
        if k == "young" and k not in pools:                    # 갈래를 넣기 전 날짜
            continue
        a, b = [p["code"] for p in sel["claude"][k]], [p["code"] for p in sel["gemini"][k]]
        both = [c for c in a if c in b]
        codes = both + [c for c in dict.fromkeys(a + b) if c not in both]          # 공동 추천을 맨 앞에
        cards = "".join(pick_card(c, k, sel, names, met, det, first, pool.get("prices", {}).get(c), kosdaq_now, nth.get(c, 0), warn.get(c)) for c in codes)
        tabs += (f'<button role="tab" id="t-{k}" aria-controls="p-{k}" aria-selected="{"true" if i == 0 else "false"}">'
                 f'{E(cname.split("(")[0])}<span class="tn">공동 {len(both)} · 전체 {len(codes)}</span></button>')
        panes += (f'<section role="tabpanel" id="p-{k}" aria-labelledby="t-{k}" class="tp"><h2 class="tph">{E(cname)}</h2>'
                  f'<p class="meta">{E(CAT_RULE.get(k, ""))}</p><div class="cards">{cards}</div></section>')
    body += f'<div class="tabs" role="tablist">{tabs}</div>{panes}' + dropped(led, day.name, names, pool.get("prices", {}), kosdaq_now, first)
    m = re.search(r"\| 종목 \|.*?(?=\n\n)", text, re.S)
    if m:
        rows = [[c.strip() for c in r.strip("|").split("|")] for r in m.group().splitlines()[2:]]
        body += panel("추적 — 처음 고른 날 대비 코스닥 초과 수익", hbars([(f"{r[0]} · {r[1]}", num(r[4])) for r in rows], fmt=lambda v: f"{v:+.1f}%p", lw=200),
                      "며칠·몇 주로는 운과 구분이 안 된다 — 판단은 6개월 뒤")
    return body + warn_list(warn, names) + full_report(text)


def warn_list(warn, names):
    """매출 감소 경고 전체 — 고른 종목에는 드물어서 보유 종목을 찾아볼 수 있게 접어 둔다."""
    if not warn:
        return ""
    rows = "".join(f'<tr><td>{E(names.get(c, c))}</td><td>{E(c)}</td><td class="{dcls(g)}">{signed(g, 1)}</td></tr>'
                   for c, g in sorted(warn.items(), key=lambda kv: names.get(kv[0], kv[0])))
    return (f'<details><summary>매출 감소 경고 {len(warn)}개 기업</summary><p class="meta">매출이 2년 연속 줄어든 기업 중 최근 감소 폭이 큰 20% · 가나다순</p>'
            f'<div class="tw"><table><thead><tr><th>종목</th><th>코드</th><th>최근 매출 증감</th></tr></thead><tbody>{rows}</tbody></table></div></details>')


def dropped(led, today, names, prices, kosdaq_now, first, n=5):
    """직전 n번의 실행에서 뽑혔다가 오늘은 어느 모델도 안 고른 종목."""
    runs = sorted({r["date"] for r in led if r["date"] < today})[-n:]
    now = {r["code"] for r in led if r["date"] == today}
    last = {}
    for r in led:
        if r["date"] in runs and r["code"] not in now:
            x = last.setdefault(r["code"], {"date": r["date"], "who": set(), "cat": set()})
            x["date"] = max(x["date"], r["date"]); x["who"].add(r["who"]); x["cat"].add(CATS.get(r["cat"], r["cat"]).split("(")[0])
    if not now or not last:
        return ""
    rows = ""
    for c, x in sorted(last.items(), key=lambda kv: kv[1]["date"], reverse=True):
        f, p = first.get(c), prices.get(c)
        r = (p / f[1] - 1) * 100 if f and f[1] and p else None
        ex = r - (kosdaq_now / f[2] - 1) * 100 if r is not None and f[2] and kosdaq_now else None
        who = " · ".join("Claude" if w == "claude" else "Gemini" for w in sorted(x["who"]))
        rows += (f'<tr><td>{E(names.get(c, c))}</td><td>{E(x["date"][5:])}</td><td>{E(who)}<br><span class="meta">{E(", ".join(sorted(x["cat"])))}</span></td>'
                 f'<td class="{dcls(r)}">{signed(r, 1) if r is not None else "-"}</td><td class="{dcls(ex)}">{signed(ex, 1, "%p") if ex is not None else "-"}</td></tr>')
    return panel(f"최근 빠진 종목 {len(last)}", '<div class="tw"><table><thead><tr><th>종목</th><th>마지막 선정</th><th>고른 쪽</th>'
                 '<th>처음 고른 날 이후</th><th>코스닥 대비</th></tr></thead><tbody>' + rows + "</tbody></table></div>",
                 f"직전 {n}번의 실행에서 뽑혔다가 오늘은 빠진 종목 — 빠진 뒤에도 수익은 계속 잰다")


CAT_RULE = {"unicorn": "후보군: 시총 1천억↑ · 매출 성장 30%↑ · 2년 연평균 25%↑",
            "tenbagger": "후보군: 시총 300억~5천억 · 매출 성장 20%↑ · 영업이익률 개선(흑자)",
            "value": "후보군: PER 3~10 · PBR 1 이하 · ROE 8%↑ · 부채비율 150% 이하 · 흑자",
            "young": "후보군: 상장 5년 이내 · 매출 100억↑ · 매출 성장률+영업이익률 순 (12-23 시작)"}


def kind_name(p):
    return {"quick": "빠른 리포트", "aitas": "AITAS-EQ 전문가 토론", "tenbagger": "텐배거", "seeker": "주식찾기",
            "alpha": "알파 통찰"}.get(p, p or "")


def kind(stem):
    if stem.startswith("report-"):
        return "Claude vs Gemini"
    for k, v in (("-섹터-", "섹터"), ("-BTC", "비트코인"), ("-quick", "빠른 리포트"), ("-aitas", "AITAS-EQ"),
                 ("-tenbagger", "텐배거"), ("-seeker", "주식찾기"), ("-alpha", "알파")):
        if k in stem:
            return v
    return "리포트"


# ───────────────────────── 페이지 ─────────────────────────

CSS = """
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text-1);font:400 var(--fs-body,13px)/1.6 var(--font)}
button,input{font:inherit}main{max-width:1040px;margin:0 auto;padding:20px 14px 64px}a{color:var(--accent)}
.hero{padding:4px 0 14px;border-bottom:1px solid var(--line);margin-bottom:14px}.hero h1{font-size:22px;font-weight:700;margin:4px 0}
.meta,.pm,.tag,.ax,.note{color:var(--text-2)}.meta,.tag{font-size:12px}.pm{font-size:12px;font-weight:400;margin-left:auto}
.price{margin:6px 0}.big{font-size:28px;font-weight:700}.sum{font-size:14px;margin:10px 0 0}
.up{color:var(--up)}.down{color:var(--down)}
.pill{display:inline-block;font-size:12px;font-weight:600;padding:2px 10px;border-radius:999px;background:var(--surface-2);color:var(--text-1);margin:4px 6px 0 0}
.pill.good{background:var(--good-wash);color:var(--good)}.pill.warn{background:var(--warn-wash);color:var(--warn)}.pill.crit{background:var(--crit-wash);color:var(--crit)}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:12px 0}
.tile{background:var(--surface-1);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.tl{font-size:12px;color:var(--text-2)}.tv{font-size:20px;font-weight:700;margin:2px 0}.ts{font-size:11px;color:var(--text-2)}.ts.up{color:var(--up)}.ts.down{color:var(--down)}
.panel{border:1px solid var(--line);border-radius:8px;background:var(--surface-1);margin:12px 0}
.panel h2{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;margin:0;padding:10px 14px;border-bottom:1px solid var(--line);font-size:13px;font-weight:600}
.pb{padding:10px 14px}.chart{position:relative}.chart svg{width:100%;height:auto;display:block;overflow:visible}
.ct{font-size:12px;font-weight:600;color:var(--text-2);margin:6px 0 2px}.duo{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.trio{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.grid{stroke:var(--line);stroke-width:1}.base{stroke:var(--line-strong,var(--text-3));stroke-width:1}
.ax{font-size:11px;fill:var(--text-2)}.lb{font-size:12px;fill:var(--text-1)}.vl{font-size:11px;font-weight:600;fill:var(--text-1);font-variant-numeric:tabular-nums}
.ln{fill:none;stroke:var(--accent);stroke-width:2}.ref{fill:none;stroke:var(--text-3);stroke-width:1.5;stroke-dasharray:4 3}
.dot{fill:var(--accent);stroke:var(--surface-1);stroke-width:2}.track{fill:var(--surface-3)}
.b.up{fill:var(--up)}.b.down{fill:var(--down)}.b.dim{opacity:.45}.b{fill:var(--text-3)}
.bub{fill:var(--accent);fill-opacity:.35;stroke:var(--accent);stroke-width:1.5}
.xh{stroke:var(--text-3);stroke-width:1}.tip{position:absolute;display:none;pointer-events:none;background:var(--surface-2);border:1px solid var(--line);
border-radius:6px;padding:4px 8px;font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums}
.swg{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0}.sw{border-radius:8px;padding:10px 12px;border:1px solid var(--line)}
.sw.good{background:var(--good-wash)}.sw.crit{background:var(--crit-wash)}.sw h3{margin:0 0 4px;font-size:13px}.sw.good h3{color:var(--good)}.sw.crit h3{color:var(--crit)}
.sw ul{margin:0;padding-left:18px}.sw li{margin:4px 0}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:10px}.card{border:1px solid var(--line);border-radius:8px;padding:10px 12px;background:var(--bg)}
.card header{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}.card .pill{margin:0 0 0 auto}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}.chip{font-size:12px;padding:2px 8px;border-radius:999px;background:var(--surface-2);font-variant-numeric:tabular-nums}
.mdl{border-top:1px solid var(--line);padding-top:6px;margin-top:6px}.mn{font-size:12px;font-weight:700;color:var(--text-2)}.mdl .swg{grid-template-columns:1fr;gap:6px;margin:6px 0}
.kill{font-size:12px;color:var(--text-2)}
.li{justify-content:flex-start;align-items:center;gap:10px;padding:10px 14px}.li b{margin-right:auto;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.li .pill{margin:0 0 0 auto;flex:none}.kd{flex:none;width:64px;font-size:11.5px;color:var(--text-2)}
.tabs.dates button{flex:0 0 auto;min-width:76px}\n.mon{margin:8px 0}.mon summary{cursor:pointer;padding:12px 14px;border:1px solid var(--line);background:var(--surface-1);border-radius:8px;font-weight:600;display:flex;gap:10px;align-items:center}.mon[open] summary{margin-bottom:6px}.dh{padding:8px 14px 2px;font-size:12px;color:var(--text-2)}
.tabs{display:flex;gap:6px;position:sticky;top:0;z-index:2;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line);margin:8px 0 12px}
.tabs{overflow-x:auto;scrollbar-width:none}.tabs button{flex:1 0 auto;white-space:nowrap;border:1px solid var(--line);background:var(--surface-1);color:var(--text-2);border-radius:8px;padding:8px 6px;cursor:pointer;font-weight:600}
.tabs button[aria-selected=true]{background:var(--surface-3);color:var(--text-1);border-color:var(--accent)}
.tn{display:block;font-size:11px;font-weight:400;color:var(--text-2)}.tph{margin:0 0 2px}
.bdg{margin-left:auto;display:flex;gap:4px;flex-wrap:wrap}.card .bdg .pill{margin:0}
.badge{font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;border:1px solid var(--line);background:var(--surface-2);color:var(--text-1)}
.badge.claude::before{content:"C ";color:var(--text-2)}.badge.gemini::before{content:"G ";color:var(--text-2)}
.since{font-size:12.5px;margin:4px 0 6px}.sub{font-size:12px;font-weight:700;color:var(--text-2);margin:12px 0 4px;border-top:1px solid var(--line);padding-top:8px}
.rets{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px}.ret{background:var(--surface-2);border-radius:6px;padding:3px 8px;font-size:12px;font-variant-numeric:tabular-nums}
.rl{color:var(--text-2);margin-right:4px}
details.why{margin-top:8px;padding:0 10px;background:var(--surface-1)}details.why>summary{font-weight:400;font-size:12.5px;padding:8px 0}
details.why .swg{grid-template-columns:1fr;gap:6px;margin:6px 0}
.row{display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px solid var(--line);text-decoration:none;color:var(--text-1)}
.row:last-child{border-bottom:0}.list .row{padding:10px 14px}.row:hover{background:var(--surface-2)}.tag{white-space:nowrap}
.tw{overflow-x:auto;margin:8px 0;border:1px solid var(--line);border-radius:8px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:12.5px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--text-2);font-weight:600;background:var(--surface-2)}
td.n,th.n{text-align:right;white-space:nowrap}td:first-child,th{white-space:nowrap}tr:last-child td{border-bottom:0}
h2{font-size:16px;font-weight:700;margin:24px 0 8px}h3{font-size:14px;font-weight:600;margin:18px 0 6px}h4,h5,h6{font-size:13px;font-weight:600;margin:14px 0 4px}
p{margin:6px 0}ul{margin:6px 0;padding-left:18px}hr{border:0;border-top:1px solid var(--line);margin:18px 0}code{font-family:var(--font-mono);font-size:12px}
details{margin-top:14px;border:1px solid var(--line);border-radius:8px;background:var(--surface-1);padding:2px 14px}
details>summary{cursor:pointer;font-weight:600;padding:10px 0}details[open]>summary{border-bottom:1px solid var(--line);margin-bottom:8px}
.note{font-size:12px;margin-top:16px}
@media (max-width:760px){.ax{font-size:17px}.lb,.vl{font-size:19px}.tiles{grid-template-columns:1fr 1fr}.duo,.trio,.swg,.cards{grid-template-columns:1fr}.big{font-size:24px}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

JS = """
(function(){var tl=document.querySelector('.tabs'); if(!tl) return; var bs=[].slice.call(tl.querySelectorAll('[role=tab]'));
  function pick(b){bs.forEach(function(x){var on=x===b; x.setAttribute('aria-selected',on); x.tabIndex=on?0:-1;
    document.getElementById(x.getAttribute('aria-controls')).hidden=!on}); history.replaceState(null,'','#'+b.id.slice(2))}
  bs.forEach(function(b,i){b.addEventListener('click',function(){pick(b)}); b.addEventListener('keydown',function(e){
    var d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0; if(d){var n=bs[(i+d+bs.length)%bs.length]; n.focus(); pick(n)}})});
  function fromHash(){pick(bs.find(function(b){return '#'+b.id.slice(2)===location.hash})||bs[0])}
  fromHash(); window.addEventListener('hashchange',fromHash);
})();
document.querySelectorAll('.lc').forEach(function(el){
  var d=JSON.parse(el.dataset.d), m=JSON.parse(el.dataset.m), svg=el.querySelector('svg'), xh=el.querySelector('.xh'), tip=el.querySelector('.tip');
  function show(ev){
    var pt=svg.createSVGPoint(); pt.x=ev.clientX; pt.y=ev.clientY; var p=pt.matrixTransform(svg.getScreenCTM().inverse());
    var i=Math.round((p.x-m.L)/(m.R-m.L)*(m.n-1)); if(i<0||i>=m.n){hide();return}
    var x=m.L+(m.R-m.L)*i/(m.n-1); xh.setAttribute('x1',x); xh.setAttribute('x2',x);
    var r=d[i], f=function(v){return v==null?'-':Number(v).toLocaleString('ko-KR',{maximumFractionDigits:2})};
    tip.textContent=r[0]+' · '+f(r[1])+(m.ref&&r[2]!=null?' · '+m.ref+' '+f(r[2]):'');
    tip.style.display='block'; var b=el.getBoundingClientRect(), left=ev.clientX-b.left+12;
    if(left+tip.offsetWidth>b.width) left=ev.clientX-b.left-tip.offsetWidth-12; tip.style.left=left+'px'; tip.style.top='4px';
  }
  function hide(){tip.style.display='none'; xh.setAttribute('x1',-10); xh.setAttribute('x2',-10)}
  svg.addEventListener('pointermove',show); svg.addEventListener('pointerleave',hide);
});
"""


def page(title, body, depth):
    up = "../" * depth
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{E(title)}</title><link rel="stylesheet" href="{up}../design/tokens.css"><style>{CSS}</style></head>'
            f'<body><main>{body}<p class="note">조회·기록 전용 리서치 메모입니다. 매수·매도 권유가 아니며, 모델이 쓴 문장과 추정값은 검증되지 않았습니다.</p></main>'
            f'<script>{JS}</script></body></html>')


def render(src, stem, data=None, day=None):
    text = src.read_text(encoding="utf-8")
    title = text.partition("\n")[0].lstrip("# ").strip() or stem
    rest = text.partition("\n")[2]
    if day is not None:
        body = view_picks(day, rest)
    elif data and data.get("kind") in ("company", "sector", "btc"):
        body = {"company": view_company, "sector": view_sector, "btc": view_btc}[data["kind"]](data, rest)
    else:                                   # 구조화 자료가 없는 옛 리포트 — 글만
        body = hero(title, kind(stem)) + full_report(rest).replace("<details>", "<details open>", 1)
    return title, page(title, body, 1)


def build():
    (OUT / "r").mkdir(parents=True, exist_ok=True)
    items = []
    for src in sorted(SRC.glob("*.md")):
        dp = DATA / f"{src.stem}.json"
        data = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else None
        title, doc = render(src, src.stem, data)
        (OUT / "r" / f"{src.stem}.html").write_text(doc, encoding="utf-8")
        items.append((src.stem[:10], kind(src.stem), title, f"r/{src.stem}.html", data or {}))
    for src in sorted((SRC / "picks").glob("*/report.md")):
        stem = f"report-{src.parent.name}"
        title, doc = render(src, stem, day=src.parent)
        (OUT / "r" / f"{stem}.html").write_text(doc, encoding="utf-8")
        items.append((src.parent.name, kind(stem), title, f"r/{stem}.html", {}))

    order = {"Claude vs Gemini": 0, "섹터": 2, "비트코인": 3}
    short = lambda t, dd, k: ("유니콘·텐배거·가치 후보" if k == "Claude vs Gemini" else
                              dd.get("name") or ("비트코인" if k == "비트코인" else t.split(" — ")[0]))

    def row(d, k, t, h, dd):
        pill = f'<span class="pill {STANCE.get(dd["stance"], "")}">{E(dd["stance"])}</span>' if dd.get("stance") else ""
        lab = "후보 비교" if k == "Claude vs Gemini" else k
        return f'<a class="row li" href="{E(h)}"><span class="kd">{E(lab)}</span><b>{E(short(t, dd, k))}</b>{pill}</a>'

    days = sorted({i[0] for i in items}, reverse=True)
    wk = "월화수목금토일"
    dlab = lambda day: f"{day[5:7]}.{day[8:10]}({wk[dt.date.fromisoformat(day).weekday()]})"
    of = lambda day: sorted((i for i in items if i[0] == day), key=lambda x: (order.get(x[1], 1), x[2]))
    cur = [d for d in days if d[:7] == days[0][:7]] if days else []     # 최근 달은 날짜 탭, 지난 달은 달별로 접는다
    tabs, panes = "", ""
    for n, day in enumerate(cur):
        xs = of(day)
        tabs += (f'<button role="tab" id="t-{day}" aria-controls="p-{day}" aria-selected="{"true" if n == 0 else "false"}">'
                 f'{dlab(day)}<span class="tn">{len(xs)}건</span></button>')
        panes += f'<section role="tabpanel" id="p-{day}" aria-labelledby="t-{day}" class="tp panel list">{"".join(row(*x) for x in xs)}</section>'
    old = ""
    for mon in sorted({d[:7] for d in days[len(cur):]}, reverse=True):
        ds = [d for d in days if d[:7] == mon]
        inner = "".join(f'<div class="dh" id="{d}">{dlab(d)}</div>' + "".join(row(*x) for x in of(d)) for d in ds)
        cnt = sum(len(of(d)) for d in ds)
        old += f'<details class="mon"><summary>{mon[:4]}.{mon[5:]}<span class="tn">{len(ds)}일 · {cnt}건</span></summary><div class="panel list">{inner}</div></details>'
    body = ('<header class="hero"><h1>리서치 리포트</h1><div class="meta"><a href="../">← 대시보드</a> · 날짜를 고르면 그날 만든 리포트</div></header>'
            '<a class="row li panel" href="industry-map.html"><span class="kd">매일 갱신</span><b>산업지도 — 업종별 돈의 흐름</b></a>'
            + (f'<div class="tabs dates" role="tablist">{tabs}</div>{panes}' if days else '<p class="meta">아직 없음</p>')
            + (f'<h2 class="sub">지난 달</h2>{old}' if old else ""))
    (OUT / "index.html").write_text(page("리서치 리포트", body, 0), encoding="utf-8")
    print(OUT / "index.html", len(items), "개")


def selftest():
    h = md("# 제목\n\n| a | b |\n|---|---|\n| 1 | **2** |\n\n- 하나\n  - 둘\n\n본문 https://x.y/z 끝")
    assert "<h2>제목</h2>" in h and "<td><strong>2</strong></td>" in h and 'margin-left:16px' in h, h
    assert '<a href="https://x.y/z"' in h and "---" not in h
    assert inline("<b>") == "&lt;b&gt;"                      # 모델 출력의 태그는 글자로만
    assert num("-1,530원") == -1530 and num("+315,039") == 315039 and num(None) is None
    assert nice_ticks(0, 100) == [0, 25, 50, 75, 100] and nice_ticks(-0.5, 2.1)[0] <= 0
    assert signed(-3.21) == "▼ 3.2%" and signed(0) == "― 0.0%"
    assert "rect" in bar_chart([("a", 5, False), ("b", -3, True), ("c", None, False)]) and "자료 없음" in bar_chart([("a", 1, False), ("c", None, False)])
    assert hbars([("x", None)]) == "" and range_bar(1, 1, 1) == "" and line_chart([("a", 1)]) == ""
    w = warn_list({"1": -30.0}, {"1": "<가>"})
    assert "1개 기업" in w and "&lt;가&gt;" in w and warn_list({}, {}) == ""
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    selftest() if ap.parse_args().selftest else build()
