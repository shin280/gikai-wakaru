"""公開のあと、変わったページをIndexNow（Bingなどの検索エンジンへの更新通知）で知らせる。
サイトマップの最終更新日が直近2日のページと、トップ・一覧のページだけを送る。失敗しても公開は止めない。"""
import json, re, sys, urllib.request
from datetime import date, timedelta
from pathlib import Path

HOST = "gikai.tubehira.jp"
KEY = "b56bdecdb0192a563ff91c8845f23290"
sm = (Path(__file__).resolve().parent.parent / "site" / "sitemap.xml").read_text(encoding="utf-8")
since = (date.today() - timedelta(days=2)).isoformat()
urls = []
for loc, lm in re.findall(r"<url><loc>([^<]+)</loc>(?:<lastmod>([^<]+)</lastmod>)?</url>", sm):
    if (lm and lm >= since) or (not lm and loc.count("/") <= 4):
        urls.append(loc)
if "--all" in sys.argv:
    urls = re.findall(r"<loc>([^<]+)</loc>", sm)
print("IndexNow:", len(urls), "URLs")
if urls:
    body = json.dumps({"host": HOST, "key": KEY, "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls[:10000]}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body, headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        print("status", urllib.request.urlopen(req, timeout=60).status)
    except Exception as ex:
        print("IndexNow failed:", ex)
