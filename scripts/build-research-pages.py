"""research/company-reports 의 리포트(.md)를 웹페이지로 — docs/research/ (GitHub Pages 가 그대로 배포한다).

  python scripts/build-research-pages.py
  python scripts/build-research-pages.py --selftest

- 목록: docs/research/index.html (매일 Claude vs Gemini 비교 · 종목·섹터·BTC 리포트, 최신 순)
- 각 리포트: docs/research/r/<파일 이름>.html. '## 부록:' 아래(모델이 본 원자료)는 접힌 칸으로 보여준다.
- 디자인 토큰은 docs/design/tokens.css 를 그대로 쓴다. 마크다운 변환은 리포트에 나오는 문법(제목·표·목록·굵게·링크)만 — 의존성 없음.
"""
from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "research" / "company-reports"
OUT = ROOT / "docs" / "research"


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
            n = min(len(m.group(1)) + 1, 6)              # 문서 제목(h1)은 페이지가 쓴다 — 한 단계씩 내린다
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


CSS = """
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text-1);font:400 var(--fs-body,13px)/1.6 var(--font);}
button,input{font:inherit}main{max-width:980px;margin:0 auto;padding:var(--s-5,24px) var(--s-4,16px) 64px}
header.top{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:16px}
header.top h1{font-size:var(--fs-page,20px);font-weight:700;margin:0}.meta{color:var(--text-2);font-size:var(--fs-meta,12px)}
a{color:var(--accent)}h2{font-size:16px;font-weight:700;margin:28px 0 8px}h3{font-size:14px;font-weight:600;margin:20px 0 6px}
h4,h5,h6{font-size:13px;font-weight:600;margin:16px 0 4px}p{margin:6px 0}ul{margin:6px 0;padding-left:18px}li{margin:2px 0}
.tw{overflow-x:auto;margin:8px 0;border:1px solid var(--line);border-radius:var(--r-md,8px);background:var(--surface-1)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:12.5px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--text-2);font-weight:600;background:var(--surface-2)}
tr:last-child td{border-bottom:0}hr{border:0;border-top:1px solid var(--line);margin:20px 0}code{font-family:var(--font-mono);font-size:12px}
details{margin-top:28px;border:1px solid var(--line);border-radius:var(--r-md,8px);background:var(--surface-1);padding:4px 14px}
details>summary{cursor:pointer;font-weight:600;padding:10px 0}details[open]>summary{border-bottom:1px solid var(--line);margin-bottom:8px}
.panel{border:1px solid var(--line);border-radius:var(--r-md,8px);background:var(--surface-1);margin:12px 0}
.panel h2{margin:0;padding:12px 14px;border-bottom:1px solid var(--line);font-size:13px}
.row{display:flex;justify-content:space-between;gap:12px;padding:10px 14px;border-bottom:1px solid var(--line);text-decoration:none;color:var(--text-1)}
.row:last-child{border-bottom:0}.row:hover{background:var(--surface-2)}.tag{color:var(--text-2);font-size:12px;white-space:nowrap}
.note{color:var(--text-2);font-size:12px;margin-top:20px}
"""


def page(title, body, depth):
    up = "../" * depth
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}</title><link rel="stylesheet" href="{up}../design/tokens.css"><style>{CSS}</style></head>'
            f'<body><main>{body}<p class="note">조회·기록 전용 리서치 메모입니다. 매수·매도 권유가 아니며, 모델이 쓴 문장과 추정값은 검증되지 않았습니다.</p></main></body></html>')


def kind(stem):
    if stem.startswith("report-"):
        return "Claude vs Gemini"
    for k, v in (("-섹터-", "섹터"), ("-BTC", "비트코인"), ("-quick", "빠른 리포트"), ("-aitas", "AITAS-EQ"),
                 ("-tenbagger", "텐배거"), ("-seeker", "주식찾기"), ("-alpha", "알파")):
        if k in stem:
            return v
    return "리포트"


def render(src, stem):
    text = src.read_text(encoding="utf-8")
    first, _, rest = text.partition("\n")
    title = first.lstrip("# ").strip() or stem
    main, sep, appx = rest.partition("\n## 부록:")
    body = f'<header class="top"><h1>{inline(title)}</h1><span class="meta">{kind(stem)} · <a href="../index.html">목록</a></span></header>' + md(main)
    if sep:
        head, _, tail = appx.partition("\n")
        body += f"<details><summary>부록:{inline(head)}</summary>{md(tail)}</details>"
    return title, page(title, body, 1)


def build():
    (OUT / "r").mkdir(parents=True, exist_ok=True)
    items = []
    for src in sorted(SRC.glob("*.md")):
        stem = src.stem
        title, doc = render(src, stem)
        (OUT / "r" / f"{stem}.html").write_text(doc, encoding="utf-8")
        items.append((stem[:10], kind(stem), title, f"r/{stem}.html"))
    for src in sorted((SRC / "picks").glob("*/report.md")):
        stem = f"report-{src.parent.name}"
        title, doc = render(src, stem)
        (OUT / "r" / f"{stem}.html").write_text(doc, encoding="utf-8")
        items.append((src.parent.name, kind(stem), title, f"r/{stem}.html"))
    rows = lambda xs: "".join(f'<a class="row" href="{html.escape(h)}"><span>{inline(t)}</span><span class="tag">{k} · {d}</span></a>'
                              for d, k, t, h in sorted(xs, key=lambda x: x[0], reverse=True))
    daily = [i for i in items if i[1] == "Claude vs Gemini"]
    rest = [i for i in items if i[1] != "Claude vs Gemini"]
    body = ('<header class="top"><h1>리서치 리포트</h1><span class="meta">Gemini 리포트 · 매일 Claude vs Gemini 후보 비교 · 원자료는 각 리포트 끝 부록</span></header>'
            f'<section class="panel"><h2>매일 후보 비교 (유니콘·텐배거·가치)</h2>{rows(daily) or "<p class=row>아직 없음</p>"}</section>'
            f'<section class="panel"><h2>종목 · 섹터 · 비트코인 리포트</h2>{rows(rest) or "<p class=row>아직 없음</p>"}</section>')
    (OUT / "index.html").write_text(page("리서치 리포트", body, 0).replace('href="../design/', 'href="../design/'), encoding="utf-8")
    print(OUT / "index.html", len(items), "개")


def selftest():
    h = md("# 제목\n\n| a | b |\n|---|---|\n| 1 | **2** |\n\n- 하나\n  - 둘\n\n본문 https://x.y/z 끝")
    assert "<h2>제목</h2>" in h and "<td><strong>2</strong></td>" in h and 'margin-left:16px' in h, h
    assert '<a href="https://x.y/z"' in h and "---" not in h
    assert inline("<b>") == "&lt;b&gt;"                      # 모델 출력의 태그는 글자로만
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    selftest() if ap.parse_args().selftest else build()
