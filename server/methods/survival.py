"""存活分析：Kaplan-Meier（log-rank）與 Cox 比例風險迴歸。"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from lifelines import CoxPHFitter, KaplanMeierFitter
from lifelines.statistics import multivariate_logrank_test, pairwise_logrank_test, proportional_hazard_test
from lifelines.utils import median_survival_times
from statsmodels.stats.multitest import multipletests

from ..core import AnalysisError, Result, binary_event, complete, fci, fnum, fp, group_labels, level_str, parse_number_list, sig_text, sorted_levels
from . import plots as P
from .registry import CAT_SURV, col, cols, flag, level, method, sel, text
from .regression import design

warnings.filterwarnings("ignore", module="lifelines")


def _prep(df, p, extra, res):
    t, e = p["time"], p["event"]
    sub = complete(df, [t, e] + extra, res)
    T = sub[t].astype(float)
    if (T < 0).any():
        raise AnalysisError("追蹤時間不可為負值")
    E, pos = binary_event(sub[e], p.get("event_level"), e)
    if E.sum() == 0:
        raise AnalysisError("沒有任何事件發生，無法進行存活分析")
    return sub, T, E, pos


def _nice_ticks(tmax, n=6):
    if tmax <= 0:
        return [0]
    raw = tmax / (n - 1)
    mag = 10 ** np.floor(np.log10(raw))
    step = min([1, 2, 2.5, 5, 10], key=lambda s: abs(s * mag - raw)) * mag
    ticks = np.arange(0, tmax + step * 0.01, step)
    return [float(x) for x in ticks]


# KM 圖上的文字一律英文（結果表格與說明維持中文）
_UNIT_EN = {"月": "months", "個月": "months", "年": "years", "天": "days", "日": "days", "週": "weeks", "周": "weeks",
            "小時": "hours", "時": "hours", "分鐘": "minutes"}


def _unit_en(unit: str) -> str:
    u = (unit or "").strip()
    return _UNIT_EN.get(u, u)


def _label_en(lv: str) -> str:
    """圖上顯示用：切分產生的「低 (≤ c) / 高 (> c)」改成 Low / High；其他組名照原樣（可在前端改）。"""
    s = str(lv)
    for zh, en in (("低 (", "Low ("), ("高 (", "High (")):
        if s.startswith(zh):
            return en + s[len(zh):]
    return s


def _p_en(name: str, p) -> str:
    s = str(fp(p))
    return f"{name} p {s[0]} {s[1:]}" if s[:1] in "<>" else f"{name} p = {s}"


def _ci_at(ci_df, t):
    sub = ci_df[ci_df.index <= t]
    if len(sub) == 0:
        return 1.0, 1.0
    row = sub.iloc[-1]
    return float(row.iloc[0]), float(row.iloc[1])


@method("km", "Kaplan-Meier 存活曲線 + Log-rank", CAT_SURV, [
    col("time", "追蹤時間", "numeric"),
    col("event", "事件狀態（1 = 發生事件 / 死亡，0 = 設限）", "binary"),
    level("event_level", "哪個值代表「事件發生」", "event"),
    col("group", "分組變數（選填）", "categorical", required=False),
    sel("weighting", "組間檢定", [["logrank", "Log-rank（標準）"], ["wilcoxon", "Gehan-Breslow-Wilcoxon（重視早期差異）"], ["tarone-ware", "Tarone-Ware"], ["peto", "Peto-Peto"]]),
    text("timepoints", "估計特定時間點存活率（以逗號分隔）", "", placeholder="例如：12, 36, 60"),
    flag("show_ci", "顯示 95% 信賴帶", True),
    text("unit", "時間單位（圖表顯示用）", "月"),
], "繪製 Kaplan-Meier 存活曲線（含設限標記與 Number at risk 表），計算中位存活時間與 95% CI、特定時間點存活率、Log-rank 組間比較（多組含兩兩比較）與單變量風險比 HR。")
def km(df, p):
    res = Result("Kaplan-Meier 存活分析")
    g = p.get("group") or None
    sub, T, E, pos = _prep(df, p, [g] if g else [], res)
    unit = p.get("unit") or ""
    labs = group_labels(sub[g]) if g else pd.Series("全體", index=sub.index)
    levels = [level_str(x) for x in sorted_levels(sub[g])] if g else ["全體"]
    levels = [lv for lv in levels if (labs == lv).any()]
    tps = parse_number_list(p.get("timepoints"))
    ticks = _nice_ticks(float(T.max()))
    traces, risk_traces, summ_rows, tp_rows, risk_rows = [], [], [], [], []
    km_groups = []  # 前端「自訂樣式」用：各組的圖上名稱與人數
    k = len(levels)
    for i, lv in enumerate(levels):
        m = labs == lv
        lab_en = _label_en(lv) if g else "All"
        km_groups.append({"label": lab_en, "n": int(m.sum())})
        kmf = KaplanMeierFitter().fit(T[m], E[m], label=str(lv))
        sf = kmf.survival_function_
        ci = kmf.confidence_interval_survival_function_
        med = kmf.median_survival_time_
        try:
            mci = median_survival_times(kmf.confidence_interval_)
            mlo, mhi = float(mci.iloc[0, 0]), float(mci.iloc[0, 1])
        except Exception:  # noqa: BLE001
            mlo, mhi = np.nan, np.nan

        def fm(x):
            return "未達到" if np.isinf(x) else fnum(x, 2)
        summ_rows.append([lv, int(m.sum()), int(E[m].sum()), int(m.sum() - E[m].sum()), fm(med), f"{fm(mlo)} – {fm(mhi)}",
                          fnum(float(T[m].mean()), 2)])
        for t in tps:
            s_t = float(kmf.survival_function_at_times(t).iloc[0])
            lo, hi = _ci_at(ci, t)
            tp_rows.append([lv, f"{fnum(t, 2)} {unit}", f"{100 * s_t:.1f}%", f"{100 * lo:.1f}% – {100 * hi:.1f}%", int((T[m] >= t).sum())])
        x = [float(v) for v in sf.index]
        y = [float(v) for v in sf.iloc[:, 0]]
        c = P.color(i)
        # meta.role / meta.g：讓前端知道每條 trace 是哪一組的什麼，才能改顏色、粗細、顯示與否
        if p.get("show_ci", True):
            traces.append({"type": "scatter", "mode": "lines", "x": x, "y": [float(v) for v in ci.iloc[:, 1]], "line": {"width": 0, "shape": "hv"},
                           "showlegend": False, "hoverinfo": "skip", "legendgroup": f"g{i}", "meta": {"role": "ci_hi", "g": i}})
            traces.append({"type": "scatter", "mode": "lines", "x": x, "y": [float(v) for v in ci.iloc[:, 0]], "line": {"width": 0, "shape": "hv"},
                           "fill": "tonexty", "fillcolor": P.rgba(c, 0.15), "showlegend": False, "hoverinfo": "skip", "legendgroup": f"g{i}",
                           "meta": {"role": "ci_lo", "g": i}})
        traces.append({"type": "scatter", "mode": "lines", "x": x, "y": y, "name": f"{lab_en} (n={int(m.sum())})", "legendgroup": f"g{i}",
                       "line": {"shape": "hv", "width": 3, "color": c}, "meta": {"role": "curve", "g": i},
                       "hovertemplate": f"{lab_en}<br>Time %{{x}}<br>Survival %{{y:.3f}}<extra></extra>"})
        cens_t = T[m][E[m] == 0]
        if len(cens_t):
            cy = kmf.survival_function_at_times(cens_t.to_numpy()).to_numpy()
            traces.append({"type": "scatter", "mode": "markers", "x": cens_t.tolist(), "y": cy.tolist(), "legendgroup": f"g{i}", "showlegend": False,
                           "marker": {"symbol": "line-ns-open", "size": 10, "color": c, "line": {"width": 2, "color": c}},
                           "meta": {"role": "censor", "g": i}, "hovertemplate": "Censored at %{x}<extra></extra>"})
        nar = [int((T[m] >= t).sum()) for t in ticks]
        risk_rows.append([lv] + nar)
        # Number at risk 數字放在獨立的 x2 / y2 座標軸：不畫軸線、格線，白底
        risk_traces.append({"type": "scatter", "mode": "text", "x": ticks, "y": [k - 1 - i] * len(ticks), "text": [str(v) for v in nar],
                            "textfont": {"color": c, "size": 12, "family": "Arial"}, "xaxis": "x2", "yaxis": "y2", "showlegend": False,
                            "hoverinfo": "skip", "cliponaxis": False, "meta": {"role": "risk", "g": i}})
    res.table("存活摘要", ["組別", "N", "事件數", "設限數", f"中位存活時間 ({unit})", "95% CI", "平均追蹤時間"], summ_rows,
              note="中位存活時間＝存活率降到 50% 的時間；「未達到」表示追蹤期間存活率未低於 50%")
    if tp_rows:
        res.table("特定時間點存活率", ["組別", "時間", "存活率", "95% CI", "仍在追蹤人數"], tp_rows)
    res.table("Number at risk", ["組別"] + [fnum(t, 1) for t in ticks], risk_rows)

    w = p.get("weighting", "logrank")
    wname = {"logrank": "Log-rank", "wilcoxon": "Gehan-Breslow-Wilcoxon", "tarone-ware": "Tarone-Ware", "peto": "Peto-Peto"}[w]
    p_text = None
    if g and len(levels) >= 2:
        kw = {} if w == "logrank" else {"weightings": w}
        lr = multivariate_logrank_test(T, labs, E, **kw)
        p_text = _p_en(wname, lr.p_value)
        lr_df = int(labs.nunique()) - 1
        res.table(f"組間比較：{wname} 檢定", ["χ²", "df", "p"], [[fnum(lr.test_statistic), lr_df, fp(lr.p_value)]])
        res.say(f"{wname} 檢定：χ²({lr_df}) = {fnum(lr.test_statistic)}，{sig_text(lr.p_value)}。")
        if len(levels) > 2:
            pw = pairwise_logrank_test(T, labs, E, **kw).summary
            adj = multipletests(pw["p"].to_numpy(), method="holm")[1]
            res.table("兩兩比較（Holm 校正）", ["組 A", "組 B", "χ²", "原始 p", "校正後 p"],
                      [[str(a), str(b), fnum(r["test_statistic"]), fp(r["p"]), fp(q)] for ((a, b), r), q in zip(pw.iterrows(), adj)])
        try:
            dd = pd.get_dummies(labs).astype(float)
            ref = levels[0]
            dd = dd[[c for c in levels[1:] if c in dd.columns]]
            dd.columns = [f"{c} vs {ref}" for c in dd.columns]
            dd["T"], dd["E"] = T.values, E.values
            cph = CoxPHFitter().fit(dd, "T", "E")
            s = cph.summary
            res.table(f"風險比 HR（單變量 Cox，參考組 = {ref}）", ["比較", "HR", "95% CI", "p"],
                      [[i, fnum(r["exp(coef)"]), fci(r["exp(coef) lower 95%"], r["exp(coef) upper 95%"]), fp(r["p"])] for i, r in s.iterrows()],
                      note="HR > 1 表示風險較參考組高（存活較差）")
        except Exception:  # noqa: BLE001
            pass
    for r in summ_rows:
        res.say(f"{r[0]}：{r[1]} 人中 {r[2]} 人發生事件，中位存活時間 {r[4]} {unit if r[4] != '未達到' else ''}。")

    data = traces + risk_traces
    u_en = _unit_en(unit)
    title, x_title, y_title = "Kaplan-Meier Survival Curve", (f"Time ({u_en})" if u_en else "Time"), "Survival probability"
    no_line = {"showgrid": False, "zeroline": False, "showline": False, "mirror": False, "ticks": "", "showticklabels": False, "fixedrange": True}
    # 組別名稱用 annotation（不用刻度文字），和數字之間的距離才能調；xshift 為負＝往左推開
    risk_labels = [{"text": km_groups[i]["label"], "xref": "paper", "yref": "y2", "x": 0, "y": k - 1 - i, "xanchor": "right",
                    "xshift": -28, "showarrow": False, "font": {"size": 12, "color": P.color(i)}} for i in range(k)]
    layout = {
        "title": title,
        "xaxis": {"title": x_title, "tickvals": ticks, "range": [-0.02 * ticks[-1], ticks[-1] * 1.03], "anchor": "y"},
        "yaxis": {"title": y_title, "range": [0, 1.04], "domain": [0.30, 1], "tickformat": ".0%"},
        "xaxis2": dict(no_line, matches="x", anchor="y2"),
        "yaxis2": dict(no_line, domain=[0, 0.17], range=[-0.6, k - 0.4]),
        "annotations": [{"text": "<b>Number at risk</b>", "xref": "paper", "yref": "paper", "x": 0, "y": 0.215, "showarrow": False,
                         "xanchor": "left", "font": {"size": 12}}] + risk_labels
                       + ([{"text": p_text, "xref": "paper", "yref": "paper", "x": 0.02, "y": 0.33, "xanchor": "left", "yanchor": "bottom",
                            "showarrow": False, "font": {"size": 13}}] if p_text else []),
        "legend": {"x": 0.99, "xanchor": "right", "y": 0.99, "bgcolor": "#ffffffdd"},
        "margin": {"l": 70 + 7 * max(len(gr["label"]) for gr in km_groups)},
        "hovermode": "closest",
    }
    res.plot(data, layout, full=True, height=620)
    # 前端「🎨 自訂樣式」面板讀這份說明重畫 KM 圖（樣式、字體大小、顏色、文字）
    res.plots[-1]["kind"] = "km"
    res.plots[-1]["km"] = {"title": title, "x_title": x_title, "y_title": y_title, "groups": km_groups, "p_text": p_text,
                           "ticks": ticks, "x_range": layout["xaxis"]["range"]}
    res.params_text = f"事件定義：{p['event']} = {pos}；時間：{p['time']}"
    return res


@method("cox", "Cox 比例風險迴歸", CAT_SURV, [
    col("time", "追蹤時間", "numeric"),
    col("event", "事件狀態", "binary"),
    level("event_level", "哪個值代表「事件發生」", "event"),
    cols("x", "共變數（可多選，類別自動轉虛擬變數）", "any"),
    col("strata", "分層變數（選填，不估計其 HR）", "categorical", required=False),
    flag("univariate", "同時計算單變量 HR", True),
    flag("ph_test", "比例風險假設檢定（Schoenfeld 殘差）", True),
], "多變量存活分析：風險比 HR 與 95% CI、Wald 檢定、概似比檢定、C-index（一致性指標），以及比例風險假設檢定與森林圖。")
def cox(df, p):
    res = Result("Cox 比例風險迴歸 Cox Proportional Hazards")
    xs = [x for x in p["x"] if x not in (p["time"], p["event"])]
    st = p.get("strata") or None
    sub, T, E, pos = _prep(df, p, xs + ([st] if st else []), res)
    X, terms = design(sub, xs, res)
    d = X.copy()
    d["__T"], d["__E"] = T.values, E.values
    if st:
        d["__S"] = group_labels(sub[st]).values
    events = int(E.sum())
    if events / max(X.shape[1], 1) < 10:
        res.warn(f"每個參數的事件數 (EPV) = {events / X.shape[1]:.1f} < 10，模型可能不穩定，請考慮減少共變數。")
    penal = 0.0
    try:
        cph = CoxPHFitter(penalizer=0.0).fit(d, "__T", "__E", strata=["__S"] if st else None)
    except Exception:  # noqa: BLE001
        penal = 0.01
        cph = CoxPHFitter(penalizer=penal).fit(d, "__T", "__E", strata=["__S"] if st else None)
        res.warn("模型收斂困難，已加入輕微懲罰項 (penalizer = 0.01)，結果請謹慎解讀。")
    s = cph.summary
    rows = [[i, fnum(r["coef"]), fnum(r["se(coef)"]), fnum(r["z"]), fp(r["p"]), fnum(r["exp(coef)"]), fci(r["exp(coef) lower 95%"], r["exp(coef) upper 95%"])] for i, r in s.iterrows()]
    res.table("多變量 Cox 迴歸" + (f"（分層：{st}）" if st else ""), ["變數", "B", "SE", "z", "p", "HR", "HR 95% CI"], rows,
              note="HR > 1：風險增加（存活較差）；HR < 1：風險降低（保護因子）。類別變數以第一個類別為參考組。")
    lrt = cph.log_likelihood_ratio_test()
    res.table("模型適合度", ["N", "事件數", "LR χ²", "df", "p", "C-index", "部分 AIC"],
              [[len(d), events, fnum(lrt.test_statistic), int(lrt.degrees_freedom), fp(lrt.p_value), fnum(cph.concordance_index_), fnum(cph.AIC_partial_, 1)]],
              note="C-index：0.5 = 隨機；0.7 以上表示模型區辨力良好")
    if p.get("univariate", True):
        urows = []
        for v in xs:
            s2 = df[[p["time"], p["event"], v]].dropna()
            try:
                X2, _ = design(s2, [v])
                d2 = X2.copy()
                d2["__T"] = s2[p["time"]].astype(float).values
                d2["__E"] = binary_event(s2[p["event"]], pos, p["event"])[0].values
                c2 = CoxPHFitter().fit(d2, "__T", "__E").summary
                for i, r in c2.iterrows():
                    urows.append([i, len(s2), fnum(r["exp(coef)"]), fci(r["exp(coef) lower 95%"], r["exp(coef) upper 95%"]), fp(r["p"])])
            except Exception:  # noqa: BLE001
                urows.append([v, len(s2), "無法估計", "", ""])
        res.table("單變量 Cox（crude HR）", ["變數", "N", "Crude HR", "95% CI", "p"], urows)
    if p.get("ph_test", True):
        try:
            ph = proportional_hazard_test(cph, d, time_transform="rank").summary
            prow = [[i if not isinstance(i, tuple) else i[0], fnum(r["test_statistic"]), fp(r["p"]), "違反 PH 假設 ⚠" if r["p"] < 0.05 else "符合"] for i, r in ph.iterrows()]
            res.table("比例風險假設檢定（Schoenfeld 殘差，rank 時間轉換）", ["變數", "χ²", "p", "判讀"], prow)
            bad = [r[0] for r in prow if r[3] != "符合"]
            if bad:
                res.warn(f"{'、'.join(bad)} 違反比例風險假設，可考慮以該變數分層（strata）或加入時間交互作用。")
        except Exception as e:  # noqa: BLE001
            res.warn(f"比例風險檢定無法計算：{e}")
    res.say(f"模型 LR χ²({int(lrt.degrees_freedom)}) = {fnum(lrt.test_statistic)}，{sig_text(lrt.p_value)}；C-index = {fnum(cph.concordance_index_)}。")
    for i, r in s.iterrows():
        if r["p"] < 0.05:
            res.say(f"「{i}」調整後 HR = {fnum(r['exp(coef)'])}（95% CI {fci(r['exp(coef) lower 95%'], r['exp(coef) upper 95%'])}），風險{'增加' if r['exp(coef)'] > 1 else '降低'} {abs(r['exp(coef)'] - 1) * 100:.0f}%。")
    fd, fl, h = P.forest_fig(list(s.index), s["exp(coef)"], s["exp(coef) lower 95%"], s["exp(coef) upper 95%"], "風險比 HR（森林圖）", "HR（對數尺度）")
    res.plot(fd, fl, height=h, full=True)
    res.params_text = f"事件定義：{p['event']} = {pos}；時間：{p['time']}"
    return res
