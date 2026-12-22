"""分析方法登錄表：每個方法宣告參數，前端依此自動產生表單。"""
from __future__ import annotations

from typing import Callable

METHODS: dict[str, dict] = {}

CAT_DESC = "① 描述統計"
CAT_PARA = "② 有母數檢定"
CAT_NONP = "③ 無母數檢定"
CAT_CATE = "④ 類別資料"
CAT_CORR = "⑤ 相關與迴歸"
CAT_SURV = "⑥ 存活分析"
CAT_DIAG = "⑦ 診斷與一致性"
CAT_PLAN = "⑧ 研究設計"


def method(mid: str, name: str, category: str, params: list[dict], description: str = "", needs_data: bool = True):
    def deco(fn: Callable):
        METHODS[mid] = {"id": mid, "name": name, "category": category, "params": params,
                        "description": description, "needs_data": needs_data, "fn": fn}
        return fn
    return deco


def public_specs() -> list[dict]:
    from .examples import EXAMPLES
    return [{**{k: v for k, v in m.items() if k != "fn"}, "example": EXAMPLES.get(m["id"])} for m in METHODS.values()]


# ---------- 參數建構小工具 ----------
def col(name, label, filter="any", required=True, help=None, **kw):
    return dict(name=name, label=label, type="column", filter=filter, required=required, help=help, **kw)


def cols(name, label, filter="any", required=True, min_count=1, help=None, **kw):
    return dict(name=name, label=label, type="columns", filter=filter, required=required, min_count=min_count, help=help, **kw)


def sel(name, label, options, default=None, help=None, **kw):
    return dict(name=name, label=label, type="select", options=options,
                default=default if default is not None else options[0][0], help=help, **kw)


def num(name, label, default=None, help=None, **kw):
    return dict(name=name, label=label, type="number", default=default, help=help, **kw)


def text(name, label, default="", help=None, placeholder="", **kw):
    return dict(name=name, label=label, type="text", default=default, help=help, placeholder=placeholder, **kw)


def flag(name, label, default=False, help=None, **kw):
    return dict(name=name, label=label, type="bool", default=default, help=help, **kw)


def level(name, label, column_param, help=None, **kw):
    return dict(name=name, label=label, type="level", column_param=column_param, help=help, **kw)


ALT = sel("alternative", "對立假設", [["two-sided", "雙尾 (≠)"], ["greater", "單尾 (>)"], ["less", "單尾 (<)"]])
PADJ = sel("p_adjust", "多重比較校正", [["holm", "Holm"], ["bonferroni", "Bonferroni"], ["fdr_bh", "FDR (Benjamini-Hochberg)"], ["none", "不校正"]])
