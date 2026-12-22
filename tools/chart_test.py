"""直接呼叫 server.charts，以範例資料畫出每一種圖（含範例參數），輸出到指定資料夾。"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import data as D
from server.cleaning import clean_dataset
from server.charts import CHARTS, render

out = sys.argv[1] if len(sys.argv) > 1 else "chart_out"
os.makedirs(out, exist_ok=True)
with open(os.path.join(os.path.dirname(__file__), "..", "sample_data", "demo_clinical.csv"), "rb") as f:
    ds = D.read_upload("demo_clinical.csv", f.read())
clean, _ = clean_dataset(ds.raw, ds.meta, {"mode": "auto"})
fails = 0
only = sys.argv[2:] or list(CHARTS)
for cid in only:
    spec = CHARTS[cid]
    p = {q["name"]: q.get("default") for q in spec["params"]}
    p.update(spec.get("example") or {})
    for ver, df in (("clean", clean), ("raw", ds.raw)):
        t = time.time()
        try:
            img, ctx, code = render(df if spec["needs_data"] else None, cid, p, "png", 80)
            if ver == "clean":
                open(os.path.join(out, f"{cid}.png"), "wb").write(img)
            print(f"OK   {cid:12s} {ver:5s} {time.time()-t:5.1f}s {len(img)//1024:4d}KB warn={ctx.warnings}")
        except Exception as e:
            fails += 1
            print(f"FAIL {cid:12s} {ver:5s} {type(e).__name__}: {e}")
        if not spec["needs_data"]:
            break
print("FAILS:", fails, "of", len(only), "charts")
