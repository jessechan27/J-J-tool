"""變數切分功能測試：統計正確性 + 新變數能否用於後續分析 / 圖表 / 清理。

用法：python tools/cutpoint_test.py
"""
from __future__ import annotations

import os
import sys
import traceback

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lifelines.statistics import logrank_test  # noqa: E402

from server import data as D  # noqa: E402
from server import main as M  # noqa: E402
from server.methods import METHODS  # noqa: E402
from server.methods.cutpoint import logrank_scores, max_selected, p_lausen  # noqa: E402

FAILS = []


def check(name, cond, info=""):
    print(("  OK  " if cond else "  FAIL") + f"  {name}" + (f"  ({info})" if info else ""))
    if not cond:
        FAILS.append(name)


def run(mid, df, **p):
    spec = METHODS[mid]
    params = {prm["name"]: p.get(prm["name"], prm.get("default")) for prm in spec["params"]}
    for prm in spec["params"]:
        if prm["type"] == "columns" and not isinstance(params[prm["name"]], list):
            params[prm["name"]] = [] if params[prm["name"]] in (None, "") else [params[prm["name"]]]
    return spec["fn"](df, params)


print("[1] 最大選擇 log-rank（R maxstat 的 LogRank 方法）：逐一暴力計算驗證")
rng = np.random.default_rng(1)
n = 300
x = rng.normal(0, 1, n).round(2)          # 含同分值
T = rng.exponential(np.exp(-0.6 * (x > 0.3)), n).round(2)  # 含同時點
C = rng.exponential(2, n).round(2)
E = (T <= C).astype(float)
T = np.minimum(T, C)
ms = max_selected(x, logrank_scores(T, E), 0.1, 0, rng)


def o_minus_e(lo):
    oe = 0.0
    for t in np.unique(T[E == 1]):
        r = T >= t
        d = ((T == t) & (E == 1))
        oe += d[lo].sum() - d.sum() * r[lo].sum() / r.sum()
    return oe


