"""市が同じURLに別のPDFを上書きしていた分を、インターネットアーカイブの当時の保存分から取る（作業用）。
使い方: python scripts/fetch_gian_ts.py out <キー> <タイムスタンプ> <番号,番号,...>"""
import subprocess, sys, time
from pathlib import Path
import requests
out = Path(sys.argv[1]) / "gian" / sys.argv[2]; out.mkdir(parents=True, exist_ok=True)
for n in sys.argv[4].split(","):
    u = f"https://web.archive.org/web/{sys.argv[3]}id_/https://www.city.hiratsuka.kanagawa.jp/common/{n}.pdf"
    for i in range(4):
        try:
            r = requests.get(u, timeout=180)
            break
        except Exception as ex:
            print("retry", n, ex, flush=True); time.sleep(20); r = None
    if r is None or r.status_code != 200 or r.content[:4] != b"%PDF":
        print("MISSING", n, getattr(r, "status_code", None), flush=True); continue
    (out / f"{n}.pdf").write_bytes(r.content)
    subprocess.run(["pdftotext", "-layout", str(out / f"{n}.pdf"), str(out / f"{n}.txt")], check=False)
    print(n, len(r.content), r.url, flush=True); time.sleep(3)
