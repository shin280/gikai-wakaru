"""できあがった site/ を検査する。問題があれば終了コード1。使い方: check.py [追加で開くページ ...]"""
import functools, http.server, json, os, re, sys, threading, unicodedata
from pathlib import Path
from urllib.parse import unquote, urldefrag, urlparse

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[3]
SITE = ROOT / "site"
HOST = "gikai.tubehira.jp"
SHOTS = Path("/tmp/verify")
errors = []


def ng(msg):
    errors.append(msg)


def target(page, href):
    """サイト内リンクなら、対応するファイルを返す"""
    u = urlparse(urldefrag(href)[0])
    if u.scheme in ("http", "https"):
        if u.netloc != HOST:
            return None
        p = SITE / unquote(u.path).lstrip("/")
    elif u.scheme or u.netloc or not u.path:
        return None
    else:
        path = unquote(u.path)
        p = SITE / path.lstrip("/") if path.startswith("/") else page.parent / path
    return p / "index.html" if p.is_dir() or str(u.path).endswith("/") else p


def debates():
    """討論の立場。会議録を読んで確かめた正解表（debates.json）、会派の賛否、議案の番号と突き合わせる。"""
    truth = json.loads(Path(__file__).with_name("debates.json").read_text("utf-8"))
    for f in sorted((ROOT / "data/minutes").glob("*.json")):
        k, ds = f.stem, json.loads(f.read_text("utf-8"))["debates"]
        got = [[d["bill"], d["speaker"], d["stance"]] for d in ds]
        if k not in truth:
            ng(f"討論 {k}: {len(got)}件がまだ正解表にない。会議録を読んで立場を確かめ、debates.json に足す")
        elif got != truth[k]:
            for x in [x for x in got if x not in truth[k]] + [x for x in truth[k] if x not in got]:
                ng(f"討論 {k}: 正解表と違う {x}")
        items = {i["id"] for i in json.loads((ROOT / f"data/sessions/{k}.json").read_text("utf-8"))["items"]}
        for b in sorted({d["bill"] for d in ds} - items):
            ng(f"討論 {k}: {b} が議案の一覧にない（ページに「討論はありません」と出てしまう）")
        vf = ROOT / f"data/votes/{k}.json"
        if not vf.exists():
            continue
        v = json.loads(vf.read_text("utf-8"))
        for d in ds:
            ab = next((g["abbr"] for g in v["groups"] if not g.get("independent") and g["name"] in d["intro"]), None)
            side = [x for x in ((v["votes"].get(d["bill"]) or {}).get(ab) or {}) if x in ("賛成", "反対")]
            if len(side) == 1 and d["stance"] in ("賛成", "反対") and d["stance"] != side[0]:
                ng(f"討論 {k}: {d['bill']} {d['speaker']} は{d['stance']}、会派は{side[0]}")


def votes():
    """会派ごとの賛否。議会だよりの原本の画像と1マスずつ照合した正解表（votes.json）と突き合わせる。"""
    sign = {"賛成": "○", "反対": "×", "欠席": "欠", "退席": "退", "なし": "-"}
    truth = json.loads(Path(__file__).with_name("votes.json").read_text("utf-8"))
    for f in sorted((ROOT / "data/votes").glob("*.json")):
        k, d = f.stem, json.loads(f.read_text("utf-8"))
        got = {b: " ".join(a + "".join(sign[x] + (str(n) if n else "") for x, n in c.items()) for a, c in r.items()) for b, r in d["votes"].items()}
        if k not in truth:
            ng(f"賛否 {k}: {len(got)}件がまだ正解表にない。議会だよりのPDFを見て確かめ、votes.json に足す")
            continue
        for b in sorted(set(got) | set(truth[k])):
            if got.get(b) != truth[k].get(b):
                ng(f"賛否 {k} {b}: いまは {got.get(b)}、正解は {truth[k].get(b)}")
        ids = {i["id"] for i in json.loads((ROOT / f"data/sessions/{k}.json").read_text("utf-8"))["items"]}
        for b in sorted(set(got) - ids):
            ng(f"賛否 {k}: {b} が議案の一覧にない")


DATE_RE = re.compile(r"(?:(?:令和|平成|昭和)(?:元|\d+)|\d{4})年\d+月(?:\d+日)?|\d+月\d+日")
NAME_RE = re.compile(
    r"(?:株式会社|有限会社|合同会社|財団法人|社団法人|社会福祉法人|非営利活動法人|NPO法人)[^\s、。「」（）()をがはにのとでも\"]{1,25}"
    r"|[^\s、。「」（）()をがはにのとでも\"]{1,20}(?:株式会社|有限会社|共同企業体)"
    r"|[一-龥々ヶ]{1,4}[一-龥々ぁ-んァ-ヶ]{1,5}(?:さん|氏|議員|委員)(?![会長一-龥])")


