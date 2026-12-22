"""組間比較：t 檢定、ANOVA 家族（有母數）與 Mann-Whitney、Wilcoxon、Kruskal-Wallis、Friedman 等（無母數）。"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import stats
from statsmodels.stats.descriptivestats import sign_test as sm_sign_test
from statsmodels.stats.multicomp import pairwise_tukeyhsd
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.oneway import anova_oneway

from ..core import pstr, AnalysisError, Result, complete, fnum, fp, fci, group_labels, level_str, sig_text, sorted_levels
from . import plots as P
from .registry import ALT, CAT_NONP, CAT_PARA, PADJ, col, cols, method, num, sel

ALT_TXT = {"two-sided": "雙尾", "greater": "單尾 (>)", "less": "單尾 (<)"}


# ------------------------------------------------------------------ 共用
def _groups(df, var, group, res, need_two=False):
    sub = complete(df, [var, group], res)
    labs = group_labels(sub[group])
    levels = [level_str(x) for x in sorted_levels(sub[group])]
    data = {lv: sub[var][labs == lv].astype(float).to_numpy() for lv in levels}
    data = {k: v for k, v in data.items() if len(v) > 0}
    if need_two and len(data) != 2:
        raise AnalysisError(f"分組變數「{group}」必須剛好 2 組（目前 {len(data)} 組：{', '.join(data)}）。超過 2 組請改用 ANOVA 或 Kruskal-Wallis。")
    if len(data) < 2:
        raise AnalysisError("至少需要 2 組資料")
    for k, v in data.items():
        if len(v) < 2:
            raise AnalysisError(f"組別「{k}」只有 {len(v)} 筆資料，無法檢定")
    return data


def _shapiro(x):
    x = np.asarray(x, float)
    if len(x) < 3:
        return None, None
    if len(x) > 5000:
        x = np.random.default_rng(0).choice(x, 5000, replace=False)
    r = stats.shapiro(x)
    return r.statistic, r.pvalue


def _group_stats_table(res, data, title="各組敘述統計"):
    rows = []
    for k, x in data.items():
        q1, md, q3 = np.percentile(x, [25, 50, 75])
        w, pw = _shapiro(x)
        rows.append([k, len(x), fnum(x.mean()), fnum(x.std(ddof=1)), fnum(x.std(ddof=1) / np.sqrt(len(x))),
                     fnum(md), f"{fnum(q1)} – {fnum(q3)}", fp(pw) if pw is not None else "—"])
    res.table(title, ["組別", "N", "Mean", "SD", "SE", "Median", "Q1 – Q3", "Shapiro p"], rows)


def _padjust(pvals, method_name):
    if method_name == "none" or len(pvals) == 0:
        return list(pvals)
    return list(multipletests(pvals, method=method_name)[1])


# ------------------------------------------------------------------ t 檢定
@method("ttest_one", "單一樣本 t 檢定", CAT_PARA, [
    col("var", "數值變數", "numeric"),
    num("mu", "檢定值 μ₀", 0),
    ALT,
], "檢定一組樣本的平均數是否等於某個已知值（例如正常值、文獻值）。")
def ttest_one(df, p):
    res = Result("單一樣本 t 檢定 One-sample t-test")
    v, mu, alt = p["var"], float(p.get("mu") or 0), p.get("alternative", "two-sided")
    x = complete(df, [v], res)[v].astype(float).to_numpy()
    n = len(x)
    if n < 2:
        raise AnalysisError("樣本數不足")
    r = stats.ttest_1samp(x, mu, alternative=alt)
    m, sd = x.mean(), x.std(ddof=1)
    se = sd / np.sqrt(n)
    tq = stats.t.ppf(0.975, n - 1)
    d = (m - mu) / sd if sd > 0 else np.nan
    w, pw = _shapiro(x)
    try:
        wil = stats.wilcoxon(x - mu, alternative=alt)
        wp = wil.pvalue
    except ValueError:
        wp = np.nan
    res.table("檢定結果", ["變數", "N", "Mean", "SD", "μ₀", "平均差", "差的 95% CI", "t", "df", "p", "Cohen's d"],
              [[v, n, fnum(m), fnum(sd), fnum(mu), fnum(m - mu), fci(m - mu - tq * se, m - mu + tq * se), fnum(r.statistic), n - 1, fp(r.pvalue), fnum(d)]])
    res.table("假設檢查與替代方法", ["項目", "統計量", "p", "說明"], [
        ["Shapiro-Wilk 常態性", fnum(w, 4), fp(pw), "p ≥ 0.05 表示符合常態"],
        ["Wilcoxon 符號等級檢定（無母數替代）", "", fp(wp), "不符常態時參考此結果"],
    ])
    res.say(f"「{v}」平均 {fnum(m)} (SD {fnum(sd)})，與 μ₀ = {fnum(mu)} 相差 {fnum(m - mu)}；t({n - 1}) = {fnum(r.statistic)}，{sig_text(r.pvalue)}（{ALT_TXT[alt]}）。")
    if pw is not None and pw < 0.05 and n < 30:
        res.warn("資料不符合常態且樣本 < 30，建議以 Wilcoxon 符號等級檢定結果為準。")
    data, lay = P.hist_fig(x, f"{v} 分布（紅線＝μ₀）", v)
    lay["shapes"] = [{"type": "line", "x0": mu, "x1": mu, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": "#d00000", "width": 3, "dash": "dash"}}]
    res.plot(data, lay)
    return res


@method("ttest_ind", "獨立樣本 t 檢定", CAT_PARA, [
    col("var", "數值變數（依變數）", "numeric"),
    col("group", "分組變數（2 組）", "categorical"),
    ALT,
], "比較兩組獨立樣本的平均數，同時提供 Student t（假設變異數相等）與 Welch t（不假設），並做 Levene 變異數同質性與常態性檢查、效果量 Cohen's d / Hedges' g。")
def ttest_ind(df, p):
    res = Result("獨立樣本 t 檢定 Independent t-test")
    v, g, alt = p["var"], p["group"], p.get("alternative", "two-sided")
    data = _groups(df, v, g, res, need_two=True)
    (l1, x1), (l2, x2) = data.items()
    n1, n2 = len(x1), len(x2)
    m1, m2, s1, s2 = x1.mean(), x2.mean(), x1.std(ddof=1), x2.std(ddof=1)
    diff = m1 - m2
    st = stats.ttest_ind(x1, x2, equal_var=True, alternative=alt)
    wt = stats.ttest_ind(x1, x2, equal_var=False, alternative=alt)
    df_s = n1 + n2 - 2
    sp = np.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / df_s)
    se_s = sp * np.sqrt(1 / n1 + 1 / n2)
    se_w = np.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    df_w = se_w ** 4 / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1))
    lev = stats.levene(x1, x2, center="median")
    d = diff / sp if sp > 0 else np.nan
    hg = d * (1 - 3 / (4 * (n1 + n2) - 9))
    se_d = np.sqrt((n1 + n2) / (n1 * n2) + d ** 2 / (2 * (n1 + n2)))
    _group_stats_table(res, data)
    ts, tw = stats.t.ppf(0.975, df_s), stats.t.ppf(0.975, df_w)
    res.table("t 檢定結果", ["方法", "平均差 (" + l1 + " − " + l2 + ")", "95% CI", "t", "df", "p"], [
        ["Student t（變異數相等）", fnum(diff), fci(diff - ts * se_s, diff + ts * se_s), fnum(st.statistic), df_s, fp(st.pvalue)],
        ["Welch t（變異數不等）", fnum(diff), fci(diff - tw * se_w, diff + tw * se_w), fnum(wt.statistic), fnum(df_w, 2), fp(wt.pvalue)],
    ])
    res.table("假設檢查與效果量", ["項目", "數值", "p / 95% CI", "說明"], [
        ["Levene 變異數同質性 (Brown-Forsythe)", fnum(lev.statistic), fp(lev.pvalue), "p < 0.05 → 變異數不等，採 Welch t"],
        ["Cohen's d", fnum(d), fci(d - 1.96 * se_d, d + 1.96 * se_d), "0.2 小 / 0.5 中 / 0.8 大"],
        ["Hedges' g（小樣本校正）", fnum(hg), "", ""],
    ])
    use_welch = lev.pvalue < 0.05
    main = wt if use_welch else st
    res.say(f"{l1} 組平均 {fnum(m1)} (SD {fnum(s1)}) vs {l2} 組 {fnum(m2)} (SD {fnum(s2)})，差 {fnum(diff)}。")
    res.say(f"{'Levene 檢定顯著，採用 Welch t' if use_welch else '變異數同質，採用 Student t'}：t = {fnum(main.statistic)}，{sig_text(main.pvalue)}；效果量 Cohen's d = {fnum(d)}。")
    nonnormal = [k for k, x in data.items() if (_shapiro(x)[1] or 1) < 0.05]
    if nonnormal and min(n1, n2) < 30:
        res.warn(f"{'、'.join(nonnormal)} 組不符合常態且樣本 < 30，建議改用 Mann-Whitney U 檢定。")
    bd, bl = P.box_fig(data, f"{v} 依 {g}", v)
    res.plot(bd, bl)
    return res


@method("ttest_paired", "成對樣本 t 檢定", CAT_PARA, [
    col("var1", "測量 1（例：前測）", "numeric"),
    col("var2", "測量 2（例：後測）", "numeric"),
    ALT,
], "同一受試者兩次測量（前後測、左右側）的平均差異檢定。資料格式：每位受試者一列、兩次測量各一欄。")
def ttest_paired(df, p):
    res = Result("成對樣本 t 檢定 Paired t-test")
    a, b, alt = p["var1"], p["var2"], p.get("alternative", "two-sided")
    if a == b:
        raise AnalysisError("兩個測量欄位不能相同")
    sub = complete(df, [a, b], res)
    x, y = sub[a].astype(float).to_numpy(), sub[b].astype(float).to_numpy()
    n = len(x)
    if n < 3:
        raise AnalysisError("成對資料不足")
    d = x - y
    r = stats.ttest_rel(x, y, alternative=alt)
    md, sd = d.mean(), d.std(ddof=1)
    se = sd / np.sqrt(n)
    tq = stats.t.ppf(0.975, n - 1)
    w, pw = _shapiro(d)
    try:
        wp = stats.wilcoxon(x, y, alternative=alt).pvalue
    except ValueError:
        wp = np.nan
    res.table("敘述統計", ["測量", "N", "Mean", "SD", "Median"], [
        [a, n, fnum(x.mean()), fnum(x.std(ddof=1)), fnum(np.median(x))],
        [b, n, fnum(y.mean()), fnum(y.std(ddof=1)), fnum(np.median(y))],
        [f"差值 ({a} − {b})", n, fnum(md), fnum(sd), fnum(np.median(d))],
    ])
    res.table("檢定結果", ["平均差", "95% CI", "t", "df", "p", "Cohen's dz", "差值 Shapiro p", "Wilcoxon p（無母數）"],
              [[fnum(md), fci(md - tq * se, md + tq * se), fnum(r.statistic), n - 1, fp(r.pvalue), fnum(md / sd if sd else np.nan), fp(pw), fp(wp)]])
    res.say(f"{a} 與 {b} 平均差 {fnum(md)}（95% CI {fci(md - tq * se, md + tq * se)}），t({n - 1}) = {fnum(r.statistic)}，{sig_text(r.pvalue)}。")
    if pw is not None and pw < 0.05 and n < 30:
        res.warn("差值不符合常態且樣本 < 30，建議以 Wilcoxon 符號等級檢定為準。")
    k = min(n, 150)
    xs, ys = [], []
    for i in range(k):
        xs += [a, b, None]
        ys += [float(x[i]), float(y[i]), None]
    data = [{"type": "scatter", "mode": "lines+markers", "x": xs, "y": ys, "name": "個別受試者",
             "line": {"color": "rgba(120,120,120,.35)", "width": 1}, "marker": {"size": 4, "color": "rgba(120,0,168,.5)"}, "hoverinfo": "skip"},
            {"type": "scatter", "mode": "lines+markers", "x": [a, b], "y": [float(x.mean()), float(y.mean())], "name": "平均",
             "line": {"color": "#ff2d95", "width": 5}, "marker": {"size": 14, "color": "#ffd400", "line": {"color": "#000", "width": 2}}}]
    res.plot(data, {"title": f"成對資料：{a} → {b}" + (f"（顯示前 {k} 位）" if n > k else ""), "yaxis": {"title": "數值"}})
    hd, hl = P.hist_fig(d, f"差值分布 ({a} − {b})", "差值")
    res.plot(hd, hl)
    return res


# ------------------------------------------------------------------ ANOVA
def _games_howell(data):
    rows = []
    labs = list(data)
    k = len(labs)
    for i, j in itertools.combinations(range(k), 2):
        a, b = data[labs[i]], data[labs[j]]
        na_, nb = len(a), len(b)
        va, vb = a.var(ddof=1) / na_, b.var(ddof=1) / nb
        diff = a.mean() - b.mean()
        se = np.sqrt(va + vb)
        dfw = (va + vb) ** 2 / (va ** 2 / (na_ - 1) + vb ** 2 / (nb - 1))
        q = abs(diff) / se * np.sqrt(2)
        pv = stats.studentized_range.sf(q, k, dfw)
        qc = stats.studentized_range.ppf(0.95, k, dfw) / np.sqrt(2)
        rows.append([labs[i], labs[j], fnum(diff), fci(diff - qc * se, diff + qc * se), fnum(dfw, 1), fp(pv)])
    return rows


@method("anova_oneway", "單因子變異數分析 (One-way ANOVA)", CAT_PARA, [
    col("var", "數值變數（依變數）", "numeric"),
    col("group", "分組變數（≥ 2 組）", "categorical"),
    sel("posthoc", "事後比較", [["tukey", "Tukey HSD（變異數相等）"], ["games_howell", "Games-Howell（變異數不等）"], ["bonferroni", "Bonferroni t 檢定"], ["none", "不做"]]),
], "比較 3 組以上的平均數。輸出 ANOVA 表、η²、ω²、Welch ANOVA（變異數不等時）、Levene / Bartlett 檢定與事後多重比較。")
def anova_oneway_m(df, p):
    res = Result("單因子變異數分析 One-way ANOVA")
    v, g, ph = p["var"], p["group"], p.get("posthoc", "tukey")
    data = _groups(df, v, g, res)
    arrs = list(data.values())
    allv = np.concatenate(arrs)
    N, k = len(allv), len(arrs)
    gm = allv.mean()
    ssb = sum(len(a) * (a.mean() - gm) ** 2 for a in arrs)
    ssw = sum(((a - a.mean()) ** 2).sum() for a in arrs)
    sst = ssb + ssw
    dfb, dfw = k - 1, N - k
    msb, msw = ssb / dfb, ssw / dfw
    F = msb / msw if msw > 0 else np.nan
    pv = stats.f.sf(F, dfb, dfw)
    eta2 = ssb / sst if sst > 0 else np.nan
    omega2 = (ssb - dfb * msw) / (sst + msw) if sst > 0 else np.nan
    _group_stats_table(res, data)
    res.table("ANOVA 表", ["變異來源", "SS", "df", "MS", "F", "p", "η²", "ω²"], [
        ["組間 (Between)", fnum(ssb), dfb, fnum(msb), fnum(F), fp(pv), fnum(eta2), fnum(omega2)],
        ["組內 (Within)", fnum(ssw), dfw, fnum(msw), "", "", "", ""],
        ["總和 (Total)", fnum(sst), N - 1, "", "", "", "", ""],
    ])
    labels = np.concatenate([[k_] * len(a) for k_, a in data.items()])
    welch = anova_oneway(allv, labels, use_var="unequal")
    lev = stats.levene(*arrs, center="median")
    bart = stats.bartlett(*arrs)
    resid = np.concatenate([a - a.mean() for a in arrs])
    w, pw = _shapiro(resid)
    res.table("假設檢查與穩健檢定", ["項目", "統計量", "df", "p", "說明"], [
        ["Levene (Brown-Forsythe)", fnum(lev.statistic), f"{dfb}, {dfw}", fp(lev.pvalue), "p < 0.05 → 變異數不同質"],
        ["Bartlett", fnum(bart.statistic), dfb, fp(bart.pvalue), "對非常態敏感"],
        ["殘差 Shapiro-Wilk", fnum(w, 4), "", fp(pw), "p < 0.05 → 殘差不符常態"],
        ["Welch ANOVA", fnum(welch.statistic), f"{fnum(welch.df[0], 0)}, {fnum(welch.df[1], 1)}", fp(welch.pvalue), "變異數不等時使用"],
    ])
    unequal = lev.pvalue < 0.05
    res.say(f"ANOVA：F({dfb}, {dfw}) = {fnum(F)}，{sig_text(pv)}；η² = {fnum(eta2)}（0.01 小 / 0.06 中 / 0.14 大）。")
    if unequal:
        res.say(f"Levene 檢定顯著（變異數不同質），建議以 Welch ANOVA 為準：F = {fnum(welch.statistic)}，{pstr(welch.pvalue)}，事後比較建議 Games-Howell。")
    if pw is not None and pw < 0.05 and min(len(a) for a in arrs) < 30:
        res.warn("殘差不符合常態且部分組別樣本 < 30，建議改用 Kruskal-Wallis 檢定。")
    if ph == "tukey":
        t = pairwise_tukeyhsd(allv, labels, alpha=0.05)
        rows = [[r[0], r[1], fnum(-float(r[2])), fci(-float(r[5]), -float(r[4])), fp(float(r[3])), "是" if r[6] else "否"] for r in t.summary().data[1:]]
        res.table("事後比較：Tukey HSD", ["組 A", "組 B", "平均差 (A − B)", "95% CI", "校正後 p", "顯著"], rows)
    elif ph == "games_howell":
        res.table("事後比較：Games-Howell", ["組 A", "組 B", "平均差 (A − B)", "95% CI", "df", "校正後 p"], _games_howell(data))
    elif ph == "bonferroni":
        pairs = list(itertools.combinations(data, 2))
        raw = [stats.ttest_ind(data[a], data[b]).pvalue for a, b in pairs]
        adj = _padjust(raw, "bonferroni")
        res.table("事後比較：Bonferroni", ["組 A", "組 B", "平均差 (A − B)", "原始 p", "校正後 p"],
                  [[a, b, fnum(data[a].mean() - data[b].mean()), fp(r), fp(q)] for (a, b), r, q in zip(pairs, raw, adj)])
    bd, bl = P.box_fig(data, f"{v} 依 {g}", v)
    res.plot(bd, bl)
    return res


def _safe_frame(df, mapping):
    out = pd.DataFrame({new: df[old] for new, old in mapping.items()})
    return out


def _term_name(term, names):
    t = term
    for safe, real in names.items():
        t = t.replace(f"C({safe}, Sum)", real).replace(f"C({safe})", real)
        if t == safe:
            t = real
    return t.replace(":", " × ")


@method("anova_twoway", "雙因子變異數分析 (Two-way ANOVA)", CAT_PARA, [
    col("var", "數值變數（依變數）", "numeric"),
    col("factor_a", "因子 A", "categorical"),
    col("factor_b", "因子 B", "categorical"),
    sel("interaction", "交互作用", [["yes", "包含 A × B 交互作用"], ["no", "只看主效應"]]),
    sel("ss_type", "平方和類型", [["2", "Type II"], ["3", "Type III（SPSS 預設）"]]),
], "同時檢驗兩個類別因子（例如藥物 × 性別）對連續結果的主效應與交互作用，含偏 η² 與交互作用圖。")
def anova_twoway(df, p):
    res = Result("雙因子變異數分析 Two-way ANOVA")
    v, a, b = p["var"], p["factor_a"], p["factor_b"]
    if a == b:
        raise AnalysisError("兩個因子不能相同")
    inter, typ = p.get("interaction", "yes") == "yes", int(p.get("ss_type", "2"))
    sub = complete(df, [v, a, b], res)
    d = pd.DataFrame({"y": sub[v].astype(float), "fa": group_labels(sub[a]), "fb": group_labels(sub[b])})
    names = {"fa": a, "fb": b}
    ca, cb = ("C(fa, Sum)", "C(fb, Sum)") if typ == 3 else ("C(fa)", "C(fb)")
    formula = f"y ~ {ca} {'*' if inter else '+'} {cb}"
    model = smf.ols(formula, d).fit()
    tab = sm.stats.anova_lm(model, typ=typ)
    ss_res = tab.loc["Residual", "sum_sq"]
    rows = []
    for term, r in tab.iterrows():
        if term == "Intercept":
            continue
        nm = "誤差 (Residual)" if term == "Residual" else _term_name(term, names)
        pe = r["sum_sq"] / (r["sum_sq"] + ss_res) if term != "Residual" else None
        rows.append([nm, fnum(r["sum_sq"]), int(r["df"]), fnum(r["sum_sq"] / r["df"]), fnum(r.get("F")), fp(r.get("PR(>F)")), fnum(pe)])
    res.table(f"ANOVA 表（Type {'III' if typ == 3 else 'II'} SS）", ["變異來源", "SS", "df", "MS", "F", "p", "偏 η²"], rows)
    cell = d.groupby(["fa", "fb"])["y"].agg(["count", "mean", "std"]).reset_index()
    res.table("各細格平均數", [a, b, "N", "Mean", "SD"], [[r.fa, r.fb, int(r["count"]), fnum(r["mean"]), fnum(r["std"])] for _, r in cell.iterrows()])
    lev = stats.levene(*[g["y"].to_numpy() for _, g in d.groupby(["fa", "fb"]) if len(g) > 1], center="median")
    res.table("假設檢查", ["項目", "統計量", "p"], [["Levene（各細格）", fnum(lev.statistic), fp(lev.pvalue)],
                                                ["殘差 Shapiro-Wilk", fnum(_shapiro(model.resid)[0], 4), fp(_shapiro(model.resid)[1])]])
    for term, r in tab.iterrows():
        if term in ("Intercept", "Residual"):
            continue
        res.say(f"{_term_name(term, names)}：F = {fnum(r['F'])}，{sig_text(r['PR(>F)'])}。")
    if inter:
        it = [t for t in tab.index if ":" in t]
        if it and tab.loc[it[0], "PR(>F)"] < 0.05:
            res.warn("交互作用顯著：主效應需在另一因子的各水準下分別解釋（simple effects）。")
    data = []
    levels_a = [level_str(x) for x in sorted_levels(sub[a])]
    for i, (lb, g) in enumerate(d.groupby("fb")):
        st_ = g.groupby("fa")["y"].agg(["mean", "std", "count"]).reindex(levels_a)
        data.append({"type": "scatter", "mode": "lines+markers", "name": f"{b} = {lb}", "x": levels_a, "y": st_["mean"].tolist(),
                     "error_y": {"type": "data", "array": (st_["std"] / np.sqrt(st_["count"])).tolist(), "visible": True},
                     "line": {"width": 3, "color": P.color(i)}, "marker": {"size": 10, "line": {"color": "#000", "width": 1}}})
    res.plot(data, {"title": f"交互作用圖：{v}（平均 ± SE）", "xaxis": {"title": a}, "yaxis": {"title": v}})
    return res


@method("ancova", "共變數分析 (ANCOVA)", CAT_PARA, [
    col("var", "數值變數（依變數）", "numeric"),
    col("group", "分組變數", "categorical"),
    cols("covariates", "共變數（連續）", "numeric"),
], "在校正共變數（例如基線值、年齡）後比較各組平均數，輸出調整後平均數 (EMM) 與迴歸斜率同質性檢定。")
def ancova(df, p):
    res = Result("共變數分析 ANCOVA")
    v, g, covs = p["var"], p["group"], [c for c in p["covariates"] if c not in (p["var"], p["group"])]
    if not covs:
        raise AnalysisError("請至少選擇一個共變數")
    sub = complete(df, [v, g] + covs, res)
    d = pd.DataFrame({"y": sub[v].astype(float), "g": group_labels(sub[g])})
    names = {"g": g}
    for i, c in enumerate(covs):
        d[f"c{i}"] = sub[c].astype(float)
        names[f"c{i}"] = c
    cterms = " + ".join(f"c{i}" for i in range(len(covs)))
    model = smf.ols(f"y ~ C(g) + {cterms}", d).fit()
    tab = sm.stats.anova_lm(model, typ=2)
    ss_res = tab.loc["Residual", "sum_sq"]
    rows = []
    for term, r in tab.iterrows():
        nm = "誤差 (Residual)" if term == "Residual" else _term_name(term, names)
        rows.append([nm, fnum(r["sum_sq"]), int(r["df"]), fnum(r.get("F")), fp(r.get("PR(>F)")),
                     fnum(r["sum_sq"] / (r["sum_sq"] + ss_res)) if term != "Residual" else ""])
    res.table("ANCOVA 表（Type II SS）", ["變異來源", "SS", "df", "F", "p", "偏 η²"], rows)
    levels = [level_str(x) for x in sorted_levels(sub[g])]
    newd = pd.DataFrame({"g": levels, **{f"c{i}": [d[f"c{i}"].mean()] * len(levels) for i in range(len(covs))}})
    pr = model.get_prediction(newd).summary_frame()
    raw_means = d.groupby("g")["y"].mean()
    res.table("調整後平均數 (Estimated Marginal Means)", ["組別", "N", "原始平均", "調整後平均", "SE", "95% CI"],
              [[lv, int((d.g == lv).sum()), fnum(raw_means[lv]), fnum(pr["mean"].iloc[i]), fnum(pr["mean_se"].iloc[i]),
                fci(pr["mean_ci_lower"].iloc[i], pr["mean_ci_upper"].iloc[i])] for i, lv in enumerate(levels)],
              note="調整後平均數為共變數固定在全體平均值時的預測值")
    full = smf.ols(f"y ~ C(g) * ({cterms})", d).fit()
    cmp = sm.stats.anova_lm(model, full)
    p_slope = cmp["Pr(>F)"].iloc[1]
    res.table("迴歸斜率同質性檢定", ["檢定", "F", "p", "說明"], [["組別 × 共變數 交互作用", fnum(cmp["F"].iloc[1]), fp(p_slope), "p < 0.05 → 各組斜率不同，ANCOVA 前提不成立"]])
    gp = tab.loc["C(g)", "PR(>F)"]
    res.say(f"校正 {'、'.join(covs)} 後，「{g}」組間差異：F = {fnum(tab.loc['C(g)', 'F'])}，{sig_text(gp)}。")
    if p_slope < 0.05:
        res.warn("迴歸斜率同質性不成立，ANCOVA 結果需謹慎解釋（可考慮加入交互作用的迴歸模型）。")
    res.plot([{"type": "bar", "x": levels, "y": pr["mean"].tolist(), "name": "調整後平均",
               "error_y": {"type": "data", "symmetric": False, "array": (pr["mean_ci_upper"] - pr["mean"]).tolist(), "arrayminus": (pr["mean"] - pr["mean_ci_lower"]).tolist()},
               "marker": {"color": P.PAL[:len(levels)], "line": {"color": "#000", "width": 1.5}}}],
             {"title": f"調整後平均數 ± 95% CI：{v}", "yaxis": {"title": v}})
    return res


@method("rm_anova", "重複量數變異數分析 (RM-ANOVA)", CAT_PARA, [
    cols("vars", "重複測量欄位（依時間順序，≥ 2 欄）", "numeric", min_count=2),
    PADJ,
], "同一受試者多個時間點的比較（寬格式：每個時間點一欄）。含 Mauchly 球形檢定、Greenhouse-Geisser / Huynh-Feldt 校正與成對事後比較。")
def rm_anova(df, p):
    res = Result("重複量數變異數分析 Repeated-measures ANOVA")
    vs = p["vars"]
    if len(vs) < 2:
        raise AnalysisError("至少需要 2 個重複測量欄位")
    sub = complete(df, vs, res)
    Y = sub[vs].astype(float).to_numpy()
    n, k = Y.shape
    if n < 3:
        raise AnalysisError("完整受試者不足")
    gm = Y.mean()
    ss_time = n * ((Y.mean(axis=0) - gm) ** 2).sum()
    ss_subj = k * ((Y.mean(axis=1) - gm) ** 2).sum()
    ss_tot = ((Y - gm) ** 2).sum()
    ss_err = ss_tot - ss_time - ss_subj
    df_t, df_e = k - 1, (k - 1) * (n - 1)
    F = (ss_time / df_t) / (ss_err / df_e)
    pv = stats.f.sf(F, df_t, df_e)
    peta = ss_time / (ss_time + ss_err)
    eps_gg, eps_hf, mauchly = 1.0, 1.0, None
    if k >= 3:
        S = np.cov(Y, rowvar=False)
        U, _, _ = np.linalg.svd(np.eye(k) - 1 / k)
        C = U[:, :k - 1].T
        T = C @ S @ C.T
        q = k - 1
        eps_gg = np.trace(T) ** 2 / (q * np.trace(T @ T))
        eps_hf = min(1.0, (n * q * eps_gg - 2) / (q * (n - 1 - q * eps_gg)))
        W = np.linalg.det(T) / (np.trace(T) / q) ** q
        chi = -(n - 1 - (2 * q ** 2 + q + 2) / (6 * q)) * np.log(max(W, 1e-300))
        dfm = q * (q + 1) / 2 - 1
        mauchly = (W, chi, dfm, stats.chi2.sf(chi, dfm))
    rows = [["時間 (Within)", fnum(ss_time), df_t, fnum(ss_time / df_t), fnum(F), fp(pv), fnum(peta)],
            ["受試者 (Subjects)", fnum(ss_subj), n - 1, fnum(ss_subj / (n - 1)), "", "", ""],
            ["誤差 (Error)", fnum(ss_err), df_e, fnum(ss_err / df_e), "", "", ""]]
    res.table("RM-ANOVA 表", ["變異來源", "SS", "df", "MS", "F", "p", "偏 η²"], rows)
    res.table("敘述統計", ["時間點", "N", "Mean", "SD", "95% CI"],
              [[c, n, fnum(Y[:, j].mean()), fnum(Y[:, j].std(ddof=1)),
                fci(Y[:, j].mean() - stats.t.ppf(.975, n - 1) * Y[:, j].std(ddof=1) / np.sqrt(n), Y[:, j].mean() + stats.t.ppf(.975, n - 1) * Y[:, j].std(ddof=1) / np.sqrt(n))]
               for j, c in enumerate(vs)])
    sph_rows = [["Greenhouse-Geisser", fnum(eps_gg), fnum(df_t * eps_gg, 2), fnum(df_e * eps_gg, 2), fp(stats.f.sf(F, df_t * eps_gg, df_e * eps_gg))],
                ["Huynh-Feldt", fnum(eps_hf), fnum(df_t * eps_hf, 2), fnum(df_e * eps_hf, 2), fp(stats.f.sf(F, df_t * eps_hf, df_e * eps_hf))]]
    res.table("球形校正", ["校正法", "ε", "df1", "df2", "校正後 p"], sph_rows,
              note=(f"Mauchly 球形檢定：W = {fnum(mauchly[0])}，χ² = {fnum(mauchly[1])}，df = {int(mauchly[2])}，{pstr(mauchly[3])}" if mauchly else "只有 2 個時間點，球形假設必然成立"))
    res.say(f"時間效應：F({df_t}, {df_e}) = {fnum(F)}，{sig_text(pv)}；偏 η² = {fnum(peta)}。")
    if mauchly and mauchly[3] < 0.05:
        res.say(f"Mauchly 檢定顯著（違反球形假設），請以 Greenhouse-Geisser 校正後 {pstr(stats.f.sf(F, df_t * eps_gg, df_e * eps_gg))} 為準。")
    pairs = list(itertools.combinations(range(k), 2))
    raw = [stats.ttest_rel(Y[:, i], Y[:, j]).pvalue for i, j in pairs]
    adj = _padjust(raw, p.get("p_adjust", "holm"))
    res.table("事後成對比較（成對 t 檢定）", ["時間 A", "時間 B", "平均差 (A − B)", "原始 p", "校正後 p"],
              [[vs[i], vs[j], fnum((Y[:, i] - Y[:, j]).mean()), fp(r), fp(q)] for (i, j), r, q in zip(pairs, raw, adj)])
    m = Y.mean(axis=0)
    ci = stats.t.ppf(.975, n - 1) * Y.std(axis=0, ddof=1) / np.sqrt(n)
    data = []
    for i in range(min(n, 80)):
        data.append({"type": "scatter", "mode": "lines", "x": vs, "y": Y[i].tolist(), "line": {"color": "rgba(150,150,150,.3)", "width": 1}, "showlegend": False, "hoverinfo": "skip"})
    data.append({"type": "scatter", "mode": "lines+markers", "x": vs, "y": m.tolist(), "name": "平均 ± 95% CI",
                 "error_y": {"type": "data", "array": ci.tolist()}, "line": {"color": "#ff2d95", "width": 4},
                 "marker": {"size": 12, "color": "#ffd400", "line": {"color": "#000", "width": 2}}})
    res.plot(data, {"title": "各時間點變化", "yaxis": {"title": "數值"}})
    return res


# ------------------------------------------------------------------ 無母數
def _mw_z(x1, x2, U1):
    n1, n2 = len(x1), len(x2)
    N = n1 + n2
    _, cnt = np.unique(np.concatenate([x1, x2]), return_counts=True)
    tie = (cnt ** 3 - cnt).sum()
    sigma = np.sqrt(n1 * n2 / 12 * ((N + 1) - tie / (N * (N - 1))))
    return (U1 - n1 * n2 / 2) / sigma if sigma > 0 else np.nan


@method("mannwhitney", "Mann-Whitney U 檢定", CAT_NONP, [
    col("var", "數值 / 等級變數", "numeric"),
    col("group", "分組變數（2 組）", "categorical"),
    ALT,
], "兩組獨立樣本的無母數比較（Wilcoxon rank-sum），不需常態假設；輸出中位數、平均等級、效果量 r 與 Hodges-Lehmann 位移估計。")
def mannwhitney(df, p):
    res = Result("Mann-Whitney U 檢定")
    v, g, alt = p["var"], p["group"], p.get("alternative", "two-sided")
    data = _groups(df, v, g, res, need_two=True)
    (l1, x1), (l2, x2) = data.items()
    r = stats.mannwhitneyu(x1, x2, alternative=alt, method="auto")
    U1 = r.statistic
    n1, n2 = len(x1), len(x2)
    z = _mw_z(x1, x2, U1)
    eff_r = abs(z) / np.sqrt(n1 + n2)
    rbc = 2 * U1 / (n1 * n2) - 1
    ranks = stats.rankdata(np.concatenate([x1, x2]))
    if n1 * n2 <= 2_000_000:
        diffs = np.subtract.outer(x1, x2).ravel()
    else:
        rng = np.random.default_rng(0)
        diffs = rng.choice(x1, 2_000_000) - rng.choice(x2, 2_000_000)
    hl = np.median(diffs)
    rows = []
    for (lab, x), rk in zip(data.items(), [ranks[:n1], ranks[n1:]]):
        q1, md, q3 = np.percentile(x, [25, 50, 75])
        rows.append([lab, len(x), fnum(md), f"{fnum(q1)} – {fnum(q3)}", fnum(rk.mean(), 2), fnum(rk.sum(), 1)])
    res.table("各組統計", ["組別", "N", "Median", "Q1 – Q3", "平均等級", "等級和"], rows)
    res.table("檢定結果", ["U", "Z", "p", "效果量 r", "Rank-biserial r", f"Hodges-Lehmann 位移 ({l1} − {l2})"],
              [[fnum(U1, 1), fnum(z), fp(r.pvalue), fnum(eff_r), fnum(rbc), fnum(hl)]],
              note="效果量 r = |Z|/√N：0.1 小 / 0.3 中 / 0.5 大")
    res.say(f"{l1} 組中位數 {fnum(np.median(x1))} vs {l2} 組 {fnum(np.median(x2))}；U = {fnum(U1, 1)}，Z = {fnum(z)}，{sig_text(r.pvalue)}；效果量 r = {fnum(eff_r)}。")
    bd, bl = P.box_fig(data, f"{v} 依 {g}", v)
    res.plot(bd, bl)
    return res


@method("wilcoxon", "Wilcoxon 符號等級檢定", CAT_NONP, [
    col("var1", "測量 1", "numeric"),
    col("var2", "測量 2（成對）；不選＝單一樣本", "numeric", required=False),
    num("mu", "單一樣本時的檢定值", 0, show_if={"var2": [""]}),
    ALT,
], "成對樣本（前後測）或單一樣本中位數的無母數檢定，是成對 t 檢定的替代方法。")
def wilcoxon(df, p):
    res = Result("Wilcoxon 符號等級檢定 Signed-rank test")
    a, b, alt = p["var1"], p.get("var2") or None, p.get("alternative", "two-sided")
    if b:
        sub = complete(df, [a, b], res)
        d = sub[a].astype(float).to_numpy() - sub[b].astype(float).to_numpy()
        lab = f"{a} − {b}"
    else:
        mu = float(p.get("mu") or 0)
        d = complete(df, [a], res)[a].astype(float).to_numpy() - mu
        lab = f"{a} − {fnum(mu)}"
    nz = d[d != 0]
    n = len(nz)
    if n < 3:
        raise AnalysisError("非零差值不足 3 筆")
    r = stats.wilcoxon(nz, alternative=alt)
    rk = stats.rankdata(np.abs(nz))
    tplus, tminus = rk[nz > 0].sum(), rk[nz < 0].sum()
    _, cnt = np.unique(np.abs(nz), return_counts=True)
    sd = np.sqrt(n * (n + 1) * (2 * n + 1) / 24 - (cnt ** 3 - cnt).sum() / 48)
    z = (tplus - n * (n + 1) / 4) / sd
    if n <= 2000:
        ii, jj = np.triu_indices(n)
        walsh = (nz[ii] + nz[jj]) / 2
    else:
        rng = np.random.default_rng(0)
        walsh = (rng.choice(nz, 1_000_000) + rng.choice(nz, 1_000_000)) / 2
    res.table("檢定結果", ["差值", "N（非零）", "零差值", "正差數", "負差數", "T+", "T−", "Z", "p", "效果量 r", "差值中位數", "Hodges-Lehmann 擬中位數"],
              [[lab, n, int((d == 0).sum()), int((nz > 0).sum()), int((nz < 0).sum()), fnum(tplus, 1), fnum(tminus, 1), fnum(z), fp(r.pvalue), fnum(abs(z) / np.sqrt(n)), fnum(np.median(d)), fnum(np.median(walsh))]])
    res.say(f"差值（{lab}）中位數 {fnum(np.median(d))}；Z = {fnum(z)}，{sig_text(r.pvalue)}；效果量 r = {fnum(abs(z) / np.sqrt(n))}。")
    hd, hl = P.hist_fig(d, f"差值分布（{lab}）", "差值", normal=False)
    res.plot(hd, hl)
    return res


@method("sign_test", "符號檢定 (Sign test)", CAT_NONP, [
    col("var1", "測量 1", "numeric"),
    col("var2", "測量 2（成對）；不選＝單一樣本", "numeric", required=False),
    num("mu", "單一樣本時的檢定值（中位數）", 0, show_if={"var2": [""]}),
], "只看差值正負號的最簡單無母數檢定，對離群值最穩健。")
def sign_test(df, p):
    res = Result("符號檢定 Sign test")
    a, b = p["var1"], p.get("var2") or None
    if b:
        sub = complete(df, [a, b], res)
        d = sub[a].astype(float).to_numpy() - sub[b].astype(float).to_numpy()
    else:
        d = complete(df, [a], res)[a].astype(float).to_numpy() - float(p.get("mu") or 0)
    M, pv = sm_sign_test(d, mu0=0)
    res.table("檢定結果", ["N", "正號", "負號", "零", "M 統計量", "p"],
              [[len(d), int((d > 0).sum()), int((d < 0).sum()), int((d == 0).sum()), fnum(M, 1), fp(pv)]])
    res.say(f"正號 {int((d > 0).sum())} 個、負號 {int((d < 0).sum())} 個，{sig_text(pv)}。")
    return res


def _dunn(data, method_name):
    labs = list(data)
    allv = np.concatenate([data[k] for k in labs])
    N = len(allv)
    ranks = stats.rankdata(allv)
    idx = np.cumsum([0] + [len(data[k]) for k in labs])
    mr = {k: ranks[idx[i]:idx[i + 1]].mean() for i, k in enumerate(labs)}
    _, cnt = np.unique(allv, return_counts=True)
    tie = (cnt ** 3 - cnt).sum() / (12 * (N - 1))
    pairs, zs, ps = [], [], []
    for a, b in itertools.combinations(labs, 2):
        se = np.sqrt((N * (N + 1) / 12 - tie) * (1 / len(data[a]) + 1 / len(data[b])))
        z = (mr[a] - mr[b]) / se
        pairs.append((a, b))
        zs.append(z)
        ps.append(2 * stats.norm.sf(abs(z)))
    adj = _padjust(ps, method_name)
    return [[a, b, fnum(mr[a] - mr[b], 2), fnum(z), fp(pr), fp(pa)] for (a, b), z, pr, pa in zip(pairs, zs, ps, adj)]


@method("kruskal", "Kruskal-Wallis H 檢定", CAT_NONP, [
    col("var", "數值 / 等級變數", "numeric"),
    col("group", "分組變數（≥ 2 組）", "categorical"),
    PADJ,
], "3 組以上獨立樣本的無母數比較（單因子 ANOVA 的替代），事後比較使用 Dunn 檢定。")
def kruskal(df, p):
    res = Result("Kruskal-Wallis H 檢定")
    v, g = p["var"], p["group"]
    data = _groups(df, v, g, res)
    H, pv = stats.kruskal(*data.values())
    N, k = sum(len(x) for x in data.values()), len(data)
    eps2 = H / (N - 1)
    allv = np.concatenate(list(data.values()))
    ranks = stats.rankdata(allv)
    idx = np.cumsum([0] + [len(x) for x in data.values()])
    rows = []
    for i, (lab, x) in enumerate(data.items()):
        q1, md, q3 = np.percentile(x, [25, 50, 75])
        rows.append([lab, len(x), fnum(md), f"{fnum(q1)} – {fnum(q3)}", fnum(ranks[idx[i]:idx[i + 1]].mean(), 2)])
    res.table("各組統計", ["組別", "N", "Median", "Q1 – Q3", "平均等級"], rows)
    res.table("檢定結果", ["H", "df", "p", "ε²（效果量）"], [[fnum(H), k - 1, fp(pv), fnum(eps2)]], note="ε²：0.01 小 / 0.08 中 / 0.26 大")
    res.table(f"事後比較：Dunn 檢定（{p.get('p_adjust', 'holm')} 校正）", ["組 A", "組 B", "平均等級差", "Z", "原始 p", "校正後 p"], _dunn(data, p.get("p_adjust", "holm")))
    res.say(f"H({k - 1}) = {fnum(H)}，{sig_text(pv)}；ε² = {fnum(eps2)}。" + ("可參考 Dunn 事後比較找出差異組別。" if pv < 0.05 else ""))
    bd, bl = P.box_fig(data, f"{v} 依 {g}", v)
    res.plot(bd, bl)
    return res


@method("friedman", "Friedman 檢定", CAT_NONP, [
    cols("vars", "重複測量欄位（≥ 3 欄）", "numeric", min_count=3),
    PADJ,
], "同一受試者 3 次以上測量的無母數比較（重複量數 ANOVA 的替代），含 Kendall's W 與成對 Wilcoxon 事後比較。")
def friedman(df, p):
    res = Result("Friedman 檢定")
    vs = p["vars"]
    if len(vs) < 3:
        raise AnalysisError("Friedman 檢定至少需要 3 個欄位（2 個請用 Wilcoxon）")
    sub = complete(df, vs, res)
    Y = sub[vs].astype(float).to_numpy()
    n, k = Y.shape
    chi, pv = stats.friedmanchisquare(*[Y[:, j] for j in range(k)])
    W = chi / (n * (k - 1))
    rk = np.apply_along_axis(stats.rankdata, 1, Y)
    res.table("各時間點", ["欄位", "N", "Median", "Q1 – Q3", "平均等級"],
              [[c, n, fnum(np.median(Y[:, j])), f"{fnum(np.percentile(Y[:, j], 25))} – {fnum(np.percentile(Y[:, j], 75))}", fnum(rk[:, j].mean(), 2)] for j, c in enumerate(vs)])
    res.table("檢定結果", ["χ²", "df", "p", "Kendall's W"], [[fnum(chi), k - 1, fp(pv), fnum(W)]], note="Kendall's W：0.1 小 / 0.3 中 / 0.5 大")
    pairs = list(itertools.combinations(range(k), 2))
    raw = []
    for i, j in pairs:
        try:
            raw.append(stats.wilcoxon(Y[:, i], Y[:, j]).pvalue)
        except ValueError:
            raw.append(1.0)
    adj = _padjust(raw, p.get("p_adjust", "holm"))
    res.table("事後比較：成對 Wilcoxon", ["A", "B", "差值中位數 (A − B)", "原始 p", "校正後 p"],
              [[vs[i], vs[j], fnum(np.median(Y[:, i] - Y[:, j])), fp(r), fp(q)] for (i, j), r, q in zip(pairs, raw, adj)])
    res.say(f"χ²({k - 1}) = {fnum(chi)}，{sig_text(pv)}；Kendall's W = {fnum(W)}。")
    bd, bl = P.box_fig({c: Y[:, j] for j, c in enumerate(vs)}, "各時間點分布", "數值")
    res.plot(bd, bl)
    return res
