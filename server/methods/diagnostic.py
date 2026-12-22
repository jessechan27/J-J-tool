"""診斷與一致性：ROC（DeLong）、2×2 診斷檢定、Kappa、ICC、Bland-Altman。"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from sklearn.metrics import cohen_kappa_score, roc_curve
from statsmodels.stats.inter_rater import aggregate_raters, fleiss_kappa
from statsmodels.stats.proportion import proportion_confint

from ..core import pstr, AnalysisError, Result, binary_event, complete, fci, fnum, fp, group_labels, level_str, sig_text, sorted_levels
from . import plots as P
from .registry import CAT_DIAG, col, cols, flag, level, method, sel


# ------------------------------------------------------------------ DeLong
def _midrank(x):
    J = np.argsort(x)
    Z = x[J]
    N = len(x)
    T = np.zeros(N)
    i = 0
    while i < N:
        j = i
        while j < N and Z[j] == Z[i]:
            j += 1
        T[i:j] = 0.5 * (i + j - 1)
        i = j
    out = np.empty(N)
    out[J] = T + 1
    return out


def delong(scores: np.ndarray, y: np.ndarray):
    """scores: (k, n)；y: 0/1。回傳 (aucs, cov)。"""
    order = np.argsort(-y, kind="mergesort")
    y = y[order]
    S = scores[:, order]
    m = int(y.sum())
    n = len(y) - m
    k = S.shape[0]
    tx, ty, tz = np.empty((k, m)), np.empty((k, n)), np.empty((k, m + n))
    for r in range(k):
        tx[r] = _midrank(S[r, :m])
        ty[r] = _midrank(S[r, m:])
        tz[r] = _midrank(S[r])
    aucs = tz[:, :m].sum(axis=1) / m / n - (m + 1.0) / 2.0 / n
    v01 = (tz[:, :m] - tx) / n
    v10 = 1.0 - (tz[:, m:] - ty) / m
    cov = np.atleast_2d(np.cov(v01)) / m + np.atleast_2d(np.cov(v10)) / n
    return aucs, cov


def _wilson(k, n):
    if n == 0:
        return np.nan, np.nan
    return proportion_confint(k, n, method="wilson")


@method("roc", "ROC 曲線 / AUC", CAT_DIAG, [
    col("y", "真實結果（二元，金標準）", "binary"),
    level("positive", "陽性（疾病）類別", "y"),
    cols("x", "預測指標（數值，可多選比較）", "numeric"),
    sel("direction", "方向", [["auto", "自動（AUC < 0.5 時反轉）"], ["higher", "數值越高越傾向陽性"], ["lower", "數值越低越傾向陽性"]]),
    flag("combine", "加入「多指標合併模型」（邏輯斯迴歸）", False),
], "評估生物標記或風險分數的區辨能力：AUC 與 DeLong 95% CI、Youden 最佳切點及其敏感度 / 特異度 / PPV / NPV / 概似比；多個指標以 DeLong 檢定比較 AUC。")
def roc(df, p):
    res = Result("ROC 曲線分析")
    yv, xs = p["y"], [x for x in p["x"] if x != p["y"]]
    sub = complete(df, [yv] + xs, res)
    y, pos = binary_event(sub[yv], p.get("positive"), yv)
    y = y.to_numpy().astype(int)
    npos, nneg = int(y.sum()), int(len(y) - y.sum())
    if npos < 2 or nneg < 2:
        raise AnalysisError("陽性與陰性都至少需要 2 筆")
    direction = p.get("direction", "auto")
    curves = {}
    for v in xs:
        s = sub[v].astype(float).to_numpy()
        flip = direction == "lower"
        if direction == "auto":
            a0 = delong(s[None, :], y)[0][0]
            flip = a0 < 0.5
        curves[v] = (-s if flip else s, flip)
    if p.get("combine") and len(xs) >= 2:
        X = sm.add_constant(sub[xs].astype(float))
        try:
            pr = sm.Logit(y, X).fit(disp=0).predict(X).to_numpy()
            curves["合併模型 (logistic)"] = (pr, False)
        except Exception:  # noqa: BLE001
            res.warn("合併模型無法估計（可能完全分離）。")
    names = list(curves)
    S = np.vstack([curves[n][0] for n in names])
    aucs, cov = delong(S, y)
    auc_rows, cut_rows, traces = [], [], []
    for i, nm in enumerate(names):
        sc, flip = curves[nm]
        auc = aucs[i]
        se = np.sqrt(max(cov[i, i], 0))
        lo, hi = max(0, auc - 1.96 * se), min(1, auc + 1.96 * se)
        z = (auc - 0.5) / se if se > 0 else np.nan
        pv = 2 * stats.norm.sf(abs(z)) if se > 0 else np.nan
        grade = "極佳" if auc >= 0.9 else "良好" if auc >= 0.8 else "可接受" if auc >= 0.7 else "差" if auc >= 0.6 else "無區辨力"
        auc_rows.append([nm + ("（反轉：越低越陽性）" if flip else ""), fnum(auc), fnum(se), fci(lo, hi), fp(pv), grade])
        fpr, tpr, thr = roc_curve(y, sc)
        j = tpr - fpr
        bi = int(np.argmax(j))
        cut = thr[bi]
        pred = sc >= cut
        tp, fp_, fn, tn = int((pred & (y == 1)).sum()), int((pred & (y == 0)).sum()), int((~pred & (y == 1)).sum()), int((~pred & (y == 0)).sum())
        sens, spec = tp / npos, tn / nneg
        ppv = tp / (tp + fp_) if tp + fp_ else np.nan
        npv = tn / (tn + fn) if tn + fn else np.nan
        lrp = sens / (1 - spec) if spec < 1 else np.inf
        lrn = (1 - sens) / spec if spec > 0 else np.nan
        real_cut = -cut if flip else cut
        rule = ("≤ " if flip else "≥ ") + fnum(real_cut, 4) if nm != "合併模型 (logistic)" else f"預測機率 ≥ {fnum(cut, 3)}"
        cut_rows.append([nm, rule, fnum(j[bi]), f"{100 * sens:.1f}%", f"{100 * spec:.1f}%", f"{100 * ppv:.1f}%" if not np.isnan(ppv) else "—",
                         f"{100 * npv:.1f}%" if not np.isnan(npv) else "—", f"{100 * (tp + tn) / len(y):.1f}%", fnum(lrp, 2), fnum(lrn, 2)])
        if len(fpr) > 2000:
            idx = np.unique(np.linspace(0, len(fpr) - 1, 2000).astype(int))
            fpr, tpr = fpr[idx], tpr[idx]
        c = P.color(i)
        traces.append({"type": "scatter", "mode": "lines", "x": fpr.tolist(), "y": tpr.tolist(), "name": f"{nm} (AUC {auc:.3f})",
                       "line": {"color": c, "width": 3, "shape": "hv"}})
        traces.append({"type": "scatter", "mode": "markers", "x": [1 - spec], "y": [sens], "name": f"{nm} 最佳切點", "showlegend": False,
                       "marker": {"symbol": "star", "size": 16, "color": "#ffd400", "line": {"color": "#000", "width": 1.5}},
                       "hovertemplate": f"{nm}<br>切點 {rule}<br>敏感度 {sens:.3f}<br>特異度 {spec:.3f}<extra></extra>"})
    res.table(f"AUC（陽性：{yv} = {pos}；陽性 {npos} / 陰性 {nneg}）", ["指標", "AUC", "SE (DeLong)", "95% CI", "p (vs 0.5)", "區辨力"], auc_rows,
              note="AUC：0.5 = 隨機猜測、0.7 可接受、0.8 良好、0.9 極佳")
    res.table("Youden 最佳切點", ["指標", "切點規則", "Youden J", "敏感度", "特異度", "PPV", "NPV", "準確率", "LR+", "LR−"], cut_rows,
              note="Youden J = 敏感度 + 特異度 − 1，取最大值為最佳切點；PPV / NPV 依本樣本盛行率計算")
    if len(names) >= 2:
        crow = []
        for i, j in itertools.combinations(range(len(names)), 2):
            var = cov[i, i] + cov[j, j] - 2 * cov[i, j]
            z = (aucs[i] - aucs[j]) / np.sqrt(var) if var > 0 else np.nan
            crow.append([names[i], names[j], fnum(aucs[i] - aucs[j]), fnum(z), fp(2 * stats.norm.sf(abs(z)) if var > 0 else np.nan)])
        res.table("AUC 比較（DeLong 檢定，成對樣本）", ["指標 A", "指標 B", "AUC 差", "Z", "p"], crow)
    best = max(range(len(names)), key=lambda i: aucs[i])
    res.say(f"區辨力最佳：{names[best]}，AUC = {fnum(aucs[best])}（{auc_rows[best][3]}）；最佳切點 {cut_rows[best][1]}，敏感度 {cut_rows[best][3]}、特異度 {cut_rows[best][4]}。")
    traces.append({"type": "scatter", "mode": "lines", "x": [0, 1], "y": [0, 1], "line": {"dash": "dash", "color": "#888"}, "name": "隨機 (AUC 0.5)"})
    res.plot(traces, {"title": "ROC 曲線（★ = Youden 最佳切點）", "xaxis": {"title": "1 − 特異度 (False positive rate)", "range": [-0.01, 1.01], "constrain": "domain"},
                      "yaxis": {"title": "敏感度 (True positive rate)", "range": [-0.01, 1.02], "scaleanchor": "x"}, "legend": {"x": 0.98, "xanchor": "right", "y": 0.05, "yanchor": "bottom"}},
             height=560)
    for v in xs[:2]:
        bd, bl = P.box_fig({f"{yv}={lv}": sub[v][group_labels(sub[yv]) == lv].astype(float).to_numpy() for lv in [level_str(x) for x in sorted_levels(sub[yv])]}, f"{v} 依 {yv}", v)
        res.plot(bd, bl)
    return res


@method("diagnostic", "診斷檢定 2×2（敏感度 / 特異度）", CAT_DIAG, [
    col("test", "檢驗結果（二元）", "binary"),
    level("test_pos", "檢驗「陽性」類別", "test"),
    col("ref", "金標準（二元）", "binary"),
    level("ref_pos", "金標準「有病」類別", "ref"),
], "新檢驗對照金標準：敏感度、特異度、PPV、NPV、準確率、概似比 LR+ / LR−、診斷勝算比 DOR，皆附 95% CI。")
def diagnostic(df, p):
    res = Result("診斷檢定評估 Diagnostic Accuracy")
    t, r = p["test"], p["ref"]
    if t == r:
        raise AnalysisError("檢驗與金標準不能是同一欄")
    sub = complete(df, [t, r], res)
    T, tp_lab = binary_event(sub[t], p.get("test_pos"), t)
    R, rp_lab = binary_event(sub[r], p.get("ref_pos"), r)
    T, R = T.astype(bool).to_numpy(), R.astype(bool).to_numpy()
    TP, FP, FN, TN = int((T & R).sum()), int((T & ~R).sum()), int((~T & R).sum()), int((~T & ~R).sum())
    n = TP + FP + FN + TN
    res.table("2×2 表", ["", f"{r} = {rp_lab}（有病）", "無病", "合計"],
              [[f"{t} = {tp_lab}（陽性）", TP, FP, TP + FP], ["陰性", FN, TN, FN + TN], ["合計", TP + FN, FP + TN, n]])

    def prop_row(name, k, m, note=""):
        lo, hi = _wilson(k, m)
        return [name, f"{100 * k / m:.1f}%" if m else "—", f"{100 * lo:.1f}% – {100 * hi:.1f}%" if m else "—", f"{k}/{m}", note]
    rows = [prop_row("敏感度 Sensitivity", TP, TP + FN, "有病者中檢驗陽性"),
            prop_row("特異度 Specificity", TN, TN + FP, "無病者中檢驗陰性"),
            prop_row("陽性預測值 PPV", TP, TP + FP, "依本樣本盛行率"),
            prop_row("陰性預測值 NPV", TN, TN + FN, "依本樣本盛行率"),
            prop_row("準確率 Accuracy", TP + TN, n, ""),
            prop_row("盛行率 Prevalence", TP + FN, n, "")]
    a, b, c, d = TP + .5, FP + .5, FN + .5, TN + .5
    sens, spec = a / (a + c), d / (b + d)
    lrp, lrn = sens / (1 - spec), (1 - sens) / spec
    se_lrp = np.sqrt(1 / a - 1 / (a + c) + 1 / b - 1 / (b + d))
    se_lrn = np.sqrt(1 / c - 1 / (a + c) + 1 / d - 1 / (b + d))
    dor = a * d / (b * c)
    se_dor = np.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
    rows += [["LR+", fnum(lrp, 2), fci(lrp * np.exp(-1.96 * se_lrp), lrp * np.exp(1.96 * se_lrp), 2), "", "> 10 強力支持診斷"],
             ["LR−", fnum(lrn, 3), fci(lrn * np.exp(-1.96 * se_lrn), lrn * np.exp(1.96 * se_lrn), 3), "", "< 0.1 強力排除診斷"],
             ["診斷勝算比 DOR", fnum(dor, 2), fci(dor * np.exp(-1.96 * se_dor), dor * np.exp(1.96 * se_dor), 2), "", ""],
             ["Youden J", fnum(TP / max(TP + FN, 1) + TN / max(TN + FP, 1) - 1), "", "", ""]]
    res.table("診斷效能", ["指標", "估計值", "95% CI (Wilson)", "計算", "說明"], rows, note="LR 與 DOR 已加 0.5 連續性校正以避免 0 格")
    res.say(f"敏感度 {rows[0][1]}、特異度 {rows[1][1]}；LR+ = {fnum(lrp, 2)}、LR− = {fnum(lrn, 3)}。")
    return res


def _landis(k):
    return "幾乎完全一致" if k > 0.8 else "高度一致" if k > 0.6 else "中度一致" if k > 0.4 else "尚可" if k > 0.2 else "輕微" if k > 0 else "差（低於隨機）"


@method("kappa", "Kappa 一致性 (Cohen / Fleiss)", CAT_DIAG, [
    cols("raters", "評分者欄位（2 欄＝Cohen；≥ 3 欄＝Fleiss）", "categorical", min_count=2),
    sel("weights", "權重（僅 2 位評分者、順序類別）", [["none", "不加權"], ["linear", "線性加權"], ["quadratic", "二次加權"]]),
], "類別評分的評分者間一致性：Cohen's κ（兩位，可加權）或 Fleiss' κ（三位以上），附 bootstrap 95% CI 與 Landis-Koch 判讀。")
def kappa(df, p):
    res = Result("Kappa 一致性分析")
    vs = p["raters"]
    sub = complete(df, vs, res)
    L = pd.DataFrame({v: group_labels(sub[v]) for v in vs})
    cats = sorted(set(np.unique(L.values)), key=lambda x: (float(x) if x.replace(".", "", 1).lstrip("-").isdigit() else np.inf, x))
    n = len(L)
    rng = np.random.default_rng(20261210)
    if len(vs) == 2:
        w = p.get("weights", "none")
        wk = None if w == "none" else w
        a, b = L[vs[0]].to_numpy(), L[vs[1]].to_numpy()
        k = cohen_kappa_score(a, b, labels=cats, weights=wk)
        po = (a == b).mean()
        ct = pd.crosstab(L[vs[0]], L[vs[1]]).reindex(index=cats, columns=cats, fill_value=0)
        pe = float((ct.sum(1).to_numpy() / n * ct.sum(0).to_numpy() / n).sum())
        boots = []
        for _ in range(1000):
            i = rng.integers(0, n, n)
            try:
                boots.append(cohen_kappa_score(a[i], b[i], labels=cats, weights=wk))
            except Exception:  # noqa: BLE001
                pass
        boots = np.array([x for x in boots if not np.isnan(x)])
        lo, hi = (np.percentile(boots, [2.5, 97.5]) if len(boots) else (np.nan, np.nan))
        pv = np.nan
        if wk is None and pe < 1:
            r_ = ct.sum(1).to_numpy() / n
            c_ = ct.sum(0).to_numpy() / n
            se0 = np.sqrt((pe + pe ** 2 - (r_ * c_ * (r_ + c_)).sum()) / (n * (1 - pe) ** 2))
            pv = 2 * stats.norm.sf(abs(k / se0)) if se0 > 0 else np.nan
        res.table(f"一致性表：{vs[0]} × {vs[1]}", [f"{vs[0]} \\ {vs[1]}"] + cats, [[c] + [int(x) for x in ct.loc[c]] for c in cats])
        res.table("Cohen's κ", ["κ", "95% CI (bootstrap)", "p", "觀察一致率 Po", "期望一致率 Pe", "N", "判讀 (Landis & Koch)"],
                  [[fnum(k), fci(lo, hi), fp(pv) if not np.isnan(pv) else "—", f"{100 * po:.1f}%", f"{100 * pe:.1f}%", n, _landis(k)]],
                  note=f"權重：{ {'none': '不加權', 'linear': '線性', 'quadratic': '二次'}[w] }")
        res.say(f"Cohen's κ = {fnum(k)}（95% CI {fci(lo, hi)}），{_landis(k)}。")
    else:
        codes = L.apply(lambda s: s.map({c: i for i, c in enumerate(cats)})).to_numpy()
        table, _ = aggregate_raters(codes, n_cat=len(cats))
        k = fleiss_kappa(table, method="fleiss")
        boots = []
        for _ in range(500):
            i = rng.integers(0, n, n)
            boots.append(fleiss_kappa(table[i], method="fleiss"))
        boots = np.array([x for x in boots if not np.isnan(x)])
        lo, hi = np.percentile(boots, [2.5, 97.5]) if len(boots) else (np.nan, np.nan)
        res.table("Fleiss' κ", ["κ", "95% CI (bootstrap)", "評分者數", "受評對象 N", "類別數", "判讀 (Landis & Koch)"],
                  [[fnum(k), fci(lo, hi), len(vs), n, len(cats), _landis(k)]])
        res.say(f"Fleiss' κ = {fnum(k)}（95% CI {fci(lo, hi)}），{_landis(k)}。")
    return res


@method("icc", "組內相關係數 ICC", CAT_DIAG, [
    cols("raters", "測量 / 評分者欄位（≥ 2 欄）", "numeric", min_count=2),
], "連續測量的信度（評分者間、再測信度）：輸出 Shrout & Fleiss 六種 ICC 形式及 95% CI，並依 Koo & Li (2016) 判讀。")
def icc(df, p):
    res = Result("組內相關係數 ICC")
    vs = p["raters"]
    sub = complete(df, vs, res)
    Y = sub[vs].astype(float).to_numpy()
    n, k = Y.shape
    if n < 3:
        raise AnalysisError("受試者數不足")
    gm = Y.mean()
    ssr = k * ((Y.mean(1) - gm) ** 2).sum()
    ssc = n * ((Y.mean(0) - gm) ** 2).sum()
    sst = ((Y - gm) ** 2).sum()
    sse = sst - ssr - ssc
    msr, msc = ssr / (n - 1), ssc / (k - 1)
    mse = sse / ((n - 1) * (k - 1))
    msw = (ssc + sse) / (n * (k - 1))
    a = 0.05
    F1 = msr / msw
    df1, df2a, df2b = n - 1, n * (k - 1), (n - 1) * (k - 1)
    f1l, f1u = F1 / stats.f.ppf(1 - a / 2, df1, df2a), F1 * stats.f.ppf(1 - a / 2, df2a, df1)
    F3 = msr / mse
    f3l, f3u = F3 / stats.f.ppf(1 - a / 2, df1, df2b), F3 * stats.f.ppf(1 - a / 2, df2b, df1)
    icc1 = (msr - msw) / (msr + (k - 1) * msw)
    icc2 = (msr - mse) / (msr + (k - 1) * mse + k * (msc - mse) / n)
    icc3 = (msr - mse) / (msr + (k - 1) * mse)
    icc1k, icc2k, icc3k = (msr - msw) / msr, (msr - mse) / (msr + (msc - mse) / n), (msr - mse) / msr
    fj = msc / mse
    vn = (k - 1) * (n - 1) * (k * icc2 * fj + n * (1 + (k - 1) * icc2) - k * icc2) ** 2
    vd = (n - 1) * k ** 2 * icc2 ** 2 * fj ** 2 + (n * (1 + (k - 1) * icc2) - k * icc2) ** 2
    v = vn / vd
    F2U, F2L = stats.f.ppf(1 - a / 2, n - 1, v), stats.f.ppf(1 - a / 2, v, n - 1)
    l2 = n * (msr - F2U * mse) / (F2U * (k * msc + (k * n - k - n) * mse) + n * msr)
    u2 = n * (F2L * msr - mse) / (k * msc + (k * n - k - n) * mse + n * F2L * msr)

    def judge(x):
        return "極佳" if x > 0.9 else "良好" if x > 0.75 else "中等" if x >= 0.5 else "差"
    rows = [
        ["ICC(1,1)", "單向隨機，單一測量", fnum(icc1), fci((f1l - 1) / (f1l + k - 1), (f1u - 1) / (f1u + k - 1)), fnum(F1), fp(stats.f.sf(F1, df1, df2a)), judge(icc1)],
        ["ICC(2,1)", "雙向隨機，絕對一致，單一測量", fnum(icc2), fci(l2, u2), fnum(F3), fp(stats.f.sf(F3, df1, df2b)), judge(icc2)],
        ["ICC(3,1)", "雙向混合，一致性，單一測量", fnum(icc3), fci((f3l - 1) / (f3l + k - 1), (f3u - 1) / (f3u + k - 1)), fnum(F3), fp(stats.f.sf(F3, df1, df2b)), judge(icc3)],
        ["ICC(1,k)", "單向隨機，平均測量", fnum(icc1k), fci(1 - 1 / f1l, 1 - 1 / f1u), fnum(F1), fp(stats.f.sf(F1, df1, df2a)), judge(icc1k)],
        ["ICC(2,k)", "雙向隨機，絕對一致，平均測量", fnum(icc2k), fci(l2 * k / (1 + l2 * (k - 1)), u2 * k / (1 + u2 * (k - 1))), fnum(F3), fp(stats.f.sf(F3, df1, df2b)), judge(icc2k)],
        ["ICC(3,k)", "雙向混合，一致性，平均測量", fnum(icc3k), fci(1 - 1 / f3l, 1 - 1 / f3u), fnum(F3), fp(stats.f.sf(F3, df1, df2b)), judge(icc3k)],
    ]
    res.table(f"ICC（N = {n}，評分者 / 測量 k = {k}）", ["形式", "模型", "ICC", "95% CI", "F", "p", "判讀"], rows,
              note="Koo & Li (2016)：< 0.5 差、0.5–0.75 中等、0.75–0.9 良好、> 0.9 極佳。評分者間信度最常報告 ICC(2,1)；固定評分者用 ICC(3,1)")
    res.say(f"ICC(2,1) = {fnum(icc2)}（95% CI {fci(l2, u2)}），信度{judge(icc2)}。")
    if k == 2:
        data, lay = P.scatter_fit(Y[:, 0], Y[:, 1], vs[0], vs[1], f"{vs[0]} vs {vs[1]}")
        mn, mx = float(Y.min()), float(Y.max())
        data.append({"type": "scatter", "mode": "lines", "x": [mn, mx], "y": [mn, mx], "name": "完全一致線", "line": {"dash": "dot", "color": "#000"}})
        res.plot(data, lay)
    return res


@method("bland_altman", "Bland-Altman 一致性分析", CAT_DIAG, [
    col("var1", "方法 A", "numeric"),
    col("var2", "方法 B", "numeric"),
], "兩種測量方法的一致性：平均偏差 (bias)、95% 一致性界限 (LoA) 與其 CI、比例偏差檢定，並繪製 Bland-Altman 圖。")
def bland_altman(df, p):
    res = Result("Bland-Altman 一致性分析")
    a, b = p["var1"], p["var2"]
    sub = complete(df, [a, b], res)
    x, y = sub[a].astype(float).to_numpy(), sub[b].astype(float).to_numpy()
    n = len(x)
    if n < 3:
        raise AnalysisError("樣本不足")
    m, d = (x + y) / 2, x - y
    bias, sd = d.mean(), d.std(ddof=1)
    lo, hi = bias - 1.96 * sd, bias + 1.96 * sd
    tq = stats.t.ppf(0.975, n - 1)
    se_b, se_l = sd / np.sqrt(n), sd * np.sqrt(3 / n)
    lr = stats.linregress(m, d)
    within = ((d >= lo) & (d <= hi)).mean() * 100
    res.table("一致性統計", ["指標", "估計值", "95% CI"], [
        [f"平均偏差 Bias ({a} − {b})", fnum(bias), fci(bias - tq * se_b, bias + tq * se_b)],
        ["差值 SD", fnum(sd), ""],
        ["一致性下界 LoA (−1.96 SD)", fnum(lo), fci(lo - tq * se_l, lo + tq * se_l)],
        ["一致性上界 LoA (+1.96 SD)", fnum(hi), fci(hi - tq * se_l, hi + tq * se_l)],
        ["落在 LoA 內的比例", f"{within:.1f}%", "理想約 95%"],
        ["比例偏差（差值對平均值迴歸斜率）", fnum(lr.slope), f"{pstr(lr.pvalue)}"],
    ])
    res.say(f"平均偏差 {fnum(bias)}（{'無' if (bias - tq * se_b) <= 0 <= (bias + tq * se_b) else '有'}系統性偏差），95% 一致性界限 {fnum(lo)} 至 {fnum(hi)}。")
    if lr.pvalue < 0.05:
        res.warn("存在比例偏差：差值隨測量值大小而改變，固定的 LoA 可能不適用。")
    xmin, xmax = float(m.min()), float(m.max())

    def hline(yv, dash, color, label):
        return [{"type": "scatter", "mode": "lines", "x": [xmin, xmax], "y": [yv, yv], "name": label, "line": {"dash": dash, "color": color, "width": 2.5}}]
    data = [{"type": "scatter", "mode": "markers", "x": m.tolist(), "y": d.tolist(), "name": "受試者",
             "marker": {"size": 7, "color": "rgba(122,0,168,.6)", "line": {"color": "#000", "width": 0.5}}}]
    data += hline(bias, "solid", "#ff2d95", f"Bias {bias:.3g}") + hline(hi, "dash", "#2b59c3", f"+1.96 SD {hi:.3g}") + hline(lo, "dash", "#2b59c3", f"−1.96 SD {lo:.3g}")
    res.plot(data, {"title": "Bland-Altman 圖", "xaxis": {"title": f"平均值 ({a} + {b}) / 2"}, "yaxis": {"title": f"差值 ({a} − {b})"}}, full=True, height=480)
    return res
