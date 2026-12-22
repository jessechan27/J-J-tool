"""Seaborn 圖表工作室：直接呼叫 seaborn 原生函式在伺服器端繪圖。

- 軸層級函式（stripplot、boxplot、histplot…）畫在 plt.subplots() 建立的 ax 上，回傳 fig。
- 圖形層級函式（catplot、displot、relplot、lmplot、pairplot、jointplot、clustermap）回傳
  FacetGrid / PairGrid / JointGrid / ClusterGrid，不是 ax ── 一律以 g.figure 取得 Figure 再輸出。
每張圖同時產生可重現的 Python 程式碼。
"""
from __future__ import annotations

import base64
import io
import os
import sys
import threading
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.axes  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402
import seaborn.objects as so  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, ListedColormap, to_hex  # noqa: E402
from scipy import stats  # noqa: E402

from .core import AnalysisError, level_str, pstr, sorted_levels  # noqa: E402
from .methods.registry import col, cols, flag, num, sel, text  # noqa: E402

LOCK = threading.Lock()
FONTS = ["Microsoft JhengHei", "Microsoft YaHei", "PMingLiU", "SimHei", "Arial Unicode MS", "DejaVu Sans"]
CHARTS: dict[str, dict] = {}

CORE_CAT = "★ 必做｜類別比較（8 種）"
CORE_MAIN = "★ 必做｜分布・關係・迴歸・矩陣"
ADV_REL = "進階｜關係與分布"
ADV_MAT = "進階｜迴歸與矩陣"
ADV_FIG = "進階｜圖形層級函式（回傳 FacetGrid）"
ADV_GRID = "進階｜自訂網格 Grid"
ADV_OBJ = "進階｜Objects 介面 (so.Plot)"
TOOLS = "工具"

MAX_DPI = 600

# 專案 fonts/ 資料夾：放入 .ttf / .otf / .ttc（例如自己有授權的 Helvetica），重新啟動後即可使用
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
if os.path.isdir(FONT_DIR):
    for _fn in sorted(os.listdir(FONT_DIR)):
        if _fn.lower().endswith((".ttf", ".otf", ".ttc")):
            try:
                font_manager.fontManager.addfont(os.path.join(FONT_DIR, _fn))
            except Exception:  # noqa: BLE001
                pass
INSTALLED_FONTS = {f.name for f in font_manager.fontManager.ttflist}
# 單一 index.html 版（Pyodide）讀不到系統字型，改用外觀相近的開源字型（見 browser.py 的 add_font）
BROWSER = sys.platform == "emscripten" or bool(os.environ.get("DINGDING_BROWSER"))
HELVETICA_NAMES = ["Helvetica", "Helvetica Neue", "Helvetica LT Std", "Helvetica Neue LT Std", "Nimbus Sans", "Nimbus Sans L", "TeX Gyre Heros"]
HELVETICA_FOUND = None if BROWSER else next((n for n in HELVETICA_NAMES if n in INSTALLED_FONTS), None)
# 字型：font.family 以清單指定 → matplotlib 逐字備援（英文用前者、中文自動改用後者），PNG / PDF / SVG 皆有效
FONT_FAMILIES = {
    "auto": ["Microsoft JhengHei", "Arial", "DejaVu Sans"],
    "arial": ["Arial", "Microsoft JhengHei", "DejaVu Sans"],
    # Helvetica 為商用字型；未安裝時退回 Arial（字形、字寬幾乎相同，期刊普遍接受 Helvetica 或 Arial）
    "helvetica": HELVETICA_NAMES + ["Arial", "Microsoft JhengHei", "DejaVu Sans"],
    "times": ["Times New Roman", "PMingLiU", "MingLiU", "Microsoft JhengHei", "DejaVu Serif"],
    "times_kai": ["Times New Roman", "DFKai-SB", "Microsoft JhengHei", "DejaVu Serif"],
    "calibri": ["Calibri", "Microsoft JhengHei", "DejaVu Sans"],
    "kai": ["DFKai-SB", "Times New Roman", "DejaVu Serif"],
}
FONT_OPTS = [["auto", "微軟正黑體（預設）"], ["arial", "Arial＋正黑體（Nature、Cell 等多數期刊）"],
             ["helvetica", "Helvetica＋正黑體" + (f"（使用 {HELVETICA_FOUND}）" if HELVETICA_FOUND else "（本機未安裝 → 暫以 Arial 代替）")],
             ["times", "Times New Roman＋新細明體"], ["times_kai", "Times New Roman＋標楷體（台灣學位論文常用）"],
             ["calibri", "Calibri＋正黑體"], ["kai", "標楷體"]]
if BROWSER:
    FONT_OPTS = [["auto", "思源黑體（預設）"], ["arial", "Arial 相容字型＋思源黑體（Nature、Cell 等多數期刊）"],
                 ["helvetica", "Helvetica（以 Arial 相容字型代替）"], ["times", "Times New Roman 相容字型＋思源黑體"],
                 ["times_kai", "Times New Roman 相容字型＋霞鶩文楷（楷體）"], ["calibri", "Calibri 相容字型＋思源黑體"], ["kai", "霞鶩文楷（楷體）"]]
MARKERS = [["o", "● 圓形"], ["s", "■ 方形"], ["D", "◆ 菱形"], ["^", "▲ 三角"], ["v", "▼ 倒三角"], ["P", "✚ 十字"], ["X", "✖ 叉"], ["*", "★ 星形"]]

# 期刊配色：取自 R 套件 ggsci（依各期刊圖表常用色整理），與 Okabe-Ito 色盲友善配色
JOURNAL_PALETTES = {
    "npg": ["#E64B35", "#4DBBD5", "#00A087", "#3C5488", "#F39B7F", "#8491B4", "#91D1C2", "#DC0000", "#7E6148", "#B09C85"],
    "aaas": ["#3B4992", "#EE0000", "#008B45", "#631879", "#008280", "#BB0021", "#5F559B", "#A20056", "#808180", "#1B1919"],
    "nejm": ["#BC3C29", "#0072B5", "#E18727", "#20854E", "#7876B1", "#6F99AD", "#FFDC91", "#EE4C97"],
    "lancet": ["#00468B", "#ED0000", "#42B540", "#0099B4", "#925E9F", "#FDAF91", "#AD002A", "#ADB6B6", "#1B1919"],
    "jama": ["#374E55", "#DF8F44", "#00A1D5", "#B24745", "#79AF97", "#6A6599", "#80796B"],
    "jco": ["#0073C2", "#EFC000", "#868686", "#CD534C", "#7AA6DC", "#003C67", "#8F7700", "#3B3B3B", "#A73030", "#4A6990"],
    "bmj": ["#2A6EBB", "#F0AB00", "#C50084", "#7D5CC6", "#E37222", "#69BE28", "#00B2A9", "#CD202C", "#747678"],
    "frontiers": ["#D51317", "#F39200", "#EFD500", "#95C11F", "#007B3D", "#31B7BC", "#0094CD", "#164194", "#6F286A", "#706F6F"],
    "okabe_ito": ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7", "#000000"],
    "grayscale": ["#222222", "#999999", "#555555", "#CCCCCC", "#777777", "#E6E6E6"],
}
CUSTOM_PALETTES = {
    "jojo": ["#7a00a8", "#ff2d95", "#ffb000", "#00a6a6", "#2b59c3", "#e63946", "#5aa02c", "#8d5524", "#b06bff", "#222222"],
    "retro90": ["#ff00ff", "#00e5ff", "#ffe600", "#39ff14", "#ff6a00", "#2b59ff", "#ff0066", "#9d00ff"],
    **JOURNAL_PALETTES,
}
CONTINUOUS = {"rocket", "mako", "flare", "crest", "viridis", "magma", "plasma", "cividis", "icefire", "vlag", "coolwarm", "Spectral",
              "Blues", "Reds", "Greens", "Purples", "YlOrRd", "RdBu_r"}
G_SNS, G_JOUR, G_PAPER, G_DD, G_BREW, G_SEQ = ("seaborn 內建", "期刊配色（ggsci）", "論文友善", "丁—丁 特製",
                                              "ColorBrewer / matplotlib", "連續 / 發散")
PALETTES = [["deep", "deep（seaborn 預設）", G_SNS], ["muted", "muted 柔和", G_SNS], ["pastel", "pastel 粉彩", G_SNS],
            ["bright", "bright 明亮", G_SNS], ["dark", "dark 深色", G_SNS], ["colorblind", "colorblind 色盲友善", G_SNS],
            ["npg", "Nature（NPG）", G_JOUR], ["aaas", "Science（AAAS）", G_JOUR], ["nejm", "NEJM 新英格蘭醫學期刊", G_JOUR],
            ["lancet", "The Lancet 刺胳針", G_JOUR], ["jama", "JAMA 美國醫學會期刊", G_JOUR], ["jco", "JCO 臨床腫瘤學期刊", G_JOUR],
            ["bmj", "BMJ 英國醫學期刊", G_JOUR], ["frontiers", "Frontiers", G_JOUR],
            ["okabe_ito", "Okabe-Ito 色盲友善（Nature Methods 推薦）", G_PAPER], ["grayscale", "黑白灰階（黑白印刷）", G_PAPER],
            ["jojo", "丁—丁 JoJo 色", G_DD], ["retro90", "90s 霓虹", G_DD],
            ["Set1", "Set1", G_BREW], ["Set2", "Set2", G_BREW], ["Set3", "Set3", G_BREW], ["Paired", "Paired", G_BREW],
            ["Dark2", "Dark2", G_BREW], ["Accent", "Accent", G_BREW], ["tab10", "tab10", G_BREW], ["husl", "husl", G_BREW],
            ["hls", "hls", G_BREW], ["rocket", "rocket（連續）", G_SEQ], ["mako", "mako（連續）", G_SEQ], ["flare", "flare（連續）", G_SEQ],
            ["crest", "crest（連續）", G_SEQ], ["viridis", "viridis（連續）", G_SEQ], ["magma", "magma（連續）", G_SEQ],
            ["icefire", "icefire（發散）", G_SEQ], ["vlag", "vlag（發散）", G_SEQ], ["coolwarm", "coolwarm（發散）", G_SEQ],
            ["Spectral", "Spectral（發散）", G_SEQ]]
PALETTE_LABEL = {k: lab for k, lab, _ in PALETTES}
CUSTOM_CMAPS = {
    "jojo": ["#4b0082", "#b06bff", "#ffffff", "#ffd400", "#ff2d95"],
    "npg_div": ["#3C5488", "#FFFFFF", "#E64B35"], "aaas_div": ["#3B4992", "#FFFFFF", "#EE0000"],
    "nejm_div": ["#0072B5", "#FFFFFF", "#BC3C29"], "lancet_div": ["#00468B", "#FFFFFF", "#ED0000"],
    "jama_div": ["#374E55", "#FFFFFF", "#DF8F44"], "jco_div": ["#0073C2", "#FFFFFF", "#CD534C"],
}
_CM_DIV, _CM_JOUR, _CM_SEQ = "發散（相關矩陣用）", "期刊配色（發散）", "連續"
CMAPS = [["vlag", "vlag 藍-白-紅（相關矩陣推薦）", _CM_DIV], ["icefire", "icefire", _CM_DIV], ["coolwarm", "coolwarm", _CM_DIV],
         ["RdBu_r", "RdBu_r", _CM_DIV], ["npg_div", "Nature 藍-白-紅", _CM_JOUR], ["aaas_div", "Science 藍-白-紅", _CM_JOUR],
         ["nejm_div", "NEJM 藍-白-紅", _CM_JOUR], ["lancet_div", "Lancet 藍-白-紅", _CM_JOUR], ["jama_div", "JAMA 灰藍-白-橘", _CM_JOUR],
         ["jco_div", "JCO 藍-白-紅", _CM_JOUR], ["jojo", "丁—丁 紫-白-金", "丁—丁 特製"],
         ["rocket", "rocket", _CM_SEQ], ["mako", "mako", _CM_SEQ], ["viridis", "viridis", _CM_SEQ], ["magma", "magma", _CM_SEQ],
         ["crest", "crest", _CM_SEQ], ["flare", "flare", _CM_SEQ], ["Blues", "Blues", _CM_SEQ], ["Reds", "Reds", _CM_SEQ],
         ["YlOrRd", "YlOrRd", _CM_SEQ], ["Purples", "Purples", _CM_SEQ], ["Greys", "Greys 灰階", _CM_SEQ]]
