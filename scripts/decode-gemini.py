#!/usr/bin/env python3
"""decode-gemini.py — 공시 원문으로 기업 해독 서술 칸을 Gemini 가 쓰고, 코드가 검사한다(시범, 2026-09-26).

  python scripts/decode-gemini.py --ticker 005930 --name 삼성전자 --rcept 20260814003699 --out docs/cards/005930-gemini-pilot-2026-09.md
  python scripts/decode-gemini.py --selftest        (네트워크 없음)
  python scripts/decode-gemini.py --auto [--max N] [--budget-min M] [--outdir DIR]
      관심종목(config/watchlist.json KR) 중 새 정기보고서(분기·반기·사업)가 나온 종목만 해독 →
      docs/data/decode/{ticker}.json + index.json. ★ docs/data 는 Actions(decode.yml)만 쓴다 — 로컬은 --outdir 로.

흐름: DART document.xml(보고서 원문) → 'II. 사업의 내용'만 자름 → Gemini(JSON 스키마, 항목마다 원문 인용)
      → 검사: ① 인용이 원문에 그대로 있다(공백 무시) ② 주장 속 숫자가 전부 인용 안에 있다 → 통과만 본문, 탈락은 부록.
★ 숫자 재무(현금흐름·운전자본)는 LLM 에 맡기지 않는다 — DART 재무 API 로 코드가 채울 칸이다(이 시범 범위 밖).
★ 관찰용 맥락 자료다. 점수·매매 규칙에 쓰지 않는다(절대 규칙 1). 키: .env 의 DART_API_KEY · GEMINI_API_KEY.
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 2026-09-26 실측(삼성전자 반기보고서, 같은 지시문): 3.5-flash 첫 시도 응답·인용 통과 24/25 로 가장 안정.
# 3.6·3.7-flash 는 503 연속, 3.8-flash 통과 11/17, 2.5-flash 22/32. Pro 계열은 무료 한도 0(결제 필요), 2.5-pro 는 신규 사용자 차단.
# 무료 등급 한도(AI Studio 실측, 모델마다 따로): Flash 계열 분당 5·하루 **20**, 3.5 Flash-Lite 분당 15·하루 **500**
# (분당 입력 25만 토큰 공통). 자동 해독은 353종목이라 Lite 가 기본 — 같은 두 종목에서 Lite 인용 통과 30/32·27/27,
# 정답지 핵심 사실 12/15(Flash 13/15). 한 종목을 공들여 볼 때만 --model gemini-3.5-flash.
MODEL = "gemini-3.5-flash-lite"     # --model 로 바꾼다
AUTO_DIR = ROOT / "docs" / "data" / "decode"
# 해독 방식 버전 — 원문 자르기·지시문·검사를 바꿔 기존 결과가 낡으면 올린다. 올리면 다음 --auto 가 전 종목을 다시 한다.
# 1: 첫 전체 실행(09-26) · 2: 섹션 경계를 줄 맨 앞 제목만(본문 속 'III. 재무에 관한 사항 참조' 에서 잘리던 것)
DECODE_VERSION = 2
MAX_TRIES = 4          # (2026-12-27 2→4: 일시 오류 두 번에 KB금융 등 10곳이 3분기 보고서를 통째로 건너뛰었다) 같은 보고서가 이만큼 실패하면 다음 보고서까지 건너뛴다(매일 같은 실패로 한도를 쓰지 않게)
MAX_CHARS = 180_000     # 사업의 내용만이면 대형주도 이 안이다(넘으면 자르고 표시)

SECTIONS = {
    "A_사업구조": "무엇으로 돈을 버는가 — 부문별 매출·이익 비중, 주력 제품, 가격 변화",
    "A_고객": "주요 매출처와 집중도",
    "A_시장지위": "시장 점유율·경쟁 구도(공시에 있는 것만)",
    "A_원재료": "주요 원재료·공급처·가격 변화",
    "A_주요계약": "주요 계약·수주 — 상대방·내용·기간·금액(표 행 그대로)",
    "B_성장동력": "성장 동력마다 단계 판정 ①개발·기술 ②고객·수주 ③생산·양산 ④매출 ⑤이익·현금",
    "C_전망": "회사가 스스로 밝힌 업황·수요 전망",
    "E_위험": "약세 시나리오 — 이 회사의 이익을 줄일 수 있는 요인",
}

PROMPT = """너는 한국 상장사 사업보고서를 읽고 투자 판단의 '맥락'을 정리하는 분석가다.
아래 원문(보고서의 '사업의 내용')만 근거로, 섹션별로 4~8개 항목을 쓴다(전체 25개 이상 — 원문에 근거가 있는 한 많이, 짧게).