def facts_of(sm):
    text = json.dumps({k: v for k, v in sm.items() if k != "sources"}, ensure_ascii=False)
    text = unicodedata.normalize("NFKC", text).replace(" ", "")
    found = {m[0] for r in (DATE_RE, NAME_RE) for m in r.finditer(text)}
    # 「監査委員」「市議会議員」など、人の名前でないもの
    return {x for x in found if not re.search(r"(?:会|監査|特別|患者|[のでを]|^新しい).*(?:さん|氏|議員|委員)$|^(?:衆)?議院?議員$", x)}


def facts():
    """説明文の日付と名前。市の資料と突き合わせた正解表（facts.json）に無いものと、議決の言葉の取り違え。"""
    truth = json.loads(Path(__file__).with_name("facts.json").read_text("utf-8"))
    for f in sorted((ROOT / "data/summaries").glob("*/*.json")):
        sm = json.loads(f.read_text("utf-8"))
        where = f"{f.parent.name} {f.stem}"
        new = sorted(facts_of(sm) - set(truth.get(f"{f.parent.name}/{f.stem}", [])))
        if new:
            ng(f"日付・名前 {where}: {'、'.join(new)} は未確認。市の資料で確かめて facts.json に足す")
        items = json.loads((ROOT / f"data/sessions/{f.parent.name}.json").read_text("utf-8"))["items"]
        result = next((i.get("result") or "" for i in items if i["id"] == f.stem), "")
        easy = sm.get("headline", "") + "".join(p.get("easy") or "" for p in sm["points"])
        for w in re.findall(r"議会[はがで]、?(認定|可決|否決|承認|同意|不採択|採択)(?:され|し)ました", easy):
            if result and w not in result:
                ng(f"議決 {where}: 結果は「{result}」なのに「{w}」と書いている")
        if re.search(r"\d日より後", easy):
            ng(f"日付 {where}: 「より後」はその日を含まない。「以後」なら「以降」と書く")


def titles():
    """件名の崩れ（途中の空白、ひらがなの混ざり、途中で切れた件名）。"""
    for f in sorted((ROOT / "data/sessions").glob("*.json")):
        for i in json.loads(f.read_text("utf-8"))["items"]:
            t = i["title"]
            if re.search(r"\s{2,}|関すめ|費に関する|改正す$|[〔(（]\s", t):
                ng(f"件名 {f.stem} {i['id']}: 崩れている「{t}」")


def amounts():
    """説明文の金額。市の資料と突き合わせた正解表（amounts.json）に無い金額があれば知らせる。"""
    truth = json.loads(Path(__file__).with_name("amounts.json").read_text("utf-8"))
    for f in sorted((ROOT / "data/summaries").glob("*/*.json")):
        sm = json.loads(f.read_text("utf-8"))
        text = unicodedata.normalize("NFKC", json.dumps({k: v for k, v in sm.items() if k != "sources"}, ensure_ascii=False)).replace(" ", "")
        got = {m[0] for m in re.finditer(r"(?:\d[\d,.]*[億万千]*)+円", text)}
        new = sorted(got - set(truth.get(f"{f.parent.name}/{f.stem}", [])))
        if new:
            ng(f"金額 {f.parent.name} {f.stem}: {'、'.join(new)} は未確認。市の資料で確かめて amounts.json に足す")
        for x in sorted(got):
            if re.fullmatch(r"\d[\d,]*万円", x) and int(re.sub(r"\D", "", x)) >= 10000:
                ng(f"金額 {f.parent.name} {f.stem}: {x} は億を使って書く")


