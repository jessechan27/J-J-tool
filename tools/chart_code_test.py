"""執行每張圖產生的 Python 程式碼，確認貼到 Jupyter 能真的重現。"""
import os, sys, re, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from server import data as D
from server.cleaning import clean_dataset
from server.charts import CHARTS, render

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
ds = D.read_upload("demo_clinical.csv", open("sample_data/demo_clinical.csv", "rb").read())
clean, _ = clean_dataset(ds.raw, ds.meta, {"mode": "auto"})
csv = os.path.join(out, "clean.csv").replace("\\", "/")
clean.to_csv(csv, index=False)
variants = {cid: [dict(spec.get("example") or {})] for cid, spec in CHARTS.items()}
variants["heatmap"] += [{"mode": "pivot", "index": "stage", "columns": "group", "values": "crp", "cmap": "jojo"},
                        {"mode": "crosstab", "index": "stage", "columns": "smoking", "normalize": "index"}]
variants["boxplot"] += [{"x": "stage", "y": "crp", "palette": "jojo", "orient": "h", "overlay": "swarm", "legend": "outside", "title": "標題測試"}]
variants["clustermap"] += [{"vars": ["age", "bmi", "sbp", "crp"], "data_mode": "corr", "cmap": "jojo"}]
STYLE = {"font": "times_kai", "tick_size": 14, "label_size": 16, "title": "標題 Title", "title_size": 18, "legend_size": 11,
         "label_bold": True, "xrot": "45", "axis_lw": 1.5, "tick_dir": "out", "palette": "nejm", "cmap": "lancet_div",
         "point_size": 8, "point_alpha": 0.5, "point_edge": "black", "point_marker": "D", "annot_size": 9}
for cid, spec in CHARTS.items():
    names = {q["name"] for q in spec["params"]}
    variants[cid].append({**(spec.get("example") or {}), **{k: v for k, v in STYLE.items() if k in names}})
variants["palplot"] += [{"mode": "all"}, {"mode": "one", "palette": "lancet"}]
fails = 0
for cid, vs in variants.items():
    spec = CHARTS[cid]
    for i, ex in enumerate(vs):
        p = {q["name"]: q.get("default") for q in spec["params"]}
        p.update(ex)
        try:
            _, ctx, code = render(clean if spec["needs_data"] else None, cid, p, "png", 50)
            code = code.replace("pd.read_csv('你的資料.csv')", f"pd.read_csv({csv!r})").replace("'figure.png'", repr(f"{out}/{cid}_{i}.png"))
            plt.close("all")
            exec(compile(code, f"<{cid}>", "exec"), {})
            plt.close("all")
            print(f"OK   {cid} #{i}")
        except Exception as e:
            fails += 1
            print(f"FAIL {cid} #{i}: {type(e).__name__}: {e}")
            print(code)
print("FAILS:", fails)
