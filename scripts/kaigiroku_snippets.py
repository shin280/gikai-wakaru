"""説明ページの「分からないこと」を会議録で確かめるための抜き出し（作業用。サイトの生成には使わない）。

kaigiroku-data ブランチの会議録テキストから、議案ごとに関係する箇所を抜き出して表示する。
使い方: python scripts/kaigiroku_snippets.py <会議録フォルダ> <定例会キー> [議案id ...]
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def nz(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"[ \t　]+", " ", s)


ACCOUNT_RE = re.compile(r"(一般会計|[^\s、。「」（）]{2,14}?(?:特別会計|事業会計))")


def load_docs(folder: Path):
    idx = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    docs = []
    for x in idx:
        f = folder / x.get("file", "")
        if x.get("file") and f.exists():
            body = nz(f.read_text(encoding="utf-8"))
            docs.append({**x, "text": body})
    return docs


def windows(text: str, pat: str, before=150, after=2200, limit=3):
    out = []
    for m in re.finditer(re.escape(pat), text):
        out.append(text[max(0, m.start() - before): m.start() + after])
        if len(out) >= limit:
            break
    return out


def seg_committee(t: str, label: str, cap: int):
    """委員会：「議案第N号「…」を議題」から、次の区切り線まで。"""
    out, ends = [], set()
    for m in re.finditer(re.escape(label) + r"[「(（ ]", t):
        ctx = t[m.start(): m.start() + 160]
        if "議題" not in ctx:
            continue
        end = t.find("─────", m.start())
        if end in ends:
            continue
        ends.add(end)
        seg = t[m.start(): end if end > 0 else m.start() + cap]
        seg = re.sub(r"\n\s*\d+:\s*\n", "\n", seg)
        if re.search(r"質疑はありませんか。\s*\(「なし」", seg[:400]):
            out.append("（質疑なし）")
        else:
            out.append(seg[:cap])
    return out


def seg_report(t: str, label: str):
    """最終日の委員長報告で、この議案に触れた一文のまとまり（次の「次に、」まで）。"""
    out = []
    for m in re.finditer(r"(まず|次に|最後に)、(議案|認|請願|陳情|報告|会議案)[^。]{0,200}?" + re.escape(label), t):
        end = t.find("次に、", m.end())
        out.append(t[m.start(): (end if 0 < end - m.start() < 700 else m.start() + 500)])
        if len(out) >= 1:
            break
    return out


def seg_proposal(t: str, it: dict, label: str):
    """初日の市長の提案説明から、この議案の部分だけ。"""
    base = t.find("提案理由")
    acc = ACCOUNT_RE.search(re.sub(r"^令和\d+年度(平塚市)?", "", nz(it["title"])).replace("平塚市", ""))
    if acc and "予算" in it["title"]:
        for k in (acc.group(1) + "では", acc.group(1) + "につきましては", acc.group(1) + "は"):
            i = t.find(k, base if base > 0 else 0)
            if i >= 0:
                j = t.find("次に、", i + 5)
                return t[i: (j if 0 < j - i < 900 else i + 700)]
    i = t.find(label + "「", base if base > 0 else 0)
    if i < 0:
        i = t.find(label, base if base > 0 else 0)
    if i < 0:
        return ""
    j = t.find("次に、", i + 5)
    return t[max(0, i - 5): (j if 0 < j - i < 1500 else i + 900)]


SEEN = {}


def snippets(docs, it, cap=1500):
    label = nz(it["label"])
    res = []
    for d in docs:
        t = d["text"]
        name = f'{d["title"]}（{d.get("date","")}）'
        if d["cabinet"] == "hon" and "第1日" in d["title"]:
            x = seg_proposal(t, it, label)
            if x:
                res.append((name + " 市長の提案説明", x))
        elif d["cabinet"] != "hon":
            for x in seg_committee(t, label, cap):
                res.append((name, x))
        else:
            for x in seg_report(t, label):
                res.append((name + " 委員長報告", x))
            i = t.find(label + "「", t.find("追加提案") if "追加提案" in t else len(t))
            if i >= 0 and "であります" in t[i: i + 120]:
                j = t.find("次に、", i + 5)
                res.append((name + " 追加の提案説明", t[i: (j if 0 < j - i < 800 else i + 600)]))
    qa = [(n, x) for n, x in res if "委員長報告" not in n and "提案説明" not in n and x != "（質疑なし）"]
    other = [(n, x) for n, x in res if (n, x) not in qa and x != "（質疑なし）"]
    if not qa and any(x == "（質疑なし）" for n, x in res):
        other.append(("委員会", "（質疑なし）"))
    out = []
    for n, x in other + qa[:2]:
        k = re.sub(r"\s+", "", x)[:300]
        if k in SEEN and "提案説明" not in n:
            out.append((n, f"（{SEEN[k]}と同じ部分）"))
        else:
            SEEN.setdefault(k, it["label"])
            out.append((n, x))
    return out


def main():
    folder = Path(sys.argv[1]) / sys.argv[2]
    key = sys.argv[2]
    ids = set(sys.argv[3:])
    sess = json.loads((DATA / "sessions" / f"{key}.json").read_text(encoding="utf-8"))
    docs = load_docs(folder)
    for d in docs:
        print("DOC", d["title"], d.get("date", ""), d["url"])
    for it in sess["items"]:
        sp = DATA / "summaries" / key / f'{it["id"]}.json'
        if not sp.exists():
            continue
        sm = json.loads(sp.read_text(encoding="utf-8"))
        if not sm.get("unknowns") or (ids and it["id"] not in ids):
            continue
        print("=" * 80)
        print(it["id"], it["label"], it["title"], "／分からないこと:", sm["unknowns"])
        for name, x in snippets(docs, it):
            print("---", name)
            print(re.sub(r"\s+", " ", x).strip())


if __name__ == "__main__":
    main()