CMAP_OBJ = {k: LinearSegmentedColormap.from_list(k, v) for k, v in CUSTOM_CMAPS.items()}
ERRORBAR = [["ci", "95% 信賴區間 (CI)"], ["se", "標準誤 (SE)"], ["sd", "標準差 (SD)"], ["pi", "95% 百分位區間 (PI)"], ["none", "不顯示"]]
ESTIMATOR = [["mean", "平均數"], ["median", "中位數"], ["sum", "總和"]]
ORIENT = sel("orient", "方向", [["v", "直式（類別在 X 軸）"], ["h", "橫式（類別在 Y 軸）"]])
OVERLAY = sel("overlay", "疊加原始資料點", [["none", "不疊加"], ["strip", "疊加 stripplot"], ["swarm", "疊加 swarmplot"]])


def _err(v):
    return {"ci": ("ci", 95), "pi": ("pi", 95), "se": "se", "sd": "sd", "none": None}.get(v or "ci", ("ci", 95))


def _f(v, default):
    try:
        return float(v) if v not in (None, "") else default
    except (TypeError, ValueError):
        return default


def appear(w=8.0, h=5.0, log=False, legend=True, palette=True, size_help=None, legend_default="auto",
           points=None, point_alpha=0.8, point_edge="none", point_full=True, points_if=None):
    g = "🎨 外觀設定"
    ps = []
    if palette:
        ps.append(sel("palette", "調色盤", PALETTES, group=g))
    ps += [
        sel("theme", "背景主題 (sns.set_style)", [["whitegrid", "whitegrid 白底格線"], ["darkgrid", "darkgrid 灰底格線"], ["white", "white 純白"], ["dark", "dark 純灰"], ["ticks", "ticks 刻度線"]], group=g),
        sel("context", "尺寸情境 (sns.set_context)", [["notebook", "notebook"], ["paper", "paper（論文）"], ["talk", "talk（簡報）"], ["poster", "poster（海報）"]], group=g),
        num("font_scale", "整體字體縮放", 1.0, step=0.05, min=0.5, max=3, slider=True, unit="x", group=g),
        num("width", "圖寬", w, step=0.25, min=1.5, max=20 if w >= 6 else 10, slider=True, unit="in", group=g, help=size_help),
        num("height", "圖高", h, step=0.25, min=1.5, max=16 if h >= 5 else 10, slider=True, unit="in", group=g),
        text("title", "標題", "", group=g),
        text("xlabel", "X 軸標籤（空白＝欄位名）", "", group=g),
        text("ylabel", "Y 軸標籤（空白＝欄位名）", "", group=g),
        flag("despine", "去除上 / 右框線 (sns.despine)", True, group=g),
    ]
    if legend:
        ps.append(sel("legend", "圖例位置", [["auto", "自動"], ["outside", "外側右方"], ["top", "圖上方"], ["upper right", "右上"],
                                          ["upper left", "左上"], ["lower right", "右下"], ["lower left", "左下"], ["hide", "隱藏"]],
                      default=legend_default, group=g))
    if log:
        ps += [flag("logx", "X 軸對數尺度", False, group=g), flag("logy", "Y 軸對數尺度", False, group=g)]
    f = "🔤 字體與座標軸"
    ps += [
        sel("font", "字型", FONT_OPTS, group=f),
        num("tick_size", "刻度文字大小", None, step=0.5, min=4, max=36, slider=True, unit="pt", auto_hint=11, group=f,
            help="座標軸上的數字 / 類別名稱；勾「自動」＝依尺寸情境"),
        num("label_size", "座標軸標題大小", None, step=0.5, min=4, max=40, slider=True, unit="pt", auto_hint=12, group=f),
        num("title_size", "圖標題大小", None, step=0.5, min=4, max=48, slider=True, unit="pt", auto_hint=12, group=f),
    ]
    if legend:
        ps.append(num("legend_size", "圖例文字大小", None, step=0.5, min=4, max=32, slider=True, unit="pt", auto_hint=11, group=f))
    ps += [
        flag("label_bold", "座標軸標題粗體", False, group=f),
        sel("xrot", "X 軸刻度文字旋轉", [["auto", "自動"], ["0", "0°（水平）"], ["30", "30°"], ["45", "45°"], ["60", "60°"], ["90", "90°（垂直）"]], group=f),
        num("axis_lw", "座標軸線粗細", None, step=0.25, min=0.25, max=5, slider=True, unit="pt", auto_hint=1.25, group=f),
        sel("tick_dir", "刻度線", [["auto", "依背景主題"], ["out", "向外（多數期刊）"], ["in", "向內"]], group=f),
    ]
    if points is not None:
        pg = "● 資料點"
        si = {"show_if": points_if} if points_if else {}
        ps.append(num("point_size", "資料點大小（直徑）", points, step=0.5, min=0.5, max=30, slider=True, unit="pt", group=pg, **si))
        if point_full:
            ps += [num("point_alpha", "資料點不透明度", point_alpha, step=0.05, min=0.05, max=1, slider=True, unit="%", group=pg, **si),
                   sel("point_edge", "資料點外框", [["none", "無外框"], ["white", "白色外框"], ["black", "黑色外框"]], default=point_edge, group=pg, **si),
                   sel("point_marker", "資料點形狀", MARKERS, group=pg, **si)]
    return ps


def theme_rc(p: dict, for_code: bool = False) -> dict:
    """依字體與座標軸設定產生 matplotlib rcParams（render 與產生的程式碼共用）。
    伺服器繪圖時只保留本機已安裝的字型（避免 findfont 警告洗版）；產生的程式碼保留完整清單，換到有該字型的電腦會自動使用。"""
    fam = FONT_FAMILIES.get(p.get("font") or "auto", FONT_FAMILIES["auto"])
    if not for_code:
        fam = [f for f in fam if f in INSTALLED_FONTS] or ["DejaVu Sans"]
    rc = {"font.family": fam, "axes.unicode_minus": False}

    def n(k):
        v = _f(p.get(k), None)
        return v if v and v > 0 else None
    if n("tick_size"):
        rc.update({"xtick.labelsize": n("tick_size"), "ytick.labelsize": n("tick_size")})
    if n("label_size"):
        rc["axes.labelsize"] = n("label_size")
    if n("title_size"):
        rc.update({"axes.titlesize": n("title_size"), "figure.titlesize": n("title_size")})
    if n("legend_size"):
        rc.update({"legend.fontsize": n("legend_size"), "legend.title_fontsize": n("legend_size")})
    if p.get("label_bold"):
        rc["axes.labelweight"] = "bold"
    if n("axis_lw"):
        lw = n("axis_lw")
        rc.update({"axes.linewidth": lw, "xtick.major.width": lw, "ytick.major.width": lw})
    td = p.get("tick_dir")
    if td in ("in", "out"):
        rc.update({"xtick.direction": td, "ytick.direction": td, "xtick.bottom": True, "ytick.left": True,
                   "xtick.major.size": 4, "ytick.major.size": 4})
    return rc


def _rotate_xticks(fig, r: float):
    for a in fig.axes:
        a.tick_params(axis="x", labelrotation=r)
        if 0 < r < 90:
            for lab in a.get_xticklabels():
                lab.set_ha("right")
                lab.set_rotation_mode("anchor")


def _kwstr(d: dict) -> str:
    return "".join(f", {k}={v!r}" for k, v in d.items())


def chart(cid, name, category, params, description="", level="axes", example=None, needs_data=True):
    def deco(fn):
        CHARTS[cid] = {"id": cid, "name": name, "category": category, "params": params, "description": description,
                       "level": level, "example": example, "needs_data": needs_data, "fn": fn}
        return fn
    return deco


def public_charts():
    return [{k: v for k, v in c.items() if k != "fn"} for c in CHARTS.values()]


# ====================================================================== 繪圖情境
class Ctx:
    def __init__(self, df: pd.DataFrame | None, p: dict):
        self.src = df
        self.p = p
        self.d = pd.DataFrame(index=df.index) if df is not None else pd.DataFrame()
        self.orders: dict[str, list] = {}
        self.continuous: set[str] = set()
        self.code: list[str] = []
        self.pre: list[str] = []
        self.post: list[str] = []
        self.warnings: list[str] = []
        self.W = _f(p.get("width"), 8.0)
        self.H = _f(p.get("height"), 5.0)
        pal = p.get("palette") or "deep"
        self.pal_name = pal
        self.pal = CUSTOM_PALETTES.get(pal, pal)
        if pal in CUSTOM_PALETTES:
            self.pre.append(f"PALETTE = {CUSTOM_PALETTES[pal]!r}")
        self.pal_code = "PALETTE" if pal in CUSTOM_PALETTES else repr(pal)
        self.c0 = to_hex(sns.color_palette(self.pal)[0])
        self.c1 = to_hex(sns.color_palette(self.pal)[1 % len(sns.color_palette(self.pal))])
        self.grid = None
        self.names: dict[int, str] = {}

    def named(self, obj, name):
        self.names[id(obj)] = name
        return obj

    # ---------- 資料點 ----------
    def psize(self, default):
        return _f(self.p.get("point_size"), default)

    def marker(self):
        return self.p.get("point_marker") or "o"

    def strip_kw(self, default=4.0):
        """stripplot / swarmplot：size＝直徑（pt）。"""
        kw = {"size": self.psize(default), "alpha": _f(self.p.get("point_alpha"), 0.8)}
        if self.marker() != "o":
            kw["marker"] = self.marker()
        e = self.p.get("point_edge")
        if e in ("white", "black"):
            kw.update(edgecolor=e, linewidth=0.6)
        return kw

    def scatter_kw(self, default=6.0, marker=True, lw_key="linewidth"):
        """scatterplot / regplot：s＝面積（pt²）＝直徑²。"""
        kw = {"s": round(self.psize(default) ** 2, 2), "alpha": _f(self.p.get("point_alpha"), 0.8)}
        if marker and self.marker() != "o":
            kw["marker"] = self.marker()
        e = self.p.get("point_edge", "none")
        if e in ("white", "black"):
            kw.update({"edgecolor": e, lw_key: 0.6})
        else:
            kw[lw_key] = 0
        return kw

    def cmap(self, name):
        if name in CMAP_OBJ:
            self.pre.append(f"from matplotlib.colors import LinearSegmentedColormap\n"
                            f"{name} = LinearSegmentedColormap.from_list({name!r}, {CUSTOM_CMAPS[name]!r})")
            return self.named(CMAP_OBJ[name], name)
        return name

    # ---------- 欄位 ----------
    def use(self, name, role):
        if not name:
            return None
        if self.src is None or name not in self.src.columns:
            raise AnalysisError(f"找不到欄位：{name}")
        if name in self.d.columns:
            return name
        s = self.src[name]
        isnum = pd.api.types.is_numeric_dtype(s)
        if role == "hue":
            role = "num" if (isnum and s.nunique() > 10) else "cat"
            if role == "num":
                self.continuous.add(name)
        if role == "any":
            role = "num" if isnum else "cat"
        if role == "num":
            if not isnum:
                conv = pd.to_numeric(s, errors="coerce")
                if conv.notna().sum() == 0:
                    raise AnalysisError(f"「{name}」不是數值變數")
                s = conv
            self.d[name] = s.astype(float)
        else:
            lv = sorted_levels(s)
            if len(lv) > 40:
                raise AnalysisError(f"「{name}」有 {len(lv)} 個類別，太多了，無法當作分類 / 顏色變數")
            self.d[name] = s.map(lambda v: level_str(v) if pd.notna(v) else np.nan)
            self.orders[name] = [level_str(v) for v in lv]
            if isnum:
                self.pre.append(f"df[{name!r}] = df[{name!r}].astype(str)  # 數值代碼當作類別")
        return name

    def order(self, name):
        return self.orders.get(name) if name else None

    def palette_for(self, hue):
        if not hue:
            return None
        if hue in self.continuous:
            return self.pal if self.pal_name in CONTINUOUS else None
        return self.pal

    def limit(self, n, why):
        if len(self.d) > n:
            self.d = self.d.sample(n, random_state=0)
            self.warnings.append(f"{why}：資料超過 {n} 筆，已隨機抽樣 {n} 筆繪圖。")

    # ---------- 呼叫 seaborn 並記錄程式碼 ----------
    def _r(self, v):
        if id(v) in self.names:
            return self.names[id(v)]
        if v is self.d:
            return "df"
        if isinstance(v, matplotlib.axes.Axes):
            return "ax"
        if v is self.pal:
            return self.pal_code
        if isinstance(v, pd.DataFrame):
            return "tab"
        if isinstance(v, np.ndarray):
            return "mask"
        if callable(v) and hasattr(v, "__name__"):
            return f"sns.{v.__name__}" if getattr(sns, v.__name__, None) is v else v.__name__
        return repr(v)

    def call(self, fn, assign=None, obj=None, prefix="sns", **kw):
        kw = {k: v for k, v in kw.items() if v is not None}
        first = ["data", "x", "y", "vars", "hue", "style", "size", "col", "row", "kind", "order", "hue_order"]
        keys = [k for k in first if k in kw] + [k for k in kw if k not in first and k != "ax"] + (["ax"] if "ax" in kw else [])
        args = ", ".join(f"{k}={self._r(kw[k])}" for k in keys)
        self.code.append(f"{assign + ' = ' if assign else ''}{prefix}.{fn}({args})")
        return getattr(obj if obj is not None else sns, fn)(**kw)

    def axes(self):
        fig, ax = plt.subplots(figsize=(self.W, self.H))
        self.code.append(f"fig, ax = plt.subplots(figsize=({self.W:g}, {self.H:g}))")
        return fig, ax

    def figkw(self):
        return {"height": self.H, "aspect": round(self.W / self.H, 3)}

    def grid_fig(self, g):
        self.grid = g
        self.code.append("fig = g.figure  # 圖形層級函式回傳 FacetGrid/PairGrid/JointGrid（不是 ax），用 g.figure 取得 Figure")
        return g.figure

    # ---------- 收尾：標題、標籤、圖例、尺度 ----------
    def finish(self, fig, ax=None, grid=None, despine=True, legend=True):
        p = self.p
        title, xl, yl = p.get("title"), p.get("xlabel"), p.get("ylabel")
        target = ax if ax is not None else grid
        main = [ax] if ax is not None else (list(np.ravel(grid.axes)) if grid is not None and getattr(grid, "axes", None) is not None else [])
        if grid is not None and hasattr(grid, "ax_joint"):
            main = [grid.ax_joint]
        main = [a for a in main if a is not None]
        if p.get("logx"):
            for a in main:
                a.set_xscale("log")
            self.post.append("ax.set_xscale('log')" if ax is not None else "g.set(xscale='log')")
        if p.get("logy"):
            for a in main:
                a.set_yscale("log")
            self.post.append("ax.set_yscale('log')" if ax is not None else "g.set(yscale='log')")
        if xl or yl:
            if ax is not None:
                if xl:
                    ax.set_xlabel(xl)
                    self.post.append(f"ax.set_xlabel({xl!r})")
                if yl:
                    ax.set_ylabel(yl)
                    self.post.append(f"ax.set_ylabel({yl!r})")
            elif grid is not None and hasattr(grid, "ax_joint"):
                if xl:
                    grid.ax_joint.set_xlabel(xl)
                if yl:
                    grid.ax_joint.set_ylabel(yl)
                self.post.append(f"g.ax_joint.set(xlabel={xl or None!r}, ylabel={yl or None!r})")
            elif grid is not None and hasattr(grid, "set_axis_labels"):
                grid.set_axis_labels(xl or None, yl or None)
                self.post.append(f"g.set_axis_labels({xl or None!r}, {yl or None!r})")
        if title:
            if ax is not None:
                ax.set_title(title, fontweight="bold")
                self.post.append(f"ax.set_title({title!r}, fontweight='bold')")
            else:
                fig.suptitle(title, fontweight="bold", y=1.02)
                self.post.append(f"fig.suptitle({title!r}, fontweight='bold', y=1.02)")
        pos = p.get("legend", "auto")
        if legend and target is not None and pos and pos != "auto":
            name = "ax" if ax is not None else "g"
            try:
                lg = ax.get_legend() if ax is not None else getattr(target, "_legend", None)
                if pos == "hide":
                    if lg is not None:
                        lg.remove()
                        self.post.append(f"{name}.get_legend().remove()" if ax is not None else "g._legend.remove()")
                elif lg is not None:
                    kw = {"outside": dict(loc="upper left", bbox_to_anchor=(1.02, 1), frameon=False),
                          "top": dict(loc="lower center", bbox_to_anchor=(0.5, 1.02), ncol=6, frameon=False, title=None)}.get(pos, dict(loc=pos))
                    sns.move_legend(target, **kw)
                    self.post.append(f"sns.move_legend({name}, " + ", ".join(f"{k}={v!r}" for k, v in kw.items()) + ")")
            except Exception:  # noqa: BLE001
                pass
        if despine and p.get("despine", True) and p.get("theme", "whitegrid") not in ("darkgrid", "dark"):
            sns.despine(fig=fig)
            self.post.append("sns.despine(fig=fig)")
        return fig


