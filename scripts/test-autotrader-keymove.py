#!/usr/bin/env python3
"""키 옮기기(autotrader/keymove.py) 회귀 — 가짜 키, 이 컴퓨터 안에서만.   python scripts/test-autotrader-keymove.py"""
import contextlib
import io
import socket
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from autotrader import keymove as K                                           # noqa: E402

FAILS, N = [], [0]


def ck(name, cond):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("ok   " if cond else "FAIL ") + name)


V = {"KIS_VTS_APP_KEY": "PS" + "a1" * 17, "KIS_VTS_APP_SECRET": "x+/=" * 45, "KIS_VTS_ACCOUNT_NO": "50000001-01"}
CODE = "ABCD-EFGH-JKMN"


def main():
    b = K.seal(V, CODE)
    ck("같은 코드로만 풀린다(소문자·하이픈 무관)", K.unseal(b, "abcdefghjkmn") == V and K.unseal(b, "ABCDEFGHJKMP") is None)
    ck("한 글자만 바뀌어도 거부", K.unseal(b[:-1] + bytes([b[-1] ^ 1]), CODE) is None and K.unseal(b[:10], CODE) is None)
    ck("보내는 내용에 값이 그대로 보이지 않고, 매번 다르다", all(x.encode() not in b for x in V.values()) and K.seal(V, CODE) != b)
    ck("실계좌 키·빠진 키·이상한 값은 거부", all(K.problem(x) for x in (
        {**V, "KIS_APP_KEY": "live-key-xxxx"}, {k: V[k] for k in list(V)[:2]}, {**V, "KIS_VTS_APP_KEY": "aaaaaaaa\nX=1"},
        {**V, "KIS_VTS_ACCOUNT_NO": "5000000101"}, {**V, "KIS_VTS_APP_SECRET": ""})) and K.problem(V) is None)
    with tempfile.TemporaryDirectory() as td:
        env = Path(td) / ".env"
        env.write_text("# 메모\nALERTS_URL=https://x\nKIS_VTS_APP_KEY=old\nKIS_VTS_APP_SECRET=old\nKIS_VTS_ACCOUNT_NO=old\nTELEGRAM_CHAT_ID=1\n", encoding="utf-8")
        before = env.read_text(encoding="utf-8")
        out = io.StringIO()
        with socket.create_server(("127.0.0.1", 0)) as srv, contextlib.redirect_stdout(out):
            port, res = srv.getsockname()[1], []
            t = threading.Thread(target=lambda: res.append(K.receive(env, CODE, srv, 20)))
            t.start()
            wrong = K.send(V, "127.0.0.1", port, "ZZZZZZZZZZZZ")
            kept = env.read_text(encoding="utf-8") == before
            live = K.send({**V, "KIS_APP_KEY": "live-key-xxxx"}, "127.0.0.1", port, CODE)
            kept = kept and env.read_text(encoding="utf-8") == before
            good = K.send(V, "127.0.0.1", port, CODE)
            t.join(20)
        ck("틀린 코드·실계좌 키가 섞인 것은 거부되고 파일이 안 바뀐다", not wrong and not live and kept)
        ck("맞는 코드면 저장되고 양쪽이 안다", good and res == [True])
        ck("세 줄만 바뀌고 나머지는 순서까지 그대로", env.read_text(encoding="utf-8").splitlines() == [
            "# 메모", "ALERTS_URL=https://x", *(f"{k}={V[k]}" for k in V), "TELEGRAM_CHAT_ID=1"] and not (Path(td) / ".env.tmp").exists())
        ck("값이 화면에 안 나온다", all(x not in out.getvalue() for x in V.values()))
        with socket.create_server(("127.0.0.1", 0)) as srv:
            ck("기다리다 시간이 지나면 끝난다", K.receive(env, CODE, srv, 0.2) is False)
    print(f"\n{N[0] - len(FAILS)}/{N[0]} 통과")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
