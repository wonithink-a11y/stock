#!/usr/bin/env python3
"""gpt-review.py 가 보내면 안 되는 파일을 거부하는지 — 임시 저장소, 네트워크·Codex 불필요."""
import importlib.util
import pathlib
import subprocess
import tempfile

spec = importlib.util.spec_from_file_location("gpt_review", pathlib.Path(__file__).with_name("gpt-review.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def refused(repo, *paths):
    try:
        m.select(repo, paths)
    except ValueError:
        return True
    return False


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
    repo = pathlib.Path(t).resolve() / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "secret").mkdir()
    for name, body in {".gitignore": ".env\nsecret/\n", ".env": "K=1", "docs/가.md": "a", "docs/초안.md": "b",
                       "secret/x.txt": "s", "../밖.txt": "o"}.items():
        (repo / name).write_text(body, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", ".gitignore", "docs/가.md"], check=True)

    assert m.select(repo, ["docs"]) == ["docs/가.md"], "폴더는 추적 파일만"
    assert m.select(repo, ["docs/초안.md"]) == ["docs/초안.md"], "직접 적은 미추적 초안은 허용"
    assert refused(repo, ".env"), ".env"
    assert refused(repo, "secret"), "무시 폴더"
    assert refused(repo, "secret/x.txt"), "무시 폴더 안 파일"
    assert refused(repo, "../밖.txt"), "저장소 밖"
    assert refused(repo, "."), "저장소 전체"
    assert refused(repo, "없음.md"), "없는 파일"
    assert refused(repo, "docs/가.md", ".env"), "하나라도 금지면 전부 거부"
print("OK test-gpt-review 9건")
