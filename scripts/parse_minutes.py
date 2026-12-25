"""会議録（最終日の本文）から討論を取り出し、議案ごとに data/minutes/<定例会>.json に保存する。

議長の「日程第○、議案第○号…を議題といたします」で、いま扱っている議案を知り、
「討論を行います」から採決までの「○番 ○○議員」の発言を討論として取る。
"""
import json
import re
import unicodedata
from pathlib import Path

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "minutes"
OUT = ROOT / "data" / "minutes"
NUM = r"[0-9０-９]+"


def nz(s):
    return unicodedata.normalize("NFKC", s)


def bill_ids(text: str) -> list[str]:
    """「議案第35号、第38号及び議案第42号」から 議案35, 議案38, 議案42 を取る。"""
    t = nz(text)
    out = []
    for m in re.finditer(r"(会議案|議案|請願|陳情|認)第(\d+)号((?:\s*(?:、|及び|並びに|,)\s*第\d+号)*)", t):
        kind = m.group(1)
        nums = [m.group(2)] + re.findall(r"第(\d+)号", m.group(3))
        out += [f"{kind}{int(n)}" for n in nums]
    return list(dict.fromkeys(out))


def stance_for(paragraphs: list[str], bid: str) -> str:
    kind, num = re.match(r"(\D+)(\d+)", bid).groups()
    if kind in ("請願", "陳情"):
        head = nz("".join(paragraphs[:2]))
        if re.search(r"趣旨採択での立場", head):
            return "趣旨採択を求める"
        # 「委員長報告の不採択に反対し、採択に賛成」は、採択を求める意見
        if re.search(r"(?<!不)(?<!趣旨)採択(すべき|を求め|に賛成)", head) or re.search(r"不採択(と?する?こと)?(に対し、?|に)反対", head):
            return "採択を求める"
        if "不採択" in head and "賛成" in head:
            return "不採択に賛成"
    # 「第17号に賛成し、第18号及び第19号に反対」のように、1回の発言で議案ごとに立場が違うことがある。
    # 賛成・反対の言葉の直前に名前が出た議案だけを、その立場とみなす。冒頭で分からなければ、結びの言葉を見る。
    for part in (paragraphs[:1], paragraphs[-1:], paragraphs[-2:], paragraphs[:2]):
        text = nz("".join(part))
        named, last, any_bill = "", 0, bool(re.search(r"第\d+号", text))
        words = []
        for m in re.finditer(r"(反対|賛成)(?!運動|多数|少数|者|された|される)", text):
            words.append(m[1])
            if re.search(rf"第{num}号", text[last:m.start()]):
                named = named or m[1]
            last = m.end()
        if named:
            return named
        if words and not any_bill and len(set(words)) == 1:  # 議案名を言わず「反対の立場で」とだけ述べた
            return words[0]
        if words and part == paragraphs[-1:] and "本請願" in text:
            return words[-1]
    return ""


def group_vote(key: str, bid: str, head: str) -> str:
    """発言の最初に名乗った会派が、その議案に賛成・反対のどちらだったか（議会だより）。割れたとき・分からないときは空。"""
    f = ROOT / "data" / "votes" / f"{key}.json"
    if not f.exists():
        return ""
    v = json.loads(f.read_text(encoding="utf-8"))
    g = next((x["abbr"] for x in v["groups"] if not x.get("independent") and x["name"] in head), None)
    got = (v["votes"].get(bid) or {}).get(g) or {}
    side = [k for k in got if k in ("賛成", "反対")]
    return side[0] if len(side) == 1 else ""


def split_ids(bid: str, head: str, ids: set) -> list[str]:
    """請願第4号が「第4号-1」「第4号-2」に分けて採決されたとき、どちらへの討論かを発言の最初の段落から決める。"""
    subs = sorted(i for i in ids if i.startswith(bid + "-"))
    if bid in ids or not subs:
        return [bid]
    num = re.search(r"\d+", bid)[0]
    said = re.findall(rf"第{num}号-(\d+)", nz(head)) or re.findall(r"請願項目の(\d+)", nz(head))
    hit = [x for x in subs if x.split("-")[1] in said]
    return hit or subs


