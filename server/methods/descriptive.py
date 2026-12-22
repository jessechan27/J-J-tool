"""描述統計、Table 1、常態性檢定。"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.diagnostic import lilliefors

from ..core import fisher_rxc, Result, AnalysisError, fnum, fp, group_labels, need_cols, sorted_levels, level_str
from . import plots as P
from .registry import CAT_DESC, method, col, cols, sel, flag


def _is_cont(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and s.nunique() > 5


def _desc_row(x: np.ndarray) -> list:
    x = x[~np.isnan(x)]
    n = len(x)
    if n == 0:
        return [0] + [None] * 10
    m, sd = x.mean(), x.std(ddof=1) if n > 1 else np.nan
    se = sd / np.sqrt(n) if n > 1 else np.nan
    tq = stats.t.ppf(0.975, n - 1) if n > 1 else np.nan
    q1, med, q3 = np.percentile(x, [25, 50, 75])
    return [n, fnum(m), fnum(sd), fnum(se), f"{fnum(m - tq * se)} – {fnum(m + tq * se)}" if n > 1 else "—",
            fnum(med), f"{fnum(q1)} – {fnum(q3)}", f"{fnum(x.min())} – {fnum(x.max())}",
            fnum(stats.skew(x, bias=False)) if n > 2 else None, fnum(stats.kurtosis(x, bias=False)) if n > 3 else None,
            fnum(100 * sd / m, 1) if m != 0 and n > 1 else None]


@method("descriptive", "描述統計", CAT_DESC, [
    cols("vars", "變數（可多選）", "any"),
    col("group", "分組變數（選填）", "categorical", required=False),
], "連續變數：平均數、標準差、標準誤、95% 信賴區間、中位數、四分位距、偏態、峰態；類別變數：次數與百分比。")
def descriptive(df: pd.DataFrame, p: dict) -> Result:
    res = Result("描述統計 Descriptive Statistics")
    vs, g = p["vars"], p.get("group") or None
    need_cols(df, vs + ([g] if g else []))
    cont = [v for v in vs if _is_cont(df[v])]
    cate = [v for v in vs if v not in cont]
    glabs = group_labels(df[g]) if g else None
    levels = [level_str(x) for x in sorted_levels(df[g])] if g else []
    if cont:
        rows = []
        for v in cont:
            x = df[v].astype(float)
            rows.append([v, "全體", *_desc_row(x.to_numpy()), int(x.isna().sum())])
            for lv in levels:
                xs = x[glabs == lv]
                rows.append([v, lv, *_desc_row(xs.to_numpy()), int(xs.isna().sum())])
        res.table("連續變數", ["變數", "組別", "N", "Mean", "SD", "SE", "95% CI", "Median", "Q1 – Q3", "Min – Max", "偏態", "峰態", "CV%", "缺失"], rows)
        for v in cont[:6]:
            if g:
                data, lay = P.box_fig({lv: df[v][glabs == lv].dropna().astype(float).to_numpy() for lv in levels}, f"{v} 依 {g}", v)
            else:
                data, lay = P.hist_fig(df[v].dropna().astype(float).to_numpy(), f"{v} 分布", v)
            res.plot(data, lay)
    if cate:
        rows = []
        for v in cate:
            s = df[v]
            lv_v = sorted_levels(s)
            labs = group_labels(s)
            nn = s.notna().sum()
            for L in lv_v:
                L = level_str(L)
                cnt = int((labs == L).sum())
                row = [v, L, f"{cnt} ({100 * cnt / nn:.1f}%)" if nn else "0"]
                for gl in levels:
                    mask = (glabs == gl) & s.notna()
                    c2 = int(((labs == L) & mask).sum())
                    row.append(f"{c2} ({100 * c2 / mask.sum():.1f}%)" if mask.sum() else "0")
                rows.append(row)
            if s.isna().any():
                rows.append([v, "（缺失）", str(int(s.isna().sum()))] + [str(int((s.isna() & (glabs == gl)).sum())) for gl in levels])
        res.table("類別變數 n (%)", ["變數", "類別", "全體"] + levels, rows, note="百分比以該欄非缺失人數為分母")
        for v in cate[:4]:
            vc = group_labels(df[v]).value_counts()
            if g:
                ct = pd.crosstab(group_labels(df[v]), glabs)
                data = [{"type": "bar", "name": str(c), "x": [str(i) for i in ct.index], "y": ct[c].tolist(),
                         "marker": {"color": P.color(i), "line": {"color": "#000", "width": 1}}} for i, c in enumerate(ct.columns)]
                res.plot(data, {"title": f"{v} 依 {g}", "barmode": "group", "yaxis": {"title": "人數"}})
            else:
                res.plot([{"type": "bar", "x": [str(i) for i in vc.index], "y": vc.values.tolist(),
                           "marker": {"color": P.PAL[:len(vc)], "line": {"color": "#000", "width": 1}}}],
                         {"title": f"{v} 次數分布", "yaxis": {"title": "人數"}})
    res.say(f"共分析 {len(cont)} 個連續變數、{len(cate)} 個類別變數" + (f"，依「{g}」分為 {len(levels)} 組。" if g else "。"))
    return res


def _is_normal(groups: list[np.ndarray]) -> bool:
    for x in groups:
        if len(x) < 3:
            continue
        if len(x) > 5000:
            if abs(stats.skew(x)) > 1:
                return False
            continue
        if stats.shapiro(x).pvalue < 0.05 and not (len(x) > 200 and abs(stats.skew(x)) < 0.5):
            return False
    return True


@method("table1", "Table 1 基本特性表", CAT_DESC, [
    col("group", "分組變數", "categorical"),
    cols("vars", "要列入的變數", "any"),
    sel("normality", "連續變數呈現方式", [["auto", "自動判斷（常態→Mean±SD，非常態→Median[IQR]）"], ["normal", "全部 Mean ± SD"], ["nonnormal", "全部 Median [Q1, Q3]"]]),
], "臨床論文常見的 Table 1：自動依變數型態選擇檢定（t 檢定 / ANOVA / Mann-Whitney / Kruskal-Wallis / 卡方 / Fisher），並計算標準化平均差 SMD。")
def table1(df: pd.DataFrame, p: dict) -> Result:
    res = Result("Table 1 ─ 研究對象基本特性")
    g, vs, mode = p["group"], [v for v in p["vars"] if v != p["group"]], p.get("normality", "auto")
    need_cols(df, vs + [g])
    sub = df[df[g].notna()]
    if df[g].isna().any():
        res.warn(f"分組變數「{g}」有 {int(df[g].isna().sum())} 筆缺失，已排除。")
    glabs = group_labels(sub[g])
    levels = [level_str(x) for x in sorted_levels(sub[g])]
    if len(levels) < 2:
        raise AnalysisError("分組變數至少需要 2 組")
    two = len(levels) == 2
    header = ["變數", f"全體 (n={len(sub)})"] + [f"{lv} (n={int((glabs == lv).sum())})" for lv in levels] + ["p 值", "檢定"] + (["SMD"] if two else [])
    rows = []
    sig_vars = []
    for v in vs:
        s = sub[v]
        miss = int(s.isna().sum())
        vlab = v + (f"（缺失 {miss}）" if miss else "")
        if _is_cont(s):
            x = s.astype(float)
            grp = [x[glabs == lv].dropna().to_numpy() for lv in levels]
            if any(len(a) < 2 for a in grp):
                rows.append([vlab, "樣本不足"] + [""] * (len(header) - 2))
                continue
            normal = mode == "normal" or (mode == "auto" and _is_normal(grp))

            def fmt(a):
                if normal:
                    return f"{a.mean():.2f} ± {a.std(ddof=1):.2f}"
                q1, md, q3 = np.percentile(a, [25, 50, 75])
                return f"{md:.2f} [{q1:.2f}, {q3:.2f}]"
            if normal:
                if two:
                    pv = stats.ttest_ind(grp[0], grp[1], equal_var=False).pvalue
                    tn = "Welch t"
                else:
                    pv = stats.f_oneway(*grp).pvalue
                    tn = "ANOVA"
            else:
                if two:
                    pv = stats.mannwhitneyu(grp[0], grp[1]).pvalue
                    tn = "Mann-Whitney"
                else:
                    pv = stats.kruskal(*grp).pvalue
                    tn = "Kruskal-Wallis"
            if pv < 0.05:
                sig_vars.append(v)
            row = [vlab + ("，mean ± SD" if normal else "，median [IQR]"), fmt(x.dropna().to_numpy())] + [fmt(a) for a in grp] + [fp(pv), tn]
            if two:
                sp = np.sqrt((grp[0].var(ddof=1) + grp[1].var(ddof=1)) / 2)
                row.append(fnum(abs(grp[0].mean() - grp[1].mean()) / sp, 3) if sp > 0 else "—")
            rows.append(row)
        else:
            s2 = s.dropna()
            labs = group_labels(s2)
            gl2 = glabs[s2.index]
            ct = pd.crosstab(labs, gl2).reindex(columns=levels, fill_value=0)
            if ct.shape[0] < 2:
                rows.append([vlab, "只有一個類別"] + [""] * (len(header) - 2))
                continue
            chi2, pv, dof, exp = stats.chi2_contingency(ct, correction=False)
            tn = "卡方"
            if (exp < 5).any():
                if ct.shape == (2, 2):
                    pv = stats.fisher_exact(ct.values)[1]
                    tn = "Fisher"
                elif ct.values.sum() <= 300:
                    try:
                        pv = fisher_rxc(ct.values)
                        tn = "Fisher (r×c)"
                    except Exception:  # noqa: BLE001
                        tn = "卡方*"
                else:
                    tn = "卡方*"
            if pv < 0.05:
                sig_vars.append(v)
            smd = ""
            if two and ct.shape[0] == 2:
                p1 = ct.iloc[1, 0] / ct.iloc[:, 0].sum() if ct.iloc[:, 0].sum() else 0
                p2 = ct.iloc[1, 1] / ct.iloc[:, 1].sum() if ct.iloc[:, 1].sum() else 0
                den = np.sqrt((p1 * (1 - p1) + p2 * (1 - p2)) / 2)
                smd = fnum(abs(p1 - p2) / den, 3) if den > 0 else "—"
            rows.append([vlab + "，n (%)", "", *[""] * len(levels), fp(pv), tn] + ([smd] if two else []))
            tot = ct.sum(axis=1)
            for L in ct.index:
                rows.append([f"　　{L}", f"{int(tot[L])} ({100 * tot[L] / tot.sum():.1f}%)"] +
                            [f"{int(ct.loc[L, lv])} ({100 * ct.loc[L, lv] / max(ct[lv].sum(), 1):.1f}%)" for lv in levels] +
                            ["", ""] + ([""] if two else []))
    res.table("Table 1", header, rows,
              note="連續變數：常態以 Mean ± SD 與 Welch t / ANOVA，非常態以 Median [Q1, Q3] 與 Mann-Whitney / Kruskal-Wallis；類別變數：卡方檢定，期望值 < 5 時改用 Fisher 精確檢定（* 表示期望值 < 5 但樣本過大未做精確檢定）。SMD > 0.1 通常視為組間不平衡。")
    sig = sig_vars
    res.say(f"依「{g}」分 {len(levels)} 組比較 {len(vs)} 個變數。" + (f"組間有顯著差異（p < 0.05）的變數：{'、'.join(sig)}。" if sig else "各變數組間皆無顯著差異。"))
    return res


@method("normality", "常態性檢定", CAT_DESC, [
    cols("vars", "數值變數", "numeric"),
    col("group", "分組變數（選填）", "categorical", required=False),
], "Shapiro-Wilk、Kolmogorov-Smirnov (Lilliefors)、Anderson-Darling、D'Agostino K² 四種檢定，搭配 Q-Q 圖與直方圖判斷資料是否符合常態分布，作為選擇有母數或無母數方法的依據。")
def normality(df: pd.DataFrame, p: dict) -> Result:
    res = Result("常態性檢定 Normality Tests")
    vs, g = p["vars"], p.get("group") or None
    need_cols(df, vs + ([g] if g else []))
    rows = []
    verdicts = []
    for v in vs:
        x_all = df[v].astype(float)
        sets = {"全體": x_all.dropna().to_numpy()}
        if g:
            glabs = group_labels(df[g])
            sets = {lv: x_all[glabs == lv].dropna().to_numpy() for lv in [level_str(a) for a in sorted_levels(df[g])]}
        for lab, x in sets.items():
            n = len(x)
            if n < 3:
                rows.append([v, lab, n] + [None] * 10 + ["樣本不足"])
                continue
            sw = stats.shapiro(x) if n <= 5000 else None
            try:
                ks_d, ks_p = lilliefors(x, dist="norm")
            except Exception:  # noqa: BLE001
                ks_d, ks_p = np.nan, np.nan
            ad = stats.anderson(x, dist="norm")
            ad_crit = ad.critical_values[list(ad.significance_level).index(5.0)]
            dag = stats.normaltest(x) if n >= 8 else None
            ref_p = sw.pvalue if sw is not None else ks_p
            ok = ref_p >= 0.05
            concl = "符合常態 ✔" if ok else "不符合常態 ✘"
            if not ok and n > 200 and abs(stats.skew(x)) < 0.5:
                concl = "檢定顯著但偏態小（大樣本），可視為近似常態"
            verdicts.append((v, lab, ok))
            rows.append([v, lab, n, fnum(stats.skew(x)), fnum(stats.kurtosis(x)),
                         fnum(sw.statistic, 4) if sw else None, fp(sw.pvalue) if sw else None,
                         fnum(ks_d, 4), fp(ks_p), fnum(ad.statistic), fnum(ad_crit),
                         fnum(dag.statistic) if dag else None, fp(dag.pvalue) if dag else None, concl])
    res.table("常態性檢定結果", ["變數", "組別", "N", "偏態", "超額峰態", "Shapiro W", "SW p", "K-S (Lilliefors) D", "K-S p",
                                "Anderson A²", "A² 臨界值(5%)", "D'Agostino K²", "K² p", "判讀"], rows,
              note="判讀以 Shapiro-Wilk 為主（n > 5000 改用 K-S）。Anderson-Darling：A² 大於臨界值表示拒絕常態。樣本很大時微小偏離也會顯著，請同時參考 Q-Q 圖。")
    bad = [f"{v}" + (f"（{lab}）" if g else "") for v, lab, ok in verdicts if not ok]
    res.say("所有變數皆符合常態，可使用有母數方法（t 檢定、ANOVA、Pearson 相關）。" if not bad else
            f"不符合常態：{'、'.join(bad)}。建議改用無母數方法（Mann-Whitney、Wilcoxon、Kruskal-Wallis、Spearman）或進行資料轉換（如 log）。")
    for v in vs[:6]:
        x_all = df[v].astype(float)
        if g:
            glabs = group_labels(df[g])
            series = {lv: x_all[glabs == lv].dropna().to_numpy() for lv in [level_str(a) for a in sorted_levels(df[g])]}
        else:
            series = {v: x_all.dropna().to_numpy()}
        data, lay = P.qq_fig(series, f"Q-Q 圖：{v}")
        res.plot(data, lay)
        data, lay = P.hist_fig(x_all.dropna().to_numpy(), f"直方圖＋常態曲線：{v}", v)
        res.plot(data, lay)
    return res
