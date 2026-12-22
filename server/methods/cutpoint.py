"""連續變數切分 → 新增有順序的類別變數。

切分方式：中位數、平均數、三分位、四分位、自訂切點、最佳切點。
- 最佳切點（存活）：最大選擇 log-rank 統計量（maximally selected log-rank statistic；
  Lausen & Schumacher 1992、Hothorn & Lausen 2003，即 R maxstat / survminer::surv_cutpoint 的方法）。
  以 log-rank 分數（δ − Nelson-Aalen 累積風險）的線性秩統計量掃描所有候選切點，取 |Z| 最大者。
- 最佳切點（二元結果）：ROC Youden 指數（敏感度 + 特異度 − 1）最大者。
兩種最佳切點都同時報告未校正 p、Lausen–Schumacher 近似校正 p（存活）與排列檢定校正 p，
因為「從很多切點挑最顯著的一個」會讓未校正 p 嚴重低估。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from ..core import AnalysisError, Result, binary_event, complete, fnum, fp, need_cols, parse_number_list, pstr
from ..derive import apply_cut, default_name, fmt_cut, make_labels
from . import plots as P
from .registry import col, flag, level, method, num, sel, text

CAT_CUT = "⑨ 變數切分（新增分組變數）"
SURV_OK = ["median", "mean", "tertile", "quartile", "custom", "opt_surv"]
OPT = ["opt_surv", "opt_binary"]
METHOD_LABEL = {"median": "中位數切分", "mean": "平均數切分", "tertile": "三分位", "quartile": "四分位", "custom": "自訂切點",
                "opt_surv": "最佳切點・最大選擇 log-rank", "opt_binary": "最佳切點・ROC Youden"}
SEED = 20261210


# ---------------------------------------------------------------- 統計核心
def logrank_scores(T: np.ndarray, E: np.ndarray) -> np.ndarray:
    """log-rank 分數 a_i = δ_i − Λ̂(T_i)（Nelson-Aalen 累積風險，含同時點）；總和為 0。"""
    ut, inv = np.unique(T, return_inverse=True)
    d = np.bincount(inv, weights=E)
    cnt = np.bincount(inv)
    at_risk = cnt[::-1].cumsum()[::-1]
    H = np.cumsum(d / at_risk)
    return E - H[inv]


def _candidates(x_sorted: np.ndarray, minprop: float):
    n = len(x_sorted)
    idx = np.where(np.diff(x_sorted) > 0)[0]          # 在 idx 之後切：低組 = 前 idx+1 筆（x ≤ x_sorted[idx]）
    n1 = idx + 1
    keep = (n1 >= np.ceil(minprop * n)) & (n1 <= np.floor((1 - minprop) * n))
    return idx[keep], n1[keep]


def max_selected(x: np.ndarray, scores: np.ndarray, minprop: float, n_perm: int, rng) -> dict:
    """最大選擇（標準化）線性秩統計量：Z(c) = (Σ_{x≤c} a − n1·ā) / √[n1(n−n1)/(n(n−1)) · Σ(a−ā)²]。"""
    n = len(x)
    o = np.argsort(x, kind="mergesort")
    xs, a = x[o], scores[o]
    idx, n1 = _candidates(xs, minprop)
    if len(idx) == 0:
        raise AnalysisError("在每組至少 {:.0%} 的限制下沒有可用的候選切點（變數的不同數值太少），請降低「每組最少比例」。".format(minprop))
    abar = a.mean()
    ss = float(((a - abar) ** 2).sum())
    if ss <= 0:
        raise AnalysisError("所有觀測的 log-rank 分數相同（可能沒有事件），無法尋找切點")
    sd = np.sqrt(n1 * (n - n1) / (n * (n - 1)) * ss)

    def zstat(cs):
        return (cs[..., idx] - n1 * abar) / sd

    z = zstat(np.cumsum(a))
    j = int(np.argmax(np.abs(z)))
    perm = None
    if n_perm:
        chunks = []
        for start in range(0, n_perm, 250):
            b = min(250, n_perm - start)
            pa = rng.permuted(np.tile(a, (b, 1)), axis=1)
            chunks.append(np.abs(zstat(np.cumsum(pa, axis=1))).max(axis=1))
        perm = np.concatenate(chunks)
    return {"cuts": xs[idx], "z": z, "best": j, "cut": float(xs[idx[j]]), "M": float(abs(z[j])), "perm": perm, "k": len(idx)}


def p_lausen(b: float, minprop: float) -> float:
    """Lausen & Schumacher (1992) 對最大選擇統計量的 p 值近似（maxstat 的 pLausen92）。"""
    phi = stats.norm.pdf(b)
    p = 4 * phi / b + phi * (b - 1 / b) * np.log(((1 - minprop) ** 2) / (minprop ** 2))
    return float(min(1.0, max(0.0, p)))


def youden_scan(x: np.ndarray, y: np.ndarray, minprop: float, n_perm: int, rng) -> dict:
    n = len(x)
    o = np.argsort(x, kind="mergesort")
    xs, ys = x[o], y[o]
    idx, n1 = _candidates(xs, minprop)
    if len(idx) == 0:
        raise AnalysisError("在每組至少 {:.0%} 的限制下沒有可用的候選切點，請降低「每組最少比例」。".format(minprop))
    pos = ys.sum()
    neg = n - pos
    if pos == 0 or neg == 0:
        raise AnalysisError("二元結果只有一種類別，無法尋找切點")

    def jstat(ycs):  # 以「高組 = 預測陽性」計算 J；負值代表方向相反（低組才是陽性）
        plow = ycs[..., idx]
        return (pos - plow) / pos + (n1 - plow) / neg - 1

    J = jstat(np.cumsum(ys))
    j = int(np.argmax(np.abs(J)))
    perm = None
    if n_perm:
        chunks = []
        for start in range(0, n_perm, 250):
            b = min(250, n_perm - start)
            py = rng.permuted(np.tile(ys, (b, 1)), axis=1)
            chunks.append(np.abs(jstat(np.cumsum(py, axis=1))).max(axis=1))
        perm = np.concatenate(chunks)
    return {"cuts": xs[idx], "J": J, "best": j, "cut": float(xs[idx[j]]), "Jmax": float(abs(J[j])),
            "direction": "high" if J[j] > 0 else "low", "perm": perm, "k": len(idx)}


# ---------------------------------------------------------------- 方法
_SURV_SHOW = {"method": SURV_OK}


@method("cutpoint", "連續變數切分 → 新增分組變數（中位數 / 最佳切點）", CAT_CUT, [
    col("x", "要切分的連續（尺度）變數", "numeric"),
    sel("method", "切分方式", [["median", "中位數：≤ 中位數 / > 中位數"],
                             ["opt_surv", "最佳切點：存活（最大選擇 log-rank，用於 KM / Cox）"],
                             ["opt_binary", "最佳切點：二元結果（ROC Youden 指數）"],
                             ["mean", "平均數：≤ 平均 / > 平均"], ["tertile", "三分位（3 組）"], ["quartile", "四分位（4 組）"],
                             ["custom", "自訂切點（例如臨床標準值）"]]),
    text("cuts", "自訂切點（以逗號分隔，最多 8 個）", "", placeholder="例如：3, 10", show_if={"method": ["custom"]}),
    col("time", "追蹤時間（最佳切點必填；其他方式選填＝同時畫 KM）", "numeric", required=False, show_if=_SURV_SHOW),
    col("event", "事件狀態", "binary", required=False, show_if=_SURV_SHOW),
    level("event_level", "哪個值代表「事件發生」", "event", show_if=_SURV_SHOW),
    col("outcome", "二元結果（例如 有病 / 沒病、有反應 / 無反應）", "binary", required=False, show_if={"method": ["opt_binary"]}),
    level("outcome_level", "哪個值代表「陽性」", "outcome", show_if={"method": ["opt_binary"]}),
    num("minprop", "每組最少比例（避免切在極端值）", 0.1, step=0.05, min=0.05, max=0.45, show_if={"method": OPT},
        help="與 R maxstat / survminer 預設相同：只在 10%–90% 百分位之間找切點"),
    sel("n_perm", "排列檢定次數（計算校正後 p）", [["1000", "1000 次"], ["2000", "2000 次"], ["5000", "5000 次"], ["0", "不做"]],
        show_if={"method": OPT}),
    sel("labels", "組別標籤", [["zh", "中文：低 (≤ c) / 高 (> c)"], ["en", "English：Low (≤ c) / High (> c)"], ["range", "只寫範圍：≤ c / > c"]]),
    text("name", "新變數名稱（空白＝自動，例如 biomarker_opt）", ""),
    flag("add", "新增到資料集（之後 KM、Cox、卡方、t 檢定、畫圖都能用）", True),
    text("timepoints", "KM：估計特定時間點存活率（選填）", "", placeholder="例如：12, 36, 60", show_if=_SURV_SHOW),
    text("unit", "KM：時間單位", "月", show_if=_SURV_SHOW),
], "把連續變數切成有順序的類別變數並加入資料集，供後續 KM、Cox、卡方、t 檢定等使用。"
   "最佳切點（存活）採最大選擇 log-rank 統計量，並以 Lausen–Schumacher 近似與排列檢定校正「挑選切點」造成的 p 值低估。")
def cutpoint(df, p):
    x, m = p["x"], p.get("method") or "median"
    res = Result(f"連續變數切分：{x}（{METHOD_LABEL.get(m, m)}）")
    need_cols(df, [x])
    X_all = pd.to_numeric(df[x], errors="coerce")
    if X_all.notna().sum() < 10:
        raise AnalysisError(f"「{x}」有效數值少於 10 筆，無法切分")
    if X_all.nunique() < 2:
        raise AnalysisError(f"「{x}」只有一種數值，無法切分")
    minprop = min(0.45, max(0.01, float(p.get("minprop") or 0.1)))
    n_perm = int(p.get("n_perm") or 0)
    rng = np.random.default_rng(SEED)
    unit = p.get("unit") or ""
    name = (p.get("name") or "").strip() or default_name(x, m)
    has_surv = bool(p.get("time") and p.get("event")) and m in SURV_OK
    opt_note = None
    adj_note = None  # 最佳切點的校正後 p，之後用這個變數做分析時提醒

    # ---------- 決定切點 ----------
    xv = X_all.dropna()
    if m == "median":
        cuts = [float(xv.median())]
    elif m == "mean":
        cuts = [float(xv.mean())]
    elif m in ("tertile", "quartile"):
        qs = [1 / 3, 2 / 3] if m == "tertile" else [0.25, 0.5, 0.75]
        cuts = sorted(set(float(c) for c in np.quantile(xv, qs)))
        cuts = [c for c in cuts if xv.min() <= c < xv.max()]
        if len(cuts) < len(qs):
            res.warn("數值重複太多，部分分位點相同，組數少於預期。")
    elif m == "custom":
        cuts = sorted(set(parse_number_list(p.get("cuts"))))
        if not cuts:
            raise AnalysisError("請輸入自訂切點，例如：3, 10")
        if len(cuts) > 8:
            raise AnalysisError("自訂切點最多 8 個")
        out = [c for c in cuts if not (xv.min() <= c < xv.max())]
        if out:
            res.warn(f"切點 {', '.join(fmt_cut(c) for c in out)} 不在資料範圍（{fmt_cut(xv.min())} – {fmt_cut(xv.max())}）內，會產生空的組別，已略過。")
            cuts = [c for c in cuts if c not in out]
        if not cuts:
            raise AnalysisError("所有自訂切點都在資料範圍外")
    elif m == "opt_surv":
        t, e = p.get("time"), p.get("event")
        if not (t and e):
            raise AnalysisError("最佳切點（存活）需要選擇「追蹤時間」與「事件狀態」")
        sub = complete(df, [x, t, e], res)
        T = sub[t].astype(float).to_numpy()
        if (T < 0).any():
            raise AnalysisError("追蹤時間不可為負值")
        Es, pos = binary_event(sub[e], p.get("event_level"), e)
        E = Es.to_numpy(dtype=float)
        if E.sum() < 5:
            raise AnalysisError("事件數少於 5，無法可靠地尋找切點")
        X = pd.to_numeric(sub[x]).to_numpy(dtype=float)
        ms = max_selected(X, logrank_scores(T, E), minprop, n_perm, rng)
        cut = ms["cut"]
        cuts = [cut]
        p_naive = 2 * stats.norm.sf(ms["M"])
        p_ls = p_lausen(ms["M"], minprop)
        p_perm = (1 + int((ms["perm"] >= ms["M"] - 1e-12).sum())) / (n_perm + 1) if n_perm else None
        crit = float(np.quantile(ms["perm"], 0.95)) if n_perm else None
        pct = 100 * float((X <= cut).mean())
        z_best = float(ms["z"][ms["best"]])
        res.table("最佳切點檢定（最大選擇 log-rank 統計量）", ["項目", "結果"], [
            ["最佳切點", f"{x} ≤ {fmt_cut(cut, 6)} 為低組（第 {pct:.1f} 百分位）"],
            ["搜尋範圍", f"第 {100 * minprop:.0f}–{100 * (1 - minprop):.0f} 百分位之間，共 {ms['k']} 個候選切點"],
            ["最大標準化 log-rank 統計量 |Z|", fnum(ms["M"], 3)],
            ["方向", "高組事件較多（預後較差）" if z_best < 0 else "低組事件較多（預後較差）"],
            ["未校正 p（只看這個切點）", fp(p_naive)],
            ["校正後 p：Lausen–Schumacher 近似", fp(p_ls)],
            ["校正後 p：排列檢定", f"{fp(p_perm)}（{n_perm} 次）" if n_perm else "未執行"],
            ["排列分布 95% 臨界值", fnum(crit, 3) if crit else "—"],
        ], note="未校正 p 會嚴重低估：從數十至數百個切點中挑最顯著者，即使變數與存活完全無關，未校正 p < 0.05 的機率也遠高於 5%。請以校正後 p 為準。"
                 "|Z| 為 R maxstat / survminer::surv_cutpoint 使用的標準化 log-rank 統計量（排列變異數），數值會和下方 KM 的傳統 log-rank χ² 略有不同。")
        p_adj = p_perm if p_perm is not None else p_ls
        adj_note = (f"存活最佳切點的校正後 p：{'排列檢定 ' + pstr(p_perm) if p_perm is not None else ''}"
                    f"{'、' if p_perm is not None else ''}Lausen–Schumacher {pstr(p_ls)}（未校正 {pstr(p_naive)}）")
        res.say(f"最佳切點：{x} = {fmt_cut(cut, 6)}（第 {pct:.1f} 百分位），{'高' if z_best < 0 else '低'}組預後較差。")
        res.say(f"未校正 log-rank {pstr(p_naive)}；校正挑選切點後：Lausen–Schumacher {pstr(p_ls)}"
                + (f"、排列檢定 {pstr(p_perm)}。" if p_perm is not None else "。"))
        if p_adj < 0.05:
            res.say("校正後仍顯著：此變數的高低與存活有關。切點屬探索性結果，建議在另一份資料（驗證組）確認。")
        else:
            res.say("校正後不顯著：未校正 p 的「顯著」很可能只是多次挑選切點造成的偽陽性，不宜據此宣稱兩組存活不同；可改用中位數或事先訂定的臨床切點。")
        opt_note = (f"切點是從同一份資料挑出的，下方 KM 圖、Log-rank 與 HR 均為未校正（過度樂觀）；報告時請寫校正後 p"
                    f"（{'排列檢定 ' + fp(p_perm) if p_perm is not None else 'Lausen–Schumacher ' + fp(p_ls)}），並註明方法：maximally selected log-rank statistic"
                    "（Lausen & Schumacher, 1992；Hothorn & Lausen, 2003）。")
        res.warn(opt_note)
        lines = [{"type": "scatter", "mode": "lines+markers", "x": ms["cuts"].tolist(), "y": np.abs(ms["z"]).tolist(), "name": "|Z|",
                  "line": {"color": P.color(0), "width": 2}, "marker": {"size": 4},
                  "hovertemplate": f"切點 {x} ≤ %{{x}}<br>|Z| = %{{y:.3f}}<extra></extra>"},
                 {"type": "scatter", "mode": "markers", "x": [cut], "y": [ms["M"]], "name": "最佳切點",
                  "marker": {"symbol": "star", "size": 18, "color": "#ffd400", "line": {"color": "#000", "width": 1.5}}}]
        shapes = [{"type": "line", "x0": cut, "x1": cut, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": "#ff2d95", "dash": "dash", "width": 2}},
                  {"type": "line", "x0": float(np.median(X)), "x1": float(np.median(X)), "yref": "paper", "y0": 0, "y1": 1,
                   "line": {"color": "#888", "dash": "dot", "width": 1.5}}]
        if crit:
            shapes.append({"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": crit, "y1": crit, "line": {"color": "#c00", "dash": "dot", "width": 2}})
        res.plot(lines, {"title": "各候選切點的標準化 log-rank 統計量（maxstat 圖）", "xaxis": {"title": f"切點（{x}）"},
                         "yaxis": {"title": "|Z|（越大＝兩組差異越大）"}, "shapes": shapes, "showlegend": False,
                         "annotations": [{"x": cut, "y": 1.02, "yref": "paper", "text": f"最佳 {fmt_cut(cut)}", "showarrow": False, "font": {"color": "#ff2d95"}},
                                         {"x": float(np.median(X)), "y": 0.02, "yref": "paper", "text": "中位數", "showarrow": False, "font": {"color": "#666"}}]
                         + ([{"xref": "paper", "x": 1, "y": crit, "xanchor": "right", "yanchor": "bottom", "text": "排列檢定 95% 臨界值", "showarrow": False,
                              "font": {"color": "#c00"}}] if crit else [])}, full=True, height=380)
    elif m == "opt_binary":
        yv = p.get("outcome")
        if not yv:
            raise AnalysisError("最佳切點（二元結果）需要選擇「二元結果」")
        sub = complete(df, [x, yv], res)
        Ys, posl = binary_event(sub[yv], p.get("outcome_level"), yv)
        Y = Ys.to_numpy(dtype=float)
        X = pd.to_numeric(sub[x]).to_numpy(dtype=float)
        ys = youden_scan(X, Y, minprop, n_perm, rng)
        cut = ys["cut"]
        cuts = [cut]
        hi_pos = ys["direction"] == "high"
        pred = (X > cut) if hi_pos else (X <= cut)
        tp, fn_ = int(((pred) & (Y == 1)).sum()), int(((~pred) & (Y == 1)).sum())
        fp_, tn = int(((pred) & (Y == 0)).sum()), int(((~pred) & (Y == 0)).sum())
        sens, spec = tp / (tp + fn_), tn / (tn + fp_)
        ppv = tp / (tp + fp_) if tp + fp_ else np.nan
        npv = tn / (tn + fn_) if tn + fn_ else np.nan
        p_naive = stats.fisher_exact([[tp, fp_], [fn_, tn]])[1]
        p_perm = (1 + int((ys["perm"] >= ys["Jmax"] - 1e-12).sum())) / (n_perm + 1) if n_perm else None
        u = stats.mannwhitneyu(X[Y == 1], X[Y == 0]).statistic
        auc = float(u / ((Y == 1).sum() * (Y == 0).sum()))
        auc = auc if hi_pos else 1 - auc
        pct = 100 * float((X <= cut).mean())
        res.table("最佳切點（ROC Youden 指數）", ["項目", "結果"], [
            ["最佳切點", f"{x} ≤ {fmt_cut(cut, 6)} 為低組（第 {pct:.1f} 百分位）"],
            ["判定為陽性", f"{'高組（> 切點）' if hi_pos else '低組（≤ 切點）'} 預測 {yv} = {posl}"],
            ["Youden 指數 J", fnum(ys["Jmax"], 3)],
            ["敏感度 / 特異度", f"{100 * sens:.1f}% / {100 * spec:.1f}%"],
            ["陽性預測值 PPV / 陰性預測值 NPV", f"{100 * ppv:.1f}% / {100 * npv:.1f}%"],
            [f"AUC（{x} 連續值）", fnum(auc, 3)],
            ["未校正 p（Fisher 精確檢定，只看這個切點）", fp(p_naive)],
            ["校正後 p：排列檢定", f"{fp(p_perm)}（{n_perm} 次）" if n_perm else "未執行"],
        ], note="未校正 p 會低估（切點是依同一份資料挑出的），請以排列檢定校正後 p 為準。")
        res.table("切點下的 2×2 表", ["", f"{yv} = {posl}（陽性）", "陰性", "合計"],
                  [["判定陽性", tp, fp_, tp + fp_], ["判定陰性", fn_, tn, fn_ + tn], ["合計", tp + fn_, fp_ + tn, len(Y)]])
        res.say(f"最佳切點：{x} = {fmt_cut(cut, 6)}，{'高於' if hi_pos else '低於或等於'}切點判為陽性；敏感度 {100 * sens:.1f}%、特異度 {100 * spec:.1f}%（Youden J = {fnum(ys['Jmax'], 3)}）。")
        res.say(f"未校正 Fisher {pstr(p_naive)}" + (f"；排列檢定校正後 {pstr(p_perm)}。" if p_perm is not None else "。"))
        adj_note = f"Youden 最佳切點（對 {yv}）" + (f"的排列檢定校正後 {pstr(p_perm)}" if p_perm is not None else "未做排列檢定") + f"（未校正 Fisher {pstr(p_naive)}）"
        res.warn("切點是依同一份資料挑選，敏感度、特異度與未校正 p 都偏樂觀；建議在獨立資料驗證，或以交叉驗證評估。")
        # ROC + J 圖
        thr = np.unique(X)
        tpr = [float(((X > c) if hi_pos else (X <= c))[Y == 1].mean()) for c in thr]
        fpr = [float(((X > c) if hi_pos else (X <= c))[Y == 0].mean()) for c in thr]
        res.plot([{"type": "scatter", "mode": "lines", "x": [1.0] + fpr + [0.0] if hi_pos else [0.0] + fpr + [1.0],
                   "y": [1.0] + tpr + [0.0] if hi_pos else [0.0] + tpr + [1.0], "name": f"AUC {auc:.3f}",
                   "line": {"color": P.color(0), "width": 3, "shape": "hv"}},
                  {"type": "scatter", "mode": "lines", "x": [0, 1], "y": [0, 1], "line": {"color": "#999", "dash": "dash"}, "showlegend": False},
                  {"type": "scatter", "mode": "markers", "x": [1 - spec], "y": [sens], "name": f"最佳切點 {fmt_cut(cut)}",
                   "marker": {"symbol": "star", "size": 18, "color": "#ffd400", "line": {"color": "#000", "width": 1.5}}}],
                 {"title": f"ROC 曲線（★ = Youden 最佳切點）", "xaxis": {"title": "1 − 特異度", "range": [0, 1]},
                  "yaxis": {"title": "敏感度", "range": [0, 1.02]}, "legend": {"x": 0.98, "xanchor": "right", "y": 0.05}})
        res.plot([{"type": "scatter", "mode": "lines+markers", "x": ys["cuts"].tolist(), "y": np.abs(ys["J"]).tolist(),
                   "line": {"color": P.color(1), "width": 2}, "marker": {"size": 4}, "hovertemplate": "切點 %{x}<br>J = %{y:.3f}<extra></extra>"}],
                 {"title": "各候選切點的 Youden 指數", "xaxis": {"title": f"切點（{x}）"}, "yaxis": {"title": "Youden J"}, "showlegend": False,
                  "shapes": [{"type": "line", "x0": cut, "x1": cut, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": "#ff2d95", "dash": "dash", "width": 2}}]})
    else:
        raise AnalysisError(f"未知的切分方式：{m}")

    # ---------- 產生分組 ----------
    labels = make_labels(cuts, p.get("labels") or "zh", m)
    grp = apply_cut(X_all, cuts, labels)
    counts = grp.value_counts().reindex(labels).fillna(0).astype(int)
    nvalid = int(X_all.notna().sum())
    rows = []
    for i, lab in enumerate(labels):
        lo = "−∞" if i == 0 else fmt_cut(cuts[i - 1], 6)
        hi = "+∞" if i == len(cuts) else fmt_cut(cuts[i], 6)
        sx = X_all[grp == lab]
        rows.append([lab, f"{x} ≤ {hi}" if i == 0 else (f"{x} > {lo}" if i == len(cuts) else f"{lo} < {x} ≤ {hi}"), int(counts[lab]), f"{100 * counts[lab] / nvalid:.1f}%",
                     fnum(sx.median(), 3) if len(sx) else "—", f"{fnum(sx.min(), 3)} – {fnum(sx.max(), 3)}" if len(sx) else "—"])
    if X_all.isna().any():
        rows.append(["（缺失）", f"{x} 缺失", int(X_all.isna().sum()), "—", "—", "—"])
    res.tables.insert(0, {"title": f"新變數「{name}」的分組", "columns": ["組別", "定義", "人數", "比例", "中位數", "範圍"], "rows": rows,
                          "note": "區間為左開右閉：等於切點者歸入較低的一組（與 R cut(…, right = TRUE) 相同）。"
                                  + (f"人數以「{x} 有值」計算；KM / 檢定只納入時間、事件也完整的人，所以人數可能略少。" if has_surv or m in OPT else "")})
    if m in ("median", "mean", "tertile", "quartile", "custom"):
        res.say(f"{METHOD_LABEL[m]}：切點 {', '.join(fmt_cut(c, 6) for c in cuts)}，分成 {len(labels)} 組（" +
                "、".join(f"{lab} {int(counts[lab])} 人" for lab in labels) + "）。")
    if min(counts) == 0:
        res.warn("有組別人數為 0，請調整切點。")
    elif min(counts) < 10:
        res.warn("有組別人數少於 10，後續檢定的檢定力會很低。")

    # 分布圖＋切點
    res.plot([{"type": "histogram", "x": xv.tolist(), "marker": {"color": P.rgba(P.color(0), 0.6), "line": {"color": "#333", "width": 1}},
               "nbinsx": 40, "name": x}],
             {"title": f"{x} 的分布與切點", "xaxis": {"title": x}, "yaxis": {"title": "人數"}, "showlegend": False, "bargap": 0.02,
              "shapes": [{"type": "line", "x0": c, "x1": c, "yref": "paper", "y0": 0, "y1": 1, "line": {"color": "#ff2d95", "width": 3, "dash": "dash"}} for c in cuts],
              "annotations": [{"x": c, "y": 1.04, "yref": "paper", "text": fmt_cut(c), "showarrow": False, "font": {"color": "#ff2d95"}} for c in cuts]})

    # ---------- 順便畫 KM（沿用 KM 方法） ----------
    if has_surv and min(counts) > 0:
        from .survival import km
        d2 = df.copy()
        d2[name] = grp
        kres = km(d2, {"time": p["time"], "event": p["event"], "event_level": p.get("event_level"), "group": name,
                       "weighting": "logrank", "timepoints": p.get("timepoints") or "", "show_ci": True, "unit": unit})
        for t in kres.tables:
            if m == "opt_surv" and (t["title"].startswith("組間比較") or t["title"].startswith("風險比")):
                t["title"] += "　⚠ 未校正"
            res.tables.append(t)
        for fig in kres.plots:
            # 圖上文字英文；最佳切點挑出來的 p 未校正，圖上也要標明
            fig["layout"]["title"] = f"Kaplan-Meier Survival Curve by {name}"
            if fig.get("km"):
                fig["km"]["title"] = fig["layout"]["title"]
                if m == "opt_surv" and fig["km"].get("p_text"):
                    fig["km"]["p_text"] += " (unadjusted)"
                    for a in fig["layout"].get("annotations", []):
                        if a.get("text", "").startswith("Log-rank p"):
                            a["text"] = fig["km"]["p_text"]
            res.plots.append(fig)
        res.summary += [s if m != "opt_surv" or not s.startswith("Log-rank") else s.replace("Log-rank 檢定", "Log-rank 檢定（未校正）")
                        for s in kres.summary]
        res.warnings += [w for w in kres.warnings if w not in res.warnings]

    res.params_text = f"切分變數：{x}；方式：{METHOD_LABEL.get(m, m)}；新變數：{name}"
    if p.get("add", True):
        res.derive = {"name": name, "source": x, "cuts": [float(c) for c in cuts], "labels": labels, "method": m,
                      "method_label": METHOD_LABEL.get(m, m), "adj_note": adj_note}
    return res
