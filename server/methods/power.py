"""樣本數與檢定力計算（不需上傳資料）。"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats
from statsmodels.stats.power import FTestAnovaPower, NormalIndPower, TTestIndPower, TTestPower
from statsmodels.stats.proportion import proportion_effectsize

from ..core import AnalysisError, Result, fnum
from .registry import CAT_PLAN, method, num, sel

TESTS = [["ttest2", "兩獨立組平均數（t 檢定）"], ["paired", "成對平均數（paired t）"], ["anova", "多組平均數（One-way ANOVA）"],
         ["prop2", "兩組比例（卡方）"], ["corr", "相關係數"], ["logrank", "存活分析（Log-rank / Cox）"]]


def _solve(test, alpha, power, n, p):
    """回傳 (n 或 power)。n 為每組人數（ANOVA 為總人數；成對為對數）。"""
    if test == "ttest2":
        return TTestIndPower().solve_power(effect_size=p["d"], nobs1=n, alpha=alpha, power=power, ratio=1.0)
    if test == "paired":
        return TTestPower().solve_power(effect_size=p["d"], nobs=n, alpha=alpha, power=power)
    if test == "anova":
        return FTestAnovaPower().solve_power(effect_size=p["f"], nobs=n, alpha=alpha, power=power, k_groups=p["k"])
    if test == "prop2":
        es = abs(proportion_effectsize(p["p1"], p["p2"]))
        return NormalIndPower().solve_power(effect_size=es, nobs1=n, alpha=alpha, power=power, ratio=1.0)
    if test == "corr":
        C = 0.5 * math.log((1 + p["r"]) / (1 - p["r"]))
        za = stats.norm.ppf(1 - alpha / 2)
        if n is None:
            return ((za + stats.norm.ppf(power)) / C) ** 2 + 3
        return float(stats.norm.cdf(abs(C) * math.sqrt(n - 3) - za))
    if test == "logrank":
        lh = math.log(p["hr"])
        za = stats.norm.ppf(1 - alpha / 2)
        if n is None:
            events = (za + stats.norm.ppf(power)) ** 2 / (0.25 * lh ** 2)
            return events / p["event_rate"] / 2
        events = 2 * n * p["event_rate"]
        return float(stats.norm.cdf(math.sqrt(events * 0.25 * lh ** 2) - za))
    raise AnalysisError("未知的檢定類型")


@method("power", "樣本數 / 檢定力計算", CAT_PLAN, [
    sel("test", "研究設計", TESTS),
    sel("solve", "要計算", [["n", "所需樣本數"], ["power", "檢定力 (power)"]]),
    num("alpha", "顯著水準 α", 0.05, step=0.01),
    num("power_val", "檢定力 1 − β", 0.8, step=0.05, show_if={"solve": ["n"]}),
    num("n", "每組人數（ANOVA 為總人數）", 50, show_if={"solve": ["power"]}),
    num("d", "效果量 Cohen's d", 0.5, help="0.2 小 / 0.5 中 / 0.8 大；d = 平均差 / SD", show_if={"test": ["ttest2", "paired"]}),
    num("f", "效果量 Cohen's f", 0.25, help="0.1 小 / 0.25 中 / 0.4 大", show_if={"test": ["anova"]}),
    num("k", "組數", 3, show_if={"test": ["anova"]}),
    num("p1", "組 1 比例", 0.3, step=0.01, show_if={"test": ["prop2"]}),
    num("p2", "組 2 比例", 0.5, step=0.01, show_if={"test": ["prop2"]}),
    num("r", "預期相關係數 r", 0.3, step=0.05, show_if={"test": ["corr"]}),
    num("hr", "預期風險比 HR", 0.7, step=0.05, show_if={"test": ["logrank"]}),
    num("event_rate", "研究期間預期事件發生比例", 0.5, step=0.05, show_if={"test": ["logrank"]}, help="兩組合計，追蹤結束時發生事件者的比例"),
], "研究設計階段估算所需樣本數或檢定力（雙尾檢定、兩組 1:1 分配）。此功能不需上傳資料。", needs_data=False)
def power(df, p):
    res = Result("樣本數 / 檢定力計算")
    test, solve = p.get("test", "ttest2"), p.get("solve", "n")
    alpha = float(p.get("alpha") or 0.05)
    prm = {k: float(p[k]) for k in ("d", "f", "k", "p1", "p2", "r", "hr", "event_rate") if p.get(k) is not None}
    prm["k"] = int(prm.get("k", 3))
    if not 0 < alpha < 1:
        raise AnalysisError("α 必須介於 0 與 1")
    if test == "prop2" and not (0 < prm.get("p1", 0) < 1 and 0 < prm.get("p2", 0) < 1 and prm["p1"] != prm["p2"]):
        raise AnalysisError("兩組比例需介於 0 與 1 且不相等")
    if test == "corr" and not 0 < abs(prm.get("r", 0)) < 1:
        raise AnalysisError("r 需介於 -1 與 1（不含 0）")
    if test == "logrank" and (prm.get("hr", 1) <= 0 or prm.get("hr") == 1 or not 0 < prm.get("event_rate", 0) <= 1):
        raise AnalysisError("HR 需 > 0 且 ≠ 1；事件比例需介於 0 與 1")
    unit = {"ttest2": "每組", "paired": "對", "anova": "總人數", "prop2": "每組", "corr": "總人數", "logrank": "每組"}[test]
    label = dict(TESTS)[test]
    eff = {"ttest2": f"d = {prm.get('d')}", "paired": f"d = {prm.get('d')}", "anova": f"f = {prm.get('f')}, k = {prm['k']}",
           "prop2": f"p₁ = {prm.get('p1')}, p₂ = {prm.get('p2')}", "corr": f"r = {prm.get('r')}",
           "logrank": f"HR = {prm.get('hr')}, 事件比例 = {prm.get('event_rate')}"}[test]
    if solve == "n":
        pw = float(p.get("power_val") or 0.8)
        n = math.ceil(_solve(test, alpha, pw, None, prm))
        total = n * 2 if unit == "每組" else n
        res.table("計算結果", ["設計", "效果量", "α", "檢定力", "所需樣本數", "總計"], [[label, eff, alpha, pw, f"{n}（{unit}）", total]])
        extra = ""
        if test == "logrank":
            ev = math.ceil((stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(pw)) ** 2 / (0.25 * math.log(prm["hr"]) ** 2))
            extra = f"（需觀察到至少 {ev} 個事件）"
        res.say(f"{label}：在 α = {alpha}、檢定力 {pw} 下，需要 {n} {'人' if unit != '對' else '對'}（{unit}），共 {total} 人{extra}。建議再加上 10–20% 預估流失率。")
        ns = np.unique(np.linspace(max(4, n * 0.25), n * 2, 40).astype(int))
    else:
        n = int(p.get("n") or 50)
        pw = _solve(test, alpha, None, n, prm)
        res.table("計算結果", ["設計", "效果量", "α", f"樣本數（{unit}）", "檢定力"], [[label, eff, alpha, n, fnum(pw)]])
        res.say(f"{label}：{unit} {n} 人時，檢定力為 {pw * 100:.1f}%" + ("（低於 80%，建議增加樣本）" if pw < 0.8 else "。"))
        ns = np.unique(np.linspace(max(4, n * 0.25), n * 2.5, 40).astype(int))
    pws = []
    for x in ns:
        try:
            pws.append(float(_solve(test, alpha, None, int(x), prm)))
        except Exception:  # noqa: BLE001
            pws.append(None)
    res.plot([{"type": "scatter", "mode": "lines", "x": ns.tolist(), "y": pws, "name": "檢定力", "line": {"color": "#7a00a8", "width": 4}},
              {"type": "scatter", "mode": "lines", "x": [int(ns.min()), int(ns.max())], "y": [0.8, 0.8], "name": "80%", "line": {"dash": "dash", "color": "#ff2d95"}}],
             {"title": "檢定力曲線", "xaxis": {"title": f"樣本數（{unit}）"}, "yaxis": {"title": "檢定力", "range": [0, 1.02], "tickformat": ".0%"}}, full=True)
    return res
