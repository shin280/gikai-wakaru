"""公開の前の歯止め。おかしな変わり方をしていたら止めて、いまのサイトを残す。

python scripts/guard.py data … 取ってきたデータを保存する前に、前回と比べる
python scripts/guard.py site … 作ったサイトを公開する前に、中身を見る
"""
import base64
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
KEYS = re.compile(r"sk-ant-[\w-]{20,}|sb_secret_\w{10,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY")


def git(*a: str) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=false", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def check_data() -> list[str]:
    bad = []
    for f in git("ls-tree", "-r", "--name-only", "HEAD", "data/sessions").splitlines():
        old, p = json.loads(git("show", f"HEAD:{f}")), ROOT / f
        if not p.exists():
            bad.append(f"{f} が消えた")
            continue
        now = {i["id"]: i for i in json.loads(p.read_text(encoding="utf-8"))["items"]}
        gone = [i["id"] for i in old["items"] if i["id"] not in now]
        lost = [i["id"] for i in old["items"] if i["result"] and i["id"] in now and not now[i["id"]]["result"]]
        if gone:
            bad.append(f"{f} から議案が消えた：{'、'.join(gone[:5])}")
        if lost:
            bad.append(f"{f} の議決結果が空になった：{'、'.join(lost[:5])}")
    n_old = len(git("ls-tree", "-r", "--name-only", "HEAD", "data/summaries").splitlines())
    n_now = len(list((ROOT / "data" / "summaries").rglob("*.json")))
    if n_now < n_old:
        bad.append(f"説明が {n_old}件 から {n_now}件 に減った")
    for p in (ROOT / "data").rglob("*.json"):
        if KEYS.search(p.read_text(encoding="utf-8")):
            bad.append(f"{p.relative_to(ROOT)} に鍵のような文字がある")
    return bad


def check_site(site: Path = ROOT / "site") -> list[str]:
    bad = []
    items = sum(len(json.loads(p.read_text(encoding="utf-8"))["items"]) for p in (ROOT / "data" / "sessions").glob("*.json"))
    pages = list(site.rglob("*.html"))
    if not (site / "index.html").exists() or len(pages) < items:
        bad.append(f"ページが足りない（議案など {items}件、ページ {len(pages)}枚）")
    for p in pages:
        t, name = p.read_text(encoding="utf-8"), unquote(str(p.relative_to(site)))
        if KEYS.search(t):
            bad.append(f"{name} に鍵のような文字がある")
        if re.search(r"<(script|iframe|object|embed)\b[^>]*\b(src|data)=", t):
            bad.append(f"{name} によそのスクリプトなどの読み込みがある")
        if re.search(r'<[a-z][^>]*\son[a-z]+\s*=\s*["\']', re.sub(r"<script.*?</script>", "", t, flags=re.S)):
            bad.append(f"{name} に on…= の書き方がある（CSPで動かない）")
        if re.search(r'(href|src)="\s*(javascript|data|vbscript):', re.sub(r"<script.*?</script>", "", t, flags=re.S), re.I):
            bad.append(f"{name} に危ないリンクがある")
        scripts = re.findall(r"<script>(.*?)</script>", t, re.S)
        m = re.search(r'Content-Security-Policy" content="([^"]+)"', t)
        if scripts and not m:
            bad.append(f"{name} にスクリプトの決まり（CSP）がない")
        elif any(base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() not in m[1] for s in scripts):
            bad.append(f"{name} のスクリプトがCSPと合わない")
    return bad


if __name__ == "__main__":
    bad = {"data": check_data, "site": check_site}[sys.argv[1]]()
    print("\n".join("NG " + b for b in bad[:30]) or "歯止めの確認: 問題なし")
    sys.exit(1 if bad else 0)
