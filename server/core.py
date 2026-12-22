"""共用工具：JSON 轉換、數字格式化、結果物件、欄位型態判讀。"""
from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
import pandas as pd

MISSING_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nil", ".", "-", "--", "?", "??", "missing", "miss",
    "#n/a", "#na", "#null!", "#div/0!", "#value!", "na.", "n.a.", "not available", "unknown?",
    "缺", "缺失", "無資料", "不詳", "空白",
}
SENTINEL_CODES = [-9, -99, -999, -9999, -99999, 99, 999, 9999, 99999, 888, 8888, 777]


class AnalysisError(Exception):
    """使用者可理解的分析錯誤（會以 400 回傳訊息）。"""


# ---------------------------------------------------------------- JSON
def to_jsonable(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [to_jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (pd.Series, pd.Index)):
        return [to_jsonable(v) for v in obj.tolist()]
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, (pd.Timestamp,)):
        return None if pd.isna(obj) else obj.isoformat()
    if obj is pd.NaT:
        return None
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return obj


# ---------------------------------------------------------------- 格式化
def fnum(x: Any, d: int = 3) -> Any:
    """數字 → 固定小數字串；None/NaN → None。"""
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return x
    if math.isnan(f):
        return None
    if math.isinf(f):
        return "∞" if f > 0 else "-∞"
    if f != 0 and (abs(f) < 10 ** (-d) or abs(f) >= 1e7):
        return f"{f:.{max(d - 1, 2)}e}"
    return f"{f:.{d}f}"


def fp(p: Any) -> Any:
    if p is None:
        return None
    try:
        p = float(p)
    except (TypeError, ValueError):
        return p
    if math.isnan(p):
        return None
    if p < 0.001:
        return "<0.001"
    return f"{p:.3f}"


def pstr(p: Any) -> str:
    """'p < 0.001' 或 'p = 0.031'。"""
    t = fp(p)
    if t is None:
        return "p = —"
    return f"p < {t[1:]}" if t.startswith("<") else f"p = {t}"


def fci(lo: Any, hi: Any, d: int = 3) -> str:
    a, b = fnum(lo, d), fnum(hi, d)
    if a is None or b is None:
        return "—"
    return f"{a} – {b}"


def stars(p: float | None) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return ""
    return "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""


def sig_text(p: float | None, alpha: float = 0.05) -> str:
    if p is None or (isinstance(p, float) and math.isnan(p)):
        return "無法計算 p 值"
    return f"{pstr(p)}，{'達' if p < alpha else '未達'}統計顯著（α = {alpha}）"


# ---------------------------------------------------------------- 結果物件
class Result:
    def __init__(self, title: str):
        self.title = title
        self.summary: list[str] = []
        self.warnings: list[str] = []
        self.tables: list[dict] = []
        self.plots: list[dict] = []
        self.params_text = ""

    def say(self, text: str) -> "Result":
        self.summary.append(text)
        return self

    def warn(self, text: str) -> "Result":
        if text not in self.warnings:
            self.warnings.append(text)
        return self

    def table(self, title: str, columns: list, rows: list, note: str | None = None) -> "Result":
        self.tables.append({"title": title, "columns": columns, "rows": rows, "note": note})
        return self

    def plot(self, data: list, layout: dict, full: bool = False, height: int | None = None) -> "Result":
        fig = {"data": data, "layout": layout, "full": full}
        if height:
            fig["height"] = height
        self.plots.append(fig)
        return self

    def to_dict(self) -> dict:
        return to_jsonable({
            "title": self.title, "summary": self.summary, "warnings": self.warnings,
            "tables": self.tables, "plots": self.plots, "params_text": self.params_text,
        })


