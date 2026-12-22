"""Plotly 圖表（以 dict 形式回傳給前端）。"""
from __future__ import annotations

import numpy as np
from scipy import stats

PAL = ["#7a00a8", "#ff2d95", "#ff8a00", "#00a6a6", "#2b59c3", "#e63946", "#5aa02c", "#8d5524", "#b06bff", "#222222"]


def color(i: int) -> str:
    return PAL[i % len(PAL)]


def rgba(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{a})"


def _list(x):
    return [None if (v is None or (isinstance(v, float) and np.isnan(v))) else float(v) for v in np.asarray(x, dtype=float)]


def box_fig(groups: dict, title: str, ylabel: str, show_points: bool = True) -> tuple[list, dict]:
    data = []
    for i, (lab, vals) in enumerate(groups.items()):
        vals = np.asarray(vals, dtype=float)
        data.append({
            "type": "box", "y": _list(vals), "name": str(lab), "boxmean": True,
            "boxpoints": "all" if (show_points and len(vals) <= 400) else "outliers",
            "jitter": 0.45, "pointpos": 0, "marker": {"size": 4, "opacity": 0.55, "color": color(i)},
            "line": {"color": "#000", "width": 1.5}, "fillcolor": rgba(color(i), 0.45),
        })
    return data, {"title": title, "yaxis": {"title": ylabel}, "showlegend": False}


def hist_fig(x, title: str, xlabel: str, normal: bool = True) -> tuple[list, dict]:
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    data = [{"type": "histogram", "x": _list(x), "name": "次數", "histnorm": "probability density" if normal else "",
             "marker": {"color": rgba(PAL[0], 0.65), "line": {"color": "#000", "width": 1}}}]
    if normal and len(x) > 2 and np.std(x) > 0:
        xs = np.linspace(x.min(), x.max(), 120)
        data.append({"type": "scatter", "x": _list(xs), "y": _list(stats.norm.pdf(xs, x.mean(), x.std(ddof=1))),
                     "mode": "lines", "name": "常態曲線", "line": {"color": PAL[1], "width": 3}})
    return data, {"title": title, "xaxis": {"title": xlabel}, "yaxis": {"title": "密度" if normal else "次數"}, "bargap": 0.04}


def qq_fig(series: dict, title: str) -> tuple[list, dict]:
    data = []
    for i, (lab, x) in enumerate(series.items()):
        x = np.asarray(x, dtype=float)
        x = x[~np.isnan(x)]
        if len(x) < 3:
            continue
        (osm, osr), (slope, inter, _) = stats.probplot(x, dist="norm")
        if len(osm) > 1500:
            idx = np.linspace(0, len(osm) - 1, 1500).astype(int)
            osm, osr = osm[idx], osr[idx]
        data.append({"type": "scatter", "mode": "markers", "x": _list(osm), "y": _list(osr), "name": str(lab),
                     "marker": {"size": 5, "color": color(i), "line": {"color": "#000", "width": 0.5}}})
        data.append({"type": "scatter", "mode": "lines", "x": [float(osm.min()), float(osm.max())],
                     "y": [float(inter + slope * osm.min()), float(inter + slope * osm.max())],
                     "name": f"{lab} 參考線", "line": {"color": color(i), "dash": "dash"}, "showlegend": False})
    return data, {"title": title, "xaxis": {"title": "理論分位數 (常態)"}, "yaxis": {"title": "樣本分位數"}}


def forest_fig(labels, est, lo, hi, title: str, xlabel: str, ref: float = 1.0, log: bool = True) -> tuple[list, dict, int]:
    n = len(labels)
    y = list(range(n))[::-1]
    est, lo, hi = _list(est), _list(lo), _list(hi)
    data = [
        {"type": "scatter", "mode": "markers", "x": est, "y": y, "name": "估計值",
         "marker": {"symbol": "square", "size": 11, "color": PAL[1], "line": {"color": "#000", "width": 1}},
         "error_x": {"type": "data", "symmetric": False,
                     "array": [(h - e) if (h is not None and e is not None) else None for e, h in zip(est, hi)],
                     "arrayminus": [(e - l) if (l is not None and e is not None) else None for e, l in zip(est, lo)],
                     "color": "#000", "thickness": 2, "width": 6},
         "text": [f"{lab}: {e:.3f} ({l:.3f}–{h:.3f})" if None not in (e, l, h) else str(lab) for lab, e, l, h in zip(labels, est, lo, hi)],
         "hoverinfo": "text"},
    ]
    layout = {"title": title, "xaxis": {"title": xlabel, "type": "log" if log else "linear"},
              "yaxis": {"tickvals": y, "ticktext": [str(l) for l in labels], "automargin": True, "zeroline": False},
              "shapes": [{"type": "line", "x0": ref, "x1": ref, "yref": "paper", "y0": 0, "y1": 1,
                          "line": {"color": "#d00000", "dash": "dash", "width": 2}}],
              "showlegend": False, "margin": {"l": 160}}
    return data, layout, max(300, 40 * n + 120)


def scatter_fit(x, y, xlabel: str, ylabel: str, title: str) -> tuple[list, dict]:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    data = [{"type": "scatter", "mode": "markers", "x": _list(x), "y": _list(y), "name": "觀測值",
             "marker": {"size": 6, "color": rgba(PAL[0], 0.6), "line": {"color": "#000", "width": 0.5}}}]
    if len(x) > 2 and np.std(x) > 0:
        lr = stats.linregress(x, y)
        xs = np.linspace(x.min(), x.max(), 100)
        n = len(x)
        yhat = lr.intercept + lr.slope * xs
        resid = y - (lr.intercept + lr.slope * x)
        s = np.sqrt(np.sum(resid ** 2) / (n - 2))
        se = s * np.sqrt(1 / n + (xs - x.mean()) ** 2 / np.sum((x - x.mean()) ** 2))
        tq = stats.t.ppf(0.975, n - 2)
        data += [
            {"type": "scatter", "mode": "lines", "x": _list(xs), "y": _list(yhat + tq * se), "line": {"width": 0}, "showlegend": False, "hoverinfo": "skip"},
            {"type": "scatter", "mode": "lines", "x": _list(xs), "y": _list(yhat - tq * se), "fill": "tonexty",
             "fillcolor": rgba(PAL[1], 0.18), "line": {"width": 0}, "name": "95% CI", "hoverinfo": "skip"},
            {"type": "scatter", "mode": "lines", "x": _list(xs), "y": _list(yhat), "name": f"y = {lr.intercept:.3g} + {lr.slope:.3g}x",
             "line": {"color": PAL[1], "width": 3}},
        ]
    return data, {"title": title, "xaxis": {"title": xlabel}, "yaxis": {"title": ylabel}}