def static():
    pages = sorted(SITE.rglob("*.html"))
    items = sum(len(json.loads(f.read_text("utf-8"))["items"]) for f in (ROOT / "data/sessions").glob("*.json"))
    bills = len(list((SITE / "b").glob("*.html")))
    index = json.loads((SITE / "search.json").read_text("utf-8"))
    if not items or len(index) != items:
        ng(f"検索の件数 {len(index)} が、議案の件数 {items} と合わない")
    if bills < items:
        ng(f"議案のページ {bills} が、議案の件数 {items} より少ない")
    broken = {}
    for p in pages:
        rel = p.relative_to(SITE)
        s = BeautifulSoup(p.read_text("utf-8"), "html.parser")
        if re.match(r"google[0-9a-f]+\.html$", p.name):
            continue
        if not (s.title and s.title.get_text(strip=True)):
            ng(f"{rel}: タイトルがない")
        if not s.find("h1"):
            ng(f"{rel}: 大見出し（h1）がない")
        for tag, at in (("a", "href"), ("img", "src"), ("link", "href"), ("script", "src")):
            for x in s.find_all(tag):
                f = target(p, x.get(at) or "")
                if f and not f.exists():
                    broken.setdefault(x[at], rel)
        for x in s(["script", "style"]):
            x.extract()
        text = s.get_text(" ")
        for pat in (r"\{root\}", r"\bNone\b", r"\bundefined\b", r"\bNaN\b", r"Traceback"):
            if re.search(pat, text):
                ng(f"{rel}: 組み立て失敗の跡「{pat}」")
        if re.search("[\U0001F300-\U0001FAFF]", text):
            ng(f"{rel}: 絵文字がある")
    for h, rel in broken.items():
        ng(f"リンク切れ {h}（{rel} など）")
    for loc in re.findall(r"<loc>(.*?)</loc>", (SITE / "sitemap.xml").read_text("utf-8")):
        f = target(SITE / "index.html", loc)
        if f and not f.exists():
            ng(f"サイトマップにあるのにページがない {loc}")
    print(f"全ページの検査: {len(pages)}ページ、議案{items}件")
    return index


def browser(index, extra):
    from playwright.sync_api import sync_playwright

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"
    SHOTS.mkdir(parents=True, exist_ok=True)
    bad = next((d["u"] for d in index if d["r"] in ("否決", "不採択", "不同意", "不承認", "不認定")), None)
    plain = next((d["u"] for d in index if not d["h"]), None)
    pages = list(dict.fromkeys(["index.html", "giin.html", "about.html", "suji.html", "shikumi.html", "nendo/index.html", index[-1]["u"], *filter(None, (bad, plain)), *extra]))
    with sync_playwright() as pw:
        exe = next((c for c in ("/usr/bin/google-chrome", "/usr/bin/chromium") if os.path.exists(c)), None)
        b = pw.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 390, "height": 844}, locale="ja-JP")
        # 検査のアクセスを本番のアクセス数に足さないよう、外への通信はすべて止める
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: ng(f"JavaScriptのエラー {pg.url}: {e}"))
        for u in pages:
            r = pg.goto(base + u)
            if not r or r.status != 200:
                ng(f"{u}: 開けない")
                continue
            w = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
            if w > 1:
                ng(f"{u}: スマホの幅で横に{w}pxはみ出す")
            if pg.evaluate("[...document.querySelectorAll('td,th')].some(e => !['table-cell', 'none'].includes(getComputedStyle(e).display))"):
                ng(f"{u}: 表のマスの並びが崩れている")
            pg.screenshot(path=SHOTS / (u.replace("/", "_") + ".png"))
            if pg.locator("#b-detail").count():
                pg.click("#b-detail")
                if not pg.evaluate("document.body.classList.contains('is-detail')"):
                    ng(f"{u}: 「詳しく」に切り替わらない")
        pg.goto(base + "index.html")
        pg.wait_for_load_state("networkidle")
        res = pg.locator("#results")
        pg.fill("#q", "公民館")
        n = res.locator(".item").count()
        if not n:
            ng("検索「公民館」で1件も出ない")
        pg.screenshot(path=SHOTS / "search.png")
        pg.fill("#q", "ぬるぽ該当なし")
        if res.locator(".item").count() or "見つかりませんでした" not in res.inner_text():
            ng("見つからないときの案内が出ない")
        pg.fill("#q", "<img src=x onerror=alert(1)>")
        if res.locator("img").count():
            ng("検索の文字がHTMLとして動いてしまう")
        pg.fill("#q", "")
        pg.locator(".fbtn").first.click()
        if not res.locator(".item").count():
            ng("分野ボタンで1件も出ない")
        b.close()
    srv.shutdown()
    print(f"ブラウザの検査: {len(pages)}ページ、検索「公民館」{n}件、写真は {SHOTS}")


if __name__ == "__main__":
    debates()
    votes()
    titles()
    amounts()
    facts()
    browser(static(), sys.argv[1:])
    for m in errors[:60]:
        print("NG", m)
    print(f"結果: {'問題なし' if not errors else f'{len(errors)}件の問題'}")
    sys.exit(bool(errors))
