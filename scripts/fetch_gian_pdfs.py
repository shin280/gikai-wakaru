"""市の「市議会提出（予定）議案」ページから議案書PDFを取り、テキストにして out/gian/<定例会キー>/ に保存する。
説明ページの「分からないこと」を議案書で確かめるための材料。サイトの公開には使わない。"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
import requests
from bs4 import BeautifulSoup

BILLS_URL = "https://www.city.hiratsuka.kanagawa.jp/keikaku/page-c_02457.html"
UA = {"User-Agent": "gikai-wakaru (https://gikai.tubehira.jp/)"}
out = Path(sys.argv[1] if len(sys.argv) > 1 else "out") / "gian"
ONLY = sys.argv[2] if len(sys.argv) > 2 else ""


def ocr(pdf: Path, txt: Path):
    """文字が埋め込まれていない（画像の）PDFは、日本語OCRで読む。"""
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", str(pdf), f"{t}/p"], check=True)
        pages = sorted(Path(t).glob("p-*.png"))
        subprocess.run(f"ls {t}/p-*.png | xargs -P {os.cpu_count() or 2} -I{{}} tesseract {{}} {{}} -l jpn --psm 6 quiet", shell=True, check=False, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        txt.write_text("\n\f".join((Path(str(p) + ".txt").read_text(encoding="utf-8", errors="replace") if Path(str(p) + ".txt").exists() else "") for p in pages), encoding="utf-8")

html = requests.get(BILLS_URL, headers=UA, timeout=60).content.decode("utf-8", "replace")
soup = BeautifulSoup(html, "html.parser")
print("html", len(html), "pdf links", sum(1 for a in soup.find_all("a") if a.get("href","").lower().endswith(".pdf")))
print([h.get_text(strip=True)[:30] for h in soup.find_all(re.compile("^h[1-6]$"))][:30])
out.mkdir(parents=True, exist_ok=True)
cur, items = None, []
for el in soup.find_all(re.compile("^(h[1-6]|a)$")):
    if el.name != "a":
        m = re.search(r"令和(\d+)年(\d+)月(?:定例会|臨時会)", el.get_text().translate(str.maketrans("０１２３４５６７８９", "0123456789")))
        cur = f"{2018 + int(m[1])}-{int(m[2]):02d}" if m else None
    elif cur and el.get("href", "").lower().endswith(".pdf"):
        items.append((cur, el.get_text(" ", strip=True), requests.compat.urljoin(BILLS_URL, el["href"])))
index = {}
for key, label, url in items:
    if ONLY and key != ONLY:
        continue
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
    if os.environ.get("PDF_ONLY"):  # 表を目で確かめるため、議案のPDFそのものを残す（予算書は文字が取れるので除く）
        if "予算" in label:
            pdf.unlink()
        print("PDF", key, label, flush=True); time.sleep(2)
        continue
    txt = d / f"{name}.txt"
    subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)], check=False)
    npages = int(re.search(r"Pages:\s+(\d+)", subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout or "Pages: 1")[1])
    if not txt.exists() or len(re.sub(r"\s", "", txt.read_text(encoding="utf-8", errors="replace"))) < 200 * npages:
        print("OCR", key, label, npages, "pages", flush=True)
        ocr(pdf, txt)
    pdf.unlink()
    index.setdefault(key, []).append({"label": label, "url": url, "file": f"{name}.txt"})
    print(key, label, flush=True); time.sleep(2)
if not os.environ.get("PDF_ONLY"):
    (out / f"index-{ONLY or 'all'}.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
