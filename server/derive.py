"""衍生變數：把連續變數依切點切成有順序的類別變數（中位數、分位數、自訂、最佳切點共用）。"""
from __future__ import annotations

import numpy as np
import pandas as pd

SUFFIX = {"median": "med", "mean": "mean", "tertile": "t3", "quartile": "q4", "custom": "cut", "opt_surv": "opt", "opt_binary": "opt"}
PREFIX = {"tertile": "T", "quartile": "Q"}


def default_name(var: str, method: str) -> str:
    return f"{var}_{SUFFIX.get(method, 'grp')}"


def fmt_cut(c: float, digits: int = 3) -> str:
    if not np.isfinite(c):
        return str(c)
    if abs(c) >= 1000:
        return f"{c:.{max(0, digits - 3)}f}"
    if abs(c) >= 0.001 or c == 0:
        return f"{c:.{digits}f}".rstrip("0").rstrip(".")
    return f"{c:.{digits}g}"


def make_labels(cuts: list[float], style: str = "zh", method: str = "custom") -> list[str]:
    """2 組：低 (≤ c) / 高 (> c)；多組：T1 (≤ a)、T2 (a, b]、T3 (> b)。區間一律「左開右閉」，與 x ≤ c 歸低組一致。"""
    for digits in (3, 4, 6, 10):
        f = [fmt_cut(c, digits) for c in cuts]
        if len(set(f)) == len(f):
            break
    k = len(cuts) + 1
    if k == 2:
        if style == "range":
            return [f"≤ {f[0]}", f"> {f[0]}"]
        lo, hi = ("Low", "High") if style == "en" else ("低", "高")
        return [f"{lo} (≤ {f[0]})", f"{hi} (> {f[0]})"]
    pre = PREFIX.get(method, "G")
    out = []
    for i in range(k):
        rng = f"≤ {f[0]}" if i == 0 else (f"> {f[-1]}" if i == k - 1 else f"({f[i - 1]}, {f[i]}]")
        out.append(rng if style == "range" else (f"{pre}{i + 1} ({rng})" if not rng.startswith("(") else f"{pre}{i + 1} {rng}"))
    return out


def apply_cut(x: pd.Series, cuts: list[float], labels: list[str]) -> pd.Series:
    """x ≤ c1 → 第 1 組；c1 < x ≤ c2 → 第 2 組 …；缺失值維持缺失。回傳有順序的類別（低 → 高）。"""
    xv = pd.to_numeric(x, errors="coerce").to_numpy(dtype=float)
    codes = np.searchsorted(np.asarray(cuts, dtype=float), xv, side="left")
    codes = np.where(np.isnan(xv), -1, codes)
    return pd.Series(pd.Categorical.from_codes(codes, categories=labels, ordered=True), index=x.index)


def apply_rule(df: pd.DataFrame, name: str, rule: dict) -> bool:
    if df is None or rule["source"] not in df.columns:
        return False
    df[name] = apply_cut(df[rule["source"]], rule["cuts"], rule["labels"])
    return True
