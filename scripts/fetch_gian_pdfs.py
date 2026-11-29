"""市の「市議会提出（予定）議案」ページから議案書PDFを取り、テキストにして out/gian/<定例会キー>/ に保存する。
説明ページの「分からないこと」を議案書で確かめるための材料。サイトの公開には使わない。"""
import json, re, subprocess, sys, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup

BILLS_URL = "https://www.city.hiratsuka.kanagawa.jp/keikaku/page-c_02457.html"
UA = {"User-Agent": "gikai-wakaru (https://gikai.tubehira.jp/)"}
out = Path(sys.argv[1] if len(sys.argv) > 1 else "out") / "gian"
html = requests.get(BILLS_URL, headers=UA, timeout=60).content.decode("utf-8", "replace")
soup = BeautifulSoup(html, "html.parser")
print("html", len(html), "pdf links", sum(1 for a in soup.find_all("a") if a.get("href","").lower().endswith(".pdf")))
print([h.get_text(strip=True)[:30] for h in soup.find_all(re.compile("^h[1-6]$"))][:30])
out.mkdir(parents=True, exist_ok=True)
cur, items = None, []
for el in soup.find_all(re.compile("^(h[1-6]|a)$")):
    if el.name != "a":
        m = re.search(r"令和(\d+)年(\d+)月定例会", el.get_text().translate(str.maketrans("０１２３４５６７８９", "0123456789")))
        cur = f"{2018 + int(m[1])}-{int(m[2]):02d}" if m else None
    elif cur and el.get("href", "").lower().endswith(".pdf"):
        items.append((cur, el.get_text(" ", strip=True), requests.compat.urljoin(BILLS_URL, el["href"])))
index = {}
for key, label, url in items:
    d = out / key; d.mkdir(parents=True, exist_ok=True)
    name = url.rsplit("/", 1)[-1][:-4]
    pdf = d / f"{name}.pdf"
    for i in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=120); r.raise_for_status(); pdf.write_bytes(r.content); break
        except Exception as ex:
            print("retry", url, ex); time.sleep(10)
    else:
        continue
    subprocess.run(["pdftotext", "-layout", str(pdf), str(d / f"{name}.txt")], check=False)
    pdf.unlink()
    index.setdefault(key, []).append({"label": label, "url": url, "file": f"{name}.txt"})
    print(key, label, flush=True); time.sleep(2)
(out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