a_bf = logrank_scores(T, E)
for j in [0, len(ms["cuts"]) // 3, ms["best"], len(ms["cuts"]) - 1]:
    c = ms["cuts"][j]
    lo = x <= c
    n1 = lo.sum()
    num = o_minus_e(lo)
    var = n1 * (n - n1) / (n * (n - 1)) * ((a_bf - a_bf.mean()) ** 2).sum()
    z_bf = num / np.sqrt(var)
    lr = logrank_test(T[lo], T[~lo], E[lo], E[~lo]).test_statistic
    check(f"切點 {c:.2f}：分子＝O−E、Z 與暴力計算相同", abs(ms["z"][j] - z_bf) < 1e-8 and abs(a_bf[lo].sum() - num) < 1e-8,
          f"Z={ms['z'][j]:.4f} 暴力={z_bf:.4f}；（參考：Z²={ms['z'][j]**2:.2f}，傳統 log-rank χ²={lr:.2f}）")
check("小效應時 Z² ≈ 傳統 log-rank χ²（差 < 10%）", abs(ms["z"][0] ** 2 - logrank_test(T[x <= ms["cuts"][0]], T[x > ms["cuts"][0]],
      E[x <= ms["cuts"][0]], E[x > ms["cuts"][0]]).test_statistic) < 0.1 * max(0.5, ms["z"][0] ** 2))
lo_all = [(x <= c) for c in ms["cuts"]]
check("候選切點都符合每組 ≥ 10%", all(0.1 * n <= l.sum() <= 0.9 * n for l in lo_all), f"{len(ms['cuts'])} 個")
check("真實切點附近被找到", abs(ms["cut"] - 0.3) < 0.35, f"找到 {ms['cut']:.3f}，真值 0.3")

print("[2] 虛無假設下（x 與存活無關）：未校正 p 偏小、校正後 p 正常")
naive, lausen, perm = [], [], []
for s in range(60):
    r = np.random.default_rng(100 + s)
    x0 = r.normal(0, 1, 150)
    T0 = r.exponential(1, 150)
    C0 = r.exponential(1.5, 150)
    E0 = (T0 <= C0).astype(float)
    T0 = np.minimum(T0, C0)
    m0 = max_selected(x0, logrank_scores(T0, E0), 0.1, 300, r)
    from scipy import stats
    naive.append(2 * stats.norm.sf(m0["M"]))
    lausen.append(p_lausen(m0["M"], 0.1))
    perm.append((1 + (m0["perm"] >= m0["M"]).sum()) / 301)
naive, lausen, perm = map(np.array, (naive, lausen, perm))
print(f"      未校正 p<0.05 比例 {np.mean(naive < 0.05):.2f}；Lausen {np.mean(lausen < 0.05):.2f}；排列 {np.mean(perm < 0.05):.2f}")
check("未校正 p 明顯膨脹（型一誤差 > 15%）", np.mean(naive < 0.05) > 0.15)
check("排列檢定型一誤差 ≤ 12%", np.mean(perm < 0.05) <= 0.12)
check("Lausen 近似型一誤差 ≤ 12%", np.mean(lausen < 0.05) <= 0.12)

print("[3] 範例資料：各種切分方式")
ds = D.read_upload("demo_clinical.csv", open(M.SAMPLE, "rb").read())
D.register(ds)
cases = [
    ("median", {}), ("mean", {}), ("tertile", {}), ("quartile", {}), ("custom", {"cuts": "1.5, 3"}),
    ("median+km", {"method": "median", "time": "time_months", "event": "death", "event_level": "1"}),
    ("opt_surv", {"time": "time_months", "event": "death", "event_level": "1", "n_perm": "1000"}),
    ("opt_surv_noperm", {"method": "opt_surv", "time": "time_months", "event": "death", "event_level": "1", "n_perm": "0"}),
    ("opt_binary", {"outcome": "response", "outcome_level": "1", "n_perm": "1000"}),
    ("labels_en", {"method": "median", "labels": "en"}), ("labels_range", {"method": "quartile", "labels": "range"}),
]
for name, extra in cases:
    p = {"x": "biomarker", "method": name.split("+")[0] if "method" not in extra else extra["method"], **extra}
    for ver in ("raw",):
        try:
            res = run("cutpoint", ds.frame(ver), **p)
            d = res.to_dict()
            check(f"{name}", bool(res.derive) and len(d["tables"]) > 0, f"切點 {res.derive['cuts']}，標籤 {res.derive['labels']}")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            check(name, False, str(e))

print("[4] 透過 /api/analyze 新增變數到資料集")
for body in [
    {"x": "biomarker", "method": "opt_surv", "time": "time_months", "event": "death", "event_level": "1", "n_perm": "1000"},
    {"x": "crp", "method": "median", "time": "time_months", "event": "death", "event_level": "1"},
    {"x": "age", "method": "tertile", "labels": "en"},
    {"x": "bmi", "method": "custom", "cuts": "24, 27", "name": "bmi_who"},
    {"x": "age", "method": "median", "name": "age"},          # 名稱和原有欄位衝突 → 自動改名
]:
    out = M.analyze(M.AnalyzeBody(method="cutpoint", params=body, version="raw", dataset_id=ds.id))
    import json
    o = json.loads(out.body)
    check(f"新增 {o.get('derived', {}).get('name')}", "dataset_info" in o and o["derived"]["name"] in ds.raw.columns,
          "；".join(o["warnings"][:1]))
names = list(ds.derived)
print("      衍生變數：", names)
check("名稱衝突改名為 age_2", "age_2" in names)
info = ds.info()
meta = {c["name"]: c for c in info["raw"]["columns"]}
check("biomarker_opt 欄位型別＝binary，順序 低→高", meta["biomarker_opt"]["kind"] == "binary" and meta["biomarker_opt"]["levels"][0].startswith("低"),
      str(meta["biomarker_opt"]["levels"]))
check("age_t3 英文標籤 T1→T3 順序", meta["age_t3"]["levels"][0].startswith("T1") and meta["age_t3"]["levels"][-1].startswith("T3"), str(meta["age_t3"]["levels"]))
check("derived 清單出現在 info", len(info["derived"]) == len(names))

print("[5] 新變數用於後續分析")
raw = ds.raw
analyses = [
    ("km", dict(time="time_months", event="death", event_level="1", group="biomarker_opt")),
    ("km", dict(time="time_months", event="death", event_level="1", group="age_t3")),
    ("cox", dict(time="time_months", event="death", event_level="1", x=["biomarker_opt", "age", "crp_med"])),
    ("chisq", dict(row="biomarker_opt", col="group")),
    ("ttest_ind", dict(var="sbp", group="crp_med")),
    ("mannwhitney", dict(var="sbp", group="crp_med")),
    ("anova_oneway", dict(var="sbp", group="bmi_who")),
    ("kruskal", dict(var="sbp", group="age_t3")),
    ("table1", dict(group="biomarker_opt", vars=["age", "sex", "bmi", "bmi_who"])),
    ("descriptive", dict(vars=["age_t3", "bmi"])),
    ("logreg", dict(y="response", positive="1", x=["biomarker_opt", "age"])),
    ("linreg", dict(y="sbp", x=["age_t3", "bmi"])),
]
for mid, p in analyses:
    if mid not in METHODS:
        print("      （略過，無此方法）", mid)
        continue
    try:
        res = run(mid, raw, **p)
        d = res.to_dict()
        check(f"{mid}({', '.join(str(v) for v in p.values() if isinstance(v, str) and v in ds.derived)})", len(d["tables"]) > 0)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(mid, False, str(e))
r = run("km", raw, time="time_months", event="death", event_level="1", group="biomarker_opt").to_dict()
summ = r["tables"][0]["rows"]
check("KM 組別順序 低 → 高", summ[0][0].startswith("低"), str([row[0] for row in summ]))
cox = run("cox", raw, time="time_months", event="death", event_level="1", x=["biomarker_opt"]).to_dict()
txt = json.dumps(cox["tables"], ensure_ascii=False)
check("Cox 參考組＝低組（HR 列為 高 vs 低）", "高 (>" in txt, "")

for mid, p, want in [("km", dict(time="time_months", event="death", event_level="1", group="biomarker_opt"), True),
                     ("cox", dict(time="time_months", event="death", event_level="1", x=["biomarker_opt", "age"]), True),
                     ("km", dict(time="time_months", event="death", event_level="1", group="crp_med"), False)]:
    o = json.loads(M.analyze(M.AnalyzeBody(method=mid, params=p, version="raw", dataset_id=ds.id)).body)
    has = any("校正後 p" in w for w in o["warnings"])
    check(f"{mid}({p.get('group') or p.get('x')[0]}) {'有' if want else '沒有'}最佳切點校正提醒", has == want,
          next((w for w in o["warnings"] if "校正後 p" in w), "")[:90])

print("[6] 品質檢查 / 哨兵警告 / 資料檢視 / 下載 / 圖表")
try:
    from server.quality import profile
    profile(raw, ds.meta)
    check("quality.profile 含類別型衍生欄", True)
except Exception as e:  # noqa: BLE001
    traceback.print_exc()
    check("quality.profile", False, str(e))
check("sentinel_warnings 不報錯", isinstance(M.sentinel_warnings(raw, {"g": "biomarker_opt", "y": "crp"}), list))
check("rows_page", len(D.rows_page(raw, 0, 5)["rows"]) == 5)
check("CSV 下載", b"biomarker_opt" in D.to_csv_bytes(raw)[:2000])
from server.charts import render_preview  # noqa: E402
for cid, p in [("boxplot", {"x": "biomarker_opt", "y": "sbp"}), ("countplot", {"x": "age_t3", "hue": "biomarker_opt"}),
               ("violinplot", {"x": "bmi_who", "y": "crp"}), ("barplot", {"x": "age_t3", "y": "sbp", "hue": "crp_med"}),
               ("scatterplot", {"x": "age", "y": "sbp", "hue": "biomarker_opt"}), ("histplot", {"x": "biomarker", "hue": "biomarker_opt"}),
               ("catplot", {"x": "age_t3", "y": "sbp", "col": "biomarker_opt"}), ("heatmap", {"mode": "crosstab", "index": "age_t3", "columns": "bmi_who"})]:
    try:
        from server.charts import CHARTS
        spec = CHARTS[cid]
        pp = {prm["name"]: p.get(prm["name"], prm.get("default")) for prm in spec["params"]}
        out = render_preview(raw, cid, pp)
        check(f"圖表 {cid}", bool(out.get("image")), "；".join(out.get("warnings", [])[:1]))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        check(f"圖表 {cid}", False, str(e))

print("[7] 清理後重新切分（切點不變）")
out = json.loads(M.dataset_clean(ds.id, M.CleanOptions()).body)
cl = ds.clean
check("清理後資料含衍生變數", all(n in cl.columns for n in ds.derived), str([n for n in ds.derived if n not in cl.columns]))
check("清理後衍生變數沒有缺失（來源已插補）", int(cl["biomarker_opt"].isna().sum()) == 0, f"缺失 {int(cl['biomarker_opt'].isna().sum())}")
cut = ds.derived["biomarker_opt"]["cuts"][0]
bad = ((cl["biomarker"] <= cut) != (cl["biomarker_opt"] == ds.derived["biomarker_opt"]["labels"][0])).sum()
check("清理後分組與切點一致", bad == 0, f"不一致 {bad}")
check("清理步驟有記錄", any("衍生" in s["action"] for s in out["report"]["steps"]))
check("清理沒有把衍生變數當成要插補的欄", not any("biomarker_opt" in json.dumps(s, ensure_ascii=False) and "插補" in s["action"] for s in out["report"]["steps"]))
r = run("km", cl, time="time_months", event="death", event_level="1", group="biomarker_opt")
check("清理後資料 KM", len(r.tables) > 0)
o = json.loads(M.analyze(M.AnalyzeBody(method="cutpoint", params={"x": "cholesterol", "method": "median"}, version="clean", dataset_id=ds.id)).body)
check("在清理後資料上切分 → 也加到原始資料", "cholesterol_med" in ds.raw.columns and "cholesterol_med" in ds.clean.columns)

print("[8] 刪除衍生變數")
json.loads(M.delete_derived(ds.id, "bmi_who").body)
check("bmi_who 已從兩份資料移除", "bmi_who" not in ds.raw.columns and "bmi_who" not in ds.clean.columns and "bmi_who" not in ds.derived)
try:
    M.delete_derived(ds.id, "age")
    check("拒絕刪除原有欄位", False)
except Exception:  # noqa: BLE001
    check("拒絕刪除原有欄位", True)

print("[9] 錯誤處理")
for p, why in [({"x": "biomarker", "method": "opt_surv"}, "缺時間事件"), ({"x": "biomarker", "method": "custom", "cuts": ""}, "缺自訂切點"),
               ({"x": "biomarker", "method": "custom", "cuts": "999"}, "切點超出範圍"), ({"x": "biomarker", "method": "opt_binary"}, "缺二元結果"),
               ({"x": "sex", "method": "median"}, "非數值變數")]:
    try:
        run("cutpoint", ds.raw, **p)
        check(f"錯誤：{why}", False, "沒有報錯")
    except Exception as e:  # noqa: BLE001
        check(f"錯誤：{why}", type(e).__name__ == "AnalysisError", str(e)[:60])

print()
print("FAILS:", len(FAILS), FAILS)
