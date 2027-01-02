"""data/ のJSONから静的サイトを site/ に作る。"""
import hashlib
import base64
import html
import re
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from tags import FIELDS, tags_for, topics_in  # noqa: E402
import ogp  # noqa: E402
import glossary
import furigana  # noqa: E402
DATA = ROOT / "data"
OUT = ROOT / "site"
DOMAIN = "gikai.tubehira.jp"
# 独自ドメインがつながるまでは GitHub Pages のアドレス。つながったら https://gikai.tubehira.jp にする
SITE_URL = "https://gikai.tubehira.jp"
# アクセス数（Supabase の gikai-wakaru-access プロジェクト。公開用のキーなので、ページに載せてよい）
SB_URL = "https://wwnerxasbcsvlvakmusg.supabase.co"
SB_KEY = "sb_publishable_BNqndJC-OfKxqQDiri9fWA_7wnOKCX6"
GC_CODE = SB_URL  # アクセス数の機能を有効にするかどうか
REPO = "shin280/gikai-wakaru"
SITE_NAME = "猫でもわかる平塚市議会"
OG_VER = "neko2"  # SNS用画像を変えたら上げる（XやLINEの古い画像のキャッシュを避けるため）

KIND_ORDER = ["議案", "認", "諮問", "会議案", "請願", "陳情", "報告"]
KIND_LABEL = {"議案": "議案", "認": "決算の認定", "諮問": "市長が議会に意見を聞いたこと（諮問）", "会議案": "議員が出した議案・意見書", "請願": "請願",
              "陳情": "陳情", "報告": "市からの報告"}
KIND_EN = {"議案": "Bills", "認": "Financial statements", "諮問": "Inquiries", "会議案": "Council proposals", "請願": "Petitions", "陳情": "Petitions", "報告": "Reports"}
GOOD = {"可決", "原案可決", "修正可決", "同意", "承認", "認定", "採択", "趣旨採択"}
BAD = {"否決", "不同意", "不承認", "不認定", "不採択"}

e = html.escape

CSS = (Path(__file__).resolve().parent / "style.css").read_text(encoding="utf-8")  # 見た目の指定

CAT_SVG = '<img class="cat" src="{root}cat-face-sm.png" alt="">'  # {root} はページの深さに合わせて置き換える

TOGGLE_JS = """<script>
(function(){var b=document.body,E=document.getElementById('b-easy'),D=document.getElementById('b-detail');if(!E)return;
function s(d){b.classList.toggle('is-detail',d);E.setAttribute('aria-pressed',!d);D.setAttribute('aria-pressed',d)}
E.onclick=function(){s(false)};D.onclick=function(){s(true)}})();
[].forEach.call(document.querySelectorAll('.copyurl'),function(b){b.onclick=function(){var u=b.getAttribute('data-url');function ok(){b.textContent='コピーしました'}if(navigator.clipboard){navigator.clipboard.writeText(u).then(ok,function(){prompt('このリンクをコピーしてください',u)})}else{prompt('このリンクをコピーしてください',u)}}});
(function(){var k=document.getElementById('kidbtn');if(!k)return;function u(){var on=document.body.classList.contains('kid');var m=document.querySelector('main'),n=document.querySelector('.kidnote');if(on&&!n&&m&&window.KIDNOTE){m.insertAdjacentHTML('afterbegin',KIDNOTE)}if(on){[].forEach.call(document.querySelectorAll('r-b'),function(x){var y=document.createElement('ruby'),t=document.createElement('rt');t.setAttribute('data-r',x.getAttribute('r'));while(x.firstChild)y.appendChild(x.firstChild);y.appendChild(t);x.parentNode.replaceChild(y,x)})}k.textContent=on?'小学生モードをやめる':'小学生モード';k.setAttribute('aria-pressed',on)}
k.onclick=function(){var on=document.body.classList.toggle('kid');try{localStorage.setItem('kid',on?'1':'0')}catch(e){}u();window.scrollTo(0,0)};u()})();
(function(){var a=document.querySelectorAll('.fgall');for(var i=0;i<a.length;i++)a[i].onclick=function(){var d=this.closest('section').querySelectorAll('details.fg'),op=this.textContent=='すべて開く';for(var j=0;j<d.length;j++)d[j].open=op;this.textContent=op?'すべて閉じる':'すべて開く'}})();
(function(){var o=document.getElementById('only');if(!o)return;function f(){document.body.classList.toggle('onlysm',o.checked)}o.onchange=f;f()})();
</script>"""


def with_csp(doc: str) -> str:
    """このページに書いた<script>だけが動くようにする決まり（CSP）を付ける。よそから差し込まれたスクリプトは動かない。"""
    hashes = sorted({"'sha256-" + base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode() + "'"
                     for s in re.findall(r"<script>(.*?)</script>", doc, re.S)})
    csp = ("default-src 'none'; script-src " + " ".join(hashes) + "; style-src 'unsafe-inline' https://fonts.googleapis.com; "
           "font-src https://fonts.gstatic.com; img-src 'self' data:; "
           f"connect-src 'self' {SB_URL}; base-uri 'none'; form-action 'none'")
    return doc.replace('<meta charset="utf-8">', f'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="{csp}"><meta name="referrer" content="strict-origin-when-cross-origin">', 1)


PAGES: list = []
TITLES: dict = {}
AUTHOR = {"@type": "Person", "name": "元島しん", "jobTitle": "平塚市議会議員", "url": f"{SITE_URL}/author.html", "image": f"{SITE_URL}/shin.jpg",
          "affiliation": {"@type": "GovernmentOrganization", "name": "平塚市議会"}, "sameAs": ["https://tubehira.jp/", "https://www.youtube.com/channel/UC3cnDK33dOxD3wBxF7PZrJw"]}


def item_list(name: str, entries: list) -> dict:
    """一覧ページ用の構造化データ（ItemList）。entries は (定例会, 議案) の並び。"""
    els = []
    for i, (s, it) in enumerate(entries, 1):
        sm = load_json(summary_path(s["key"], it["id"]))
        els.append({"@type": "ListItem", "position": i, "name": sm["headline"] if sm else it["title"],
                    "url": f'{SITE_URL}/b/{s["key"]}-{bill_slug(it["id"])}.html'})
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "numberOfItems": len(els), "itemListElement": els}


def crumbs(*items) -> dict:
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": f"{SITE_URL}/{u}"} for i, (n, u) in enumerate([("ホーム", "")] + list(items), 1)]}


GC_TAG = ("<script>(function(){if(navigator.webdriver)return;var p=location.pathname;if(p==='/index.html')p='/';"
          f"var H={{apikey:'{SB_KEY}','Content-Type':'application/json'}};"
          "try{if(!sessionStorage.getItem('rf')){sessionStorage.setItem('rf','1');var r=document.referrer,h='';try{h=new URL(r).hostname.toLowerCase()}catch(e){}"
          "if(h!==location.hostname){var s='direct';if(h){s='other';var R=[[/(^|\\.)google\\./,'google'],[/(^|\\.)yahoo\\./,'yahoo'],[/(^|\\.)bing\\.com$/,'bing'],[/duckduckgo\\.com$/,'duckduckgo'],"
          "[/(chatgpt\\.com|openai\\.com)$/,'chatgpt'],[/perplexity\\.ai$/,'perplexity'],[/gemini\\.google\\.com$/,'gemini'],[/copilot\\.microsoft\\.com$/,'copilot'],"
          "[/(^|\\.)(x\\.com|twitter\\.com|t\\.co)$/,'x'],[/(^|\\.)line\\.(me|naver\\.jp)$/,'line'],[/(^|\\.)(facebook\\.com|fb\\.com|fb\\.me)$/,'facebook'],[/instagram\\.com$/,'instagram'],"
          "[/(youtube\\.com|youtu\\.be)$/,'youtube'],[/threads\\.(net|com)$/,'threads'],[/tiktok\\.com$/,'tiktok'],[/(^|\\.)note\\.com$/,'note'],[/(^|\\.)tubehira\\.jp$/,'tubehira'],"
          "[/hiratsuka\\.kanagawa/,'hiratsuka_city']];"
          "if(h==='gemini.google.com')s='gemini';else for(var i=0;i<R.length;i++){if(R[i][0].test(h)){s=R[i][1];break}}}"
          f"fetch('{SB_URL}/rest/v1/rpc/ref',{{method:'POST',keepalive:true,headers:H,body:JSON.stringify({{s:s}})}}).catch(function(){{}})}}}}}}catch(e){{}}"
          "try{var k='hv'+new Date().toISOString().slice(0,10)+p;if(localStorage.getItem(k))return;localStorage.setItem(k,'1')}catch(e){}"
          f"fetch('{SB_URL}/rest/v1/rpc/hit',{{method:'POST',keepalive:true,headers:H,body:JSON.stringify({{p:p}})}}).catch(function(){{}})"
          "})();</script>")


def render_access(sessions) -> str:
    titles = json.dumps({k: v for k, v in TITLES.items()}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    body = f"""<h1>アクセス数</h1>
<p class="muted">このサイトがどれくらい見られているかを、そのまま公開しています。同じ人が同じ日に同じページを何度開いても、1回と数えます。</p>
<section>{h2('見られた回数', 'Page views')}<div class="stats">
<div class="stat"><b id="c-today">…</b><span>今日</span></div><div class="stat"><b id="c-week">…</b><span>この7日間</span></div><div class="stat"><b id="c-month">…</b><span>この30日間</span></div></div>
<p class="muted" id="c-total"></p></section>
<section>{h2('毎日の回数（30日間）', 'Daily')}<div id="c-daily" class="daily"></div></section>
<section>{h2('よく見られているページ', 'Top pages')}<table class="tbl" id="c-top"><tr><th>ページ</th><th>回数</th></tr></table></section>
<section>{h2('どこから来たか（30日間）', 'Where visitors come from')}<table class="tbl" id="c-ref30"><tr><th>来た場所</th><th>回数</th></tr></table>
<p class="muted" id="c-refnote"></p>
<details><summary>数え始めてからの合計</summary><table class="tbl" id="c-refall"><tr><th>来た場所</th><th>回数</th></tr></table></details></section>
<section>{h2('数え方', 'How')}<p>ページを開いたときに「どのページが、いつ開かれたか」だけを記録しています。「どこから来たか」は、サイトに入ってきたときに1回だけ、Google検索・X・LINEなどの大まかな種類だけを記録します。見ていたページのURLや検索した言葉は記録していません。IPアドレス、名前、メールアドレスなど、人を見分けられる情報は記録していません。Cookieも使っていません。</p></section>
<script>
(function(){{var T={titles};
function n(x){{return Number(x).toLocaleString('ja-JP')}}
function esc(x){{return String(x).replace(/[&<>"']/g,function(c){{return'&#'+c.charCodeAt(0)+';'}})}}
fetch('{SB_URL}/rest/v1/rpc/stats',{{method:'POST',headers:{{apikey:'{SB_KEY}','Content-Type':'application/json'}},body:'{{}}'}}).then(function(r){{return r.json()}}).then(function(d){{
document.getElementById('c-today').textContent=n(d.today);document.getElementById('c-week').textContent=n(d.week);document.getElementById('c-month').textContent=n(d.month);
document.getElementById('c-total').textContent='数え始めた日（'+(d.since||'-')+'）からの合計：'+n(d.total)+'回';
var mx=1;d.daily.forEach(function(x){{if(x.v>mx)mx=x.v}});
document.getElementById('c-daily').innerHTML=d.daily.length?d.daily.map(function(x){{return '<div class="drow"><span>'+x.d.slice(5).replace('-','/')+'</span><i style="width:'+Math.max(2,x.v/mx*100)+'%"></i><b>'+n(x.v)+'</b></div>'}}).join(''):'<p class="muted">まだ記録がありません。</p>';
document.getElementById('c-top').innerHTML+=d.top.map(function(x){{var q=x.p;if(!T[q])try{{q=decodeURIComponent(x.p)}}catch(e){{}}var k=Object.prototype.hasOwnProperty.call(T,q)?q:null;return k?'<tr><td><a href="'+(k==='/'?'index.html':k.slice(1).split('/').map(encodeURIComponent).join('/'))+'">'+esc(T[k])+'</a></td><td class="num">'+n(x.v)+'</td></tr>':''}}).join('');
var L={{google:'Google検索',yahoo:'Yahoo!検索',bing:'Bing検索',duckduckgo:'DuckDuckGo',chatgpt:'ChatGPT',perplexity:'Perplexity',gemini:'Gemini',copilot:'Copilot',x:'X（旧Twitter）',line:'LINE',facebook:'Facebook',instagram:'Instagram',youtube:'YouTube',threads:'Threads',tiktok:'TikTok',note:'note',tubehira:'tubehira.jp',hiratsuka_city:'平塚市のサイト',other:'そのほかのサイト',direct:'ブックマーク・直接入力・アプリなど'}};
function rows(a){{a=a||[];if(!a.length)return '<tr><td colspan="2" class="muted">まだ記録がありません。</td></tr>';var t=0;a.forEach(function(x){{t+=x.v}});return a.map(function(x){{return '<tr><td>'+esc(L[x.s]||x.s)+'</td><td class="num">'+n(x.v)+'（'+Math.round(x.v/t*100)+'%）</td></tr>'}}).join('')}}
document.getElementById('c-ref30').innerHTML+=rows(d.refs30);document.getElementById('c-refall').innerHTML+=rows(d.refs);
document.getElementById('c-refnote').textContent='数え始めた日：'+(d.ref_since||'これから')+'。1回の訪問につき1回だけ数えます。';
}}).catch(function(){{document.getElementById('c-total').textContent='いま数字を読み込めません。時間をおいて開いてください。'}})}})();
</script>"""
    return page("アクセス数", body, path="access.html", desc="猫でもわかる平塚市議会のアクセス数を公開しています。見られた回数（今日・7日間・30日間）、毎日の回数、よく見られているページ、どこから来たか。", ld=[crumbs(("アクセス数", "access.html"))])


def share_html(text: str, url: str) -> str:
    from urllib.parse import quote
    t = text if SITE_NAME in text else f"{text}｜{SITE_NAME}"
    return f"""<section class="share">{h2('共有する', 'Share')}<div class="chips" style="justify-content:flex-start">
<a class="chip" href="https://x.com/intent/post?text={quote(t)}&url={quote(url)}">Xで共有</a>
<a class="chip" href="https://social-plugins.line.me/lineit/share?url={quote(url)}">LINEで送る</a>
<a class="chip" href="https://www.facebook.com/sharer/sharer.php?u={quote(url)}">Facebookで共有</a>
<button type="button" class="chip copyurl" data-url="{e(url)}">リンクをコピー</button></div></section>"""


def write_llms(sessions):
    """AI（ChatGPT、Claude、Perplexity など）が読みやすいように、サイトの中身をテキストでまとめる。"""
    head = f"""# {SITE_NAME}

> 平塚市議会（神奈川県平塚市）で可決・否決されたこと、会派ごとの賛否を、市の公開資料をもとに、中学生にもわかる言葉で説明しているサイトです。運営は元島しん（平塚市議会議員）。説明はプログラムとAIで市の資料から作っています。正確な内容は各ページの「元の資料」（平塚市の公式資料）で確かめてください。

- 掲載範囲：{sessions[-1]['name'] if sessions else ''}から{sessions[0]['name'] if sessions else ''}まで、{kaisu(sessions)}、{sum(len(x['items']) for x in sessions)}件
- 会派ごとの賛否は、すべての会派を同じ形で、「ひらつか議会だより」の記載のとおりに載せています
- 更新：毎日、平塚市議会の「議決結果」のページを確かめて自動で更新

## 主なページ
- [トップ]({SITE_URL}/)
- [これから決まること（次の定例会）]({SITE_URL}/kore.html)
- [テーマから探す]({SITE_URL}/t/index.html)
- [地区・地名から探す]({SITE_URL}/area/index.html)
- [議会に参加する（傍聴・中継・請願）]({SITE_URL}/sanka.html)
- [議会の言葉の説明（用語集）]({SITE_URL}/yogo.html)
- [賛成と反対に分かれた議案の一覧]({SITE_URL}/wareta.html)
- [数字で見る平塚市議会（件数・全会一致の割合・当初予算の移り変わり）]({SITE_URL}/suji.html)
- [平塚市議会のしくみ（定例会の流れ・委員会・議案の決まり方）]({SITE_URL}/shikumi.html)
- [年度ごとのまとめ（その年度の予算・新しい条例・請願）]({SITE_URL}/nendo/index.html)
- [このサイトについて]({SITE_URL}/about.html)\n- [作った人（元島しん、平塚市議会議員）]({SITE_URL}/author.html)
- [全議案の説明（テキスト）]({SITE_URL}/llms-full.txt)

## 平塚市議会についてよくある質問
"""
    head += "".join(f"- {q} {a}\n" for q, a in gikai_faq(sessions))
    head += f"""
## テーマ・用語のページ
- テーマごと（国民健康保険、学校給食、下水道など）：{SITE_URL}/t/index.html
- 用語ごと（専決処分とは、補正予算とは など。平塚市議会での実例つき）：{SITE_URL}/yogo.html

## 引用するときのお願い
- このサイトの説明は、平塚市の公開資料をもとにした要約です。数字や固有名詞を引用するときは、各ページの「元の資料」にある平塚市の公式資料もあわせて示してください。

## 定例会
"""
    head += "".join(f"- [{x['name']}で決まったこと]({SITE_URL}/s/{x['key']}.html)：{len(x['items'])}件（テキスト版：{SITE_URL}/s/{x['key']}.txt）\n" for x in sessions)
    (OUT / "llms.txt").write_text(head, encoding="utf-8")
    full = [head.split("## 主なページ")[0]]
    for x in sessions:
        mark = len(full)
        full.append(f"\n## {x['name']}\n出典：{x.get('source', '')}\n")
        for it in x["items"]:
            sm = load_json(summary_path(x["key"], it["id"]))
            vf, v = votes_for(x["key"], it["id"])
            res = vote_headline(vf, v, it["result"]) if v else (it["result"] or "報告")
            url = f"{SITE_URL}/b/{x['key']}-{bill_slug(it['id'])}.html"
            full.append(f"\n### {sm['headline'] if sm else it['title']}\n- 正式な件名：{it['label']} {it['title']}\n- 結果：{res}\n")
            if sm:
                for p in sm.get("points", []):
                    if p.get("easy"):
                        full.append(f"- {p.get('title', '')}：{p['easy']}" + (f"（金額：{p['amount']}）" if p.get("amount") else "") + "\n")
            if sm and sm.get("why"):
                full.append(f"- なぜ必要か（市の説明）：{sm['why'] if isinstance(sm['why'], str) else ' '.join(map(str, sm['why']))}\n")
            full.append(f"- くわしく：{url}\n")
        (OUT / "s").mkdir(parents=True, exist_ok=True)
        (OUT / "s" / f"{x['key']}.txt").write_text(f"# 平塚市議会 {x['name']}で決まったこと（猫でもわかる平塚市議会）\n\nこのテキストは、平塚市の公開資料をもとにした要約です。引用するときは、各議案のページにある平塚市の公式資料もあわせて示してください。\nページ：{SITE_URL}/s/{x['key']}.html\n" + "".join(full[mark:]), encoding="utf-8")
    (OUT / "llms-full.txt").write_text("".join(full), encoding="utf-8")


KIDNOTE = '<p class="kidnote">小学生モード：漢字にふりがなを付けて、大事なところだけ見せています。ふりがなはコンピューターが自動で付けているので、読みがちがうことがあります。もとにもどすときは、ページの一番下のボタンをおしてください。</p>'


def page(title: str, body: str, depth: int = 0, desc: str = "", path: str = "", og: str = "og/index.png", ld: list | None = None, full_title: str = "") -> str:
    PAGES.append(path)
    TITLES['/' + path if path else '/'] = title
    root = "../" * depth
    from urllib.parse import quote as _q
    url = f"{SITE_URL}/{_q(path)}"
    meta = f"""<meta property="og:type" content="{'article' if path.startswith('b/') else 'website'}"><meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc or title)}">
<meta property="og:url" content="{e(url)}"><meta property="og:image" content="{SITE_URL}/{og}?v={OG_VER}"><meta name="twitter:image" content="{SITE_URL}/{og}?v={OG_VER}">
<meta name="twitter:card" content="summary_large_image"><link rel="canonical" href="{e(url)}">
<link rel="alternate" type="application/rss+xml" title="{SITE_NAME}" href="{SITE_URL}/feed.xml">"""
    if ld:
        meta += "".join('<script type="application/ld+json">' + json.dumps(x, ensure_ascii=False).replace("</", "<\\/") + "</script>" for x in ld)
    report = f"https://github.com/{REPO}/issues/new?title=" + e(f"間違いの報告：{title}")
    return with_csp(f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><meta name="google-site-verification" content="bX9xuzsDUPqjxCF-ETKBHsdZ_Mbf1htSMfB1A8gvwQc"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full_title or (title + "｜" + SITE_NAME))}</title><meta name="description" content="{e(desc or title)}">
{meta}
<link rel="icon" href="{root}favicon.png" type="image/png"><link rel="apple-touch-icon" href="{root}apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=BIZ+UDPMincho&family=Zen+Kaku+Gothic+New:wght@500;700;900&display=swap" rel="stylesheet">
<style>{CSS}</style>{GC_TAG if GC_CODE else ''}</head><body>
<script>try{{if(localStorage.getItem('kid')==='1')document.body.classList.add('kid')}}catch(e){{}}</script>
<header class="site"><div class="wrap"><a class="logo" href="{root}index.html">{CAT_SVG.replace("{root}", root)}<span>猫でもわかる</span>平塚市議会</a><span class="tagline">HIRATSUKA CITY COUNCIL, MADE EASY</span><nav class="hn" aria-label="メニュー"><a href="{root}index.html">ホーム</a><a href="{root}index.html#find">探す</a><a href="{root}index.html#sessions">定例会</a><a href="{root}yogo.html">用語</a></nav></div></header>
<main class="wrap">{furigana.add(body)}{share_html(title if path else SITE_NAME, url) if path != "404.html" else ""}
<footer><img class="footcat" src="{root}cat-sit-sm.png" alt="">
<p class="kidwrap"><button type="button" id="kidbtn" aria-pressed="false">小学生モード</button></p>
<nav class="fnav" aria-label="サイトの案内"><div><b>調べる</b><a href="{root}index.html">最近決まったこと</a><a href="{root}kore.html">これから決まること</a><a href="{root}t/index.html">テーマから探す</a><a href="{root}area/index.html">地区・地名から探す</a><a href="{root}giin.html">議員と会派</a><a href="{root}suji.html">数字で見る</a><a href="{root}nendo/index.html">年度ごとのまとめ</a><a href="{root}shikumi.html">議会のしくみ</a><a href="{root}yogo.html">議会の言葉の説明</a></div>
<div><b>参加する</b><a href="{root}sanka.html">議会に参加する</a><a href="{report}">間違いを報告する</a></div>
<div><b>このサイト</b><a href="{root}about.html">このサイトについて</a><a href="{root}riyuu.html">作った理由</a><a href="{root}author.html">作った人</a>{('<a href="' + root + 'access.html">アクセス数</a>') if GC_CODE else ''}<a href="https://github.com/{REPO}">しくみ（GitHub）</a></div></nav>
<p class="fnote">運営：<a href="{root}author.html">元島しん</a>（平塚市議会議員・しらさぎ・無所属クラブ所属）。会派ごとの賛否は、すべての会派を同じ形で、議会だよりの記載のとおりに載せています。</p>
<p class="fnote">このサイトは、平塚市が公開している資料をもとに、プログラムとAIが自動で作っています。大事な判断の前には、各ページの「元の資料」で必ず確かめてください。</p></footer>
</main>
<nav class="bn"><a href="{root}index.html">ホーム</a><a href="{root}index.html#find">探す</a><a href="{root}index.html#sessions">定例会</a><a href="{root}yogo.html">用語</a></nav><script>var KIDNOTE={json.dumps(furigana.add(KIDNOTE), ensure_ascii=False).replace('</', '<\\/')};</script>{TOGGLE_JS}</body></html>
""")


def h2(ja: str, en: str) -> str:
    return f"<h2>{e(ja)}<small>{e(en)}</small></h2>"


MONEY_RE = re.compile(r"(?:[\d,]+億)?(?:[\d,]+万)?(?:[\d,]+千)?[\d,]*円")


def has_money(text: str) -> bool:
    return any(re.search(r"\d", m) for m in MONEY_RE.findall(text or ""))


def nb(text: str) -> str:
    """見出しの金額が「2億」と「6,643万円」に分かれて改行されないようにする。"""
    return MONEY_RE.sub(lambda m: f'<span class="nb">{m[0]}</span>' if re.search(r"\d", m[0]) else m[0], e(text))


def fold(title: str, inner: str, note: str = "", cls: str = "") -> str:
    """押すと開く節。中身はHTMLに入っているので、検索エンジンやAIにも読める。"""
    return f'<section class="fold {cls}"><details><summary><h2>{e(title)}</h2>{f"<small>{e(note)}</small>" if note else ""}</summary><div class="fin">{inner}</div></details></section>'


def badge(result: str | None) -> str:
    if not result:
        return '<span class="badge none">報告</span>'
    cls = "ng" if result in BAD else ""
    return f'<span class="badge {cls}">{e(result)}</span>'


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


MEMBERS = None


def vote_word(v: dict) -> str:
    if not v:
        return "記載なし"
    if len(v) == 1 and list(v.values())[0] is None:
        return list(v)[0]
    return "・".join(f"{k}{n if n is not None else ''}" for k, n in v.items())


def votes_for(session_key: str, item_id: str):
    vf = load_json(DATA / "votes" / f"{session_key}.json")
    if not vf or item_id not in vf["votes"]:
        return None, None
    return vf, vf["votes"][item_id]


def vote_summary(vf: dict, v: dict) -> str:
    """全会一致か、反対した会派はどこかを1行で。"""
    names = {g["abbr"]: g["name"] for g in vf["groups"]}
    against = [names.get(a, a) for a, x in v.items() if "反対" in x]
    if not against:
        return "全会一致"
    return "反対：" + "、".join(against)


def vote_headline(vf: dict, v: dict, result: str | None) -> str:
    sm = vote_summary(vf, v)
    if sm == "全会一致":
        return f"全会一致で{result or ''}"
    return f"賛成多数で{result}（{sm}）" if result in GOOD else f"{result or ''}（{sm}）"


def members_of(group: dict) -> list[str]:
    global MEMBERS
    if MEMBERS is None:
        MEMBERS = load_json(DATA / "members.json") or {"groups": []}
    if group.get("independent"):
        return [group["name"]]
    for g in MEMBERS["groups"]:
        if g["name"] == group["name"]:
            return [m["name"] for m in g["members"]]
    return []


def members_match(vf: dict) -> bool:
    """採決の時の会派構成（議会だよりの凡例の人数）が、今の会派構成のページと一致するか。"""
    members_of({"name": ""})  # MEMBERS を読み込む
    cur = {g["name"]: len(g["members"]) for g in MEMBERS["groups"] if not g.get("independent")}
    indep = {m["name"].replace(" ", "") for g in MEMBERS["groups"] if g.get("independent") for m in g["members"]}
    for g in vf["groups"]:
        if g.get("independent"):
            if g["name"].replace(" ", "") not in indep:
                return False
        elif cur.get(g["name"]) != g["count"]:
            return False
    return True


def seats_html(vf: dict, v: dict, only: str = "") -> str:
    """賛否を1人1マスで並べた図。赤＝賛成、黒＝反対、白＝欠席・退席など。人数の内わけは議会だよりの記載のまま。"""
    out = ""
    for g in vf["groups"]:
        if g["abbr"] not in v or (only and g["abbr"] != only):
            continue
        cells = ""
        for k, n in v[g["abbr"]].items():
            cells += f'<i{dict(賛成="", 反対=" class=n").get(k, " class=x")}></i>' * (g["count"] if n is None else n)
        out += f"<span>{cells}</span>"
    return f'<span class="seats" aria-hidden="true">{out}</span>'


def render_votes(s: dict, it: dict) -> str:
    vf, v = votes_for(s["key"], it["id"])
    if not v:
        return ""
    show_members = members_match(vf)
    rows = ""
    for g in vf["groups"]:
        if g["abbr"] not in v:
            continue
        word = vote_word(v[g["abbr"]])
        cls = "ng" if "反対" in v[g["abbr"]] else ""
        mem = ("、".join(members_of(g)) if show_members else "") if not g.get("independent") else "無所属"
        label = f'{e(g["name"])}（{g["count"]}名）' if not g.get("independent") else e(g["name"])
        rows += f'<div class="vrow"><b>{label}</b>{seats_html(vf, v, g["abbr"])}<span class="w {cls}">{e(word)}</span><span class="no">{e(mem)}</span></div>'
    mu = (MEMBERS or {}).get("updated") or ""
    src = vf["source"]
    return f"""<section>{h2('会派ごとの賛否', 'Votes')}<p class="vhead">{e(vote_headline(vf, v, it['result']))}</p>
