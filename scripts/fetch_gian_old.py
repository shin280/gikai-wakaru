"""市のサイトから消えた昔の議案書PDFを探して保存する（作業用）。
「市議会提出（予定）議案」のページの昔の姿をインターネットアーカイブ（Wayback Machine）で読み、
当時のPDFのURLを集める。PDFは市のサーバーに残っていればそこから、無ければアーカイブから取る。"""
import json, re, subprocess, sys, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup

PAGE = "https://www.city.hiratsuka.kanagawa.jp/keikaku/page-c_02457.html"
UA = {"User-Agent": "gikai-wakaru (https://gikai.tubehira.jp/)"}
out = Path(sys.argv[1] if len(sys.argv) > 1 else "out") / "gian"
BEFORE = "2025-03"
Z = str.maketrans("０１２３４５６７８９", "0123456789")


def get(url, **kw):
    for i in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=120, **kw)
            if r.status_code in (200, 404):
                return r
        except Exception as ex:
            print("retry", url, ex, flush=True)
        time.sleep(15 * (i + 1))
    return None


cdx = get("http://web.archive.org/cdx/search/cdx", params={"url": PAGE.split("//")[1], "output": "json", "filter": "statuscode:200", "collapse": "timestamp:6"})
snaps = [r[1] for r in (cdx.json()[1:] if cdx is not None and cdx.status_code == 200 else [])]
print("snapshots", snaps, flush=True)
found = {}  # url -> (key, label, ts)
for ts in snaps:
    r = get(f"https://web.archive.org/web/{ts}id_/{PAGE}")
    if r is None or r.status_code != 200:
        continue
    soup = BeautifulSoup(r.content.decode("utf-8", "replace"), "html.parser")
    cur = None
    for el in soup.find_all(re.compile("^(h[1-6]|a)$")):
        if el.name != "a":
            m = re.search(r"令和(\d+)年(\d+)月(定例会|臨時会)", el.get_text().translate(Z))
            cur = f"{2018 + int(m[1])}-{int(m[2]):02d}" if m else None
        elif cur and cur < BEFORE and el.get("href", "").lower().endswith(".pdf"):
            url = requests.compat.urljoin(PAGE, el["href"])
            url = re.sub(r"^https?://web\.archive\.org/web/\d+[a-z_]*/", "", url)
            found.setdefault(url, (cur, el.get_text(" ", strip=True), ts))
    time.sleep(3)
print("pdfs", len(found), flush=True)
index = {}
for url, (key, label, ts) in sorted(found.items(), key=lambda x: x[1]):
    d = out / key; d.mkdir(parents=True, exist_ok=True)
    name = url.rsplit("/", 1)[-1][:-4]
    src = "city"
    r = get(url)
    if r is None or r.status_code != 200 or r.content[:4] != b"%PDF":
        src = "archive"
        r = get(f"https://web.archive.org/web/{ts}id_/{url}")
    if r is None or r.status_code != 200 or r.content[:4] != b"%PDF":
        print("MISSING", key, label, url, flush=True); continue
    pdf = d / f"{name}.pdf"; pdf.write_bytes(r.content)
    subprocess.run(["pdftotext", "-layout", str(pdf), str(d / f"{name}.txt")], check=False)
    if "予算" in label and "議案" not in label and len(r.content) > 3_000_000:
        pdf.unlink()  # 大きい予算書は文字が取れるのでテキストだけ残す
    index.setdefault(key, []).append({"label": label, "url": url, "file": f"{name}.txt", "from": src})
    print(key, src, len(r.content), label, flush=True); time.sleep(2)
out.mkdir(parents=True, exist_ok=True)
(out / "index-old.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
