"""会議録検索システム（dbsr.jp）から、各定例会の本会議の会議録（本文）を取って保存する。

討論（各会派が賛成・反対の理由を述べる場面）は、最終日の本文にある。
取った本文は data/raw/minutes/<定例会>/ に保存し、parse_minutes.py で読む。
"""
import calendar
import datetime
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
OUT = ROOT / "data" / "raw" / "minutes"
BASE = "https://www.city.hiratsuka.kanagawa.dbsr.jp/"
UA = "gikai-wakaru (+https://github.com/shin280/gikai-wakaru)"
S = requests.Session()
S.headers["User-Agent"] = UA


def get(url: str) -> str:
    for _ in range(3):
        r = S.get(url, timeout=60)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After") or 120))
            continue
        r.raise_for_status()
        r.encoding = r.apparent_encoding
        time.sleep(10)  # 相手のサーバーに負担をかけない（短い間隔だと429になる）
        return r.text
    raise RuntimeError(f"429が続きました: {url}")


def nz(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


def is_due(year: int, month: int, today: datetime.date) -> bool:
    """会議録が公開されていそうな時期か。公開は定例会の約2か月後なので、翌々月の1日から取りに行く。"""
    return year * 12 + month + 2 <= today.year * 12 + today.month


def pending(today: datetime.date) -> list[dict]:
    """まだ取っていなくて、公開されていそうな定例会（新しい順）。"""
    out = []
    for sp in sorted((ROOT / "data" / "sessions").glob("*.json"), reverse=True):
        sess = json.loads(sp.read_text(encoding="utf-8"))
        if not (OUT / sess["key"] / "index.json").exists() and is_due(sess["year"], sess["month"], today):
            out.append(sess)
    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
    todo = pending(today)
    if not todo:
        print("新しく公開されていそうな会議録はないので、取りに行きません")
        return 0
    get(BASE)  # 最初の1回は429になりやすいので、ここで待つ
    done = 0
    for sess in todo:
        key, y, m = sess["key"], sess["year"], sess["month"]
        d = OUT / key
        if done >= 2:
            break  # 1回の実行で2定例会まで。残りは翌日以降に少しずつ取る
        done += 1
        reiwa = y - 2018
        start = f"{y if m > 1 else y - 1}-{(m - 1) or 12:02d}-01"
        end = f"{y}-{m:02d}-{calendar.monthrange(y, m)[1]}"
        url = f"{BASE}100000?Template=list&QueryType=new&CabinetName=hon&TermStart={start}&TermEnd={end}"
        docs, page = [], 0
        while url and page < 5:
            soup = BeautifulSoup(get(url), "html.parser")
            for a in soup.find_all("a", href=True):
                t = nz(a.get_text(" "))
                if "Template=document" in a["href"] and f"令和{reiwa}年{m}月定例会" in t and "本文" in t:
                    docs.append({"title": t, "url": urljoin(BASE, a["href"].split("#")[0])})
            nxt = soup.find("a", string=re.compile("次"))
            url = urljoin(BASE, nxt["href"]) if nxt and nxt.get("href") else None
            page += 1
        if not docs:
            print(f"{key}: 会議録がまだありません")
            continue
        d.mkdir(parents=True, exist_ok=True)
        # 最終日（第○日の数字が一番大きい日）の本文だけを取る
        def day(doc):
            mm = re.search(r"第(\d+)日", doc["title"])
            return int(mm.group(1)) if mm else 0
        last = max(docs, key=day)
        last["url"] = re.sub(r"dbsr\.jp/\d+\?", "dbsr.jp/100000?", last["url"])  # 検索ごとに変わる番号を固定する
        html = get(last["url"])
        (d / "last_day.html").write_text(html, encoding="utf-8")
        (d / "index.json").write_text(json.dumps({"last_day": last, "docs": docs}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{key}: {last['title']} を保存")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        # この手順は失敗しても全体は「成功」になるので、実行結果の画面に警告を出して気づけるようにする
        print(f"::warning title=会議録を取れませんでした::{e}", flush=True)
        raise
