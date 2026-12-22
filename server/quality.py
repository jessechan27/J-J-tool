"""資料完整性 / 缺失分析：完整率、缺失型態、Little's MCAR、缺失機制提示、資料能力值。"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from .core import SENTINEL_CODES, column_kind, fnum, fp, level_str, to_jsonable


# ------------------------------------------------------------------ 缺失代碼偵測
def detect_sentinels(df: pd.DataFrame) -> dict[str, dict[str, int]]:
    """數值欄中像 -999 / 9999 且明顯偏離其他數值的「缺失代碼」。"""
    found: dict[str, dict[str, int]] = {}
    for c in df.columns:
        s = df[c]
        if not pd.api.types.is_numeric_dtype(s):
            continue
        nn = s.dropna()
        if len(nn) < 5:
            continue
        codes = [v for v in SENTINEL_CODES if (nn == v).any()]
        if not codes:
            continue
        rest = nn[~nn.isin(codes)]
        if len(rest) < 5:
            continue
        q1, q3 = rest.quantile([0.25, 0.75])
        iqr = q3 - q1
        span = max(iqr, (rest.max() - rest.min()) * 0.1, 1e-9)
        hits = {}
        for v in codes:
            if v > rest.max() + 3 * span or v < rest.min() - 3 * span or (v < 0 and rest.min() >= 0):
                hits[level_str(v)] = int((nn == v).sum())
        if hits:
            found[str(c)] = hits
    return found


def extreme_outliers(s: pd.Series) -> int:
    nn = s.dropna()
    if len(nn) < 8:
        return 0
    q1, q3 = nn.quantile([0.25, 0.75])
    iqr = q3 - q1
    if iqr <= 0:
        return 0
    return int(((nn < q1 - 3 * iqr) | (nn > q3 + 3 * iqr)).sum())


# ------------------------------------------------------------------ Little's MCAR
def _patterns(miss: np.ndarray):
    pats, inv = np.unique(miss, axis=0, return_inverse=True)
    return pats, np.asarray(inv).reshape(-1)


def em_mvn(X: np.ndarray, max_iter: int = 300, tol: float = 1e-6):
    n, p = X.shape
    miss = np.isnan(X)
    mu = np.nanmean(X, axis=0)
    Xf = np.where(miss, mu, X)
    S = np.cov(Xf, rowvar=False, bias=True).reshape(p, p) + 1e-9 * np.eye(p)
    pats, inv = _patterns(miss)
    for _ in range(max_iter):
        T1 = np.zeros(p)
        T2 = np.zeros((p, p))
        for k, pat in enumerate(pats):
            idx = inv == k
            Xi = X[idx]
            m, o = pat, ~pat
            ni = int(idx.sum())
            if not m.any():
                T1 += Xi.sum(0)
                T2 += Xi.T @ Xi
                continue
            if not o.any():
                T1 += ni * mu
                T2 += ni * (np.outer(mu, mu) + S)
                continue
            Soo = S[np.ix_(o, o)]
            Smo = S[np.ix_(m, o)]
            B = Smo @ np.linalg.pinv(Soo)
            full = np.empty_like(Xi)
            full[:, o] = Xi[:, o]
            full[:, m] = mu[m] + (Xi[:, o] - mu[o]) @ B.T
            T1 += full.sum(0)
            T2 += full.T @ full
            T2[np.ix_(m, m)] += ni * (S[np.ix_(m, m)] - B @ Smo.T)
        mu_new = T1 / n
        S_new = T2 / n - np.outer(mu_new, mu_new)
        done = np.max(np.abs(mu_new - mu)) < tol and np.max(np.abs(S_new - S)) < tol
        mu, S = mu_new, S_new
        if done:
            break
    return mu, S


def little_mcar(df: pd.DataFrame) -> dict | None:
    num = df.select_dtypes(include=[np.number])
    num = num.loc[:, num.nunique() > 1]
    if num.isna().sum().sum() == 0:
        return None
    if num.shape[1] < 2:
        return {"error": "數值欄位不足 2 個，無法進行 Little's MCAR 檢定"}
    if num.shape[1] > 30:
        num = num[num.isna().sum().sort_values(ascending=False).index[:30]]
    num = num.dropna(how="all")
    X = num.to_numpy(dtype=float)
    # 標準化提升數值穩定
    sd = np.nanstd(X, axis=0)
    sd[sd == 0] = 1
    X = (X - np.nanmean(X, axis=0)) / sd
    n, p = X.shape
    if n < 10:
        return {"error": "樣本數太少，無法檢定"}
    try:
        mu, S = em_mvn(X)
        pats, inv = _patterns(np.isnan(X))
        d2, dfree = 0.0, 0
        for k, pat in enumerate(pats):
            o = ~pat
            if not o.any():
                continue
            rows = X[inv == k][:, o]
            diff = rows.mean(axis=0) - mu[o]
            d2 += rows.shape[0] * float(diff @ np.linalg.pinv(S[np.ix_(o, o)]) @ diff)
            dfree += int(o.sum())
        dfree -= p
        if dfree <= 0:
            return {"error": "缺失型態太少，自由度不足"}
        pval = float(stats.chi2.sf(d2, dfree))
    except Exception as e:  # noqa: BLE001
        return {"error": f"計算失敗：{e}"}
    concl = ("無法拒絕 MCAR：缺失看起來是完全隨機的，簡單插補或完整案例分析偏誤較小"
             if pval > 0.05 else
             "拒絕 MCAR：缺失與資料本身有關（MAR 或 MNAR），建議使用 MICE 鏈式方程插補而非直接刪除")
    return {"chi2": d2, "df": dfree, "p": pval, "p_text": fp(pval), "conclusion": concl,
            "n_vars": p, "n_patterns": int(len(pats))}


# ------------------------------------------------------------------ 缺失機制提示
def mechanism_table(df: pd.DataFrame) -> dict:
    rows = []
    miss_cols = [c for c in df.columns if 0 < df[c].isna().sum() < len(df)]
    miss_cols = sorted(miss_cols, key=lambda c: -df[c].isna().sum())[:12]
    others = [c for c in df.columns if column_kind(df[c]) != "text"]
    for c in miss_cols:
        ind = df[c].isna()
        found = []
        for o in others:
            if o == c:
                continue
            s = df[o]
            ok = s.notna()
            a, b = s[ok & ind], s[ok & ~ind]
            if len(a) < 3 or len(b) < 3:
                continue
            try:
                if pd.api.types.is_numeric_dtype(s) and s.nunique() > 2:
                    p = stats.mannwhitneyu(a.astype(float), b.astype(float)).pvalue
                    test = "Mann-Whitney"
                    detail = f"缺失組中位數 {fnum(a.median(), 2)} vs 有值組 {fnum(b.median(), 2)}"
                else:
                    ct = pd.crosstab(ind[ok], s[ok])
                    if ct.shape[0] < 2 or ct.shape[1] < 2:
                        continue
                    p = stats.chi2_contingency(ct)[1]
                    test = "卡方"
                    detail = "類別分布不同"
            except Exception:  # noqa: BLE001
                continue
            if p < 0.05:
                found.append((p, o, test, detail))
        found.sort()
        if found:
            for p, o, test, detail in found[:2]:
                rows.append([c, int(ind.sum()), o, test, fp(p), f"可能 MAR：{c} 是否缺失與 {o} 有關（{detail}）"])
        else:
            rows.append([c, int(ind.sum()), "—", "—", "—", "未發現與其他變數相關，傾向 MCAR"])
    return {"title": "缺失機制提示（缺失組 vs 有值組比較）",
            "columns": ["缺失欄位", "缺失數", "相關變數", "檢定", "p 值", "判讀"], "rows": rows,
            "note": "MCAR＝完全隨機缺失；MAR＝缺失與其他已觀測變數有關（MICE 可處理）；MNAR＝缺失與自身未觀測值有關（需敏感度分析，統計上無法單靠資料判定）。"}


# ------------------------------------------------------------------ 能力值
def _grade(v: float, cuts: list[float], higher_better: bool = True) -> str:
    letters = "ABCD"
    for i, c in enumerate(cuts):
        if (v >= c) if higher_better else (v <= c):
            return letters[i]
    return "E"


SCORE = {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}


# ------------------------------------------------------------------ 主函式
def profile(df: pd.DataFrame, meta: dict | None = None) -> dict:
    meta = meta or {}
    tok = meta.get("token_counts", {})
    inv = meta.get("invalid_counts", {})
    dlim = meta.get("detect_limits", {})
    fw = meta.get("fullwidth", {})
    par = meta.get("paren_neg", {})
    mix = meta.get("mixed_text", {})
    n, p = df.shape
    n_cells = n * p
    na = df.isna()
    n_missing = int(na.values.sum())
    complete_cases = int((~na.any(axis=1)).sum())
    n_dup = int(df.duplicated().sum())
    sentinels = detect_sentinels(df)

    cols = []
    issues = []
    n_outlier_cells, n_numeric_cells = 0, 0
    for c in df.columns:
        s = df[c]
        kind = column_kind(s)
        nm = int(s.isna().sum())
        nu = int(s.nunique())
        flags = []
        if pd.api.types.is_numeric_dtype(s):
            nn = s.dropna()
            n_numeric_cells += len(nn)
            summ = (f"{fnum(nn.mean(), 2)} ± {fnum(nn.std(), 2)}；中位數 {fnum(nn.median(), 2)} "
                    f"[{fnum(nn.min(), 2)}, {fnum(nn.max(), 2)}]") if len(nn) else "—"
            sv = sentinels.get(str(c))
            clean_s = s[~s.isin([float(k) for k in sv])] if sv else s
            if kind == "numeric":
                no = extreme_outliers(clean_s)
                n_outlier_cells += no
                if no:
                    flags.append(f"極端值 {no}")
            if sv:
                n_outlier_cells += sum(sv.values())
                flags.append("疑似缺失代碼 " + ", ".join(f"{k}×{v}" for k, v in sv.items()))
                issues.append({"level": "warn", "text": f"欄位「{c}」出現疑似缺失代碼 {', '.join(sv)}（遠離其他數值），清理時會轉為缺失值。"})
        else:
            vc = s.value_counts().head(3)
            summ = "；".join(f"{level_str(k)}: {v}" for k, v in vc.items()) or "—"
        if nu <= 1 and n > 1:
            flags.append("常數欄")
            issues.append({"level": "info", "text": f"欄位「{c}」只有一種數值（常數），對分析沒有資訊。"})
        if str(c) in mix:
            flags.append(f"多為數字但有 {mix[str(c)]['n_text']} 個文字→整欄當類別")
        elif kind == "text":
            flags.append("ID/自由文字")
        if str(c) in tok:
            flags.append("缺失代碼 " + ", ".join(f"{k}×{v}" for k, v in list(tok[str(c)].items())[:4]))
        if str(c) in inv:
            flags.append(f"非數值→缺失 {inv[str(c)]['n']}")
        if str(c) in dlim:
            flags.append(f"偵測極限值→缺失 {dlim[str(c)]['n']}")
        if str(c) in fw:
            flags.append(f"全形→半形 {fw[str(c)]['n']}")
        if str(c) in par:
            flags.append(f"括號→負數 {par[str(c)]['n']}")
        pct = round(100 * nm / n, 1) if n else 0
        if pct >= 50:
            issues.append({"level": "warn", "text": f"欄位「{c}」缺失 {pct}%，自動清理時會被刪除（可在自訂模式調整門檻）。"})
        elif pct >= 20:
            if str(c) in dlim:
                issues.append({"level": "warn", "text": f"欄位「{c}」缺失 {pct}%，其中 {dlim[str(c)]['n']} 個是偵測極限值（見下方說明，不宜直接插補），其餘可用 MICE 鏈式方程插補。"})
            else:
                issues.append({"level": "warn", "text": f"欄位「{c}」缺失 {pct}%，建議使用 MICE 鏈式方程插補。"})
        cols.append({"name": str(c), "kind": kind, "n_missing": nm, "pct_missing": pct, "n_unique": nu,
                     "summary": summ, "flags": "；".join(flags)})

    if n_dup:
        issues.insert(0, {"level": "warn", "text": f"發現 {n_dup} 列完全重複的資料。"})
    for c, info in mix.items():
        if c in df.columns:
            issues.append({"level": "warn", "text": (
                f"欄位「{c}」有 {info['pct_num']}%（{info['n_num']} 筆）是數字，但有 {info['n_text']} 個文字"
                f"（{'、'.join(info['examples'])}），所以整欄被當成類別變數，不能做 t 檢定、迴歸等數值分析。"
                "若它應該是數值變數，請在原始檔修正這些文字後重新上傳。")})
    for c, info in inv.items():
        if c in df.columns:
            issues.append({"level": "warn", "text": f"欄位「{c}」有 {info['n']} 個非數值內容（例：{', '.join(info['examples'])}），已視為缺失。"})
    for c, info in dlim.items():
        if c in df.columns:
            issues.append({"level": "warn", "text": (
                f"欄位「{c}」有 {info['n']} 個偵測極限值（{'、'.join(info['examples'])}），目前視為缺失。"
                "這不是隨機缺失：例如「<0.1」代表數值低於 0.1，插補可能補出比 0.1 還高的值。"
                "建議在原始檔代入數值（常用偵測極限 ÷ 2 或 ÷ √2）後重新上傳，或改用設限資料（censored）方法分析。")})
    for c, info in par.items():
        if c in df.columns:
            issues.append({"level": "info", "text": (
                f"欄位「{c}」有 {info['n']} 個括號數字（{'、'.join(info['examples'])}），已依會計記法轉為負數，"
                "例如 (5) → -5。若括號是別的意思（備註、單位等），請在原始檔修正。")})
    for c, info in fw.items():
        if c in df.columns:
            issues.append({"level": "info", "text": f"欄位「{c}」有 {info['n']} 個全形數字（{'、'.join(info['examples'])}），已自動轉為半形數值。"})
    if n_missing and complete_cases < 0.7 * n:
        issues.append({"level": "warn", "text": f"只有 {complete_cases} 列（{round(100 * complete_cases / max(n, 1), 1)}%）是完整案例，直接刪除缺失會損失大量樣本，建議插補。"})

    # 能力值（A–E）
    completeness = 100 * (1 - n_missing / n_cells) if n_cells else 0
    dup_pct = 100 * n_dup / n if n else 0
    n_invalid = sum(v["n"] for v in inv.values())
    n_mixed = sum(v["n_text"] for c, v in mix.items() if c in df.columns)
    nonmiss = max(n_cells - n_missing + n_invalid, 1)
    consistency = 100 * (1 - (n_invalid + n_mixed) / nonmiss)
    validity = 100 * (1 - n_outlier_cells / max(n_numeric_cells, 1))
    cc_pct = 100 * complete_cases / n if n else 0
    stand = [
        {"label": "完整性", "grade": _grade(completeness, [99, 95, 90, 80]), "detail": f"完整率 {completeness:.1f}%"},
        {"label": "唯一性", "grade": "A" if n_dup == 0 else _grade(dup_pct, [1, 5, 10, 20], False), "detail": f"重複 {n_dup} 列"},
        {"label": "一致性", "grade": _grade(consistency, [99.9, 99, 97, 90]), "detail": f"型態不符 {n_invalid + n_mixed} 格"},
        {"label": "合理性", "grade": _grade(validity, [99.5, 99, 98, 95]), "detail": f"極端值/代碼 {n_outlier_cells} 格"},
        {"label": "完整案例", "grade": _grade(cc_pct, [95, 85, 70, 50]), "detail": f"{cc_pct:.1f}% 列無缺失"},
        {"label": "樣本量", "grade": _grade(n, [500, 200, 100, 30]), "detail": f"n = {n}"},
    ]
    for s in stand:
        s["score"] = SCORE[s["grade"]]

    # 缺失組合
    miss_cols = [c for c in df.columns if na[c].any()]
    patterns = {"title": "缺失組合（前 10 種）", "columns": ["#", "筆數", "%", "缺失的欄位"], "rows": []}
    if miss_cols:
        keys = na[miss_cols].apply(lambda r: tuple(r.values), axis=1)
        vc = keys.value_counts().head(10)
        for i, (k, cnt) in enumerate(vc.items(), 1):
            names = [miss_cols[j] for j, b in enumerate(k) if b]
            patterns["rows"].append([i, int(cnt), round(100 * cnt / n, 1), "、".join(names) if names else "（完整，無缺失）"])

    # 圖
    order = sorted(cols, key=lambda c: c["pct_missing"])
    missing_bar = {
        "data": [{"type": "bar", "orientation": "h", "x": [c["pct_missing"] for c in order], "y": [c["name"] for c in order],
                  "marker": {"color": ["#d00000" if c["pct_missing"] >= 50 else "#ff2d95" if c["pct_missing"] >= 20 else "#7a00a8" for c in order],
                             "line": {"color": "#000", "width": 1}},
                  "text": [f"{c['pct_missing']}%" for c in order], "textposition": "outside", "hovertemplate": "%{y}: %{x}%<extra></extra>"}],
        "layout": {"title": "各欄位缺失率 (%)", "xaxis": {"range": [0, 105], "title": "缺失率 %"},
                   "yaxis": {"automargin": True}, "height": max(320, 22 * len(cols) + 80), "margin": {"l": 120}},
    }
    step = max(1, int(np.ceil(n / 250)))
    sub = na.iloc[::step]
    missing_map = {
        "data": [{"type": "heatmap", "z": sub.astype(int).values.tolist(), "x": [str(c) for c in df.columns],
                  "y": [int(i) + 1 for i in sub.index], "colorscale": [[0, "#fff7e0"], [1, "#4b0082"]], "showscale": False,
                  "hovertemplate": "列 %{y}｜%{x}<br>%{z}<extra>1=缺失</extra>", "xgap": 1}],
        "layout": {"title": "缺失型態矩陣（紫色＝缺失）", "yaxis": {"autorange": "reversed", "title": "列"},
                   "xaxis": {"tickangle": -45, "automargin": True}, "height": max(320, 22 * len(cols) + 80)},
    }

    return to_jsonable({
        "overview": {"n_rows": n, "n_cols": p, "n_cells": n_cells, "n_missing": n_missing,
                     "completeness_pct": round(completeness, 1), "complete_cases": complete_cases,
                     "complete_cases_pct": round(cc_pct, 1), "cols_with_missing": len(miss_cols), "n_duplicates": n_dup},
        "columns": cols, "issues": issues, "stand": stand, "patterns": patterns,
        "mechanism": mechanism_table(df) if n_missing else None,
        "mcar": little_mcar(df) if n_missing else None,
        "sentinels": sentinels,
        "plots": {"missing_bar": missing_bar, "missing_map": missing_map},
    })