<ul class="maplg"><li><span class="seats"><i></i></span><span>賛成</span></li><li><span class="seats"><i class="n"></i></span><span>反対</span></li><li><span class="seats"><i class="x"></i></span><span>欠席・退席など</span></li></ul>{rows}
<p class="muted">賛否は「{e(src['title'])}」の審議結果一覧によります。{f"所属議員は市議会の会派構成のページ（{e(mu)}時点）によります。会派の人数は議会だよりの記載と一致していますが、採決のときと違う場合があります。" if show_members else "この定例会のときの会派構成は今と違うため、所属議員の名前は載せていません。"}</p></section>"""


def kaisu(sessions) -> str:
    """「17回の定例会と4回の臨時会」のように、載せている会議の回数を書く。"""
    rin = sum(1 for s in sessions if "臨時会" in s["name"])
    return f"{len(sessions) - rin}回の定例会" + (f"と{rin}回の臨時会" if rin else "")


# 前の住所を開いた人を、新しい住所へ送る（令和5年5月臨時会の議案は、前は6月定例会に入れていた）
MOVED = {f"b/2023-06-{x}.html": f"b/2023-05-{x}.html" for x in [f"gian-{n}" for n in range(26, 33)] + ["kaigian-1"]}


def load_sessions() -> list[dict]:
    ss = [json.loads(p.read_text(encoding="utf-8")) for p in (DATA / "sessions").glob("*.json")]
    # 提出予定議案だけ出ていて、まだ何も採決されていない定例会は「これから決まること」に出す
    def decided(s):
        if (DATA / "votes" / f'{s["key"]}.json').exists():
            return True
        target = [i for i in s["items"] if i["kind"] != "報告"] or s["items"]
        return sum(1 for i in target if i.get("result")) * 2 >= len(target)
    ss = [s for s in ss if decided(s)]
    return sorted(ss, key=lambda s: s["key"], reverse=True)


def summary_path(session_key: str, item_id: str) -> Path:
    return DATA / "summaries" / session_key / f"{item_id}.json"


def bill_slug(item_id: str) -> str:
    # 議案82 -> gian-82 のようにURLを英数字にする
    m = {"議案": "gian", "会議案": "kaigian", "認": "nin", "諮問": "shimon", "報告": "hokoku", "請願": "seigan", "陳情": "chinjo"}
    for k in sorted(m, key=len, reverse=True):
        if item_id.startswith(k):
            return m[k] + "-" + item_id[len(k):]
    return item_id


def item_text(it: dict, sm: dict | None) -> str:
    parts = [it["title"]]
    if sm:
        parts += [sm.get("headline", ""), sm.get("headline_detail", "")]
        parts += [p.get("easy", "") + p.get("detail", "") for p in sm.get("points", [])]
    # 委員会の名前（環境厚生など）、「電波障害」、職員の所属の「介護保険課」、税の名前（環境性能割など）で、ちがう分野に入らないようにする
    return ("和解 " if "和解契約" in it["title"] else "") + re.sub(r"(?:総務経済|環境厚生|教育民生|都市建設|予算決算)?常任委員(?:会|長)|電波障害|音達障害|介護保険課|システム障害|河内川|環境性能割?|森林環境(?:譲与)?税|改修特別特定建築物|和解契約の締結", "", " ".join(parts))


def amount_label(it: dict) -> str:
    """金額の前につける言葉。契約・賠償・和解の金額を「予算」と書かない。"""
    t = it["title"]
    if it["kind"] == "認":
        return "決算額："
    if "和解" in t:
        return "払ってもらう額："
    if it["kind"] == "報告" and "専決" in t:
        return "金額："
    if "契約" in t:
        return "契約の金額："
    return "予算："


def tag_html(t: dict) -> str:
    xs = [f"<span>{e(f)}</span>" for f in t["fields"]] + [f"<span>地域：{e(a)}</span>" for a in t["areas"]]
    return f'<span class="tg">{"".join(xs)}</span>' if xs else ""


def debates_for(s: dict, it: dict) -> tuple[dict | None, list[dict]]:
    mf = load_json(DATA / "minutes" / f"{s['key']}.json")
    if not mf:
        return None, []
    return mf, [d for d in mf["debates"] if d["bill"] == it["id"]]


def speaker_group(s: dict, d: dict) -> str:
    """発言の最初の段落に会派名があればそれを使う（「○○を代表し」「○○の元島しんです」）。"""
    vf = load_json(DATA / "votes" / f"{s['key']}.json")
    for g in (vf or {}).get("groups", []):
        if not g.get("independent") and g["name"] in d.get("intro", ""):
            return g["name"]
    return "無所属" if "無所属" in d.get("intro", "") else ""


def render_debates(s: dict, it: dict) -> str:
    mf, ds = debates_for(s, it)
    if mf is None:
        return ""
    src = mf["source"]
    if not ds:
        return f"""<section>{h2('討論（賛成・反対の理由）', 'Debate')}<p>本会議での討論はありませんでした。</p>
<p class="muted">出典：<a href="{e(src['url'])}">{e(src['title'])}（平塚市議会会議録）</a></p></section>"""
    rows = ""
    for d in ds:
        g = speaker_group(s, d)
        cls = "ng" if d["stance"] in ("反対",) else ""
        rows += f"""<div class="item"><span class="badge {cls}">{e(d['stance'] or '討論')}</span><div>
<span class="t">{e(d['speaker'])} 議員{f'（{e(g)}）' if g else ''}</span>
<span class="no" style="font-size:14px;color:var(--ink);margin-top:4px">「{e(d['excerpt'])}」</span></div></div>"""
    return f"""<section>{h2('討論（賛成・反対の理由）', 'Debate')}{rows}
<p class="muted">本会議の討論の一部を、会議録の文のまま抜き出しています。全文は <a href="{e(src['url'])}">{e(src['title'])}（平塚市議会会議録）</a> で読めます。</p></section>"""


def first_amount(sm):
    for p in (sm or {}).get("points", []):
        if p.get("amount"):
            return p["amount"]
    return ""


def ba_html(it, sm):
    """むずかしい正式名称 → このサイトの見出し（すぐ下のh1）、の順に見せる。"""
    if not sm:
        return f'<p class="formal">正式名称：{e(it["label"])} {e(it["title"])}</p>'
    return f'<p class="formal"><b>市の資料での名前</b>{e(it["label"])} {e(it["title"])}</p>'


def glance_html(s, it, sm):
    """約3行まとめ：何が決まった・結果・だれに/お金。資料にあることだけで作る。"""
    sm = sm or {}
    rows = []
    first = ""
    if sm.get("points"):
        first = sm["points"][0].get("easy", "").split("。")[0]
        first = first + "。" if first else ""
    rows.append(("何が決まった", first or f'{it["label"]} {it["title"]}'))
    vf, v = votes_for(s["key"], it["id"])
    rows.append(("結果", vote_headline(vf, v, it["result"]) if v else (it["result"] or "報告（議会での採決はありません）")))
    amts = [p["amount"] for p in sm.get("points", []) if p.get("amount")]
    who = "、".join(w["name"] for w in sm.get("who", []))
    if who:
        rows.append(("関係する人", who))
    elif len(amts) == 1:
        pc = "" if "和解" in it["title"] else per_capita(amts[0])
        rows.append(("お金", amts[0] + (f"（市民1人あたり {pc}）" if pc else "")))
    lis = "".join(f'<li><span>{e(a)}</span><span>{e(b)}</span>{seats_html(vf, v) if v and a == "結果" else ""}</li>' for a, b in rows)
    return f'<section class="san"><img class="perch" src="../cat-sit-sm.png" alt=""><h2 class="sanh">約3行まとめ</h2><ol>{lis}</ol></section>'


def terms_html(it, sm):
    text = item_text(it, sm) + " " + " ".join((sm or {}).get("why", []) + (sm or {}).get("numbers", []))
    ts = glossary.found_in(text + " " + (it["result"] or ""))
    if not ts:
        return ""
    lis = "".join(f'<li><a href="../y/{e(term_file(t))}.html"><b>{e(t[0])}</b></a>：{e(t[2][:60])}{"…" if len(t[2]) > 60 else ""}</li>' for t in ts)
    return fold("このページに出てくる言葉", f"<ul>{lis}</ul>", f"{len(ts)}語")


def _core(title):
    import re
    t = re.sub(r"(を求める)?(請願|意見書|陳情)$", "", title)
    return t


def related_html(s, it):
    core = _core(it["title"])
    if len(core) < 12:
        return ""
    rel = [x for x in s["items"] if x["id"] != it["id"] and _core(x["title"]) == core]
    if not rel:
        return ""
    lis = "".join(f'<li><a href="{s["key"]}-{bill_slug(x["id"])}.html">{e(x["label"])}（{e(x["result"] or "報告")}）</a></li>' for x in rel)
    return f"<section>{h2('関係する議案・請願', 'Related')}<ul>{lis}</ul></section>"


def prevnext_html(s, it):
    ids = [x["id"] for x in s["items"]]
    i = ids.index(it["id"])
    pv = s["items"][i - 1] if i > 0 else None
    nx = s["items"][i + 1] if i + 1 < len(ids) else None
    a = lambda x, t: f'<a href="{s["key"]}-{bill_slug(x["id"])}.html">{t}</a>' if x else "<span></span>"
    return f'<div class="pn">{a(pv, "← " + (pv["label"] if pv else ""))}{a(nx, (nx["label"] if nx else "") + " →")}</div>'


DUP_HEADLINES: set = set()


IDX: list = []


def also_read_html(u: str) -> str:
    """読み終わった人が次に読む議案。同じ地区、同じ分野の順に、説明のある新しいものから3件。"""
    me = next((d for d in IDX if d["u"] == u), None)
    if not me:
        return ""
    pool = [d for d in IDX if d["u"] != u and d["h"]]
    picked, why = [], {}
    for d in pool:
        if len(picked) >= 3:
            break
        a = set(d["a"]) & set(me["a"])
        if a:
            picked.append(d); why[d["u"]] = "同じ地区：" + "・".join(sorted(a))
    for d in pool:
        if len(picked) >= 3:
            break
        f = set(d["f"]) & set(me["f"])
        if f and d not in picked:
            picked.append(d); why[d["u"]] = "同じ分野：" + "・".join(sorted(f))
    if len(picked) < 3:
        for d in pool:
            if len(picked) >= 3:
                break
            if d not in picked and d["k"] == me["k"]:
                picked.append(d); why[d["u"]] = "同じ会議"
    if not picked:
        return ""
    cards = "".join(f'<a class="card" href="../{e(d["u"])}"><span class="no">{e(why[d["u"]])}</span><span class="h">{nb(d["h"])}</span><span class="no">{e(d["s"])} {e(d["l"])}</span></a>' for d in picked)
    return f'<section>{h2("あわせて読みたい", "Related")}<div class="cards also">{cards}</div><p style="margin-top:12px"><a href="../index.html">ほかに決まったことを見る</a></p></section>'


def auto_faq(s: dict, it: dict, sm_: dict) -> list:
    """議案ページの「よくある質問」。新しいことは足さず、同じページの説明・賛否・分からないことを、質問と答えの形に並べ直す。"""
    out = []
    pts = [p for p in sm_.get("points", []) if p.get("easy")]
    if pts:
        verb = "何が報告された？" if it.get("kind") == "報告" else "何が決まった？"
        out.append((f"{it['label']}「{it['title']}」で{verb}", " ".join(p["easy"] for p in pts)))
    vf, v = votes_for(s["key"], it["id"])
    if it.get("kind") == "報告" and not it.get("result"):
        out.append(("議会は賛成・反対を決めたの？", f"これは市からの報告で、採決はしていません。{s['name']}で報告されました。"))
    elif it.get("result"):
        res = vote_headline(vf, v, it["result"]) if v else it["result"]
        out.append((f"{it['label']}「{it['title']}」の結果は？", f"{s['name']}で{res}。" + ("会派ごとの賛否は、このページの「会派ごとの賛否」に載せています。" if v else "")))
    amts = [(p["title"], p["amount"]) for p in sm_.get("points", []) if p.get("amount")]
    if amts:
        out.append(("金額はいくら？", "、".join(f"{t}：{a}" for t, a in amts) + "。"))
    if sm_.get("why"):
        out.append(("なぜ必要なの？", " ".join(sm_["why"])))
    who = sm_.get("who", [])
    if who:
        out.append(("だれに関係するの？", "、".join(f"{w['name']}（{w['desc']}）" if w.get("desc") else w["name"] for w in who) + "。"))
    if sm_.get("unknowns"):
        out.append(("まだ分かっていないことは？", " ".join(x if x.endswith(("。", "）")) else x + "。" for x in sm_["unknowns"])))
    return out


def render_bill(s: dict, it: dict, sm: dict | None) -> str:
    sm_ = sm or {}
    headline = sm_.get("headline") or it["title"]
    pts = ""
    for i, p in enumerate(sm_.get("points", []), 1):
        pc = "" if "和解" in it["title"] else per_capita(p.get("amount", ""))
        amt = (f'<p>{"" if not p["amount"][:1].isdigit() else amount_label(it)}<span class="money">{e(p["amount"])}</span>' + (f'<span class="pc">市民1人あたり {pc}</span>' if pc else '') + '</p>') if p.get("amount") else ""
        det = f'<p class="detail">{e(p["detail"])}</p>' if p.get("detail") else ""
        pts += f'<h3>{i}. {e(p["title"])}</h3><p class="easy">{e(p["easy"])}</p>{det}{amt}'
    calc = "".join(f"<p>{e(x)}</p>" for x in sm_.get("numbers", []))
    why = "".join(f"<p>{e(x)}</p>" for x in sm_.get("why", []))
    who = "".join(f"<li><b>{e(w['name'])}</b>：{e(w['desc'])}</li>" for w in sm_.get("who", []))
    faqs = [(q["q"], q["a"]) for q in sm_.get("faq", [])] + auto_faq(s, it, sm_)
    faq = "".join(f"<details><summary>{e(q)}</summary><p>{e(a)}</p></details>" for q, a in faqs)
    unk = "".join(f"<li>{e(x)}</li>" for x in sm_.get("unknowns", []))
    cqa = "".join(f'<div class="cqa"><p class="q"><b>質問</b>{e(q["q"])}</p><p class="a"><b>市の答え</b>{e(q["a"])}</p>{f"<p class=\"muted\">{e(q['who'])}</p>" if q.get("who") else ""}</div>' for q in sm_.get("council_qa", []))
    src = "".join(f'<li><a href="{e(x["url"])}">{e(x["title"])}</a></li>' for x in sm_.get("sources", []))
    vfile = load_json(DATA / "votes" / f"{s['key']}.json")
    if vfile:
        src += f'<li><a href="{e(vfile["source"]["pdf"])}">{e(vfile["source"]["title"])}（審議結果）</a></li>'
    t = tags_for(item_text(it, sm))
    tags = "".join(f'<span class="tag">{e(f)}</span>' for f in t["fields"]) + "".join(f'<a class="tag" href="../area/{e(a)}.html">地域：{e(a)}</a>' for a in t["areas"]) + "".join(f'<a class="tag" href="../t/{e(x)}.html">{e(x)}</a>' for x in topics_in(item_text(it, sm)) if x in TOPIC_OK)
    if sm:
        explain = f"""<div class="toggle"><button type="button" id="b-easy" aria-pressed="true">やさしく</button><button type="button" id="b-detail" aria-pressed="false">詳しく</button></div>
