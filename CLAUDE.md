# 猫でもわかる平塚市議会

返答・コミット・PRの文は日本語で書く。

- 作業の前に、関係するものを読む：何のためのサイトか `docs/PRODUCT.md`、見た目 `docs/DESIGN.md`、守ること `docs/SECURITY.md`、説明文の書き方 `prompts/summary-rules.md`
- サイトを作る：`python3 scripts/build.py`（`site/` に出る。`site/` はコミットしない）
- 直したら、終わったと言う前に `verify` スキルで確かめる
- `main` に入ると、そのまま本番（https://gikai.tubehira.jp）に公開される