규칙:
- claim: 한국어 한두 문장. 해석은 짧게. 원문에 없는 사실·숫자·외부 지식을 넣지 않는다.
- quote: claim 의 근거가 되는 원문 구절을 **글자 그대로** 복사한다(요약·수정 금지, 40~200자).
- claim 에 쓴 숫자는 반드시 quote 안에 **표기 그대로** 있어야 한다. 계산한 숫자(비중·배수)를 새로 만들지 않는다.
  단위 환산·반올림·'억/만'으로 바꿔 쓰기 금지 — 116,364,754 는 116,364,754, US$1,373,000,000 은 US$1,373,000,000 그대로.
  단위는 원문(표 머리의 '단위: 천원' 등)에 적힌 것만 붙이고, 모르면 붙이지 않는다.
- B_성장동력은 stage 에 ①~⑤ 중 하나를 넣는다. 다른 섹션은 stage 를 비운다.
- 원문에 근거가 없는 섹션은 항목을 넣지 않는다.
- 표는 한 행이 한 줄('칸 | 칸 | …')이다. 표에서 인용할 때는 그 행을 그대로 복사한다.
- summary: 이 회사의 지금 상태를 한 문장으로(숫자는 원문에 있는 것만).
- insights: 여러 항목을 엮은 해석 2~3문장(예: '이익이 한 부문에 몰려 있어 그 제품 가격에 민감하다').
  새 사실을 만들지 않는다. 숫자를 쓰면 원문에 있는 숫자만.

반드시 확인할 것 — 아래 7개 각각, 원문에 있으면 **최소 1개 이상** 항목으로 쓴다(표에 여러 행이면 행마다):
1. 부문별 매출과 영업이익 — 가장 큰 부문과 그 영업이익·매출 수치
2. 주요 제품·원재료의 가격 변화(몇 % 올랐나/내렸나)
3. 주요 매출처 이름과 상위 매출처 비중
4. 시장점유율 표 — 제품별 최신 연도 수치와 직전 연도 수치
5. 주요 계약·수주 표 — 상대방·내용·기간·금액
6. 신제품·신기술·신사업 각각의 단계(개발·샘플·수주·양산·매출)
7. 회사의 수요·공급 전망과, 수요를 둔화시킬 수 있다고 회사가 언급한 요인

섹션: {sections}

