"""research/company-reports 의 리포트를 웹페이지로 — docs/research/ (GitHub Pages 가 그대로 배포한다).

  python scripts/build-research-pages.py
  python scripts/build-research-pages.py --selftest

- 후보: docs/research/index.html(날짜별 선정 → 누적 순위) · 리포트 목록: reports.html · 산업지도: industry-map.html(손으로 쓴 페이지, 위 메뉴만 같다)
- 각 리포트: docs/research/r/<파일 이름>.html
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


def line_chart(pts, ref=None, ref_name="", h=200, fmt=short, zero=False, marks=None):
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
    s += "".join(f'<circle cx="{X(i):.1f}" cy="{Y(pts[i][1]):.1f}" r="6" class="evd"><title>{E(t)}</title></circle>' for i, t in (marks or {}).items())      # marks: {몇 번째 점: 사건 글}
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
    return (f'<header class="hero"><div class="meta">{E(sub)}</div><h1>{E(title)}</h1>{pr}{pill}'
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

FILING_SEC = (("E_위험", "위험"), ("B_성장동력", "성장 동력"), ("C_전망", "회사가 밝힌 전망"), ("A_주요계약", "주요 계약·수주"), ("A_고객", "고객"),
              ("A_시장지위", "시장 지위"), ("A_사업구조", "사업 구조"), ("A_원재료", "원재료"))


def earnings_panel(d):
    e = d.get("earnings")
    if not e:
        return ""
    return panel("최근 분기 실적 변화", '<div class="tw"><table><thead><tr><th>항목</th><th class="n">값</th><th class="n">전년 동기</th><th class="n">직전 분기</th></tr></thead><tbody>'
                 + "".join(f'<tr><td>{E(r["item"])}</td><td class="n">{f0(r["cur"], 1 if "률" in r["item"] else 0)}</td><td class="n">{E(r["yoy"])}</td><td class="n">{E(r["qoq"])}</td></tr>' for r in e["rows"])
                 + "</tbody></table></div>", f'{e["period"]} · {d.get("unit", "억원")}')


def filing_panels(d):
    """정기보고서 본문 — 원문 대조를 통과한 항목과 인용. 모델이 다시 쓴 글이 아니다."""
    f = d.get("filing")
    if not f or not f["items"]:
        return ""
    out = '<p>최근 분기 보고서가 아니다 — 내용이 낡았을 수 있다</p>' if f["stale"] else ""
    for key, label in FILING_SEC:
        its = [i for i in f["items"] if i["section"] == key]
        out += panel(label, "".join(f'<div class="row"><span>{E(i["claim"])}</span></div>' if not i["quote"] else f'<details><summary>{E((i["stage"] + " ") if i.get("stage") else "")}{E(i["claim"])}</summary><p>원문: {E(i["quote"])}</p></details>' for i in its), f"{len(its)}건")
    return T("doc", "공시 본문") + f'<p class="meta">{E(f["report"])} · 접수 {E(f["date"])}{" · 누르면 원문" if any(i["quote"] for i in f["items"]) else ""}</p>' + out


def valuation_panels(d):
    """적정 주가 범위 + 동종 업계 비교. 2026-12-27 이전 리포트에는 자료가 없어 빈 글자."""
    v, ps, out = d.get("valuation"), d.get("peers") or [], ""
    tab = lambda head, rows: ('<div class="tw"><table><thead><tr>' + "".join(f'<th{" class=n" if i else ""}>{E(h)}</th>' for i, h in enumerate(head)) + "</tr></thead><tbody>"
                              + "".join("<tr>" + "".join(f'<td{" class=n" if i else ""}>{E(str(x))}</td>' for i, x in enumerate(r)) + "</tr>" for r in rows) + "</tbody></table></div>")
    if v and "why" in v:
        out += panel("적정 주가 범위", f'<p>계산 불가 — {E(v["why"])}</p>')
    elif v:
        out += panel("적정 주가 범위", ("<p>범위를 정할 수 없음 — 이익 변동이 커서 낙관과 비관이 너무 벌어진다</p>" if v["wide"] else "") + tab(["경우", "ROE", "주당 가치", "현재가 대비", "요구 8%", "요구 12%"],
                                     [[c["name"], f'{c["roe"]:.1f}%', f0(c["value"]), signed(c["gap"]), f0(c["coe8"]), f0(c["coe12"])] for c in v["cases"]])
                     + f'<p>현재가를 설명하는 ROE: {v["implied"]:.1f}%</p>', "초과이익 모델 · 요구수익률 10%")
    if ps:
        f1 = lambda x, u="": "-" if x is None else f"{x:,.1f}{u}"
        out += panel("동종 업계 비교", tab(["종목", "PER", "PBR", "ROE", "영업이익률", "매출 성장", "시총"],
                                     [[p["name"], f1(p["per"]), f1(p["pbr"]), f1(p["roe"], "%"), f1(p["opm"], "%"), f1(p["growth"], "%"), p["cap"]] for p in ps]),
                     f'네이버 분류 · 실적 {ps[0]["year"].rstrip(".")}')
    return T("val", "가치") + out if out else ""


def fin_bars(f, key):
    return [(h.replace("(추정)", "").rstrip("."), num(v), "(추정)" in h) for h, v in zip(f.get("heads", []), f.get("rows", {}).get(key, []))]


def titled(t, chart):
    return chart.replace('<div class="chart">', f'<div class="chart"><div class="ct">{E(t)}</div>', 1)


def two(f, a="매출액", b="영업이익"):
    won0 = lambda v: f"{v:,.0f}"
    return '<div class="duo">' + "".join(titled(k, bar_chart(fin_bars(f, k), fmt=won0)) for k in (a, b)) + "</div>"


def fin_panels(d):
    an, qu = d.get("annual", {}), d.get("quarter", {})
    return (earnings_panel(d) + panel(f'연간 실적 ({d.get("unit", "억원")})', two(an), "흐린 막대 = 증권사 추정치")
            + panel(f'분기 매출 ({d.get("unit", "억원")})', bar_chart(fin_bars(qu, "매출액"), fmt=lambda v: f"{v:,.0f}"), "흐린 막대 = 추정치")
            + panel("분기 영업이익률 (%)", bar_chart(fin_bars(qu, "영업이익률"), fmt=lambda v: f"{v:,.1f}", unit="%"), "흑자 ▲빨강 · 적자 ▼파랑")
            + fin_table_html(an, "연간 재무 전체") + fin_table_html(qu, "분기 재무 전체"))


def news_panels(d):
    news, disc = d.get("news") or [], d.get("disc") or []
    if not news:
        return ""
    out = T("news", f"뉴스 {len(news)}") + panel("최근 뉴스", '<div class="news">' + "".join(
        f'<a class="row" href="{E(u)}" rel="noopener"><span>{E(t)}</span><span class="tag">{E(o)} · {n[4:6]}.{n[6:8]}</span></a>'
        for n, o, t, u in news) + "</div>", f"{len(news)}건")
    return out + (panel("최근 공시", "".join(f'<div class="row"><span>{E(t)}</span><span class="tag">{E(x[5:])}</span></div>' for x, t in disc), f"{len(disc)}건") if disc else "")


def view_company(d, text):
    inf = d.get("infos", {})
    price, chg, pct = num(d.get("price")), num(d.get("change")), num(d.get("pct"))
    bars = d.get("bars") or []
    closes = [b[1] for b in bars]
    ma60 = [sum(closes[i - 59:i + 1]) / 60 if i >= 59 else None for i in range(len(closes))]
    ind = d.get("ind", {})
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
    body += T("fin", "실적") + fin_panels(d) + filing_panels(d) + valuation_panels(d) + news_panels(d)
    return tabify(body + T("full", "전체 리포트") + full_report(text, tab=True) + unsourced_note(d))


AI_NAME = {"claude": "Claude", "gemini": "Gemini", "gpt": "GPT"}


def eok(s):
    """'1조 5,350억' → 15350(억원)"""
    m = re.fullmatch(r"(?:([\d,]+)조)?\s*(?:([\d,]+)억)?", (s or "").strip())
    return None if not m or not (m[1] or m[2]) else (num(m[1]) or 0) * 10000 + (num(m[2]) or 0)


def style_of(d):
    """어떤 종목인가 → (큰 제목, 설명, 텐배거 조건 [(이름, 이 회사, 기준, 맞나)]). 가치 = 실적 확인 명단 통과, 텐배거 = picks.py 후보군 기준(지난 사업연도)."""
    an = d["annual"]
    done = lambda k: [v for _, v, est in fin_bars(an, k) if not est]
    rev, opm, cap = done("매출액"), done("영업이익률"), eok(d["infos"].get("시총"))
    g = (rev[-1] / rev[-2] - 1) * 100 if len(rev) > 1 and rev[-1] is not None and rev[-2] else None
    up = None if len(opm) < 2 or None in opm[-2:] else opm[-1] - opm[-2]
    tb, by = d.get("tenbag") or {}, ("", "")
    if tb.get("growth") is not None:         # 나스닥 텐배거 명단(us_tenbag.py)·국내 picks.py 와 같은 최근 4분기 기준
        g, up, opm, by = tb["growth"], tb["opm"] - tb["opm_prev"], [tb["opm"] if tb["opm"] > 0 else tb["q_op"]], ("(올해 누적)", "(최근 4분기)")
    usd = d.get("mcapUsd")                   # 나스닥은 시총 0.5억~10억 달러를 작은 회사로 본다(소형주 시험과 같은 범위), 단위 백만 달러
    size = (f"{usd / 100:,.1f}억 달러", "0.5~10억 달러", 50 <= usd <= 1000) if usd else (d["infos"].get("시총", "-"), "300억~5천억", cap is not None and 300 <= cap <= 5000)
    ten = [("시가총액", *size),
           ("매출 성장" + by[0], signed(g), "20% 이상", g is not None and g >= 20), ("이익률 변화" + by[1], signed(up, 1, "%p"), "개선·흑자", up is not None and up > 0 and opm[-1] > 0)]
    val, big = (d.get("ctx", {}).get("watch") or {}).get("status") == "통과", all(x[3] for x in ten)
    if val:
        return ("가치투자형 · 텐배거 조건도 충족" if big else "가치투자형"), "이익을 잘 내고 빚이 적은데, 같은 업종보다 싼 회사" + (" — 작고 빠르게 크는 중" if big else ""), ten
    return ("텐배거형" if big else "기준 미달"), "작고 빠르게 크는 회사" if big else "가치투자 기준을 통과하지 못한 회사", ten


def why_rows(a):
    """명단 조건 [(이름, 이 회사, 기준, 맞나)] — 지난 사업연도 보고서, scripts/earnings-watch.py 의 기준 그대로."""
    f, pc = set(a["fails"]), lambda v: "모름" if v is None else f"{v * 100:.1f}%"
    x = lambda v: "모름" if v is None else f"{v:.1f}배"
    return [("ROE(자본 대비 이익)", pc(a["roe"]), "15% 초과", "ROE 15% 초과" not in f), ("PER(이익 대비 가격)", x(a["per"]), f'{.75 * a["iper"]:.1f}배 이하' if a["iper"] else "-", "PER 업종 평균의 75% 이하" not in f),
            ("영업이익률", pc(a["opm"]), f'{a["iopm"] * 100:.1f}% 이상' if a["iopm"] is not None else "-", "영업이익률 업종 평균 이상" not in f),
            ("부채비율", pc(a["debt"]), "50% 미만", "부채비율 50% 미만" not in f), ("유동비율", pc(a["cur"]), "200% 초과", "유동비율 200% 초과" not in f),
            ("3년 연속 흑자", "예" if "3년 연속 흑자" not in f else "아니오", "예", "3년 연속 흑자" not in f), ("이익이 안 줄어듦", "예" if "이익 안 줄어듦" not in f else "아니오", "예", "이익 안 줄어듦" not in f)]


def level_chart(rows, base, nd=0):
    """rows: [(이름, 손절, 목표)] — 현재가 세로선을 기준으로 손절~목표 구간."""
    rows = [r for r in rows if r[1] and r[2]]
    if not rows:
        return ""
    lo, hi, L, R, rh = min(r[1] for r in rows), max(r[2] for r in rows), 84, 20, 46
    X, h = (lambda v: L + 50 + (W - L - R - 100) * (v - lo) / (hi - lo)), rh * len(rows) + 30
    out = f'<line x1="{X(base):.1f}" x2="{X(base):.1f}" y1="22" y2="{h}" class="xh"/><text x="{X(base):.1f}" y="14" class="vl" text-anchor="middle">현재 {f0(base, nd)}</text>'
    for i, (n, s_, t) in enumerate(rows):
        y = 48 + i * rh
        out += (f'<text x="0" y="{y + 5}" class="lb">{E(n)}</text><rect x="{X(s_):.1f}" y="{y - 5}" width="{X(base) - X(s_):.1f}" height="10" class="b down"/>'
                f'<rect x="{X(base):.1f}" y="{y - 5}" width="{X(t) - X(base):.1f}" height="10" class="b up"/>'
                f'<text x="{X(s_) - 4:.1f}" y="{y + 5}" class="ax" text-anchor="end">{(s_ / base - 1) * 100:+.0f}%</text><text x="{X(t) + 4:.1f}" y="{y + 5}" class="ax">{(t / base - 1) * 100:+.0f}%</text>')
    return f'<div class="chart"><svg viewBox="0 0 {W} {h}" role="img">{out}</svg></div>'


def view_bullbear(d, text):
    """한 종목을 한눈에(가격과 사건 → 점수 → 왜 올랐나 → 가격 위치 → 실적 → 세 AI 가격), 그다음 탭에 자세히. 자료는 scripts/bull-bear.py."""
    ai, base, fx, ctx, ind, inf = d["ai"], d["base"], d["formula"], d.get("ctx", {}), d["ind"], d["infos"]
    us = d.get("cur") == "USD"
    nd, won_ = (2, "달러") if us else (0, "원")
    far = lambda p: "-" if p is None else f"{f0(p, nd)}<br>{signed((p / base - 1) * 100, 0)}"
    tab = lambda head, rows: ('<div class="tw"><table><thead><tr>' + "".join(f'<th{" class=n" if i else ""}>{h}</th>' for i, h in enumerate(head)) + "</tr></thead><tbody>"
                              + "".join("<tr>" + "".join(f'<td{" class=n" if i else ""}>{x}</td>' for i, x in enumerate(r)) + "</tr>" for r in rows) + "</tbody></table></div>")
    ox = lambda rows: tab(["조건", "이 회사", "기준", ""], [[E(a), E(b), E(c), "✓" if ok else '<span class="down">✗</span>'] for a, b, c, ok in rows])
    rr = lambda t, s: f"{(t - base) / (base - s):.1f}배" if t and s else "-"
    style, desc, ten = style_of(d)
    chg = num(d.get("change"))
    body = hero(f'{d["name"]} ({d["code"]})', f'{d["market"]} · {d["baseDate"]} 종가 기준', f"{f0(base, nd)}{won_}", (chg, f'{signed(chg, nd, won_)} ({signed(num(d.get("pct")), 2)})'))
    body = body.replace('<header class="hero">', f'<header class="hero"><div class="cat">{E(style)}</div><div class="meta">{E(desc)}</div>', 1)
    body = body.replace("</header>", "<div>" + " ".join(f'<span class="pill {STANCE.get(a["stance"], "")}">{AI_NAME[w]} · {E(a["stance"])}</span>' for w, a in ai.items()) + "</div></header>")

    bars = [b for b in d["bars"] if b[0] <= d["baseDate"].replace("-", "")][-120:]
    days, ev = [b[0] for b in bars], {}
    for x, t in d.get("disc") or []:             # 기준일 설정·주총·기업설명회 같은 절차 공시는 사건이 아니다
        k = x.replace("-", "")
        if days and days[0] <= k <= days[-1] and not re.search(r"주주명부|기준일|주주총회|기업설명회|주식선물|안내공시|감사보고서|^10-|임원·이사 변경$", t):
            ev.setdefault(next(i for i, q in enumerate(days) if q >= k), []).append((x, re.sub(rf"^(?:\(주\)|주식회사)?\s*{re.escape(d['name'])}\s*(?:\(주\)|주식회사)?\s*", "", t)))
    body += T("sum", "한눈에") + panel("1. 가격과 사건", line_chart([(f"{b[0][4:6]}.{b[0][6:]}", b[1]) for b in bars], fmt=lambda v: f0(v, nd), marks={i: " / ".join(t for _, t in v) for i, v in ev.items()})
                                    + "".join(f'<div class="row"><span>{E(t)}</span><span class="tag">{E(x[5:])}</span></div>' for i in sorted(ev, reverse=True) for x, t in ev[i])
                                    + ("" if ev else "<p>이 기간에 자료에 잡힌 주요 공시가 없습니다.</p>"), f"{len(bars)}거래일 종가 · 점 = 주요 공시")
    sc = ctx.get("score")
    if sc:
        full = ctx.get("full")
        rank = f'{"미국 " if us else "전체 "}{ctx["scoreN"]:,}곳 중 {sc["r"]:,}위' if sc.get("r") else "자료가 모자라 순위 없음"
        body += panel("2. 점수", f'<p><span class="big">{sc["f"]:.1f}</span>점 · {rank}</p>' + "".join(
            f'<div class="sc"><span>{n}</span><div><i style="width:{min(100, (v or 0) / (full or max(sc["f"], 1)) * 100):.0f}%"></i></div><b>{"자료 없음" if v is None else f"{v:.1f}점"}</b></div>'
            for n, v in zip(("재무", "가격 매력", "주가 흐름"), sc["c"])) + "<p>앞으로 오를지를 맞히는 힘은 확인되지 않은 점수입니다.</p>", f'{ctx["scoreAsOf"]} 기준')
    else:
        body += panel("2. 점수", f'<p>{"점수는 미국 큰 회사 5백여 곳에만 매겨 이 종목은 없습니다." if us else "아직 점수를 매기지 않은 종목입니다."}</p>')
    wa = ctx.get("watch")
    tb = f'<div class="ct">텐배거 기준 {sum(r[3] for r in ten)}/3</div>' + ox(ten)
    body += panel("3. 왜 이 종목인가", (tb if style == "텐배거형" else "") + (f'<div class="ct">가치투자 기준 {sum(r[3] for r in why_rows(wa["annual"]))}/7</div>' + ox(why_rows(wa["annual"]))
                                 + "".join(f"<p>주의: {E(x)}</p>" for x in wa.get("flags", [])) if wa else "")
                  + ("" if style == "텐배거형" else tb), f'{wa["annual"]["year"] if wa else ""} 사업연도')
    body += panel("4. 가격 위치", range_bar(num(inf.get("52주 최저")), num(inf.get("52주 최고")), base, f'52주 최저 {inf.get("52주 최저", "")}', f'최고 {inf.get("52주 최고", "")}', fmt=lambda v: f0(v, nd))
                  + hbars([(n, ind.get(f"{k}거래일 수익률%")) for n, k in (("1주", 5), ("1개월", 20), ("3개월", 60), ("6개월", 120))], lw=70))
    body += panel("5. 실적", '<div class="ct">해마다</div>' + two(d["annual"]) + '<div class="ct">분기마다</div>' + two(d["quarter"]), f'{d.get("unit", "억원")}{"" if us else " · 흐린 막대 = 증권사 추정치"}')

    rows = [[AI_NAME[w], far(a["target3m"]["price"]), far(a["stop3m"]["price"]), rr(a["target3m"]["price"], a["stop3m"]["price"])] for w, a in ai.items()]
    rows += [[AI_NAME[w], "아직 안 물음", "-", "-"] for w in AI_NAME if w not in ai]
    rows.append(["계산식", far(fx["target"]), far(fx["stop"]), rr(fx["target"], fx["stop"])])
    body += panel("6. 세 AI의 3개월 목표가·손절가", level_chart([(AI_NAME[w], a["stop3m"]["price"], a["target3m"]["price"]) for w, a in ai.items()] + [("계산식", fx["stop"], fx["target"])], base, nd)
                  + tab(["", "목표", "손절", "손익비"], rows)
                  + "<p>손익비는 벌 폭을 잃을 폭으로 나눈 값입니다. 계산식은 하루 평균 변동폭의 3배를 손절폭으로, 그 1.5배를 목표폭으로 씁니다.</p>")
    body += panel("7. 한 줄 결론", "".join(f'<p><b>{AI_NAME[w]}</b> {inline(a["summary"])}</p>' for w, a in ai.items()))

    body += T("fin", "실적") + fin_panels(d) + T("ai", "AI 의견")
    for w, a in ai.items():
        v = a["value1y"]
        li = [("목표가", a["target3m"]["basis"]), ("손절가", a["stop3m"]["basis"]), ("1년 가치", f'{v["baseWhy"]} {v["multipleWhy"]}'), ("틀렸다고 볼 조건", a["wrongIf"])]
        warn = a["problems"] + (["자료에 그대로 없는 숫자: " + ", ".join(a["unsourced"])] if a["unsourced"] else [])
        body += f'<h2 id="{w}">{AI_NAME[w]}</h2>' + panel(f'종합 판단 · {a["stance"]}', "".join(f"<p><b>{k}</b><br>{inline(x)}</p>" for k, x in li), a.get("model", ""))
        body += sw(a["bull"], a["bear"], "강세 근거", "약세 근거")
        if warn:
            body += panel("확인 필요", "".join(f"<p>{E(x)}</p>" for x in warn))
    v1 = [[AI_NAME[w], far(v["price"]), f'{v["metric"]} {f0(v["base"], nd)}<br>× {v["multiple"]:g}배' if v["price"] else "-"] for w, a in ai.items() for v in [a["value1y"]]]
    vp = valuation_panels(d)                     # 첫 조각이 '가치' 탭 표식 — 1년 가격 표를 그 탭 맨 위에 넣는다
    body += T("val", "가치") + panel("1년 뒤 가치로 본 가격", tab(["", "가격", "어떻게"], v1)) + vp.replace(T("val", "가치"), "", 1)
    return tabify(body + filing_panels(d) + news_panels(d) + T("src", "자료") + full_report(text, tab=True))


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


def ledger():
    led = SRC / "picks" / "ledger.jsonl"
    return [json.loads(l) for l in led.read_text(encoding="utf-8").splitlines()] if led.exists() else []


def day_status(led, day):
    """→ ({종목: new|back|first|keep}, [직전 실행에서 뽑혔다가 빠진 종목]). 그날까지의 기록만 본다. 순수 함수.
    new = 처음 뽑힘 · back = 예전에 뽑혔다가 다시 · keep = 직전 실행에도 있음 · first = 견줄 이전 기록이 없는 갈래의 첫날(새 종목으로 세지 않는다)"""
    runs = sorted({r["date"] for r in led if r["date"] < day})
    now = [r for r in led if r["date"] == day]
    prev = {r["code"] for r in led if runs and r["date"] == runs[-1]}
    seen, cats = {r["code"] for r in led if r["date"] < day}, {r["cat"] for r in led if r["date"] < day}
    st = {}
    for r in now:
        c = r["code"]
        if c in prev:
            st[c] = "keep"
        elif c in seen:
            st[c] = "back"
        elif r["cat"] in cats:
            st[c] = "new"
        else:
            st.setdefault(c, "first")
    return st, [c for c in dict.fromkeys(r["code"] for r in led if runs and r["date"] == runs[-1]) if c not in st]


def order_codes(codes, st, chg):
    """새로 뽑힘 → 다시 뽑힘 → 갈래 첫날 → 계속 뽑힘, 같은 묶음 안은 직전 실행 대비 등락 순(없으면 뒤로)."""
    return sorted(codes, key=lambda c: (("new", "back", "first", "keep").index(st.get(c, "keep")), -chg.get(c, -1e9)))


def ranking(led, prices, kosdaq_now):
    """누적 순위 — 뽑힌 날 수 → 두 모델이 같은 날 같은 갈래에서 함께 고른 날 수 → 코스닥 대비 수익. 순위는 앞의 둘로만 매겨 같으면 공동 순위. 순수 함수."""
    by = {}
    for r in led:
        by.setdefault(r["code"], []).append(r)
    out = []
    for c, rs in by.items():
        f = min(rs, key=lambda r: r["date"])
        who = {}
        for r in rs:
            who.setdefault(r["date"], set()).add((r["cat"], r["who"]))
        ret = (prices[c] / f["price"] - 1) * 100 if f.get("price") and prices.get(c) else None
        ex = ret - (kosdaq_now / f["kosdaq"] - 1) * 100 if ret is not None and f.get("kosdaq") and kosdaq_now else None
        out.append({"code": c, "days": len(who), "both": sum(len({k for k, _ in w}) < len(w) for w in who.values()), "first": f["date"], "last": max(who),
                    "cats": [k for k in CATS if any(r["cat"] == k for r in rs)], "ret": ret, "ex": ex})
    out.sort(key=lambda x: (-x["days"], -x["both"], -(x["ex"] if x["ex"] is not None else -1e9)))
    for i, x in enumerate(out):
        p = out[i - 1] if i else None
        x["rank"] = p["rank"] if p and (p["days"], p["both"]) == (x["days"], x["both"]) else i + 1
    return out


def changes(day, led):
    """직전 실행일 가격 대비 등락% → ({종목: %}, 직전 실행일)."""
    runs = sorted({r["date"] for r in led if r["date"] < day})
    P = lambda d: json.loads((SRC / "picks" / d / "pool.json").read_text(encoding="utf-8")).get("prices", {})
    if not runs or not (SRC / "picks" / runs[-1] / "pool.json").exists():
        return {}, None
    a, b = P(runs[-1]), P(day)
    return {c: (v / a[c] - 1) * 100 for c, v in b.items() if v and a.get(c)}, runs[-1]


ST_PILL = {"new": '<span class="pill new">새로 뽑힘</span>', "back": '<span class="pill new">다시 뽑힘</span>'}


def first_pick(day):
    """ledger.jsonl → {종목: (처음 고른 날, 그날 가격, 그날 코스닥)} — 이 날짜까지만."""
    out = {}
    for r in ledger():
        if r["date"] <= day and r["code"] not in out:
            out[r["code"]] = (r["date"], r.get("price"), r.get("kosdaq"))
    return out


def quarter_warn(q):
    """최근 확정 분기 실적이 전년 같은 분기보다 나빠졌으면 이유 글, 아니면 None. 전년 분기가 없으면 적자만 본다."""
    heads = (q or {}).get("heads") or []
    done = [i for i, h in enumerate(heads) if "추정" not in h]
    if not done:
        return None
    i, h = done[-1], heads[done[-1]]
    ago = heads.index(f"{int(h[:4]) - 1}{h[4:]}") if f"{int(h[:4]) - 1}{h[4:]}" in heads else None
    at = lambda k, j: (q.get(k) or [None] * len(heads))[j] if j is not None else None
    why = []
    now, was = at("매출액", i), at("매출액", ago)
    if now is not None and was and was > 0 and now / was <= 0.8:
        why.append(f"매출 {(now / was - 1) * 100:+.0f}%")
    for k in ("영업이익", "당기순이익"):
        now, was = at(k, i), at(k, ago)
        if now is not None and now < 0:
            why.append(f"{k} 적자" + (" 전환" if was is not None and was > 0 else ""))
        elif k == "영업이익" and now is not None and was and was > 0 and now / was <= 0.7:
            why.append(f"{k} {(now / was - 1) * 100:+.0f}%")
    return f"{h} 실적 악화 · " + " · ".join(why) if why else None


def pick_card(c, k, sel, names, met, det, first, price_now, kosdaq_now, nth=0, warn=None, st=None):
    x, dd = met.get(c, {}), det.get(c, {})
    whos = [w for w in ("claude", "gemini") if any(p["code"] == c for p in sel[w][k])]
    badges = "".join(f'<span class="badge {w}">{"Claude" if w == "claude" else "Gemini"}</span>' for w in whos)
    if len(whos) == 2:
        badges = '<span class="pill good">공동 추천</span>' + badges
    badges = ST_PILL.get(st, "") + badges
    if nth > 1:
        badges += f'<span class="pill">{nth}번째 선정</span>'
    if warn is not None:
        badges = f'<span class="pill crit">매출 감소 경고 {signed(warn, 0)}</span>' + badges
    if k == "tenbagger" and x.get("opm") is not None and x["opm"] <= 0:       # 4분기 합은 적자, 최근 분기는 흑자(picks.screen)
        badges = '<span class="pill warn">흑자 전환 중</span>' + badges
    qw = quarter_warn(dd.get("quarter"))
    if x.get("events"):
        since0 = f'<p class="meta">최근 1년 공시 · {E(" · ".join(x["events"]))}</p>'
    else:
        since0 = ""
    since0 = "".join(f'<p class="meta">주의 · {E(w)}</p>' for w in x.get("cautions") or []) + since0
    qwarn = f'<p><span class="pill crit">{E(qw)}</span></p>' if qw else ""
    chips = "".join(f'<span class="chip {dcls(v) if sign else ""}">{E(lab)} {E(txt)}</span>' for lab, txt, v, sign in (
        ("매출 성장", signed(x.get("growth"), 0), x.get("growth"), True), ("영업이익률", f0(x.get("opm"), 1) + "%", None, False),
        ("ROE", f0(x.get("roe"), 1), None, False), ("PER", f0(x.get("per"), 1), None, False), ("PBR", f0(x.get("pbr"), 2), None, False))
        if txt not in ("-", "-%"))
    # 주가 변동
    rets = dd.get("ret", {})
    f0d = first.get(c)
    since = ""
    if f0d and f0d[1] and price_now and nth > 1:              # 처음 뽑힌 날은 잴 수익이 없다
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
    if price or fin:                                          # 그래프까지 펼치면 카드 하나가 폰 화면 한 장을 넘는다
        price = f'<details class="why"><summary>주가·실적 그래프</summary>{price}{fin}</details>'
    return (f'<article class="card" id="{k}-{c}"><header><b>{E(names.get(c, c))}</b><span class="meta">{c}</span><span class="bdg">{badges}</span></header>'
            f'{qwarn}<div class="chips">{chips}</div>{since0}{since}{why}{price}</article>')


def view_picks(day, text):
    J = lambda n: json.loads((day / n).read_text(encoding="utf-8")) if (day / n).exists() else {}
    pool, raw, det = J("pool.json"), {w: J(f"{w}.json") for w in ("claude", "gemini")}, J("detail.json")
    names, met, pools = pool.get("names", {}), pool.get("metrics", {}), pool.get("pools", {})
    sel = {w: {k: [p for p in raw[w].get(k, []) if isinstance(p, dict) and p.get("code") in pools.get(k, [])][:5] for k in CATS} for w in raw}
    first = first_pick(day.name)
    led = ledger()
    kosdaq_now = next((r["kosdaq"] for r in reversed(led) if r["date"] == day.name), None)
    led = [r for r in led if r["date"] <= day.name]
    nth = {}                                                  # 종목별 선정된 날 수(두 모델·모든 갈래 합쳐 하루 1번)
    for d, c in {(r["date"], r["code"]) for r in led}:
        nth[c] = nth.get(c, 0) + 1
    st, _ = day_status(led, day.name)
    chg, _ = changes(day.name, led)
    runs = sorted(d.parent.name for d in (SRC / "picks").glob("*/report.md"))
    i = runs.index(day.name) if day.name in runs else 0
    nb = " · ".join(f'<a href="report-{d}.html">{t}</a>' for d, t in ((runs[i - 1] if i else None, "← 이전 날"), (runs[i + 1] if i + 1 < len(runs) else None, "다음 날 →")) if d)
    body = hero(f"{dlab(day.name)} 후보", "Claude 와 Gemini 가 같은 후보군에서 갈래마다 5개씩 따로 고른 종목") + (f'<p class="meta">{nb}</p>' if nb else "")
    tabs, panes = "", ""
    warn = pool.get("warn", {})
    for i, (k, cname) in enumerate(CATS.items()):
        if k == "young" and k not in pools:                    # 갈래를 넣기 전 날짜
            continue
        a, b = [p["code"] for p in sel["claude"][k]], [p["code"] for p in sel["gemini"][k]]
        both = [c for c in a if c in b]
        codes = order_codes(dict.fromkeys(a + b), st, chg)
        cards = "".join(pick_card(c, k, sel, names, met, det, first, pool.get("prices", {}).get(c), kosdaq_now, nth.get(c, 0), warn.get(c), st.get(c)) for c in codes)
        tabs += (f'<button role="tab" id="t-{k}" aria-controls="p-{k}" aria-selected="{"true" if i == 0 else "false"}">'
                 f'{E(cname.split("(")[0])}<span class="tn">{len(codes)}종목</span></button>')
        panes += (f'<section role="tabpanel" id="p-{k}" aria-labelledby="t-{k}" class="tp"><h2 class="tph">{E(cname)}</h2>'
                  f'<p class="meta">{E(CAT_RULE.get(k, ""))}</p><div class="cards">{cards}</div></section>')
    body += f'<div class="tabs" role="tablist">{tabs}</div>{panes}' + dropped(led, day.name, names, pool.get("prices", {}), kosdaq_now, first)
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


CAT_RULE = {"unicorn": "후보군: 시총 1천억~5조 · 매출 성장 30%↑ · 2년 연평균 25%↑ · 업종당 5곳까지 · 금융업 제외",
            "tenbagger": "후보군: 시총 300억~5천억 · 매출 성장 20%↑ · 영업이익률 개선(흑자 또는 최근 분기 흑자) · 금융업 제외",
            "value": "후보군: PER 3~10 · PBR 1 이하 · ROE 8%↑ · 부채비율 150% 이하 · 흑자",
            "young": "후보군: 상장 5년 이내 · 매출 100억↑ · 매출 성장률+영업이익률 순 (12-23 시작)"}


def kind_name(p):
    return {"quick": "빠른 리포트", "aitas": "AITAS-EQ 전문가 토론", "tenbagger": "텐배거", "seeker": "주식찾기",
            "alpha": "알파 통찰"}.get(p, p or "")


def kind(stem):
    if stem.startswith("report-"):
        return "Claude vs Gemini"
    for k, v in (("-섹터-", "섹터"), ("-BTC", "비트코인"), ("-quick", "빠른 리포트"), ("-aitas", "AITAS-EQ"), ("-bullbear", "세 AI"), ("-us-tenbag", "명단"),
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
.evd{fill:var(--warn);stroke:var(--surface-1);stroke-width:2}.cat{font-size:15px;font-weight:700;color:var(--accent)}
.grp{padding:16px 14px 8px;border-bottom:1px solid var(--line);font-size:13px}.grp b{font-size:15px}.grp span{display:block;font-size:12px;color:var(--text-2)}
.sc{display:grid;grid-template-columns:72px 1fr 64px;gap:10px;align-items:center;padding:5px 0}.sc div{background:var(--surface-3);border-radius:4px;height:10px}.sc i{display:block;height:10px;border-radius:4px;background:var(--accent)}.sc b{text-align:right;font-variant-numeric:tabular-nums}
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
.tabs.dates{position:static}.tabs.dates button{flex:0 0 auto;min-width:76px}
.rnav{display:flex;gap:4px;align-items:center;margin:0 0 14px;border-bottom:1px solid var(--line)}.rnav a{color:var(--text-2);text-decoration:none;padding:10px 12px;min-height:44px;font-weight:600;border-bottom:2px solid transparent;white-space:nowrap}
.ws{border:0;border-top:1px solid var(--line);border-radius:0;background:none;margin:0;padding:0 14px}.ws:first-of-type{border-top:0}.ws summary{display:flex;justify-content:space-between;gap:12px;padding:10px 0;min-height:44px;list-style:none;cursor:pointer}.ws summary::-webkit-details-marker{display:none}.ws summary .n{text-align:right;white-space:nowrap}
.kv{display:flex;justify-content:space-between;gap:12px;padding:4px 0}.kv span{color:var(--text-2)}.kv b{font-weight:600;text-align:right}.kv b .meta{font-weight:400}.ws>a{display:inline-block;padding:10px 0 14px}
.rnav a:hover{color:var(--text-1)}.rnav a[aria-current=page]{color:var(--text-1);border-bottom-color:var(--accent)}.rnav a:first-child{padding-left:0;font-weight:400}
@media(max-width:480px){.rnav{gap:0}.rnav a{padding:10px 7px}.rnav a:first-child{padding-left:0}}
.pill.new{background:var(--accent);color:var(--bg)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start}.grid2 .panel{margin:0}
.pr{display:grid;grid-template-columns:minmax(0,1fr) auto 72px;gap:8px;align-items:center;min-height:44px;padding:6px 14px;border-bottom:1px solid var(--line);color:var(--text-1);text-decoration:none}
.pr:last-child{border-bottom:0}.pr:hover{background:var(--surface-2)}.pr b{font-weight:600;overflow-wrap:anywhere}.pr .pill{margin:0 0 0 6px;padding:1px 8px;font-size:11px}.pr .w{font-size:12px;color:var(--text-2);white-space:nowrap}.pr .v{text-align:right;font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}
.sumline{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:baseline;margin:0 0 10px}.sumline a{margin-left:auto;font-weight:600}.sumline a,.hero .meta a{display:inline-block;padding:10px 0}
.lvl th,.lvl td{padding-left:6px;padding-right:6px}.lvl td:first-child{white-space:normal;word-break:break-all}.rk td{vertical-align:middle;word-break:keep-all;overflow-wrap:anywhere}.rk .pill{margin:0}.card{scroll-margin-top:80px}
a:focus-visible,button:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.mon{margin:8px 0}.mon summary{cursor:pointer;padding:12px 14px;border:1px solid var(--line);background:var(--surface-1);border-radius:8px;font-weight:600;display:flex;gap:10px;align-items:center}.mon[open] summary{margin-bottom:6px}.dh{padding:8px 14px 2px;font-size:12px;color:var(--text-2)}
.tabs{display:flex;gap:6px;position:sticky;top:0;z-index:2;background:var(--bg);padding:8px 0;border-bottom:1px solid var(--line);margin:8px 0 12px}
.tabs{overflow-x:auto;scrollbar-width:none}.tabs button{flex:1 0 auto;white-space:nowrap;border:1px solid var(--line);background:var(--surface-1);color:var(--text-2);border-radius:8px;padding:8px 6px;cursor:pointer;font-weight:600}
.tabs button[aria-selected=true]{background:var(--surface-3);color:var(--text-1);border-color:var(--accent)}
@media(max-width:480px){.tabs:not(.dates){gap:2px}.tabs:not(.dates) button{padding:8px 2px}}   /* 종목 화면 탭 7개가 360px 폰에도 한 줄에 */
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
@media (max-width:760px){.rk th,.rk td{padding:7px 6px}.ax{font-size:17px}.lb,.vl{font-size:19px}.tiles{grid-template-columns:1fr 1fr}.duo,.trio,.swg,.cards,.grid2{grid-template-columns:1fr}.big{font-size:24px}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

JS = """
(function(){var tl=document.querySelector('.tabs'); if(!tl) return; var bs=[].slice.call(tl.querySelectorAll('[role=tab]'));
  function pick(b){bs.forEach(function(x){var on=x===b; x.setAttribute('aria-selected',on); x.tabIndex=on?0:-1;
    document.getElementById(x.getAttribute('aria-controls')).hidden=!on}); history.replaceState(null,'','#'+b.id.slice(2))}
  bs.forEach(function(b,i){b.addEventListener('click',function(){pick(b)}); b.addEventListener('keydown',function(e){
    var d=e.key==='ArrowRight'?1:e.key==='ArrowLeft'?-1:0; if(d){var n=bs[(i+d+bs.length)%bs.length]; n.focus(); pick(n)}})});
  function fromHash(){var t=document.getElementById(decodeURIComponent(location.hash.slice(1))), tp=t&&t.closest('[role=tabpanel]');
    if(tp){pick(document.getElementById(tp.getAttribute('aria-labelledby'))); t.scrollIntoView(); return}      /* #갈래-종목코드 → 그 탭을 열고 카드로 */
    pick(bs.find(function(b){return '#'+b.id.slice(2)===location.hash})||bs.find(function(b){return b.getAttribute('aria-selected')==='true'})||bs[0]);
    if(t) t.scrollIntoView()}      /* 탭 밖의 자리(#rank) */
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


NAV = (("index.html", "후보"), ("paper.html", "장부"), ("watch.html", "관찰"), ("industry-map.html", "산업지도"), ("reports.html", "리포트"))


def rnav(cur, up=""):
    return (f'<nav class="rnav" aria-label="리서치 메뉴"><a href="{up}../">← 대시보드</a>'
            + "".join(f'<a href="{up}{h}"{" aria-current=page" if h == cur else ""}>{t}</a>' for h, t in NAV) + "</nav>")


def page(title, body, depth, cur="reports.html"):
    up = "../" * depth
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{E(title)}</title><link rel="stylesheet" href="{up}../design/tokens.css"><style>{CSS}</style></head>'
            f'<body><main>{rnav(cur, up)}{body}<p class="note">조회·기록 전용 리서치 메모입니다. 매수·매도 권유가 아니며, 모델이 쓴 문장과 추정값은 검증되지 않았습니다.</p></main>'
            f'<script>{JS}</script></body></html>')


def view_us_tenbag(title, text, pages):
    """나스닥 텐배거형 명단 — 8칸짜리 표는 폰에서 메모가 안 보여 종목마다 접는 줄로 바꾼다. 나머지 글은 그대로."""
    def cards(m):
        out = ""
        for ln in m[0].strip().splitlines()[2:]:
            t, name, cap, grow, q, opm, money, memo = (c.strip() for c in ln.strip("|").split("|"))
            fin = (f"{float(x) * 100:,.0f}만 달러" if x != "-" else "모름" for x in money.split(" / "))
            out += (f'<details class="ws"><summary><span><b>{E(name)}</b> <span class="meta">{E(t)}</span><br><span class="meta">{E(memo)}</span></span>'
                    f'<span class="n">{E(grow)}<br><span class="meta">{E(cap)}억 달러</span></span></summary>'
                    + "".join(f'<div class="kv"><span>{k}</span><b>{E(v)}</b></div>' for k, v in zip(
                        ("최근 분기 매출", "영업이익률(작년 → 최근 1년)", "영업이익(1년)", "순이익(1년)", "영업으로 번 현금(1년)"), (q, opm.replace(" → ", "% → ") + "%", *fin)))
                    + (f'<a href="{E(pages[t])}">세 AI 의견 보기</a>' if t in pages else "") + "</details>")
        return f'<section class="panel">{out}</section>\n'
    parts = re.split(r"((?:^\|.*\n)+)", text, flags=re.M)
    return hero(title, "종목 오른쪽 숫자 = 올해 누적 매출 증가율과 시가총액 · 누르면 자세히") + "".join(cards([p]) if p.startswith("|") else md(p) for p in parts if p.strip())


def home_reviews(items):
    """대시보드 첫 화면 '세 AI 검토' 칸 — 종목마다 가장 최근 것 하나, 유형별."""
    last = {x[4]["code"]: x for x in sorted(items, key=lambda x: x[0]) if x[4].get("kind") == "bullbear"}
    by = {}
    for x in sorted(last.values(), key=lambda x: x[4]["name"]):
        st = [a["stance"] for a in x[4]["ai"].values()]
        by.setdefault(style_of(x[4])[0], []).append({"name": x[4]["name"], "us": x[4].get("cur") == "USD", "h": x[3], "st": " · ".join(f"{k} {st.count(k)}" for k in STANCE if k in st)})
    return {"date": max((x[0] for x in last.values()), default=None), "groups": [{"n": k, "items": v} for k, v in sorted(by.items(), key=lambda kv: (kv[0] != "텐배거형", kv[0] == "기준 미달", -len(kv[1])))],
            "lists": [{"t": x[2].split(" — ")[0], "h": x[3]} for x in sorted(items, key=lambda x: x[0])[::-1] if x[1] == "명단"][:1]}


def render(src, stem, data=None, day=None, pages=None):
    text = src.read_text(encoding="utf-8")
    title = text.partition("\n")[0].lstrip("# ").strip() or stem
    rest = text.partition("\n")[2]
    if day is not None:
        body = view_picks(day, rest)
    elif data and data.get("kind") in ("company", "sector", "btc", "bullbear"):
        body = {"company": view_company, "sector": view_sector, "btc": view_btc, "bullbear": view_bullbear}[data["kind"]](data, rest)
    elif stem.endswith("-us-tenbag"):
        body = view_us_tenbag(title, rest, pages or {})
    else:                                   # 구조화 자료가 없는 옛 리포트 — 글만
        body = hero(title, kind(stem)) + full_report(rest).replace("<details>", "<details open>", 1)
    return title, page(title, body, 1, "index.html" if day is not None else "reports.html")


WK = "월화수목금토일"
RECENT = 10                                                   # 첫 화면에 종목까지 싣는 실행일 수 — 그 전 날짜는 상세 페이지 링크만


def dlab(day):
    return f"{day[5:7]}.{day[8:10]}({WK[dt.date.fromisoformat(day).weekday()]})"


def by_month(days, inner, unit="일"):
    """지난 날짜를 달별로 접는다."""
    return "".join(f'<details class="mon"><summary>{m[:4]}.{m[5:]}<span class="tn">{sum(d[:7] == m for d in days)}{unit}</span></summary>'
                   f'<div class="panel list">{"".join(inner(d) for d in days if d[:7] == m)}</div></details>' for m in sorted({d[:7] for d in days}, reverse=True))


def day_pane(day, led, names):
    """그날 뽑힌 종목 — 갈래마다 새로 뽑힌 것부터."""
    st, out = day_status(led, day)
    chg, prev = changes(day, led)
    rows = [r for r in led if r["date"] == day]
    old = {r["cat"] for r in led if r["date"] < day}
    href = f"r/report-{day}.html"
    boxes = ""
    for k, cname in CATS.items():
        who = {}
        for r in rows:
            if r["cat"] == k:
                who.setdefault(r["code"], set()).add(r["who"])
        if not who:
            continue
        li = "".join(f'<a class="pr" href="{href}#{k}-{c}"><b>{E(names.get(c) or c)}{ST_PILL.get(st[c], "")}</b>'
                     f'<span class="w">{"둘 다" if len(who[c]) == 2 else "Claude" if "claude" in who[c] else "Gemini"}</span>'
                     f'<span class="v {dcls(chg.get(c))}">{signed(chg.get(c), 1)}</span></a>' for c in order_codes(who, st, chg))
        note = "이날 시작한 갈래" if prev and k not in old else f"{dlab(prev)[:5]} 대비" if prev else ""
        boxes += f'<section class="panel"><h2>{E(cname)}<span class="pm">{note}</span></h2>{li}</section>'
    n = lambda *x: sum(v in x for v in st.values())
    head = ("".join(f"<span>{t} <b>{v}</b></span>" for t, v in (("새로 뽑힘", n("new")), ("다시 뽑힘", n("back")), ("계속", n("keep")), ("빠짐", len(out))) if v)
            if prev else f"<span>첫 실행일 · {len(st)}종목</span>")
    gone = f'<p class="meta">빠진 종목 · {E(", ".join(names.get(c) or c for c in out))}</p>' if out else ""
    return f'<div class="sumline">{head}<a href="{href}">고른 이유 보기 →</a></div><div class="grid2">{boxes}</div>{gone}'


def rank_panel(led, prices, kosdaq_now, names, text, top=10):
    rk = ranking(led, prices, kosdaq_now)
    if not rk:
        return ""
    last, total = max(r["date"] for r in led), len({r["date"] for r in led})
    row = lambda x: (f'<tr><td class="n">{x["rank"]}</td><td><b>{E(names.get(x["code"]) or x["code"])}</b>'
                     f'{"" if x["last"] == last else " <span class=pill>지금은 빠짐</span>"}<br><span class="meta">{E(", ".join(CATS[k].split("(")[0] for k in x["cats"]))}</span></td>'
                     f'<td class="n">{x["days"]}일</td><td class="n">{x["both"]}일</td><td class="n {dcls(x["ex"])}">{signed(x["ex"], 1, "%p")}</td></tr>')
    tbl = lambda xs: ('<div class="tw rk"><table><thead><tr><th class="n">순위</th><th>종목</th><th class="n">뽑힌 날</th><th class="n">둘 다</th><th class="n">코스닥 대비</th></tr></thead><tbody>'
                      + "".join(map(row, xs)) + "</tbody></table></div>")
    avg = re.search(r"^모델별 평균 코스닥 대비: (.+)$", text, re.M)
    return ('<h2 id="rank">지금까지 가장 많이 뽑힌 종목</h2>'
            f'<p class="meta">{total}번 실행 · 코스닥 대비는 처음 뽑힌 날부터 {dlab(last)[:5]}까지</p>'
            '<p class="meta">Claude 는 12.23까지 전날 선택을 이어 갔고(이후 매일 새로 고름) 재무 자료도 거의 그대로라, 자주 뽑혔다고 더 확실한 종목은 아닙니다.</p>'
            + tbl(rk[:top]) + (f'<details><summary>나머지 {len(rk) - top}종목</summary>{tbl(rk[top:])}</details>' if len(rk) > top else "")
            + (f'<p class="meta">모델별 평균(신생기업 제외) · {E(avg.group(1).replace("claude", "Claude").replace("gemini", "Gemini"))}</p>' if avg else ""))


def date_tabs(days, sub, pane, cls=""):
    tabs = "".join(f'<button role="tab" id="t-{d}" aria-controls="p-{d}" aria-selected="{"true" if i == 0 else "false"}">{dlab(d)}<span class="tn">{sub(d)}</span></button>'
                   for i, d in enumerate(days))
    return (f'<div class="tabs dates" role="tablist" aria-label="날짜">{tabs}</div>'
            + "".join(f'<section role="tabpanel" id="p-{d}" aria-labelledby="t-{d}" class="tp {cls}">{pane(d)}</section>' for d in days))


def build_home(days):
    """후보: 날짜별 선정이 먼저, 누적 순위가 그다음."""
    led = [r for r in ledger() if r["date"] in days]
    body = '<header class="hero"><h1>후보</h1><div class="meta">평일 16:43 이후 Claude 와 Gemini 가 같은 후보군에서 따로 고릅니다 · <a href="#rank">누적 순위 ↓</a></div></header>'
    if not led:
        return page("리서치 — 후보", body + '<p class="meta">아직 없음</p>', 0, "index.html")
    pool = json.loads((SRC / "picks" / days[0] / "pool.json").read_text(encoding="utf-8"))
    names = {r["code"]: r["name"] for r in led}
    kos = next((r["kosdaq"] for r in led if r["date"] == days[0]), None)

    def sub(d):
        st, _ = day_status(led, d)
        v = list(st.values())
        return " · ".join(f"{t} {v.count(k)}" for k, t in (("new", "새로"), ("back", "다시")) if k in v) or f"{len(v)}종목"
    body += date_tabs(days[:RECENT], sub, lambda d: day_pane(d, led, names))
    body += rank_panel(led, pool.get("prices", {}), kos, names, (SRC / "picks" / days[0] / "report.md").read_text(encoding="utf-8"))
    if days[RECENT:]:
        body += "<h2>지난 날짜</h2>" + by_month(days[RECENT:], lambda d: f'<a class="row li" href="r/report-{d}.html"><b>{dlab(d)}</b></a>')
    return page("리서치 — 후보", body, 0, "index.html")


def day_new(led, day):
    """대시보드 '하루' 화면용 — 그날 새로·다시 뽑힌 종목(첫날은 전부). 순수 함수."""
    st, out = day_status(led, day)
    by = {}
    for r in led:
        if r["date"] == day and st[r["code"]] != "keep":
            x = by.setdefault(r["code"], {"code": r["code"], "name": r.get("name") or r["code"], "cat": r["cat"], "st": st[r["code"]], "who": []})
            if r["who"] not in x["who"]:
                x["who"].append(r["who"])
    return {"picks": [by[c] for c in order_codes(by, st, {})], "keep": sum(v == "keep" for v in st.values()), "out": len(out)}


def build_reports(items):
    order = {"섹터": 1, "비트코인": 2}

    def row(d, k, t, h, dd):
        pill = f'<span class="pill {STANCE.get(dd["stance"], "")}">{E(dd["stance"])}</span>' if dd.get("stance") else ""
        if dd.get("kind") == "bullbear":
            st = [a["stance"] for a in dd["ai"].values()]
            return (f'<a class="row li" href="{E(h)}"><b>{E(dd["name"])}</b>{"<span class=tag>나스닥</span>" if dd.get("cur") == "USD" else ""}<span class="tag">PER {E(dd["infos"].get("PER", "-"))}</span>'
                    f'<span class="tag">{" · ".join(f"{x} {st.count(x)}" for x in STANCE if x in st)}</span></a>')
        name = dd.get("name") or ("비트코인" if k == "비트코인" else t.split(" — ")[0])
        return f'<a class="row li" href="{E(h)}"><span class="kd">{E(k)}</span><b>{E(name)}</b>{pill}</a>'
    days = sorted({i[0] for i in items}, reverse=True)
    of = lambda d: sorted((i for i in items if i[0] == d), key=lambda x: (order.get(x[1], 0), x[2]))

    def rows(d):
        out, by = "".join(row(*x) for x in of(d) if x[4].get("kind") != "bullbear"), {}
        for x in of(d):
            if x[4].get("kind") == "bullbear":
                by.setdefault(style_of(x[4])[:2], []).append(x)
        for (st, desc), xs in sorted(by.items(), key=lambda kv: (kv[0][0] == "기준 미달", -len(kv[1]))):
            out += f'<div class="grp"><b>{E(st)}</b> {len(xs)}곳<span>{E(desc)} · 세 AI 의견</span></div>' + "".join(row(*x) for x in xs)
        return out
    body = '<header class="hero"><h1>리포트</h1><div class="meta">요청할 때 만든 종목·섹터·비트코인 리포트</div></header>'
    body += date_tabs(days[:RECENT], lambda d: f"{len(of(d))}건", rows, "panel list") if days else '<p class="meta">아직 없음</p>'
    if days[RECENT:]:
        body += "<h2>지난 날짜</h2>" + by_month(days[RECENT:], lambda d: f'<div class="dh">{dlab(d)}</div>{rows(d)}')
    return page("리서치 — 리포트", body, 0, "reports.html")


def won(v):
    return "-" if v is None else f"{v:,.0f}"


def paper_summary(st):
    """폰 매매 페이지 '가상 장부' 칸이 읽는 요약(docs/research/paper.json). 수익률 %, 비용 뺀 값. 시작 전이면 books 는 비고 next 만 있다."""
    pct = lambda a, b=1.0: round((a / b - 1) * 100, 2)
    out = {"asOf": st.get("asOf"), "cats": {k: CATS[k].split("(")[0] for k in CATS if k != "young"}, "books": [], "bench": [], "next": []}
    if st["months"]:
        m = st["months"][-1]
        out.update(start=st["months"][0]["entry"], entry=m["entry"], day=m["days"][-1])
        for key, b in m["books"].items():
            cat, who = key.rsplit("-", 1)
            out["books"].append({"cat": cat, "who": who, "total": pct(b["nav"][-1]), "month": pct(b["nav"][-1], b["start"]), "totalX": pct(b["navX"][-1]),
                                 "legs": [] if who == "rule" else [{"n": l["name"], "px": l["px"], "r": pct(l["r"]) if l["filled"] else None, "hit": l["hit"]} for l in b["legs"]]})
        out["bench"] = [{"n": n, "total": pct(m["bench"][k]["nav"][-1]), "month": pct(m["bench"][k]["nav"][-1], m["bench"][k]["start"])} for k, n in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥"))]
    else:
        out["next"] = [{"cat": k.rsplit("-", 1)[0], "who": k.rsplit("-", 1)[1], "names": [l["name"] for l in b["legs"]]} for k, b in st["next"].items()]
    return out


def build_paper():
    """가상 장부 9개(scripts/picks_paper.py) — 성적 → 지금 보유 → 최근 선택의 손절·목표."""
    f = SRC / "picks" / "paper.json"
    st = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"months": [], "next": {}}
    names = {"claude": "Claude 5종목", "gemini": "Gemini 5종목", "rule": "규칙 후보 25종목"}
    ms, core = st["months"], [k for k in CATS if k != "young"]
    body = hero("가상 장부", "갈래마다 1,000만 원씩, 매월 첫 거래일 시가에 바꿔 한 달 보유합니다. 주문은 하지 않습니다.")
    pct = lambda a, b=1.0: (a / b - 1) * 100
    td = lambda v: f'<td class="n {dcls(v)}">{signed(v, 1)}</td>'
    if not ms:
        body += '<p>2027년 1월 첫 거래일 시가에 시작합니다. 아래는 가장 최근 선택과 규칙으로 계산한 손절·목표입니다.</p>'
    else:
        m = ms[-1]
        rows = ""
        for k in core:
            rows += f'<tr><th colspan="4">{E(CATS[k])}</th></tr>'
            for w, n in names.items():
                b = m["books"][f"{k}-{w}"]
                rows += f'<tr><td>{n}</td>{td(pct(b["nav"][-1]))}{td(pct(b["nav"][-1], b["start"]))}{td(pct(b["navX"][-1]))}</tr>'
        rows += '<tr><th colspan="4">지수</th></tr>' + "".join(
            f'<tr><td>{n}</td>{td(pct(m["bench"][k]["nav"][-1]))}{td(pct(m["bench"][k]["nav"][-1], m["bench"][k]["start"]))}<td class="n">-</td></tr>'
            for k, n in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")))
        body += (f'<h2>성적</h2><p class="meta">{ms[0]["entry"]} 시작 · {dlab(m["days"][-1])} 종가 · 비용 뺀 값</p>'
                 '<div class="tw rk"><table><thead><tr><th>장부</th><th class="n">누적</th><th class="n">이번 달</th><th class="n">손절·목표 적용</th></tr></thead><tbody>'
                 + rows + '</tbody></table></div><p class="meta">12개월이 모이면 AI 가 고른 5종목이 규칙 후보 25종목보다 나은지 한 번 판정합니다.</p><h2>지금 보유</h2>')
        for k in core:
            for w in ("claude", "gemini"):
                b = m["books"][f"{k}-{w}"]
                rows = "".join(
                    f'<tr><td>{E(l["name"])}' + (f'<br><span class="w">{dlab(l["hit"][0])[:5]} {l["hit"][1]} 닿음</span>' if l["hit"] else "" if l["filled"] else '<br><span class="w">거래 없음, 현금</span>')
                    + f'</td><td class="n">{won(l["px"])}</td>{td(pct(l["r"]))}<td class="n">{won(l["stopR"] and l["px"] * l["stopR"])}</td><td class="n">{won(l["targetR"] and l["px"] * l["targetR"])}</td></tr>' for l in b["legs"])
                body += f'<details><summary>{E(CATS[k].split("(")[0])} · {names[w]}</summary>{LEVEL_HEAD.format("산 값", "수익")}{rows}</tbody></table></div></details>'
        body += "<h2>최근 선택의 손절·목표</h2>"
    for k in core:
        legs = {}
        for w in ("claude", "gemini"):
            for l in st["next"].get(f"{k}-{w}", {}).get("legs", []):
                legs.setdefault(l["code"], (l, []))[1].append(w.capitalize())
        rows = "".join(f'<tr><td>{E(l["name"])}</td><td class="n">{won(l["px"])}</td><td class="n">{"둘 다" if len(w) == 2 else w[0]}</td><td class="n">{won(l["stop"])}</td><td class="n">{won(l["target"])}</td></tr>'
                       for l, w in sorted(legs.values(), key=lambda x: -len(x[1])))
        if rows:
            body += f'<h3>{E(CATS[k])}</h3>{LEVEL_HEAD.format("종가", "고른 쪽")}{rows}</tbody></table></div>'
    body += ('<p class="meta">손절 = 가격 − 하루 평균 변동폭(ATR 14일)의 3배, 목표 = 가격 + 손절폭의 1.5배. 회사 가치로 구한 목표가가 아니라 가격 흔들림으로 계산한 값입니다.'
             + (f' {dlab(st["asOf"])} 종가 기준.' if st.get("asOf") else "") + '</p>')
    return page("리서치 — 가상 장부", body, 0, "paper.html")


def build_watch():
    """관찰 목록(scripts/picks_watch.py) — 종목마다 접힌 한 줄, 펼치면 자료."""
    f = SRC / "picks" / "watch.json"
    j = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"items": []}
    its = j["items"]
    body = hero("관찰 종목", f"장부 종목과 AI 가 이틀 이상 또는 둘 다 고른 종목 {len(its)}개" + (f" · {dlab(j['asOf'])} 종가" if its else ""))
    qty = lambda v: "-" if v is None else f"{v:+,.0f}주"
    kv = lambda *x: "".join(f'<div class="kv"><span>{k}</span><b>{v}</b></div>' for k, v in x)

    def card(x):
        why = " · ".join(t for t in (f"{x['days']}일 나옴" if x.get("days") else "", "둘 다 고름" if x.get("both") else "") if t)
        fin = "".join(f'<tr><td>{E(y["y"])}{" 추정" if y["est"] else ""}</td><td class="n">{won(y["sales"])}</td><td class="n">{won(y["op"])}</td></tr>' for y in x["fin"])
        return (f'<details class="ws"><summary><span><b>{E(x["name"])}</b><br><span class="meta">{E(why or "장부 종목")}</span></span>'
                f'<span class="n">{won(x["close"])}<br><span class="{dcls(x["d1"])}">{signed(x["d1"], 1)}</span></span></summary>'
                + kv(("잠정 손절", won(x["stop"])), ("잠정 목표", won(x["target"])), ("기준가", f"{won(x['px'])} <span class=meta>{dlab(x['at'])[:5]}</span>"), ("한 달", signed(x["d20"], 1)),
                     ("시가총액", E(x["mcap"] or "-")), ("PER / PBR", E(f"{x['per'] or '-'} / {x['pbr'] or '-'}")), ("52주", f"{won(x['lo52'])} ~ {won(x['hi52'])}"),
                     ("외국인 5일", qty(x["foreign5"])), ("기관 5일", qty(x["inst5"])))
                + (f'<div class="tw"><table><thead><tr><th>억 원</th><th class="n">매출</th><th class="n">영업이익</th></tr></thead><tbody>{fin}</tbody></table></div>' if fin else "")
                + f'<a class="meta" href="https://m.stock.naver.com/domestic/stock/{E(x["code"])}/total">네이버 증권에서 보기</a></details>')
    for g, t in (("book", "장부 종목"), ("ai", "AI 가 반복해 고른 종목")):
        xs = [x for x in its if x["src"] == g]
        if xs:
            body += f'<h2>{t} <span class="meta">{len(xs)}개</span></h2><section class="panel">{"".join(map(card, xs))}</section>'
    if not its:
        body += '<p class="meta">아직 없음</p>'
    return page("리서치 — 관찰 종목", body, 0, "watch.html")


LEVEL_HEAD = '<div class="tw rk lvl"><table><thead><tr><th>종목</th><th class="n">{}</th><th class="n">{}</th><th class="n">손절</th><th class="n">목표</th></tr></thead><tbody>'


def build():
    (OUT / "r").mkdir(parents=True, exist_ok=True)
    items = []
    pages = {json.loads(p.read_text(encoding="utf-8"))["code"]: f"{p.stem}.html" for p in sorted(DATA.glob("*-bullbear.json"))}      # 종목 → 가장 최근 세 AI 화면
    for src in sorted(SRC.glob("20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]-*.md")):
        dp = DATA / f"{src.stem}.json"
        data = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else None
        title, doc = render(src, src.stem, data, pages=pages)
        (OUT / "r" / f"{src.stem}.html").write_text(doc, encoding="utf-8")
        items.append((src.stem[:10], kind(src.stem), title, f"r/{src.stem}.html", data or {}))
    days = []
    for src in sorted((SRC / "picks").glob("*/report.md"), reverse=True):
        stem = f"report-{src.parent.name}"
        (OUT / "r" / f"{stem}.html").write_text(render(src, stem, day=src.parent)[1], encoding="utf-8")
        days.append(src.parent.name)
    (OUT / "index.html").write_text(build_home(days), encoding="utf-8")
    led = ledger()
    (OUT / "days.json").write_text(json.dumps({"cats": {k: v.split("(")[0] for k, v in CATS.items()}, "days": {d: day_new(led, d) for d in days}},
                                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (OUT / "reviews.json").write_text(json.dumps(home_reviews(items), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    (OUT / "reports.html").write_text(build_reports(items), encoding="utf-8")
    (OUT / "paper.html").write_text(build_paper(), encoding="utf-8")
    pf = SRC / "picks" / "paper.json"
    if pf.exists():
        (OUT / "paper.json").write_text(json.dumps(paper_summary(json.loads(pf.read_text(encoding="utf-8"))), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    (OUT / "watch.html").write_text(build_watch(), encoding="utf-8")
    print(OUT, "후보", len(days), "일 · 리포트", len(items), "개")


def selftest():
    h = md("# 제목\n\n| a | b |\n|---|---|\n| 1 | **2** |\n\n- 하나\n  - 둘\n\n본문 https://x.y/z 끝")
    assert "<h2>제목</h2>" in h and "<td><strong>2</strong></td>" in h and 'margin-left:16px' in h, h
    assert '<a href="https://x.y/z"' in h and "---" not in h
    assert inline("<b>") == "&lt;b&gt;"                      # 모델 출력의 태그는 글자로만
    assert num("-1,530원") == -1530 and num("+315,039") == 315039 and num(None) is None
    assert nice_ticks(0, 100) == [0, 25, 50, 75, 100] and nice_ticks(-0.5, 2.1)[0] <= 0
    leg = {"name": "가", "px": 100, "r": 1.1, "filled": True, "hit": None}
    ps = paper_summary({"asOf": "d", "next": {}, "months": [{"entry": "a", "days": ["a"]}, {"entry": "b", "days": ["b", "c"], "bench": {k: {"start": 1.0, "nav": [1.0, 1.02]} for k in ("KOSPI", "KOSDAQ")},
                        "books": {"value-claude": {"start": 1.1, "nav": [1.1, 1.21], "navX": [1.0, .95], "legs": [leg, {**leg, "filled": False}]}, "value-rule": {"start": 1.0, "nav": [.9], "navX": [.9], "legs": [leg]}}}]})
    assert ps["start"] == "a" and ps["day"] == "c" and ps["books"][0] == {"cat": "value", "who": "claude", "total": 21.0, "month": 10.0, "totalX": -5.0, "legs": [
        {"n": "가", "px": 100, "r": 10.0, "hit": None}, {"n": "가", "px": 100, "r": None, "hit": None}]} and ps["books"][1]["legs"] == [] and ps["bench"][0]["total"] == 2.0, ps
    assert paper_summary({"months": [], "next": {"value-claude": {"legs": [leg]}}})["next"] == [{"cat": "value", "who": "claude", "names": ["가"]}]
    assert filing_panels({}) == earnings_panel({}) == "" and filing_panels({"filing": {"items": []}}) == ""
    fp = filing_panels({"filing": {"report": "r", "date": "d", "stale": True, "items": [{"section": "E_위험", "claim": "<x>", "stage": None, "quote": "q"}]}})
    assert "&lt;x&gt;" in fp and "낡았을" in fp and "성장 동력" not in fp
    assert valuation_panels({}) == "" and "계산 불가 — &lt;적자&gt;" in valuation_panels({"valuation": {"why": "<적자>"}})
    assert signed(-3.21) == "▼ 3.2%" and signed(0) == "― 0.0%"
    assert "rect" in bar_chart([("a", 5, False), ("b", -3, True), ("c", None, False)]) and "자료 없음" in bar_chart([("a", 1, False), ("c", None, False)])
    assert hbars([("x", None)]) == "" and range_bar(1, 1, 1) == "" and line_chart([("a", 1)]) == ""
    q = {"heads": ["2025.09", "2026.06", "2026.09", "2026.12(추정)"], "매출액": [888, 1, 697, 9], "영업이익": [198, 1, 93, -9], "당기순이익": [66, 1, -5, 9]}
    assert quarter_warn(q) == "2026.09 실적 악화 · 매출 -22% · 영업이익 -53% · 당기순이익 적자 전환", quarter_warn(q)
    assert quarter_warn({**q, "매출액": [1, 1, 2, 0], "영업이익": [1, 1, 2, 0], "당기순이익": [1, 1, 2, 0]}) is None and quarter_warn(None) is None
    w = warn_list({"1": -30.0}, {"1": "<가>"})
    assert "1개 기업" in w and "&lt;가&gt;" in w and warn_list({}, {}) == ""
    L = lambda d, w, k, c, p=100: {"date": d, "who": w, "cat": k, "code": c, "price": p, "kosdaq": 100}
    led = [L("1", "claude", "value", "A"), L("1", "gemini", "value", "A"), L("1", "claude", "value", "B"), L("2", "claude", "value", "A", 120),
           L("2", "claude", "value", "C"), L("3", "claude", "value", "B"), L("3", "claude", "value", "D"), L("3", "claude", "young", "E"), L("3", "gemini", "value", "C"), L("3", "claude", "young", "C")]
    assert day_status(led, "3") == ({"B": "back", "D": "new", "E": "first", "C": "keep"}, ["A"]), day_status(led, "3")
    assert set(day_status(led, "1")[0].values()) == {"first"} and day_status(led, "1")[1] == []      # 첫날은 전부 새 종목이라고 하지 않는다
    assert order_codes("CEBD", day_status(led, "3")[0], {}) == ["D", "B", "E", "C"]
    dn = day_new(led, "3")
    assert [(x["code"], x["st"]) for x in dn["picks"]] == [("D", "new"), ("B", "back"), ("E", "first")] and (dn["keep"], dn["out"]) == (1, 1), dn
    rk = ranking(led, {"A": 110, "B": 90, "C": 130}, 105)
    assert [(x["code"], x["rank"]) for x in rk[:4]] == [("A", 1), ("C", 2), ("B", 2), ("D", 4)] and abs(rk[0]["ex"] - 5) < 1e-9 and rk[3]["ex"] is None, rk
    assert eok("1조 5,350억") == 15350 and eok("866억") == 866 and eok("-") is None
    mk = lambda cap, rev, opm, st: {"infos": {"시총": cap}, "ctx": {"watch": {"status": st}}, "annual": {"heads": ["2024.12.", "2025.12.", "2026.12.(추정)"], "rows": {"매출액": [*rev, "999"], "영업이익률": [*opm, "99"]}}}
    assert style_of(mk("900억", ("100", "130"), ("5", "6"), "통과"))[0] == "가치투자형 · 텐배거 조건도 충족" and style_of(mk("900억", ("100", "110"), ("5", "6"), "통과"))[0] == "가치투자형"
    row = "| 기호 | 이름 | a | b | c | d | e | f |\n|---|---|---|---|---|---|---|---|\n| AAA | 가회사 | 1.9 | +152% | +83% | 11.6 → 31.0 | 15.2 / - / 19.2 | 메모 |\n"
    h = view_us_tenbag("t", "## 머리\n\n" + row + "\n끝", {"AAA": "x.html"})
    assert "11.6% → 31.0%" in h and "모름" in h and "1,920만 달러" in h and 'href="x.html"' in h and "끝" in h and "세 AI" not in view_us_tenbag("t", row, {})
    assert style_of(mk("900억", ("100", "101"), ("-5", "-4"), None) | {"tenbag": {"growth": 40, "opm": 2, "opm_prev": -4, "q_op": 1}})[0] == "텐배거형"
    assert style_of(mk("900억", ("100", "130"), ("5", "6"), "탈락"))[0] == "텐배거형" and style_of(mk("9조", ("100", "130"), ("5", "-"), None))[0] == "기준 미달"
    assert "<title>공시</title>" in line_chart([("a", 1), ("b", 2), ("c", 3)], marks={1: "공시"}) and level_chart([("a", None, 3)], 2) == ""
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    selftest() if ap.parse_args().selftest else build()