# ====================================================================== 類別比較共用
def cat_kw(ctx: Ctx, p: dict, need_y=True, x_required=False, limit=None):
    x = ctx.use(p.get("x"), "cat")
    y = ctx.use(p.get("y"), "num")
    hue = ctx.use(p.get("hue"), "cat")
    if need_y and not y:
        raise AnalysisError("請選擇數值變數（Y）")
    if x_required and not x:
        raise AnalysisError("請選擇類別變數（X）")
    if limit:
        ctx.limit(limit, "swarmplot 點數過多會很慢")
    kw = dict(data=ctx.d, order=ctx.order(x))
    if hue:
        kw.update(hue=hue, hue_order=ctx.order(hue), palette=ctx.pal)
    elif x:
        kw.update(hue=x, hue_order=ctx.order(x), palette=ctx.pal, legend=False)  # seaborn 0.13 建議寫法：以 x 上色
    else:
        kw.update(color=ctx.c0)
    if p.get("orient") == "h":
        kw.update(x=y, y=x)
    else:
        kw.update(x=x, y=y)
    return kw


def add_overlay(ctx: Ctx, p: dict, ax, kw: dict):
    kind = p.get("overlay", "none")
    if kind in (None, "", "none"):
        return
    hue = p.get("hue")
    okw = dict(data=ctx.d, x=kw.get("x"), y=kw.get("y"), order=kw.get("order"), legend=False, ax=ax, **ctx.strip_kw(3))
    if hue:
        okw.update(hue=hue, hue_order=ctx.order(hue), dodge=True, palette={h: "#222222" for h in ctx.order(hue)})
    else:
        okw.update(color="#222222")
    if kind == "swarm":
        if len(ctx.d) > 1500:
            ctx.warnings.append("疊加 swarmplot 時資料過多，改用 stripplot。")
            kind = "strip"
    if kind == "swarm":
        ctx.call("swarmplot", **okw)
    else:
        ctx.call("stripplot", jitter=True, **okw)


def bar_labels(ctx: Ctx, ax, fmt):
    for c in ax.containers:
        try:
            ax.bar_label(c, fmt=fmt, padding=2, fontsize=9)
        except Exception:  # noqa: BLE001
            pass
    ctx.post.append(f"for c in ax.containers:\n    ax.bar_label(c, fmt={fmt!r}, padding=2, fontsize=9)")


CAT_X = col("x", "類別變數 X（分組）", "categorical", required=False)
CAT_XR = col("x", "類別變數 X（分組）", "categorical")
NUM_Y = col("y", "數值變數 Y", "numeric")
HUE_C = col("hue", "顏色分組 hue（選填）", "categorical", required=False)


# ====================================================================== ★ 必做：類別比較 8 種
@chart("stripplot", "帶狀散點圖 stripplot", CORE_CAT, [CAT_X, NUM_Y, HUE_C, ORIENT, flag("jitter", "抖動 jitter", True),
       flag("dodge", "hue 分開排列 dodge", True)] + appear(log=True, points=4, point_alpha=0.7),
       "每個觀測值一個點，依類別排列，適合樣本不大時直接呈現原始資料。", example={"x": "stage", "y": "crp", "hue": "group"})