"""
    else:
        explain = '<div class="ai">この議案のわかりやすい説明はまだありません。件名と賛否、討論だけを載せています。</div>'
    body = f"""
{hero_photo(t["fields"], "../", s["key"] + it["id"], it["title"] + (sm_.get("headline") or ""))}
<div class="meta">{badge(it['result'])}<span class="tag">{e(s['name'])}</span></div>
<h1 class="easy">{nb(headline)}</h1><p class="detail h1">{e(sm_.get('headline_detail') or headline)}</p>
<div class="kh">{ba_html(it, sm)}</div>
{glance_html(s, it, sm)}
{explain}
{f'<section class="mainsec">{h2('何が決まったの？','What was decided')}{pts}{PC_NOTE if 'class="pc"' in pts else ''}</section>' if pts else ''}
<div class="rest">
{f'<section class="kh">{h2('数字で見ると','In numbers')}{calc}</section>' if calc else ''}
{f'<section class="kh">{h2('なぜ必要なの？' if it['kind'] in ('会議案', '請願', '陳情') else 'なぜ必要なの？（市の説明）','Why')}{why}</section>' if why else ''}
{f'<section>{h2('だれに関係する？','Who is affected')}<ul>{who}</ul></section>' if who else ''}
<section class="kh">{h2('審議のステータス','Status')}<div class="steps"><div class="step done">提出</div>{'<div class="step done">委員会で審査</div>' if it["kind"] not in ("会議案", "報告") and it.get("result") != "同意" else ''}<div class="step done">本会議で{e(it['result'] or '報告')}</div></div></section>
<div class="kh">{render_votes(s, it)}
{render_debates(s, it)}</div>
{f'<section>{h2('議会で出た質問と、市の答え','Q&A in the council')}<p class="muted">委員会や本会議で議員が質問し、市が答えた内容を、会議録からまとめました。</p>{cqa}</section>' if cqa else ''}
{fold("よくある質問", faq, f"{len(faqs)}問", "kh") if faq else ''}
{f'<section class="kh" style="position:relative"><img class="minicat" src="../cat-sit-sm.png" alt="">{h2('資料からは分からないこと','Not in the documents')}<ul>{unk}</ul></section>' if unk else ''}
<div class="kh">{terms_html(it, sm)}
{related_html(s, it)}</div>
<section class="kh">{h2('元の資料','Sources')}<ul>{src}<li><a href="{e(s['source'])}">平塚市議会のページ</a></li></ul>{('<p class="muted">このページの更新：<time datetime="' + s['updated'][:10] + '">' + str(int(s['updated'][:4])) + '年' + str(int(s['updated'][5:7])) + '月' + str(int(s['updated'][8:10])) + '日</time></p>') if s.get('updated') else ''}</section>
{f'<section>{h2('分野とテーマ','Topics')}<div class="meta tags">{tags}</div></section>' if tags else ''}
</div>
{prevnext_html(s, it)}
<p style="margin-top:14px"><a href="../s/{e(s['key'])}.html">← {e(s['name'])}の一覧に戻る</a></p>"""
    slug = f'{s["key"]}-{bill_slug(it["id"])}'
    vf, v = votes_for(s["key"], it["id"])
    meta = f'{s["name"]}・{it["label"]}' + (f'・{vote_headline(vf, v, it["result"])}' if v else f'・{it["result"] or ""}')
    ogp.make(OUT / "og" / "b" / f"{slug}.png", headline, meta, it["result"] or "")
    first = ((sm_.get("points") or [{}])[0].get("easy") or "").split("。")[0]
    res = vote_headline(vf, v, it["result"]) if v else (it["result"] or "報告")
    desc = (first + "。" if first else "") + f'平塚市議会{s["name"]}の{it["label"]}「{it["title"]}」。結果：{res}。'
    if len(desc) > 120:  # 長すぎるときは正式な件名を省く（件名は本文と構造化データに残る）
        desc = (first + "。" if first else "") + f'平塚市議会{s["name"]}の{it["label"]}。結果：{res}。'
    ld = [crumbs((s["name"], f"s/{s['key']}.html"), (it["label"], f"b/{slug}.html")),
          {"@context": "https://schema.org", "@type": "Article", "headline": headline[:110], "description": desc,
           "image": f"{SITE_URL}/og/b/{slug}.png", "inLanguage": "ja", "author": AUTHOR,
           "publisher": {"@type": "Organization", "name": SITE_NAME, "logo": {"@type": "ImageObject", "url": f"{SITE_URL}/apple-touch-icon.png"}},
           "mainEntityOfPage": f"{SITE_URL}/b/{slug}.html", "about": f'{it["label"]} {it["title"]}',
           "datePublished": s.get("first_seen", ""), "dateModified": s.get("updated", ""),
           "isBasedOn": [x for x in [s.get("source")] + [d.get("url") for d in s.get("pdfs", [])] if x],
           "sourceOrganization": {"@type": "GovernmentOrganization", "name": "平塚市議会", "url": "https://www.city.hiratsuka.kanagawa.jp/gikai/"}}]
    qa = [(q if "「" in q else f"{it['label']}「{it['title']}」について：{q}", a) for q, a in faqs if a.strip()]
    if qa:
        ld.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]})
    # 同じ見出しの議案がほかにもあるときは、title に定例会と番号を足して区別する
    full = f'{headline}（平塚市議会 {s["name"].replace("定例会", "")}・{it["label"]}）' if headline in DUP_HEADLINES else ""
    if len(full) > 64:  # 長すぎるときは、番号と重なる前置き「市民からのお願い（請願）」と「定例会」を title だけ省く
        hl = headline.removeprefix("市民からのお願い（請願）")
        full = f'{hl}（平塚市議会 {s["name"].replace("定例会", "")}・{it["label"]}）'
    if not full and len(headline) <= 42:  # 「平塚市 ○○」で探す人に合うよう、サイト名のかわりに議会名と時期を入れる
        full = f'{headline}｜平塚市議会 {s["name"].replace("定例会", "")}'
    if not full:  # 長い見出しは、サイト名を付けずに title にする（検索結果で途中で切れないように）
        full = f"{headline}｜平塚市議会"
    body += also_read_html(f"b/{slug}.html")
    return page(headline, body, depth=1, desc=desc, path=f"b/{slug}.html", og=f"og/b/{slug}.png", ld=ld, full_title=full)


def render_session(s: dict) -> str:
    groups = ""
    for kind in KIND_ORDER:
        items = [i for i in s["items"] if i["kind"] == kind]
        if not items:
            continue
        rows = ""; byf = {}
        for it in items:
            sp = summary_path(s["key"], it["id"])
            sm = load_json(sp)
            t = f'<a class="t" href="../b/{s["key"]}-{bill_slug(it["id"])}.html">{nb(sm["headline"] if sm else it["title"])}</a>'
            vf, v = votes_for(s["key"], it["id"])
            vs = f'<span class="no">{e(vote_summary(vf, v))}</span>' if v else ""
            nd = len(debates_for(s, it)[1])
            vs += f'<span class="no">討論 {nd}人</span>' if nd else ""
            vs += tag_html(tags_for(item_text(it, load_json(sp))))
            row = f'<div class="item{"" if sm else " nosm"}">{badge(it["result"])}<div><span class="no">{e(it["label"])}</span>{t}{vs}</div></div>'
            rows += row
            fl = tags_for(item_text(it, load_json(sp)))["fields"]
            byf.setdefault(fl[0] if fl else "そのほか", []).append(row)
        if len(items) >= 10 and len(byf) >= 3:
            order = [f for f in FIELDS if f in byf] + (["そのほか"] if "そのほか" in byf else [])
            rows = '<p class="fgctl"><span class="muted">分野ごとにまとめています。押すと開きます。</span><button type="button" class="fgall">すべて開く</button></p>' + "".join(
                f'<details class="fg"><summary><span class="fgn">{f'<img src="../{THUMB[f]}" alt="" width="1200" height="500" loading="lazy" decoding="async">' if f in THUMB else '<i></i>'}<span>{e(f)}</span></span><small>{len(byf[f])}件</small></summary>{"".join(byf[f])}</details>' for f in order)
        groups += f"<section>{h2(KIND_LABEL.get(kind, kind) + f'（{len(items)}件）', KIND_EN.get(kind, ''))}{rows}</section>"
    pdfs = "".join(f'<li><a href="{e(p["url"])}">{e(p["title"])}</a></li>' for p in s.get("pdfs", []))
    vf = load_json(DATA / "votes" / f"{s['key']}.json")
    dayori = f'<li><a href="{e(vf["source"]["pdf"])}">{e(vf["source"]["title"])}（審議結果・会派ごとの賛否）</a></li>' if vf else ""
    nsm = sum(1 for i in s["items"] if summary_path(s["key"], i["id"]).exists())
    from collections import Counter
    rc = Counter((i["result"] or "報告") for i in s["items"])
    vfl = load_json(DATA / "votes" / f"{s['key']}.json")
    ag_n = sum(1 for i in s["items"] if (votes_for(s["key"], i["id"])[1] or {}) and vote_summary(*votes_for(s["key"], i["id"])) != "全会一致")
    hv_n = sum(1 for i in s["items"] if votes_for(s["key"], i["id"])[1])
    lead = f"平塚市議会の{s['name']}では、議案・報告・請願など{len(s['items'])}件が扱われました。結果の内訳は、" + "、".join(f"{k}{v}件" for k, v in rc.most_common()) + "です。"
    if vfl and hv_n:
        lead += f"会派ごとの賛否が「ひらつか議会だより」に載っている{hv_n}件のうち、全会一致は{hv_n - ag_n}件、反対があったものは{ag_n}件でした。"
    body = f"""<h1>{e(s['name'])}で決まったこと</h1>
