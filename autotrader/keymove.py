"""모의투자 키 세 개를 PC 의 .env 에서 태블릿의 .env 로 옮긴다 — 치지 않고, 인터넷·메신저를 거치지 않고.

    태블릿(먼저)   python -m autotrader.keymove receive     → 주소와 1회용 코드를 보여 주고 10분 기다린다
    PC            python -m autotrader.keymove send        → 그 주소와 코드를 입력하면 보낸다

같은 공유기 안에서만 쓴다. 내용은 1회용 코드로 암호화되고(코드를 모르면 못 읽고 못 바꾼다) 값은 화면·로그에 안 나온다.
옮기는 것은 모의투자 키 세 개뿐이다 — 실계좌 키는 고를 수도 없고, 받는 쪽도 거부한다. 다른 줄은 그대로 둔다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sys
import time
from pathlib import Path
from typing import Dict, Optional

from .config import PAPER_KEYS, REPO_ROOT, load_env

PORT, WAIT_SEC, MAX_BYTES, MAX_BAD = 8788, 600, 4096, 20
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"       # 헷갈리는 I·L·O·0·1 제외. 12자 ≈ 59비트 + scrypt


def _norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def _keys(code: str, salt: bytes) -> tuple:
    k = hashlib.scrypt(_norm(code).encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
    return k[:32], k[32:]


def _xor(key: bytes, data: bytes) -> bytes:
    """HMAC-SHA256 카운터 방식. 키는 전송마다 새 salt 로 새로 만들어지므로 같은 흐름을 두 번 쓰지 않는다."""
    out = b"".join(hmac.new(key, i.to_bytes(8, "big"), hashlib.sha256).digest() for i in range(len(data) // 32 + 1))
    return bytes(a ^ b for a, b in zip(data, out))


def seal(values: Dict[str, str], code: str) -> bytes:
    salt = secrets.token_bytes(16)
    enc, mac = _keys(code, salt)
    body = _xor(enc, json.dumps(values).encode())
    return salt + hmac.new(mac, salt + body, hashlib.sha256).digest() + body


def unseal(blob: bytes, code: str) -> Optional[Dict[str, str]]:
    """코드가 틀리거나 내용이 바뀌었으면 None."""
    if len(blob) < 49:
        return None
    salt, tag, body = blob[:16], blob[16:48], blob[48:]
    enc, mac = _keys(code, salt)
    if not hmac.compare_digest(tag, hmac.new(mac, salt + body, hashlib.sha256).digest()):
        return None
    return json.loads(_xor(enc, body))


def problem(v: Dict[str, str]) -> Optional[str]:
    if not isinstance(v, dict) or set(v) != set(PAPER_KEYS):
        return "모의투자 키 세 개가 아니다"
    if any(not isinstance(x, str) or not re.fullmatch(r"[\x21-\x7e]{8,400}", x) for x in v.values()):
        return "비어 있거나 이상한 글자가 든 값이 있다"
    if not re.fullmatch(r"\d{8}-\d{2}", v["KIS_VTS_ACCOUNT_NO"]):
        return "계좌번호 모양이 12345678-01 이 아니다"
    return None


def write_env(path: Path, v: Dict[str, str]) -> None:
    """세 줄만 바꾼다. 나머지 줄(알림 키 등)은 순서까지 그대로."""
    left, out = dict(v), []
    for line in (path.read_text(encoding="utf-8").splitlines() if path.exists() else []):
        name = line.split("=", 1)[0].strip()
        if name not in v:
            out.append(line)
        elif name in left:
            out.append(f"{name}={left.pop(name)}")
    out += [f"{k}={x}" for k, x in left.items()]
    tmp = path.with_name(path.name + ".tmp")            # .env.tmp
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # 처음부터 본인만 읽게
    with os.fdopen(fd, "wb") as f:
        f.write(("\n".join(out) + "\n").encode("utf-8"))
    os.replace(tmp, path)


def _recv_all(c: socket.socket) -> bytes:
    buf = b""
    while len(buf) <= MAX_BYTES:
        x = c.recv(2048)
        if not x:
            break
        buf += x
    return buf


def receive(env: Path, code: str, srv: socket.socket, wait: float = WAIT_SEC) -> bool:
    end, bad = time.monotonic() + wait, 0
    while bad < MAX_BAD and (left := end - time.monotonic()) > 0:
        srv.settimeout(left)
        try:
            c, _ = srv.accept()
        except socket.timeout:
            break
        with c:
            try:
                c.settimeout(10)
                blob = _recv_all(c)
                v = unseal(blob, code)
                if v is None or problem(v):
                    bad += 1
                    c.sendall(b"bad")
                    continue
                write_env(env, v)
                c.sendall(hmac.new(_keys(code, blob[:16])[1], b"saved", hashlib.sha256).digest())
                return True
            except OSError:
                bad += 1
    return False


def send(values: Dict[str, str], host: str, port: int, code: str) -> bool:
    """태블릿이 저장까지 마쳤다고 (코드로 증명해) 답했을 때만 True."""
    blob = seal(values, code)
    with socket.create_connection((host, port), timeout=10) as c:
        c.sendall(blob)
        c.shutdown(socket.SHUT_WR)
        c.settimeout(20)
        got = _recv_all(c)
    return hmac.compare_digest(got, hmac.new(_keys(code, blob[:16])[1], b"saved", hashlib.sha256).digest())


def _my_ip() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:      # 아무것도 보내지 않는다 — 어느 주소로 나가는지만 본다
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def main(argv) -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(errors="replace")
    if argv == ["receive"]:
        code = "".join(secrets.choice(ALPHABET) for _ in range(12))
        with socket.create_server(("0.0.0.0", PORT)) as srv:
            print(f"\nPC 에 입력할 것(10분 안에, 한 번만 쓴다)\n  주소  {_my_ip()}\n  코드  {code[:4]}-{code[4:8]}-{code[8:]}\n기다리는 중 ...", flush=True)
            ok = receive(REPO_ROOT / ".env", code, srv)
        print("받아서 저장했다 — 모의투자 키 3개, 다른 줄은 그대로" if ok else "못 받았다 — 같은 명령을 다시 실행한다. 저장된 값은 안 바뀌었다")
        return 0 if ok else 1
    if argv == ["send"]:
        env = load_env()
        v = {k: env.get(k, "") for k in PAPER_KEYS}
        why = problem(v)
        if why:
            print(f"보낼 수 없다: {why}")
            return 1
        host, code = input("태블릿에 보이는 주소: ").strip(), _norm(input("태블릿에 보이는 코드: "))
        if not re.fullmatch(r"(10|172|192)(\.\d{1,3}){3}", host) or len(code) != 12:
            print("주소나 코드 모양이 다르다 — 태블릿 화면을 다시 본다")
            return 1
        try:
            ok = send(v, host, PORT, code)
        except OSError as e:
            print(f"태블릿에 연결하지 못했다({type(e).__name__}) — 둘 다 같은 공유기인지, 태블릿이 기다리는 중인지 본다")
            return 1
        print("보냈고, 태블릿이 저장했다" if ok else "태블릿이 거부했다 — 코드를 다시 확인한다")
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