def c_strip(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p)
    ctx.call("stripplot", **kw, jitter=bool(p.get("jitter", True)), dodge=bool(p.get("dodge")) and bool(p.get("hue")),
             **ctx.strip_kw(4), ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("swarmplot", "蜂群圖 swarmplot", CORE_CAT, [CAT_X, NUM_Y, HUE_C, ORIENT, flag("dodge", "hue 分開排列 dodge", True)] + appear(log=True, points=3.5, point_alpha=1.0),
       "點不重疊地排開，形狀即分布；適合數百筆以內的資料（超過 1500 筆自動抽樣）。", example={"x": "group", "y": "sbp", "hue": "sex"})
def c_swarm(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p, limit=1500)
    ctx.call("swarmplot", **kw, dodge=bool(p.get("dodge")) and bool(p.get("hue")), **ctx.strip_kw(3.5), ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("boxplot", "盒鬚圖 boxplot", CORE_CAT, [CAT_X, NUM_Y, HUE_C, ORIENT, OVERLAY, flag("notch", "缺口 notch（中位數 CI）", False),
       flag("showmeans", "標示平均數 ◆", True), flag("showfliers", "顯示離群點", True), num("whis", "鬚長 whis（× IQR）", 1.5, step=0.1),
       flag("fill", "填色 fill", True), num("box_width", "盒寬", 0.7, step=0.05)] + appear(log=True, points=3, point_alpha=0.55),
       "中位數、四分位距與離群值；生醫論文最常用的組間比較圖。", example={"x": "stage", "y": "biomarker", "hue": "group", "overlay": "strip"})
def c_box(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p)
    over = p.get("overlay", "none") not in (None, "", "none")
    ctx.call("boxplot", **kw, notch=bool(p.get("notch")), showmeans=bool(p.get("showmeans", True)),
             meanprops={"marker": "D", "markerfacecolor": "white", "markeredgecolor": "black", "markersize": 6} if p.get("showmeans", True) else None,
             showfliers=bool(p.get("showfliers", True)) and not over, whis=_f(p.get("whis"), 1.5), fill=bool(p.get("fill", True)),
             width=_f(p.get("box_width"), 0.7), fliersize=ctx.psize(3) + 1, ax=ax)
    add_overlay(ctx, p, ax, kw)
    return ctx.finish(fig, ax=ax)


@chart("violinplot", "小提琴圖 violinplot", CORE_CAT, [CAT_X, NUM_Y, HUE_C, ORIENT, OVERLAY,
       flag("split", "split 左右半邊（hue 兩組時）", False),
       sel("inner", "內部呈現 inner", [["box", "box 小盒鬚"], ["quart", "quart 四分位線"], ["point", "point 點"], ["stick", "stick 線"], ["none", "無"]]),
       num("cut", "密度延伸 cut", 2, step=0.5), num("bw_adjust", "平滑度 bw_adjust", 1, step=0.1),
       sel("density_norm", "寬度標準化 density_norm", [["area", "area 面積相同"], ["count", "count 依樣本數"], ["width", "width 寬度相同"]]),
       flag("fill", "填色 fill", True)] + appear(log=True, points=3, point_alpha=0.55, points_if={"overlay": ["strip", "swarm"]}),
       "核密度估計呈現完整分布形狀，可看出雙峰、偏態。", example={"x": "group", "y": "score_week12", "hue": "sex", "split": True, "inner": "quart"})
def c_violin(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p)
    inner = p.get("inner", "box")
    ctx.call("violinplot", **kw, split=bool(p.get("split")), inner=None if inner == "none" else inner, cut=_f(p.get("cut"), 2),
             bw_adjust=_f(p.get("bw_adjust"), 1), density_norm=p.get("density_norm", "area"), fill=bool(p.get("fill", True)), ax=ax)
    add_overlay(ctx, p, ax, kw)
    return ctx.finish(fig, ax=ax)


@chart("boxenplot", "增強盒鬚圖 boxenplot", CORE_CAT, [CAT_X, NUM_Y, HUE_C, ORIENT,
       sel("k_depth", "層數規則 k_depth", [["tukey", "tukey"], ["proportion", "proportion"], ["trustworthy", "trustworthy"], ["full", "full"]]),
       sel("width_method", "寬度方法", [["exponential", "exponential"], ["linear", "linear"], ["area", "area"]]),
       flag("showfliers", "顯示離群點", True)] + appear(log=True),
       "letter-value plot：顯示更多分位數，適合大樣本、長尾分布。", example={"x": "stage", "y": "crp"})
def c_boxen(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p)
    ctx.call("boxenplot", **kw, k_depth=p.get("k_depth", "tukey"), width_method=p.get("width_method", "exponential"),
             showfliers=bool(p.get("showfliers", True)), ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("pointplot", "點估計圖 pointplot", CORE_CAT, [CAT_XR, NUM_Y, HUE_C, ORIENT,
       sel("estimator", "估計量", ESTIMATOR), sel("errorbar", "誤差線", ERRORBAR), flag("dodge", "hue 錯開 dodge", True),
       num("capsize", "誤差線端帽 capsize", 0.1, step=0.05),
       sel("markers", "標記", [["o", "● 圓"], ["s", "■ 方"], ["D", "◆ 菱"], ["^", "▲ 三角"]]),
       sel("linestyle", "連線", [["-", "實線"], ["--", "虛線"], [":", "點線"], ["none", "不連線"]])] + appear(log=True, points=7, point_full=False),
       "平均數 ± 誤差線並以線連接，適合呈現交互作用或劑量趨勢。", example={"x": "stage", "y": "biomarker", "hue": "group", "errorbar": "ci"})
def c_point(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p, x_required=True)
    ctx.call("pointplot", **kw, estimator=p.get("estimator", "mean"), errorbar=_err(p.get("errorbar")),
             dodge=0.3 if (p.get("dodge", True) and p.get("hue")) else False, capsize=_f(p.get("capsize"), 0.1),
             markers=p.get("markers", "o"), linestyle=p.get("linestyle", "-"), markersize=ctx.psize(7), ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("barplot", "長條圖 barplot（平均 ± 誤差）", CORE_CAT, [CAT_XR, NUM_Y, HUE_C, ORIENT,
       sel("estimator", "估計量", ESTIMATOR), sel("errorbar", "誤差線", ERRORBAR), num("capsize", "誤差線端帽 capsize", 0.1, step=0.05),
       flag("show_values", "長條上標示數值", False), flag("fill", "填色 fill", True)] + appear(log=True, legend_default="top"),
       "以長條高度呈現各組平均（或中位數、總和）並附誤差線。", example={"x": "smoking", "y": "sbp", "hue": "sex", "errorbar": "se", "show_values": True})
def c_bar(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p, x_required=True)
    ctx.call("barplot", **kw, estimator=p.get("estimator", "mean"), errorbar=_err(p.get("errorbar")), capsize=_f(p.get("capsize"), 0.1),
             fill=bool(p.get("fill", True)), ax=ax)
    if p.get("show_values"):
        bar_labels(ctx, ax, "%.1f")
    return ctx.finish(fig, ax=ax)


@chart("countplot", "計數長條圖 countplot", CORE_CAT, [CAT_XR, HUE_C, ORIENT,
       sel("stat", "統計量 stat", [["count", "人數 count"], ["percent", "百分比 percent"], ["proportion", "比例 proportion"]]),
       flag("show_values", "長條上標示數值", True), flag("fill", "填色 fill", True)] + appear(legend_default="top"),
       "類別變數的次數分布；搭配 hue 看兩個類別變數的關係。", example={"x": "stage", "hue": "group", "show_values": True})
def c_count(ctx, p):
    fig, ax = ctx.axes()
    kw = cat_kw(ctx, p, need_y=False, x_required=True)
    kw.pop("y", None) if p.get("orient") != "h" else kw.pop("x", None)
    stat = p.get("stat", "count")
    ctx.call("countplot", **kw, stat=stat, fill=bool(p.get("fill", True)), ax=ax)
    if p.get("show_values", True):
        bar_labels(ctx, ax, "%d" if stat == "count" else "%.1f" if stat == "percent" else "%.2f")
    return ctx.finish(fig, ax=ax)


# ====================================================================== ★ 必做：hist / scatter / reg / heatmap
@chart("histplot", "直方圖 histplot", CORE_MAIN, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y（選填＝二維直方圖）", "numeric", required=False),
    col("hue", "顏色分組 hue（選填）", "any", required=False),
    sel("stat", "統計量 stat", [["count", "count 次數"], ["frequency", "frequency 頻率"], ["probability", "probability 機率"], ["percent", "percent 百分比"], ["density", "density 密度"]]),
    num("bins", "組數 bins（空白＝自動）", None, step=1), flag("kde", "疊加 KDE 密度曲線", False),
    sel("element", "外觀 element", [["bars", "bars 長條"], ["step", "step 階梯"], ["poly", "poly 折線"]]),
    sel("multiple", "多組呈現 multiple", [["layer", "layer 重疊"], ["dodge", "dodge 並排"], ["stack", "stack 堆疊"], ["fill", "fill 100% 堆疊"]]),
    flag("cumulative", "累積 cumulative", False), flag("fill", "填色 fill", True), flag("common_norm", "各組共同標準化 common_norm", True),
] + appear(log=True), "連續變數的分布；可分組比較、疊加 KDE、或兩變數畫二維直方圖。", example={"x": "age", "hue": "group", "kde": True, "element": "step"})
def c_hist(ctx, p):
    fig, ax = ctx.axes()
    x = ctx.use(p.get("x"), "num")
    y = ctx.use(p.get("y"), "num")
    hue = ctx.use(p.get("hue"), "hue")
    bins = int(p["bins"]) if p.get("bins") else "auto"
    kw = dict(data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue), color=None if hue else ctx.c0,
              stat=p.get("stat", "count"), bins=bins, element=p.get("element", "bars"), cumulative=bool(p.get("cumulative")),
              common_norm=bool(p.get("common_norm", True)), ax=ax)
    if y:
        kw.update(cbar=True)
        if hue:
            kw.pop("color")
    else:
        kw.update(kde=bool(p.get("kde")), multiple=p.get("multiple", "layer"), fill=bool(p.get("fill", True)))
    ctx.call("histplot", **kw)
    return ctx.finish(fig, ax=ax)


@chart("scatterplot", "散佈圖 scatterplot", CORE_MAIN, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"),
    col("hue", "顏色 hue（選填）", "any", required=False), col("style", "點形狀 style（選填）", "categorical", required=False),
    col("size", "點大小對應變數 size（選填）", "any", required=False), flag("rug", "邊緣加 rugplot", False),
] + appear(log=True, legend_default="outside", points=6, point_alpha=0.8, point_edge="white"), "兩連續變數的關係，可同時以顏色、形狀、大小編碼第三～五個變數。",
    example={"x": "age", "y": "sbp", "hue": "group", "style": "sex", "size": "bmi"})
def c_scatter(ctx, p):
    fig, ax = ctx.axes()
    x, y = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num")
    if not x or not y:
        raise AnalysisError("請選擇 X 與 Y")
    hue, style, size = ctx.use(p.get("hue"), "hue"), ctx.use(p.get("style"), "cat"), ctx.use(p.get("size"), "hue")
    sk = ctx.scatter_kw(6, marker=not style)
    ps = ctx.psize(6)
    if size:
        sk.pop("s")  # 有 size 變數時，點大小改為 sizes 範圍（以設定的點大小為中心）
    ctx.call("scatterplot", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), style=style, style_order=ctx.order(style),
             size=size, size_order=ctx.order(size), sizes=(round((ps * 0.5) ** 2, 1), round((ps * 2) ** 2, 1)) if size else None,
             palette=ctx.palette_for(hue), color=None if hue else ctx.c0, **sk, ax=ax)
    if p.get("rug"):
        ctx.call("rugplot", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue),
                 color=None if hue else ctx.c0, legend=False, ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("regplot", "迴歸散佈圖 regplot", CORE_MAIN, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"),
    num("order", "多項式次數 order", 1, step=1, min=1, max=5),
    flag("logistic", "邏輯斯迴歸曲線（Y 為 0/1）", False), flag("lowess", "LOWESS 平滑", False), flag("robust", "穩健迴歸 robust", False),
    sel("ci", "信賴帶", [["95", "95%"], ["99", "99%"], ["68", "68%"], ["none", "不顯示"]]),
    num("x_bins", "X 分箱 x_bins（選填）", None, step=1), num("x_jitter", "X 抖動 x_jitter（選填）", None, step=0.1),
    flag("scatter", "顯示散點", True), flag("truncate", "迴歸線只畫到資料範圍 truncate", True),
    flag("show_eq", "標示迴歸式、r 與 p 值", True),
] + appear(log=False, legend=False, points=5, point_alpha=0.6), "散佈圖加迴歸線與信賴帶；可選多項式、邏輯斯、LOWESS、穩健迴歸。需要分組請用進階的 lmplot。",
    example={"x": "tumor_size_r1", "y": "tumor_size_r2", "show_eq": True})
def c_reg(ctx, p):
    fig, ax = ctx.axes()
    x, y = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num")
    if not x or not y:
        raise AnalysisError("請選擇 X 與 Y")
    order = int(_f(p.get("order"), 1))
    modes = [order > 1, bool(p.get("logistic")), bool(p.get("lowess")), bool(p.get("robust"))]
    if sum(modes) > 1:
        raise AnalysisError("多項式 (order > 1)、logistic、lowess、robust 只能擇一")
    if p.get("logistic") and not set(ctx.d[y].dropna().unique()) <= {0.0, 1.0}:
        raise AnalysisError("邏輯斯曲線需要 Y 為 0 / 1")
    ci = None if p.get("ci") == "none" else int(p.get("ci") or 95)
    ctx.call("regplot", data=ctx.d, x=x, y=y, order=order if order > 1 else None, logistic=bool(p.get("logistic")) or None,
             lowess=bool(p.get("lowess")) or None, robust=bool(p.get("robust")) or None, ci=ci,
             x_bins=int(p["x_bins"]) if p.get("x_bins") else None, x_jitter=_f(p.get("x_jitter"), None),
             scatter=bool(p.get("scatter", True)), truncate=bool(p.get("truncate", True)), color=ctx.c0,
             marker=ctx.marker(), scatter_kws=ctx.scatter_kw(5, marker=False, lw_key="linewidths"),
             line_kws={"color": ctx.c1, "lw": 2.5}, ax=ax)
    if p.get("show_eq", True) and not p.get("logistic") and not p.get("lowess"):
        sub = ctx.d[[x, y]].dropna()
        if len(sub) > 2:
            if order == 1:
                lr = stats.linregress(sub[x], sub[y])
                txt = (f"y = {lr.intercept:.3g} {'+' if lr.slope >= 0 else '−'} {abs(lr.slope):.3g}x\n"
                       f"r = {lr.rvalue:.3f}，R² = {lr.rvalue ** 2:.3f}\n{pstr(lr.pvalue)}，n = {len(sub)}")
            else:
                coef = np.polyfit(sub[x], sub[y], order)
                txt = "y = " + " + ".join(f"{c:.3g}x^{order - i}" if order - i > 1 else (f"{c:.3g}x" if order - i == 1 else f"{c:.3g}") for i, c in enumerate(coef))
            ax.text(0.02, 0.98, txt, transform=ax.transAxes, va="top", ha="left", fontsize=_f(p.get("tick_size"), 10),
                    bbox=dict(boxstyle="round,pad=0.4", fc="white", ec="0.5", alpha=0.9))
            ctx.post.append("# 標註迴歸式：scipy.stats.linregress(df[x], df[y]) → ax.text(...)")
    return ctx.finish(fig, ax=ax, legend=False)


@chart("heatmap", "熱圖 heatmap", CORE_MAIN, [
    sel("mode", "資料來源", [["corr", "相關矩陣（多個數值變數）"], ["pivot", "樞紐表（兩類別 × 數值平均）"], ["crosstab", "交叉表（兩類別次數）"]]),
    cols("vars", "數值變數（≥ 2）", "numeric", required=False, show_if={"mode": ["corr"]}),
    sel("method", "相關方法", [["pearson", "Pearson"], ["spearman", "Spearman"], ["kendall", "Kendall"]], show_if={"mode": ["corr"]}),
    flag("mask_upper", "只顯示下三角", True, show_if={"mode": ["corr"]}),
    flag("stars", "標示顯著星號 (* p<.05)", True, show_if={"mode": ["corr"]}),
    col("index", "列（類別）", "categorical", required=False, show_if={"mode": ["pivot", "crosstab"]}),
    col("columns", "欄（類別）", "categorical", required=False, show_if={"mode": ["pivot", "crosstab"]}),
    col("values", "數值", "numeric", required=False, show_if={"mode": ["pivot"]}),
    sel("aggfunc", "彙總", [["mean", "平均"], ["median", "中位數"], ["sum", "總和"], ["count", "個數"], ["std", "標準差"]], show_if={"mode": ["pivot"]}),
    sel("normalize", "百分比", [["none", "次數"], ["index", "列百分比"], ["columns", "欄百分比"], ["all", "總百分比"]], show_if={"mode": ["crosstab"]}),
    flag("annot", "格內標示數值 annot", True), text("fmt", "數值格式 fmt（空白＝自動）", ""),
    num("annot_size", "格內數字大小", None, step=0.5, min=4, max=30, slider=True, unit="pt", auto_hint=10),
    sel("cmap", "色階 cmap", CMAPS), num("center", "色階中心 center（選填）", None, step=0.1),
    flag("square", "正方形格子 square", True), num("linewidths", "格線寬", 0.5, step=0.1), flag("cbar", "顯示色條", True),
] + appear(w=8, h=6.5, legend=False, palette=False), "以顏色呈現矩陣：相關矩陣、各組平均（樞紐表）或交叉表。",
    example={"mode": "corr", "vars": ["age", "bmi", "sbp", "cholesterol", "crp", "biomarker", "score_week0"], "method": "spearman"})
