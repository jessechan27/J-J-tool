"""缺失值清理：產生 Clean Data 與清理報告。"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.experimental import enable_iterative_imputer  # noqa: F401
from sklearn.impute import IterativeImputer, KNNImputer

from .core import column_kind, fnum, level_str
from .quality import detect_sentinels


_KIND_ZH = {"numeric": "數值", "categorical": "類別", "binary": "二元", "text": "文字/ID", "datetime": "日期"}


def _kind_zh(s: pd.Series) -> str:
    k = column_kind(s)
    return _KIND_ZH.get(k, k)


def _stats(df: pd.DataFrame) -> dict:
    cells = df.shape[0] * df.shape[1]
    nm = int(df.isna().sum().sum())
    return {"n_rows": int(len(df)), "n_cols": int(df.shape[1]), "n_missing": nm,
            "completeness_pct": round(100 * (1 - nm / cells), 1) if cells else 0}


def _is_integer_like(s: pd.Series) -> bool:
    nn = s.dropna()
    return len(nn) > 0 and bool(np.all(np.isclose(nn, np.round(nn))))


def _token_step(meta: dict, dlim: dict) -> dict:
    """讀檔時已把空白、NA、? 等轉成缺失，這裡只記錄到報告。"""
    n_tok = sum(sum(v.values()) for v in meta.get("token_counts", {}).values())
    n_inv = sum(v["n"] for v in meta.get("invalid_counts", {}).values())
    n_dl = sum(v["n"] for v in dlim.values())
    return {"action": "缺失代碼標準化", "detail": "空白、NA、N/A、.、?、null 等統一轉為缺失值；數值欄中的文字轉為缺失"
            + ("；<0.1、>1000 等偵測極限值也轉為缺失" if n_dl else ""),
            "count": f"{n_tok} 個代碼＋{n_inv} 個非數值" + (f"＋{n_dl} 個偵測極限值" if n_dl else "")}


def _convert_sentinels(df: pd.DataFrame) -> dict:
    """把 -999 / 9999 等數值缺失代碼轉成缺失（直接改 df），回傳報告步驟。"""
    sent = detect_sentinels(df)
    total = 0
    for c, codes in sent.items():
        mask = df[c].isin([float(k) for k in codes])
        total += int(mask.sum())
        df.loc[mask, c] = np.nan
    return {"action": "數值缺失代碼", "detail": ("轉換：" + "；".join(f"{c}({', '.join(v)})" for c, v in sent.items())) if sent else "未發現 -999 / 9999 等代碼",
            "count": total}


def _drop_missing_rows(raw: pd.DataFrame, meta: dict, opts: dict) -> tuple[pd.DataFrame, dict]:
    """自訂模式：勾選的欄位只要有缺失就刪除該列；其他欄位不刪、不插補。"""
    cols = [c for c in dict.fromkeys(opts.get("drop_na") or []) if c in raw.columns]
    dlim = {c: v for c, v in meta.get("detect_limits", {}).items() if c in raw.columns}

    df = raw.copy()
    before = _stats(df)
    steps = [_token_step(meta, dlim), _convert_sentinels(df)]
    warnings: list[str] = []
    col_rows: dict[str, list] = {}

    n0 = len(df)
    if cols:
        for c in cols:
            nm = int(df[c].isna().sum())
            col_rows[c] = [c, _kind_zh(raw[c]), nm, f"{100 * nm / n0:.1f}%" if n0 else "0.0%",
                           "刪除含缺失列", "此欄有缺失的列已刪除" if nm else "沒有缺失，未刪除任何列"]
        m = df[cols].isna().any(axis=1)
        df = df[~m].reset_index(drop=True)
        steps.append({"action": "刪除勾選欄位有缺失的列", "detail": "、".join(cols), "count": int(m.sum())})
    else:
        warnings.append("沒有勾選任何欄位，沒有刪除任何列。")

    after = _stats(df)
    if after["n_missing"]:
        warnings.append(f"沒勾選的欄位仍有 {after['n_missing']} 個缺失格（未處理），分析時用到這些欄位的列會以完整案例方式排除。")
    if before["n_rows"] and after["n_rows"] < 0.7 * before["n_rows"]:
        warnings.append(f"清理後只剩 {after['n_rows']} / {before['n_rows']} 列，樣本流失較多，請確認勾選的欄位是否合適。")

    report = {
        "mode": "custom", "before": before, "after": after, "steps": steps, "warnings": warnings,
        "columns": {"title": "各欄位處理方式", "columns": ["欄位", "型態", "缺失數", "缺失率", "處理方式", "說明"],
                    "rows": list(col_rows.values())},
    }
    return df, report


def clean_dataset(raw: pd.DataFrame, meta: dict, opts: dict) -> tuple[pd.DataFrame, dict]:
    mode = opts.get("mode", "auto")
    if mode == "custom":
        return _drop_missing_rows(raw, meta, opts)
    mode = "auto"
    o = dict(drop_duplicates=True, col_missing_threshold=50, row_missing_threshold=50,
             numeric_method="auto", categorical_method="auto", outliers="none", add_indicators=False)
    skip = [c for c in dict.fromkeys(opts.get("skip") or []) if c in raw.columns]
    protected = [c for c in (opts.get("protected") or []) if c in raw.columns and c not in skip]
    dlim = {c: v for c, v in meta.get("detect_limits", {}).items() if c in raw.columns}

    df = raw.copy()
    before = _stats(df)
    steps: list[dict] = []
    warnings: list[str] = []
    col_rows: dict[str, list] = {}

    # 1. 缺失代碼（讀檔時已處理）
    steps.append(_token_step(meta, dlim))

    # 2. 數值缺失代碼 -999 等
    steps.append(_convert_sentinels(df))

    # 3. 重複列
    if o["drop_duplicates"]:
        dup = df.duplicated()
        nd = int(dup.sum())
        df = df[~dup].reset_index(drop=True)
        steps.append({"action": "移除重複列", "detail": "完全相同的列只保留第一筆", "count": nd})

    if skip:
        steps.append({"action": "跳過指定欄位", "detail": f"{'、'.join(skip)}：不刪欄、不因它們刪列、不插補，缺失值原樣保留",
                      "count": len(skip)})

    # 4. 高缺失欄
    thr_c = o["col_missing_threshold"]
    pct_col = df.isna().mean() * 100
    drop_cols = [c for c in df.columns if pct_col[c] > thr_c and c not in protected and c not in skip]
    if drop_cols:
        df = df.drop(columns=drop_cols)
        for c in drop_cols:
            col_rows[c] = [c, _kind_zh(raw[c]), int(raw[c].isna().sum()), f"{pct_col[c]:.1f}%", "刪除欄位", f"缺失率 > {thr_c:g}%"]
    steps.append({"action": f"刪除缺失率 > {thr_c:g}% 的欄位", "detail": "、".join(drop_cols) if drop_cols else "無", "count": len(drop_cols)})

    # 5. 高缺失列
    thr_r = o["row_missing_threshold"]
    basis = [c for c in df.columns if c not in skip]  # 跳過的欄位不算進列缺失率
    row_pct = df[basis].isna().mean(axis=1) * 100 if basis else pd.Series(0.0, index=df.index)
    drop_r = row_pct > thr_r
    df = df[~drop_r].reset_index(drop=True)
    steps.append({"action": f"刪除缺失率 > {thr_r:g}% 的列", "detail": "這些受試者大部分資料都缺失，插補不可靠", "count": int(drop_r.sum())})

    # 6. 保護欄位（結果變數）缺失 → 剔除
    if protected:
        prot = [c for c in protected if c in df.columns]
        m = df[prot].isna().any(axis=1)
        df = df[~m].reset_index(drop=True)
        steps.append({"action": "結果變數缺失者剔除", "detail": f"保護欄位：{'、'.join(prot)}（結果變數不做插補，以免製造假資料）", "count": int(m.sum())})
        for c in prot:
            col_rows.setdefault(c, [c, _kind_zh(raw[c]), int(raw[c].isna().sum()), f"{100 * raw[c].isna().mean():.1f}%", "保護（不插補）", "缺失列已剔除"])

    # 缺失指標
    pre_missing = {c: df[c].isna() for c in df.columns}
    if o["add_indicators"]:
        added = []
        for c in list(df.columns):
            if pre_missing[c].any() and c not in protected and c not in skip:
                df[f"{c}_missing"] = pre_missing[c].astype(int)
                added.append(f"{c}_missing")
        steps.append({"action": "新增缺失指標欄", "detail": "、".join(added) if added else "無", "count": len(added)})

    # 7. 分類欄位
    num_cols, bin_num_cols, cat_cols, other_cols = [], [], [], []
    for c in df.columns:
        if c.endswith("_missing") and o["add_indicators"]:
            continue
        k = column_kind(df[c])
        if pd.api.types.is_numeric_dtype(df[c]):
            (bin_num_cols if k == "binary" else num_cols).append(c)
        elif k in ("categorical", "binary"):
            cat_cols.append(c)
        else:
            other_cols.append(c)
    n = len(df)

    def pct(c):
        return 100 * df[c].isna().sum() / n if n else 0

    # 8. 數值插補
    nm_method = o["numeric_method"]
    targets = [c for c in num_cols if df[c].isna().any() and c not in protected and c not in skip]
    mice_targets, simple = [], {}
    if nm_method == "drop" and targets:
        m = df[targets].isna().any(axis=1)
        df = df[~m].reset_index(drop=True)
        n = len(df)
        steps.append({"action": "數值變數：刪除含缺失的列", "detail": "Listwise deletion", "count": int(m.sum())})
        for c in targets:
            col_rows[c] = [c, "數值", int(pre_missing[c].sum()), "", "刪除含缺失列", ""]
        targets = []
    for c in targets:
        p = pct(c)
        meth = nm_method
        if meth == "auto":
            meth = "median" if p <= 5 else "mice"
        if meth == "mice" and len(num_cols) + len(bin_num_cols) < 2:
            meth = "median"
            warnings.append(f"「{c}」：數值變數不足以建立 MICE 模型，改用中位數插補。")
        if meth in ("mice", "knn"):
            mice_targets.append((c, meth))
        else:
            simple[c] = meth

    for c, meth in simple.items():
        if meth == "none":
            col_rows[c] = [c, "數值", int(pre_missing[c].sum()), f"{pct(c):.1f}%", "不處理", "保留缺失"]
            continue
        val = df[c].median() if meth == "median" else df[c].mean()
        nmiss = int(df[c].isna().sum())
        p = pct(c)
        df[c] = df[c].fillna(val)
        col_rows[c] = [c, "數值", nmiss, f"{p:.1f}%", "中位數插補" if meth == "median" else "平均數插補", f"填入 {fnum(val, 3)}"]

    # 二元數值欄：缺失 > 10% 一起放進 MICE，之後四捨五入到原本的兩個值
    bin_mice = []
    for c in bin_num_cols:
        if not df[c].isna().any() or c in protected or c in skip:
            continue
        p = pct(c)
        cm = o["categorical_method"]
        if cm == "auto" and p > 10 and len(num_cols) >= 1:
            bin_mice.append(c)
        elif cm in ("auto", "mode", "unknown"):
            val = df[c].mode().iloc[0]
            nmiss = int(df[c].isna().sum())
            df[c] = df[c].fillna(val)
            col_rows[c] = [c, "二元(數值)", nmiss, f"{p:.1f}%", "眾數插補", f"填入 {level_str(val)}" + ("（數值欄無法新增 Unknown，改用眾數）" if cm == "unknown" else "")]
        elif cm == "drop":
            m = df[c].isna()
            df = df[~m].reset_index(drop=True)
            col_rows[c] = [c, "二元(數值)", int(m.sum()), f"{p:.1f}%", "刪除含缺失列", ""]
        else:
            col_rows[c] = [c, "二元(數值)", int(df[c].isna().sum()), f"{p:.1f}%", "不處理", "保留缺失"]
    n = len(df)

    if mice_targets or bin_mice:
        preds = [c for c in num_cols + bin_num_cols if df[c].notna().sum() > 0 and c not in skip]
        X = df[preds].astype(float)
        before_na = X.isna()
        use_knn = any(m == "knn" for _, m in mice_targets) and not any(m == "mice" for _, m in mice_targets)
        if use_knn:
            mu, sd = X.mean(), X.std().replace(0, 1)
            Z = (X - mu) / sd
            imp = KNNImputer(n_neighbors=5).fit_transform(Z)
            Xi = pd.DataFrame(imp, columns=preds, index=X.index) * sd + mu
            label = "KNN 近鄰插補 (k=5)"
        else:
            imp = IterativeImputer(max_iter=15, random_state=20261210, sample_posterior=False, skip_complete=True)
            Xi = pd.DataFrame(imp.fit_transform(X), columns=preds, index=X.index)
            label = "MICE 鏈式方程插補（迭代貝氏迴歸，單次插補）"
        for c, _ in mice_targets:
            lo, hi = df[c].min(), df[c].max()
            vals = Xi[c].clip(lo, hi)
            if _is_integer_like(df[c]):
                vals = vals.round()
            nmiss = int(before_na[c].sum())
            p = 100 * nmiss / n if n else 0
            df[c] = df[c].where(~before_na[c], vals)
            col_rows[c] = [c, "數值", nmiss, f"{p:.1f}%", label, f"以其他 {len(preds) - 1} 個數值變數預測，限制於觀測範圍 [{fnum(lo, 2)}, {fnum(hi, 2)}]"]
        for c in bin_mice:
            levels = sorted(df[c].dropna().unique())
            vals = Xi[c].map(lambda v: min(levels, key=lambda L: abs(L - v)))
            nmiss = int(before_na[c].sum())
            df[c] = df[c].where(~before_na[c], vals)
            col_rows[c] = [c, "二元(數值)", nmiss, f"{100 * nmiss / n:.1f}%", "MICE 插補（取最接近類別）", f"類別 {', '.join(level_str(x) for x in levels)}"]

    # 9. 類別插補
    for c in cat_cols:
        if c in protected or c in skip or not df[c].isna().any():
            continue
        p = pct(c)
        nmiss = int(df[c].isna().sum())
        meth = o["categorical_method"]
        if meth == "auto":
            meth = "mode" if p <= 10 else "unknown"
        if meth == "mode":
            val = df[c].mode().iloc[0]
            df[c] = df[c].fillna(val)
            col_rows[c] = [c, "類別", nmiss, f"{p:.1f}%", "眾數插補", f"填入「{val}」"]
        elif meth == "unknown":
            df[c] = df[c].fillna("Unknown")
            col_rows[c] = [c, "類別", nmiss, f"{p:.1f}%", "新增類別 Unknown", "保留「資訊缺失」本身的訊息"]
        elif meth == "drop":
            m = df[c].isna()
            df = df[~m].reset_index(drop=True)
            col_rows[c] = [c, "類別", nmiss, f"{p:.1f}%", "刪除含缺失列", ""]
        else:
            col_rows[c] = [c, "類別", nmiss, f"{p:.1f}%", "不處理", "保留缺失"]
        n = len(df)

    for c in other_cols:
        if df[c].isna().any() and c not in skip:
            col_rows[c] = [c, _kind_zh(df[c]), int(df[c].isna().sum()), f"{pct(c):.1f}%", "不處理", "ID / 文字 / 日期欄不插補"]
            warnings.append(f"「{c}」為 ID / 文字 / 日期欄，未插補，仍有 {int(df[c].isna().sum())} 個缺失。")

    # 10. 離群值
    if o["outliers"] == "winsorize":
        changed = 0
        for c in num_cols:
            if c not in df.columns:
                continue
            lo, hi = df[c].quantile([0.01, 0.99])
            m = (df[c] < lo) | (df[c] > hi)
            changed += int(m.sum())
            df[c] = df[c].clip(lo, hi)
        steps.append({"action": "Winsorize 離群值", "detail": "數值變數截尾於第 1 與第 99 百分位", "count": changed})

    for c in skip:
        if c in df.columns:
            nm = int(df[c].isna().sum())
            col_rows[c] = [c, _kind_zh(df[c]), nm, f"{pct(c):.1f}%", "跳過（不處理）", "使用者指定，缺失值原樣保留"]
    for c, info in dlim.items():
        if c in col_rows and "插補" in col_rows[c][4]:
            warnings.append(f"「{c}」有 {info['n']} 個偵測極限值（{'、'.join(info['examples'])}）被當成缺失並插補了。"
                            "這類缺失不是隨機的，插補值可能高於偵測極限；建議在原始檔代入數值（偵測極限 ÷ 2 或 ÷ √2）後重新上傳，"
                            "或把這欄設為「跳過」。")

    imputed = sum(1 for r in col_rows.values() if "插補" in r[4])
    steps.append({"action": "插補缺失值", "detail": f"共 {imputed} 個欄位完成插補（詳見下表）", "count": imputed})
    after = _stats(df)
    if after["n_missing"]:
        n_skip = sum(int(df[c].isna().sum()) for c in skip if c in df.columns)
        warnings.append(f"清理後仍有 {after['n_missing']} 個缺失格（未插補的欄位"
                        + (f"，其中 {n_skip} 格在你指定跳過的欄位" if n_skip else "")
                        + "），分析時用到這些欄位的列會以完整案例方式排除。")
    if before["n_rows"] and after["n_rows"] < 0.7 * before["n_rows"]:
        warnings.append(f"清理後只剩 {after['n_rows']} / {before['n_rows']} 列，樣本流失較多，請確認門檻設定是否合適。")

    report = {
        "mode": mode, "before": before, "after": after, "steps": steps, "warnings": warnings,
        "columns": {"title": "各欄位處理方式", "columns": ["欄位", "型態", "缺失數", "缺失率", "處理方式", "說明"],
                    "rows": list(col_rows.values())},
    }
    return df, report
