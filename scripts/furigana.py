"""漢字にふりがな（ruby）を付ける。小学生モードで表示する。

読みは <r-b r="よみ">漢字</r-b> の属性に入れておき、小学生モードにしたときだけ画面側で ruby に直す。
（最初から ruby にすると、AIや検索の読み取りで「平塚()市議会()」のように空のカッコが挟まるため）

読みは形態素解析（fugashi + unidic-lite）で自動で付けるので、
地名・人名などで読みが違うことがある。
"""
import re
from functools import lru_cache

try:
    import fugashi
    _TAGGER = fugashi.Tagger()
except Exception:  # 入っていなければ、ふりがなは付けない
    _TAGGER = None

KANJI = re.compile(r"[㐀-鿿々]")
SPLIT = re.compile(r"(<script\b.*?</script>|<style\b.*?</style>|<textarea\b.*?</textarea>|<!--.*?-->|<[^>]+>)", re.S | re.I)

# 読みを直したい言葉（自動の読みが違うもの。平塚の地名など）
FIX = {
    "市議会": "しぎかい", "元島": "もとしま", "平塚": "ひらつか", "日本": "にほん",
    "真土": "しんど", "大神": "おおかみ", "金目": "かなめ", "吉沢": "きさわ", "花水": "はなみず",
    "崇善": "すうぜん", "南原": "みなみはら", "公所": "ぐぞ", "纒": "まとい", "河内": "こうち",
    "達上ケ丘": "たんじょうがおか", "夕陽ケ丘": "ゆうひがおか", "龍城ケ丘": "りゅうじょうがおか",
    "黒部丘": "くろべおか", "浅間町": "せんげんちょう", "見附町": "みつけちょう", "札場町": "ふだばちょう",
    "宮松町": "みやまつちょう", "紅谷町": "べにやちょう", "明石町": "あかしちょう", "八重咲町": "やえざきちょう",
    "錦町": "にしきちょう", "代官町": "だいかんちょう", "宝町": "たからちょう", "松風町": "まつかぜちょう",
    "桃浜町": "ももはまちょう", "老松町": "おいまつちょう", "豊原町": "とよはらちょう", "千石河岸": "せんごくがし",
    "天沼": "あまぬま", "東八幡": "ひがしやわた", "西八幡": "にしやわた", "八幡山": "はちまんやま",
    "久領堤": "くりょうづつみ", "撫子原": "なでしこはら", "菫平": "すみれだいら", "根坂間": "ねざかま",
    "出縄": "いでなわ", "高村": "たかむら", "小鍋島": "こなべしま",
    # ここから下は郵便番号の町名一覧と突き合わせたもの（2026-12-28）
    "入野": "いの", "榎木町": "えのきちょう", "上平塚": "かみひらつか", "豊田": "とよだ", "下島": "しもじま",
    "諏訪町": "すわちょう", "千須谷": "せんずや", "立野町": "たつのちょう", "田村": "たむら", "堤町": "つつみちょう",
    "唐ケ原": "とうがはら", "豊田打間木": "とよだうちまぎ", "豊田平等寺": "とよだびょうどうじ", "中里": "なかざと",
    "中堂": "なかどう", "中原下宿": "なかはらしもじゅく", "虹ケ浜": "にじがはま", "東中原": "ひがしなかはら",
    "日向岡": "ひなたおか", "八千代町": "やちよちょう",
}
_FIXRE = re.compile("(" + "|".join(sorted(map(re.escape, FIX), key=len, reverse=True)) + ")")


def _hira(s: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s)


def _kana(c: str) -> bool:
    return "ぁ" <= c <= "ゖ" or "ァ" <= c <= "ヶ" or c == "ー"


def _ruby(surface: str, reading: str) -> str:
    s, r = surface, _hira(reading)
    pre = suf = ""
    while s and r and _kana(s[-1]) and _hira(s[-1]) == r[-1]:
        suf = s[-1] + suf
        s, r = s[:-1], r[:-1]
    while s and r and _kana(s[0]) and _hira(s[0]) == r[0]:
        pre += s[0]
        s, r = s[1:], r[1:]
    if not s or not r or s == r:
        return surface
    return f'{pre}<r-b r="{r}">{s}</r-b>{suf}'


def _tok(t: str) -> str:
    out = []
    ws = list(_TAGGER(t))
    for i, w in enumerate(ws):
        sf = w.surface
        sp = getattr(w, "white_space", "") or ""
        if not KANJI.search(sf):
            out.append(sp + sf)
            continue
        kana = getattr(w.feature, "kana", None)
        if sf == "何" and i + 1 < len(ws) and ws[i + 1].surface[:1] in "がをもでかのに":
            kana = "ナニ"
        out.append(sp + (_ruby(sf, kana) if kana and kana != "*" else sf))
    return "".join(out)


@lru_cache(maxsize=200000)
def _text(t: str) -> str:
    if not KANJI.search(t):
        return t
    out = []
    for i, seg in enumerate(_FIXRE.split(t)):
        if i % 2:
            out.append(f'<r-b r="{FIX[seg]}">{seg}</r-b>')
        elif seg:
            out.append(_tok(seg) if KANJI.search(seg) else seg)
    return "".join(out)


def add(html: str) -> str:
    """HTMLの文字の部分だけに、ふりがなを付ける（タグ・スクリプトはそのまま）。"""
    if _TAGGER is None:
        return html
    parts = SPLIT.split(html)
    out = []
    in_ruby = 0
    for p in parts:
        if not p:
            continue
        if p.startswith("<"):
            low = p[:6].lower()
            if low.startswith("<ruby"):
                in_ruby += 1
            elif low.startswith("</ruby"):
                in_ruby -= 1
            out.append(p)
        elif in_ruby:
            out.append(p)
        else:
            out.append(_text(p))
    return "".join(out)