# ---------------------------------------------------------------- 型態判讀
def is_missing_token(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and v.strip().lower() in MISSING_TOKENS


_num_re = re.compile(r"^[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?$")

# 全形 ASCII（！～）→ 半形、全形空白、數學減號 U+2212 → "-"。只轉這些，不用 NFKC（它會把 10² 變成 102）。
_HALF = str.maketrans({**{chr(c): chr(c - 0xFEE0) for c in range(0xFF01, 0xFF5F)}, "　": " ", "−": "-"})
# 偵測極限值：<0.1、<= 5、≤5、>1000（全形 ＜ 已先轉半形），以及沒有數字的 <LOD、BLQ 等
_DL_RE = re.compile(r"^(<=?|>=?|≤|≥)\s*[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?$")
_DL_WORDS = {"<lod", "<loq", "<lloq", ">uloq", "<dl", "<mdl", "blq", "bql", "bdl", "blod", "bloq"}


def _counts(s: pd.Series, k: int = 5) -> list[str]:
    return [f"{v}×{n}" for v, n in s.astype(str).value_counts().head(k).items()]


def parse_numeric(s: pd.Series) -> tuple[pd.Series, dict]:
    """把字串欄轉數值；回傳 (數值序列, 轉換紀錄)。

    紀錄：bad＝無法轉換的文字、dl＝偵測極限值（不是數字，視為缺失）、
    fullwidth＝全形數字轉半形、paren＝括號數字轉負數（會計記法）。各附 *_examples。
    """
    has = s.notna()
    orig = s.astype(str).str.strip()
    half = orig.map(lambda t: t.translate(_HALF).strip())
    cleaned = half.str.replace(",", "", regex=False)
    paren = cleaned.str.match(r"^\(.*\)$")
    cleaned = cleaned.str.replace(r"^\((.*)\)$", r"-\1", regex=True)  # (12) → -12
    num = pd.to_numeric(cleaned.where(has), errors="coerce")
    ok = has & num.notna()
    fail = has & num.isna()
    dl = fail & half.map(lambda t: bool(_DL_RE.match(t)) or t.lower() in _DL_WORDS)
    bad = fail & ~dl
    fw = ok & (half != orig)
    pr = ok & paren
    info = {"bad": int(bad.sum()), "dl": int(dl.sum()), "fullwidth": int(fw.sum()), "paren": int(pr.sum()),
            "bad_examples": [str(x) for x in orig[bad].value_counts().head(5).index],
            "dl_examples": _counts(orig[dl]), "fullwidth_examples": _counts(orig[fw], 3),
            "paren_examples": _counts(orig[pr], 3)}
    return num, info


def try_numeric(s: pd.Series) -> tuple[pd.Series, int]:
    """把字串欄轉數值；回傳 (數值序列, 無法轉換的非缺失值個數)。"""
    num, info = parse_numeric(s)
    return num, info["bad"] + info["dl"]


def column_kind(s: pd.Series) -> str:
    nn = s.dropna()
    nu = nn.nunique()
    if pd.api.types.is_datetime64_any_dtype(s):
        return "datetime"
    if pd.api.types.is_bool_dtype(s):
        return "binary"
    if pd.api.types.is_numeric_dtype(s):
        if nu == 2:
            return "binary"
        return "numeric"
    if nu == 2:
        return "binary"
    if len(nn) > 0 and nu > max(30, 0.5 * len(nn)):
        return "text"
    return "categorical"


def col_meta(df: pd.DataFrame) -> list[dict]:
    out = []
    for c in df.columns:
        s = df[c]
        nn = s.dropna()
        kind = column_kind(s)
        nu = int(nn.nunique())
        levels = None
        if nu <= 50:
            if isinstance(s.dtype, pd.CategoricalDtype) and s.dtype.ordered:
                lv = sorted_levels(s)
            else:
                try:
                    lv = sorted(nn.unique().tolist(), key=lambda x: (isinstance(x, str), x))
                except TypeError:
                    lv = sorted(map(str, nn.unique().tolist()))
            levels = [level_str(v) for v in lv]
        out.append({
            "name": str(c), "kind": kind, "n_unique": nu, "n_missing": int(s.isna().sum()),
            "is_numeric": bool(pd.api.types.is_numeric_dtype(s)), "levels": levels,
        })
    return out


def level_str(v: Any) -> str:
    if isinstance(v, (float, np.floating)) and float(v).is_integer():
        return str(int(v))
    return str(v)


# ---------------------------------------------------------------- 取資料
def need_cols(df: pd.DataFrame, cols: list[str]) -> None:
    missing = [c for c in cols if c and c not in df.columns]
    if missing:
        raise AnalysisError(f"找不到欄位：{', '.join(missing)}（若剛清理過資料，部分欄位可能已被刪除）")


def numeric(df: pd.DataFrame, col: str) -> pd.Series:
    s = df[col]
    if pd.api.types.is_numeric_dtype(s):
        return s.astype(float)
    num, bad = try_numeric(s)
    if num.notna().sum() == 0:
        raise AnalysisError(f"欄位「{col}」不是數值變數")
    return num


def complete(df: pd.DataFrame, cols: list[str], res: Result | None = None) -> pd.DataFrame:
    cols = [c for c in dict.fromkeys(cols) if c]
    need_cols(df, cols)
    sub = df[cols]
    out = sub.dropna()
    dropped = len(sub) - len(out)
    if res is not None and dropped > 0:
        res.warn(f"已排除 {dropped} 筆含缺失值的觀測（完整案例分析）。建議先到第3部清理缺失值。")
    return out


def group_labels(s: pd.Series) -> pd.Series:
    if isinstance(s.dtype, pd.CategoricalDtype):
        s = s.astype(object)  # 純文字，避免 groupby 出現空的類別
    return s.map(level_str)


def sorted_levels(s: pd.Series) -> list:
    if isinstance(s.dtype, pd.CategoricalDtype) and s.dtype.ordered:
        present = set(s.dropna().unique().tolist())  # 有順序的類別（例如切分產生的 低 → 高）依定義順序
        return [c for c in s.dtype.categories if c in present]
    vals = s.dropna().unique().tolist()
    try:
        vals = sorted(vals)
    except TypeError:
        vals = sorted(vals, key=str)
    return vals


def binary_event(s: pd.Series, positive: str | None, name: str) -> tuple[pd.Series, str]:
    """把二元欄轉為 0/1；回傳 (0/1 序列, 陽性類別名稱)。"""
    lv = sorted_levels(s)
    if len(lv) != 2:
        raise AnalysisError(f"「{name}」必須剛好 2 個類別（目前 {len(lv)} 個：{', '.join(map(level_str, lv[:8]))}）")
    labels = [level_str(v) for v in lv]
    if positive and positive in labels:
        pos = lv[labels.index(positive)]
    elif set(labels) == {"0", "1"}:
        pos = lv[labels.index("1")]
    else:
        pos = lv[1]
    return (s == pos).astype(float).where(s.notna()), level_str(pos)


def fisher_rxc(table) -> float:
    """r×c Fisher 精確檢定 p 值。SciPy < 1.15（瀏覽器版）只支援 2×2，改以固定邊際的蒙地卡羅抽樣估計。"""
    from scipy import stats
    t = np.asarray(table)
    try:
        return float(stats.fisher_exact(t).pvalue)
    except ValueError:
        pass
    t = t[t.sum(axis=1) > 0][:, t.sum(axis=0) > 0].astype(int)
    dist = stats.random_table(t.sum(axis=1), t.sum(axis=0))
    n = 50000
    sims = dist.rvs(n, random_state=np.random.default_rng(20261210))
    lp, obs = dist.logpmf(sims), dist.logpmf(t)
    return float((np.sum(lp <= obs + 1e-7) + 1) / (n + 1))


def parse_number_list(text: str | None) -> list[float]:
    if not text:
        return []
    out = []
    for tok in re.split(r"[,\s，、;]+", str(text).strip()):
        if not tok:
            continue
        try:
            out.append(float(tok))
        except ValueError:
            continue
    return out