def excerpt(paragraphs: list[str], bid: str, limit: int = 260) -> str:
    """その議案に触れた段落から、理由が書かれていそうな部分を抜き出す（会議録の文のまま）。"""
    kind, num = re.match(r"(\D+)(\d+)", bid).groups()
    pat = re.compile(rf"第{num}号")
    idx = next((i for i, p in enumerate(paragraphs) if pat.search(nz(p))), 0)
    # 結びの「よって、第○号に反対の討論といたします」には理由がないので使わない。番号のかわりに件名で話し始めることもある
    tm = re.search(rf"第{num}号「(.+?)」", nz(paragraphs[idx]))
    closing = re.compile(r"^(以上|よって|私、)|討論と(いた|させ)|討論をいた|反対表明")
    others = [i for i, p in enumerate(paragraphs) if i > idx and (pat.search(nz(p)) or (tm and tm[1] in nz(p))) and not closing.search(nz(p))]
    if not others and tm:  # 「よって第8号に反対。次に、「○○条例」についてです」のように、段落の途中から次の議案に移る形
        for i, p in enumerate(paragraphs):
            q = nz(p)
            at = q.find("次に、「" + tm[1])
            if i > idx and at >= 0:
                paragraphs = paragraphs[:i] + [q[at:]] + paragraphs[i + 1:]
                others = [i]
                break
    if others and len(set(re.findall(r"第(\d+)号", nz(paragraphs[idx])))) > 1:
        idx = others[0]  # 冒頭で何件も並べたときは、その議案の話を始めた段落に進む
    # 「○○を代表し、～討論を行います」だけの段落は飛ばして、理由の段落から始める
    if re.search(r"討論(を行い|をし|をいた)", nz(paragraphs[idx])) and idx + 1 < len(paragraphs):
        idx += 1
    text = ""
    for p in paragraphs[idx: idx + 4]:
        text += p.strip()
        if len(text) >= limit:
            break
    return text[:limit] + ("…" if len(text) > limit else "")


def parse(html: str, ids: set = frozenset()) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    body = soup.get_text("\n")
    start = body.find("↓最初のヒットへ")
    body = body[start:] if start >= 0 else body
    # 「◯発言者　　本文」ごとに分ける
    speeches = re.split(r"\n\s*\d+:\s*\n", body)
    current, debating, out = [], False, []
    for sp in speeches:
        m = re.search(r"◯(.+?)　　+(.*)", sp, re.S)
        if not m:
            continue
        who, text = m.group(1), m.group(2)
        if "議長" in who:
            now = bill_ids(text)
            if "議題" in text and "閉会中" in text and "継続審査" in text:  # 継続審査の申し出は、議長が番号を言わずに議題にする
                current = ["継続審査"]
                now = []
                debating = "討論はありませんか" in text
            if "議題" in text and now:
                current = now
            if "討論を行います" in text or "討論を行いますが" in text:
                debating = True
            elif "討論を終わります" in text or "採決を行います" in text or "これで討論を" in text:
                debating = False
            continue
        dm = re.match(rf"({NUM})番\s*(.+?)議員$", nz(who).strip())
        if debating and dm and current:
            name = dm.group(2).replace(" ", "")
            paras = [re.sub(r"\s+", "", p) for p in re.split(r"\n\s*\n", text) if p.strip()]
            mentioned = [b for b in bill_ids(text) if b in current] or current
            if current == ["継続審査"]:
                for b in bill_ids(paras[0]):
                    side = re.search(r"継続審査に(反対|賛成)", nz(paras[0]))
                    out.append({"bill": b, "speaker": name, "stance": f"継続審査に{side[1]}" if side else "",
                                "intro": paras[0][:120], "excerpt": excerpt(paras, b)})
                continue
            for b in [x for m_ in mentioned for x in split_ids(m_, paras[0], ids)]:
                out.append({"bill": b, "speaker": name, "stance": stance_for(paras, b),
                            "intro": paras[0][:120], "excerpt": excerpt(paras, b)})
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for d in sorted(RAW.glob("*")):
        f = d / "last_day.html"
        if not f.exists():
            continue
        idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
        ses = ROOT / "data" / "sessions" / f"{d.name}.json"
        ids = {i["id"] for i in json.loads(ses.read_text(encoding="utf-8"))["items"]} if ses.exists() else set()
        debates = parse(f.read_text(encoding="utf-8"), ids)
        for x in debates:  # 会派の賛否と食い違うときは、読み取り間違いかもしれないので立場を載せない
            gv = group_vote(d.name, x["bill"], x["intro"])
            if gv and x["stance"] in ("賛成", "反対") and x["stance"] != gv:
                print(f"要確認：{d.name} {x['bill']} {x['speaker']} 討論は{x['stance']}、会派は{gv}")
                x["stance"] = ""
        rec = {"key": d.name, "source": idx["last_day"], "debates": debates}
        (OUT / f"{d.name}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{d.name}: 討論 {len(debates)}件（{len({x['speaker'] for x in debates})}人）")


if __name__ == "__main__":
    main()