def c_heat(ctx, p):
    fig, ax = ctx.axes()
    mode = p.get("mode", "corr")
    cmap_name = p.get("cmap", "vlag")
    cmap = ctx.cmap(cmap_name)
    kw = dict(annot=bool(p.get("annot", True)), cmap=cmap, square=bool(p.get("square", True)), linewidths=_f(p.get("linewidths"), 0.5),
              cbar=bool(p.get("cbar", True)), center=_f(p.get("center"), None), ax=ax)
    if _f(p.get("annot_size"), None):
        kw["annot_kws"] = {"size": _f(p.get("annot_size"), None)}
    fmt = p.get("fmt") or None
    mask = None
    if mode == "corr":
        vs = [ctx.use(v, "num") for v in (p.get("vars") or [])]
        if len(vs) < 2:
            raise AnalysisError("相關矩陣至少需要 2 個數值變數")
        m = p.get("method", "pearson")
        tab = ctx.d[vs].corr(method=m)
        ctx.code.append(f"tab = df[{vs!r}].corr(method={m!r})")
        kw.update(vmin=-1, vmax=1, center=0 if kw["center"] is None else kw["center"])
        if p.get("mask_upper", True):
            mask = np.triu(np.ones_like(tab, dtype=bool), k=1)
            ctx.code.append("mask = np.triu(np.ones_like(tab, dtype=bool), k=1)")
        if kw["annot"] and p.get("stars", True):
            fn = {"pearson": stats.pearsonr, "spearman": stats.spearmanr, "kendall": stats.kendalltau}[m]
            lab = np.empty(tab.shape, dtype=object)
            for i, a in enumerate(vs):
                for j, b in enumerate(vs):
                    r = tab.iloc[i, j]
                    if i == j:
                        lab[i, j] = "1"
                        continue
                    sub = ctx.d[[a, b]].dropna()
                    pv = fn(sub[a], sub[b])[1] if len(sub) > 2 else np.nan
                    st = "***" if pv < 0.001 else "**" if pv < 0.01 else "*" if pv < 0.05 else ""
                    lab[i, j] = f"{r:.2f}{st}"
            kw.update(annot=ctx.named(lab, "labels"))
            fmt = ""
            fn_name = {"pearson": "pearsonr", "spearman": "spearmanr", "kendall": "kendalltau"}[m]
            ctx.pre.append("from scipy import stats")
            ctx.code.append(
                "# 格內文字＝相關係數＋顯著星號（* p<.05, ** p<.01, *** p<.001）\n"
                "labels = np.empty(tab.shape, dtype=object)\n"
                "for i, a in enumerate(tab.index):\n"
                "    for j, b in enumerate(tab.columns):\n"
                "        sub = df[[a, b]].dropna()\n"
                f"        p = stats.{fn_name}(sub[a], sub[b])[1] if i != j else 1\n"
                "        star = '***' if p < .001 else '**' if p < .01 else '*' if p < .05 else ''\n"
                "        labels[i, j] = '1' if i == j else f'{tab.iloc[i, j]:.2f}{star}'")
        if cmap_name == "vlag" and not p.get("cmap"):
            kw["cmap"] = "vlag"
    elif mode == "pivot":
        i_, c_, v_ = ctx.use(p.get("index"), "cat"), ctx.use(p.get("columns"), "cat"), ctx.use(p.get("values"), "num")
        if not (i_ and c_ and v_):
            raise AnalysisError("樞紐表需要：列、欄（類別）與數值變數")
        agg = p.get("aggfunc", "mean")
        tab = ctx.d.pivot_table(index=i_, columns=c_, values=v_, aggfunc=agg).reindex(index=ctx.order(i_), columns=ctx.order(c_))
        ctx.code.append(f"tab = df.pivot_table(index={i_!r}, columns={c_!r}, values={v_!r}, aggfunc={agg!r})")
        fmt = fmt or (".0f" if agg == "count" else ".2f")
    else:
        i_, c_ = ctx.use(p.get("index"), "cat"), ctx.use(p.get("columns"), "cat")
        if not (i_ and c_):
            raise AnalysisError("交叉表需要：列、欄兩個類別變數")
        nm = p.get("normalize", "none")
        tab = pd.crosstab(ctx.d[i_], ctx.d[c_], normalize=False if nm == "none" else nm).reindex(index=ctx.order(i_), columns=ctx.order(c_))
        if nm != "none":
            tab = tab * 100
        ctx.code.append(f"tab = pd.crosstab(df[{i_!r}], df[{c_!r}], normalize={False if nm == 'none' else nm!r})" + (" * 100" if nm != "none" else ""))
        fmt = fmt or ("d" if nm == "none" else ".1f")
        if nm == "none":
            tab = tab.fillna(0).astype(int)
    if fmt is None:
        fmt = ".2f"
    ctx.call("heatmap", data=tab, mask=mask, fmt=fmt, **kw)
    if mode == "corr":
        ax.tick_params(axis="x", rotation=45)
        plt.setp(ax.get_xticklabels(), ha="right")
    return ctx.finish(fig, ax=ax, despine=False, legend=False)


# ====================================================================== 進階：關係與分布
@chart("lineplot", "折線圖 lineplot", ADV_REL, [
    col("x", "X（數值或有序類別）", "any"), col("y", "數值變數 Y", "numeric"),
    col("hue", "顏色 hue", "any", required=False), col("style", "線型 style", "categorical", required=False),
    sel("estimator", "估計量", ESTIMATOR + [["none", "不彙總（畫出每一點）"]]), sel("errorbar", "誤差", ERRORBAR),
    sel("err_style", "誤差呈現", [["band", "band 色帶"], ["bars", "bars 誤差線"]]), flag("markers", "顯示標記點", True),
] + appear(log=True, points=6, point_full=False, points_if={"markers": [True]}), "趨勢或時間序列；同一 X 有多筆資料時自動計算平均與信賴帶。", example={"x": "stage", "y": "biomarker", "hue": "group"})
def c_line(ctx, p):
    fig, ax = ctx.axes()
    x, y = ctx.use(p.get("x"), "any"), ctx.use(p.get("y"), "num")
    hue, style = ctx.use(p.get("hue"), "hue"), ctx.use(p.get("style"), "cat")
    if x in ctx.orders:
        ctx.d[x] = pd.Categorical(ctx.d[x], categories=ctx.order(x), ordered=True)
    est = p.get("estimator", "mean")
    ctx.call("lineplot", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), style=style, style_order=ctx.order(style),
             estimator=None if est == "none" else est, errorbar=_err(p.get("errorbar")) if est != "none" else None,
             err_style=p.get("err_style", "band"), markers=bool(p.get("markers", True)), palette=ctx.palette_for(hue),
             color=None if hue else ctx.c0, markersize=ctx.psize(6) if p.get("markers", True) else None, ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("kdeplot", "核密度圖 kdeplot", ADV_REL, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y（選填＝二維等高線）", "numeric", required=False),
    col("hue", "顏色 hue", "any", required=False), flag("fill", "填色 fill", True),
    sel("multiple", "多組呈現", [["layer", "layer 重疊"], ["stack", "stack 堆疊"], ["fill", "fill 條件機率"]]),
    num("bw_adjust", "平滑度 bw_adjust", 1, step=0.1), flag("cumulative", "累積", False), flag("common_norm", "共同標準化", True),
    num("levels", "等高線層數（二維）", 10, step=1),
] + appear(log=True), "平滑的機率密度曲線；兩變數時畫等高線圖。", example={"x": "biomarker", "hue": "stage", "fill": True})
def c_kde(ctx, p):
    fig, ax = ctx.axes()
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "hue")
    kw = dict(data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue), color=None if hue else ctx.c0,
              fill=bool(p.get("fill", True)), bw_adjust=_f(p.get("bw_adjust"), 1), common_norm=bool(p.get("common_norm", True)), ax=ax)
    if y:
        kw.update(levels=int(_f(p.get("levels"), 10)))
    else:
        kw.update(multiple=p.get("multiple", "layer"), cumulative=bool(p.get("cumulative")), alpha=0.5 if p.get("fill", True) else None)
    ctx.call("kdeplot", **kw)
    return ctx.finish(fig, ax=ax)


@chart("ecdfplot", "經驗累積分布 ecdfplot", ADV_REL, [
    col("x", "數值變數 X", "numeric"), col("hue", "顏色 hue", "any", required=False),
    sel("stat", "統計量", [["proportion", "比例"], ["percent", "百分比"], ["count", "次數"]]),
    flag("complementary", "互補（1 − ECDF，類似存活曲線）", False),
] + appear(log=True), "每個數值以下的累積比例，不需要分組區間，最忠實呈現分布。", example={"x": "crp", "hue": "stage"})
def c_ecdf(ctx, p):
    fig, ax = ctx.axes()
    x, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("hue"), "hue")
    ctx.call("ecdfplot", data=ctx.d, x=x, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue), color=None if hue else ctx.c0,
             stat=p.get("stat", "proportion"), complementary=bool(p.get("complementary")), ax=ax)
    return ctx.finish(fig, ax=ax)


@chart("rugplot", "地毯圖 rugplot", ADV_REL, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y（選填）", "numeric", required=False),
    col("hue", "顏色 hue", "any", required=False), num("rug_height", "地毯高度", 0.05, step=0.01),
    sel("with", "搭配", [["kde", "搭配 kdeplot"], ["scatter", "搭配 scatterplot（需 Y）"], ["none", "只畫 rug"]]),
] + appear(log=True, points=6, point_alpha=0.7, points_if={"with": ["scatter"]}), "在軸上以短線標示每個觀測值的位置，常與 KDE 或散佈圖搭配。", example={"x": "biomarker", "y": "crp", "hue": "death", "with": "scatter"})
def c_rug(ctx, p):
    fig, ax = ctx.axes()
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "hue")
    common = dict(data=ctx.d, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue), color=None if hue else ctx.c0, ax=ax)
    w = p.get("with", "kde")
    if w == "scatter" and y:
        ctx.call("scatterplot", x=x, y=y, **common, **ctx.scatter_kw(6))
    elif w == "kde":
        ctx.call("kdeplot", x=x, fill=True, alpha=0.4, **common)
    ctx.call("rugplot", x=x, y=y if w == "scatter" else None, height=_f(p.get("rug_height"), 0.05),
             **{**common, "legend": w == "none"})
    return ctx.finish(fig, ax=ax)


# ====================================================================== 進階：迴歸與矩陣
@chart("residplot", "殘差圖 residplot", ADV_MAT, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"),
    num("order", "多項式次數", 1, step=1, min=1, max=5), flag("lowess", "加 LOWESS 平滑線", True), flag("robust", "穩健迴歸", False),
] + appear(legend=False, points=4.5, point_alpha=0.6), "迴歸殘差對 X 作圖，檢查線性與變異數同質假設。", example={"x": "age", "y": "sbp", "lowess": True})
def c_resid(ctx, p):
    fig, ax = ctx.axes()
    x, y = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num")
    ctx.call("residplot", data=ctx.d, x=x, y=y, order=int(_f(p.get("order"), 1)), lowess=bool(p.get("lowess", True)),
             robust=bool(p.get("robust")), color=ctx.c0, line_kws={"color": ctx.c1, "lw": 2},
             scatter_kws=ctx.scatter_kw(4.5, lw_key="linewidths"), ax=ax)
    ax.axhline(0, ls="--", color="0.4", lw=1)
    return ctx.finish(fig, ax=ax, legend=False)


@chart("clustermap", "階層聚類熱圖 clustermap", ADV_MAT, [
    cols("vars", "數值變數（≥ 2）", "numeric", min_count=2),
    sel("data_mode", "資料", [["obs", "觀測值 × 變數"], ["corr", "變數相關矩陣"]]),
    sel("scale", "標準化", [["z_col", "各變數 z-score"], ["std_col", "各變數 0–1"], ["z_row", "各列 z-score"], ["none", "不標準化"]], show_if={"data_mode": ["obs"]}),
    sel("method", "聚類方法 method", [["average", "average"], ["complete", "complete"], ["single", "single"], ["ward", "ward"], ["weighted", "weighted"], ["centroid", "centroid"], ["median", "median"]]),
    sel("metric", "距離 metric", [["euclidean", "euclidean"], ["correlation", "correlation"], ["cityblock", "cityblock"], ["cosine", "cosine"]]),
    col("row_colors_by", "列顏色標記（類別，選填）", "categorical", required=False, show_if={"data_mode": ["obs"]}),
    num("max_rows", "最多列數（超過抽樣）", 300, step=50, show_if={"data_mode": ["obs"]}),
    sel("cmap", "色階 cmap", CMAPS),
] + appear(w=8, h=8, legend=False), "依相似度重新排序列與欄並畫出樹狀圖，常用於基因表現、生物標記分群。圖形層級：回傳 ClusterGrid，取 g.figure。",
    level="figure", example={"vars": ["age", "bmi", "sbp", "cholesterol", "crp", "biomarker", "score_week0", "tumor_size_r1"], "row_colors_by": "stage"})
