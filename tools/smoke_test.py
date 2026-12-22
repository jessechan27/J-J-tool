"""煙霧測試：對指定的測試伺服器跑過所有 API 與分析方法。
用法：另開一個測試伺服器（例如 port 8765），再執行 python tools/smoke_test.py http://127.0.0.1:8765
"""
import json
import sys
import time
import urllib.request

if len(sys.argv) < 2:
    sys.exit("請指定測試網站，例如：python tools/smoke_test.py http://127.0.0.1:8765\n（會載入範例資料並蓋掉該網站目前的資料，不要對使用中的 8000 執行）")
BASE = sys.argv[1]


def call(path, data=None):
    req = urllib.request.Request(BASE + path, method="POST" if data is not None else "GET",
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


st, info = call("/api/sample", {})
assert st == 200, info
ds = info["id"]
print(f"sample: {info['raw']['n_rows']} rows x {info['raw']['n_cols']} cols, missing {info['raw']['n_missing']}")
print("read notes:", *info["read_notes"], sep="\n  ")
print("suggested protected:", info["suggested_protected"])

st, prof = call(f"/api/datasets/{ds}/profile?version=raw")
assert st == 200, prof
print("profile overview:", prof["overview"])
print("stand:", [(s["label"], s["grade"]) for s in prof["stand"]])
print("MCAR:", prof["mcar"])

st, cl = call(f"/api/datasets/{ds}/clean", {"mode": "auto", "protected": info["suggested_protected"]})
assert st == 200, cl
rep = cl["report"]
print("clean before/after:", rep["before"], rep["after"])
for s in rep["steps"]:
    print("  step:", s["action"], "|", s["detail"][:80], "|", s["count"])
for w in rep["warnings"]:
    print("  warn:", w)

st, prof2 = call(f"/api/datasets/{ds}/profile?version=clean")
assert st == 200, prof2
print("clean profile completeness:", prof2["overview"]["completeness_pct"])

T = "time_months"
E = "death"
CASES = {
    "descriptive": {"vars": ["age", "bmi", "sex", "stage"], "group": "group"},
    "table1": {"group": "group", "vars": ["age", "sex", "bmi", "crp", "stage", "smoking", "diabetes"]},
    "normality": {"vars": ["age", "crp"], "group": ""},
    "ttest_one": {"var": "bmi", "mu": 25},
    "ttest_ind": {"var": "sbp", "group": "group"},
    "ttest_paired": {"var1": "score_week0", "var2": "score_week12"},
    "anova_oneway": {"var": "biomarker", "group": "stage", "posthoc": "tukey"},
    "anova_twoway": {"var": "sbp", "factor_a": "group", "factor_b": "sex", "interaction": "yes", "ss_type": "3"},
    "ancova": {"var": "score_week12", "group": "group", "covariates": ["score_week0", "age"]},
    "rm_anova": {"vars": ["score_week0", "score_week4", "score_week8", "score_week12"]},
    "mannwhitney": {"var": "crp", "group": "group"},
    "wilcoxon": {"var1": "score_week0", "var2": "score_week4"},
    "sign_test": {"var1": "score_week0", "var2": "score_week4"},
    "kruskal": {"var": "crp", "group": "stage"},
    "friedman": {"vars": ["score_week0", "score_week4", "score_week8"]},
    "chisq": {"row": "group", "col": "response"},
    "mcnemar": {"var1": "diabetes", "var2": "response"},
    "cochran_q": {"vars": ["diabetes", "response", "death"]},
    "binomial": {"var": "response", "positive": "1", "p0": 0.5},
    "correlation": {"vars": ["age", "sbp", "bmi", "crp"], "method": "spearman"},
    "linreg": {"y": "sbp", "x": ["age", "diabetes", "sex", "bmi"]},
    "logreg": {"y": "response", "x": ["group", "age", "stage", "sex"], "univariate": True},
    "poisson": {"y": "hospital_visits", "x": ["stage", "diabetes"], "family": "poisson"},
    "mixed": {"y": "score_week0", "x": ["age"], "cluster": "stage"},
    "km": {"time": T, "event": E, "group": "stage", "timepoints": "12, 36", "unit": "月", "show_ci": True},
    "cox": {"time": T, "event": E, "x": ["group", "age", "stage", "diabetes"], "univariate": True, "ph_test": True},
    "roc": {"y": "death", "x": ["biomarker", "crp", "age"], "combine": True},
    "diagnostic": {"test": "diabetes", "ref": "response"},
    "kappa": {"raters": ["grade_r1", "grade_r2"], "weights": "quadratic"},
    "icc": {"raters": ["tumor_size_r1", "tumor_size_r2"]},
    "bland_altman": {"var1": "tumor_size_r1", "var2": "tumor_size_r2"},
    "power": {"test": "ttest2", "solve": "n", "alpha": 0.05, "power_val": 0.8, "d": 0.5},
}
extra = [("km", {"time": T, "event": E}), ("power", {"test": "logrank", "solve": "power", "n": 120, "hr": 0.7, "event_rate": 0.5}),
         ("correlation", {"vars": ["age", "sbp"], "method": "pearson", "covariates": ["bmi"]}),
         ("chisq", {"row": "stage", "col": "smoking"}), ("kappa", {"raters": ["grade_r1", "grade_r2", "stage"]}),
         ("anova_oneway", {"var": "biomarker", "group": "stage", "posthoc": "games_howell"}),
         ("poisson", {"y": "hospital_visits", "x": ["stage"], "family": "negbin"}),
         ("power", {"test": "prop2", "solve": "n", "p1": 0.3, "p2": 0.5}), ("power", {"test": "anova", "solve": "n", "f": 0.25, "k": 3})]

fails = 0
for version in ["clean", "raw"]:
    for mid, params in list(CASES.items()) + extra:
        t0 = time.time()
        st, r = call("/api/analyze", {"method": mid, "params": params, "version": version, "dataset_id": ds})
        dt = time.time() - t0
        if st != 200:
            fails += 1
            print(f"[FAIL {st}] {version:5} {mid}: {r.get('detail')}")
        else:
            print(f"[ok] {version:5} {mid:13} {dt:5.2f}s tables={len(r['tables'])} plots={len(r['plots'])} warn={len(r['warnings'])} | {(r['summary'] or [''])[0][:70]}")
# 錯誤處理
st, r = call("/api/analyze", {"method": "ttest_ind", "params": {"var": "sbp", "group": "stage"}, "version": "clean", "dataset_id": ds})
print("expected 400:", st, r.get("detail"))
print("FAILS:", fails)
