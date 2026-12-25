---
name: verify
description: サイトを作り直し、本物のブラウザで開いて壊れていないか確かめる。build.py・style.css・data・説明文を直したあと、終わったと言う前に使う。
---

# 確かめ方

1. 準備（足りないときだけ）：`pip install requests beautifulsoup4 pillow fugashi unidic-lite playwright`。Chrome がなければ `playwright install chromium`
2. `python3 scripts/build.py`
3. `python3 .claude/skills/verify/check.py`
   - ページ数、リンク切れ、タイトルの抜け、組み立て失敗の跡を全ページで見る
   - 討論の立場（賛成・反対など）を、会議録で確かめた正解表 `debates.json` と、会派の賛否に突き合わせる。新しい定例会の討論は、会議録の本文を読んで確かめてから正解表に足す
   - 会派ごとの賛否を、議会だよりの原本と照合した正解表 `votes.json` に突き合わせる。新しい号が出たら、PDFの画像を見て確かめてから正解表に足す
   - 説明文の金額を、市の資料と突き合わせた正解表 `amounts.json` に照らす。新しい金額は、出典の数字と項目名の両方を見てから足す（出典の本文はブランチ `kaigiroku-data` の `press/` と `gian/`）
   - 説明文の日付と名前も、正解表 `facts.json` に照らす。始まる日が2つ以上ある条例は、議案書の附則（「ただし」「第2条の規定は」）を読み、どの部分がどの日からかまで合わせてから足す
   - スマホの幅で開き、検索・分野ボタン・やさしく/詳しくの切り替え・横はみ出し・JavaScriptのエラーを見る
   - 画面の写真が `/tmp/verify/` に出る
4. 直したページを `python3 .claude/skills/verify/check.py b/2026-12-xx.html` のように指定してもう一度開き、写真を自分の目で見る
5. 直した所を壊すつもりで試す（空、長い文字、件数0、否決の議案、説明がない議案など）

# 報告

- 「動いた」ではなく、何を開いて何を見たかを書く
- 確かめていないことも書く
- 検査に落ちたら、検査をゆるめず原因を直す