def c_cluster(ctx, p):
    vs = [ctx.use(v, "num") for v in (p.get("vars") or [])]
    if len(vs) < 2:
        raise AnalysisError("至少需要 2 個數值變數")
    method, metric = p.get("method", "average"), p.get("metric", "euclidean")
    if method in ("ward", "centroid", "median") and metric != "euclidean":
        ctx.warnings.append(f"{method} 法只能搭配 euclidean 距離，已自動改用 euclidean。")
        metric = "euclidean"
    cmap = ctx.cmap(p.get("cmap", "vlag"))
    kw = dict(method=method, metric=metric, cmap=cmap, figsize=(ctx.W, ctx.H))
    if p.get("data_mode") == "corr":
        X = ctx.d[vs].corr()
        ctx.code.append(f"tab = df[{vs!r}].corr()")
        kw.update(vmin=-1, vmax=1, center=0, annot=len(vs) <= 12, fmt=".2f")
    else:
        rc = ctx.use(p.get("row_colors_by"), "cat")
        sub = ctx.d[vs + ([rc] if rc else [])].dropna()
        mx = int(_f(p.get("max_rows"), 300))
        if len(sub) > mx:
            sub = sub.sample(mx, random_state=0)
            ctx.warnings.append(f"資料超過 {mx} 列，已隨機抽樣 {mx} 列。")
        X = sub[vs]
        ctx.code.append(f"tab_all = df[{vs + ([rc] if rc else [])!r}].dropna()" + (f".sample({mx}, random_state=0)" if len(ctx.d[vs + ([rc] if rc else [])].dropna()) > mx else "")
                        + f"\ntab = tab_all[{vs!r}]")
        sc = p.get("scale", "z_col")
        if sc == "z_col":
            kw["z_score"] = 1
        elif sc == "z_row":
            kw["z_score"] = 0
        elif sc == "std_col":
            kw["standard_scale"] = 1
        if sc in ("z_col", "z_row"):
            kw["center"] = 0
        if rc:
            lv = ctx.order(rc)
            cols_ = sns.color_palette(ctx.pal, len(lv))
            lut = dict(zip(lv, cols_))
            kw["row_colors"] = ctx.named(sub[rc].map(lut), "row_colors")
            ctx.code.append(f"row_colors = tab_all[{rc!r}].map(dict(zip({lv!r}, sns.color_palette({ctx.pal_code}, {len(lv)}))))")
    g = ctx.call("clustermap", assign="g", data=X, **{k: v for k, v in kw.items() if k != "row_colors"}, row_colors=kw.get("row_colors"))
    if kw.get("row_colors") is not None:
        from matplotlib.patches import Patch
        g.ax_heatmap.legend(handles=[Patch(color=c, label=l) for l, c in zip(ctx.order(p.get("row_colors_by")), sns.color_palette(ctx.pal, len(ctx.order(p.get("row_colors_by")))))],
                            title=p.get("row_colors_by"), loc="upper left", bbox_to_anchor=(1.15, 1.15), frameon=False)
    fig = ctx.grid_fig(g)
    if p.get("title"):
        fig.suptitle(p["title"], fontweight="bold", y=1.02)
    return fig


# ====================================================================== 進階：圖形層級函式
FACETS = [col("col", "分欄 col（選填）", "categorical", required=False), col("row", "分列 row（選填）", "categorical", required=False),
          num("col_wrap", "每列最多幾欄 col_wrap（無 row 時）", None, step=1)]


def facet_kw(ctx, p):
    c, r = ctx.use(p.get("col"), "cat"), ctx.use(p.get("row"), "cat")
    kw = dict(col=c, row=r, col_order=ctx.order(c), row_order=ctx.order(r), **ctx.figkw())
    if c and not r and p.get("col_wrap"):
        kw["col_wrap"] = int(p["col_wrap"])
    return kw


@chart("catplot", "catplot（類別圖 × 分面）", ADV_FIG, [
    sel("kind", "種類 kind", [["box", "box"], ["violin", "violin"], ["boxen", "boxen"], ["strip", "strip"], ["swarm", "swarm"], ["point", "point"], ["bar", "bar"], ["count", "count"]]),
    CAT_X, col("y", "數值變數 Y（count 不需要）", "numeric", required=False), HUE_C, *FACETS, flag("sharey", "共用 Y 軸", True),
] + appear(w=5, h=4, log=True, size_help="圖形層級函式：每個子圖的大小", points=4, point_alpha=0.8, points_if={"kind": ["strip", "swarm", "point"]}),
    "8 種類別圖的圖形層級版本，可依 col / row 分面。回傳 FacetGrid（不是 ax），以 g.figure 輸出。",
    level="figure", example={"kind": "violin", "x": "group", "y": "score_week12", "hue": "sex", "col": "stage", "col_wrap": 2})
def c_catplot(ctx, p):
    kind = p.get("kind", "box")
    kw = cat_kw(ctx, p, need_y=kind != "count", x_required=kind in ("point", "bar", "count"), limit=1500 if kind == "swarm" else None)
    kw.pop("palette", None) if not kw.get("hue") else None
    if kind == "count":
        kw.pop("y", None) if p.get("orient") != "h" else kw.pop("x", None)
    pk = ctx.strip_kw(4) if kind in ("strip", "swarm") else ({"markersize": ctx.psize(4) * 1.6} if kind == "point" else {})
    g = ctx.call("catplot", assign="g", **kw, kind=kind, sharey=bool(p.get("sharey", True)), **pk, **facet_kw(ctx, p))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("displot", "displot（分布圖 × 分面）", ADV_FIG, [
    sel("kind", "種類 kind", [["hist", "hist 直方圖"], ["kde", "kde 密度"], ["ecdf", "ecdf 累積"]]),
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y（選填，二維）", "numeric", required=False),
    col("hue", "顏色 hue", "any", required=False), *FACETS, flag("kde", "hist 疊加 KDE", True), flag("rug", "加 rug", False),
    flag("common_norm", "共同標準化", False),
] + appear(w=5, h=4, log=True, size_help="圖形層級函式：每個子圖的大小"),
    "histplot / kdeplot / ecdfplot 的圖形層級版本，可分面。回傳 FacetGrid，以 g.figure 輸出。",
    level="figure", example={"kind": "hist", "x": "biomarker", "hue": "group", "col": "stage", "col_wrap": 2, "kde": True})
def c_displot(ctx, p):
    kind = p.get("kind", "hist")
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "hue")
    extra = {}
    if kind == "hist" and not y:
        extra["kde"] = bool(p.get("kde", True))
    if kind == "ecdf" and y:
        raise AnalysisError("ecdf 只能畫單一變數")
    g = ctx.call("displot", assign="g", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.palette_for(hue),
                 color=None if hue else ctx.c0, kind=kind, rug=bool(p.get("rug")), common_norm=bool(p.get("common_norm")),
                 **extra, **facet_kw(ctx, p))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("relplot", "relplot（關係圖 × 分面）", ADV_FIG, [
    sel("kind", "種類 kind", [["scatter", "scatter 散佈"], ["line", "line 折線"]]),
    col("x", "X", "any"), col("y", "數值變數 Y", "numeric"), col("hue", "顏色 hue", "any", required=False),
    col("style", "形狀 / 線型 style", "categorical", required=False), col("size", "大小 size", "any", required=False), *FACETS,
] + appear(w=5, h=4, log=True, size_help="圖形層級函式：每個子圖的大小", points=5, point_alpha=0.8, point_edge="white", points_if={"kind": ["scatter"]}),
    "scatterplot / lineplot 的圖形層級版本，可分面。回傳 FacetGrid，以 g.figure 輸出。",
    level="figure", example={"kind": "scatter", "x": "age", "y": "sbp", "hue": "diabetes", "col": "sex"})
def c_relplot(ctx, p):
    kind = p.get("kind", "scatter")
    x, y = ctx.use(p.get("x"), "num" if kind == "scatter" else "any"), ctx.use(p.get("y"), "num")
    hue, style, size = ctx.use(p.get("hue"), "hue"), ctx.use(p.get("style"), "cat"), ctx.use(p.get("size"), "hue")
    if kind == "line" and x in ctx.orders:
        ctx.d[x] = pd.Categorical(ctx.d[x], categories=ctx.order(x), ordered=True)
    g = ctx.call("relplot", assign="g", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), style=style, style_order=ctx.order(style),
                 size=size, palette=ctx.palette_for(hue), color=None if hue else ctx.c0, kind=kind,
                 **({k: v for k, v in ctx.scatter_kw(5, marker=not style).items() if not (size and k == "s")} if kind == "scatter" else {}),
                 **facet_kw(ctx, p))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("lmplot", "lmplot（迴歸圖 × 分組 / 分面）", ADV_FIG, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"), HUE_C, *FACETS,
    num("order", "多項式次數", 1, step=1, min=1, max=5), flag("logistic", "邏輯斯", False), flag("lowess", "LOWESS", False),
    flag("robust", "穩健", False), sel("ci", "信賴帶", [["95", "95%"], ["68", "68%"], ["none", "不顯示"]]), flag("truncate", "truncate", True),
] + appear(w=5, h=4, log=False, size_help="圖形層級函式：每個子圖的大小", points=4.5, point_alpha=0.55),
    "regplot 的圖形層級版本：支援 hue 分組各畫一條迴歸線，並可分面。回傳 FacetGrid，以 g.figure 輸出。",
    level="figure", example={"x": "age", "y": "sbp", "hue": "group", "col": "sex"})
def c_lmplot(ctx, p):
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "cat")
    order = int(_f(p.get("order"), 1))
    if sum([order > 1, bool(p.get("logistic")), bool(p.get("lowess")), bool(p.get("robust"))]) > 1:
        raise AnalysisError("多項式、logistic、lowess、robust 只能擇一")
    ci = None if p.get("ci") == "none" else int(p.get("ci") or 95)
    g = ctx.call("lmplot", assign="g", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None,
                 order=order if order > 1 else None, logistic=bool(p.get("logistic")) or None, lowess=bool(p.get("lowess")) or None,
                 robust=bool(p.get("robust")) or None, ci=ci, truncate=bool(p.get("truncate", True)),
                 markers=ctx.marker(), scatter_kws=ctx.scatter_kw(4.5, marker=False, lw_key="linewidths"), **facet_kw(ctx, p))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("pairplot", "pairplot（變數兩兩配對）", ADV_FIG, [
    cols("vars", "數值變數（2–8 個）", "numeric", min_count=2), HUE_C,
    sel("kind", "非對角 kind", [["scatter", "scatter"], ["kde", "kde"], ["hist", "hist"], ["reg", "reg"]]),
    sel("diag_kind", "對角 diag_kind", [["auto", "auto"], ["hist", "hist"], ["kde", "kde"], ["none", "none"]]),
    flag("corner", "只畫下三角 corner", True),
] + appear(w=2.4, h=2.4, size_help="pairplot：每個小圖的大小", points=4, point_alpha=0.6, points_if={"kind": ["scatter", "reg"]}),
    "所有變數兩兩散佈圖矩陣，對角線為各變數分布。回傳 PairGrid，以 g.figure 輸出。",
    level="figure", example={"vars": ["age", "sbp", "bmi", "biomarker"], "hue": "group", "diag_kind": "kde"})
def c_pairplot(ctx, p):
    vs = [ctx.use(v, "num") for v in (p.get("vars") or [])]
    if not 2 <= len(vs) <= 8:
        raise AnalysisError("請選 2–8 個數值變數")
    hue = ctx.use(p.get("hue"), "cat")
    ctx.limit(3000, "pairplot")
    dk = p.get("diag_kind", "auto")
    g = ctx.call("pairplot", assign="g", data=ctx.d, vars=vs, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None,
                 kind=p.get("kind", "scatter"), diag_kind=None if dk == "none" else dk, corner=bool(p.get("corner", True)),
                 height=ctx.H, aspect=round(ctx.W / ctx.H, 3),
                 plot_kws=ctx.scatter_kw(4) if p.get("kind", "scatter") == "scatter" else
                 ({"scatter_kws": ctx.scatter_kw(4, lw_key="linewidths")} if p.get("kind") == "reg" else None))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("jointplot", "jointplot（雙變數＋邊際分布）", ADV_FIG, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"), HUE_C,
    sel("kind", "種類 kind", [["scatter", "scatter"], ["kde", "kde"], ["hist", "hist"], ["hex", "hex 六角箱"], ["reg", "reg 迴歸"], ["resid", "resid 殘差"]]),
    num("ratio", "主圖 / 邊際比例 ratio", 5, step=1), flag("marginal_ticks", "邊際圖刻度", False),
] + appear(w=6.5, h=6.5, legend=True, size_help="jointplot 為正方形，取圖高", points=5.5, point_alpha=0.8, points_if={"kind": ["scatter", "reg", "resid"]}),
    "中央雙變數圖＋上方與右方的邊際分布。回傳 JointGrid，以 g.figure 輸出。",
    level="figure", example={"x": "age", "y": "sbp", "hue": "group", "kind": "kde"})
