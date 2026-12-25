"""説明文が出典にしている市のページ（記者発表・議決結果）とPDFの本文を取って、保存する。
説明文の金額を、出典と突き合わせて確かめるために使う。サイトの公開には使わない。
使い方: python scripts/fetch_press.py 出力フォルダ
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) / "press"
OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "gikai-wakaru (https://gikai.tubehira.jp)"}

urls = sorted({s["url"].split("#")[0] for f in ROOT.glob("data/summaries/*/*.json")
               for s in json.loads(f.read_text(encoding="utf-8")).get("sources", [])
               if "city.hiratsuka.kanagawa.jp/" in s["url"]})
index = {}
for u in urls:
    name = re.sub(r"\W+", "_", u.split("/")[-1])
    if "/press/" in u:
        name = "press_" + name
    try:
        r = requests.get(u, headers=UA, timeout=90)
        r.raise_for_status()
        if u.endswith(".pdf"):
            pdf = OUT / f"{name}.pdf"
            pdf.write_bytes(r.content)
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
            if len(text.strip()) > 500:  # 文字が取れたらPDFは残さない。取れない画像PDFは議案書の保存分を使う
                pdf.unlink()
        else:
            r.encoding = r.apparent_encoding
            text = BeautifulSoup(r.text, "html.parser").get_text("\n")
        (OUT / f"{name}.txt").write_text(text, encoding="utf-8")
        index[u] = {"file": f"{name}.txt", "chars": len(text)}
        print(u, len(text))
    except Exception as x:  # 1つ失敗しても、ほかは続ける
        index[u] = {"error": str(x)[:200]}
        print("失敗", u, x)
    time.sleep(1.5)
(OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