회사: {name}({ticker})
원문:
<<<
{text}
>>>"""

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "insights": {"type": "ARRAY", "items": {"type": "STRING"}},
        "items": {"type": "ARRAY", "items": {
            "type": "OBJECT",
            "properties": {
                "section": {"type": "STRING", "enum": list(SECTIONS)},
                "claim": {"type": "STRING"},
                "stage": {"type": "STRING"},
                "quote": {"type": "STRING"},
            },
            "required": ["section", "claim", "quote"],
        }},
    },
    "required": ["summary", "items"],
}


def load_env():
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k in ("DART_API_KEY", "GEMINI_API_KEY")})
    return env


RETRY_HTTP = (500, 502, 503, 504)


def fetch(req, timeout, tries=4, sleep=time.sleep):
    """urlopen + 재시도 — 접속 타임아웃·연결 끊김·서버 5xx 는 20·40·60초 쉬고 다시(2026-10-06 DART 접속 타임아웃 한 번에 실행 전체가 죽었다).
    4xx(429 한도 포함)는 호출한 쪽이 다룬다 — 여기서 재시도하지 않는다."""
    for attempt in range(tries):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_HTTP or attempt == tries - 1:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            if attempt == tries - 1:
                raise
        sleep(20 * (attempt + 1))


class DartDown(RuntimeError):
    """DART 전체가 안 받는다(800 시스템 점검·020 요청 한도). 보고서 탓이 아니라 tries 를 세지 않는다."""


def dart_text(rcept, key):
    """보고서 원문 zip → 태그 뗀 텍스트. 표는 행=줄바꿈, 칸=' | '."""
    url = f"https://opendart.fss.or.kr/api/document.xml?crtfc_key={key}&rcept_no={rcept}"
    raw = fetch(url, 60).read()
    if not raw.startswith(b"PK"):
        if re.search(rb"<status>(800|020)</status>", raw[:300]):   # 2026-10-08 02:44 KST 점검 한 번에 450건이 tries 1 이 됐다 — 두 번이면 몇 달 건너뛴다
            raise DartDown("DART 일시 중단: " + raw[:200].decode("utf-8", "replace"))
        raise RuntimeError("DART 원문 조회 실패: " + raw[:200].decode("utf-8", "replace"))   # SystemExit 은 --auto 의 종목별 except 를 뚫고 전체를 죽인다(2026-10-07 원문 없는 종목 하나에 실행 전체 중단)
    z = zipfile.ZipFile(io.BytesIO(raw))
    main = max(z.namelist(), key=lambda n: z.getinfo(n).file_size)   # 본문이 가장 크다(첨부는 작다)
    x = z.read(main).decode("utf-8", "replace")
    # 표는 행 하나 = 한 줄('칸 | 칸 | 칸'). 칸마다 줄이 갈리면 모델이 행을 못 읽는다(2026-09-26: Tesla 계약·DRAM 점유율 놓침)
    cell = lambda c: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
    x = re.sub(r"<TR[^>]*>(.*?)</TR>", lambda m: " | ".join(
        cell(c) for _, c in re.findall(r"<(TD|TE|TU|TH)[^>]*>(.*?)</\1>", m.group(1), re.S)) + "\n", x, flags=re.S)
    x = re.sub(r"</(P|TITLE|SECTION-\d)>", "\n", x)
    x = re.sub(r"<[^>]+>", "", x)
    x = re.sub(r"&nbsp;|&#160;", " ", x).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", x))


def business_section(text):
    # 목차에도 'II. 사업의 내용 … III. 재무에 관한 사항' 이 있다 — 가장 긴 구간이 본문이다
    # (2026-09-26 SK하이닉스: 첫 일치 = 목차 338자 → 모델이 '원문에 정보 없음'만 냈다)
    # ★ 경계는 **줄 맨 앞**의 제목만 — 본문 속 "'III. 재무에 관한 사항'을 참조" 를 끝으로 읽으면 LG생활건강 5.2만 자가
    #   1,483자로 잘린다(2026-09-26 첫 전체 실행, 통과 10 미만 28종목 중 9종목이 이것)
    best = ""
    for s in re.finditer(r"(?m)^[ \t]*II\.\s*사업의\s*내용", text):
        e = re.search(r"(?m)^[ \t]*III\.\s*재무에\s*관한\s*사항", text[s.end():])
        body = text[s.start(): s.end() + e.start()] if e else text[s.start():]
        if len(body) > len(best):
            best = body
    if not best:
        return text[:MAX_CHARS], False
    return best[:MAX_CHARS], len(best) > MAX_CHARS


def gemini(prompt, key, model=MODEL, schema=None, temperature=0.2):
    """schema·temperature 는 pipeline/agents.py 가 같은 호출을 쓰려고 연 인자다 — 기본값은 해독 그대로."""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json",
                                 "responseSchema": schema or SCHEMA}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": key})
    d = json.load(fetch(req, 300))               # 503(과부하)·타임아웃은 fetch 가 20·40·60초 쉬고 다시
    usage = d.get("usageMetadata", {})
    return json.loads(d["candidates"][0]["content"]["parts"][0]["text"]), usage


def squash(s):
    return re.sub(r"[\s|]+", "", s or "").replace(",", "")   # 표 칸 구분자도 무시


def dates(s):
    """날짜 표기를 하나로 — '2025.07.26' 과 '2025년 7월 26일' 은 같은 숫자 D20250726 (월까지만이면 D202507)."""
    d = lambda y, m, dd="": f" D{y}{int(m):02d}{'' if not dd else f'{int(dd):02d}'} "
    s = re.sub(r"(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일", lambda m: d(*m.groups()), s or "")
    s = re.sub(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", lambda m: d(*m.groups()), s)
    s = re.sub(r"(\d{4})\s*년\s*(\d{1,2})\s*월", lambda m: d(*m.groups()), s)
    return re.sub(r"(?<!\d)(\d{4})\.(\d{1,2})(?![\d.])", lambda m: d(*m.groups()) if 1 <= int(m.group(2)) <= 12 else m.group(0), s)


def numbers(s):
    # 영문자에 붙은 숫자는 제품 코드다(ALT-B4·HBM4E·1c D램) — 숫자로 세지 않는다. 날짜는 D+숫자 토큰 하나
    s = dates(s)
    return re.findall(r"D\d{6,8}", s) + [n.rstrip(".,") for n in re.findall(r"(?<![A-Za-z\d.,])\d[\d,]*\.?\d*(?![A-Za-z\d])", s)]


def check(item, source_sq):
    """통과면 None, 아니면 탈락 사유."""
    # 표는 머리행과 데이터행을 이어 인용한다(원문에선 떨어져 있다) — 줄·'…' 단위 조각마다 원문에 그대로 있으면 통과.
    # 모델이 줄바꿈을 글자 '\n' 으로 내는 경우도 있다(실측).
    parts = [squash(p) for p in re.split(r"\\n|\n|…|\.\.\.", item.get("quote") or "")]
    parts = [p for p in parts if p]
    q = "".join(parts)
    if len(q) < 10:
        return "인용이 너무 짧다"
    if len(parts) > 1 and min(map(len, parts)) < 6:
        return "인용 조각이 너무 짧다"                           # 짧은 조각을 이곳저곳에서 이어 붙이는 것을 막는다
    if any(p not in source_sq for p in parts):
        return "인용이 원문에 없다"
    # 숫자는 **토큰 단위**로 맞춘다 — 부분 문자열이면 '5,794만 달러'가 '57,941,459' 안에서 통과한다(알테오젠 실측).
    # 연도는 맥락 표시라 원문 어딘가에만 있으면 된다
    qnums = {n.replace(",", "") for n in numbers(item.get("quote"))}
    missing = [n for n in numbers(item.get("claim"))
               if n.replace(",", "") not in qnums and not (re.fullmatch(r"(19|20)\d\d", n) and n in source_sq)]
    if missing:
        return "인용에 없는 숫자: " + ", ".join(missing)
    return None


def render(name, ticker, rcept, out, kept, dropped, usage, truncated, model=MODEL):
    lines = [f"# {name}({ticker}) 기업 해독 — Gemini 자동 시범 ({model})", "",
             f"> 자동 생성·**사람 검토 안 됨**. 근거 = DART 보고서 원문(rcept {rcept}) '사업의 내용'. "
             "모든 항목의 인용은 코드가 원문과 대조해 통과한 것만 실었다(공백 무시 완전 일치 + 주장 속 숫자가 인용 안에 있음). "
             "**매수·매도 추천이 아니며 점수에 쓰지 않는다.**", "",
             f"## 한 줄 요약", "", out.get("summary") or "-", ""]
    if out.get("insights"):
        lines += ["## 해석 (AI, 원문 사실을 엮은 것 — 새 숫자 없음을 코드가 확인)", ""] + [f"- {t}" for t in out["insights"]] + [""]
    for sec, desc in SECTIONS.items():
        its = [i for i in kept if i["section"] == sec]
        if not its:
            continue
        lines += [f"## {sec.replace('_', ' ')} — {desc}", ""]
        for i in its:
            st = f"**{i['stage']}** " if i.get("stage") else ""
            lines += [f"- {st}{i['claim']}", f"  > {i['quote'].strip()}"]
        lines.append("")
    lines += ["## 부록 — 검사 결과", "",
              f"- 통과 {len(kept)} · 탈락 {len(dropped)} · 입력 토큰 {usage.get('promptTokenCount')} · "
              f"출력 토큰 {usage.get('candidatesTokenCount')}" + (" · ★ 원문이 길어 잘랐다" if truncated else ""), ""]
    for i, why in dropped:
        lines += [f"- ❌ [{i.get('section')}] {why} — {i.get('claim')}", f"  > {i.get('quote', '').strip()[:200]}"]
    return "\n".join(lines) + "\n"


def selftest():
    src = squash("메모리 평균 판매가격은 전년 평균 대비 약 220% 상승하였습니다. 상위 5대 매출처 비중은 약 25%입니다.")
    ok = {"claim": "메모리 가격이 약 220% 올랐다", "quote": "메모리 평균 판매가격은 전년 평균 대비 약 220% 상승하였습니다."}
    assert check(ok, src) is None
    assert check({**ok, "claim": "메모리 가격이 약 250% 올랐다"}, src).startswith("인용에 없는 숫자")
    assert check({**ok, "quote": "메모리 가격이 크게 올랐다고 회사가 밝혔습니다"}, src) == "인용이 원문에 없다"
    assert check({"claim": "x", "quote": "짧다"}, src) == "인용이 너무 짧다"
    assert numbers("매출 1,234.5조 · 97%") == ["1,234.5", "97"]
    tsrc = squash("제 품 | 2026년 반기 | 2025년\nTV | 30.6% | 29.1%\nDRAM | 39.4% | 34.0%")
    row = {"claim": "DRAM 점유율 39.4%", "quote": "제 품 | 2026년 반기 | 2025년\\nDRAM | 39.4% | 34.0%"}
    assert check(row, tsrc) is None                               # 떨어진 머리행+데이터행, 글자 '\n'
    assert check({**row, "quote": "제 품 | 2026년 반기\\nDRAM | 41.0% | 34.0%"}, tsrc) == "인용이 원문에 없다"
    assert check({"claim": "2026년 반기 DRAM 39.4%", "quote": "DRAM | 39.4% | 34.0%"}, tsrc) is None   # 연도는 원문에만 있으면 됨
    assert check({"claim": "2031년 DRAM 39.4%", "quote": "DRAM | 39.4% | 34.0%"}, tsrc).startswith("인용에 없는 숫자")
    csrc = squash("B사 | 기술용역 및 위탁생산 | 57,941,459 | 100%")
    assert check({"claim": "B사와 약 5,794만 달러 계약", "quote": "B사 | 기술용역 및 위탁생산 | 57,941,459"}, csrc).startswith("인용에 없는 숫자")
    assert check({"claim": "B사 계약 57,941,459", "quote": "B사 | 기술용역 및 위탁생산 | 57,941,459"}, csrc) is None
    tq = "Tesla, Inc. | 반도체 위탁생산 | 2025.07.26 | 2033.12.31 | 16,544"
    tsq = squash(tq)
    assert check({"claim": "Tesla 와 2025년 7월 26일부터 2033년 12월 31일까지 16,544", "quote": tq}, tsq) is None
    assert check({"claim": "Tesla 와 2025년 7월 27일부터", "quote": tq}, tsq).startswith("인용에 없는 숫자")
    assert numbers("2019.02.27~2027.03.31 · 2026년 3월 · 2026.03") == ["D20190227", "D20270331", "D202603", "D202603"]
    # fetch: 접속 실패·5xx 는 재시도, 4xx 는 바로 올린다
    calls, real = [], urllib.request.urlopen
    def flaky(seq):
        it = iter(seq)
        def f(req, timeout=0):
            calls.append(1); x = next(it)
            if isinstance(x, Exception):
                raise x
            return x
        return f
    try:
        urllib.request.urlopen = flaky([TimeoutError("t"), urllib.error.HTTPError("u", 503, "x", {}, None), "ok"])
        assert fetch("u", 1, sleep=lambda s: None) == "ok" and len(calls) == 3
        calls.clear(); urllib.request.urlopen = flaky([urllib.error.HTTPError("u", 429, "x", {}, None), "ok"])
        try:
            fetch("u", 1, sleep=lambda s: None); assert False
        except urllib.error.HTTPError as e:
            assert e.code == 429 and len(calls) == 1
        calls.clear(); urllib.request.urlopen = flaky([TimeoutError("t")] * 4)
        try:
            fetch("u", 1, sleep=lambda s: None); assert False
        except TimeoutError:
            assert len(calls) == 4          # 4번 다 실패하면 그때 올린다
    finally:
        urllib.request.urlopen = real
    tg = build_targets({"999999": "관심"}, ROOT / "data" / "backfill" / "universe" / "a1a" / "current.jsonl")
    assert len(tg) > 2500 and "005930" in tg and tg["999999"] == "관심", len(tg)
    # 원문 없음(014)은 그 종목만 실패 — 실행 전체를 죽이는 SystemExit 이 아니다
    class _R:
        def read(self): return b'<?xml version="1.0"?><result><status>014</status></result>'
    real_fetch = globals()["fetch"]
    globals()["fetch"] = lambda *a, **k: _R()
    try:
        dart_text("20260101000000", "k"); assert False
    except DartDown:
        assert False
    except RuntimeError:
        pass
    # 점검(800)은 DartDown — 종목 실패로 세지 않고 실행을 멈춘다
    class _D:
        def read(self): return '<?xml version="1.0"?><result><status>800</status><message>시스템 점검</message></result>'.encode()
    globals()["fetch"] = lambda *a, **k: _D()
    try:
        dart_text("20260101000000", "k"); assert False
    except DartDown:
        pass
    finally:
        globals()["fetch"] = real_fetch
    print("selftest ok (18)")


def decode(ticker, name, rcept, env, model):
    """한 보고서를 해독하고 검사한다. 반환: (out, kept, dropped, usage, truncated)."""
    text, truncated = business_section(dart_text(rcept, env["DART_API_KEY"]))
    prompt = PROMPT.format(sections="\n".join(f"- {k}: {v}" for k, v in SECTIONS.items()),
                           name=name, ticker=ticker, text=text)
    out, usage = gemini(prompt, env["GEMINI_API_KEY"], model)
    src = squash(text)
    kept, dropped = [], []
    for it in out.get("items", []):
        why = check(it, src)
        (dropped.append((it, why)) if why else kept.append(it))
    # 요약·해석은 인용이 없다 — 숫자가 원문에 있는지만 본다. 없으면 그 문장을 버린다
    src_nums = {n.replace(",", "") for n in numbers(text)}           # 토큰 단위(부분 문자열 아님)
    loose = lambda t: all(n.replace(",", "") in src_nums for n in numbers(t))
    if out.get("summary") and not loose(out["summary"]):
        dropped.append(({"section": "summary", "claim": out["summary"], "quote": ""}, "원문에 없는 숫자"))
        out["summary"] = None
    bad = [t for t in out.get("insights") or [] if not loose(t)]
    dropped += [({"section": "insights", "claim": t, "quote": ""}, "원문에 없는 숫자") for t in bad]
    out["insights"] = [t for t in out.get("insights") or [] if loose(t)]
    return out, kept, dropped, usage, truncated


def kst_now():
    return datetime.now(timezone(timedelta(hours=9)))


def periodic_reports(key, days=88):
    """최근 정기보고서 — 시장 전체 목록을 날짜로 훑어 종목코드로 거른다(종목마다 부르면 353콜).
    corp_code 없이 부르면 DART 가 조회 기간을 3개월로 막는다 — 88일. 그보다 오래된 보고서는 이미 해독됐다."""
    end = kst_now()
    bgn = end - timedelta(days=days)
    latest, page = {}, 1
    while True:
        url = (f"https://opendart.fss.or.kr/api/list.json?crtfc_key={key}&bgn_de={bgn:%Y%m%d}&end_de={end:%Y%m%d}"
               f"&pblntf_ty=A&page_no={page}&page_count=100")
        d = json.load(fetch(url, 60))
        if d.get("status") == "013":             # 조회된 데이터 없음
            break
        if d.get("status") != "000":
            raise SystemExit(f"DART 목록 조회 실패: {d.get('status')} {d.get('message')}")
        for x in d.get("list", []):
            sc = x.get("stock_code")
            if sc and re.search(r"(사업|반기|분기)보고서", x.get("report_nm", "")):
                if sc not in latest or x["rcept_no"] > latest[sc]["rcept_no"]:
                    latest[sc] = x
        if page >= int(d.get("total_page") or 1):
            break
        page += 1
    return latest


def _fail(items, t, r):
    cur = items.setdefault(t, {})
    cur["tries"] = cur.get("tries", 0) + 1 if cur.get("failedRcept") == r["rcept_no"] else 1
    cur["failedRcept"] = r["rcept_no"]


def build_targets(watch, universe_path=None):
    """해독 대상 = 전체 상장사(A1 유니버스, 스팩 제외 2,578) ∪ 관심종목. {종목코드: 이름}"""
    p = universe_path or ROOT / "data" / "backfill" / "universe" / "a1a" / "current.jsonl"
    out = {}
    for line in Path(p).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["ticker"]] = r.get("name")
    for t, n in watch.items():
        out.setdefault(t, n)
    return out


def auto(a, env):
    outdir = Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    idx_path = outdir / "index.json"
    index = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    items = index.setdefault("items", {})
    wl = json.loads((ROOT / "config" / "watchlist.json").read_text(encoding="utf-8"))
    watch = {t["code"]: t.get("name") for t in wl["tickers"] if (t.get("market") or "KR") == "KR"}
    targets = dict(watch) if a.watchlist_only else build_targets(watch)
    try:                                         # 시총 큰 순 — 한도가 먼저 닿으면 작은 종목이 다음 날로 밀린다
        cap = {s["t"]: s["cap"] for s in json.loads(
            (ROOT / "docs" / "data" / "sector-strength.json").read_text(encoding="utf-8")).get("stocks", [])}
    except Exception:
        cap = {}
    latest = periodic_reports(env["DART_API_KEY"])
    pending = []
    for t, name in targets.items():
        r, cur = latest.get(t), items.get(t, {})
        if not r or (cur.get("rceptNo") == r["rcept_no"] and cur.get("kept")      # 통과 0 은 완료가 아니다
                     and cur.get("ver", 1) >= DECODE_VERSION):                   # 옛 방식 결과는 다시
            continue
        if cur.get("failedRcept") == r["rcept_no"] and cur.get("tries", 0) >= MAX_TRIES:
            continue
        pending.append((t, name, r))
    pending.sort(key=lambda x: (x[0] not in watch, -cap.get(x[0], 0), x[0]))   # 관심종목 먼저, 안에서는 시총 큰 순
    print(f"대상 {len(targets)} · 최근 정기보고서 있음 {sum(1 for t in targets if t in latest)} · 대기 {len(pending)}")

    def save():
        index["updatedAt"] = kst_now().isoformat(timespec="seconds")
        idx_path.write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")

    start, done, failed, down = time.time(), 0, 0, False
    for t, name, r in pending[: a.max]:
        if time.time() - start > a.budget_min * 60:
            print("시간 예산 소진 — 다음 실행에서 이어 간다")
            break
        try:
            out, kept, dropped, usage, truncated = decode(t, name, r["rcept_no"], env, a.model)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 429 and "PerDay" in body:
                print("하루 한도 소진 — 다음 실행에서 이어 간다")
                break
            if e.code == 429:                    # 분당 한도 — 쉬고 다음 종목(이 종목은 다음 실행에서 다시)
                time.sleep(65)
            print(f"  {t} {name} 실패 HTTP {e.code}")
            failed += 1
            _fail(items, t, r)
            continue
        except DartDown as e:
            print(f"  {t} {name} {e} — 여기서 멈추고 다음 실행에서 이어 간다")
            down = True
            break
        except Exception as e:
            print(f"  {t} {name} 실패 {type(e).__name__}: {str(e)[:120]}")
            failed += 1
            _fail(items, t, r)
            continue
        if not kept:                             # 원문을 못 찾았거나 모델이 빈 답 — 파일을 쓰지 않는다
            print(f"  {t} {name} 실패: 통과 항목 0 (탈락 {len(dropped)})")
            failed += 1
            _fail(items, t, r)
            continue
        rec = {"ticker": t, "name": name, "rceptNo": r["rcept_no"], "reportNm": r["report_nm"].strip(),
               "rceptDt": r["rcept_dt"], "model": a.model, "decodedAt": kst_now().isoformat(timespec="seconds"),
               "summary": out.get("summary"), "insights": out.get("insights") or [],
               "items": [{k: i.get(k) for k in ("section", "claim", "stage", "quote")} for i in kept],
               "kept": len(kept), "dropped": len(dropped), "truncated": truncated, "ver": DECODE_VERSION,
               "note": "AI 요약·사람 검토 안 됨. 인용은 코드가 DART 원문과 대조해 통과한 것만. 점수·매매에 쓰지 않는다."}
        (outdir / f"{t}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        items[t] = {k: rec[k] for k in ("rceptNo", "reportNm", "rceptDt", "decodedAt", "model", "kept", "dropped", "ver")}
        done += 1
        print(f"  {t} {name} {rec['reportNm']} · 통과 {len(kept)} 탈락 {len(dropped)}")
        save()                                   # 종목마다 — 도중에 끊겨도 한 것은 남는다
    save()
    print(f"완료 {done} · 실패 {failed} · 남은 대기 {len(pending) - done - failed}")
    if down and done == 0:
        raise SystemExit("DART 점검·한도로 하나도 못 했다")
    if pending and done == 0 and failed:
        raise SystemExit("전부 실패 — 소스나 키가 죽었다")   # 초록으로 끝내면 몇 주를 모른다


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ticker"), ap.add_argument("--name"), ap.add_argument("--rcept"), ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--max", type=int, default=450)          # 하루 500(Lite) 중 여유를 남긴다
    ap.add_argument("--budget-min", type=float, default=150)
    ap.add_argument("--outdir", default=str(AUTO_DIR))
    ap.add_argument("--watchlist-only", action="store_true", help="관심종목만(2026-10-07 이전 동작)")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    env = load_env()
    if not env.get("DART_API_KEY") or not env.get("GEMINI_API_KEY"):
        raise SystemExit(".env 에 DART_API_KEY · GEMINI_API_KEY 가 필요하다")
    if a.auto:
        return auto(a, env)
    out, kept, dropped, usage, truncated = decode(a.ticker, a.name, a.rcept, env, a.model)
    print(f"항목 {len(kept) + len(dropped)} · 통과 {len(kept)} · 탈락 {len(dropped)} · 토큰 {usage}")
    Path(a.out).write_text(render(a.name, a.ticker, a.rcept, out, kept, dropped, usage, truncated, a.model), encoding="utf-8")
    print("saved:", a.out)


if __name__ == "__main__":
    sys.exit(main())