def c_jointplot(ctx, p):
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "cat")
    kind = p.get("kind", "scatter")
    if hue and kind in ("hex", "reg", "resid"):
        raise AnalysisError(f"kind = {kind} 不支援 hue，請清除 hue 或改用 scatter / kde / hist")
    g = ctx.call("jointplot", assign="g", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None,
                 color=None if hue else ctx.c0, kind=kind, height=ctx.H, ratio=int(_f(p.get("ratio"), 5)),
                 marginal_ticks=bool(p.get("marginal_ticks")),
                 **(ctx.scatter_kw(5.5) if kind == "scatter" else
                    {"scatter_kws": ctx.scatter_kw(5.5, lw_key="linewidths")} if kind in ("reg", "resid") else {}))
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


# ====================================================================== 進階：自訂網格
@chart("facetgrid", "FacetGrid（自訂分面）", ADV_GRID, [
    sel("func", "每格要畫的函式 map_dataframe", [["histplot", "histplot"], ["kdeplot", "kdeplot"], ["ecdfplot", "ecdfplot"], ["scatterplot", "scatterplot"],
                                         ["lineplot", "lineplot"], ["regplot", "regplot"], ["boxplot", "boxplot"], ["violinplot", "violinplot"]]),
    col("x", "X", "any"), col("y", "Y（hist / kde / ecdf 可不選）", "any", required=False),
    col("hue", "顏色 hue", "categorical", required=False), *FACETS,
] + appear(w=4, h=3.2, size_help="每個子圖的大小", points=5, point_alpha=0.8, points_if={"func": ["scatterplot", "regplot"]}),
    "sns.FacetGrid + g.map_dataframe()：任意軸層級函式套用到每個分面。", level="figure",
    example={"func": "kdeplot", "x": "biomarker", "hue": "group", "col": "stage", "col_wrap": 2})
def c_facetgrid(ctx, p):
    fn = p.get("func", "histplot")
    catx = fn in ("boxplot", "violinplot")
    x = ctx.use(p.get("x"), "cat" if catx else "num")
    y = ctx.use(p.get("y"), "num")
    if fn in ("scatterplot", "lineplot", "regplot", "boxplot", "violinplot") and not y:
        raise AnalysisError(f"{fn} 需要 Y")
    hue = ctx.use(p.get("hue"), "cat")
    if fn == "regplot" and hue:
        ctx.warnings.append("regplot 在 FacetGrid 中會依 hue 各畫一條線。")
    fk = facet_kw(ctx, p)
    g = ctx.call("FacetGrid", assign="g", data=ctx.d, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None, **fk)
    extra = {"order": ctx.order(x)} if catx else {}
    if fn == "scatterplot":
        extra.update(ctx.scatter_kw(5))
    elif fn == "regplot":
        extra.update(marker=ctx.marker(), scatter_kws=ctx.scatter_kw(5, marker=False, lw_key="linewidths"))
    g.map_dataframe(getattr(sns, fn), x=x, y=y, **extra)
    ctx.code.append(f"g.map_dataframe(sns.{fn}, x={x!r}" + (f", y={y!r}" if y else "") + _kwstr(extra) + ")")
    if hue:
        g.add_legend()
        ctx.code.append("g.add_legend()")
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


def _corr_upper(g, d, vs):
    for i in range(len(vs)):
        for j in range(len(vs)):
            if j > i:
                ax = g.axes[i, j]
                if ax is None:
                    continue
                sub = d[[vs[i], vs[j]]].dropna()
                r, pv = stats.pearsonr(sub[vs[j]], sub[vs[i]]) if len(sub) > 2 else (np.nan, np.nan)
                for art in list(ax.collections) + list(ax.lines) + list(ax.patches):
                    art.remove()
                ax.grid(False)
                for sp in ax.spines.values():
                    sp.set_visible(False)
                ax.tick_params(left=False, bottom=False, labelleft=False, labelbottom=False)
                st = "***" if pv < 0.001 else "**" if pv < 0.01 else "*" if pv < 0.05 else ""
                rr = 0 if np.isnan(r) else r
                ax.text(0.5, 0.5, f"r = {r:.2f}{st}", ha="center", va="center", fontsize=11 + 12 * abs(rr),
                        fontweight="bold", color="#b2182b" if rr > 0 else "#2166ac", alpha=0.45 + 0.55 * min(1, abs(rr) * 2),
                        transform=ax.transAxes)


@chart("pairgrid", "PairGrid（自訂上 / 下 / 對角）", ADV_GRID, [
    cols("vars", "數值變數（2–8 個）", "numeric", min_count=2), HUE_C,
    sel("upper", "上三角", [["corr", "相關係數 r（含星號）"], ["scatterplot", "scatterplot"], ["kdeplot", "kdeplot"], ["histplot", "histplot"], ["regplot", "regplot"], ["none", "空白"]]),
    sel("lower", "下三角", [["scatterplot", "scatterplot"], ["kdeplot", "kdeplot"], ["histplot", "histplot"], ["regplot", "regplot"], ["none", "空白"]]),
    sel("diag", "對角線", [["histplot", "histplot"], ["kdeplot", "kdeplot"], ["ecdfplot", "ecdfplot"], ["none", "空白"]]),
] + appear(w=2.4, h=2.4, size_help="每個小圖的大小", points=3.8, point_alpha=0.6),
    "sns.PairGrid：上三角、下三角、對角線可各自指定不同圖形（例如上三角放相關係數）。", level="figure",
    example={"vars": ["age", "sbp", "bmi", "crp"], "upper": "corr", "lower": "kdeplot", "diag": "histplot"})
def c_pairgrid(ctx, p):
    vs = [ctx.use(v, "num") for v in (p.get("vars") or [])]
    if not 2 <= len(vs) <= 8:
        raise AnalysisError("請選 2–8 個數值變數")
    hue = ctx.use(p.get("hue"), "cat")
    ctx.limit(3000, "PairGrid")
    g = ctx.call("PairGrid", assign="g", data=ctx.d, vars=vs, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None,
                 height=ctx.H, aspect=round(ctx.W / ctx.H, 3))
    kws = {"scatterplot": ctx.scatter_kw(3.8), "regplot": {"scatter_kws": ctx.scatter_kw(3.2, lw_key="linewidths")},
           "kdeplot": {}, "histplot": {}, "ecdfplot": {}}
    lower, upper, diag = p.get("lower", "scatterplot"), p.get("upper", "corr"), p.get("diag", "histplot")
    color = {} if hue else {"color": ctx.c0}
    if lower != "none":
        g.map_lower(getattr(sns, lower), **kws[lower], **color)
        ctx.code.append(f"g.map_lower(sns.{lower}{_kwstr(kws[lower])})")
    if upper not in ("none", "corr"):
        g.map_upper(getattr(sns, upper), **kws[upper], **color)
        ctx.code.append(f"g.map_upper(sns.{upper}{_kwstr(kws[upper])})")
    if diag != "none":
        g.map_diag(getattr(sns, diag), **color)
        ctx.code.append(f"g.map_diag(sns.{diag})")
    if upper == "corr":
        _corr_upper(g, ctx.d, vs)
        ctx.code.append("# 上三角：逐格 ax.text() 標示 Pearson r 與顯著星號")
    if upper == "none":
        for i in range(len(vs)):
            for j in range(i + 1, len(vs)):
                g.axes[i, j].set_axis_off()
    if hue:
        g.add_legend()
        ctx.code.append("g.add_legend()")
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


@chart("jointgrid", "JointGrid（自訂中央 / 邊際）", ADV_GRID, [
    col("x", "數值變數 X", "numeric"), col("y", "數值變數 Y", "numeric"), HUE_C,
    sel("joint", "中央圖", [["scatterplot", "scatterplot"], ["kdeplot", "kdeplot"], ["histplot", "histplot"], ["regplot", "regplot（不支援 hue）"]]),
    sel("marginal", "邊際圖", [["histplot", "histplot"], ["kdeplot", "kdeplot"], ["boxplot", "boxplot"], ["violinplot", "violinplot"], ["rugplot", "rugplot"], ["ecdfplot", "ecdfplot"]]),
    num("ratio", "比例 ratio", 5, step=1), num("space", "間距 space", 0.2, step=0.05),
] + appear(w=6.5, h=6.5, size_help="正方形，取圖高", points=5.5, point_alpha=0.8, points_if={"joint": ["scatterplot", "regplot"]}),
    "sns.JointGrid：中央與邊際各自指定函式（例如中央迴歸、邊際盒鬚圖）。", level="figure",
    example={"x": "tumor_size_r1", "y": "tumor_size_r2", "joint": "regplot", "marginal": "boxplot"})
def c_jointgrid(ctx, p):
    x, y, hue = ctx.use(p.get("x"), "num"), ctx.use(p.get("y"), "num"), ctx.use(p.get("hue"), "cat")
    joint, marg = p.get("joint", "scatterplot"), p.get("marginal", "histplot")
    if hue and joint == "regplot":
        raise AnalysisError("regplot 不支援 hue")
    g = ctx.call("JointGrid", assign="g", data=ctx.d, x=x, y=y, hue=hue, hue_order=ctx.order(hue), palette=ctx.pal if hue else None,
                 height=ctx.H, ratio=int(_f(p.get("ratio"), 5)), space=_f(p.get("space"), 0.2))
    color = {} if hue else {"color": ctx.c0}
    jk = (ctx.scatter_kw(5.5) if joint == "scatterplot" else
          {"marker": ctx.marker(), "scatter_kws": ctx.scatter_kw(5.5, marker=False, lw_key="linewidths")} if joint == "regplot" else {})
    g.plot_joint(getattr(sns, joint), **color, **jk)
    g.plot_marginals(getattr(sns, marg), **color)
    ctx.code.append(f"g.plot_joint(sns.{joint}{_kwstr(jk)})\ng.plot_marginals(sns.{marg})")
    return ctx.finish(ctx.grid_fig(g), grid=g, despine=False)


# ====================================================================== 進階：Objects 介面
MARKS = {"Dot": so.Dot, "Dots": so.Dots, "Line": so.Line, "Lines": so.Lines, "Path": so.Path, "Area": so.Area, "Band": so.Band,
         "Bar": so.Bar, "Bars": so.Bars, "Range": so.Range, "Dash": so.Dash}
STATS = {"none": None, "Agg": so.Agg, "Est": so.Est, "Hist": so.Hist, "KDE": so.KDE, "Count": so.Count, "PolyFit": so.PolyFit, "Perc": so.Perc}
MOVES = {"none": None, "Dodge": lambda: [so.Dodge()], "Jitter": lambda: [so.Jitter(0.3)], "DodgeJitter": lambda: [so.Dodge(), so.Jitter(0.3)],
         "Stack": lambda: [so.Stack()], "Norm": lambda: [so.Norm()], "Shift": lambda: [so.Shift(x=0.2)]}
MOVE_CODE = {"Dodge": "so.Dodge()", "Jitter": "so.Jitter(0.3)", "DodgeJitter": "so.Dodge(), so.Jitter(0.3)", "Stack": "so.Stack()",
             "Norm": "so.Norm()", "Shift": "so.Shift(x=0.2)"}
MARK_OPTS = [[k, k] for k in MARKS]
STAT_OPTS = [["none", "無"], ["Agg", "Agg 平均"], ["Est", "Est 平均 ± 95% CI"], ["Hist", "Hist 直方"], ["KDE", "KDE 密度"],
             ["Count", "Count 計數"], ["PolyFit", "PolyFit 多項式擬合"], ["Perc", "Perc 百分位"]]
MOVE_OPTS = [["none", "無"], ["Dodge", "Dodge 並排"], ["Jitter", "Jitter 抖動"], ["DodgeJitter", "Dodge + Jitter"], ["Stack", "Stack 堆疊"],
             ["Norm", "Norm 標準化"], ["Shift", "Shift 位移"]]


