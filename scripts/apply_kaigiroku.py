"""会議録で確かめた内容を説明（data/summaries）に反映する（作業用）。
使い方: python scripts/apply_kaigiroku.py <パッチのJSON>
パッチ: {"定例会キー": {"議案id": {"why": [...], "council_qa": [{"q","a","who"}], "points_add": [{...}],
         "unknowns": [...残すもの], "sources_add": [{"title","url"}], "headline": "（直すときだけ）"}}}
"""
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
patch = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
n = 0
for key, items in patch.items():
    for iid, up in items.items():
        p = DATA / "summaries" / key / f"{iid}.json"
        sm = json.loads(p.read_text(encoding="utf-8"))
        if "headline" in up:
            sm["headline"] = up["headline"]
        for k in ("why", "council_qa"):
            if up.get(k):
                sm[k] = up[k]
        if up.get("points_add"):
            sm["points"] = sm.get("points", []) + up["points_add"]
        if "unknowns" in up:
            sm["unknowns"] = up["unknowns"]
        for s in up.get("sources_add", []):
            if s["url"] not in [x["url"] for x in sm.get("sources", [])]:
                sm.setdefault("sources", []).append(s)
        p.write_text(json.dumps(sm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        n += 1
print(f"{n}件を更新")
