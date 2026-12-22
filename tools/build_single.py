"""把整個網站打包成根目錄的單一 index.html（直接開啟即可分析，也可直接放上 GitHub Pages）。

用法：python tools/build_single.py
改過 server/、static/ 或 sample_data/ 之後要重新執行一次。
"""
import base64
import io
import json
import os
import re
import sys
import tarfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")
os.environ["DINGDING_BROWSER"] = "1"   # 讓 charts.py 產生瀏覽器版的字型選單
sys.path.insert(0, ROOT)

from server.charts import public_charts  # noqa: E402
from server.core import to_jsonable  # noqa: E402
from server.methods import public_specs  # noqa: E402


def read(*p, mode="r"):
    with open(os.path.join(*p), mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def python_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for d, _, files in sorted(os.walk(os.path.join(ROOT, "server"))):
            for f in sorted(files):
                if f.endswith(".py"):
                    p = os.path.join(d, f)
                    z.write(p, os.path.relpath(p, ROOT).replace(os.sep, "/"))
        z.write(os.path.join(ROOT, "sample_data", "demo_clinical.csv"), "sample_data/demo_clinical.csv")
        wheels = os.path.join(ROOT, "tools", "wheels")
        for w in sorted(os.listdir(wheels)):   # Pyodide 沒有內建的純 Python 套件
            p = os.path.join(wheels, w)
            if w.endswith(".whl"):
                with zipfile.ZipFile(p) as src:
                    for n in src.namelist():
                        if not n.endswith("/") and not (n.startswith("lifelines/datasets/") and not n.endswith(".py")):
                            z.writestr(n, src.read(n))
            elif w.endswith(".tar.gz"):        # autograd-gamma 只有原始碼套件
                with tarfile.open(p) as src:
                    for m in src.getmembers():
                        n = m.name.split("/", 1)[-1]
                        if m.isfile() and n.startswith("autograd_gamma/"):
                            z.writestr(n, src.extractfile(m).read())
    return buf.getvalue()


def data_uri(rel: str) -> str:
    mime = {".svg": "image/svg+xml", ".jpg": "image/jpeg", ".png": "image/png",
            ".xls": "application/vnd.ms-excel"}[os.path.splitext(rel)[1]]
    return f"data:{mime};base64," + base64.b64encode(read(STATIC, rel, mode="rb")).decode()


def script(js: str) -> str:
    return "<script>" + re.sub(r"</(script)", r"<\\/\1", js, flags=re.I).replace("<!--", "<\\!--") + "</script>"


def main():
    html = read(STATIC, "index.html")
    html = re.sub(r"<!-- file-redirect -->.*?<!-- /file-redirect -->\n?", "", html, flags=re.S)
    html = re.sub(r'<link rel="stylesheet" href="(css/[^"?]+)[^"]*">', lambda m: f"<style>{read(STATIC, m[1])}</style>", html)
    html = re.sub(r'(src|href)="((?:img|files)/[^"?]+)[^"]*"', lambda m: f'{m[1]}="{data_uri(m[2])}"', html)
    bundle = json.dumps({"methods": to_jsonable(public_specs()), "charts": to_jsonable(public_charts()),
                         "zip": base64.b64encode(python_zip()).decode()}, ensure_ascii=False)

    def js(m):
        out = script(read(STATIC, m[1]))
        if m[1] == "js/app.js":
            out = script("window.DINGDING_BUNDLE=" + bundle) + "\n" + script(read(STATIC, "js/engine.js")) + "\n" + out
        return out
    html = re.sub(r'<script src="([^"?]+)[^"]*"></script>', js, html)
    html = html.replace("<head>", "<head>\n<!-- 自動產生：python tools/build_single.py，請勿直接修改 -->", 1)
    left = re.findall(r'(?:src|href)="(?:css|js|img|files|vendor)/[^"]*"', html)
    if left:
        sys.exit(f"還有未打包的檔案：{left}")
    out = os.path.join(ROOT, "index.html")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    print(f"OK  {out}  {os.path.getsize(out) / 1e6:.1f} MB")


main()