@chart("objects", "so.Plot（Objects 介面）", ADV_OBJ, [
    col("x", "x", "any"), col("y", "y（選填）", "any", required=False), col("color", "color（選填）", "categorical", required=False),
    sel("mark1", "第 1 層 Mark", MARK_OPTS, default="Dots"), sel("stat1", "第 1 層 Stat", STAT_OPTS), sel("move1", "第 1 層 Move", MOVE_OPTS, default="Jitter"),
    sel("mark2", "第 2 層 Mark（選填）", [["none", "無"]] + MARK_OPTS, default="none"), sel("stat2", "第 2 層 Stat", STAT_OPTS),
    sel("move2", "第 2 層 Move", MOVE_OPTS),
    col("col", "分面 facet col（選填）", "categorical", required=False), col("row", "分面 facet row（選填）", "categorical", required=False),
] + appear(w=7, h=4.5, legend=False, points=4, point_alpha=0.8, point_full=False),
    "seaborn 0.12+ 的宣告式語法：so.Plot(df, x, y, color).add(Mark, Stat, Move)。任意組合 Mark × Stat × Move，例如 Dots+Jitter 疊 Range+Est。",
    level="figure", example={"x": "stage", "y": "biomarker", "color": "group", "mark1": "Dots", "move1": "DodgeJitter",
                             "mark2": "Range", "stat2": "Est", "move2": "Dodge"})
def c_objects(ctx, p):
    x = ctx.use(p.get("x"), "any")
    y = ctx.use(p.get("y"), "any")
    c = ctx.use(p.get("color"), "cat")
    if not x:
        raise AnalysisError("請選擇 x")
    plot = so.Plot(ctx.d, x=x, y=y, color=c)
    code = [f"p = so.Plot(df, x={x!r}" + (f", y={y!r}" if y else "") + (f", color={c!r}" if c else "") + ")"]
    for k in ("1", "2"):
        mk = p.get(f"mark{k}", "none" if k == "2" else "Dots")
        if mk in (None, "", "none"):
            continue
        st, mv = p.get(f"stat{k}", "none"), p.get(f"move{k}", "none")
        mkw = {"pointsize": ctx.psize(4)} if mk in ("Dot", "Dots") else {}
        args, txt = [MARKS[mk](**mkw)], [f"so.{mk}({', '.join(f'{k}={v!r}' for k, v in mkw.items())})"]
        if st and st != "none":
            args.append(STATS[st]())
            txt.append(f"so.{st}()")
        if mv and mv != "none":
            args += MOVES[mv]()
            txt.append(MOVE_CODE[mv])
        plot = plot.add(*args)
        code.append(f"p = p.add({', '.join(txt)})")
    fc, fr = ctx.use(p.get("col"), "cat"), ctx.use(p.get("row"), "cat")
    if fc or fr:
        plot = plot.facet(col=fc, row=fr, order={"col": ctx.order(fc), "row": ctx.order(fr)} if (fc and fr) else (ctx.order(fc) if fc else ctx.order(fr)))
        code.append(f"p = p.facet(col={fc!r}, row={fr!r})")
    scales = {}
    for axis, v in (("x", x), ("y", y)):
        if v in ctx.orders:
            scales[axis] = so.Nominal(order=ctx.order(v))
            code.append(f"p = p.scale({axis}=so.Nominal(order={ctx.order(v)!r}))")
    if c:
        scales["color"] = so.Nominal(sns.color_palette(ctx.pal, len(ctx.order(c))), order=ctx.order(c))
        code.append(f"p = p.scale(color=so.Nominal(sns.color_palette({ctx.pal_code}, {len(ctx.order(c))}), order={ctx.order(c)!r}))")
    if scales:
        plot = plot.scale(**scales)
    theme = {**sns.axes_style(ctx.p.get("theme") or "whitegrid"), **sns.plotting_context(ctx.p.get("context") or "notebook", _f(ctx.p.get("font_scale"), 1)),
             **theme_rc(ctx.p)}
    plot = plot.theme(theme).label(title=ctx.p.get("title") or None, x=ctx.p.get("xlabel") or None, y=ctx.p.get("ylabel") or None)
    plot = plot.layout(size=(ctx.W, ctx.H))
    code.append(f"p = p.theme({{**sns.axes_style({ctx.p.get('theme') or 'whitegrid'!r}), "
                f"**sns.plotting_context({ctx.p.get('context') or 'notebook'!r}, {_f(ctx.p.get('font_scale'), 1):g}), **{theme_rc(ctx.p, True)!r}}})")
    code.append(f"p = p.layout(size=({ctx.W:g}, {ctx.H:g}))")
    code.append("fig = p.plot()._figure  # Objects 介面：.plot() 回傳 Plotter，其 Figure 在 ._figure")
    ctx.code += code
    return plot.plot()._figure


# ====================================================================== 工具：調色盤
@chart("palplot", "調色盤預覽 palplot", TOOLS, [
    sel("mode", "顯示", [["journal", "期刊配色一覽"], ["all", "全部調色盤一覽"], ["one", "單一調色盤"]]),
    sel("palette", "調色盤", PALETTES, show_if={"mode": ["one"]}), num("n", "顏色數", 8, step=1, min=2, max=20),
], "預覽 seaborn、期刊（Nature / Science / NEJM / Lancet / JAMA / JCO / BMJ / Frontiers）與本站自訂的所有調色盤。",
    needs_data=False, example={"mode": "journal", "n": 8})
def c_pal(ctx, p):
    n = int(_f(p.get("n"), 8))
    mode = p.get("mode", "journal")
    if mode == "one":
        key = p.get("palette") or "deep"
        pal = CUSTOM_PALETTES.get(key, key)
        ctx.call("palplot", pal=ctx.named(sns.color_palette(pal, n), f"sns.color_palette({pal!r}, {n})"))
        fig = plt.gcf()
        fig.suptitle(PALETTE_LABEL.get(key, key), y=1.15)
        ctx.code.append(f"fig = plt.gcf()\nfig.suptitle({PALETTE_LABEL.get(key, key)!r}, y=1.15)")
        return fig
    names = [k for k, _, g in PALETTES if mode == "all" or g in (G_JOUR, G_PAPER)]
    fig, axes = plt.subplots(len(names), 1, figsize=(n * 0.6 + 3.5, len(names) * 0.42))
    for ax, nm in zip(axes, names):
        cs = sns.color_palette(CUSTOM_PALETTES.get(nm, nm), n)
        ax.imshow(np.arange(n).reshape(1, n), cmap=ListedColormap(cs), aspect="auto")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_ylabel(PALETTE_LABEL.get(nm, nm), rotation=0, ha="right", va="center", fontsize=10)
        for sp in ax.spines.values():
            sp.set_visible(False)
    used = {k: CUSTOM_PALETTES[k] for k in names if k in CUSTOM_PALETTES}
    ctx.pre.append("from matplotlib.colors import ListedColormap")
    ctx.pre.append(f"CUSTOM = {used!r}")
    ctx.code.append(
        f"labels = {[PALETTE_LABEL.get(k, k) for k in names]!r}\n"
        f"names = {names!r}\n"
        f"fig, axes = plt.subplots(len(names), 1, figsize=({n * 0.6 + 3.5:g}, len(names) * 0.42))\n"
        "for ax, name, label in zip(axes, names, labels):\n"
        f"    colors = sns.color_palette(CUSTOM.get(name, name), {n})\n"
        f"    ax.imshow(np.arange({n}).reshape(1, {n}), cmap=ListedColormap(colors), aspect='auto')\n"
        "    ax.set(xticks=[], yticks=[])\n"
        "    ax.set_ylabel(label, rotation=0, ha='right', va='center')")
    return fig


# ====================================================================== 輸出
MIME = {"png": "image/png", "svg": "image/svg+xml", "pdf": "application/pdf", "tiff": "image/tiff"}


def render(df: pd.DataFrame | None, cid: str, p: dict, fmt: str = "png", dpi: int = 110):
    spec = CHARTS.get(cid)
    if not spec:
        raise AnalysisError(f"未知的圖形：{cid}")
    if fmt not in MIME:
        raise AnalysisError("不支援的格式")
    p = {k: v for k, v in p.items()}
    with LOCK, warnings.catch_warnings(record=True) as wl:
        warnings.simplefilter("always")
        plt.close("all")
        style, context = p.get("theme") or "whitegrid", p.get("context") or "notebook"
        fs = _f(p.get("font_scale"), 1.0)
        dpi = int(max(50, min(int(dpi or 300), MAX_DPI)))
        sns.set_theme(style=style, context=context, font_scale=fs, palette=CUSTOM_PALETTES.get(p.get("palette"), p.get("palette") or "deep"),
                      rc=theme_rc(p))
        ctx = Ctx(df, p)
        if p.get("font") == "helvetica" and BROWSER:
            ctx.warnings.append("網頁版沒有 Helvetica，已以字寬相同的 Arial 相容字型（Arimo）代替；下方程式碼在有 Helvetica 的電腦會自動使用。")
        elif p.get("font") == "helvetica" and not HELVETICA_FOUND:
            ctx.warnings.append("本機未安裝 Helvetica，已以 Arial 代替（字形與字寬幾乎相同，Nature、Cell 等期刊皆接受 Helvetica 或 Arial）。"
                                "若有 Helvetica 字型檔，放進 biostat-lab/fonts/ 資料夾並重新啟動網站即可；下方程式碼在有 Helvetica 的電腦會自動使用。")
        try:
            fig = spec["fn"](ctx, p)
            xr = p.get("xrot")
            if xr not in (None, "", "auto"):
                _rotate_xticks(fig, float(xr))
                ctx.post.append(f"for a in fig.axes:\n    a.tick_params(axis='x', labelrotation={float(xr):g})"
                                + ("\n    plt.setp(a.get_xticklabels(), ha='right', rotation_mode='anchor')" if 0 < float(xr) < 90 else ""))
            buf = io.BytesIO()
            kw = dict(format=fmt, dpi=dpi, bbox_inches="tight", facecolor="white")
            if fmt == "tiff":
                kw["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(buf, **kw)
        except AnalysisError:
            plt.close("all")
            raise
        except Exception as e:  # noqa: BLE001
            plt.close("all")
            raise AnalysisError(f"繪圖失敗：{type(e).__name__}: {e}")
        plt.close("all")
        for w in wl:
            msg = str(w.message)
            if any(k in msg for k in ("cannot be placed", "points cannot", "Ignoring `palette`", "Dataset has 0 variance", "bins", "is_categorical")):
                short = msg.split("\n")[0][:160]
                if "cannot be placed" in msg:
                    short = "部分點無法在 swarmplot 中排開（點太多或太密），可改用 stripplot 或縮小點大小。"
                if short not in ctx.warnings:
                    ctx.warnings.append(short)
    code = _assemble_code(ctx, spec, p, dpi if fmt != "png" or dpi != 110 else 300)
    return buf.getvalue(), ctx, code


def _assemble_code(ctx: Ctx, spec: dict, p: dict, dpi: int = 300) -> str:
    lines = ["import matplotlib.pyplot as plt", "import numpy as np", "import pandas as pd", "import seaborn as sns"]
    if spec["id"] == "objects":
        lines.append("import seaborn.objects as so")
    lines += ["", "df = pd.read_csv('你的資料.csv')", ""] if spec["needs_data"] else [""]
    lines += [
              f"sns.set_theme(style={p.get('theme') or 'whitegrid'!r}, context={p.get('context') or 'notebook'!r}, "
              f"font_scale={_f(p.get('font_scale'), 1.0):g},",
              f"              rc={theme_rc(p, True)!r})",
              "# ↑ font.family 依序備援：英文用第一個字型，缺字（中文）自動改用後面的字型"]
    lines += list(dict.fromkeys(ctx.pre)) + ctx.code + ctx.post
    figure_level = ctx.grid is not None or spec["level"] == "figure"
    lines += ["", f"fig.savefig('figure.png', dpi={dpi}, bbox_inches='tight')",
              "# Streamlit：st.pyplot(fig)" + ("  ← 圖形層級函式請傳 g.figure，不是 ax" if figure_level else "")]
    return "\n".join(lines)


PREVIEW_DPI = 110


def render_preview(df, cid, p) -> dict:
    img, ctx, code = render(df, cid, p, "png", PREVIEW_DPI)
    from PIL import Image
    w, h = Image.open(io.BytesIO(img)).size
    return {"image": "data:image/png;base64," + base64.b64encode(img).decode(), "code": code, "warnings": ctx.warnings,
            "title": CHARTS[cid]["name"], "level": CHARTS[cid]["level"],
            "inches": [round(w / PREVIEW_DPI, 3), round(h / PREVIEW_DPI, 3)], "preview_dpi": PREVIEW_DPI, "max_dpi": MAX_DPI}