<p>{e(lead)}</p>
<p class="muted">{f"全{len(s['items'])}件すべてに、わかりやすい説明があります。" if nsm == len(s['items']) else f"全{len(s['items'])}件のうち、わかりやすい説明があるのは{nsm}件です。"}</p>
{'<label class="onlybox"><input type="checkbox" id="only" checked><span>説明があるものだけ表示</span></label>' if 0 < nsm < len(s['items']) else ''}
{groups}
<section>{h2('元の資料','Sources')}<ul><li><a href="{e(s['source'])}">平塚市議会 議決結果のページ</a></li>{pdfs}{dayori}</ul></section>"""
    against = sum(1 for i in s["items"] if (votes_for(s["key"], i["id"])[1] or {}) and vote_summary(*votes_for(s["key"], i["id"])) != "全会一致")
    meta = f'全{len(s["items"])}件' + (f'・反対があったもの{against}件' if load_json(DATA / "votes" / f"{s['key']}.json") else "")
    ogp.make(OUT / "og" / "s" / f"{s['key']}.png", s["name"] + "で決まったこと", meta)
    desc = f'平塚市議会{s["name"]}で決まったこと（{meta}）。議案・請願ごとに、何が決まったかをわかりやすい言葉で説明しています。'
    return page(f'平塚市議会 {s["name"]}で決まったこと', body, depth=1, desc=desc, path=f"s/{s['key']}.html", og=f"og/s/{s['key']}.png",
                ld=[crumbs((s["name"], f"s/{s['key']}.html")), item_list(f'平塚市議会 {s["name"]}で決まったこと', [(s, i) for i in s["items"]])])


def build_search_index(sessions: list[dict]) -> list[dict]:
    out = []
    for s in sessions:
        for it in s["items"]:
            sm = load_json(summary_path(s["key"], it["id"]))
            vf, v = votes_for(s["key"], it["id"])
            t = tags_for(item_text(it, sm))
            out.append({"s": s["name"], "k": s["key"], "l": it["label"], "t": it["title"],
                        "h": sm["headline"] if sm else "", "r": it["result"] or "",
                        "v": vote_summary(vf, v) if v else "", "f": t["fields"], "a": t["areas"],
                        "u": f'b/{s["key"]}-{bill_slug(it["id"])}.html'})
    return out


GACHA_JS = """<script>
(function(){var b=document.getElementById('gbtn'),r=document.getElementById('tr');if(!b||!r)return;var data=null,last=-1;
function el(x){return document.getElementById(x)}
function show(){var pool=data.filter(function(d){return d.h&&d.h.length<=40&&d.t.length>14}),n;do{n=Math.floor(Math.random()*pool.length)}while(n===last&&pool.length>1);last=n;var d=pool[n];
 el('tr-o').textContent=d.l+'　'+d.t;var p=el('tr-p');p.textContent=d.h;p.href=d.u;
 var g=document.createElement('span');g.className='badge'+(/否決|不採択|不同意|不承認|不認定/.test(d.r)?' ng':d.r?'':' none');g.textContent=d.r||'報告';el('tr-b').replaceChildren(g);
 el('tr-m').textContent=d.s+(d.v?'　'+d.v:'');r.classList.remove('turn');void r.offsetWidth;r.classList.add('turn')}
b.addEventListener('click',function(){if(data){show();return}b.disabled=true;fetch('search.json').then(function(x){return x.json()}).then(function(j){data=j;b.disabled=false;show()}).catch(function(){b.disabled=false})})})();
</script>"""

SEARCH_JS = """<script>
(function(){
var oq=document.getElementById('onlyq'),box=document.getElementById('q'),list=document.getElementById('results'),chips=[].slice.call(document.querySelectorAll('[data-f]'));
if(!box)return;var data=[],on=null;
function esc(x){return String(x).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function draw(){var q=box.value.trim(),hits=[];
 document.body.classList.toggle('srch',!!(q||on));
 if(!q&&!on){list.innerHTML='';return}
 data.forEach(function(d){var txt=[d.s,d.l,d.t,d.h,d.v,d.f.join(' '),d.a.join(' ')].join(' ');
  if(q&&q.split(/\\s+/).some(function(w){return txt.indexOf(w)<0}))return;
  if(on&&d.f.indexOf(on)<0&&d.a.indexOf(on)<0)return;if(oq&&oq.checked&&!d.h)return;hits.push(d)});
 list.innerHTML='<section><h2>'+(q?'「'+esc(q)+'」':'')+(on?esc(on):'')+'：'+hits.length+'件</h2><p><button type="button" class="fgall" id="sclr">探すのをやめて戻る</button></p>'+(hits.length?'':'<p>見つかりませんでした。「保育園」を「保育」にするなど、短い言葉で試してください。</p>')+hits.slice(0,200).map(function(d){
  var cls=/否決|不採択|不同意|不承認|不認定/.test(d.r)?'ng':'';
  return '<div class="item"><span class="badge '+cls+'">'+esc(d.r||'報告')+'</span><div><span class="no">'+esc(d.s+' '+d.l)+'</span><a class="t" href="'+esc(d.u)+'">'+esc(d.h||d.t)+'</a>'+(d.v?'<span class="no">'+esc(d.v)+'</span>':'')+'</div></div>'}).join('')+'</section>';
 document.getElementById('sclr').onclick=function(){box.value='';on=null;chips.forEach(function(x){x.classList.remove('on')});draw();window.scrollTo(0,0)}}
fetch('search.json').then(function(r){return r.json()}).then(function(j){data=j;draw()});
box.addEventListener('input',draw);box.addEventListener('keydown',function(e){if(e.key==='Enter')box.blur()});if(oq)oq.addEventListener('change',draw);
chips.forEach(function(c){c.addEventListener('click',function(){on=(on===c.dataset.f)?null:c.dataset.f;chips.forEach(function(x){x.classList.toggle('on',x.dataset.f===on)});draw();if(on)list.scrollIntoView()})});
})();
</script>"""


# トップの「最近決まったこと」で先に出す言葉。賛否や会派は見ず、見出しの言葉だけで決める（どの定例会も同じ決まり）。
LIFE_WORDS = ["児童手当", "図書館", "公民館", "使用料", "住所", "保育", "こども園", "幼稚園", "学校", "給食", "市民病院", "医療費", "介護", "ごみ", "街路灯",
              "救急", "公園", "バス", "道路", "子ども", "子育て", "高齢", "障がい", "防災", "消防", "手数料", "補助"]
NOT_LIFE = ["職員の給料", "ボーナス", "給料の見直し", "滞納", "裁判", "和解", "事故", "任命", "選ぶ", "推薦", "あわせて直す", "に合わせて", "移す", "NPO", "職員が", "職員の"]


def life_picks(s: dict, n: int = 4) -> list:
    """暮らしに近い議案を、分野が重ならないように n 件選ぶ。足りなければ残りを番号順に足す。"""
    xs = [(it, sm) for it in s["items"] if (sm := load_json(summary_path(s["key"], it["id"])))]
    def score(x):
        h = x[1]["headline"]
        if x[0]["kind"] not in ("議案", "請願") or any(w in h for w in NOT_LIFE):
            return -1
        return sum(w in h for w in LIFE_WORDS)
    order = sorted(xs, key=lambda x: -score(x))
    out, seen = [], set()
    for it, sm in order:  # 1周目：分野が違うもの
        fs = tags_for(item_text({**it, "title": ""}, {"headline": sm["headline"]}))["fields"]
        f = fs[0] if fs else it["id"]
        if score((it, sm)) > 0 and f not in seen and len(out) < n:
            out.append((it, sm)); seen.add(f)
    for x in order:
        if len(out) < n and x not in out:
            out.append(x)
    return out


def field_groups(s: dict, n: int = 5, each: int = 3) -> list:
    """トップに出す、分野ごとの議案。暮らしに近い議案がある分野から順に、分野ごとに each 件まで。"""
    gs: dict = {}
    for it, sm in life_picks(s, len(s["items"])):
        if it["kind"] not in ("議案", "請願") or re.search("職員の(給料|人件費)|ボーナス", sm["headline"]):
            continue
        fs = photo_order(tags_for(item_text({**it, "title": ""}, {"headline": sm["headline"]}))["fields"], it["title"] + sm["headline"])
        if fs:
            gs.setdefault(fs[0], []).append((it, sm))
    # 分野の順番は決めておく（暮らしに近いものから。予算は最後）。どの定例会も同じ
    order = ["子育て・教育", "福祉・医療", "まちづくり・道路", "防災・消防", "環境・ごみ", "施設・工事", "産業・農業", "議会・行政のしくみ", "人事・表彰", "予算・決算"]
    fs = sorted(gs, key=lambda f: order.index(f) if f in order else len(order))
    if len(fs) > n and "予算・決算" in fs:  # 予算は数が多いので、最後の1枠に必ず出す
        fs = [f for f in fs if f != "予算・決算"][:n - 1] + ["予算・決算"]
    return [(f, gs[f][:each], len(gs[f])) for f in fs[:n]]


def big_card(s: dict, it: dict, sm: dict, used: set) -> str:
    """写真つきの大きいカード。"""
    first = ((sm.get("points") or [{}])[0].get("easy") or "").split("。")[0]
    tags = "".join(f"<span>{e(f)}</span>" for f in tags_for(item_text(it, sm))["fields"][:3])
    return (f'<a class="bc" href="b/{s["key"]}-{bill_slug(it["id"])}.html">{photo_html(it["title"] + sm["headline"], "", used)}<span class="bcb"><span class="h">{nb(sm["headline"])}</span>'
            f'<span class="bm">{badge(it["result"])}<span class="kd">{e(it["label"])}</span></span>{f"<span class=\"x\">{e(first)}。</span>" if first else ""}<span class="tgs">{tags}</span></span></a>')


def small_card(s: dict, it: dict, sm: dict, used: set) -> str:
    """見出しと小さい写真のカード。"""
    return (f'<a class="sc" href="b/{s["key"]}-{bill_slug(it["id"])}.html"><span class="scb"><span class="h">{nb(sm["headline"])}</span>'
            f'<span class="bm">{badge(it["result"])}<span class="kd">{e(it["label"])}</span></span></span>{photo_html(it["title"] + sm["headline"], "", used)}</a>')


def render_index(sessions: list[dict], last_checked: str) -> str:
    rows = ""
    older_rows = ""
    for n_, s in enumerate(sessions):  # 1件1マス。黒＝反対があった、灰＝全会一致、白＝採決なし・記載なし
        kinds = []
        for i in s["items"]:
            v = votes_for(s["key"], i["id"])[1]
            kinds.append(2 if not v else 0 if any("反対" in x for x in v.values()) else 1)
        cells = "".join(f'<i class="sq{" a" if k == 0 else " r" if k == 2 else ""}"></i>' for k in sorted(kinds))
        row = f'<a class="maprow" href="s/{e(s["key"])}.html" aria-label="{e(s["name"])}　{len(kinds)}件、反対があったもの{kinds.count(0)}件"><span class="mapname">{e(s["name"].replace("定例会", ""))}</span><span class="mapsq">{cells}</span><span class="mapn">{len(kinds)}件</span></a>'
        if n_ < 4:  # 直近4回（1年分）だけ出し、残りは押すと開く
            rows += row
        else:
            older_rows += row
    if older_rows:
        rows += f'<details class="older"><summary>それより前の{len(sessions) - 4}回を見る</summary>{older_rows}</details>'
    cards = ""
    used_ph = set()
    example = None
    if sessions:
        s = sessions[0]
        for it, sm in life_picks(s):
            amt = first_amount(sm)
            cards += f'<a class="card" href="b/{s["key"]}-{bill_slug(it["id"])}.html">{photo_html(it["title"] + sm["headline"], "", used_ph)}{badge(it["result"])}<span class="no">{e(s["name"])} {e(it["label"])}</span><span class="h">{nb(sm["headline"])}</span>{f'<span class="amt">{e(amt)}</span>' if amt and not has_money(sm["headline"]) else ""}</a>'
        more = f'<p style="margin-top:12px"><a href="s/{e(s["key"])}.html">{e(s["name"])}をすべて見る</a></p>'
    # いちばん上で見せる例：正式な名前が長く、直した見出しが短いもの
    hero = ""
    pool = [(it, sm) for it in (sessions[0]["items"] if sessions else []) if (sm := load_json(summary_path(sessions[0]["key"], it["id"]))) and len(sm["headline"]) <= 34 and it["kind"] == "議案"]
    if pool:
        it, sm = max(pool, key=lambda x: len(x[0]["title"]) - len(x[1]["headline"]))
        s = sessions[0]
        vf, v = votes_for(s["key"], it["id"])
        hero = f'''<div class="tr" id="tr"><img class="hcat" src="cat-sit-sm.png" alt=""><p class="trk">市の資料では</p><p class="tro" id="tr-o">{e(it["label"])}　{e(it["title"])}</p>
<p class="trk">このサイトでは</p><a class="trp" id="tr-p" href="b/{s["key"]}-{bill_slug(it["id"])}.html">{e(sm["headline"])}</a>
<div class="trr"><span id="tr-b">{badge(it["result"])}</span><span id="tr-m">{e(s["name"])}{"　" + e(vote_summary(vf, v)) if v else ""}</span></div>
<button type="button" id="gbtn" class="gbtn">猫に別の議案を選んでもらう</button></div>'''
    idx = build_search_index(sessions)
    fields = [f for f in __import__("tags").FIELDS if any(f in d["f"] for d in idx)]
    areas = sorted({a for d in idx for a in d["a"]})
    chips = "".join(f'<button type="button" class="fbtn" data-f="{e(f)}">' + (f'<img src="{THUMB[f]}" alt="" width="1200" height="500" loading="lazy" decoding="async">' if f in THUMB else "<i></i>") + f'<span>{e(f)}</span></button>' for f in fields)
    cnt = {a: sum(1 for d in idx if a in d["a"]) for a in areas}
    top_areas = sorted(areas, key=lambda a: -cnt[a])[:8]
    achips = "".join(f'<a class="chip area" href="area/{e(a)}.html">{e(a)}</a>' for a in top_areas) + '<a class="chip area" href="area/index.html">地区・地名の一覧</a><a class="chip area" href="t/index.html">テーマの一覧</a>'
    total = sum(len(x["items"]) for x in sessions)
    explained = sum(1 for x in sessions for i in x["items"] if summary_path(x["key"], i["id"]).exists())
    un_, ag_ = unanimity(sessions)
    gf = gikai_facts(sessions); up = gf["up"]
    nxt = f'次は<a href="kore.html">{e(up["name"])}</a>（{e(up.get("kaiki",""))}）です。' if up and up.get("kaiki") else ""
    about_sec = f"""<section>{h2('平塚市議会とは', 'About')}
<p>平塚市議会は、平塚市の予算や条例を決めるところです。市長が出した案に、議員が質問をして、最後に賛成か反対かを決めます。</p>
<div class="role"><div><b>{gf['total']}人</b>議員の数</div><div><b>{gf['kaiha']}つ</b>会派の数</div><div><b>年4回</b>定例会</div></div>
<p>定例会は3月・6月・9月・12月の年4回ひらかれます。{nxt}</p>
<p><a href="giin.html">議員と会派の一覧</a>・<a href="sanka.html">傍聴やネット中継で見る</a>・<a href="https://www.city.hiratsuka.kanagawa.jp/gikai/">平塚市議会の公式ページ</a></p></section>"""
    faq = gikai_faq(sessions)
    about_sec += f"""<section>{h2('よくある質問', 'FAQ')}""" + "".join(f'<details class="faq"><summary>{e(q)}</summary><p>{e(a)}</p></details>' for q, a in faq) + """<p class="muted">くわしくは<a href="giin.html">議員と会派</a>、<a href="sanka.html">議会に参加する</a>のページと、そこからリンクしている平塚市議会の公式ページで確かめてください。</p></section>"""
    upc = ""
    if up:
        picks = [x for x in upcoming_items(up) if x.get("easy") and not x["title"].startswith(("専決処分", "報告"))][:2]
        used_up = set()
        ucards = "".join(f'<a class="card" href="kore.html">{photo_html(x["title"] + x["easy"], "", used_up)}<span class="no">{e(up["name"])}</span><span class="h">{e(x["easy"] if len(x["easy"]) <= 70 else x["easy"][:68] + "…")}</span></a>' for x in picks)
        upc = f"""<section>{h2('これから決まること', 'Coming up')}<p>{e(up["name"])}が{e(up.get("kaiki",""))}にひらかれます。{(f'市の発表では、報告{up["counts"]["hokoku"]}件・議案{up["counts"]["gian"]}件が出される予定です。') if up.get("counts") else ''}</p><div class="cards two">{ucards}</div><p style="margin-top:12px"><a href="kore.html">{len(up["items"])}件すべてと日程を見る</a></p></section>"""
    st = up_state(up)
    now_bar = ""
    if st.get("in"):
        now_bar = f'<a class="nowbar" href="kore.html"><b>いま開かれています</b><span>{e(re.sub(r"^.*年", "", up["name"]))}は{e(st["last"])}に採決</span></a>'
    elif st.get("before"):
        now_bar = f'<a class="nowbar" href="kore.html"><b>もうすぐ始まります</b><span>{e(re.sub(r"^.*年", "", up["name"]))}は{e(st["first"])}から</span></a>'
    last = sessions[0] if sessions else None
    if st.get("in"):
        stat, line, when = "開会中", f'{up["name"]}が開かれています', up.get("kaiki", "")
    elif st.get("before"):
        stat, line, when = "閉会中", f'次は{up["name"]}です', up.get("kaiki", "")
    else:
        stat, line, when = "閉会中", (f'{last["name"]}は終わりました' if last else ""), (up.get("kaiki", "") if up and last and up["name"] == last["name"] else "")
    fcnt = {f: sum(1 for d in idx if f in d["f"]) for f in fields}
    fchips = "".join(f'<button type="button" class="fbtn" data-f="{e(f)}">{e(f)}<small>{fcnt[f]}</small></button>' for f in sorted(fields, key=lambda f: -fcnt[f]))
    used_g: set = set()
    groups = ""
    for f, xs, tot_f in (field_groups(last) if last else []):
        groups += f'<section class="grp">{h2(f, "")}<p class="muted">{e(last["name"])}で{tot_f}件</p><div class="gcs">{big_card(last, *xs[0], used_g)}<div class="scs">{"".join(small_card(last, *x, used_g) for x in xs[1:])}</div></div></section>'
    if groups:
        groups += f'<p class="allbtn"><a href="s/{e(last["key"])}.html">{e(last["name"])}の{len(last["items"])}件をすべて見る</a></p>'
    body = f"""<div class="htop"><h1>平塚市議会で決まったことを、<wbr><span class="nw">猫でもわかる言葉で。</span></h1></div>
<a class="now{' on' if st.get('in') else ''}" href="{'kore.html' if st.get('in') or st.get('before') else 's/' + e(last['key']) + '.html'}"><span class="nl">いま、議会は<b>{stat}</b></span><span class="nt">{e(line)}</span><span class="nd">{e(when)}</span></a>
<div class="fscroll" aria-label="分野"><div class="fbtns">{fchips}</div></div>
<div class="sbox" id="find"><input id="q" class="search" type="search" enterkeyhint="search" placeholder="議案を探す（例：公民館、保育）" aria-label="決まったことを探す" autocomplete="off"></div>
<div id="results" aria-live="polite"></div>
{hero}
<div id="latest">
{groups}
<section id="fields">{h2('住んでいる地区から探す', 'Find')}<div class="chips">{achips}</div>
<label class="onlybox"{' hidden' if explained == total else ''}><input type="checkbox" id="onlyq" checked><span>説明があるものだけ</span></label></section>
{upc}
<section id="sessions">{h2('これまでの' + str(total) + '件', 'Sessions')}<p>{kaisu(sessions)}で扱われた{total}件を、1件1マスで並べました。賛否が議会だよりに載っている{un_ + ag_}件のうち、{un_}件は全会一致、<a href="wareta.html">{ag_}件は反対がありました</a>。</p>
<ul class="maplg"><li><i class="sq a"></i><span>反対があった</span></li><li><i class="sq"></i><span>全会一致</span></li><li><i class="sq r"></i><span>採決なし・記載なし</span></li></ul>{rows or '<p>まだデータがありません。</p>'}</section>
{about_sec}
<section>{h2('もっと知る', 'More')}<div class="cards more"><a class="card" href="giin.html"><b>議員と会派</b><span>{gf['total']}人の議員と、会派ごとの顔ぶれ</span></a><a class="card" href="sanka.html"><b>議会に参加する</b><span>傍聴・ネット中継・請願の出し方</span></a><a class="card" href="yogo.html"><b>議会の言葉の説明</b><span>専決処分、補正予算などの意味</span></a><a class="card" href="shikumi.html"><b>議会のしくみ</b><span>定例会の流れ、委員会、議案の決まり方</span></a><a class="card" href="nendo/index.html"><b>年度ごとのまとめ</b><span>その年度の予算・新しい条例・請願</span></a><a class="card" href="suji.html"><b>数字で見る</b><span>全会一致の割合、予算の移り変わり</span></a><a class="card" href="wareta.html"><b>賛否が分かれた議案</b><span>反対があった議案の一覧</span></a><a class="card" href="t/index.html"><b>テーマから探す</b><span>国民健康保険、給食、下水道など</span></a></div></section>
</div>
<p class="muted">最終確認：{e(last_checked)}</p>{SEARCH_JS}{GACHA_JS}"""
    (OUT / "search.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ogp.make(OUT / "og" / "index.png", "議会って難しい言葉ばかり。だから、猫でもわかる言葉に直しました。", "平塚市議会で決まったこと・会派ごとの賛否")
    ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME, "url": f"{SITE_URL}/", "inLanguage": "ja",
           "description": "平塚市議会で決まったことを、わかりやすい言葉で説明するサイト", "author": AUTHOR,
           "about": {"@type": "GovernmentOrganization", "name": "平塚市議会", "url": "https://www.city.hiratsuka.kanagawa.jp/gikai/"}},
          {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
              {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in gikai_faq(sessions)]}]
    return page(SITE_NAME, body, desc="平塚市議会の議案・予算・条例・請願で何が決まったかを、わかりやすい言葉で説明。会派ごとの賛否、議員の討論、市の資料へのリンクも。令和4年12月からの定例会を掲載。",
                ld=ld, full_title=f"平塚市議会をわかりやすく｜決まったこと・会派の賛否・日程｜{SITE_NAME}")


PHOTOS: dict = {}
HERO: dict = {}
THUMB: dict = {}  # 分野の一覧の小さい写真（その分野の最初の1枚）
PHOTO_WORDS: dict = {}  # words のある写真は、その言葉が出てくる議案だけに使う（例：プールの写真）
for _x in (load_json(DATA / "photos.json") or []):
    THUMB.setdefault(_x["field"], _x["file"])
    if _x.get("words"):
        PHOTO_WORDS.setdefault(_x["field"], []).append((_x["file"], _x["words"]))
        continue
    PHOTOS.setdefault(_x["field"], []).append(_x["file"])
    if _x.get("hero", True):  # hero=false は、大きく出すと商品名などが目立つ写真
        HERO.setdefault(_x["field"], []).append(_x["file"])


def photo_order(fields, text: str) -> list:
    """写真を選ぶときの分野の順番。言葉がたまたま一致しただけの分野より、議案の中身に合う分野を先にする。"""
    if "まちづくり条例" in text or "建物や開発のルール" in text:
        fields = ["まちづくり・道路"] + [f for f in fields if f != "まちづくり・道路"]
        return fields
    fs = list(fields)
    if "システム障害" in text:  # 「障害」で福祉に入ってしまうもの
        fs = [f for f in fs if f != "福祉・医療"]
    first = None
    if "功労者" in text or "副市長" in text or ("委員" in text and any(w in text for w in ("選ぶこと", "推薦すること"))):
        first = "人事・表彰"
    elif "一般会計" in text:
        first = "予算・決算"
    return [first] + [f for f in fs if f != first] if first else fs


def word_photos(field: str, text: str) -> list:
    return [f for f, ws in PHOTO_WORDS.get(field, []) if any(w in text for w in ws)]


def hero_photo(fields, root: str, seed: str, text: str = "") -> str:
    """ページの上に置く横長の写真。分野に合う写真から、ページごとに決まった1枚を選ぶ。"""
    import zlib
    for f in photo_order(fields, text):
        cand = word_photos(f, text) or HERO.get(f, [])
        if cand:
            ph = cand[zlib.crc32(seed.encode()) % len(cand)]
            return f'<figure class="hph"><img src="{root}{ph}" alt="" width="1200" height="500" decoding="async"><figcaption>写真はイメージです</figcaption></figure>'
    return ""


def photo_html(text: str, root: str = "", used=None) -> str:
    """カードの上に置く写真。件名や説明の言葉から分野を決め、その分野の写真を出す（data/photos.json）。"""
    return photo_fields(tags_for(text)["fields"], root, used, text)


def photo_fields(fields, root: str = "", used=None, text: str = "") -> str:
    """used を渡すと、同じ並びの中で同じ写真をくり返さない（合う写真がもうなければ、写真なし）。"""
    for f in photo_order(fields, text):
        for ph in word_photos(f, text) + PHOTOS.get(f, []):
            if used is None or ph not in used:
                if used is not None:
                    used.add(ph)
                return f'<img class="cph" src="{root}{ph}" alt="" width="1200" height="500" loading="lazy" decoding="async">'
    return ""


def unanimity(sessions) -> tuple:
    """会派ごとの賛否が分かる議案のうち、全会一致の件数と、反対があった件数。"""
    un = ag = 0
    for s in sessions:
        vf = load_json(DATA / "votes" / f"{s['key']}.json")
        if not vf:
            continue
        for it in s["items"]:
            if it["id"] in vf["votes"]:
                if any("反対" in x for x in vf["votes"][it["id"]].values()):
                    ag += 1
                else:
                    un += 1
    return un, ag


def gikai_facts(sessions=None) -> dict:
    m = load_json(DATA / "members.json") or {"groups": []}
    total = sum(g["count"] for g in m["groups"])
    kaiha = [g for g in m["groups"] if not g.get("independent")]
    up = load_upcoming(sessions) if sessions is not None else None
    return {"m": m, "total": total, "kaiha": len(kaiha), "indep": sum(g["count"] for g in m["groups"] if g.get("independent")), "up": up}


def gikai_faq(sessions) -> list:
    """「平塚市議会」についてよく聞かれそうなことと、その答え。答えは、このサイトに載せている市の資料の内容だけで書く。"""
    gf = gikai_facts(sessions); m = gf["m"]; up = gf["up"]
    kaiha = "、".join(f'{g["name"]}（{g["count"]}人）' for g in m["groups"] if not g.get("independent"))
    indep = f'このほか、会派に入っていない議員が{gf["indep"]}人います。' if gf["indep"] else ""
    nxt = f'次は{up["name"]}（{up.get("kaiki", "")}）です。' if up and up.get("kaiki") else ""
    qa = [
        ("平塚市議会の議員は何人ですか？", f'{gf["total"]}人です（平塚市議会の「会派・委員会の構成一覧」による）。'),
        ("平塚市議会にはどんな会派がありますか？", f'会派は{gf["kaiha"]}つあります。{kaiha}です。{indep}'),
        ("平塚市議会の定例会はいつ開かれますか？", f'3月・6月・9月・12月の年4回です。{nxt}'),
        ("平塚市議会は傍聴できますか？", "本会議は、だれでも傍聴できます。平塚市役所本館8階の傍聴受付で、住所と名前を書きます。先着順で、席は97人分（車いす席5席をふくむ）です。委員会は、委員長の許可があれば傍聴できます（席は18人分）。"),
        ("平塚市議会はインターネットで見られますか？", "本会議は、インターネットで生中継されています。あとから録画も見られます。ケーブルテレビ（湘南ケーブルネットワーク）でも生中継しています。"),
        ("平塚市議会に請願を出すにはどうすればいいですか？", "請願は、議員1人以上に「紹介議員」になってもらい、文書にして市役所本館8階の議会局に出します。委員会で審査したあと、本会議で採択か不採択かを決めます。陳情は、紹介議員がいりません。"),
    ]
    if sessions:
        s0 = sessions[0]
        qa.append(("平塚市議会で最近決まったことは？", f'いちばん新しい{s0["name"]}では、議案や請願など{len(s0["items"])}件について結果が出ました。1件ずつ、何が決まったかと会派ごとの賛否を、このサイトで説明しています。'))
    return qa


def render_giin() -> str:
    f = gikai_facts(); m = f["m"]
    blocks = ""
    for g in m["groups"]:
        rows = "".join(f'<tr><td><b>{e(x["name"])}</b><br><small class="muted">{e(x.get("kana",""))}</small></td><td>{e(x.get("roles",""))}</td></tr>' for x in g["members"])
        blocks += f'<section><h2>{e(g["name"])}<small>{g["count"]}人</small></h2><table class="gt"><tr><th>名前</th><th>役割・委員会</th></tr>{rows}</table></section>'
    body = f"""<h1>平塚市議会の議員と会派</h1>
<p>平塚市議会には、いま{f['total']}人の議員がいます。考え方の近い議員どうしで「会派」というグループを作っていて、会派は{f['kaiha']}つ、どの会派にも入っていない議員が{f['indep']}人です。</p>
<p class="muted">市のページ「<a href="{e(m.get('source',''))}">会派・委員会の構成一覧</a>」をもとに、会派の人数が多い順に、すべて同じ形で並べています（{e(m.get('updated',''))}時点）。名前のあとの役割は、市のページの記載のとおりです。</p>
{blocks}
<section>{h2('会派ごとの賛成・反対', 'Votes')}<p>どの会派が賛成し、どの会派が反対したかは、議案ごとのページに載せています。<a href="index.html#sessions">定例会ごとの一覧</a>から見られます。</p></section>"""
    ld = [crumbs(("議員と会派", "giin.html"))]
    return page("平塚市議会の議員と会派", body, path="giin.html", desc=f"平塚市議会の議員{f['total']}人と、会派ごとの所属議員の一覧。市の会派・委員会の構成一覧をもとに、すべての会派を同じ形で掲載。", ld=ld, full_title="平塚市議会の議員一覧と会派｜猫でもわかる平塚市議会")


def render_feed(sessions: list[dict]) -> str:
    entries = []
    for s in sessions:
        for it in s["items"]:
            sm = load_json(summary_path(s["key"], it["id"]))
            if sm:
                entries.append((s.get("updated") or s.get("first_seen") or f'{s["key"]}-28', sm["headline"], f'{SITE_URL}/b/{s["key"]}-{bill_slug(it["id"])}.html', f'{s["name"]} {it["label"]}'))
        entries.append((s.get("updated") or s.get("first_seen") or f'{s["key"]}-28', s["name"] + "で決まったこと", f'{SITE_URL}/s/{s["key"]}.html', f'全{len(s["items"])}件'))
    entries.sort(reverse=True)
    def rfc(d):
        try:
            return datetime.fromisoformat(d if "T" in d else d + "T00:00:00+09:00").strftime("%a, %d %b %Y %H:%M:%S %z")
        except ValueError:
            return ""
    items = "".join(f"<item><title>{e(t)}</title><link>{e(u)}</link><guid>{e(u)}</guid><description>{e(dsc)}</description><pubDate>{rfc(d)}</pubDate></item>" for d, t, u, dsc in entries[:50])
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{SITE_NAME}</title><link>{SITE_URL}/</link><description>平塚市議会で決まったことを、わかりやすく</description><language>ja</language>{items}</channel></rss>'


def render_about() -> str:
    body = f"""<h1>このサイトについて</h1>
<section>{h2('運営者', 'Operator')}
<p>平塚市議会議員の元島しん（平塚ユーチューバーしん）が運営しています。所属会派はしらさぎ・無所属クラブです。</p>
<p>運営者は採決に加わる議員の一人です。そのため、次のことを決まりにしています。</p>
<ul><li>会派ごとの賛否は、ひらつか議会だよりの審議結果一覧の記載のとおりに、すべての会派を同じ形で載せる</li>
<li>賛否についての評価（良い・悪い）は書かない</li>
<li>反対・賛成の理由は、会議録にある各会派の討論から、出典付きで載せる</li></ul></section>
<section>{h2('しくみ', 'How it works')}
<p>毎朝、プログラムが平塚市議会の議決結果のページ、ひらつか議会だより、会派構成のページ、会議録を読みに行き、新しい内容があればこのサイトを作り直します。議案のわかりやすい説明はAIが市の資料から書いています。</p>
<p>どのページが何回見られたかを数えて、<a href="access.html">アクセス数のページ</a>で公開しています。記録するのはページと日付だけで、人を見分けられる情報は記録していません。</p>
<p>説明を書くときの決まりと、プログラムはすべて公開しています。<a href="https://github.com/{REPO}">GitHub</a></p></section>
<section>{h2('間違いを見つけたら', 'Report')}
<p><a href="https://github.com/{REPO}/issues/new">こちらから報告</a>してください。</p></section>"""
    return page("このサイトについて", body, path="about.html", desc="猫でもわかる平塚市議会は、平塚市議会で決まったことを、市の公開資料をもとにやさしい言葉で説明するサイトです。運営者、説明の作り方、載せる決まりを書いています。", ld=[crumbs(("このサイトについて", "about.html"))])


def render_reason() -> str:
    body = f"""<h1>猫でもわかる平塚市議会を作った理由</h1>
<p class="muted">元島しん（平塚市議会議員）</p>
<section>{h2('議会って、言葉が難しすぎる', 'Why')}
<p>「議案第82号 令和8年度平塚市一般会計補正予算」。</p>
<p>市議会の資料は、だいたいこういう名前で並んでいます。これを見て、中身が分かる人はほとんどいないと思います。</p>
<p>でも、ちゃんと読むと中身は「65歳以上の補聴器購入に、最大6万円を助成します」だったりします。暮らしに関係する話なのに、言葉が難しいせいで、誰にも届いていない。それがずっと、もったいないと思っていました。</p></section>
<section>{h2('払った税金の行き先を、知ってほしい', 'Taxes')}
<p>作った理由は、ひとことで言うとこれです。みんなが払った税金が何に使われているのかを、市民の方に知ってほしい。</p>
<p>議会では、予算も、市のルール（条例）も、大きな工事の契約も決まっています。どれも、平塚で暮らす人の生活につながっています。</p>
<p>ただ、「議会に関心を持って」と言うだけでは、関心は持ってもらえません。知りたい気持ちはあっても、入り口で引き返してしまう人が多いと思います。だったら、入り口の言葉のほうを変えよう、と考えました。</p></section>
<section>{h2('どんなサイトか', 'What')}
<p>市の資料の難しい名前を、何が決まったのかが分かる言葉に直しています。</p>
<ul><li><b>約3行まとめ</b>：どの議案も、一番上に「何が決まった」「結果」「だれに関係するか」を約3行で載せています。「約」なのは、たまに収まらないものもあるからです。</li>
<li><b>会派ごとの賛否と議員名</b>：どの会派が賛成して、どの会派が反対したかが分かります。</li>
<li><b>議員の討論</b>：賛成・反対の理由を、会議録からそのまま抜き出しています。</li>
<li><b>元の資料へのリンク</b>：全部のページに付けています。気になったら、市の資料を自分の目で確かめられます。</li>
<li><b>用語集</b>：「専決処分」「趣旨採択」みたいな議会の言葉も、ふつうの言葉で説明しています。</li></ul>
<p>令和4年12月から今年9月までの16回の定例会、489件が読めます。分野や地域で探すこともできるので、「自分の地区の公民館どうなった？」みたいな調べ方もできます。</p></section>
<section>{h2('大事にしたこと', 'Principles')}
<p>分かりやすさと同じくらい大事にしたのは、「盛らない」「えこひいきしない」ことです。</p>
<ol><li><b>資料にないことは書かない</b>：分かりやすくするために、話を足したり、大げさにしたりはしません。市の資料から分からないことは、「資料からは分からないこと」として、そのまま書いています。</li>
<li><b>全部の会派を、同じ形で載せる</b>：賛否は、議会だよりに載っているとおりに載せています。自分の会派も、自分の討論も、ほかと同じ扱いです。</li>
<li><b>誰かを評価するサイトにはしない</b>：「この議員は良い、悪い」は書きません。誰かを下げるためではなく、決まったことを知ってもらうためのサイトです。</li></ol>
<p>自分も市議会議員なので、ここがぶれると、ただの宣伝になってしまいます。そこは絶対に守りたいところです。</p></section>
<section>{h2('きっかけは「みらい議会」', 'Origin')}
<p>きっかけは、チームみらいさんの「みらい議会」です。国会の法案を分かりやすく解説しているのを見て、「これ、平塚市議会でもやりたい」と思いました。</p>
<p>運営費はほぼ0円です。プログラムが毎朝、市のページから議決結果を読みに行き、新しい結果が出たら自動でサイトに載ります。説明の文章はAIの力を借りて、市の資料をもとに作っています。だから間違いが混じることもあります。大事なことは、ページの「元の資料」で確かめてください。</p>
<p>名前は、かなり迷いました。「中学生でもわかる」「誰でもわかる！」などいろいろ考えて、最後は「猫でもわかる」にしました。議会の話は、どうしてもかたくなりがちです。せめて入り口くらいはゆるくていいかな、と。サイトのあちこちに猫がいるので、探してみてください。</p></section>
<section>{h2('ぜひ、遊びに来てください', 'Welcome')}
<p>議会のことを全部理解しなくても大丈夫です。気になる議案をひとつ、約3行だけ読んでみてください。</p>
<p>「この説明、分かりにくい」「ここ、間違ってない？」という声も大歓迎です。もらった声で、どんどん直していきます。</p>
<p><a href="index.html">トップページへ</a></p></section>"""
    ld = [crumbs(("このサイトを作った理由", "riyuu.html")),
          {"@context": "https://schema.org", "@type": "Article", "headline": "猫でもわかる平塚市議会を作った理由", "inLanguage": "ja",
           "author": AUTHOR, "image": f"{SITE_URL}/og/index.png", "mainEntityOfPage": f"{SITE_URL}/riyuu.html"}]
    return page("このサイトを作った理由", body, path="riyuu.html", desc="平塚市議会の議案や予算は、言葉が難しくて読みにくい。それを猫でもわかる言葉に直すサイトを、平塚市議会議員の元島しんが作った理由です。", ld=ld)



# ---- 市民1人あたり ----
POP = 257320
POP_DATE = "令和8年7月1日現在"
POP_SRC = ("平塚市「人口速報ひらつか」", "https://www.city.hiratsuka.kanagawa.jp/common/200205503.pdf")


def yen(s: str):
    """「15億7,717万3,400円」「6万6千円」などを円の数にする。マイナスや読めないものは None。"""
    if not s or "マイナス" in s or "△" in s:
        return None
    t = s.replace(",", "").replace("，", "").strip()
    m = re.fullmatch(r"(?:(\d+)億)?(?:(\d+)万)?(?:(\d+)千)?(\d+)?円", t)
    if not m or not any(m.groups()):
        return None
    oku, man, sen, rest = (int(x) if x else 0 for x in m.groups())
    return oku * 10**8 + man * 10**4 + sen * 1000 + rest


def per_capita(amount: str) -> str:
    v = yen(amount)
    if not v:
        return ""
    pc = v / POP
    if pc >= 10:
        return f"約{round(pc):,}円"
    if pc >= 1:
        return f"約{pc:.1f}円"
    return ""


PC_NOTE = f'<p class="muted pcnote">※「市民1人あたり」は、金額を平塚市の人口{POP:,}人（{POP_DATE}、<a href="{POP_SRC[1]}">{POP_SRC[0]}</a>）で割った目安です。</p>'


# ---- 一覧の1行 ----
def item_row(s: dict, it: dict, prefix: str = "../") -> str:
    sm = load_json(summary_path(s["key"], it["id"]))
    vf, v = votes_for(s["key"], it["id"])
    vs = f'<span class="no">{e(vote_summary(vf, v))}</span>' if v else ""
    return (f'<div class="item">{badge(it["result"])}<div><span class="no">{e(s["name"])} {e(it["label"])}</span>'
            f'<a class="t" href="{prefix}b/{s["key"]}-{bill_slug(it["id"])}.html">{nb(sm["headline"] if sm else it["title"])}</a>{vs}</div></div>')


# ---- 地区ごとのページ ----
def area_entries(sessions):
    out = {}
    for s in sessions:
        for it in s["items"]:
            for a in tags_for(item_text(it, load_json(summary_path(s["key"], it["id"]))))["areas"]:
                out.setdefault(a, []).append((s, it))
    return out


def list_lead(what: str, entries: list) -> str:
    """一覧ページの先頭に置く、件数といちばん新しい議案の結果の文。"""
    s, it = entries[0]
    sm = load_json(summary_path(s["key"], it["id"])) or {}
    vf, v = votes_for(s["key"], it["id"])
    res = vote_headline(vf, v, it["result"]) if v else (it["result"] or "報告")
    old = entries[-1][0]["name"]
    span = f"{old}から{s['name']}までに" if old != s["name"] else f"{s['name']}で"
    return f"平塚市議会では、{span}、{what}議案や請願など{len(entries)}件が扱われました。いちばん新しいものは、{s['name']}の「{sm.get('headline') or it['title']}」で、結果は「{res}」です。"


def render_area(place: str, entries: list, upcoming_hits: list) -> str:
    rows = "".join(item_row(s, it) for s, it in entries)
    up = ""
    if upcoming_hits:
        up = f'<section>{h2("これから決まること", "Upcoming")}<ul>' + "".join(f'<li>{e(x.get("easy") or x["title"])}</li>' for x in upcoming_hits) + '</ul><p><a href="../kore.html">これから決まること（一覧）</a></p></section>'
    body = f"""<h1>平塚市{e(place)}で決まったこと</h1>
<p>{e(list_lead(f"「{place}」という地名が出てくる", entries))}</p>
<p class="muted">議案や請願の件名・説明に「{e(place)}」という地名が出てくるものを集めています。地名が書かれていない議案（市全体の予算など）でも、{e(place)}に関係することがあります。</p>
{up}<section>{h2(f'{len(entries)}件', 'Decided')}{rows}</section>
<p><a href="index.html">ほかの地区・地名を見る</a></p>"""
    return page(f"平塚市{place}で決まったこと（市議会）", body, depth=1, path=f"area/{place}.html",
                desc=list_lead(f"「{place}」という地名が出てくる", entries),
                ld=[crumbs(("地区・地名から探す", "area/index.html"), (place, f"area/{place}.html")), item_list(f"平塚市{place}で決まったこと", entries)])


def render_area_index(areas: dict) -> str:
    chips = "".join(f'<a class="chip area" href="{e(a)}.html">{e(a)}（{len(v)}）</a>' for a, v in sorted(areas.items(), key=lambda x: -len(x[1])))
    body = f"""<h1>地区・地名から探す</h1>
<p class="muted">議案や請願の件名・説明に出てくる地名ごとにまとめています。（ ）の数字は件数です。</p>
<div class="chips" style="justify-content:flex-start">{chips}</div>"""
    return page("地区・地名から探す", body, depth=1, path="area/index.html", desc="平塚市議会で決まったことを、真土・大神・四之宮など地区や地名ごとにまとめています。",
                ld=[crumbs(("地区・地名から探す", "area/index.html"))], full_title=f"平塚市議会で決まったことを地区・地名から探す｜{SITE_NAME}")


def lastmods(sessions) -> dict:
    """議案ページと定例会ページの最終更新日（説明データを最後に変えた日）。gitの履歴から取る。履歴が無ければ空。"""
    import subprocess
    try:
        log = subprocess.run(["git", "-c", "core.quotepath=false", "log", "--format=@%cs", "--name-only", "--", "data/summaries"], cwd=ROOT, capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return {}
    seen, day = {}, ""
    for line in log.splitlines():
        if line.startswith("@"):
            day = line[1:]
        elif line.strip() and line.strip().strip('"') not in seen:
            seen[line.strip().strip('"')] = day
    if len(set(seen.values())) < 2:  # 履歴が1日分しか無い（浅いチェックアウト）ときは、うその日付になるので付けない
        return {}
    out = {}
    for s in sessions:
        days = []
        for it in s["items"]:
            d = seen.get(str(summary_path(s["key"], it["id"]).relative_to(ROOT)))
            if d:
                out[f'b/{s["key"]}-{bill_slug(it["id"])}.html'] = d; days.append(d)
        if days:
            out[f's/{s["key"]}.html'] = max(days)
    return out


# ---- テーマごとのページ ----
TOPIC_MIN = 3  # 3件以上あるテーマだけページにする
TOPIC_OK: set = set()


def topic_entries(sessions):
    out = {}
    for s in sessions:
        for it in s["items"]:
            for t in topics_in(item_text(it, load_json(summary_path(s["key"], it["id"])))):
                out.setdefault(t, []).append((s, it))
    return {t: v for t, v in out.items() if len(v) >= TOPIC_MIN}


def render_topic(topic: str, entries: list) -> str:
    rows = "".join(item_row(s, it) for s, it in entries)
    first, last = entries[-1][0]["name"], entries[0][0]["name"]
    body = f"""<h1>{e(topic)}について、平塚市議会で決まったこと</h1>
{hero_photo([f for x, i in entries for f in tags_for(item_text(i, load_json(summary_path(x["key"], i["id"]))))["fields"]] if not tags_for(topic)["fields"] else tags_for(topic)["fields"], "../", topic, topic)}
<p>{e(list_lead(f"{topic}に関係する", entries))}</p>
<p class="muted">議案や請願の件名・説明に「{e(topic)}」に関係する言葉が出てくるものを、新しい順に集めています（{e(first)}から{e(last)}まで）。言葉が一致したものを機械的に集めているので、関係の薄いものが混ざることがあります。</p>
<section>{h2(f'{len(entries)}件', 'Decided')}{rows}</section>
<p><a href="index.html">ほかのテーマを見る</a>　<a href="../area/index.html">地区・地名から探す</a></p>"""
    return page(f"平塚市の{topic}について市議会で決まったこと", body, depth=1, path=f"t/{topic}.html",
                desc=list_lead(f"{topic}に関係する", entries),
                ld=[crumbs(("テーマから探す", "t/index.html"), (topic, f"t/{topic}.html")), item_list(f"{topic}について平塚市議会で決まったこと", entries)])


def render_topic_index(topics: dict) -> str:
    chips = "".join(f'<a class="chip area" href="{e(t)}.html">{e(t)}（{len(v)}）</a>' for t, v in sorted(topics.items(), key=lambda x: -len(x[1])))
    body = f"""<h1>テーマから探す</h1>
<p class="muted">国民健康保険、学校給食、下水道など、テーマごとに平塚市議会で決まったことをまとめています。（ ）の数字は件数です。</p>
<div class="chips" style="justify-content:flex-start">{chips}</div>
<p><a href="../area/index.html">地区・地名から探す</a></p>"""
    return page("テーマから探す", body, depth=1, path="t/index.html", desc="平塚市議会で決まったことを、国民健康保険・学校給食・下水道・補正予算などテーマごとにまとめています。",
                ld=[crumbs(("テーマから探す", "t/index.html"))], full_title=f"平塚市議会で決まったことをテーマから探す｜{SITE_NAME}")


# ---- これから決まること ----
def load_upcoming(sessions):
    done = {s["key"] for s in sessions}
    ups = sorted((load_json(p) for p in (DATA / "upcoming").glob("*.json")), key=lambda d: d["key"]) if (DATA / "upcoming").exists() else []
    ups = [u for u in ups if u and u["key"] not in done]
    return ups[-1] if ups else None


def sen_yen(n: int) -> str:
    """千円単位の数を「7億5,714万5,000円」の形にする。"""
    v = n * 1000
    sign = "−" if v < 0 else ""
    v = abs(v)
    oku, man, rest = v // 100000000, (v % 100000000) // 10000, v % 10000
    out = (f"{oku:,}億" if oku else "") + (f"{man:,}万" if man else "") + (f"{rest:,}" if rest or not (oku or man) else "")
    return sign + out + "円"


SUB_RE = re.compile(r"^(契約金額|指定管理者)")
FACT_RE = re.compile(r"(契約金額（変更前）|（変更後）|契約金額|契約の相手方|指定管理者|指定期間)\s*")


def up_state(up) -> dict:
    """いま会期中かどうかと、最終日。日程（「12月9日（水）〜11日（金）」の形）から読む。"""
    from datetime import date, timedelta, timezone
    if not up:
        return {"in": False}
    today = datetime.now(timezone(timedelta(hours=9))).date()
    ky, km = (int(v) for v in up["key"].split("-"))
    days = []
    for x in up.get("schedule", []):
        m = re.match(r"(\d+)月(\d+)日", x["d"])
        if not m:
            continue
        mo = int(m.group(1))
        yr = ky - 1 if (km <= 3 and mo >= 11) else ky
        m2 = re.search(r"〜(?:(\d+)月)?(\d+)日", x["d"])
        try:
            a = date(yr, mo, int(m.group(2)))
            b = date(yr, int(m2.group(1) or mo), int(m2.group(2))) if m2 else a
        except ValueError:
            continue
        days.append((a, b, x))
    if not days:
        return {"in": False}
    last = days[-1]
    return {"in": days[0][0] <= today <= last[1], "last": f"{last[0].month}月{last[0].day}日", "last_what": last[2]["what"], "before": today < days[0][0], "first": f"{days[0][0].month}月{days[0][0].day}日"}


def upcoming_items(up) -> list:
    """市の記者発表の小見出し（工事名称・施設名など）を、もとの議案にまとめる。あとから足した案件（extra_items）も入れる。"""
    out, parent = [], None
    for x in up.get("items", []):
        if SUB_RE.match(x.get("overview", "")) and parent is not None:
            name = re.sub(r"^(工事名称|名称)\s*", "", x["title"]).strip()
            parts = FACT_RE.split(x["overview"])
            facts = [(parts[i].replace("（変更後）", "契約金額（変更後）"), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2) if parts[i + 1].strip()]
            generic = "次の" in parent.get("overview", "")
            easy = x.get("easy", "") if generic or not parent.get("easy") else (parent["easy"] + x.get("easy", "") if x.get("easy") else parent["easy"])
            item = {"title": f'{parent["title"]}（{name}）', "overview": f'{parent["overview"]} {x["title"]} {x["overview"]}', "easy": easy, "facts": facts, "details": []}
            if parent.get("_used") is None:
                out[out.index(parent)] = item
                parent["_used"] = [item]
            else:
                out.insert(out.index(parent["_used"][-1]) + 1, item)
                parent["_used"].append(item)
            continue
        x = dict(x)
        out.append(x)
        parent = x
    for t in up.get("tables", []):
        for x in out:
            if x["title"] == t["after_title"]:
                x["table"] = t
    tail = [x for x in out if x["title"].startswith("追加提出予定")]
    out = [x for x in out if not x["title"].startswith("追加提出予定")] + [dict(x) for x in up.get("extra_items", [])] + tail
    return out


def render_upcoming(up) -> str:
    if not up:
        body = """<h1>これから決まること</h1><p>次の定例会の予定が出たら、ここに載せます。</p>"""
        return page("これから決まること", body, path="kore.html")
    from datetime import date, timedelta, timezone
    today = datetime.now(timezone(timedelta(hours=9))).date()
    ky, km = (int(v) for v in up["key"].split("-"))

    def span(txt):
        """「12月9日（水）〜11日（金）」から、始まりと終わりの日付を取り出す。"""
        m = re.match(r"(\d+)月(\d+)日", txt)
        if not m:
            return None, None
        mo, d1 = int(m.group(1)), int(m.group(2))
        yr = ky - 1 if (km <= 3 and mo >= 11) else ky
        m2 = re.search(r"〜(?:(\d+)月)?(\d+)日", txt)
        try:
            a = date(yr, mo, d1)
            b = date(yr, int(m2.group(1) or mo), int(m2.group(2))) if m2 else a
        except ValueError:
            return None, None
        return a, b

    spans = [span(x["d"]) for x in up.get("schedule", [])]
    spans = [(a, b) for a, b in spans if a]
    in_session = bool(spans) and spans[0][0] <= today <= spans[-1][1]
    sched, nxt_done, events = "", False, []
    for x in up.get("schedule", []):
        a, b = span(x["d"])
        mark = ""
        if a:
            if b < today:
                mark = '<span class="muted">おわり</span>'
            elif a <= today <= b:
                mark = '<b style="color:var(--red-d)">きょう</b>'; nxt_done = True
            elif not nxt_done:
                mark = '<b style="color:var(--red-d)">次</b>'; nxt_done = True
            events.append({"@type": "Event", "name": f"平塚市議会 {up['name']} {x['what']}", "startDate": a.isoformat(), "endDate": b.isoformat(),
                           "eventAttendanceMode": "https://schema.org/OfflineEventAttendanceMode", "eventStatus": "https://schema.org/EventScheduled",
                           "location": {"@type": "Place", "name": "平塚市役所 議場", "address": "神奈川県平塚市浅間町9-1"}})
        sched += f'<tr><td>{e(x["d"])}</td><td>{e(x["what"])}</td><td style="white-space:nowrap">{mark}</td></tr>'
    items = ""
    ulist = upcoming_items(up)

    def tbl(t, three=True):
        if not t:
            return ""
        head = "<tr><th>会計</th><th>増やす額</th><th>増やしたあとの合計</th></tr>" if three else "<tr><th>事業など</th><th>金額</th></tr>"
        rows = "".join("<tr><td>" + e(r[0]) + "</td>" + "".join(f'<td class="num">{sen_yen(v)}</td>' for v in r[1:]) + "</tr>" for r in t["rows"])
        if three:  # 3列はスマホではみ出すので、会計ごとに2行で見せる
            rows = "".join(f'<tr><td><b>{e(r[0])}</b><br><span class="muted nw">増やしたあとの合計<br>{sen_yen(r[2])}</span></td><td class="num" style="white-space:nowrap">{sen_yen(r[1])}</td></tr>' for r in t["rows"])
            head = "<tr><th>会計</th><th>増やす額</th></tr>"
        return f'<p class="muted" style="margin:12px 0 4px">{e(t.get("caption", ""))}</p><table class="tbl">{head}{rows}</table>'

    for x in ulist:
        det = "".join(f"<li>{e(d)}</li>" for d in x.get("details", []))
        easy = f'<p class="easy" style="display:block">{e(x["easy"])}</p>' if x.get("easy") else ""
        # 会期の途中で先に決まった議案には、手で足した印（upcoming の badges）を付ける
        bt = x.get("badge") or up.get("badges", {}).get(x["title"])
        badge = f'<span class="chip" style="margin-bottom:6px">{e(bt)}</span>' if bt else ""
        facts = ('<table class="tbl">' + "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in x["facts"]) + "</table>") if x.get("facts") else ""
        src = f'<p class="muted">出典：<a href="{e(x["source"])}">{e(x["source_name"])}</a></p>' if x.get("source_name") else ""
        items += f"""<div class="up">{badge}<h3>{e(x['title'])}</h3>{easy}{facts}{tbl(x.get('table'))}{tbl(x.get('main'), False)}{tbl(x.get('future'), False)}<details><summary>市の説明（そのまま）</summary><p>{e(x['overview'])}</p>{f'<ul>{det}</ul>' if det else ''}</details>{src}</div>"""
    c = up.get("counts")
    n_extra = sum(1 for x in up.get("extra_items", []) if x.get("badge"))
    cnt_txt = (f'市の発表では、報告{c["hokoku"]}件・議案{c["gian"]}件の計{c["total"]}件です（補正予算は会計ごとに1件と数えます）。' + (f'そのあと議案{n_extra}件が追加されました。' if n_extra else "")) if c else ""
    if items:
        lead = f'<p>市が発表した、{e(up["name"])}に出される予定の議案です。{cnt_txt}結果が出たら、ほかの議案と同じように説明ページを作ります。</p>'
        if not any(x.get("easy") for x in up["items"]):
            lead += '<p class="muted">やさしい説明は準備中です。いまは市の説明をそのまま載せています。</p>'
        items = f'<section>{h2("出される予定の議案", "Bills")}{lead}{items}<p class="muted">出典：<a href="{e(up["press"])}">平塚市 記者発表「市議会定例会の提出案件」</a></p></section>'
    else:
        items = f'<section>{h2("出される予定の議案", "Bills")}<p>市が議案の一覧を発表したら、ここに載せます。前回（令和8年9月定例会）は、定例会が始まる6日前に、市長の記者会見で発表されました。</p></section>'
    sched_sec = f'<section id="nittei">{h2(f"{up["name"]}の日程", "Schedule")}<table class="tbl"><tr><th>日</th><th>会議</th><th></th></tr>{sched}</table><p class="muted">{today.month}月{today.day}日時点の表示です。日程は変わることがあります。出典：<a href="{e(up["schedule_source"])}">平塚市議会「会議の日程」と傍聴のご案内</a></p><p>平塚市議会の定例会は、3月・6月・9月・12月の年4回です。<a href="shikumi.html">議会のしくみ</a></p></section>' if sched else ""
    body = f"""<h1>平塚市議会の日程と、これから決まること</h1>
<p class="muted">{'いま開かれている' if in_session else '次の'}定例会（{e(up['name'])}）の日程と、話し合われることです。{('会期は' + e(up['kaiki']) + 'です。') if up.get('kaiki') else ''}</p>
{sched_sec}
{items}
<section>{h2('見に行く・意見を伝える', 'Join')}<p>本会議はだれでも傍聴でき、インターネットでも見られます。<a href="sanka.html">参加のしかた</a></p></section>
<section>{h2('これまでの定例会', 'Past sessions')}<p>終わった定例会で決まったことは、<a href="index.html#sessions">定例会ごとの一覧</a>と<a href="nendo/index.html">年度ごとのまとめ</a>にあります。</p></section>"""
    return page(f"平塚市議会の日程（{up['name']}）", body, path="kore.html",
                desc=f"平塚市議会 {up['name']}の日程（{up.get('kaiki', '')}）。本会議・委員会の日と、出される予定の議案（契約の金額や相手、補正予算の内訳つき）を、結果が出る前にわかりやすく。",
                ld=[crumbs(("日程とこれから決まること", "kore.html"))] + events,
                full_title=f"平塚市議会の日程（{up['name']}）と、これから決まること｜{SITE_NAME}")


# ---- 参加ガイド ----
GUIDE_SRC = {
    "bocho": "https://www.city.hiratsuka.kanagawa.jp/gikai/page-c_02369.html",
    "chukei": "https://www.city.hiratsuka.kanagawa.jp/gikai/page-c_02288.html",
    "seigan": "https://www.city.hiratsuka.kanagawa.jp/gikai/page-c_02222.html",
    "giin": "https://www.city.hiratsuka.kanagawa.jp/gikai/page-c_02299.html",
}


def render_guide() -> str:
    g = GUIDE_SRC
    body = f"""<h1>平塚市議会に参加する（傍聴・中継・請願）</h1>
<p class="muted">議会は、見ることも、意見を伝えることもできます。平塚市議会のページに書かれていることを、やさしい言葉でまとめました。くわしいことや最新の情報は、それぞれの「元のページ」で確かめてください。</p>
<section>{h2('ネットやテレビで見る', 'Watch')}
<ul><li>本会議は、インターネットで生中継されています。あとから録画も見られます（会議のおよそ7日後から、会議録が市のサイトに載るまで）。<a href="https://hiratsuka-city.stream.jfit.co.jp/">平塚市議会 インターネット中継</a></li>
<li>ケーブルテレビ（湘南ケーブルネットワーク、デジタル002チャンネル）でも、本会議を生中継しています。</li></ul>
<p class="muted">元のページ：<a href="{g['chukei']}">市議会のテレビ・インターネット中継</a></p></section>
<section>{h2('傍聴する（会議を直接見に行く）', 'Visit')}
<ul><li><b>本会議</b>：だれでも見に行けます。市役所本館8階の傍聴受付で、住所と名前を書きます。先着順で、席は97人分（車いす席5席をふくむ）です。</li>
<li><b>小さい子どもと一緒でも大丈夫</b>：乳幼児を連れた人のための部屋が2つあります（1部屋3人くらい）。</li>
<li><b>耳が聞こえにくい人</b>：聞こえを助ける機械を5台貸し出しています。受付で伝えてください。手話通訳は、見に行きたい日の3週間前までに申し込みます。</li>
<li><b>議案の資料</b>：傍聴する人に貸し出しています。</li>
<li><b>委員会</b>：委員長の許可があれば見られます。席は18人分です。</li>
<li><b>守ること</b>：拍手やヤジはだめです。席での飲食・たばこはできません。携帯電話は音が出ないようにします。写真・録音・録画は原則できません。</li>
<li>10人以上のグループで行くときは、前もって議会局議事担当（0463-21-8791）に連絡します。</li></ul>
<p>次の定例会の日程は<a href="kore.html">これから決まること</a>にも載せています。</p>
<p class="muted">元のページ：<a href="{g['bocho']}">平塚市議会「会議の日程」と傍聴のご案内</a></p></section>
<section>{h2('請願・陳情を出す（お願いを議会に届ける）', 'Petition')}
<p>市にしてほしいことを、文書にして議会に出せます。出し方は2つあります。</p>
<ul><li><b>請願</b>：議員1人以上に「紹介議員」として名前を書いてもらう必要があります。委員会で話し合い、本会議で「採択（認める）」か「不採択（認めない）」かを決めます。結果は出した人（代表者）に知らされます。</li>
<li><b>陳情</b>：紹介議員はいりません。多くは議会運営委員会で扱いを話し合います。その結果は、出した人には知らされません（市長の担当の内容は、市から回答が来ることがあります）。</li></ul>
<p><b>書き方</b>：日付、住所、あて先（平塚市議会議長）を書き、署名するか、名前を書いてはんこを押します。団体のときは、団体名と代表者の名前を書きます。書き方の見本は元のページにあります。</p>
<p><b>出す場所</b>：市役所本館8階の議会局。</p>
<p><b>しめきり（午後5時まで）</b>：請願は、定例会の本会議2日目まで。陳情は、議会運営委員会の2日前（土・日・祝日をのぞく）まで。</p>
<p><b>知っておくこと</b>：出した請願・陳情は、全部の議員に写しが配られます。請願書と陳情書は情報公開の対象です（いっしょに出した署名簿は公開されません）。請願を出した人は、本会議3日目の正午までに申し出れば、委員会で5分以内、意見を話せることがあります。</p>
<p class="muted">元のページ：<a href="{g['seigan']}">請願・陳情の提出方法</a>　問い合わせ：議会局議事担当 0463-21-8791</p></section>
<section>{h2('議員に連絡する', 'Contact')}
<p>平塚市議会の「議員一覧」に、議員ごとの名前・会派・住所・電話番号が載っています（事務所の住所・電話のこともあります）。メールアドレスは載っていません。</p>
<p class="muted">元のページ：<a href="{g['giin']}">議員一覧</a></p></section>"""
    return page("議会に参加する（傍聴・中継・請願・議員への連絡）", body, path="sanka.html",
                desc="平塚市議会を見に行く（傍聴）、ネットで見る、請願・陳情を出す、議員に連絡する方法を、やさしい言葉で。",
                ld=[crumbs(("議会に参加する", "sanka.html"))],
                full_title=f"平塚市議会の傍聴・ネット中継・請願の出し方｜{SITE_NAME}")



def render_author() -> str:
    YT = "https://www.youtube.com/channel/UC3cnDK33dOxD3wBxF7PZrJw"
    rows = [("名前", "元島しん（もとしま しん）"), ("活動名", "平塚ユーチューバーしん"), ("生まれ", "1997年、埼玉県行田市"),
            ("住まい", "平塚市（2018年から）"), ("学歴", "日本電子専門学校 卒業"), ("家族", "息子と2人暮らしのシングルファザー"),
            ("仕事", "平塚市議会議員（2023年に初当選、1期目）"), ("会派", "しらさぎ・無所属クラブ"),
            ("委員会", "総務経済常任委員会 副委員長、ICT推進委員会（2026年9月現在）"), ("好きなこと", "ポケモンカード、動画づくり")]
    tbl = "".join(f"<tr><th>{e(a)}</th><td>{e(b)}</td></tr>" for a, b in rows)
    hist = [("2018年", "平塚市に引っ越してきて、起業"), ("2019年", "YouTubeチャンネル「平塚ユーチューバーしん」を始める"),
            ("2020年", "テイクアウト専門の惣菜店「おそうざいのGEKIRIN」を市内に開く"), ("2022年", "ポケモンカード専門店「GEKIRIN湘南平塚店」を開く"),
            ("2023年", "平塚市議会議員に初当選"), ("2025年7月", "株式会社GEKIRINを退職し、議員の仕事に専念"),
            ("2026年11月", "「猫でもわかる平塚市議会」を公開")]
    tl = "".join(f'<li><b>{e(a)}</b><span>{e(b)}</span></li>' for a, b in hist)
    body = f"""<div class="author"><img src="shin.jpg" alt="元島しんの写真" width="240" height="240">
<div><h1>作った人</h1><p class="name">元島しん<small>もとしま しん</small></p>
<p>平塚市議会議員。YouTubeの「平塚ユーチューバーしん」として、平塚のお店や街の変化を動画で伝えています。</p></div></div>
<section>{h2('プロフィール', 'Profile')}<table class="tbl prof">{tbl}</table></section>
<section>{h2('これまで', 'History')}<ol class="tl">{tl}</ol></section>
<section>{h2('議会で取り組んでいること', 'Work')}
<ul><li>子育て・教育</li><li>ひとり親の支え</li><li>まちづくり</li><li>市の情報の伝え方をよくすること</li></ul>
<p>議会での質問や市への確認を通して、市民の声と市政をつなぐことを大事にしています。</p></section>
<section>{h2('YouTube', 'YouTube')}
<p>2019年から「平塚ユーチューバーしん」として、平塚のお店の開店・閉店や街の話題を動画にしています。</p>
<p><a class="chip" href="{YT}">YouTubeチャンネルを見る</a></p></section>
<section>{h2('なぜこのサイトを作ったか', 'Why')}
<p>みんなが払った税金が何に使われているのかを、市民の方に知ってほしいからです。議会の資料は言葉が難しすぎて、暮らしに関係する話なのに届いていない。だったら、入り口の言葉のほうを変えようと思いました。</p>
<p>お店をやっていたときも、YouTubeでも、「平塚のことを、平塚の人に、わかる言葉で伝える」ことをずっとやってきました。このサイトは、それを議会でもやってみたものです。</p>
<p><a href="riyuu.html">このサイトを作った理由（くわしく）</a></p></section>
<section>{h2('このサイトで守っていること', 'Promise')}
<ul><li>市の資料にないことは書きません。</li>
<li>会派ごとの賛否は、すべての会派を同じ形で載せています。自分の会派も、ほかと同じ扱いです。</li>
<li>誰かを良い・悪いと評価するサイトにはしません。</li></ul></section>
<section>{h2('連絡', 'Contact')}
<p>「ここが分かりにくい」「間違っている」という声は、ページの一番下の「間違いを報告する」から送れます。</p>
<p><a href="https://tubehira.jp/">元島しんの公式サイト</a></p>
<p class="muted">プロフィールは、本人の公式サイトに載せている内容をもとにしています。</p></section>"""
    person = {"@context": "https://schema.org", "@type": "ProfilePage", "mainEntity": {**AUTHOR, "alternateName": "平塚ユーチューバーしん",
              "memberOf": {"@type": "Organization", "name": "しらさぎ・無所属クラブ"}, "birthDate": "1997", "birthPlace": "埼玉県行田市", "alumniOf": "日本電子専門学校", "homeLocation": "神奈川県平塚市"}}
    return page("作った人（元島しん）", body, path="author.html", desc="猫でもわかる平塚市議会を作った元島しん（平塚市議会議員）のページです。本人のサイトやYouTubeへのリンクと、このサイトとの関わりを書いています。",
                ld=[crumbs(("作った人", "author.html")), person])


def term_file(t) -> str:
    return t[0].split("（")[0]


def term_examples(sessions, t, limit=12):
    """その言葉が件名に出てくる議案（新しい順）。件名だけで判定し、推測はしない。"""
    words = [t[0].split("（")[0]] + t[4]
    out = []
    for s in reversed(sessions):
        for it in s["items"]:
            if any(w in it["title"] for w in words):
                out.append((s, it))
    return out[:limit], len(out)


def term_story(t, sessions) -> str:
    """検索でよく見られる言葉に、平塚市議会で実際にあったことを足す。数字は議案の説明と会議録のデータから。"""
    if t[0] == "討論":
        s, mf = next(((s, m) for s in sessions if (m := load_json(DATA / "minutes" / f"{s['key']}.json")) and m["debates"]), (None, None))
        if not s:
            return ""
        lis = ""
        shown = 0
        for it in s["items"]:
            ds = [d for d in mf["debates"] if d["bill"] == it["id"]]
            if not ds:
                continue
            c = {}
            for d in ds:
                k = d["stance"] or "そのほか"
                c[k] = c.get(k, 0) + 1
            sm = load_json(summary_path(s["key"], it["id"])) or {}
            lis += f'<li><a href="../b/{s["key"]}-{bill_slug(it["id"])}.html">{e(sm.get("headline") or it["title"])}</a><br><span class="muted">{e(it["label"])}　{e("、".join(f"{k} {v}人" for k, v in c.items()))}</span></li>'
            shown += 1
        return f"""<section>{h2('平塚市議会での討論', 'Examples')}
<p>{e(s['name'])}では、{shown}件の議案や請願に討論がありました。どの議案に、賛成や反対の意見が何人から出たかを、会議録から並べました。</p>
<ul class="story">{lis}</ul>
<p>それぞれのページで、議員が述べた理由を会議録の文のまま読めます。</p>
<p class="src">出典：<a href="{e(mf['source']['url'])}">{e(mf['source']['title'])}（平塚市議会会議録）</a></p></section>"""
    if t[0] == "債務負担行為":
        return f"""<section>{h2('平塚市での例', 'Examples')}
<p>来年度より先に払うお金を、先に議会で決めておくものです。平塚市は令和8年12月定例会の<a href="../b/2026-12-gian-115.html">議案第115号（一般会計の補正予算）</a>で、次のような約束の枠を決めました。</p>
<table class="tbl"><tr><th>何の約束か</th><th class="nw">金額</th></tr>
<tr><td>北・西・南図書館の管理を5年間任せる（<a href="../b/2026-12-gian-113.html">議案第113号</a>）</td><td class="nw">9億1,011万4千円</td></tr>
<tr><td>可燃ごみを集めて運ぶ</td><td class="nw">5億9,490万円</td></tr>
<tr><td>余熱利用施設の管理を5年間任せる（<a href="../b/2026-12-gian-112.html">議案第112号</a>）</td><td class="nw">5億4万4千円</td></tr>
<tr><td>学校の給食を受け取る部屋のエアコンの修理</td><td class="nw">1億4,500万円</td></tr></table>
<p class="src">出典：<a href="https://www.city.hiratsuka.kanagawa.jp/common/200211851.pdf">平塚市「令和8年度12月（第2回）補正予算書」（PDF）</a></p></section>"""
    return ""


def render_term(t, sessions) -> str:
    name = term_file(t)
    ex, n = term_examples(sessions, t)
    rows = "".join(item_row(s, it) for s, it in ex)
    exsec = (f'<section>{h2("平塚市議会での実例", "Examples")}<p class="muted">件名にこの言葉（または関係する言葉）が出てくる議案です。全部で{n}件あり、新しいものから{len(ex)}件を載せています。</p>{rows}</section>'
             if ex else "")
    story = term_story(t, sessions)
    others = "".join(f'<a class="chip area" href="{e(term_file(o))}.html">{e(o[0])}</a>' for o in glossary.TERMS if o is not t)
    body = f"""<h1>{e(t[0])}とは</h1>
<p class="muted">読み方：{e(t[1])}</p>
<section>{h2('意味', 'Meaning')}<p>{e(t[2])}</p><p class="src">出典：<a href="{e(t[3][1])}">{e(t[3][0])}</a></p>
<p class="muted">市議会や市役所が公開している用語解説をもとに、短く言い直しています。言葉の使い方は議会によって違うことがあるので、出典もあわせて見てください。</p></section>
{story}
{exsec}
<section>{h2('ほかの言葉', 'More')}<div class="chips" style="justify-content:flex-start">{others}</div><p><a href="../yogo.html">用語集にもどる</a></p></section>"""
    dt = {"@context": "https://schema.org", "@type": "DefinedTerm", "name": t[0], "description": t[2], "url": f"{SITE_URL}/y/{name}.html",
          "inDefinedTermSet": f"{SITE_URL}/yogo.html"}
    return page(f"{t[0]}とは", body, depth=1, path=f"y/{name}.html",
                desc=f"{t[0]}（{t[1]}）とは。{t[2][:70]}" + (f" 平塚市議会での実例{n}件つき。" if ex else " 平塚市議会での実例つき。" if story else ""),
                ld=[crumbs(("用語集", "yogo.html"), (t[0], f"y/{name}.html")), dt],
                full_title=f"{t[0]}とは？意味をわかりやすく" + ("（平塚市議会の実例つき）" if ex or story else "") + f"｜{SITE_NAME}")


AMT_RE = re.compile(r"(?:[\d,]+億)?[\d,]+万円|[\d,]+億円")
ACCOUNTS = [("一般会計", "市の予算（一般会計）"), ("競輪事業特別会計", "競輪"), ("国民健康保険事業特別会計", "国民健康保険"), ("水産物地方卸売市場事業特別会計", "魚の卸売市場"),
            ("介護保険事業特別会計", "介護保険"), ("後期高齢者医療事業特別会計", "75歳以上の医療保険"), ("病院事業会計", "市民病院"), ("下水道事業会計", "下水道")]


def budget_table(sessions):
    """当初予算の額（会計ごと・年度ごと）。各議案の説明に載せている額をそのまま並べる。"""
    data = {}
    for s in sessions:
        for it in s["items"]:
            m = re.match(r"^令和\s*(\d+)\s*年度平塚市(.+?)予算$", it["title"])
            if not m or "補正" in it["title"]:
                continue
            sm = load_json(summary_path(s["key"], it["id"])) or {}
            amt = next((p["amount"] for p in sm.get("points", []) if p.get("amount")), None)
            if not amt:
                txt = sm.get("headline", "") + " " + " ".join(p.get("easy", "") for p in sm.get("points", []) if "予算額" in p.get("title", ""))
                mm = AMT_RE.search(txt)
                amt = mm.group(0) if mm else None
            data.setdefault(int(m[1]), {})[m[2]] = (amt, f'b/{s["key"]}-{bill_slug(it["id"])}.html')
    return data


def render_suji(sessions) -> str:
    # 1. 定例会ごとの件数
    rows = ""; tot = 0; tot_un = 0; tot_ag = 0; tot_v = 0
    results = {}
    for s in sessions:
        vf = load_json(DATA / "votes" / f"{s['key']}.json")
        n = len(s["items"]); tot += n
        for it in s["items"]:
            rk = it.get("result") or ("報告（議決はしないもの）" if it["kind"] == "報告" else "結果待ち")
            results[rk] = results.get(rk, 0) + 1
        if vf:
            ag = sum(1 for it in s["items"] if any("反対" in x for x in vf["votes"].get(it["id"], {}).values()))
            hv = sum(1 for it in s["items"] if it["id"] in vf["votes"])
            tot_ag += ag; tot_un += hv - ag; tot_v += hv
            rows += f'<tr><td class="nw"><a href="s/{s["key"]}.html">{e(s["name"])}</a></td><td class="num">{n}</td><td class="num">{hv - ag}</td><td class="num">{ag}</td></tr>'
        else:
            rows += f'<tr><td class="nw"><a href="s/{s["key"]}.html">{e(s["name"])}</a></td><td class="num">{n}</td><td class="num">—</td><td class="num">—</td></tr>'
    pct = f"{tot_un / tot_v * 100:.0f}" if tot_v else "—"
    res_rows = "".join(f'<tr><td>{e(k)}</td><td class="num">{v}</td></tr>' for k, v in sorted(results.items(), key=lambda x: -x[1]))
    # 2. 当初予算
    bt = budget_table(sessions); years = sorted(bt)
    bhead = "".join(f"<th>令和{y}年度</th>" for y in years)
    # 会計ごとに、年度を縦に並べた棒グラフ（棒の長さは、その会計の一番多い年度を100%とする）
    brows = ""
    for acc, easy in ACCOUNTS:
        vals = {y: (yen(bt[y][acc][0]) or 0) if bt[y].get(acc) and bt[y][acc][0] else 0 for y in years}
        top = max(vals.values()) or 1
        lines = ""
        for y in years:
            v = bt[y].get(acc)
            amt = f'<a href="{v[1]}">{e(v[0])}</a>' if v and v[0] else (f'<a href="{v[1]}">説明を見る</a>' if v else "—")
            lines += f'<div class="byr"><span>令和{y}年度</span><i><em style="width:{vals[y] / top * 100:.1f}%"></em></i><b>{amt}</b></div>'
        brows += f'<div class="bac"><h3>{e(easy)}{f"<small>{e(acc)}</small>" if easy != acc else ""}</h3>{lines}</div>'
    # 3. 請願
    pet = [(s, it) for s in sessions for it in s["items"] if it["id"].startswith("請願")]
    pres = {}
    for _, it in pet:
        pres[it.get("result") or "結果待ち"] = pres.get(it.get("result") or "結果待ち", 0) + 1
    pet_txt = "、".join(f"{k}{v}件" for k, v in sorted(pres.items(), key=lambda x: -x[1]))
    first, last = sessions[-1]["name"], sessions[0]["name"]
    body = f"""<h1>数字で見る平塚市議会</h1>
<p class="muted">このサイトに載せている{e(first)}から{e(last)}までの{kaisu(sessions)}を、数字でまとめました。もとの数字は、平塚市議会の「議決結果」と「ひらつか議会だより」、各議案の資料です。数え方はページの下に書いています。</p>
<div class="stats"><div class="stat"><b class="grad">{tot}<small>件</small></b><span>議決・報告</span></div><div class="stat"><b class="grad">{pct}<small>%</small></b><span>全会一致の割合</span></div><div class="stat"><b class="grad">{len(pet)}<small>件</small></b><span>請願</span></div></div>
<section>{h2('会議ごとの件数', 'By session')}<table class="tbl"><tr><th>会議</th><th class="nw">件数</th><th class="nw">全会一致</th><th>反対が<wbr>あったもの</th></tr>{rows}</table>
<p><a href="wareta.html">反対があった{tot_ag}件の一覧を見る</a></p>
<p class="muted">「全会一致」「反対があったもの」は、会派ごとの賛否が「ひらつか議会だより」に載っている議案だけを数えています（合わせて{tot_v}件。全会一致{tot_un}件、反対があったもの{tot_ag}件）。「—」は、会派ごとの賛否の表がない会議です（議会だよりがまだ出ていない定例会と、臨時会）。</p></section>
<section>{h2('結果の内訳', 'Results')}<table class="tbl"><tr><th>結果</th><th>件数</th></tr>{res_rows}</table>
<p class="muted">結果の呼び方は議案の種類で変わります（<a href="y/議決の呼び方.html">議決の呼び方</a>）。</p></section>
<section>{h2('当初予算の移り変わり', 'Budget')}<p>毎年3月の定例会で決める、1年分の予算（当初予算）の額です。年度の途中で増やしたり減らしたりした分（補正予算）は入っていません。</p>
{brows}
<p class="muted">棒の長さは、同じ会計の中で一番多い年度をいっぱいにして比べたものです。会計どうしの大きさは比べられません。</p>
<p class="muted">額をタップすると、その議案の説明ページが開きます。「説明を見る」となっている会計は、説明ページに額を載せられていないものです。</p></section>
<section>{h2('請願の結果', 'Petitions')}<p>市民から出された請願は{len(pet)}件で、結果は{e(pet_txt)}でした。</p><p><a href="t/請願.html">請願の一覧を見る</a></p></section>
<section>{h2('年度ごとに見る', 'By year')}<p><a href="nendo/index.html">年度ごとのまとめ</a>　<a href="shikumi.html">議会のしくみ</a></p></section>
<section>{h2('数え方', 'How')}<p>件数は、市議会の「議決結果」に載っている議案・報告・請願などを1件ずつ数えています。全会一致かどうかは、「ひらつか議会だより」の会派ごとの賛否の表で、反対した会派や議員が1つもないものを全会一致としています。</p></section>"""
    return page("数字で見る平塚市議会", body, path="suji.html",
                desc=f"平塚市議会の{kaisu(sessions)}を数字で。議決{tot}件、全会一致の割合{pct}%、当初予算の移り変わり（一般会計・国民健康保険・下水道など）、請願{len(pet)}件の結果。",
                ld=[crumbs(("数字で見る平塚市議会", "suji.html"))],
                full_title=f"数字で見る平塚市議会｜議決の件数・全会一致の割合・予算の移り変わり｜{SITE_NAME}")


def render_wareta(sessions) -> str:
    secs = ""; n = 0; wl = []
    for s in sessions:
        vf = load_json(DATA / "votes" / f"{s['key']}.json")
        if not vf:
            continue
        its = [it for it in s["items"] if any("反対" in x for x in vf["votes"].get(it["id"], {}).values())]
        if its:
            n += len(its); wl += [(s, it) for it in its]
            secs += f'<section><h2>{e(s["name"])}<small>{len(its)}件</small></h2>' + "".join(item_row(s, it, "") for it in its) + "</section>"
    body = f"""<h1>賛成と反対に分かれた議案</h1>
<p class="muted">会派や議員の賛否が分かれた議案・請願を、定例会ごとに新しい順で並べています。全部で{n}件です。どの会派が反対したかは、「ひらつか議会だより」の賛否の表のとおりに、すべての会派を同じ形で載せています。賛成・反対の理由（討論）は、各議案のページで読めます。</p>
{secs}
<p><a href="suji.html">数字で見る平塚市議会</a></p>"""
    return page("賛成と反対に分かれた議案", body, path="wareta.html",
                desc=f"平塚市議会で、会派や議員の賛否が分かれた議案・請願{n}件の一覧。どの会派が反対したかを、議会だよりの記載のとおりに掲載。",
                ld=[crumbs(("賛成と反対に分かれた議案", "wareta.html")), item_list("平塚市議会で賛成と反対に分かれた議案", wl)],
                full_title=f"平塚市議会で賛成と反対に分かれた議案の一覧｜{SITE_NAME}")


# ---- 年度ごとのまとめ ----
def fy_of(s) -> int:
    """定例会が入る年度（4月から翌年3月）を、令和の年で返す。"""
    return (s["year"] if s["month"] >= 4 else s["year"] - 1) - 2018


def fy_groups(sessions) -> dict:
    out = {}
    for s in sessions:
        out.setdefault(fy_of(s), []).append(s)
    return out


def render_nendo(fy: int, ss: list, all_fy: list) -> str:
    name = f"令和{fy}年度"
    ss = sorted(ss, key=lambda x: x["key"])
    pairs = [(s, it) for s in ss for it in s["items"]]
    total = len(pairs)
    un = ag = 0
    split = []
    for s in ss:
        vf = load_json(DATA / "votes" / f"{s['key']}.json")
        if not vf:
            continue
        for it in s["items"]:
            if it["id"] in vf["votes"]:
                if any("反対" in x for x in vf["votes"][it["id"]].values()):
                    ag += 1; split.append((s, it))
                else:
                    un += 1

    def sec(title, en, rows, lead=""):
        if not rows:
            return ""
        return f'<section>{h2(f"{title}（{len(rows)}件）", en)}{lead}' + "".join(item_row(s, it) for s, it in rows) + "</section>"

    tosho = [(s, it) for s, it in pairs if re.match(r"^令和\s*\d+\s*年度平塚市.+予算$", it["title"]) and "補正" not in it["title"]]
    hosei = [(s, it) for s, it in pairs if "一般会計補正予算" in it["title"]]
    newj = [(s, it) for s, it in pairs if it["kind"] == "議案" and it["title"].endswith("条例") and "改正" not in it["title"] and "廃止" not in it["title"]]
    haishi = [(s, it) for s, it in pairs if it["kind"] == "議案" and "廃止する条例" in it["title"]]
    kessan = [(s, it) for s, it in pairs if it["kind"] == "認"]
    seigan = [(s, it) for s, it in pairs if it["kind"] in ("請願", "陳情")]
    kaigian = [(s, it) for s, it in pairs if it["kind"] == "会議案"]
    srows = "".join(f'<tr><td><a href="../s/{s["key"]}.html">{e(s["name"])}</a></td><td class="num">{len(s["items"])}</td></tr>' for s in ss)
    months = {s["month"] for s in ss}
    part = ""
    if not {6, 9, 12, 3} <= months:
        miss = "、".join(f"{m}月" for m in (6, 9, 12, 3) if m not in months)
        part = f'<p class="muted">この年度は、{miss}の定例会がこのサイトに載っていません。数字は、載っている定例会だけのものです。</p>'
    vt = f'<div><b>{un}件</b>全会一致</div><div><b>{ag}件</b>反対があったもの</div>' if un + ag else ""
    nav = "".join((f'<b class="chip area">令和{y}年度</b>' if y == fy else f'<a class="chip area" href="令和{y}年度.html">令和{y}年度</a>') for y in all_fy)
    body = f"""<h1>{name}に平塚市議会で決まったこと</h1>
<p class="muted">{name}（{fy + 2018}年4月から{fy + 2019}年3月）に開かれた定例会と臨時会の議案・請願などを、種類ごとに並べました。並べ方は機械的で、件名と市議会の「議決結果」の区分だけで分けています。</p>
{part}
<div class="role"><div><b>{total}件</b>議案・報告・請願など</div>{vt}</div>
<section>{h2('定例会と臨時会', 'Sessions')}<table class="tbl"><tr><th>会議</th><th>件数</th></tr>{srows}</table></section>
{sec('次の年度の当初予算', 'Budget', tosho, '<p>3月の定例会で、次の4月から1年分の予算を決めます。</p>')}
{sec('一般会計の補正予算', 'Revised budget', hosei, '<p>年度の途中で、予算を増やしたり減らしたりしたものです。</p>')}
{sec('決算の認定', 'Accounts', kessan, '<p>前の年度のお金の使い方を確かめたものです。</p>')}
{sec('新しくできた条例', 'New ordinances', newj, '<p>件名が「…条例」で、改正や廃止ではないものです。</p>')}
{sec('なくした条例', 'Repealed', haishi)}
{sec('請願・陳情', 'Petitions', seigan)}
{sec('議員が出した議案・意見書', 'Council proposals', kaigian)}
{sec('賛成と反対に分かれたもの', 'Split votes', split, '<p>会派ごとの賛否は「ひらつか議会だより」の表のとおりです。</p>')}
<section>{h2('ほかの年度', 'Other years')}<div class="chips" style="justify-content:flex-start">{nav}</div>
<p><a href="../suji.html">数字で見る平塚市議会</a>　<a href="../shikumi.html">議会のしくみ</a></p></section>"""
    return page(f"{name}に平塚市議会で決まったこと", body, depth=1, path=f"nendo/{name}.html",
                desc=f"平塚市議会で{name}に決まったこと{total}件を、当初予算・補正予算・決算・新しい条例・請願などの種類ごとに。会派ごとの賛否つき。",
                ld=[crumbs(("年度ごとのまとめ", "nendo/index.html"), (name, f"nendo/{name}.html"))])


def render_nendo_index(groups: dict) -> str:
    rows = "".join(f'<tr><td><a href="令和{y}年度.html">令和{y}年度</a><br><small class="muted">{y + 2018}年4月から{y + 2019}年3月</small></td><td class="num">{len(groups[y])}</td><td class="num">{sum(len(s["items"]) for s in groups[y])}</td></tr>' for y in sorted(groups, reverse=True))
    body = f"""<h1>年度ごとのまとめ</h1>
<p class="muted">市役所の1年は4月に始まり、次の年の3月に終わります（年度）。年度ごとに、平塚市議会で決まったことをまとめています。</p>
<table class="tbl"><tr><th>年度</th><th>会議の回数</th><th>件数</th></tr>{rows}</table>
<p><a href="../suji.html">数字で見る平塚市議会</a></p>"""
    return page("年度ごとのまとめ", body, depth=1, path="nendo/index.html", desc="平塚市議会で決まったことを、令和4年度からの年度ごとにまとめています。当初予算・補正予算・決算・新しい条例・請願の一覧。",
                ld=[crumbs(("年度ごとのまとめ", "nendo/index.html"))], full_title=f"平塚市議会で決まったこと 年度ごとのまとめ｜{SITE_NAME}")


# ---- 議会のしくみ ----
SHIKUMI_SRC = "https://www.city.hiratsuka.kanagawa.jp/gikai/page-c_02242.html"
IINKAI = [("総務経済常任委員会", "市長室、企画政策部、総務部、産業振興部、公営事業部、会計課、選挙管理委員会、監査委員、農業委員会のこと。ほかの委員会の担当にならないことも、ここで扱います。"),
          ("環境厚生常任委員会", "福祉部、健康・こども部、福祉事務所、環境部、市民病院のこと。"),
          ("教育民生常任委員会", "市民部、教育委員会のこと。"),
          ("都市建設常任委員会", "まちづくり政策部、都市整備部、土木部、消防本部のこと。"),
          ("予算決算常任委員会", "予算と決算のこと。")]


def render_shikumi(sessions) -> str:
    gf = gikai_facts(sessions); m = gf["m"]
    names = [x for g in m["groups"] for x in g["members"]]
    irows = ""
    for nm, tan in IINKAI:
        n = sum(1 for x in names if nm in x.get("roles", ""))
        cnt = "議長をのぞく全員" if nm == "予算決算常任委員会" else (f"{n}人" if n else "—")
        irows += f"<tr><td><b>{e(nm)}</b><br><span class=\"muted\" style=\"font-size:13px\">{e(tan)}</span></td><td class=\"num\">{cnt}</td></tr>"
    def months_of(pred):
        ms = sorted({s["month"] for s in sessions for it in s["items"] if pred(it)}, key=lambda x: (x - 4) % 12)
        return "・".join(f"{x}月" for x in ms)
    m_tosho = months_of(lambda it: re.match(r"^令和\s*\d+\s*年度平塚市一般会計予算$", it["title"]))
    m_kessan = months_of(lambda it: it["kind"] == "認")
    up = gf["up"]
    nxt = f'<p>次は<a href="kore.html">{e(up["name"])}</a>です。</p>' if up else ""
    faq = [("平塚市議会の定例会は年に何回ありますか？", "年4回です。3月・6月・9月・12月に開かれます。必要なときには、臨時会も開かれます。"),
           ("平塚市議会にはどんな委員会がありますか？", "常任委員会が5つあります。総務経済、環境厚生、教育民生、都市建設、予算決算の各常任委員会です。このほかに議会運営委員会があり、必要なときは特別委員会を作ります。"),
           ("議案はどうやって決まりますか？", "本会議の初日に市長が議案を出して理由を説明し、2日目から5日目に議員が質問します。そのあと担当の常任委員会でくわしく調べ、本会議の最終日に、委員長の報告と討論のあと採決します。"),
           ("議案は何人の賛成で決まりますか？", "特別な場合をのぞき、出席した議員の過半数で決まります。会議を開くには、議員の定数の半分以上の出席が必要です。")]
    body = f"""<h1>平塚市議会のしくみ</h1>
<p class="muted">平塚市議会のページ「<a href="{SHIKUMI_SRC}">市議会のしくみ</a>」に書かれていることを、やさしい言葉でまとめました。委員会の人数は、市の「<a href="{e(m.get('source', ''))}">会派・委員会の構成一覧</a>」（{e(m.get('updated', ''))}時点）から数えています。</p>
<section>{h2('議会と市長', 'Council and mayor')}
<p>市議会は、市民に選ばれた議員が、市の進め方を話し合って決めるところです。条例（市のルール）や予算を<b>決める</b>のが議会、決まったことを<b>実行する</b>のが市長です。議会と市長は、どちらが上ということはなく、対等です。</p>
<p>平塚市議会の議員は、いま{gf['total']}人です。<a href="giin.html">議員と会派</a></p></section>
<section>{h2('定例会と臨時会', 'Sessions')}
<p>決まった時期に開く会議を<a href="y/定例会.html">定例会</a>といいます。平塚市議会では<b>3月・6月・9月・12月の年4回</b>です。このほか、必要なときに<a href="y/臨時会.html">臨時会</a>を開きます。このサイトに載せている臨時会は、どれも5月に開かれたものです。</p>
<p>このサイトに載せている定例会では、1年分の予算（<a href="y/当初予算.html">当初予算</a>）は{m_tosho}の定例会で、前の年度の<a href="y/決算.html">決算</a>は{m_kessan}の定例会で扱われています。</p>{nxt}</section>
<section>{h2('本会議と委員会', 'Plenary and committees')}
<p><a href="y/本会議.html">本会議</a>は、議員全員が集まる会議です。議会としての最後の答えは、ここで決めます。</p>
<p>議案は数が多く内容も細かいので、分野ごとの<b>常任委員会</b>に分かれて、くわしく調べます。平塚市議会の常任委員会は5つです。</p>
<div style="overflow-x:auto"><table class="tbl"><tr><th>委員会と、担当すること</th><th>人数</th></tr>{irows}</table></div>
<ul><li><b>議会運営委員会</b>：議会の進め方を話し合う委員会です。</li>
<li><b>特別委員会</b>：必要なときに、議会の議決で作る委員会です。</li></ul></section>
<section>{h2('定例会の流れ', 'Flow')}
<ol><li><b>本会議の初日</b>：市長が議案を出し、なぜ必要かを説明します。</li>
<li><b>本会議の2日目から5日目</b>：議員が質問します。議案についての質問と、市の仕事全体についての質問（一般質問）を合わせて「総括質問」と呼びます。そのあと、議案を担当の常任委員会にまかせます（<a href="y/付託.html">付託</a>）。</li>
<li><b>委員会</b>：それぞれの委員会が、議案をくわしく調べます。</li>
<li><b>本会議の最終日</b>：委員長が、委員会で調べた経過と結果を報告します。賛成・反対の意見を述べる<a href="y/討論.html">討論</a>のあと、採決して決めます。</li></ol>
<p>議員が出した議案は、本会議で質問・討論・採決をします。<a href="y/請願.html">請願</a>は、委員会で調べてから、最終日に討論・採決をします。</p>
<p class="muted">市のページには、流れの図もあります（<a href="https://www.city.hiratsuka.kanagawa.jp/common/100058193.png">定例会の流れの図</a>）。</p></section>
<section>{h2('会議のルール', 'Rules')}
<ul><li><b>定足数</b>：議員の定数の半分以上が出席しないと、会議を開けません。</li>
<li><b>過半数で決める</b>：特別な場合をのぞき、出席した議員の過半数で決めます。</li>
<li><b>一事不再議</b>：一度決めたことと同じ内容は、その会期のあいだ、もう一度話し合いません。</li>
<li><b>会議は公開</b>：秘密会をのぞき、公開します。傍聴ができ、会議録も公開されます。<a href="sanka.html">傍聴・中継の見方</a></li></ul></section>
<section>{h2('議会ができること', 'Powers')}
<ul><li><b>議決権</b>：条例を作る・変える・なくす、予算を決める、決算を認める、税や手数料の集め方を決める、一定の金額以上の契約や財産の売り買いを認める、など。</li>
<li><b>選挙権</b>：議長、副議長、選挙管理委員会の委員などを選びます。</li>
<li><b>同意権</b>：市長が副市長、監査委員、教育委員会の委員などを選ぶときに、同意するかどうかを決めます。</li>
<li><b>検査および監査請求権</b>：市の仕事を調べたり、監査委員に監査を求めたりできます。</li>
<li><b>調査権</b>：市の仕事について調査できます。</li>
<li><b>意見書提出権</b>：国や県などに<a href="y/意見書.html">意見書</a>を出せます。</li>
<li><b>請願受理権</b>：市民からの請願を受け取ります。<a href="sanka.html">請願・陳情の出し方</a></li></ul>
<p>実際にどんな議決があったかは、<a href="suji.html">数字で見る平塚市議会</a>と<a href="nendo/index.html">年度ごとのまとめ</a>で見られます。結果の呼び方は<a href="y/議決の呼び方.html">議決の呼び方</a>にまとめています。</p></section>
<section>{h2('よくある質問', 'FAQ')}{''.join(f'<details class="faq"><summary>{e(q)}</summary><p>{e(a)}</p></details>' for q, a in faq)}</section>
<p class="muted">元のページ：<a href="{SHIKUMI_SRC}">平塚市議会「市議会のしくみ」</a></p>"""
    ld = [crumbs(("議会のしくみ", "shikumi.html")),
          {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq]}]
    return page("平塚市議会のしくみ", body, path="shikumi.html",
                desc="平塚市議会のしくみをやさしい言葉で。年4回の定例会、本会議と5つの常任委員会、議案が決まるまでの流れ、会議のルール、議会ができること。",
                ld=ld, full_title=f"平塚市議会のしくみ｜定例会の流れ・委員会・議案の決まり方｜{SITE_NAME}")


def render_glossary() -> str:
    items = ""
    for t in glossary.TERMS:
        items += f'<dt id="{glossary.slug(t[0])}"><a href="y/{e(term_file(t))}.html">{e(t[0])}</a><small>{e(t[1])}</small></dt><dd>{e(t[2])}</dd><dd class="src">出典：<a href="{e(t[3][1])}">{e(t[3][0])}</a></dd>'
    body = f"""<h1>議会の言葉の説明</h1>
<p class="muted">議案や結果によく出てくる言葉を、市議会や市役所が公開している用語解説をもとに、短く言い直しています。言葉の使い方は議会によって違うことがあるので、出典もあわせて見てください。</p>
<section>{h2('用語集', 'Glossary')}<dl class="terms">{items}</dl></section>"""
    dts = {"@context": "https://schema.org", "@type": "DefinedTermSet", "name": "議会の言葉の説明（用語集）", "url": f"{SITE_URL}/yogo.html",
           "hasDefinedTerm": [{"@type": "DefinedTerm", "name": t[0], "description": t[2], "url": f"{SITE_URL}/yogo.html#{glossary.slug(t[0])}"} for t in glossary.TERMS]}
    return page("議会の言葉の説明（用語集）", body, path="yogo.html", desc="専決処分、継続費、趣旨採択など、平塚市議会でよく出てくる言葉を、やさしい言葉で説明する用語集。実際の議案の例つき。", ld=[crumbs(("用語集", "yogo.html")), dts],
                full_title=f"議会の用語集｜専決処分・継続費・趣旨採択などをやさしく説明｜{SITE_NAME}")


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "s").mkdir(parents=True)
    (OUT / "b").mkdir()
    sessions = load_sessions()
    topics = topic_entries(sessions)
    TOPIC_OK.update(topics)
    lc = (DATA / "last_checked.txt")
    last = lc.read_text().strip() if lc.exists() else ""
    if last:
        last = datetime.fromisoformat(last).strftime("%Y年%-m月%-d日 %H:%M")
    from collections import Counter
    hc = Counter((load_json(summary_path(s["key"], it["id"])) or {}).get("headline") or it["title"] for s in sessions for it in s["items"])
    DUP_HEADLINES.update(h for h, n in hc.items() if n > 1)
    IDX[:] = build_search_index(sessions)
    for s in sessions:
        (OUT / "s" / f"{s['key']}.html").write_text(render_session(s), encoding="utf-8")
        for it in s["items"]:
            sm = load_json(summary_path(s["key"], it["id"]))
            (OUT / "b" / f"{s['key']}-{bill_slug(it['id'])}.html").write_text(render_bill(s, it, sm), encoding="utf-8")
    for a, b in MOVED.items():
        (OUT / a).write_text(f'<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8"><title>ページが移りました｜{SITE_NAME}</title><link rel="canonical" href="{SITE_URL}/{b}"><meta http-equiv="refresh" content="0; url=../{b}"></head><body><h1>ページが移りました</h1><p><a href="../{b}">このページは移りました。新しいページを開く</a></p></body></html>', encoding="utf-8")
    (OUT / "index.html").write_text(render_index(sessions, last), encoding="utf-8")
    (OUT / "about.html").write_text(render_about(), encoding="utf-8")
    (OUT / "yogo.html").write_text(render_glossary(), encoding="utf-8")
    (OUT / "suji.html").write_text(render_suji(sessions), encoding="utf-8")
    (OUT / "wareta.html").write_text(render_wareta(sessions), encoding="utf-8")
    (OUT / "shikumi.html").write_text(render_shikumi(sessions), encoding="utf-8")
    (OUT / "nendo").mkdir(exist_ok=True)
    fg = fy_groups(sessions)
    for y, ss in fg.items():
        (OUT / "nendo" / f"令和{y}年度.html").write_text(render_nendo(y, ss, sorted(fg, reverse=True)), encoding="utf-8")
    (OUT / "nendo" / "index.html").write_text(render_nendo_index(fg), encoding="utf-8")
    (OUT / "y").mkdir(exist_ok=True)
    for t in glossary.TERMS:
        (OUT / "y" / f"{term_file(t)}.html").write_text(render_term(t, sessions), encoding="utf-8")
    (OUT / "riyuu.html").write_text(render_reason(), encoding="utf-8")
    (OUT / "giin.html").write_text(render_giin(), encoding="utf-8")
    (OUT / "author.html").write_text(render_author(), encoding="utf-8")
    up = load_upcoming(sessions)
    (OUT / "kore.html").write_text(render_upcoming(up), encoding="utf-8")
    (OUT / "sanka.html").write_text(render_guide(), encoding="utf-8")
    (OUT / "area").mkdir(exist_ok=True)
    areas = area_entries(sessions)
    for a, ents in areas.items():
        hits = [x for x in (up or {}).get("items", []) if a in x["title"] + x.get("overview", "") + " ".join(x.get("details", []))]
        (OUT / "area" / f"{a}.html").write_text(render_area(a, ents, hits), encoding="utf-8")
    (OUT / "area" / "index.html").write_text(render_area_index(areas), encoding="utf-8")

    (OUT / "t").mkdir(exist_ok=True)
    for t, ents in topics.items():
        (OUT / "t" / f"{t}.html").write_text(render_topic(t, ents), encoding="utf-8")
    (OUT / "t" / "index.html").write_text(render_topic_index(topics), encoding="utf-8")

    if GC_CODE:
        (OUT / "access.html").write_text(render_access(sessions), encoding="utf-8")
    for f in list((ROOT / "assets").glob("*.png")) + list((ROOT / "assets").glob("*.jpg")) + list((ROOT / "assets").glob("*.txt")):
        shutil.copy(f, OUT / f.name)
    # 404 はどの階層のURLでも出るので、画像とリンクをサイトの先頭からの道順（/〜）にする
    (OUT / "404.html").write_text(re.sub(r'\b(href|src)="(?!https?:|/|#|mailto:|data:)', r'\1="/', page("ページが見つかりません", '<h1>ページが見つかりません</h1><p>このページはなくなったか、URLが違うようです。</p><p><a href="/index.html">トップページへ</a></p>', path="404.html").replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta name="robots" content="noindex">', 1)), encoding="utf-8")
    PAGES.remove("404.html")
    from urllib.parse import quote as _q
    lm = lastmods(sessions)
    for d_, grp in (("t", topics), ("area", areas)):
        for k_, ents in grp.items():
            ds = [lm[u] for u in (f'b/{x["key"]}-{bill_slug(i["id"])}.html' for x, i in ents) if u in lm]
            if ds:
                lm[f"{d_}/{k_}.html"] = max(ds)
    urls = "".join(f"<url><loc>{SITE_URL}/{_q(u)}</loc>" + (f"<lastmod>{lm[u]}</lastmod>" if u in lm else "") + "</url>" for u in PAGES)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', encoding="utf-8")
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot-Extended", "Bingbot"]
    (OUT / "robots.txt").write_text("".join(f"User-agent: {b}\nAllow: /\n\n" for b in bots) + f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")
    write_llms(sessions)
    (OUT / "feed.xml").write_text(render_feed(sessions), encoding="utf-8")
    (OUT / "CNAME").write_text(DOMAIN + "\n")
    (OUT / ".nojekyll").write_text("")
    print(f"サイトを作成: 定例会{len(sessions)}件")


if __name__ == "__main__":
    main()
