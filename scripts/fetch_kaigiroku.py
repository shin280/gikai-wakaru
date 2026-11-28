"""会議録検索システム（dbsr.jp）から、定例会ごとの本会議と委員会の会議録の本文を取って、テキストで保存する。

説明ページの「資料からは分からないこと」を、市長の提案説明（本会議の初日）、総括質問、
委員会での質問と答弁で確かめるために使う。

保存先は引数のフォルダ（既定は kaigiroku_out/）。リポジトリには入れず、Actions の成果物として受け取る。
使い方: python scripts/fetch_kaigiroku.py [出力フォルダ] [定例会キー ...]
"""
import calendar
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://www.city.hiratsuka.kanagawa.dbsr.jp/"
S = requests.Session()
S.headers["User-Agent"] = "gikai-wakaru (+https://github.com/shin280/gikai-wakaru)"
# 本会議、常任委員会4つ、予算決算常任委員会、予算特別委員会、決算特別委員会
CABINETS = ["hon", "sk", "kk", "km", "tk", "yk", "y", "k"]


def get(url: str) -> str:
    for _ in range(4):
        try:
            r = S.get(url, timeout=90)
        except requests.RequestException:
            time.sleep(30)
            continue
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After") or 120))
            continue
        r.raise_for_status()
        r.encoding = r.apparent_encoding
        time.sleep(8)  # 相手のサーバーに負担をかけない
        return r.text
    raise RuntimeError(f"取れませんでした: {url}")


def nz(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


def window(y: int, m: int):
    """定例会の前の月の1日から、翌月の20日まで（委員会と決算特別委員会が定例会のあとにずれることがあるため）。12月は年末まで。"""
    start = f"{y if m > 1 else y - 1}-{(m - 1) or 12:02d}-01"
    if m == 12:
        end = f"{y}-12-31"
    else:
        end = f"{y}-{m + 1:02d}-20"
    return start, end


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "kaigiroku_out"
    only = set(sys.argv[2:])
    out.mkdir(parents=True, exist_ok=True)
    get(BASE)
    for sp in sorted((ROOT / "data" / "sessions").glob("*.json")):
        sess = json.loads(sp.read_text(encoding="utf-8"))
        key, y, m = sess["key"], sess["year"], sess["month"]
        if only and key not in only:
            continue
        d = out / key
        d.mkdir(parents=True, exist_ok=True)
        reiwa = y - 2018
        start, end = window(y, m)
        index = []
        for cab in CABINETS:
            url = f"{BASE}100000?Template=list&QueryType=new&CabinetName={cab}&TermStart={start}&TermEnd={end}"
            page = 0
            while url and page < 5:
                soup = BeautifulSoup(get(url), "html.parser")
                for a in soup.find_all("a", href=True):
                    t = nz(a.get_text(" "))
                    if "Template=document" not in a["href"] or "本文" not in t:
                        continue
                    if cab == "hon" and f"令和{reiwa}年{m}月定例会" not in t:
                        continue  # 臨時会などは除く
                    doc_url = re.sub(r"dbsr\.jp/\d+\?", "dbsr.jp/100000?", urljoin(BASE, a["href"].split("#")[0]))
                    if any(x["url"] == doc_url for x in index):
                        continue
                    index.append({"cabinet": cab, "title": t, "url": doc_url})
                nxt = soup.find("a", string=re.compile("次"))
                url = urljoin(BASE, nxt["href"]) if nxt and nxt.get("href") else None
                page += 1
        for i, doc in enumerate(index, 1):
            fn = d / f"{i:02d}_{doc['cabinet']}.txt"
            if fn.exists():
                continue
            soup = BeautifulSoup(get(doc["url"]), "html.parser")
            main_ = soup.find(id="contents") or soup.body or soup
            text = main_.get_text("\n")
            text = re.sub(r"\n\s*\n+", "\n", text)
            mdate = re.search(r"\d{4}-\d{2}-\d{2}", text)
            doc["date"] = mdate.group(0) if mdate else ""
            doc["file"] = fn.name
            fn.write_text(f"{doc['title']}\n{doc['url']}\n{doc['date']}\n\n{text}", encoding="utf-8")
            print(key, doc["cabinet"], doc["title"], doc["date"], len(text), flush=True)
        (d / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
