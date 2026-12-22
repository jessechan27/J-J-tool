"""類別資料：卡方 / Fisher、McNemar、Cochran's Q、二項式比例檢定。"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.contingency_tables import cochrans_q, mcnemar as sm_mcnemar
from statsmodels.stats.multitest import multipletests

from ..core import AnalysisError, Result, binary_event, complete, fci, fisher_rxc, fnum, fp, group_labels, level_str, sig_text, sorted_levels
from . import plots as P
from .registry import ALT, CAT_CATE, col, cols, flag, level, method, num


def _ct(sub, r, c):
    rl = [level_str(x) for x in sorted_levels(sub[r])]
    cl = [level_str(x) for x in sorted_levels(sub[c])]
    return pd.crosstab(group_labels(sub[r]), group_labels(sub[c])).reindex(index=rl, columns=cl, fill_value=0)


@method("chisq", "卡方檢定 / Fisher 精確檢定", CAT_CATE, [
    col("row", "列變數（例：暴露 / 組別）", "categorical"),
    col("col", "欄變數（例：結果）", "categorical"),
    flag("yates", "2×2 表使用 Yates 連續性校正", True),
], "兩個類別變數的獨立性檢定。輸出觀察值與期望值、Pearson χ²、概似比 G²、Fisher 精確檢定、Cramér's V、標準化殘差；2×2 表另給勝算比 OR 與相對風險 RR。")
def chisq(df, p):
    res = Result("卡方檢定 Chi-square / Fisher's exact")
    r, c = p["row"], p["col"]
    if r == c:
        raise AnalysisError("列變數與欄變數不能相同")
    sub = complete(df, [r, c], res)
    ct = _ct(sub, r, c)
    if ct.shape[0] < 2 or ct.shape[1] < 2:
        raise AnalysisError("兩個變數都至少需要 2 個類別")
    N = int(ct.values.sum())
    is22 = ct.shape == (2, 2)
    chi2, pv, dof, exp = stats.chi2_contingency(ct, correction=bool(p.get("yates", True)) and is22)
    chi2_nc, pv_nc, _, _ = stats.chi2_contingency(ct, correction=False)
    g2, pg2, _, _ = stats.chi2_contingency(ct, correction=False, lambda_="log-likelihood")
    fisher_p, fisher_note = None, ""
    if is22:
        fisher_p = stats.fisher_exact(ct.values)[1]
    elif N <= 300:
        try:
            fisher_p = fisher_rxc(ct.values)
        except Exception:  # noqa: BLE001
            fisher_note = "（r×c Fisher 計算失敗）"
    else:
        fisher_note = "（N > 300，r×c Fisher 不計算）"
    cv = np.sqrt(chi2_nc / (N * (min(ct.shape) - 1)))
    low = (exp < 5).mean() * 100
    rows = []
    for i, L in enumerate(ct.index):
        tot = ct.loc[L].sum()
        rows.append([L] + [f"{int(ct.loc[L, C])} ({100 * ct.loc[L, C] / tot:.1f}%)" if tot else "0" for C in ct.columns] + [int(tot)])
    rows.append(["合計"] + [int(ct[C].sum()) for C in ct.columns] + [N])
    res.table(f"列聯表：{r} × {c}（列百分比）", [f"{r} \\ {c}"] + list(ct.columns) + ["合計"], rows)
    res.table("期望次數", [f"{r} \\ {c}"] + list(ct.columns), [[L] + [fnum(exp[i, j], 2) for j in range(ct.shape[1])] for i, L in enumerate(ct.index)],
              note=f"期望次數 < 5 的格子佔 {low:.0f}%（> 20% 時卡方近似不可靠，請看 Fisher 精確檢定）")
    trows = [["Pearson χ²" + ("（Yates 校正）" if is22 and p.get("yates", True) else ""), fnum(chi2), dof, fp(pv)],
             ["Pearson χ²（未校正）", fnum(chi2_nc), dof, fp(pv_nc)],
             ["概似比 G²", fnum(g2), dof, fp(pg2)],
             ["Fisher 精確檢定" + fisher_note, "", "", fp(fisher_p) if fisher_p is not None else "—"],
             ["Cramér's V" + ("（= |φ|）" if is22 else ""), fnum(cv), "", ""]]
    res.table("檢定結果", ["檢定", "統計量", "df", "p"], trows, note="Cramér's V：0.1 小 / 0.3 中 / 0.5 大")
    rs, cs = ct.sum(axis=1).to_numpy(), ct.sum(axis=0).to_numpy()
    adj = (ct.values - exp) / np.sqrt(exp * np.outer(1 - rs / N, 1 - cs / N))
    res.table("調整後標準化殘差", [f"{r} \\ {c}"] + list(ct.columns), [[L] + [fnum(adj[i, j], 2) for j in range(ct.shape[1])] for i, L in enumerate(ct.index)],
              note="|殘差| > 1.96 表示該格明顯多於（正）或少於（負）期望")
    if is22:
        a, b, c_, d = ct.values.ravel().astype(float)
        if 0 in (a, b, c_, d):
            a, b, c_, d = a + .5, b + .5, c_ + .5, d + .5
            res.warn("2×2 表有 0 的格子，OR / RR 已加 0.5 校正（Haldane）。")
        OR = a * d / (b * c_)
        se = np.sqrt(1 / a + 1 / b + 1 / c_ + 1 / d)
        r1, r2 = a / (a + b), c_ / (c_ + d)
        RR = r1 / r2
        se_rr = np.sqrt(1 / a - 1 / (a + b) + 1 / c_ - 1 / (c_ + d))
        res.table("效果量（2×2）", ["指標", "估計值", "95% CI", "定義"], [
            ["勝算比 OR", fnum(OR), fci(np.exp(np.log(OR) - 1.96 * se), np.exp(np.log(OR) + 1.96 * se)), f"({ct.index[0]} vs {ct.index[1]})，事件＝{c}={ct.columns[0]}"],
            ["相對風險 RR", fnum(RR), fci(np.exp(np.log(RR) - 1.96 * se_rr), np.exp(np.log(RR) + 1.96 * se_rr)), f"P({ct.columns[0]}|{ct.index[0]}) / P({ct.columns[0]}|{ct.index[1]})"],
            ["風險差 RD", fnum(r1 - r2), fci(r1 - r2 - 1.96 * np.sqrt(r1 * (1 - r1) / (a + b) + r2 * (1 - r2) / (c_ + d)), r1 - r2 + 1.96 * np.sqrt(r1 * (1 - r1) / (a + b) + r2 * (1 - r2) / (c_ + d))), ""],
        ])
    use_fisher = low > 20 and fisher_p is not None
    main_p = fisher_p if use_fisher else pv
    res.say(f"{'期望值偏小，採 Fisher 精確檢定' if use_fisher else f'χ²({dof}) = {fnum(chi2)}'}：{sig_text(main_p)}；Cramér's V = {fnum(cv)}。")
    if low > 20 and fisher_p is None:
        res.warn("超過 20% 格子期望次數 < 5，卡方結果可能不可靠，可考慮合併類別。")
    pct = ct.div(ct.sum(axis=1), axis=0) * 100
    data = [{"type": "bar", "name": f"{c} = {C}", "x": list(ct.index), "y": pct[C].round(1).tolist(), "text": [f"{v:.1f}%" for v in pct[C]],
             "textposition": "inside", "marker": {"color": P.color(j), "line": {"color": "#000", "width": 1}}} for j, C in enumerate(ct.columns)]
    res.plot(data, {"title": f"{c} 在各 {r} 的分布 (%)", "barmode": "stack", "yaxis": {"title": "%", "range": [0, 100]}, "xaxis": {"title": r}})
    return res


@method("mcnemar", "McNemar 檢定", CAT_CATE, [
    col("var1", "測量 1（二元，例：治療前）", "binary"),
    col("var2", "測量 2（二元，例：治療後）", "binary"),
], "同一受試者兩次二元結果（前後、兩種檢驗）是否改變的成對比較。不一致格數 < 25 時自動使用精確二項檢定。")
def mcnemar(df, p):
    res = Result("McNemar 檢定")
    a, b = p["var1"], p["var2"]
    sub = complete(df, [a, b], res)
    la, lb = [level_str(x) for x in sorted_levels(sub[a])], [level_str(x) for x in sorted_levels(sub[b])]
    if len(la) != 2 or len(lb) != 2:
        raise AnalysisError("兩個變數都必須是二元（剛好 2 個類別）")
    ct = pd.crosstab(group_labels(sub[a]), group_labels(sub[b])).reindex(index=la, columns=lb, fill_value=0)
    t = ct.values
    disc = t[0, 1] + t[1, 0]
    exact = disc < 25
    r = sm_mcnemar(t, exact=exact, correction=True)
    res.table(f"成對列聯表：{a} × {b}", [f"{a} \\ {b}"] + lb + ["合計"],
              [[L] + [int(x) for x in t[i]] + [int(t[i].sum())] for i, L in enumerate(la)] + [["合計"] + [int(x) for x in t.sum(0)] + [int(t.sum())]])
    n = t.sum()
    p1, p2 = t[1].sum() / n, t[:, 1].sum() / n
    res.table("檢定結果", ["方法", "統計量", "p", f"{a}={la[1]} 比例", f"{b}={lb[1]} 比例", "不一致對數"],
              [["精確二項檢定" if exact else "χ²（連續性校正）", fnum(r.statistic), fp(r.pvalue), f"{100 * p1:.1f}%", f"{100 * p2:.1f}%", int(disc)]])
    res.say(f"兩次測量的陽性比例 {100 * p1:.1f}% → {100 * p2:.1f}%，{sig_text(r.pvalue)}。")
    return res


@method("cochran_q", "Cochran's Q 檢定", CAT_CATE, [
    cols("vars", "二元測量欄位（≥ 3 欄）", "binary", min_count=3),
], "同一受試者 3 次以上二元結果（例：多個時間點是否有症狀）的比較，McNemar 的推廣；事後比較使用成對 McNemar（Holm 校正）。")
def cochran(df, p):
    res = Result("Cochran's Q 檢定")
    vs = p["vars"]
    if len(vs) < 3:
        raise AnalysisError("至少需要 3 個二元欄位")
    sub = complete(df, vs, res)
    X = np.column_stack([binary_event(sub[v], None, v)[0].to_numpy() for v in vs])
    r = cochrans_q(X)
    res.table("各欄位陽性比例", ["欄位", "N", "陽性數", "比例"], [[v, len(X), int(X[:, j].sum()), f"{100 * X[:, j].mean():.1f}%"] for j, v in enumerate(vs)])
    res.table("檢定結果", ["Q", "df", "p"], [[fnum(r.statistic), int(r.df), fp(r.pvalue)]])
    pairs = list(itertools.combinations(range(len(vs)), 2))
    raw = []
    for i, j in pairs:
        t = pd.crosstab(X[:, i], X[:, j]).reindex(index=[0, 1], columns=[0, 1], fill_value=0).values
        raw.append(sm_mcnemar(t, exact=(t[0, 1] + t[1, 0]) < 25).pvalue)
    adj = multipletests(raw, method="holm")[1]
    res.table("事後比較：成對 McNemar（Holm）", ["A", "B", "原始 p", "校正後 p"], [[vs[i], vs[j], fp(a), fp(b)] for (i, j), a, b in zip(pairs, raw, adj)])
    res.say(f"Q({int(r.df)}) = {fnum(r.statistic)}，{sig_text(r.pvalue)}。")
    res.plot([{"type": "bar", "x": vs, "y": (X.mean(0) * 100).round(1).tolist(), "marker": {"color": P.PAL[:len(vs)], "line": {"color": "#000", "width": 1}}}],
             {"title": "各欄位陽性比例 (%)", "yaxis": {"title": "%", "range": [0, 100]}})
    return res


@method("binomial", "單一比例檢定（二項式）", CAT_CATE, [
    col("var", "類別變數", "categorical"),
    level("positive", "要檢定的類別（事件）", "var"),
    num("p0", "檢定比例 p₀", 0.5, min=0, max=1, step=0.01),
    ALT,
], "檢定某類別的比例是否等於指定值（例：盛行率是否為 10%），提供精確二項檢定與 Wilson / Clopper-Pearson 信賴區間。")
def binomial(df, p):
    res = Result("單一比例檢定 Binomial test")
    v, p0, alt = p["var"], float(p.get("p0") if p.get("p0") is not None else 0.5), p.get("alternative", "two-sided")
    if not 0 < p0 < 1:
        raise AnalysisError("p₀ 必須介於 0 與 1 之間")
    s = complete(df, [v], res)[v]
    labs = group_labels(s)
    pos = p.get("positive") or level_str(sorted_levels(s)[-1])
    k, n = int((labs == pos).sum()), len(labs)
    r = stats.binomtest(k, n, p0, alternative=alt)
    w = r.proportion_ci(0.95, method="wilson")
    e = r.proportion_ci(0.95, method="exact")
    res.table("檢定結果", ["事件", "k", "n", "觀察比例", "Wilson 95% CI", "Clopper-Pearson 95% CI", "p₀", "p"],
              [[f"{v} = {pos}", k, n, f"{100 * k / n:.2f}%", fci(w.low, w.high, 4), fci(e.low, e.high, 4), p0, fp(r.pvalue)]])
    res.say(f"「{v} = {pos}」比例 {100 * k / n:.1f}%（{k}/{n}），與 p₀ = {p0} 比較：{sig_text(r.pvalue)}。")
    return res
