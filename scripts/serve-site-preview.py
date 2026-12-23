#!/usr/bin/env python3
"""배포 구조(docs/ = 루트, ui/ = /paper-trading/)를 복사 없이 흉내 내어 로컬로 띄운다 — ui 가 ../design/tokens.css 처럼 docs 를 가리켜도 닿게.
    python scripts/serve-site-preview.py [포트=8734]      # 대시보드 http://localhost:8734/ · 모의투자 http://localhost:8734/paper-trading/
읽기 전용 정적 서버(127.0.0.1 만). 저장소 파일은 바꾸지 않는다."""
import json
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DOCS, UI, REPORTS = ROOT / "docs", ROOT / "ui", ROOT / "reports" / "market-daily"


RR = ROOT / "reports" / "market-weekly-private" / "rr" / "reports.json"   # 종목 리포트 분석(gitignore, 개인 열람용) — VM 없이 PC 에서 본다


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path == "/rr":                 # 대시보드 '종목 리포트' 탭이 부르는 주소(서버의 /rr 대용). 127.0.0.1 에서만 열린다
            body = RR.read_bytes() if RR.exists() else b'{"items":[]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if urlsplit(self.path).path == "/data/market-reports/index.json":   # 배포 때 만드는 목록(deploy-pages.yml)을 흉내 낸다
            body = json.dumps({"files": sorted((f.name for f in REPORTS.glob("*.md")), reverse=True)}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def translate_path(self, path):
        p = unquote(urlsplit(path).path)
        if p == "/paper-trading":
            p = "/paper-trading/"
        base, rel = next(((b, p[len(pre):]) for pre, b in (("/paper-trading/", UI), ("/data/market-reports/", REPORTS)) if p.startswith(pre)),
                         (DOCS, p.lstrip("/")))
        full = (base / rel).resolve()
        if full != base.resolve() and base.resolve() not in full.parents:
            return str(base / "__forbidden__")            # 경로 이탈 차단
        return str(full)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8734
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
