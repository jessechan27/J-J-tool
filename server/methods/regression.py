"""相關與迴歸：Pearson / Spearman / Kendall、偏相關、線性、邏輯斯、Poisson / 負二項、線性混合模型。"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from sklearn.metrics import roc_auc_score, roc_curve
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson

from ..core import pstr, AnalysisError, Result, binary_event, complete, fci, fnum, fp, group_labels, level_str, sig_text, sorted_levels, stars
from . import plots as P
from .registry import CAT_CORR, col, cols, flag, level, method, sel


def design(sub: pd.DataFrame, predictors: list[str], res: Result | None = None) -> tuple[pd.DataFrame, dict]:
    X = pd.DataFrame(index=sub.index)
    terms: dict[str, list[str]] = {}
    for v in predictors:
        s = sub[v]
        if pd.api.types.is_numeric_dtype(s):
            if s.nunique() < 2:
                if res:
                    res.warn(f"「{v}」在分析樣本中是常數，已排除。")
                continue
            X[v] = s.astype(float)
            terms[v] = [v]
        else:
            labs = group_labels(s)
            levels = [level_str(x) for x in sorted_levels(s)]
            if len(levels) < 2:
                if res:
                    res.warn(f"「{v}」只有一個類別，已排除。")
                continue
            if len(levels) > 20:
                raise AnalysisError(f"「{v}」有 {len(levels)} 個類別，太多了（ID 類欄位不能當預測變數）")
            ref = levels[0]
            names = []
            for lv in levels[1:]:
                nm = f"{v} [{lv} vs {ref}]"
                X[nm] = (labs == lv).astype(float)
                names.append(nm)
            terms[v] = names
    if X.shape[1] == 0:
        raise AnalysisError("沒有可用的預測變數")
    return X, terms


def _strength(r):
    a = abs(r)
    return "極弱" if a < 0.1 else "弱" if a < 0.3 else "中等" if a < 0.5 else "強" if a < 0.7 else "很強"


def _corr(x, y, m):
    if m == "pearson":
        r = stats.pearsonr(x, y)
    elif m == "spearman":
        r = stats.spearmanr(x, y)
    else:
        r = stats.kendalltau(x, y)
    return float(r.statistic), float(r.pvalue)


def _fisher_ci(r, n, m):
    if n <= 4 or abs(r) >= 1:
        return np.nan, np.nan
    se = {"pearson": 1 / np.sqrt(n - 3), "spearman": np.sqrt(1.06 / (n - 3)), "kendall": np.sqrt(0.437 / (n - 4))}[m]
    z = np.arctanh(r)
    return np.tanh(z - 1.96 * se), np.tanh(z + 1.96 * se)


@method("correlation", "相關分析 (Pearson / Spearman / Kendall)", CAT_CORR, [
    cols("vars", "數值變數（≥ 2 個）", "numeric", min_count=2),
    sel("method", "方法", [["pearson", "Pearson（線性，需常態）"], ["spearman", "Spearman（等級，無母數）"], ["kendall", "Kendall τ（等級，小樣本 / 多同分）"]]),
    cols("covariates", "控制變數（偏相關，選填）", "numeric", required=False),
], "兩兩變數的相關係數、95% 信賴區間與 p 值；可加入控制變數計算偏相關。輸出相關矩陣熱圖與散佈圖。")
def correlation(df, p):
    m = p.get("method", "pearson")
    covs = [c for c in (p.get("covariates") or []) if c not in p["vars"]]
    title = {"pearson": "Pearson", "spearman": "Spearman", "kendall": "Kendall τ"}[m]
    res = Result(f"{'偏' if covs else ''}相關分析 ─ {title}")
    vs = p["vars"]
    k = len(vs)
    R = np.eye(k)
    Pm = np.zeros((k, k))
    Nm = np.zeros((k, k), dtype=int)
    pair_rows = []
    if covs:
        if m == "kendall":
            raise AnalysisError("偏相關請選 Pearson 或 Spearman")
        sub = complete(df, vs + covs, res)
        D = sub[vs + covs].astype(float)
        if m == "spearman":
            D = D.rank()
        Z = sm.add_constant(D[covs].to_numpy())
        resid = {v: D[v].to_numpy() - Z @ np.linalg.lstsq(Z, D[v].to_numpy(), rcond=None)[0] for v in vs}
        n = len(sub)
        dof = n - 2 - len(covs)
    for i, j in itertools.combinations(range(k), 2):
        a, b = vs[i], vs[j]
        if covs:
            r = float(np.corrcoef(resid[a], resid[b])[0, 1])
            t = r * np.sqrt(dof / max(1 - r ** 2, 1e-12))
            pv = 2 * stats.t.sf(abs(t), dof)
            nn = n
        else:
            s = df[[a, b]].dropna().astype(float)
            nn = len(s)
            if nn < 3:
                r, pv = np.nan, np.nan
            else:
                r, pv = _corr(s[a].to_numpy(), s[b].to_numpy(), m)
        R[i, j] = R[j, i] = r
        Pm[i, j] = Pm[j, i] = pv
        Nm[i, j] = Nm[j, i] = nn
        lo, hi = _fisher_ci(r, nn - len(covs), m)
        pair_rows.append([a, b, nn, fnum(r), fci(lo, hi), fp(pv), _strength(r) + ("正相關" if r > 0 else "負相關") if not np.isnan(r) else "—"])
    sym = "r" if m == "pearson" else "ρ" if m == "spearman" else "τ"
    res.table("兩兩相關", ["變數 A", "變數 B", "N", sym, "95% CI", "p", "強度"], pair_rows,
              note=("偏相關控制：" + "、".join(covs) + "。" if covs else "") + "強度：|r| < 0.1 極弱、0.1–0.3 弱、0.3–0.5 中等、0.5–0.7 強、> 0.7 很強")
    if k > 2:
        res.table("相關矩陣", [""] + vs, [[vs[i]] + ["1" if i == j else f"{R[i, j]:.3f}{stars(Pm[i, j])}" for j in range(k)] for i in range(k)],
                  note="* p < 0.05、** p < 0.01、*** p < 0.001")
    sig = [r for r in pair_rows if isinstance(r[5], str) and (r[5].startswith("<") or float(r[5]) < 0.05)]
    res.say(f"共 {len(pair_rows)} 組配對，其中 {len(sig)} 組達顯著。" + (f"最強相關：{max(pair_rows, key=lambda r: abs(float(r[3] or 0)))[0]} 與 {max(pair_rows, key=lambda r: abs(float(r[3] or 0)))[1]}（{sym} = {max(pair_rows, key=lambda r: abs(float(r[3] or 0)))[3]}）。" if pair_rows else ""))
    if k > 2:
        txt = [[f"{R[i, j]:.2f}{stars(Pm[i, j]) if i != j else ''}" for j in range(k)] for i in range(k)]
        res.plot([{"type": "heatmap", "z": np.round(R, 3).tolist(), "x": vs, "y": vs, "zmin": -1, "zmax": 1, "text": txt, "texttemplate": "%{text}",
                   "colorscale": [[0, "#2b59c3"], [0.5, "#ffffff"], [1, "#ff2d95"]], "xgap": 2, "ygap": 2}],
                 {"title": f"{title} 相關矩陣", "yaxis": {"autorange": "reversed"}, "xaxis": {"tickangle": -30}}, height=max(380, 50 * k + 120))
    if k == 2 or k <= 4:
        a, b = vs[0], vs[1]
        s = df[[a, b]].dropna().astype(float)
        data, lay = P.scatter_fit(s[a], s[b], a, b, f"{a} vs {b}（{sym} = {fnum(R[0, 1])}）")
        res.plot(data, lay)
    if 3 <= k <= 6:
        s = df[vs].dropna().astype(float)
        res.plot([{"type": "splom", "dimensions": [{"label": v, "values": s[v].tolist()} for v in vs], "showupperhalf": False,
                   "marker": {"size": 4, "color": "rgba(122,0,168,.5)", "line": {"color": "#000", "width": 0.3}}}],
                 {"title": "散佈圖矩陣", "dragmode": "select"}, full=True, height=620)
    return res


@method("linreg", "線性迴歸 (Linear regression)", CAT_CORR, [
    col("y", "依變數（連續）", "numeric"),
    cols("x", "自變數（可多選，類別變數自動轉虛擬變數）", "any"),
], "多元線性迴歸：迴歸係數、標準化 β、95% CI、R²、VIF 共線性、殘差常態性 / 變異數同質（Breusch-Pagan）/ Durbin-Watson 診斷。類別變數以第一個類別為參考組。")
def linreg(df, p):
    res = Result("線性迴歸 Linear Regression")
    yv, xs = p["y"], [x for x in p["x"] if x != p["y"]]
    sub = complete(df, [yv] + xs, res)
    if len(sub) < len(xs) + 3:
        raise AnalysisError("樣本數不足以估計模型")
    X, terms = design(sub, xs, res)
    y = sub[yv].astype(float)
    Xc = sm.add_constant(X, has_constant="add")
    fit = sm.OLS(y, Xc).fit()
    ci = fit.conf_int()
    sdy = y.std(ddof=1)
    vif = {}
    if X.shape[1] > 1:
        for i, c in enumerate(Xc.columns):
            if c != "const":
                try:
                    vif[c] = variance_inflation_factor(Xc.values, i)
                except Exception:  # noqa: BLE001
                    vif[c] = np.nan
    rows = []
    for c in Xc.columns:
        beta = fit.params[c] * X[c].std(ddof=1) / sdy if c != "const" and sdy > 0 else None
        rows.append(["(截距)" if c == "const" else c, fnum(fit.params[c]), fnum(fit.bse[c]), fnum(beta), fnum(fit.tvalues[c]), fp(fit.pvalues[c]),
                     fci(ci.loc[c, 0], ci.loc[c, 1]), fnum(vif.get(c), 2) if c in vif else ""])
    res.table("迴歸係數", ["變數", "B", "SE", "標準化 β", "t", "p", "B 的 95% CI", "VIF"], rows, note="VIF > 5（嚴格 > 10）表示共線性問題")
    resid = fit.resid
    sw = stats.shapiro(resid if len(resid) <= 5000 else resid.sample(5000, random_state=0))
    bp = het_breuschpagan(resid, Xc)
    res.table("模型摘要", ["N", "R²", "調整 R²", "F", "df", "p (F)", "RMSE", "AIC", "BIC"],
              [[int(fit.nobs), fnum(fit.rsquared), fnum(fit.rsquared_adj), fnum(fit.fvalue), f"{int(fit.df_model)}, {int(fit.df_resid)}", fp(fit.f_pvalue),
                fnum(np.sqrt(fit.mse_resid)), fnum(fit.aic, 1), fnum(fit.bic, 1)]])
    res.table("模型診斷", ["診斷", "統計量", "p", "說明"], [
        ["殘差常態 (Shapiro-Wilk)", fnum(sw.statistic, 4), fp(sw.pvalue), "p < 0.05 → 殘差非常態（大樣本影響較小）"],
        ["變異數同質 (Breusch-Pagan)", fnum(bp[0]), fp(bp[1]), "p < 0.05 → 異質變異，可考慮穩健標準誤或轉換"],
        ["殘差自相關 (Durbin-Watson)", fnum(durbin_watson(resid)), "", "接近 2 表示無自相關（1.5–2.5 可接受）"],
    ])
    res.say(f"模型解釋了 {yv} {100 * fit.rsquared:.1f}% 的變異（調整 R² = {fnum(fit.rsquared_adj)}），整體 F 檢定 {sig_text(fit.f_pvalue)}。")
    sig = [c for c in X.columns if fit.pvalues[c] < 0.05]
    for c in sig[:6]:
        res.say(f"「{c}」每增加 1 單位（或相對於參考組），{yv} 平均{'增加' if fit.params[c] > 0 else '減少'} {fnum(abs(fit.params[c]))}（{pstr(fit.pvalues[c])}）。")
    if any(v > 10 for v in vif.values() if not np.isnan(v)):
        res.warn("部分變數 VIF > 10，存在嚴重共線性，係數可能不穩定。")
    fv = fit.fittedvalues
    res.plot([{"type": "scatter", "mode": "markers", "x": fv.tolist(), "y": resid.tolist(), "marker": {"size": 5, "color": "rgba(122,0,168,.55)", "line": {"color": "#000", "width": .4}}, "name": "殘差"}],
             {"title": "殘差 vs 預測值", "xaxis": {"title": "預測值"}, "yaxis": {"title": "殘差"},
              "shapes": [{"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": 0, "y1": 0, "line": {"color": "#d00000", "dash": "dash"}}]})
    qd, ql = P.qq_fig({"殘差": resid.to_numpy()}, "殘差 Q-Q 圖")
    res.plot(qd, ql)
    if len(xs) == 1 and X.shape[1] == 1:
        data, lay = P.scatter_fit(X.iloc[:, 0], y, X.columns[0], yv, f"{yv} vs {X.columns[0]}")
        res.plot(data, lay, full=True)
    return res


def _hosmer_lemeshow(y, prob, g=10):
    d = pd.DataFrame({"y": y, "p": prob})
    d["grp"] = pd.qcut(d["p"], g, duplicates="drop", labels=False)
    agg = d.groupby("grp").agg(n=("y", "size"), o=("y", "sum"), e=("p", "sum"))
    hl = (((agg.o - agg.e) ** 2) / (agg.e * (1 - agg.e / agg.n)).replace(0, np.nan)).sum()
    dfh = max(len(agg) - 2, 1)
    return hl, dfh, stats.chi2.sf(hl, dfh)


@method("logreg", "邏輯斯迴歸 (Logistic regression)", CAT_CORR, [
    col("y", "依變數（二元結果）", "binary"),
    level("positive", "事件類別（Y = 1）", "y"),
    cols("x", "自變數（可多選）", "any"),
    flag("univariate", "同時計算單變量（crude）OR", True),
], "二元結果的多變量分析：勝算比 OR 與 95% CI、概似比檢定、Nagelkerke R²、Hosmer-Lemeshow 適合度、AUC 與分類表，並繪製森林圖。")
def logreg(df, p):
    res = Result("邏輯斯迴歸 Logistic Regression")
    yv, xs = p["y"], [x for x in p["x"] if x != p["y"]]
    sub = complete(df, [yv] + xs, res)
    y, pos = binary_event(sub[yv], p.get("positive"), yv)
    X, terms = design(sub, xs, res)
    events = int(y.sum())
    if events < 5 or len(y) - events < 5:
        raise AnalysisError("事件數或非事件數太少（< 5），無法估計模型")
    if events / max(X.shape[1], 1) < 10:
        res.warn(f"每個參數的事件數 (EPV) = {events / X.shape[1]:.1f} < 10，模型可能過度擬合，請減少自變數。")
    Xc = sm.add_constant(X, has_constant="add")
    try:
        fit = sm.Logit(y, Xc).fit(disp=0, maxiter=300)
    except Exception as e:  # noqa: BLE001
        raise AnalysisError(f"模型無法收斂（可能有完全分離）：{e}")
    ci = fit.conf_int()
    rows = []
    for c in Xc.columns:
        rows.append(["(截距)" if c == "const" else c, fnum(fit.params[c]), fnum(fit.bse[c]), fnum(fit.tvalues[c]), fp(fit.pvalues[c]),
                     fnum(np.exp(fit.params[c])), fci(np.exp(ci.loc[c, 0]), np.exp(ci.loc[c, 1]))])
    res.table(f"多變量邏輯斯迴歸（事件：{yv} = {pos}）", ["變數", "B", "SE", "Wald z", "p", "OR", "OR 95% CI"], rows)
    if p.get("univariate", True):
        urows = []
        for v in xs:
            s2 = df[[yv, v]].dropna()
            y2 = binary_event(s2[yv], pos, yv)[0]
            try:
                X2, _ = design(s2, [v])
                f2 = sm.Logit(y2, sm.add_constant(X2, has_constant="add")).fit(disp=0, maxiter=200)
                c2 = f2.conf_int()
                for c in X2.columns:
                    urows.append([c, len(s2), fnum(np.exp(f2.params[c])), fci(np.exp(c2.loc[c, 0]), np.exp(c2.loc[c, 1])), fp(f2.pvalues[c])])
            except Exception:  # noqa: BLE001
                urows.append([v, len(s2), "無法估計", "", ""])
        res.table("單變量（crude）OR", ["變數", "N", "Crude OR", "95% CI", "p"], urows)
    prob = fit.predict(Xc)
    n = len(y)
    ll, ll0 = fit.llf, fit.llnull
    nag = (1 - np.exp((2 / n) * (ll0 - ll))) / (1 - np.exp((2 / n) * ll0))
    hl, dfh, php = _hosmer_lemeshow(y.to_numpy(), prob.to_numpy())
    auc = roc_auc_score(y, prob)
    pred = (prob >= 0.5).astype(int)
    tp, tn = int(((pred == 1) & (y == 1)).sum()), int(((pred == 0) & (y == 0)).sum())
    res.table("模型適合度", ["N", "事件數", "LR χ²", "df", "p", "McFadden R²", "Nagelkerke R²", "Hosmer-Lemeshow χ²", "H-L p", "AUC", "AIC"],
              [[n, events, fnum(fit.llr), int(fit.df_model), fp(fit.llr_pvalue), fnum(fit.prsquared), fnum(nag), fnum(hl), fp(php), fnum(auc), fnum(fit.aic, 1)]],
              note="Hosmer-Lemeshow p > 0.05 表示模型適合度良好；AUC：0.7 可接受 / 0.8 良好 / 0.9 極佳")
    res.table("分類表（切點 0.5）", ["準確率", "敏感度", "特異度"],
              [[f"{100 * (tp + tn) / n:.1f}%", f"{100 * tp / max(events, 1):.1f}%", f"{100 * tn / max(n - events, 1):.1f}%"]])
    res.say(f"模型整體 LR χ²({int(fit.df_model)}) = {fnum(fit.llr)}，{sig_text(fit.llr_pvalue)}；AUC = {fnum(auc)}，Nagelkerke R² = {fnum(nag)}。")
    for c in [c for c in X.columns if fit.pvalues[c] < 0.05][:6]:
        res.say(f"「{c}」調整後 OR = {fnum(np.exp(fit.params[c]))}（95% CI {fci(np.exp(ci.loc[c, 0]), np.exp(ci.loc[c, 1]))}），{'增加' if fit.params[c] > 0 else '降低'} {yv} = {pos} 的勝算。")
    cs = list(X.columns)
    fd, fl, h = P.forest_fig(cs, np.exp(fit.params[cs]), np.exp(ci.loc[cs, 0]), np.exp(ci.loc[cs, 1]), "調整後勝算比 OR（森林圖）", "OR（對數尺度）")
    res.plot(fd, fl, height=h)
    fpr, tpr, _ = roc_curve(y, prob)
    res.plot([{"type": "scatter", "mode": "lines", "x": fpr.tolist(), "y": tpr.tolist(), "name": f"模型 AUC = {auc:.3f}", "line": {"color": P.PAL[1], "width": 3}, "fill": "tozeroy", "fillcolor": "rgba(255,45,149,.12)"},
              {"type": "scatter", "mode": "lines", "x": [0, 1], "y": [0, 1], "line": {"dash": "dash", "color": "#888"}, "showlegend": False}],
             {"title": "模型 ROC 曲線", "xaxis": {"title": "1 − 特異度", "range": [0, 1]}, "yaxis": {"title": "敏感度", "range": [0, 1.02]}})
    return res


@method("poisson", "Poisson / 負二項迴歸", CAT_CORR, [
    col("y", "依變數（計數，≥ 0 整數）", "numeric"),
    cols("x", "自變數", "any"),
    col("offset", "暴露量（人年等，選填，自動取 log）", "numeric", required=False),
    sel("family", "模型", [["poisson", "Poisson"], ["negbin", "負二項 (Negative binomial)"]]),
], "計數資料（例：發作次數、住院天數）的迴歸，輸出發生率比 IRR；會檢查過度離散（overdispersion）。")
def poisson(df, p):
    fam = p.get("family", "poisson")
    res = Result("負二項迴歸 Negative Binomial" if fam == "negbin" else "Poisson 迴歸")
    yv, xs, off = p["y"], [x for x in p["x"] if x != p["y"]], p.get("offset") or None
    sub = complete(df, [yv] + xs + ([off] if off else []), res)
    y = sub[yv].astype(float)
    if (y < 0).any():
        raise AnalysisError("計數資料不可有負值")
    if not np.allclose(y, np.round(y)):
        res.warn("依變數不是整數，Poisson 模型假設為計數資料。")
    X, _ = design(sub, xs, res)
    Xc = sm.add_constant(X, has_constant="add")
    offset = None
    if off:
        e = sub[off].astype(float)
        if (e <= 0).any():
            raise AnalysisError("暴露量必須 > 0")
        offset = np.log(e)
    if fam == "negbin":
        fit = sm.NegativeBinomial(y, Xc, offset=offset).fit(disp=0, maxiter=300)
        params = fit.params.drop("alpha")
        ci = fit.conf_int().drop("alpha")
        bse, pv = fit.bse.drop("alpha"), fit.pvalues.drop("alpha")
        extra = [["α（離散參數）", fnum(fit.params["alpha"]), "", "", "", ""]]
    else:
        fit = sm.GLM(y, Xc, family=sm.families.Poisson(), offset=offset).fit()
        params, ci, bse, pv = fit.params, fit.conf_int(), fit.bse, fit.pvalues
        extra = []
        disp = fit.pearson_chi2 / fit.df_resid
        res.table("過度離散檢查", ["Pearson χ² / df", "說明"], [[fnum(disp), "> 1.5 表示過度離散，建議改用負二項迴歸"]])
        if disp > 1.5:
            res.warn(f"離散比 = {disp:.2f} > 1.5，資料過度離散，Poisson 的標準誤會被低估，建議改用負二項模型。")
    rows = [["(截距)" if c == "const" else c, fnum(params[c]), fnum(bse[c]), fp(pv[c]), fnum(np.exp(params[c])), fci(np.exp(ci.loc[c, 0]), np.exp(ci.loc[c, 1]))] for c in params.index]
    res.table("迴歸係數", ["變數", "B", "SE", "p", "IRR", "IRR 95% CI"], rows + extra)
    res.say(f"N = {int(fit.nobs)}，AIC = {fnum(fit.aic, 1)}。IRR > 1 表示發生率增加。")
    for c in [c for c in X.columns if pv[c] < 0.05][:6]:
        res.say(f"「{c}」IRR = {fnum(np.exp(params[c]))}（{pstr(pv[c])}）：發生率{'增加' if params[c] > 0 else '減少'} {abs(np.exp(params[c]) - 1) * 100:.1f}%。")
    cs = list(X.columns)
    fd, fl, h = P.forest_fig(cs, np.exp(params[cs]), np.exp(ci.loc[cs, 0]), np.exp(ci.loc[cs, 1]), "發生率比 IRR（森林圖）", "IRR（對數尺度）")
    res.plot(fd, fl, height=h)
    return res


@method("mixed", "線性混合模型 (LMM)", CAT_CORR, [
    col("y", "依變數（連續）", "numeric"),
    cols("x", "固定效應自變數", "any"),
    col("cluster", "群集 / 受試者 ID（隨機截距）", "any"),
    col("slope", "隨機斜率變數（選填，例：時間）", "numeric", required=False),
], "長格式重複測量或群集資料（同一病人多次就診、同醫院多位病人）的分析，以隨機效應處理相關性，輸出固定效應與組內相關係數 ICC。")
def mixed(df, p):
    res = Result("線性混合模型 Linear Mixed Model")
    yv, xs, cl, sl = p["y"], [x for x in p["x"] if x not in (p["y"], p["cluster"])], p["cluster"], p.get("slope") or None
    sub = complete(df, [yv, cl] + xs + ([sl] if sl else []), res)
    X, _ = design(sub, xs, res)
    Xc = sm.add_constant(X, has_constant="add")
    groups = group_labels(sub[cl])
    ng = groups.nunique()
    if ng < 3:
        raise AnalysisError("群集數太少（< 3）")
    exog_re = np.column_stack([np.ones(len(sub)), sub[sl].astype(float)]) if sl else None
    model = sm.MixedLM(sub[yv].astype(float), Xc, groups=groups, exog_re=exog_re)
    # 群集變異接近 0 時，單一最佳化法可能停在奇異點或假收斂點 → 各方法都跑，取概似值最高的解
    fits, err = [], None
    for m in ("lbfgs", "bfgs", "powell", "nm"):
        try:
            f = model.fit(reml=True, method=m)
            if np.isfinite(f.llf) and np.isfinite(np.asarray(f.fe_params)).all():
                fits.append(f)
        except Exception as e:  # noqa: BLE001
            err = e
    if not fits:
        raise AnalysisError(f"模型無法收斂：{err or '概似值無法計算'}")
    top = max(f.llf for f in fits)
    fit = next((f for f in fits if f.converged and f.llf >= top - 1e-6), None) or max(fits, key=lambda f: f.llf)
    k = Xc.shape[1]
    # 群集變異估計為 0（邊界解）時，數值 Hessian 算出的 SE 不可靠；此時模型等同一般線性迴歸（REML），改用其解析 SE
    at_zero = bool(np.all(np.diag(np.atleast_2d(np.asarray(fit.cov_re))) <= 1e-6 * fit.scale))
    fe = sm.OLS(sub[yv].astype(float), Xc).fit(use_t=False) if at_zero else fit
    if at_zero:
        res.warn("群集間變異估計為 0（邊界解），群集沒有解釋額外變異；固定效應等同一般線性迴歸。")
    ci = fe.conf_int()
    rows = [["(截距)" if c == "const" else c, fnum(fe.params[c]), fnum(fe.bse[c]), fnum(fe.tvalues[c]), fp(fe.pvalues[c]), fci(ci.loc[c, 0], ci.loc[c, 1])] for c in Xc.columns[:k]]
    res.table("固定效應", ["變數", "B", "SE", "z", "p", "95% CI"], rows)
    cov_re = np.asarray(fit.cov_re)
    var_int = float(cov_re[0, 0])
    rrows = [["隨機截距變異 (τ₀₀)", fnum(var_int)], ["殘差變異 (σ²)", fnum(fit.scale)]]
    if sl:
        rrows.append([f"隨機斜率變異（{sl}）", fnum(cov_re[1, 1])])
        rrows.append(["截距–斜率共變異", fnum(cov_re[0, 1])])
    icc = var_int / (var_int + fit.scale) if (var_int + fit.scale) > 0 else np.nan
    rrows.append(["ICC（組內相關）", fnum(icc)])
    res.table("隨機效應", ["成分", "估計值"], rrows)
    res.table("模型資訊", ["觀測數", "群集數", "每群平均觀測", "REML 對數概似", "收斂"], [[int(fit.nobs), ng, fnum(len(sub) / ng, 1), fnum(fit.llf, 2), "是" if fit.converged else "否"]])
    res.say(f"{ng} 個群集共 {int(fit.nobs)} 筆觀測；ICC = {fnum(icc)}，表示 {100 * icc:.1f}% 的變異來自群集間差異。")
    for c in [c for c in X.columns if fe.pvalues[c] < 0.05][:6]:
        res.say(f"「{c}」B = {fnum(fe.params[c])}（{pstr(fe.pvalues[c])}）。")
    if not fit.converged:
        res.warn("模型未完全收斂，結果請謹慎解讀。")
    return res
