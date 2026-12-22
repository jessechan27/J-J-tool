/* ==========================================================
   丁—丁 Dr. J 研究所 ─ 前端主程式
   ========================================================== */
(() => {
"use strict";

// ---------------- 狀態 ----------------
const S = {
  ds: null,            // 目前資料集資訊
  version: "raw",      // 分析用版本 raw | clean
  methods: [],
  method: null,
  results: [],
  viewOffset: 0,
  viewLimit: 50,
  profileCache: {},
  mode: "method",      // 統計分析左側選的是：method 分析方法 | chart 只畫圖
  charts: [],
  chart: null,
  chartTop: null,
  snsLast: null,       // 上一張 seaborn 圖的設定，新圖沿用外觀
  cleanSeq: 0,
};

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => Array.from(el.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const PALETTE = ["#7a00a8", "#ff2d95", "#ff8a00", "#00a6a6", "#2b59c3", "#e63946", "#5aa02c", "#8d5524", "#b06bff", "#222222"];

// ---------------- API ----------------
// 單一 index.html 版由 engine.js 在瀏覽器內計算；start.bat 版連到本機伺服器
const ENGINE = window.DINGDING_ENGINE || null;
const apiFetch = ENGINE ? ENGINE.fetch : (url, opts) => fetch(url, opts);
async function handle(r) {
  let body = null;
  try { body = await r.json(); } catch (e) { body = null; }
  if (!r.ok) {
    let msg = body && body.detail ? body.detail : `${r.status} ${r.statusText}`;
    if (Array.isArray(msg)) msg = msg.map((m) => m.msg || JSON.stringify(m)).join("; ");
    throw new Error(msg);
  }
  return body;
}
const API = {
  get: (url) => apiFetch(url).then(handle),
  post: (url, data) => apiFetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) }).then(handle),
  upload: (file) => {
    const fd = new FormData(); fd.append("file", file);
    return apiFetch("/api/upload", { method: "POST", body: fd })
      .catch((e) => { throw ENGINE ? e : new Error("連不到網站程式。請確認黑色視窗（start.bat）還開著，再重新整理本頁。"); }).then(handle);
  },
  del: (url) => apiFetch(url, { method: "DELETE" }).then(handle),
};

// ---------------- UI 小工具 ----------------
let toastTimer = null;
function toast(msg, isError = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isError ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, isError ? 7000 : 3200);
}
async function menacing(label, fn) {
  const ov = $("#menacing");
  $("#menacingText").textContent = label || "分析中…";
  ov.hidden = false;
  try { return await fn(); }
  finally { ov.hidden = true; }
}
function fmtNum(v) {
  if (v === null || v === undefined || v === "") return "";
  if (typeof v !== "number") return String(v);
  if (!isFinite(v)) return String(v);
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  const a = Math.abs(v);
  if (a !== 0 && (a < 0.001 || a >= 1e6)) return v.toExponential(3);
  return v.toFixed(a >= 100 ? 2 : 3);
}
function isNumLike(v) { return typeof v === "number" || (typeof v === "string" && /^[-+]?[\d,.]+(e[-+]?\d+)?%?$|^<\s?0\.\d+$/i.test(v.trim())); }

function tableHTML(t, opts = {}) {
  const cols = t.columns || [];
  const sigCol = cols.findIndex((c) => /^p(\b|值|-value|\s|$)|^p_adj|^p \(|^p\(|adj\. p|^Pr/i.test(String(c)));
  let h = `<table class="grid"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>`;
  for (const row of t.rows || []) {
    h += "<tr>";
    row.forEach((v, i) => {
      let cls = [];
      if (v === null || v === undefined || (opts.markNA && v === "")) { h += `<td class="na">NA</td>`; return; }
      if (typeof v === "number" || (i > 0 && isNumLike(v))) cls.push("num");
      if (i === sigCol) {
        const pv = typeof v === "number" ? v : (String(v).startsWith("<") ? 0 : parseFloat(v));
        if (!isNaN(pv) && pv < 0.05) cls.push("sig");
      }
      h += `<td class="${cls.join(" ")}">${typeof v === "number" ? fmtNum(v) : esc(v)}</td>`;
    });
    h += "</tr>";
  }
  h += "</tbody></table>";
  return h;
}
function tableBlock(t, idx) {
  return `<div class="tbl-wrap">
    <div class="tbl-cap"><span class="cap-text">${esc(t.title || "表格")}</span>
      <button class="btn btn-sm" data-csv="${idx}">CSV</button></div>
    <div class="table-scroll sunken">${tableHTML(t)}</div>
    ${t.note ? `<div class="tbl-note">${esc(t.note)}</div>` : ""}
  </div>`;
}
function downloadText(name, text, mime = "text/plain") {
  const blob = new Blob([text], { type: mime + ";charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function tableToCSV(t) {
  const q = (v) => { const s = v === null || v === undefined ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return "﻿" + [t.columns.map(q).join(","), ...t.rows.map((r) => r.map(q).join(","))].join("\n");
}

// ---------------- Plotly 主題 ----------------
function retroLayout(layout = {}) {
  const base = {
    font: { family: "Tahoma, Verdana, 'Microsoft JhengHei', sans-serif", size: 12, color: "#000" },
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#fbf8ff",
    colorway: PALETTE,
    margin: { l: 60, r: 20, t: 46, b: 50 },
    title: { font: { family: "Impact, 'Arial Black', 'Microsoft JhengHei', sans-serif", size: 17, color: "#4b0082" }, x: 0.02 },
    legend: { bgcolor: "#ffffffcc", bordercolor: "#000", borderwidth: 1 },
    hoverlabel: { bgcolor: "#000", font: { color: "#ffd400", family: "Tahoma" } },
  };
  const out = Object.assign({}, base, layout);
  if (layout.title && typeof layout.title === "string") out.title = Object.assign({}, base.title, { text: layout.title });
  else if (layout.title) out.title = Object.assign({}, base.title, layout.title);
  for (const k of Object.keys(out)) {
    if (/^[xy]axis\d*$/.test(k)) {
      out[k] = Object.assign({ gridcolor: "#e3d6f5", zerolinecolor: "#b9a3d9", linecolor: "#000", showline: true, mirror: true }, out[k]);
    }
  }
  if (!out.xaxis) out.xaxis = { gridcolor: "#e3d6f5", linecolor: "#000", showline: true, mirror: true };
  if (!out.yaxis) out.yaxis = { gridcolor: "#e3d6f5", linecolor: "#000", showline: true, mirror: true };
  return out;
}
const PLOT_CONFIG = { responsive: true, displaylogo: false, toImageButtonOptions: { format: "png", scale: 2 } };
function drawPlot(el, fig) {
  if (!window.Plotly) { el.innerHTML = "<div class='memo'>圖表元件未載入</div>"; return; }
  Plotly.newPlot(el, fig.data || [], retroLayout(fig.layout || {}), PLOT_CONFIG);
}

// ---------------- KM 存活曲線：自訂樣式（圖上文字英文） ----------------
// 樣式（字型、字體大小、顏色、顯示項目、尺寸）存在 localStorage，套用到所有 KM 圖；
// 圖上文字（標題、軸標題、組別名稱）跟著各自的圖（fig.text），收進結果簿、匯出報告都會保留。
const KM_PALETTES = {
  nejm: ["NEJM", ["#BC3C29", "#0072B5", "#E18727", "#20854E", "#7876B1", "#6F99AD", "#FFDC91", "#EE4C97"]],
  lancet: ["The Lancet", ["#00468B", "#ED0000", "#42B540", "#0099B4", "#925E9F", "#FDAF91", "#AD002A", "#ADB6B6", "#1B1919"]],
  jama: ["JAMA", ["#374E55", "#DF8F44", "#00A1D5", "#B24745", "#79AF97", "#6A6599", "#80796B"]],
  npg: ["Nature（NPG）", ["#E64B35", "#4DBBD5", "#00A087", "#3C5488", "#F39B7F", "#8491B4", "#91D1C2", "#DC0000", "#7E6148", "#B09C85"]],
  aaas: ["Science（AAAS）", ["#3B4992", "#EE0000", "#008B45", "#631879", "#008280", "#BB0021", "#5F559B", "#A20056", "#808180", "#1B1919"]],
  jco: ["JCO", ["#0073C2", "#EFC000", "#868686", "#CD534C", "#7AA6DC", "#003C67", "#8F7700", "#3B3B3B", "#A73030", "#4A6990"]],
  bmj: ["BMJ", ["#2A6EBB", "#F0AB00", "#C50084", "#7D5CC6", "#E37222", "#69BE28", "#00B2A9", "#CD202C", "#747678"]],
  okabe_ito: ["Okabe-Ito（色盲友善）", ["#E69F00", "#56B4E9", "#009E73", "#0072B2", "#D55E00", "#CC79A7", "#F0E442", "#000000"]],
  grayscale: ["黑白灰階", ["#000000", "#7F7F7F", "#4D4D4D", "#B3B3B3", "#262626", "#999999"]],
  site: ["本站配色", PALETTE],
};
const KM_FONTS = [
  ["Arial, Helvetica, sans-serif", "Arial"],
  ["Helvetica, Arial, sans-serif", "Helvetica（沒有則用 Arial）"],
  ["'Times New Roman', Times, serif", "Times New Roman"],
  ["Calibri, Arial, sans-serif", "Calibri"],
  ["Verdana, sans-serif", "Verdana"],
  ["'Microsoft JhengHei', Arial, sans-serif", "微軟正黑體"],
];
const KM_THEMES = {
  journal: { label: "期刊白底（無格線）", plot: "#ffffff", grid: null, mirror: false, title: "#000000", titleX: 0.5 },
  grid: { label: "白底＋淺灰格線", plot: "#ffffff", grid: "#e6e6e6", mirror: true, title: "#000000", titleX: 0.5 },
  retro: { label: "本站復古風", plot: "#fbf8ff", grid: "#e3d6f5", mirror: true, title: "#4b0082", titleX: 0.02 },
};
const KM_LEGEND_POS = [["tr", "圖內右上"], ["br", "圖內右下"], ["tl", "圖內左上"], ["bl", "圖內左下"], ["top", "圖上方（橫排）"], ["right", "圖外右側"], ["none", "不顯示"]];
const KM_P_POS = [["bl", "圖內左下"], ["br", "圖內右下"], ["tl", "圖內左上"], ["tr", "圖內右上"]];
const KM_DEFAULT = {
  theme: "journal", font: KM_FONTS[0][0], palette: "nejm", colors: [],
  size: { title: 16, axis: 14, tick: 12, legend: 12, pval: 13, riskTitle: 13, riskLabel: 12, riskNum: 12 },
  lineWidth: 2.5, showCI: true, ciOpacity: 0.15, showCensor: true, censorSize: 10,
  showP: true, pPos: "bl", showRisk: true, showN: true, yPercent: true, legendPos: "tr",
  riskGap: 28, riskNumColor: "curve", riskNumCustom: "#000000", riskLabelColor: "curve", riskLabelCustom: "#000000",
  riskTitleColor: "#000000",
  width: 900, height: 620, scale: 3,
};
const KM_KEY = "dingding_km_style_v1";
function kmStyle() {
  if (!S.kmStyle) {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(KM_KEY) || "{}") || {}; } catch (e) { saved = {}; }
    S.kmStyle = Object.assign({}, KM_DEFAULT, saved, { size: Object.assign({}, KM_DEFAULT.size, saved.size || {}) });
    if (!KM_PALETTES[S.kmStyle.palette]) S.kmStyle.palette = KM_DEFAULT.palette;
    if (!KM_THEMES[S.kmStyle.theme]) S.kmStyle.theme = KM_DEFAULT.theme;
  }
  return S.kmStyle;
}
function kmSave() { try { localStorage.setItem(KM_KEY, JSON.stringify(S.kmStyle)); } catch (e) { /* ignore */ } }
function kmColor(st, i) { const pal = KM_PALETTES[st.palette][1]; return st.colors[i] || pal[i % pal.length]; }
function hexA(hex, a) {
  const h = String(hex).replace("#", "");
  const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}
const ptext = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");  // Plotly 文字會解析 <b> 等標籤
const _measure = document.createElement("canvas").getContext("2d");
function textW(s, size, font, bold = false) { _measure.font = `${bold ? "bold " : ""}${size}px ${font}`; return _measure.measureText(String(s)).width; }
function kmText(fig) {
  const km = fig.km;
  fig.text = fig.text || {};
  return { title: fig.text.title ?? km.title, x: fig.text.x ?? km.x_title, y: fig.text.y ?? km.y_title,
    labels: km.groups.map((g, i) => (fig.text.labels && fig.text.labels[i] != null ? fig.text.labels[i] : g.label)) };
}

// 依樣式重建 KM 圖。H＝圖高（px）：Number at risk 表的高度依字體大小與組數換算成比例
function kmBuild(fig, st, H) {
  const km = fig.km, th = KM_THEMES[st.theme], sz = st.size, k = km.groups.length;
  const t = kmText(fig);
  const col = (i) => kmColor(st, i);
  const name = (i) => ptext(t.labels[i]) + (st.showN ? ` (n=${km.groups[i].n})` : "");
  const data = [];
  for (const tr of fig.data) {
    const m = tr.meta || {}, i = m.g, c = col(i);
    const o = Object.assign({}, tr);
    if (m.role === "ci_hi" || m.role === "ci_lo") {
      if (!st.showCI) continue;
      if (m.role === "ci_lo") o.fillcolor = hexA(c, st.ciOpacity);
    } else if (m.role === "curve") {
      o.name = name(i);
      o.line = Object.assign({}, tr.line, { color: c, width: st.lineWidth });
      o.hovertemplate = `${ptext(t.labels[i])}<br>Time %{x}<br>Survival %{y:.3f}<extra></extra>`;
    } else if (m.role === "censor") {
      if (!st.showCensor) continue;
      o.marker = Object.assign({}, tr.marker, { color: c, size: st.censorSize, line: { width: Math.max(1, st.lineWidth * 0.7), color: c } });
    } else if (m.role === "risk") {
      if (!st.showRisk) continue;
      o.textfont = { family: st.font, size: sz.riskNum, color: st.riskNumColor === "curve" ? c : st.riskNumCustom };
    }
    data.push(o);
  }

  // 版面（px → 比例）
  const legTop = st.legendPos === "top";
  const mt = (t.title ? sz.title * 1.6 + 22 : 18) + (legTop ? sz.legend * 2 + 8 : 0);
  const axisPx = sz.tick * 1.5 + 8 + (t.x ? sz.axis * 1.5 + 10 : 0);   // 主圖下方：刻度文字＋X 軸標題
  const mb = st.showRisk ? 12 : axisPx + 12;
  const areaH = Math.max(120, H - mt - mb);
  let mainBottom = 0, tableTop = 0;
  const annotations = [];
  if (st.showRisk) {
    const rowPx = Math.max(sz.riskNum, sz.riskLabel) * 1.9;
    const tablePx = k * rowPx, headPx = sz.riskTitle * 1.9;
    tableTop = Math.min(0.45, tablePx / areaH);
    mainBottom = Math.min(0.62, (tablePx + headPx + axisPx) / areaH);
    const labW = Math.max(...t.labels.map((s) => textW(s, sz.riskLabel, st.font)));
    t.labels.forEach((s, i) => annotations.push({ text: ptext(s), xref: "paper", yref: "y2", x: 0, y: k - 1 - i, xanchor: "right", yanchor: "middle",
      xshift: -st.riskGap, showarrow: false, font: { family: st.font, size: sz.riskLabel, color: st.riskLabelColor === "curve" ? col(i) : st.riskLabelCustom } }));
    annotations.push({ text: "<b>Number at risk</b>", xref: "paper", yref: "paper", x: 0, y: tableTop + (headPx * 0.25) / areaH, xanchor: "left", yanchor: "bottom",
      xshift: -(labW + st.riskGap), showarrow: false, font: { family: st.font, size: sz.riskTitle, color: st.riskTitleColor } });
    fig._labW = labW;
  }
  if (st.showP && km.p_text) {
    const pp = st.pPos, top = pp[0] === "t", right = pp[1] === "r";
    annotations.push({ text: ptext(km.p_text), xref: "paper", yref: "paper", showarrow: false, font: { family: st.font, size: sz.pval, color: "#000" },
      x: right ? 0.98 : 0.02, xanchor: right ? "right" : "left", y: top ? 0.98 : mainBottom + 0.03, yanchor: top ? "top" : "bottom" });
  }
  // 左邊界：Y 軸刻度＋標題，以及 Number at risk 的組別名稱（含間距），取較大者
  const yAxisW = textW(st.yPercent ? "100%" : "1.0", sz.tick, st.font) + 14 + (t.y ? sz.axis * 1.5 + 8 : 0);
  const riskW = st.showRisk ? Math.max(fig._labW + st.riskGap, textW("Number at risk", sz.riskTitle, st.font, true) - 10) + 10 : 0;
  const legW = Math.max(...km.groups.map((g, i) => textW(name(i), sz.legend, st.font))) + 50;
  const ml = Math.ceil(Math.max(yAxisW, riskW) + 10);
  const mr = st.legendPos === "right" ? Math.ceil(legW + 10) : 24;

  const axis = { showline: true, linecolor: "#000", linewidth: 1.2, mirror: th.mirror, ticks: "outside", ticklen: 5, tickcolor: "#000",
    showgrid: !!th.grid, gridcolor: th.grid || "#ffffff", zeroline: false, tickfont: { family: st.font, size: sz.tick, color: "#000" } };
  const none = { showgrid: false, zeroline: false, showline: false, mirror: false, ticks: "", showticklabels: false, fixedrange: true };
  const lp = st.legendPos, yb = mainBottom + 0.02;
  const legend = { tr: { x: 0.99, xanchor: "right", y: 0.99, yanchor: "top" }, br: { x: 0.99, xanchor: "right", y: yb, yanchor: "bottom" },
    tl: { x: 0.01, xanchor: "left", y: 0.99, yanchor: "top" }, bl: { x: 0.01, xanchor: "left", y: yb, yanchor: "bottom" },
    top: { orientation: "h", x: 0, xanchor: "left", y: 1, yanchor: "bottom" }, right: { x: 1.01, xanchor: "left", y: 1, yanchor: "top" } }[lp] || {};
  const layout = {
    font: { family: st.font, size: sz.tick, color: "#000" },
    paper_bgcolor: "#ffffff", plot_bgcolor: "#ffffff",   // 白底；主圖底色另外用矩形畫，Number at risk 區維持白色
    height: H,
    margin: { l: ml, r: mr, t: mt, b: mb, pad: 0 },
    title: t.title ? { text: ptext(t.title), x: th.titleX, xanchor: th.titleX === 0.5 ? "center" : "left", y: 1, yref: "container", yanchor: "top", pad: { t: 12 },
      font: { family: st.font, size: sz.title, color: th.title } } : { text: "" },
    xaxis: Object.assign({}, axis, { title: { text: ptext(t.x), font: { family: st.font, size: sz.axis }, standoff: 6 }, tickvals: km.ticks, range: km.x_range, anchor: "y" }),
    yaxis: Object.assign({}, axis, { title: { text: ptext(t.y), font: { family: st.font, size: sz.axis }, standoff: 8 }, range: [0, 1.04],
      domain: [mainBottom, 1], tickformat: st.yPercent ? ".0%" : ".1f" }),
    xaxis2: Object.assign({}, none, { matches: "x", anchor: "y2" }),
    yaxis2: Object.assign({}, none, { domain: [0, Math.max(0.01, tableTop)], range: [-0.6, k - 0.4] }),
    shapes: th.plot !== "#ffffff" ? [{ type: "rect", xref: "x domain", yref: "y domain", x0: 0, x1: 1, y0: 0, y1: 1, fillcolor: th.plot, line: { width: 0 }, layer: "below" }] : [],
    annotations,
    showlegend: lp !== "none",
    legend: Object.assign({ font: { family: st.font, size: sz.legend, color: "#000" }, bgcolor: "rgba(255,255,255,0.85)",
      bordercolor: "#000", borderwidth: st.theme === "retro" ? 1 : 0 }, legend),
    hovermode: "closest",
  };
  if (!st.showRisk) { delete layout.xaxis2; delete layout.yaxis2; }
  return { data, layout };
}
function kmDraw(el, fig) {
  const st = kmStyle();
  el.style.height = st.height + "px";
  el._kmFig = fig;
  el.dataset.kmplot = "1";
  const b = kmBuild(fig, st, st.height);
  b.layout.datarevision = ++figRev;
  Plotly.react(el, b.data, b.layout, PLOT_CONFIG);
}
// 樣式面板：每次打開時依目前設定重新產生，所以多張 KM 圖的面板不會不同步
function kmPanelHTML(fig) {
  const st = kmStyle(), t = kmText(fig), sz = st.size;
  const opt = uiOpt, slider = uiSlider;
  const chk = (key, label) => `<label class="bool-label"><input type="checkbox" data-ks="${key}" ${st[key] ? "checked" : ""}> ${label}</label>`;
  const colorMode = (key, custom, label) => `<label class="field"><span class="f-label">${label}</span><span class="km-inline">
      <select data-ks="${key}">${opt([["curve", "同曲線顏色"], ["custom", "自訂顏色"]], st[key])}</select>
      <input type="color" data-ks="${custom}" value="${st[custom]}" ${st[key] === "custom" ? "" : "disabled"}></span></label>`;
  const groups = fig.km.groups.map((g, i) => `<div class="km-group">
      <input type="color" data-ks="color:${i}" value="${kmColor(st, i)}" title="曲線顏色">
      <input type="text" data-kt="label:${i}" value="${esc(t.labels[i])}" placeholder="${esc(g.label)}" title="圖上顯示的組別名稱"></div>`).join("");
  return `
    <fieldset><legend>圖上文字（英文）</legend><div class="km-grid">
      <label class="field"><span class="f-label">圖標題（留空＝不顯示）</span><input type="text" data-kt="title" value="${esc(t.title)}"></label>
      <label class="field"><span class="f-label">X 軸標題</span><input type="text" data-kt="x" value="${esc(t.x)}"></label>
      <label class="field"><span class="f-label">Y 軸標題</span><input type="text" data-kt="y" value="${esc(t.y)}"></label>
      <label class="field"><span class="f-label">字型</span><select data-ks="font">${opt(KM_FONTS, st.font)}</select></label>
    </div></fieldset>
    <fieldset><legend>字體大小（px）</legend><div class="km-grid">
      ${slider("size.title", "圖標題", sz.title, 8, 32, 1)}${slider("size.axis", "座標軸標題", sz.axis, 8, 28, 1)}
      ${slider("size.tick", "刻度文字", sz.tick, 7, 24, 1)}${slider("size.legend", "圖例", sz.legend, 7, 24, 1)}
      ${slider("size.pval", "p 值", sz.pval, 7, 28, 1)}
    </div></fieldset>
    <fieldset><legend>顏色與線條</legend><div class="km-grid">
      <label class="field"><span class="f-label">風格</span><select data-ks="theme">${opt(Object.entries(KM_THEMES).map(([k, v]) => [k, v.label]), st.theme)}</select></label>
      <label class="field"><span class="f-label">配色</span><select data-ks="palette">${opt(Object.entries(KM_PALETTES).map(([k, v]) => [k, v[0]]), st.palette)}</select></label>
      ${slider("lineWidth", "線條粗細", st.lineWidth, 0.5, 6, 0.5)}
      ${slider("censorSize", "設限標記大小", st.censorSize, 4, 20, 1)}
      ${slider("ciOpacity", "信賴帶透明度", st.ciOpacity, 0.05, 0.5, 0.05)}
    </div>
    <div class="f-label km-sub">各組顏色與名稱 <button type="button" class="btn btn-sm" data-km-resetcolors>顏色還原成配色</button></div>
    <div class="km-groups">${groups}</div></fieldset>
    <fieldset><legend>Number at risk 表</legend><div class="km-grid">
      ${slider("riskGap", "組別名稱與數字的距離", st.riskGap, 4, 120, 2, " px")}
      ${slider("size.riskNum", "數字大小", sz.riskNum, 7, 24, 1)}
      ${slider("size.riskLabel", "組別名稱大小", sz.riskLabel, 7, 24, 1)}
      ${slider("size.riskTitle", "「Number at risk」標題大小", sz.riskTitle, 7, 24, 1)}
      ${colorMode("riskNumColor", "riskNumCustom", "數字顏色")}
      ${colorMode("riskLabelColor", "riskLabelCustom", "組別名稱顏色")}
      <label class="field"><span class="f-label">標題顏色</span><input type="color" data-ks="riskTitleColor" value="${st.riskTitleColor}"></label>
    </div></fieldset>
    <fieldset><legend>顯示項目</legend><div class="km-checks">
      ${chk("showRisk", "Number at risk 表")}${chk("showCI", "95% 信賴帶")}${chk("showCensor", "設限標記 (censored)")}
      ${chk("showP", "p 值")}${chk("showN", "圖例顯示 n")}${chk("yPercent", "Y 軸用百分比")}
    </div><div class="km-grid">
      <label class="field"><span class="f-label">圖例位置</span><select data-ks="legendPos">${opt(KM_LEGEND_POS, st.legendPos)}</select></label>
      <label class="field"><span class="f-label">p 值位置</span><select data-ks="pPos">${opt(KM_P_POS, st.pPos)}</select></label>
    </div></fieldset>
    <fieldset><legend>尺寸與下載</legend><div class="km-grid">
      ${slider("width", "寬（下載用）", st.width, 400, 2400, 10, " px")}
      ${slider("height", "高（顯示與下載）", st.height, 300, 1600, 10, " px")}
      <label class="field"><span class="f-label">PNG 解析度倍率</span><select data-ks="scale">${opt([["1", "×1"], ["2", "×2"], ["3", "×3（約 300 dpi）"], ["4", "×4"]], String(st.scale))}</select></label>
    </div></fieldset>
    <div class="btn-row"><button type="button" class="btn btn-sm" data-km-reset>↺ 全部還原成預設</button></div>`;
}
function kmRedrawAll() { $$("[data-kmplot]").forEach((d) => d._kmFig && kmDraw(d, d._kmFig)); }
// ---------------- 圖表調整（放在每個結果的圖正下方） ----------------
// 一個結果一個面板：分析產生的圖（Plotly）可調文字 / 字體 / 顏色 / 尺寸，KM 用上面的專屬設定，
// 也可以換成 seaborn 圖形（原本圖表工作室的 29 種），所有選項都在同一個面板。
// 樣式跟著該次分析（res.figStyle），並記成之後新圖的預設；圖上文字跟著各自的圖（fig.text）。
const SITE_FONT = "Tahoma, Verdana, 'Microsoft JhengHei', sans-serif";
const FIG_FONTS = [[SITE_FONT, "本站字型"], ...KM_FONTS];
const FIG_THEMES = [["site", "本站復古風"], ["journal", "期刊白底（無格線）"], ["grid", "白底＋淺灰格線"]];
const FIG_DEFAULT = { theme: "site", lang: "zh", font: SITE_FONT, palette: "site", colors: {}, size: { title: 17, axis: 14, tick: 12, legend: 12 },
  lineScale: 1, markerScale: 1, legendPos: "auto", width: 900, scale: 3 };
const FIG_KEY = "dingding_fig_style_v1";
const clone = (o) => JSON.parse(JSON.stringify(o));
function figStyle(res) {
  if (!res.figStyle) {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(FIG_KEY) || "{}") || {}; } catch (e) { saved = {}; }
    const st = Object.assign(clone(FIG_DEFAULT), saved, { size: Object.assign({}, FIG_DEFAULT.size, saved.size || {}), colors: Object.assign({}, saved.colors || {}) });
    if (!KM_PALETTES[st.palette]) st.palette = FIG_DEFAULT.palette;
    if (!FIG_THEMES.some((t) => t[0] === st.theme)) st.theme = FIG_DEFAULT.theme;
    res.figStyle = st;
  }
  return res.figStyle;
}
function figSave(st) { try { localStorage.setItem(FIG_KEY, JSON.stringify(st)); } catch (e) { /* ignore */ } }

// 圖上固定用語 → 英文（欄位名稱與組別名稱維持原樣，可在面板自己改）
const FIG_EN = [
  [/^直方圖＋常態曲線：/, "Histogram with normal curve: "], [/^殘差 Q-Q 圖$/, "Residual Q-Q plot"], [/^Q-Q 圖：/, "Q-Q plot: "],
  [/^(.+) 分布（紅線＝μ₀）$/, "Distribution of $1 (red line = μ₀)"], [/^成對資料：/, "Paired data: "], [/（顯示前 (\d+) 位）$/, " (first $1 subjects)"],
  [/^差值分布\s*[(（](.+)[)）]$/, "Distribution of differences ($1)"], [/^交互作用圖：(.+)（平均 ± SE）$/, "Interaction plot: $1 (mean ± SE)"],
  [/^調整後平均數 ± 95% CI：/, "Adjusted means ± 95% CI: "], [/^各時間點變化$/, "Change over time"], [/^各時間點分布$/, "Distribution at each time point"],
  [/^(.+) 在各 (.+) 的分布 \(%\)$/, "$1 by $2 (%)"], [/^各欄位陽性比例 \(%\)$/, "Positive proportion (%)"], [/ 相關矩陣$/, " correlation matrix"], [/^散佈圖矩陣$/, "Scatter plot matrix"],
  [/^殘差 vs 預測值$/, "Residuals vs fitted values"], [/^調整後勝算比 OR（森林圖）$/, "Adjusted odds ratios (forest plot)"], [/^勝算比 OR（森林圖）$/, "Odds ratios (forest plot)"],
  [/^發生率比 IRR（森林圖）$/, "Incidence rate ratios (forest plot)"], [/^(調整後)?風險比 HR（森林圖）$/, "Hazard ratios (forest plot)"], [/（森林圖）$/, " (forest plot)"],
  [/^模型 ROC 曲線$/, "Model ROC curve"], [/^ROC 曲線（★ = Youden 最佳切點）$/, "ROC curves (★ = optimal Youden cutoff)"], [/^Bland-Altman 圖$/, "Bland-Altman plot"], [/^檢定力曲線$/, "Power curve"],
  [/^各候選切點的標準化 log-rank 統計量（maxstat 圖）$/, "Standardized log-rank statistic by cutoff"], [/^各候選切點的 Youden 指數$/, "Youden index by cutoff"],
  [/^(.+) 的分布與切點$/, "Distribution of $1 and cutoff"], [/^(.+) 次數分布$/, "Frequency of $1"], [/^(.+) 依 (.+)$/, "$1 by $2"], [/^(.+) 分布$/, "Distribution of $1"],
  [/^1 − 特異度( \(False positive rate\))?$/, "1 − Specificity"], [/^敏感度( \(True positive rate\))?$/, "Sensitivity"], [/（對數尺度）$/, " (log scale)"],
  [/^切點（(.+)）$/, "Cutoff ($1)"], [/^差值$/, "Difference"], [/^平均值 \(/, "Mean ("], [/^差值 \(/, "Difference ("], [/^樣本數（每組）$/, "Sample size per group"], [/^樣本數（(.+)）$/, "Sample size"],
  [/^理論分位數 \(常態\)$/, "Theoretical quantiles (normal)"], [/^樣本分位數$/, "Sample quantiles"], [/^預測值$/, "Fitted values"], [/^殘差 參考線$/, "Residuals reference line"], [/^殘差$/, "Residuals"],
  [/^\|Z\|（越大＝兩組差異越大）$/, "|Z|"], [/^人數$/, "Count"], [/^次數$/, "Frequency"], [/^密度$/, "Density"], [/^數值$/, "Value"], [/^檢定力$/, "Power"],
  [/^(.+) 參考線$/, "$1 reference line"], [/ 最佳切點$/, " optimal cutoff"], [/^最佳切點$/, "Optimal cutoff"], [/^估計值$/, "Estimate"], [/^個別受試者$/, "Individual subjects"], [/^受試者$/, "Subjects"],
  [/^合併模型 \(logistic\)/, "Combined model (logistic)"], [/^完全一致線$/, "Line of identity"], [/^常態曲線$/, "Normal curve"], [/^平均 ± 95% CI$/, "Mean ± 95% CI"], [/^平均$/, "Mean"],
  [/^調整後平均$/, "Adjusted mean"], [/^模型 AUC/, "Model AUC"], [/^觀測值$/, "Observed"], [/^中位數$/, "Median"], [/^排列檢定 95% 臨界值$/, "Permutation 95% critical value"], [/^最佳 /, "Optimal "], [/^隨機 \(AUC/, "Chance (AUC"],
];
function figTr(s) { let out = String(s); for (const [re, to] of FIG_EN) out = out.replace(re, to); return out; }

// 顏色：後端用本站 10 色，這裡認出是第幾色再換成選的配色（保留透明度）
const PAL_RGB = PALETTE.map((h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)));
function palIndex(c) {
  let m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(c), rgb, a = null;
  if (m) rgb = m.slice(1).map((x) => parseInt(x, 16));
  else if ((m = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(c))) { rgb = [+m[1], +m[2], +m[3]]; if (m[4] !== undefined) a = +m[4]; }
  else return null;
  const i = PAL_RGB.findIndex((p) => p.every((v, k) => Math.abs(v - rgb[k]) <= 3));
  return i < 0 ? null : [i, a];
}
function figColor(st, i) { const pal = KM_PALETTES[st.palette][1]; return st.colors[i] || pal[i % pal.length]; }
function mapColors(v, key, st) {
  if (typeof v === "string") {
    const h = /color/i.test(key) ? palIndex(v) : null;
    return h ? (h[1] === null ? figColor(st, h[0]) : hexA(figColor(st, h[0]), h[1])) : v;
  }
  if (!v || typeof v !== "object" || /colorscale|colorway/i.test(key)) return v;
  if (Array.isArray(v)) {
    const f = v[0];
    return (typeof f === "string" ? /color/i.test(key) : f && typeof f === "object" && !Array.isArray(f)) ? v.map((x) => mapColors(x, key, st)) : v;
  }
  const o = {};
  for (const k of Object.keys(v)) o[k] = mapColors(v[k], k, st);
  return o;
}
const titleText = (t) => (typeof t === "string" ? t : (t && t.text) || "");
const axisText = (fig, k) => titleText(((fig.layout || {})[k] || {}).title);
const isSplom = (fig) => (fig.data || []).some((t) => t.type === "splom");
function figText(fig, st) {
  const u = fig.text || {}, f = (s) => (st.lang === "en" ? figTr(s) : s);
  return { title: u.title ?? f(titleText((fig.layout || {}).title)), x: u.x ?? f(axisText(fig, "xaxis")), y: u.y ?? f(axisText(fig, "yaxis")) };
}
function figRename(fig, st) {
  const ren = (fig.text && fig.text.ren) || {};
  return (s) => (typeof s !== "string" ? s : ren[s] !== undefined && ren[s] !== "" ? ren[s] : st.lang === "en" ? figTr(s) : s);
}
// 圖上看得到的名稱（圖例、組別、類別）與它用的顏色
function figNames(fig) {
  const out = [], seen = new Set(), lay = fig.layout || {};
  const add = (key, color) => {
    if (typeof key !== "string" || !key.trim() || seen.has(key)) return;
    seen.add(key); out.push({ key, color });
  };
  const idx = (c) => { const h = typeof c === "string" ? palIndex(c) : null; return h ? h[0] : null; };
  const named = (fig.data || []).filter((t) => t.name && t.showlegend !== false);
  for (const t of fig.data || []) {
    const mk = t.marker || {}, ln = t.line || {};
    const c = idx(mk.color) ?? idx(ln.color) ?? idx(t.fillcolor);
    const cats = t.type !== "histogram" && Array.isArray(t.x) && typeof t.x[0] === "string" ? t.x : [];
    if (Array.isArray(mk.color)) cats.forEach((x, i) => add(x, idx(mk.color[i])));
    if (t.name && t.showlegend !== false && (t.type === "box" || (lay.showlegend !== false && named.length > 1))) add(t.name, c);
    else if (c !== null && !out.some((o) => o.color === c)) out.push({ key: null, color: c, label: t.name || "" });
    if (cats.length <= 30) cats.forEach((x) => add(x, null));
  }
  for (const k of ["xaxis", "yaxis"]) ((lay[k] || {}).ticktext || []).forEach((x) => add(x, null));
  return out.slice(0, 30);
}
let figRev = 0;
function figBuild(fig, st, H) {
  const t = figText(fig, st), rn = figRename(fig, st), sz = st.size, site = st.theme === "site", splom = isSplom(fig);
  const data = (fig.data || []).map((tr) => {
    const o = mapColors(tr, "", st);
    if (o.name) o.name = rn(o.name);
    for (const k of ["x", "y"]) if (Array.isArray(o[k]) && typeof o[k][0] === "string") o[k] = o[k].map(rn);
    if (st.lineScale !== 1 && (o.line || /lines/.test(o.mode || ""))) {
      const w = o.line && o.line.width !== undefined ? o.line.width : 2;
      o.line = Object.assign({}, o.line, { width: w * st.lineScale });
    }
    if (st.markerScale !== 1 && o.type !== "bar" && o.type !== "histogram" && (o.marker || /markers/.test(o.mode || ""))) {
      const s = o.marker && o.marker.size !== undefined ? o.marker.size : 6;
      o.marker = Object.assign({}, o.marker, { size: Array.isArray(s) ? s.map((v) => v * st.markerScale) : s * st.markerScale });
    }
    return o;
  });
  const src = mapColors(Object.assign({}, fig.layout), "", st);
  const lay = retroLayout(src);
  lay.font = { family: st.font, size: sz.tick, color: "#000" };
  lay.title = t.title ? Object.assign({ text: t.title, font: { family: site && st.font === SITE_FONT ? "Impact, 'Arial Black', 'Microsoft JhengHei', sans-serif" : st.font, size: sz.title, color: site ? "#4b0082" : "#000" } },
    site ? { x: 0.02 } : { x: 0.5, xanchor: "center" }) : { text: "" };
  lay.margin = Object.assign({ l: 60, r: 20, b: 50 }, src.margin);
  lay.margin.t = Math.max((src.margin && src.margin.t) || 0, t.title ? Math.round(sz.title * 1.6 + 19) : 20) + (st.legendPos === "top" ? sz.legend * 2 : 0);
  for (const k of Object.keys(lay)) {
    if (!/^[xy]axis\d*$/.test(k)) continue;
    const a = lay[k] = Object.assign({}, lay[k]);
    if (!splom) a.title = { text: k === "xaxis" ? t.x : k === "yaxis" ? t.y : titleText(a.title), font: { family: st.font, size: sz.axis } };
    a.tickfont = { family: st.font, size: sz.tick };
    a.automargin = true;
    if (a.ticktext) a.ticktext = a.ticktext.map(rn);
    if (!site) Object.assign(a, { showgrid: st.theme === "grid", gridcolor: "#e6e6e6", mirror: st.theme === "grid", linecolor: "#000", linewidth: 1.2, zeroline: false, ticks: "outside", tickcolor: "#000" });
  }
  lay.plot_bgcolor = site ? "#fbf8ff" : "#ffffff";
  const pos = { tr: { x: 0.99, xanchor: "right", y: 0.99, yanchor: "top" }, br: { x: 0.99, xanchor: "right", y: 0.02, yanchor: "bottom" }, tl: { x: 0.01, xanchor: "left", y: 0.99, yanchor: "top" },
    bl: { x: 0.01, xanchor: "left", y: 0.02, yanchor: "bottom" }, top: { orientation: "h", x: 0, xanchor: "left", y: 1, yanchor: "bottom" }, right: { x: 1.02, xanchor: "left", y: 1, yanchor: "top" } }[st.legendPos];
  lay.legend = Object.assign({ bgcolor: "#ffffffcc", bordercolor: "#000" }, pos || src.legend, { borderwidth: site ? 1 : 0, font: { family: st.font, size: sz.legend, color: "#000" } });
  if (st.legendPos === "none") lay.showlegend = false;
  if (lay.annotations) lay.annotations = lay.annotations.map((a) => Object.assign({}, a, { text: rn(a.text), font: Object.assign({}, a.font, { family: st.font }) }));
  if (H) lay.height = H;
  lay.datarevision = ++figRev;   // 強制 Plotly.react 重算座標範圍；少了它，只改樣式時刻度會跑掉
  return { data, layout: lay };
}
function drawFig(el, fig, res) {
  el._fig = fig;
  if (fig.view === "sns") {
    if (window.Plotly && el.classList.contains("js-plotly-plot")) { Plotly.purge(el); el.classList.remove("js-plotly-plot"); }
    el.classList.add("is-sns", "full");
    el.style.height = "";
    el.innerHTML = `<img src="${fig.sns.image}" alt="${esc(fig.sns.title || "seaborn 圖形")}">`;
    return;
  }
  if (!window.Plotly) { el.innerHTML = "<div class='memo'>圖表元件未載入</div>"; return; }
  if (el.classList.contains("is-sns")) { el.classList.remove("is-sns"); el.innerHTML = ""; }
  el.classList.toggle("full", !!fig.full || fig.kind === "km");
  if (fig.kind === "km") { kmDraw(el, fig); return; }
  const h = fig.h || fig.height;
  el.style.height = h ? h + "px" : "";
  const b = figBuild(fig, figStyle(res), fig.h || null);
  Plotly.react(el, b.data, b.layout, PLOT_CONFIG);
}
const figEls = (fig) => $$("[data-plot]").filter((d) => d._fig === fig);
function redrawFig(fig, res) { figEls(fig).forEach((d) => drawFig(d, fig, res)); }
async function figImage(fig, res, fmt, scale) {   // 離屏重畫，回傳 data URL（下載與匯出報告共用）
  const km = fig.kind === "km", st = km ? kmStyle() : figStyle(res);
  const W = st.width, H = km ? st.height : (fig.h || fig.height || 480);
  const tmp = document.createElement("div");
  tmp.style.cssText = `position:fixed;left:-99999px;top:0;width:${W}px;height:${H}px`;
  document.body.appendChild(tmp);
  try {
    const b = km ? kmBuild(fig, st, H) : figBuild(fig, st, H);
    b.layout.width = W;
    await Plotly.newPlot(tmp, b.data, b.layout, { staticPlot: true });
    return await Plotly.toImage(tmp, { format: fmt, width: W, height: H, scale });
  } finally { Plotly.purge(tmp); tmp.remove(); }
}
const fileName = (s) => String(s || "figure").replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 80) || "figure";
function saveURL(url, name) {
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
}
async function figDownload(fig, res, fmt) {
  const km = fig.kind === "km", st = km ? kmStyle() : figStyle(res);
  const url = await figImage(fig, res, fmt, fmt === "png" ? +st.scale : 1);
  saveURL(url, `${km ? "km_curve" : fileName(figText(fig, st).title)}.${fmt}`);
}

// ---- seaborn 圖形
const FAM_CAT = ["boxplot", "violinplot", "barplot", "stripplot", "swarmplot", "pointplot", "boxenplot"];
const FAM_DIST = ["histplot", "kdeplot", "ecdfplot"];
const FAM_XY = ["scatterplot", "regplot", "jointplot"];
const chartSpec = (id) => S.charts.find((c) => c.id === id);
const chartShort = (id) => { const c = chartSpec(id); return c ? c.name.replace(/\s*[a-z]+plot.*$/i, "") || c.name : id; };
const isColParam = (p) => p.type === "column" || p.type === "columns";
const sameData = (res) => !!(S.ds && res.dataset_id === S.ds.id);
// 這張分析圖可以換成哪些 seaborn 圖，以及要帶入的變數
function figAlts(res, fig) {
  if (fig.kind === "km" || !S.charts.length) return null;
  if (!fig.data) { const f = [FAM_CAT, FAM_DIST, FAM_XY].find((l) => l.includes(fig.sns.chart)); return f && sameData(res) ? { list: f, params: {} } : null; }
  if (!sameData(res)) return null;
  const p = res.params || {}, t0 = fig.data[0] || {}, title = titleText((fig.layout || {}).title), xt = axisText(fig, "xaxis"), yt = axisText(fig, "yaxis");
  const by = /^(.+) 依 (.+)$/.exec(title);
  let out = null, m;
  if (res.method === "anova_twoway") out = { list: ["pointplot", "barplot", "boxplot", "violinplot"], params: { x: p.factor_a, y: p.var, hue: p.factor_b } };
  else if (t0.type === "box" && title.startsWith(`${yt} 依 `)) out = { list: FAM_CAT, params: { x: title.slice(yt.length + 3), y: yt } };
  else if (t0.type === "histogram") out = { list: FAM_DIST, params: Object.assign({ x: xt }, p.group ? { hue: p.group } : {}) };
  else if (t0.name === "觀測值") out = { list: FAM_XY, params: { x: xt, y: yt } };
  else if (t0.type === "bar" && by) out = { list: ["countplot"], params: { x: by[1], hue: by[2] } };
  else if (t0.type === "bar" && (m = /^(.+) 次數分布$/.exec(title))) out = { list: ["countplot"], params: { x: m[1] } };
  else if (t0.type === "bar" && (m = /^(.+) 在各 (.+) 的分布 \(%\)$/.exec(title))) out = { list: ["countplot"], params: { x: m[2], hue: m[1] } };
  else if (t0.type === "heatmap" && !(p.covariates || []).length) out = { list: ["heatmap"], params: { mode: "corr", vars: p.vars, method: p.method } };
  else if (t0.type === "splom") out = { list: ["pairplot"], params: { vars: p.vars } };
  if (!out) return null;
  const names = new Set([S.ds.raw, S.ds.clean].filter(Boolean).flatMap((v) => v.columns.map((c) => c.name)));
  const spec = chartSpec(out.list[0]);
  return spec && spec.params.filter(isColParam).every((q) => [].concat(out.params[q.name] || []).every((n) => names.has(n))) ? out : null;
}
// 換圖形 / 畫新圖時沿用先前設定。圖寬高、點大小的預設值因圖而異（例如 pairplot 是「每個小圖」的大小），預設不同時不沿用
function snsCarry(spec, from, newFig) {
  const old = from && chartSpec(from.chart), out = {};
  if (!old) return out;
  for (const p of spec.params) {
    const q = old.params.find((x) => x.name === p.name), v = from.params[p.name];
    if (!q || q.type !== p.type || v === undefined) continue;
    if (newFig && (!p.group || ["title", "xlabel", "ylabel", "logx", "logy"].includes(p.name))) continue;
    if (["width", "height", "point_size", "point_alpha"].includes(p.name) && q.default !== p.default) continue;
    if (p.type === "select" && !p.options.some((o) => String(o[0]) === String(v))) continue;
    out[p.name] = v;
  }
  return out;
}
const snsBody = (fig, res, extra) => Object.assign({ chart: fig.sns.chart, params: fig.sns.params, version: res.version, dataset_id: res.dataset_id || null }, extra);
async function snsRender(fig, res) {   // 畫好才換上去；回傳 false 表示已有更新的請求
  const seq = fig.seq = (fig.seq || 0) + 1;
  figEls(fig).forEach((d) => d.classList.add("busy"));
  try {
    const out = await API.post("/api/chart", snsBody(fig, res));
    if (seq !== fig.seq) return false;
    Object.assign(fig.sns, { image: out.image, code: out.code, warnings: out.warnings || [], inches: out.inches, title: out.title });
    fig.view = "sns";
    S.snsLast = { chart: fig.sns.chart, params: fig.sns.params };
    if (!fig.data) { res.title = out.title; res.params_text = snsParamsText(fig.sns.params); }
    redrawFig(fig, res);
    syncTools(res);
    return true;
  } finally { if (seq === fig.seq) figEls(fig).forEach((d) => d.classList.remove("busy")); }
}
function snsParamsText(params) {
  return Object.entries(params).filter(([k, v]) => v !== "" && v !== null && v !== undefined && v !== false && !(Array.isArray(v) && !v.length)
    && !["width", "height", "font_scale", "despine", "context", "theme", "legend"].includes(k)).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : v}`).join("；");
}
function syncTools(res) {   // 同一個結果在「統計分析」與「結果簿」各有一份，圖改了兩邊的標題、程式碼、尺寸都要更新
  $$("[data-uid]").filter((w) => w.dataset.uid === res.uid).forEach((w) => {
    const h = $(".r-title", w), n = $(".w-name", w), q = $(".r-params", w), b = $("[data-figtools]", w);
    if (h) h.textContent = res.title;
    if (n) n.textContent = res.title;
    if (q) q.textContent = res.params_text || "";
    if (b && b._dl) b._dl();
  });
}

// ---- 輸出解析度（上限 600 dpi）
const MAX_DPI = 600;
const DPIS = [["72", "72 dpi（螢幕 / 簡報）"], ["150", "150 dpi（網頁 / 草稿）"], ["300", "300 dpi（期刊彩圖標準）"], ["600", "600 dpi（線稿 / 高品質印刷・最高）"], ["custom", "自訂…"]];
S.dpi = { sel: "300", custom: 400 };
const currentDpi = () => Math.max(50, Math.min(MAX_DPI, Math.round((S.dpi.sel === "custom" ? +S.dpi.custom : +S.dpi.sel) || 300)));
async function snsDownload(fig, res, fmt) {
  const dpi = currentDpi();
  await menacing(`輸出 ${fmt.toUpperCase()}（${dpi} dpi）…`, async () => {
    const r = await apiFetch("/api/chart/download", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(snsBody(fig, res, { format: fmt, dpi })) });
    if (!r.ok) { await handle(r); return; }
    const url = URL.createObjectURL(await r.blob());
    saveURL(url, `${fig.sns.chart}_${dpi}dpi.${fmt}`);
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  });
}

// ---- 面板
const uiOpt = (list, v) => list.map(([k, lab]) => `<option value="${esc(k)}" ${String(k) === String(v) ? "selected" : ""}>${esc(lab)}</option>`).join("");
const uiSlider = (key, label, v, min, max, step, unit = "") => `<label class="field slider-field"><span class="f-label slider-head"><span>${label}</span>
    <span class="slider-side"><output class="slider-val">${v}${unit}</output></span></span>
    <input type="range" data-ks="${key}" data-unit="${unit}" min="${min}" max="${max}" step="${step}" value="${v}"></label>`;
function figPanelHTML(fig, res, el) {
  const st = figStyle(res), t = figText(fig, st), sz = st.size, rn = figRename(fig, st), splom = isSplom(fig);
  const text = (k, label, v) => `<label class="field"><span class="f-label">${label}</span><input type="text" data-kt="${k}" value="${esc(v)}"></label>`;
  const h = fig.h || fig.height || Math.round(el ? el.getBoundingClientRect().height : 0) || 340;
  const rows = figNames(fig).map((n) => `<div class="km-group">
      ${n.color !== null ? `<input type="color" data-ks="color:${n.color}" value="${figColor(st, n.color)}" title="顏色">` : ""}
      ${n.key !== null ? `<input type="text" data-kt="ren:${esc(n.key)}" value="${esc(rn(n.key))}" title="圖上顯示的名稱（原名：${esc(n.key)}）">` : `<span>${esc(rn(n.label) || "圖形顏色")}</span>`}</div>`).join("");
  return `
    <fieldset><legend>圖上文字</legend><div class="km-grid">
      ${text("title", "圖標題（留空＝不顯示）", t.title)}${splom ? "" : text("x", "X 軸標題", t.x) + text("y", "Y 軸標題", t.y)}
      <label class="field"><span class="f-label">圖上用語</span><select data-ks="lang">${uiOpt([["zh", "中文"], ["en", "English"]], st.lang)}</select></label>
      <label class="field"><span class="f-label">字型</span><select data-ks="font">${uiOpt(FIG_FONTS, st.font)}</select></label>
    </div></fieldset>
    <fieldset><legend>字體大小</legend><div class="km-grid">
      ${uiSlider("size.title", "圖標題", sz.title, 8, 36, 1, " px")}${uiSlider("size.axis", "座標軸標題", sz.axis, 8, 30, 1, " px")}
      ${uiSlider("size.tick", "刻度文字", sz.tick, 7, 26, 1, " px")}${uiSlider("size.legend", "圖例", sz.legend, 7, 26, 1, " px")}
    </div></fieldset>
    <fieldset><legend>顏色與組別名稱</legend><div class="km-grid">
      <label class="field"><span class="f-label">風格</span><select data-ks="theme">${uiOpt(FIG_THEMES, st.theme)}</select></label>
      <label class="field"><span class="f-label">配色</span><select data-ks="palette">${uiOpt(Object.entries(KM_PALETTES).map(([k, v]) => [k, v[0]]), st.palette)}</select></label>
    </div>${rows ? `<div class="f-label km-sub">各組顏色與名稱 <button type="button" class="btn btn-sm" data-fig-resetcolors>顏色還原成配色</button></div><div class="km-groups">${rows}</div>` : ""}</fieldset>
    <fieldset><legend>線條、圖例與尺寸</legend><div class="km-grid">
      ${uiSlider("lineScale", "線條粗細", st.lineScale, 0.5, 3, 0.25, " 倍")}${uiSlider("markerScale", "資料點大小", st.markerScale, 0.5, 3, 0.25, " 倍")}
      <label class="field"><span class="f-label">圖例位置</span><select data-ks="legendPos">${uiOpt([["auto", "自動"], ...KM_LEGEND_POS], st.legendPos)}</select></label>
      ${uiSlider("h", "圖高", h, 260, 1200, 10, " px")}${uiSlider("width", "圖寬（下載用）", st.width, 400, 2000, 10, " px")}
    </div></fieldset>
    <div class="btn-row"><button type="button" class="btn btn-sm" data-fig-reset>↺ 還原成預設</button><span class="tiny">設定會記住，之後的新圖直接沿用；標題與名稱只影響這張圖。</span></div>`;
}
function figWire(root, res, startOpen) {
  const box = $("[data-figtools]", root);
  if (!box) return;
  const ui = { sel: Math.max(0, res.plots.findIndex((p) => p.kind === "km")), open: startOpen, tab: {}, code: false };
  const fig = () => res.plots[ui.sel];
  const kind = () => (fig().view === "sns" ? "sns" : fig().kind === "km" ? "km" : "fig");
  const elOf = (i) => $(`[data-plot="${i}"]`, root);
  const usable = () => { const c = chartSpec(fig().sns.chart); return !!c && (c.needs_data === false || sameData(res)); };
  const dlLabel = () => `<b class="tiny">下載${res.plots.length > 1 ? `圖 ${ui.sel + 1}` : ""}</b>`;

  function render() {
    const multi = res.plots.length > 1, k = kind(), alts = figAlts(res, fig()), cur = k === "sns" ? fig().sns.chart : "";
    const name = (p, i) => (p.view === "sns" ? p.sns.title : p.kind === "km" ? kmText(p).title : figText(p, figStyle(res)).title) || `圖 ${i + 1}`;
    const chips = alts || (cur && fig().data) ? `<div class="fig-chips"><b>換圖形：</b>
        ${fig().data ? `<button type="button" class="chip ${cur ? "" : "on"}" data-swap="">原圖（可互動）</button>` : ""}
        ${(alts ? alts.list : [cur]).map((id) => `<button type="button" class="chip ${id === cur ? "on" : ""}" data-swap="${id}">${esc(chartShort(id))}</button>`).join("")}</div>` : "";
    box.innerHTML = `
      <button type="button" class="fig-head" data-fig-toggle aria-expanded="${ui.open}"><span>🎨 調整圖表</span><span class="tiny">${ui.open ? "▲ 收起" : "▼ 展開"}</span></button>
      <div class="fig-body" ${ui.open ? "" : "hidden"}>
        ${multi ? `<div class="fig-chips"><b>要調整哪張圖：</b>${res.plots.map((p, i) => `<button type="button" class="chip ${i === ui.sel ? "on" : ""}" data-pick="${i}">${i + 1}. ${esc(name(p, i))}</button>`).join("")}</div>` : ""}
        ${chips}
        <div class="fig-panel km-panel"></div>
      </div>
      <div class="fig-dl"></div>`;
    if (ui.open) {
      const panel = $(".fig-panel", box);
      if (k === "km") panel.innerHTML = kmPanelHTML(fig());
      else if (k === "fig") panel.innerHTML = figPanelHTML(fig(), res, elOf(ui.sel));
      else snsPanel(panel);
      tabify(panel, k);
    }
    const grid = $(".r-plots", root);
    grid.classList.toggle("pickable", multi && ui.open);
    res.plots.forEach((p, i) => elOf(i).classList.toggle("sel", multi && ui.open && i === ui.sel));
    const prev = ui.open ? elOf(ui.sel) : grid.lastElementChild;
    if (prev !== box && prev.nextElementSibling !== box) prev.after(box);
    dl();
  }
  function pick(i) {   // 面板移到那張圖下面時，讓那張圖留在畫面上原來的位置
    const y = elOf(i).getBoundingClientRect().top;
    ui.sel = i;
    render();
    window.scrollBy({ top: elOf(i).getBoundingClientRect().top - y, behavior: "instant" });
  }
  function snsPanel(panel) {
    if (!usable()) { panel.innerHTML = `<div class="memo">這張圖用的是先前上傳的資料（${esc(res.dataset)}），已不在記憶體，所以不能再改。圖本身仍會保留在結果簿和匯出的報告裡。</div>`; return; }
    const spec = chartSpec(fig().sns.chart);
    panel.innerHTML = `${res.version === "clean" && res.cleanSeq !== S.cleanSeq ? `<div class="r-warn"><p>⚠ 這個結果完成後，資料又重新清理過；重畫會用新的清理後資料。</p></div>` : ""}<form class="sns-form" autocomplete="off" onsubmit="return false"></form>`;
    const form = $(".sns-form", panel);
    COL_VERSION = res.version;
    try { fillForm(form, spec, fig().sns.params, true); } finally { COL_VERSION = null; }
    applyShowIf(spec, form);
  }
  function tabify(panel, k) {   // 每個 fieldset 變成一個分頁，一次只看一類設定
    const secs = $$("fieldset", panel);
    if (secs.length < 2) return;
    const bar = document.createElement("div");
    bar.className = "fig-tabs";
    bar.innerHTML = secs.map((s, i) => `<button type="button" data-tab="${i}">${esc($("legend", s).textContent)}</button>`).join("");
    secs[0].parentElement.insertBefore(bar, secs[0]);
    const show = (i) => {
      ui.tab[k] = i;
      secs.forEach((s, j) => { s.hidden = j !== i; });
      $$("button", bar).forEach((b, j) => b.classList.toggle("on", j === i));
    };
    bar.addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) show(+b.dataset.tab); });
    show(Math.min(ui.tab[k] || 0, secs.length - 1));
  }
  function dl() {
    const row = $(".fig-dl", box), k = kind(), f = fig();
    if (!row) return;
    if (k !== "sns") {
      row.innerHTML = `<div class="btn-row dl-row">${dlLabel()}
        ${k === "fig" ? `<select data-ks="scale" title="PNG 解析度倍率">${uiOpt([["1", "×1（螢幕）"], ["2", "×2"], ["3", "×3（約 300 dpi）"], ["4", "×4"], ["6", "×6（約 600 dpi）"]], figStyle(res).scale)}</select>` : ""}
        <button type="button" class="btn btn-sm" data-fdl="png">⬇ PNG</button><button type="button" class="btn btn-sm" data-fdl="svg">⬇ SVG 向量</button></div>`;
      return;
    }
    const dpi = currentDpi(), [wi, hi] = f.sns.inches || [0, 0];
    const code = (f.sns.code || "").replace(/dpi=\d+, bbox_inches/, `dpi=${dpi}, bbox_inches`);
    row.innerHTML = `${(f.sns.warnings || []).length ? `<div class="r-warn">${f.sns.warnings.map((s) => `<p>⚠ ${esc(s)}</p>`).join("")}</div>` : ""}
      ${usable() ? `<div class="btn-row dl-row">${dlLabel()}<select data-dpi>${uiOpt(DPIS, S.dpi.sel)}</select>
        <input type="number" data-dpi-custom min="50" max="600" step="10" value="${esc(S.dpi.custom)}" ${S.dpi.sel === "custom" ? "" : "hidden"} title="50–600 dpi">
        ${[["png", "PNG"], ["svg", "SVG 向量"], ["pdf", "PDF 向量"], ["tiff", "TIFF"]].map(([a, b]) => `<button type="button" class="btn btn-sm" data-fdl="${a}">⬇ ${b}</button>`).join("")}
        <span class="tiny">≈ ${Math.round(wi * dpi)} × ${Math.round(hi * dpi)} px（${(wi * 2.54).toFixed(1)} × ${(hi * 2.54).toFixed(1)} cm）</span></div>` : ""}
      <details class="code-box" ${ui.code ? "open" : ""}><summary>🐍 Python 程式碼（貼到 Jupyter / Streamlit 可重現這張圖）</summary>
        <button class="btn btn-sm" type="button" data-copy-code>複製</button><pre>${esc(code)}</pre></details>`;
    $("details", row).addEventListener("toggle", (e) => { ui.code = e.target.open; });
  }
  async function swap(id) {
    const f = fig();
    if (!id) {
      f.seq = (f.seq || 0) + 1; f.view = "plot";
      figEls(f).forEach((d) => d.classList.remove("busy"));
      redrawFig(f, res);
    } else {
      if (f.view === "sns" && f.sns.chart === id) return;
      const prev = { sns: f.sns, view: f.view }, spec = chartSpec(id);
      if (f.sns && f.sns.chart === id) { f.view = "sns"; redrawFig(f, res); } else {
        const alts = figAlts(res, f), st = figStyle(res), u = f.text || {};
        f.sns = { chart: id, params: f.sns ? snsCarry(spec, f.sns, false) : Object.assign(snsCarry(spec, S.snsLast, true),
          st.palette !== "site" ? { palette: st.palette } : {}, u.title ? { title: u.title } : {}, u.x ? { xlabel: u.x } : {}, u.y ? { ylabel: u.y } : {}, alts.params) };
        try { if (!await snsRender(f, res)) return; }
        catch (err) { f.sns = prev.sns; f.view = prev.view; toast("繪圖失敗：" + err.message, true); return; }
      }
    }
    render();
    requestAnimationFrame(() => $$(".r-plots .js-plotly-plot", root).forEach((d) => Plotly.Plots.resize(d)));
  }
  let timer = null;
  function snsChanged() {
    const f = fig(), form = $(".sns-form", box), spec = chartSpec(f.sns.chart);
    applyShowIf(spec, form);
    const params = collectParams(false, spec, form), miss = missingParam(spec, params, form);
    if (miss) { toast(`請填寫：${miss.label}`, true); return; }
    f.sns.params = params;
    clearTimeout(timer);
    timer = setTimeout(() => snsRender(f, res).catch((err) => toast("繪圖失敗：" + err.message, true)), 350);
  }
  const redrawPlain = () => res.plots.forEach((p) => { if (p.kind !== "km" && p.view !== "sns") redrawFig(p, res); });
  const pending = new Map();   // 同一影格內的多次變更只重畫一次
  const later = (key, fn) => { cancelAnimationFrame(pending.get(key)); pending.set(key, requestAnimationFrame(fn)); };
  function styleInput(el) {   // 分析圖與 KM 圖共用：data-ks＝樣式、data-kt＝圖上文字
    const f = fig(), km = kind() === "km", st = km ? kmStyle() : figStyle(res), panel = $(".fig-panel", box);
    if (el.dataset.kt) {
      const key = el.dataset.kt;
      f.text = f.text || {};
      if (key.startsWith("label:")) { f.text.labels = f.text.labels || []; f.text.labels[+key.slice(6)] = el.value; }
      else if (key.startsWith("ren:")) { f.text.ren = f.text.ren || {}; f.text.ren[key.slice(4)] = el.value; }
      else f.text[key] = el.value;
      later("text", () => redrawFig(f, res));
      return;
    }
    const key = el.dataset.ks;
    const v = el.type === "checkbox" ? el.checked : (el.type === "range" || key === "scale") ? +el.value : el.value;
    if (key.startsWith("size.")) st.size[key.slice(5)] = v;
    else if (key.startsWith("color:")) { st.colors = km ? st.colors.slice() : Object.assign({}, st.colors); st.colors[+key.slice(6)] = v; }
    else if (key === "h") f.h = v;
    else st[key] = v;
    if (key === "palette") { st.colors = km ? [] : {}; $$("[data-ks^='color:']", panel).forEach((c) => { const i = +c.dataset.ks.slice(6); c.value = km ? kmColor(st, i) : figColor(st, i); }); }
    if (key === "riskNumColor" || key === "riskLabelColor") {
      const custom = $(`[data-ks="${key === "riskNumColor" ? "riskNumCustom" : "riskLabelCustom"}"]`, panel);
      if (custom) custom.disabled = v !== "custom";
    }
    if (el.type === "range") $(".slider-val", el.closest(".slider-field")).textContent = v + (el.dataset.unit || "");
    if (km) { kmSave(); later("style", kmRedrawAll); return; }
    figSave(st);
    if (key === "lang") render();
    if (key !== "scale" && key !== "width") later("style", redrawPlain);
  }
  box.addEventListener("input", (e) => { if (e.target.dataset.ks || e.target.dataset.kt) styleInput(e.target); });
  box.addEventListener("change", (e) => {
    if (e.target.closest(".sns-form")) { snsChanged(); return; }
    if (e.target.matches("[data-dpi]")) { S.dpi.sel = e.target.value; dl(); }
    if (e.target.matches("[data-dpi-custom]")) { S.dpi.custom = Math.max(50, Math.min(MAX_DPI, +e.target.value || 300)); dl(); }
  });
  bindAllNone(box, snsChanged);
  box.addEventListener("click", async (e) => {
    const on = (s) => e.target.closest(s);
    let b;
    if (on("[data-fig-toggle]")) { ui.open = !ui.open; render(); }
    else if ((b = on("[data-pick]"))) { pick(+b.dataset.pick); elOf(ui.sel).scrollIntoView({ behavior: "smooth", block: "nearest" }); }
    else if ((b = on("[data-swap]"))) swap(b.dataset.swap);
    else if ((b = on("[data-fdl]"))) {
      try { await (kind() === "sns" ? snsDownload : figDownload)(fig(), res, b.dataset.fdl); } catch (err) { toast("下載失敗：" + err.message, true); }
    } else if (on("[data-copy-code]")) {
      try { await navigator.clipboard.writeText($(".code-box pre", box).textContent); toast("已複製 Python 程式碼"); } catch (err) { toast("無法存取剪貼簿，請手動選取複製", true); }
    } else if (on("[data-km-resetcolors]")) { kmStyle().colors = []; kmSave(); render(); kmRedrawAll(); }
    else if (on("[data-km-reset]")) { S.kmStyle = clone(KM_DEFAULT); fig().text = {}; kmSave(); render(); kmRedrawAll(); }
    else if (on("[data-fig-resetcolors]")) { figStyle(res).colors = {}; figSave(figStyle(res)); render(); redrawPlain(); }
    else if (on("[data-fig-reset]")) { res.figStyle = clone(FIG_DEFAULT); figSave(res.figStyle); fig().text = {}; delete fig().h; redrawPlain(); render(); }
  });
  // 點圖就切換到那張圖的設定
  root.addEventListener("click", (e) => {
    const d = e.target.closest("[data-plot]");
    if (d && ui.open && res.plots.length > 1 && +d.dataset.plot !== ui.sel) pick(+d.dataset.plot);
  }, true);
  box._dl = dl;
  box._refresh = render;
  render();
}

// ---------------- 導覽 ----------------
function go(page) {
  if (page === "charts") { page = "analysis"; showTree("chart"); }   // 舊的圖表工作室網址
  if (!document.getElementById("page-" + page)) page = "home";
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  $$(".nav-list a").forEach((a) => a.classList.toggle("active", a.dataset.nav === page));
  if (location.hash !== "#" + page) history.replaceState(null, "", "#" + page);
  if (page === "viewer" && S.ds) loadViewer();
  if (page === "quality" && S.ds) loadQuality();
  $$(".page.active [data-figtools]").forEach((b) => b._refresh && b._refresh());   // 另一頁可能改過同一張圖
  // 讓 Plotly 在切頁後重新計算尺寸
  setTimeout(() => $$(".page.active .js-plotly-plot").forEach((p) => window.Plotly && Plotly.Plots.resize(p)), 30);
  window.scrollTo({ top: 0 });
}
document.addEventListener("click", (e) => {
  const nav = e.target.closest("[data-nav]");
  if (nav) { e.preventDefault(); go(nav.dataset.nav); return; }
  const g = e.target.closest("[data-goto]");
  if (g) { e.preventDefault(); go(g.dataset.goto); }
});
window.addEventListener("hashchange", () => go(location.hash.slice(1) || "home"));

// 期末考試上傳區：index.html 的 #page-submit 填 data-form（Google 表單網址）就會顯示按鈕
(function submitForm() {
  const url = $("#page-submit").dataset.form.trim();
  if (!url) return;
  $("#submitOut").innerHTML = `<a class="btn btn-go" style="text-decoration:none" href="${esc(url)}" target="_blank" rel="noopener">📤 開啟 Google 表單繳交</a>`;
  const home = $(".fpc-go a");   // 首頁「② 繳交」的按鈕直接開表單
  home.href = url; home.target = "_blank"; home.rel = "noopener"; delete home.dataset.nav;
})();

// 首頁期末作業倒數：index.html 的 #fpcDeadline 填 data-deadline（例如 2027-01-08T23:59）就會顯示日期並倒數
(function finalPushCountdown() {
  const box = $("#fpcDeadline");
  const dl = box && box.dataset.deadline ? new Date(box.dataset.deadline) : null;
  if (!dl || isNaN(dl)) return;
  const pad = (n) => String(n).padStart(2, "0");
  $(".dl-date", box).textContent = `${dl.getFullYear()}/${pad(dl.getMonth() + 1)}/${pad(dl.getDate())} ${pad(dl.getHours())}:${pad(dl.getMinutes())}`;
  const left = $(".dl-left", box);
  const tick = () => {
    const ms = dl - Date.now();
    if (ms <= 0) { left.classList.add("over"); left.textContent = "已截止"; return; }
    const sec = Math.floor(ms / 1000);
    left.textContent = `剩 ${Math.floor(sec / 86400)} 天 ${pad(Math.floor(sec / 3600) % 24)}:${pad(Math.floor(sec / 60) % 60)}:${pad(sec % 60)}`;
    setTimeout(tick, 1000);
  };
  tick();
})();

// 訪客計數器（純本機樂趣）
(function counter() {
  let n = 1210;
  try { n = parseInt(localStorage.getItem("dingding_visits") || "1209", 10) + 1; localStorage.setItem("dingding_visits", String(n)); } catch (e) { /* ignore */ }
  $("#visitCounter").textContent = String(n).padStart(7, "0");
})();

// ---------------- 資料集狀態 ----------------
function setDataset(info) {
  S.ds = info;
  S.profileCache = {};
  document.body.classList.toggle("has-dataset", !!info);
  if (!info) return;
  if (!info.has_clean && S.version === "clean") S.version = "raw";
  const v = S.version === "clean" && info.has_clean ? info.clean : info.raw;
  $("#dsStatusText").innerHTML = `<b>${esc(info.name)}</b><br>原始：${info.raw.n_rows} 列 × ${info.raw.n_cols} 欄` +
    (info.has_clean ? `<br>清理後：${info.clean.n_rows} 列 × ${info.clean.n_cols} 欄 ✔` : "") +
    ((info.derived || []).length ? `<div class="derived-list"><b>✂ 分組變數</b>${info.derived.map((d) =>
      `<span class="dv" title="${esc(d.source)}｜${esc(d.method || "")}｜${esc(d.labels.join(" / "))}">${esc(d.name)}<i data-del-derived="${esc(d.name)}" title="刪除">×</i></span>`).join("")}</div>` : "");
  $("#versionToggle").hidden = false;
  const cleanRadio = $("#versionToggle input[value=clean]");
  cleanRadio.disabled = !info.has_clean;
  $$("#versionToggle input").forEach((r) => { r.checked = r.value === S.version; });
  $("#runVersion").textContent = S.version === "clean" ? "清理後資料 (Clean)" : "原始資料";
  $("#viewVersion").value = S.version;
  $("#viewVersion option[value=clean]").disabled = !info.has_clean;
  renderProtectList();
  renderCutPage();
  if (S.mode === "chart") renderChartForm(S.chart);
  else if (S.method) renderForm(S.method);
  $$("[data-figtools]").forEach((b) => b._refresh && b._refresh());
  return v;
}
$("#dsStatusText").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-del-derived]");
  if (!b || !S.ds) return;
  const name = b.dataset.delDerived;
  if (!confirm(`刪除分組變數「${name}」？（原始與清理後資料都會移除這一欄）`)) return;
  try {
    const r = await API.del(`/api/datasets/${S.ds.id}/derived/${encodeURIComponent(name)}`);
    setDataset(r.dataset);
    toast(`已刪除分組變數「${name}」`);
  } catch (err) { toast("刪除失敗：" + err.message, true); }
});
let COL_VERSION = null;   // 調整舊結果的圖時，欄位清單要跟著該結果用的資料版本
function currentCols() {
  if (!S.ds) return [];
  const v = (COL_VERSION || S.version) === "clean" && S.ds.has_clean ? S.ds.clean : S.ds.raw;
  return v.columns || [];
}
$("#versionToggle").addEventListener("change", (e) => {
  if (e.target.name !== "dsver") return;
  S.version = e.target.value;
  setDataset(S.ds);
  toast(S.version === "clean" ? "已切換為：清理後資料" : "已切換為：原始資料");
  if ($("#page-quality").classList.contains("active")) loadQuality();
});

// ---------------- 第1部 上傳 ----------------
const dz = $("#dropzone");
["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
// 檔案放在頁面任何地方都能上傳；不攔下來的話，放偏一點瀏覽器就會離開本站去開那個檔案
const hasFiles = (e) => !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files");
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  const f = e.dataTransfer.files[0];
  if (f) { go("upload"); doUpload(f); }
});
$("#fileInput").addEventListener("change", (e) => { const f = e.target.files[0]; if (f) doUpload(f); e.target.value = ""; });

// 選檔視窗被擋掉的偵測：被自動化工具（例如 Claude）控制的分頁，點了不會跳出選檔視窗，看起來就像「不能上傳」。
// 判斷：點下去後馬上被取消，或過了一會兒頁面都沒有失去焦點（正常的選檔視窗會搶走焦點）。
(function watchPicker() {
  const inp = $("#fileInput"), box = $("#pickerBlocked");
  let t0 = 0, timer = null;
  const settle = (blocked) => { clearTimeout(timer); t0 = 0; box.hidden = !blocked; };
  inp.addEventListener("click", () => {
    t0 = performance.now();
    clearTimeout(timer);
    timer = setTimeout(() => settle(document.hasFocus()), 1500);
  });
  inp.addEventListener("cancel", () => { if (t0) settle(performance.now() - t0 < 400); });
  inp.addEventListener("change", () => settle(false));
  $("#btnOpenNormal").addEventListener("click", async () => {
    if (ENGINE) { window.open(location.href.split("#")[0] + "#upload", "_blank", "noopener"); return; }
    try { await API.post("/api/open-tab"); toast("已在一般分頁開啟本站，請到新分頁上傳"); }
    catch (err) { toast(`請自己開一個新分頁，輸入 ${location.origin}`, true); }
  });
})();
$("#btnSample").addEventListener("click", loadSample);
$("#btnSampleHome").addEventListener("click", loadSample);

async function doUpload(file) {
  $("#pickerBlocked").hidden = true;
  try { await file.slice(0, 1).arrayBuffer(); }
  catch (e) { toast(`上傳失敗：讀不到「${file.name}」。檔案可能被其他程式鎖住、剛被修改或移走了，請關閉開啟它的程式後重選。`, true); return; }
  try {
    const info = await menacing(`讀取 ${file.name} 中…`, () => API.upload(file));
    S.version = "raw";
    setDataset(info);
    renderUploadResult(info);
    toast(`ドドドド！ 已載入 ${info.name}`);
  } catch (err) { toast("上傳失敗：" + err.message, true); }
}
async function loadSample() {
  try {
    const info = await menacing("載入範例資料…", () => API.post("/api/sample"));
    S.version = "raw";
    setDataset(info);
    renderUploadResult(info);
    go("upload");
    toast("ドドドド！ 範例臨床資料已載入");
  } catch (err) { toast("載入失敗：" + err.message, true); }
}
function isDerived(name) { return !!(S.ds && (S.ds.derived || []).some((d) => d.name === name)); }
function kindLabel(k) {
  return { numeric: "數值", categorical: "類別", binary: "二元", datetime: "日期", text: "文字/ID" }[k] || k;
}
function renderUploadResult(info) {
  const r = info.raw;
  const colRows = r.columns.map((c) => [c.name, kindLabel(c.kind), c.n_missing, c.n_unique, (c.levels || []).slice(0, 6).join(" / ")]);
  const notes = (info.read_notes || []).map((n) => `<li>${esc(n)}</li>`).join("");
  $("#uploadResult").innerHTML = `
  <div class="win">
    <div class="win-title"><span>✔ 載入成功：${esc(info.name)}</span><span class="win-btns"><i>_</i><i>□</i><i>×</i></span></div>
    <div class="win-body">
      <div class="tiles">
        <div class="tile"><div class="t-label">列數 (觀測)</div><div class="t-val">${r.n_rows}</div></div>
        <div class="tile"><div class="t-label">欄數 (變數)</div><div class="t-val">${r.n_cols}</div></div>
        <div class="tile ${r.n_missing ? "warn" : ""}"><div class="t-label">缺失格數</div><div class="t-val">${r.n_missing}</div></div>
        <div class="tile"><div class="t-label">編碼 / 分隔</div><div class="t-val" style="font-size:20px">${esc(info.encoding || "-")}</div><div class="t-sub">${esc(info.delimiter_label || "")}</div></div>
      </div>
      ${notes ? `<ul class="issue-list">${notes}</ul>` : ""}
      <div class="btn-row"><button class="btn btn-go" data-goto="quality">▶ 前往第2部：資料健檢</button>
        <button class="btn" data-goto="clean">直接清理缺失值</button></div>
      ${tableBlockStatic({ title: "欄位型態自動判讀", columns: ["欄位", "型態", "缺失數", "不同值個數", "類別 (前 6 個)"], rows: colRows })}
      ${tableBlockStatic(Object.assign({ title: "資料預覽（前 15 列）" }, info.preview), true)}
    </div>
  </div>`;
}
function tableBlockStatic(t, markNA) {
  return `<div class="tbl-wrap"><div class="tbl-cap"><span class="cap-text">${esc(t.title)}</span></div>
  <div class="table-scroll sunken">${tableHTML(t, { markNA })}</div></div>`;
}

// ---------------- 第2部 資料健檢 ----------------
async function loadQuality() {
  if (!S.ds) return;
  const ver = S.version === "clean" && S.ds.has_clean ? "clean" : "raw";
  const key = S.ds.id + ":" + ver;
  try {
    let prof = S.profileCache[key];
    if (!prof) {
      prof = await menacing("資料健檢中… ゴゴゴ", () => API.get(`/api/datasets/${S.ds.id}/profile?version=${ver}`));
      S.profileCache[key] = prof;
    }
    renderQuality(prof, ver);
  } catch (err) { toast("健檢失敗：" + err.message, true); }
}
function renderQuality(p, ver) {
  const o = p.overview;
  const tiles = [
    ["列數", o.n_rows, ""], ["欄數", o.n_cols, ""],
    ["整體完整率", o.completeness_pct + "%", `${o.n_missing} / ${o.n_cells} 格缺失`, o.n_missing > 0],
    ["完整案例", o.complete_cases, `佔 ${o.complete_cases_pct}%`, o.complete_cases_pct < 100],
    ["含缺失欄位", o.cols_with_missing, `共 ${o.n_cols} 欄`, o.cols_with_missing > 0],
    ["重複列", o.n_duplicates, "完全相同的列", o.n_duplicates > 0],
  ];
  const grades = p.stand.map((s) => `<li><span>${esc(s.label)}</span><span class="grade g-${s.grade}">${s.grade}</span></li>`).join("");
  const issues = (p.issues || []).map((i) => `<li class="lv-${i.level}">${esc(i.text)}</li>`).join("") || "<li class='lv-info'>未發現明顯問題 ✔</li>";
  const colRows = p.columns.map((c) => [c.name, kindLabel(c.kind), c.n_missing, c.pct_missing, c.n_unique, c.summary, c.flags]);
  const mcar = p.mcar;
  let mcarHTML = "";
  if (mcar) {
    if (mcar.error) mcarHTML = `<div class="verdict mid">Little's MCAR 檢定：${esc(mcar.error)}</div>`;
    else {
      const cls = mcar.p > 0.05 ? "good" : "bad";
      mcarHTML = `<div class="verdict ${cls}">Little's MCAR 檢定：χ² = ${fmtNum(mcar.chi2)}, df = ${mcar.df}, p = ${mcar.p_text}　→　${esc(mcar.conclusion)}</div>`;
    }
  }
  const out = $("#qualityOut");
  out.innerHTML = `
  <div class="win">
    <div class="win-title"><span>健檢報告 ─ ${ver === "clean" ? "清理後資料" : "原始資料"}</span><span class="win-btns"><i>_</i><i>□</i><i>×</i></span></div>
    <div class="win-body">
      <div class="tiles">${tiles.map(([l, v, s, w]) => `<div class="tile ${w ? "warn" : ""}"><div class="t-label">${l}</div><div class="t-val">${v}</div><div class="t-sub">${s}</div></div>`).join("")}</div>
      <div class="stand-grid">
        <div class="stand-card">
          <h3>【資料能力值】</h3>
          <div id="standRadar" style="height:300px"></div>
          <ul class="grade-list">${grades}</ul>
        </div>
        <div>
          <h2 class="sec-title">⚠ 發現的問題</h2>
          <ul class="issue-list">${issues}</ul>
          <h2 class="sec-title">缺失機制判斷</h2>
          ${mcarHTML || "<div class='tiny'>沒有缺失值，不需檢定。</div>"}
          ${p.overview.n_missing > 0 ? `<div class="btn-row"><button class="btn btn-go" data-goto="clean">▶ 前往第3部：自動清理缺失值</button></div>` : ""}
        </div>
      </div>
      <h2 class="sec-title">各欄位完整性</h2>
      <div class="table-scroll sunken">${colTable(colRows)}</div>
      <div class="r-plots">
        <div class="r-plot" id="qMissBar"></div>
        <div class="r-plot" id="qMissMap"></div>
      </div>
      ${p.patterns && p.patterns.rows.length ? tableBlockStatic(p.patterns) : ""}
      ${p.mechanism && p.mechanism.rows.length ? tableBlockStatic(p.mechanism) : ""}
      ${p.mechanism && p.mechanism.note ? `<div class="tbl-note">${esc(p.mechanism.note)}</div>` : ""}
    </div>
  </div>`;
  // 雷達圖
  const labels = p.stand.map((s) => `${s.label} ${s.grade}`);
  const vals = p.stand.map((s) => s.score);
  drawPlot($("#standRadar"), {
    data: [{ type: "scatterpolar", r: [...vals, vals[0]], theta: [...labels, labels[0]], fill: "toself",
      fillcolor: "rgba(255,45,149,.35)", line: { color: "#4b0082", width: 3 }, marker: { size: 8, color: "#ffd400", line: { color: "#000", width: 1 } }, hoverinfo: "text",
      text: [...p.stand.map((s) => `${s.label}: ${s.grade}（${s.detail}）`), ""] }],
    layout: { margin: { l: 78, r: 78, t: 24, b: 24 }, showlegend: false, polar: { bgcolor: "#fffbe0",
      radialaxis: { range: [0, 5], tickvals: [1, 2, 3, 4, 5], ticktext: ["E", "D", "C", "B", "A"], tickfont: { size: 10 }, gridcolor: "#c9b2ea" },
      angularaxis: { tickfont: { size: 12, family: "Microsoft JhengHei" }, gridcolor: "#c9b2ea" } } },
  });
  if (p.plots && p.plots.missing_bar) drawPlot($("#qMissBar"), p.plots.missing_bar);
  if (p.plots && p.plots.missing_map) drawPlot($("#qMissMap"), p.plots.missing_map);
}
function colTable(rows) {
  let h = `<table class="grid"><thead><tr><th>欄位</th><th>型態</th><th>缺失數</th><th>缺失率</th><th></th><th>不同值</th><th>摘要</th><th>注意</th></tr></thead><tbody>`;
  for (const [name, kind, nmiss, pct, nuniq, summ, flags] of rows) {
    h += `<tr><td><b>${esc(name)}</b></td><td>${esc(kind)}</td><td class="num">${nmiss}</td><td class="num">${pct}%</td>
      <td><div class="bar"><i style="width:${Math.min(100, pct)}%"></i></div></td><td class="num">${nuniq}</td>
      <td>${esc(summ)}</td><td style="color:#c00000">${esc(flags)}</td></tr>`;
  }
  return h + "</tbody></table>";
}

// ---------------- 第3部 清理 ----------------
// 自動模式：顯示保護 / 跳過欄位；自訂模式：只顯示「要去除缺失值的欄位」
function setCleanMode(mode) {
  $$("input[name=cleanmode]").forEach((r) => { r.checked = r.value === mode; });
  $("#autoOpts").hidden = mode !== "auto";
  $("#customOpts").hidden = mode !== "custom";
}
$$("input[name=cleanmode]").forEach((r) => r.addEventListener("change", () => setCleanMode(r.value)));
function renderProtectList() {
  const box = $("#protectList");
  const skipBox = $("#skipList");
  const dropBox = $("#dropList");
  if (!S.ds) { box.innerHTML = ""; skipBox.innerHTML = ""; dropBox.innerHTML = ""; return; }
  const derived = new Set((S.ds.derived || []).map((d) => d.name));
  // 自訂模式清單：只列有缺失的欄位（-999 等缺失代碼也算），記住使用者的勾選
  if (S.dropFor !== S.ds.id) { S.dropFor = S.ds.id; S.dropNa = new Set(); }
  const sent = S.ds.sentinels || {};
  const missCols = S.ds.raw.columns.filter((c) => !derived.has(c.name) && c.n_missing + (sent[c.name] || 0) > 0);
  dropBox.innerHTML = missCols.length ? missCols.map((c) => {
    const k = sent[c.name] || 0;
    return `<label><input type="checkbox" value="${esc(c.name)}" ${S.dropNa.has(c.name) ? "checked" : ""}> ${esc(c.name)} <span class="tiny">（缺 ${c.n_missing + k}${k ? `，含 ${k} 個缺失代碼` : ""}）</span></label>`;
  }).join("") : "<span class='tiny'>原始資料沒有缺失值</span>";
  // 「缺失就刪除整列」清單：記住使用者的勾選（以前每次清理完、重新整理畫面都會被重設回預設值）
  if (S.protectFor !== S.ds.id) { S.protectFor = S.ds.id; S.protect = new Set(S.ds.suggested_protected || []); }
  box.innerHTML = S.ds.raw.columns.map((c) =>
    `<label><input type="checkbox" value="${esc(c.name)}" ${S.protect.has(c.name) ? "checked" : ""}> ${esc(c.name)}</label>`).join("");
  // 跳過清單：記住使用者的勾選（同一份資料重新整理畫面時不重設）
  if (S.skipFor !== S.ds.id) { S.skipFor = S.ds.id; S.skip = new Set(); }
  const cols = S.ds.raw.columns.filter((c) => c.n_missing > 0 && !derived.has(c.name));
  skipBox.innerHTML = cols.length ? cols.map((c) =>
    `<label><input type="checkbox" value="${esc(c.name)}" ${S.skip.has(c.name) ? "checked" : ""}> ${esc(c.name)} <span class="tiny">（缺 ${c.n_missing}）</span></label>`).join("")
    : "<span class='tiny'>原始資料沒有缺失值</span>";
  syncSkipProtect();
}
// 同一欄不能既「保護」又「跳過」：勾了跳過，就取消並停用該欄的保護
function syncSkipProtect() {
  $$("#protectList input").forEach((i) => {
    const skipped = S.skip.has(i.value);
    if (skipped) { i.checked = false; S.protect.delete(i.value); }
    i.disabled = skipped;
    i.parentElement.title = skipped ? "已設為「跳過」" : "";
  });
}
$("#protectList").addEventListener("change", (e) => {
  if (!e.target.matches("input")) return;
  if (e.target.checked) S.protect.add(e.target.value);
  else S.protect.delete(e.target.value);
});
$("#skipList").addEventListener("change", (e) => {
  if (!e.target.matches("input")) return;
  if (e.target.checked) S.skip.add(e.target.value);
  else S.skip.delete(e.target.value);
  syncSkipProtect();
});
$("#dropList").addEventListener("change", (e) => {
  if (!e.target.matches("input")) return;
  if (e.target.checked) S.dropNa.add(e.target.value);
  else S.dropNa.delete(e.target.value);
});
$("#btnDropAll").addEventListener("click", () => $$("#dropList input").forEach((i) => { i.checked = true; S.dropNa.add(i.value); }));
$("#btnDropNone").addEventListener("click", () => $$("#dropList input").forEach((i) => { i.checked = false; S.dropNa.delete(i.value); }));
$("#btnClean").addEventListener("click", async () => {
  if (!S.ds) { toast("請先上傳資料", true); return; }
  const mode = $("input[name=cleanmode]:checked").value;
  const opts = mode === "custom"
    ? { mode, drop_na: $$("#dropList input:checked").map((i) => i.value) }
    : { mode,
        protected: $$("#protectList input:checked").map((i) => i.value),
        skip: $$("#skipList input:checked").map((i) => i.value) };
  if (mode === "custom" && !opts.drop_na.length) { toast("請至少勾選一個要去除缺失值的欄位", true); return; }
  try {
    const res = await menacing("清理資料中… ドドドド", () => API.post(`/api/datasets/${S.ds.id}/clean`, opts));
    S.version = "clean";
    S.cleanSeq++;
    setDataset(res.dataset);
    renderCleanReport(res.report);
    toast("ドドドド！ Clean Data 完成，分析將自動使用清理後資料");
  } catch (err) { toast("清理失敗：" + err.message, true); }
});
function renderCleanReport(rep) {
  const steps = rep.steps.map((s) => `<li><b>${esc(s.action)}</b>：${esc(s.detail)} ${s.count !== undefined && s.count !== null ? `<span class="cnt">(${s.count})</span>` : ""}</li>`).join("");
  $("#cleanOut").innerHTML = `
  <div class="win">
    <div class="win-title"><span>清理報告 cleaning_report.txt</span><span class="win-btns"><i>_</i><i>□</i><i>×</i></span></div>
    <div class="win-body">
      <h1 class="r-title">Clean Data 完成！ <span class="r-sfx">ドドドドン！</span></h1>
      <div class="tiles">
        <div class="tile"><div class="t-label">列數</div><div class="t-val">${rep.before.n_rows} → ${rep.after.n_rows}</div></div>
        <div class="tile"><div class="t-label">欄數</div><div class="t-val">${rep.before.n_cols} → ${rep.after.n_cols}</div></div>
        <div class="tile ${rep.after.n_missing ? "warn" : ""}"><div class="t-label">缺失格數</div><div class="t-val">${rep.before.n_missing} → ${rep.after.n_missing}</div></div>
        <div class="tile"><div class="t-label">完整率</div><div class="t-val">${rep.after.completeness_pct}%</div><div class="t-sub">清理前 ${rep.before.completeness_pct}%</div></div>
      </div>
      <h2 class="sec-title">處理步驟</h2>
      <ol class="steps">${steps}</ol>
      ${rep.columns && rep.columns.rows.length ? tableBlockStatic(rep.columns) : ""}
      ${(rep.warnings || []).length ? `<div class="r-warn">${rep.warnings.map((w) => `<p>⚠ ${esc(w)}</p>`).join("")}</div>` : ""}
      <div class="btn-row">
        <a class="btn btn-go" href="/api/datasets/${S.ds.id}/download?version=clean" download>💾 下載 Clean Data (CSV)</a>
        <a class="btn" href="/api/datasets/${S.ds.id}/clean_report.xlsx" download title="摘要、處理步驟、各欄位處理、警告，另附 Clean Data 工作表">📊 下載清理報告 (Excel)</a>
        <button class="btn" id="btnDlReport">📄 下載清理報告 (TXT)</button>
        <button class="btn" data-goto="quality">再健檢一次</button>
        <button class="btn" data-goto="analysis">▶ 前往第4部：統計分析</button>
      </div>
    </div>
  </div>`;
  $("#btnDlReport").addEventListener("click", () => {
    const lines = [`丁—丁 Dr. J 研究所 ─ 清理報告`, `資料：${S.ds.name}`, `時間：${new Date().toLocaleString()}`, "",
      `列數 ${rep.before.n_rows} → ${rep.after.n_rows}；欄數 ${rep.before.n_cols} → ${rep.after.n_cols}；缺失格數 ${rep.before.n_missing} → ${rep.after.n_missing}`, "", "處理步驟："];
    rep.steps.forEach((s, i) => lines.push(`${i + 1}. ${s.action}：${s.detail}${s.count != null ? ` (${s.count})` : ""}`));
    if (rep.columns) { lines.push("", "各欄處理："); rep.columns.rows.forEach((r) => lines.push("  " + r.join(" | "))); }
    (rep.warnings || []).forEach((w) => lines.push("⚠ " + w));
    downloadText("cleaning_report.txt", "﻿" + lines.join("\r\n"));
  });
}

// ---------------- 第4部 分析 ----------------
async function loadMethods() {
  try {
    S.methods = await API.get("/api/methods");
    renderMethodTree();
  } catch (err) {
    $("#methodTree").innerHTML = `<div class="r-warn">無法載入方法清單：${esc(err.message)}<br>請確認後端伺服器已啟動。</div>`;
  }
}
const NEW_METHODS = new Set(["cutpoint"]);
function renderMethodTree() {
  const cats = [];
  for (const m of S.methods) {
    let c = cats.find((x) => x.name === m.category);
    if (!c) { c = { name: m.category, items: [] }; cats.push(c); }
    c.items.push(m);
  }
  $("#methodTree").innerHTML = cats.map((c, i) => `
    <details class="method-cat" ${i < 3 || c.items.some((m) => NEW_METHODS.has(m.id)) ? "open" : ""}><summary>${esc(c.name)} <span class="tiny">(${c.items.length})</span></summary>
      <ul>${c.items.map((m) => `<li><a data-method="${m.id}">${esc(m.name)}${NEW_METHODS.has(m.id) ? ' <span class="new blink">NEW!</span>' : ""}</a></li>`).join("")}</ul></details>`).join("");
  $("#methodTree").addEventListener("click", (e) => {
    const a = e.target.closest("[data-method]");
    if (!a) return;
    selectMethod(a.dataset.method);
  });
}
function selectMethod(id) {
  const m = S.methods.find((x) => x.id === id);
  if (!m) return;
  S.method = m;
  const det = $(`#methodTree [data-method="${id}"]`).closest("details");
  if (det) det.open = true;
  renderForm(m);
}
function colFilter(filter) {
  const cols = currentCols();
  switch (filter) {
    case "numeric": return cols.filter((c) => c.kind === "numeric" || c.kind === "binary" && c.is_numeric);
    case "categorical": return cols.filter((c) => c.n_unique <= 30 && c.n_unique >= 1);
    case "binary": return cols.filter((c) => c.n_unique === 2);
    default: return cols;
  }
}
// 左側清單的兩種用途：做分析（統計方法）／只畫圖（seaborn 圖形）
function showTree(which) {
  $("#methodTree").hidden = which === "chart";
  $("#chartTree").hidden = which !== "chart";
  $$("[data-tree]").forEach((b) => b.classList.toggle("on", b.dataset.tree === which));
}
$$("[data-tree]").forEach((b) => b.addEventListener("click", () => showTree(b.dataset.tree)));
const curSpec = () => (S.mode === "chart" ? S.chartTop : S.method);
function markActive() {
  $$("#methodTree [data-method]").forEach((a) => a.classList.toggle("active", S.mode === "method" && a.dataset.method === S.method.id));
  $$("#chartTree [data-chart]").forEach((a) => a.classList.toggle("active", S.mode === "chart" && a.dataset.chart === S.chart.id));
  $("#btnRun").textContent = S.mode === "chart" ? "▶ 畫圖！" : "▶ 執行分析！";
}
function renderForm(m, preset) {
  S.mode = "method";
  showTree("method");
  markActive();
  $("#formTitle").textContent = `${m.name}.exe`;
  $("#methodDesc").innerHTML = (m.description ? esc(m.description) : "") + (["km", "cox"].includes(m.id) ?
    `<div class="cut-hint">✂ 想用<b>連續變數</b>（例如生物標記）分高低兩組？ <a href="#" data-cut-shortcut>→ 用中位數 / 最佳切點切分</a>，產生的新變數會出現在「分組變數」下拉選單（標 ✂）。</div>` : "");
  const needsData = m.needs_data !== false;
  $("#formNeedsData").hidden = !(needsData && !S.ds);
  const form = $("#methodForm");
  fillForm(form, m, preset || collectParams(true));
  $("#runRow").hidden = needsData && !S.ds;
  $("#btnExample").hidden = !(m.example && (!needsData || (S.ds && S.ds.name === "demo_clinical.csv")));
  applyShowIf();
  refreshLevelFields();
}
// 依參數規格產生表單；tabs＝true 時依 group 分成多個 fieldset（例如「🎨 外觀設定」），由圖表調整面板做成分頁
function fillForm(form, spec, prev, tabs = false) {
  form.innerHTML = "";
  if (!tabs) { for (const p of spec.params) form.appendChild(buildField(p, prev[p.name])); return; }
  const groups = {};
  for (const p of spec.params) {
    const g = p.group || "圖形選項";
    if (!groups[g]) {
      const d = document.createElement("fieldset");
      d.innerHTML = `<legend>${esc(g)}</legend><div class="method-form sub"></div>`;
      form.appendChild(d);
      groups[g] = $(".sub", d);
    }
    groups[g].appendChild(buildField(p, prev[p.name]));
  }
}
function buildField(p, prevVal) {
  const wrap = document.createElement("div");
  wrap.className = "field" + (p.type === "columns" ? " wide" : "");
  wrap.dataset.param = p.name;
  wrap.dataset.type = p.type;
  if (p.show_if) wrap.dataset.showIf = JSON.stringify(p.show_if);
  const label = `<span class="f-label">${esc(p.label)}${p.required ? ' <span class="req">*</span>' : ""}</span>`;
  const help = p.help ? `<span class="f-help">${esc(p.help)}</span>` : "";
  let inner = "";
  if (p.type === "column") {
    const cols = colFilter(p.filter);
    const val = prevVal !== undefined ? prevVal : (p.default || "");
    inner = `<select name="${p.name}">${p.required ? '<option value="">── 請選擇 ──</option>' : '<option value="">（不選）</option>'}
      ${cols.map((c) => `<option value="${esc(c.name)}" ${c.name === val ? "selected" : ""}>${esc(c.name)}　[${kindLabel(c.kind)}]${isDerived(c.name) ? " ✂" : ""}</option>`).join("")}</select>`;
  } else if (p.type === "columns") {
    const cols = colFilter(p.filter);
    const sel = new Set(Array.isArray(prevVal) ? prevVal : []);
    inner = `<div class="check-list">${cols.length ? cols.map((c) => `<label><input type="checkbox" name="${p.name}" value="${esc(c.name)}" ${sel.has(c.name) ? "checked" : ""}> ${esc(c.name)}</label>`).join("") : "<span class='tiny'>沒有符合的欄位</span>"}</div>
      <div class="mini-btns"><button type="button" class="btn btn-sm" data-all="${p.name}">全選</button><button type="button" class="btn btn-sm" data-none="${p.name}">清除</button></div>`;
  } else if (p.type === "select") {
    const val = prevVal !== undefined ? prevVal : p.default;
    // options 可帶第三個元素作為分組 → <optgroup>
    let html = "", grp = null;
    for (const [v, l, g] of p.options) {
      if (g !== grp) { if (grp) html += "</optgroup>"; if (g) html += `<optgroup label="${esc(g)}">`; grp = g; }
      html += `<option value="${esc(v)}" ${String(v) === String(val) ? "selected" : ""}>${esc(l)}</option>`;
    }
    if (grp) html += "</optgroup>";
    inner = `<select name="${p.name}">${html}</select>`;
  } else if (p.type === "number" && p.slider) {
    // 拉桿：右側即時顯示數值；預設為「自動」(null) 的參數多一個「自動」勾選
    const optional = p.default === null || p.default === undefined;
    const has = prevVal !== undefined && prevVal !== null && prevVal !== "";
    const isAuto = optional && !has;
    let val = has ? +prevVal : (optional ? (p.auto_hint ?? p.min) : p.default);
    val = Math.min(p.max, Math.max(p.min, val));
    wrap.classList.add("slider-field");
    wrap.dataset.unit = p.unit || "";
    wrap.innerHTML = `<span class="f-label slider-head"><span>${esc(p.label)}</span><span class="slider-side">
        ${optional ? `<label class="slider-auto" title="依尺寸情境自動決定"><input type="checkbox" data-auto ${isAuto ? "checked" : ""}> 自動</label>` : ""}
        <output class="slider-val"></output></span></span>
      <input type="range" name="${p.name}" min="${p.min}" max="${p.max}" step="${p.step || 1}" value="${esc(val)}">${help}`;
    sliderReadout(wrap);
    return wrap;
  } else if (p.type === "number") {
    const val = prevVal !== undefined && prevVal !== "" ? prevVal : (p.default ?? "");
    inner = `<input type="number" name="${p.name}" value="${esc(val)}" step="${p.step || "any"}" ${p.min !== undefined ? `min="${p.min}"` : ""} ${p.max !== undefined ? `max="${p.max}"` : ""} placeholder="${esc(p.placeholder || "")}">`;
  } else if (p.type === "text") {
    const val = prevVal !== undefined ? prevVal : (p.default ?? "");
    inner = `<input type="text" name="${p.name}" value="${esc(val)}" placeholder="${esc(p.placeholder || "")}">`;
  } else if (p.type === "bool") {
    const val = prevVal !== undefined ? prevVal : !!p.default;
    wrap.innerHTML = `<label class="bool-label"><input type="checkbox" name="${p.name}" ${val ? "checked" : ""}> ${esc(p.label)}</label>${help}`;
    return wrap;
  } else if (p.type === "level") {
    wrap.dataset.of = p.column_param;
    inner = `<select name="${p.name}" data-prev="${esc(prevVal || "")}"><option value="">（自動）</option></select>`;
  }
  wrap.innerHTML = label + inner + help;
  return wrap;
}
function fmtSlider(v, unit) {
  v = +v;
  switch (unit) {
    case "in": return `${v} 吋（${(v * 2.54).toFixed(1)} cm）`;
    case "pt": return `${v} pt`;
    case "x": return `× ${v.toFixed(2)}`;
    case "%": return `${Math.round(v * 100)}%`;
    default: return String(v);
  }
}
function sliderReadout(wrap) {
  const r = $("input[type=range]", wrap), a = $("[data-auto]", wrap);
  const auto = !!(a && a.checked);
  wrap.classList.toggle("is-auto", auto);
  $(".slider-val", wrap).textContent = auto ? "自動" : fmtSlider(r.value, wrap.dataset.unit);
}
document.addEventListener("input", (e) => {
  const w = e.target.closest(".slider-field");
  if (!w || e.target.dataset.ks) return;   // 圖表樣式的拉桿自己更新數值顯示
  if (e.target.type === "range") { const a = $("[data-auto]", w); if (a) a.checked = false; }  // 一拉就取消「自動」
  sliderReadout(w);
});
function collectParams(loose = false, spec = curSpec(), form = $("#methodForm")) {
  const out = {};
  if (!spec) return out;
  for (const p of spec.params) {
    const f = $(`[data-param="${p.name}"]`, form);
    if (!f || f.dataset.type !== p.type) continue;   // 換方法時，同名但型態不同的欄位不沿用
    if (p.type === "columns") out[p.name] = $$(`input[name="${p.name}"]:checked`, f).map((i) => i.value);
    else if (p.type === "bool") { const i = $(`input[name="${p.name}"]`, f); out[p.name] = i ? i.checked : false; }
    else {
      const el = $(`[name="${p.name}"]`, f);
      if (!el) continue;
      let v = el.value;
      if (p.type === "number") v = v === "" ? null : Number(v);
      if (p.slider) { const a = $("[data-auto]", f); if (a && a.checked) v = null; }
      out[p.name] = v;
    }
    if (!loose && f.hidden) delete out[p.name];
  }
  return out;
}
function applyShowIf(spec = curSpec(), form = $("#methodForm")) {
  const vals = collectParams(true, spec, form);
  $$("[data-show-if]", form).forEach((f) => {
    const cond = JSON.parse(f.dataset.showIf);
    let show = true;
    for (const [k, allowed] of Object.entries(cond)) {
      const v = vals[k];
      if (Array.isArray(allowed)) show = show && allowed.map(String).includes(String(v));
      else if (allowed === "__nonempty__") show = show && !!(v && (!Array.isArray(v) || v.length));
      else show = show && String(v) === String(allowed);
    }
    f.hidden = !show;
  });
}
function refreshLevelFields(form = $("#methodForm")) {
  $$("[data-type=level]", form).forEach((f) => {
    const src = $(`[name="${f.dataset.of}"]`, form);
    const sel = $("select", f);
    const colName = src ? src.value : "";
    const col = currentCols().find((c) => c.name === colName);
    const prev = sel.value || sel.dataset.prev;
    sel.innerHTML = `<option value="">（自動）</option>` + (col && col.levels ? col.levels.map((l) => `<option value="${esc(l)}" ${String(l) === String(prev) ? "selected" : ""}>${esc(l)}</option>`).join("") : "");
  });
}
$("#methodForm").addEventListener("change", () => { applyShowIf(); refreshLevelFields(); });
function bindAllNone(form, after) {
  form.addEventListener("click", (e) => {
    const a = e.target.closest("[data-all]"), n = e.target.closest("[data-none]");
    if (a) $$(`input[name="${a.dataset.all}"]`, form).forEach((i) => { i.checked = true; });
    if (n) $$(`input[name="${n.dataset.none}"]`, form).forEach((i) => { i.checked = false; });
    if (a || n) after();
  });
}
bindAllNone($("#methodForm"), () => applyShowIf());
$("#btnRun").addEventListener("click", () => (S.mode === "chart" ? runChart() : runAnalysis()));
$("#methodDesc").addEventListener("click", (e) => {
  if (!e.target.closest("[data-cut-shortcut]")) return;
  e.preventDefault();
  const cur = collectParams(true);
  const m = S.methods.find((x) => x.id === "cutpoint");
  S.method = m;
  renderForm(m, { method: "opt_surv", time: cur.time, event: cur.event, event_level: cur.event_level, unit: cur.unit || "月", timepoints: cur.timepoints || "", minprop: 0.1, n_perm: "1000", labels: "zh", add: true });
});
$("#btnExample").addEventListener("click", () => {
  if (S.mode === "chart") { renderChartForm(S.chart, Object.assign({}, S.chart.example)); runChart(Object.assign({}, S.chart.example)); return; }
  if (S.method && S.method.example) { renderForm(S.method, S.method.example); toast("已填入範例參數，按「執行分析」看結果"); }
});

function missingParam(spec, params, form = $("#methodForm")) {
  return spec.params.find((p) => {
    const f = $(`[data-param="${p.name}"]`, form), v = params[p.name];
    return p.required && f && !f.hidden && (v === undefined || v === null || v === "" || (Array.isArray(v) && v.length < (p.min_count || 1)));
  }) || null;
}
const missText = (p) => `請填寫：${p.label}${p.min_count ? `（至少 ${p.min_count} 個）` : ""}`;
function showResult(res) {   // 收進結果簿，並顯示在統計分析頁最上面
  addResult(res);
  const box = $("#analysisOut");
  box.insertBefore(renderResult(res), box.firstChild);
  box.firstChild.scrollIntoView({ behavior: "smooth", block: "start" });
}
function takeDerived(res, params) {   // 切分產生的新變數：更新資料集，並記住存活欄位供之後的 KM / Cox 帶入
  if (params.time && params.event) {
    res.kmPreset = { time: params.time, event: params.event, event_level: params.event_level, group: res.derived.name, timepoints: params.timepoints || "", unit: params.unit || "" };
    S.cutSurv[res.derived.name] = res.kmPreset;
  }
  setDataset(res.dataset_info);
  res.dataset_info = undefined;
}
async function runAnalysis() {
  const m = S.method;
  if (!m) return;
  const params = collectParams(), miss = missingParam(m, params);
  if (miss) { toast(missText(miss), true); return; }
  const body = { method: m.id, params, version: S.version, dataset_id: S.ds ? S.ds.id : null };
  try {
    const res = await menacing(`${m.name} 計算中… ゴゴゴ`, () => API.post("/api/analyze", body));
    res.time = new Date().toLocaleString();
    res.version = S.version;
    res.dataset = S.ds ? S.ds.name : "";
    if (res.dataset_info) {
      takeDerived(res, params);
      toast(`✂ 已新增分組變數「${res.derived.name}」，可直接用於 KM、Cox、卡方…`);
    }
    Object.assign(res, { method: m.id, params, dataset_id: S.ds ? S.ds.id : null, cleanSeq: S.cleanSeq });
    showResult(res);
  } catch (err) { toast("分析失敗：" + err.message, true); }
}
// 新分組變數可接的分析：2 組用 t / Mann-Whitney，3 組以上用 ANOVA / Kruskal-Wallis
function derivedButtons(k) {
  const list = [...(k > 2 ? [["anova_oneway", "ANOVA"], ["kruskal", "Kruskal-Wallis"]] : [["ttest_ind", "t 檢定"], ["mannwhitney", "Mann-Whitney"]]),
    ["km", "KM 存活曲線"], ["cox", "Cox 迴歸"], ["chisq", "卡方檢定"], ["table1", "Table 1"]];
  return list.map(([id, lab]) => `<button class="btn btn-sm" type="button" data-derived-go="${id}">▶ ${lab}</button>`).join("");
}
function gotoWithDerived(mid, res) {
  const m = S.methods.find((x) => x.id === mid);
  if (!m) return;
  const name = res.derived.name;
  const surv = res.kmPreset || {};
  const preset = {
    km: { weighting: "logrank", show_ci: true, ...surv, group: name },
    cox: { time: surv.time, event: surv.event, event_level: surv.event_level, x: [name], univariate: true, ph_test: true },
    chisq: { row: name },
    table1: { group: name },
  }[mid] || { group: name };
  go("analysis");
  S.method = m;
  renderForm(m, preset);
  $("#formTitle").scrollIntoView({ behavior: "smooth", block: "start" });
  toast(mid === "km" ? "已填好 KM 參數，按「執行分析」" : `已帶入「${name}」，補齊其他欄位後執行`);
}
function addResult(res) {
  res.uid = "r" + Date.now() + Math.floor(Math.random() * 1000);
  S.results.unshift(res);
  $("#resultCount").textContent = S.results.length;
  renderResultsPage();
}
function renderResult(res, withClose = true) {
  const el = document.createElement("div");
  el.className = "win result-win";
  el.dataset.uid = res.uid;
  const summary = (res.summary || []).length ? `<div class="r-summary">${res.summary.map((s) => `<p>► ${esc(s)}</p>`).join("")}</div>` : "";
  const warns = (res.warnings || []).length ? `<div class="r-warn">${res.warnings.map((s) => `<p>⚠ ${esc(s)}</p>`).join("")}</div>` : "";
  const tables = (res.tables || []).map((t, i) => tableBlock(t, i)).join("");
  const plots = (res.plots || []).map((p, i) => `<div class="r-plot ${p.full ? "full" : ""}" data-plot="${i}" style="${p.height ? `height:${p.height}px` : ""}"></div>`).join("")
    + (res.images || []).map((src) => `<div class="r-img full"><img src="${src}" alt="${esc(res.title)}"></div>`).join("");
  el.innerHTML = `
    <div class="win-title"><span><span class="w-name">${esc(res.title)}</span> <span class="r-time">${esc(res.time)}｜${res.version === "clean" ? "Clean" : "原始"}資料</span></span>
      <span class="win-btns">${withClose ? '<i data-close title="關閉（結果簿仍保留）">×</i>' : '<i data-remove title="從結果簿移除">×</i>'}</span></div>
    <div class="win-body">
      <div class="r-head"><h2 class="r-title">${esc(res.title)}</h2><span class="r-sfx">ドドドド！</span></div>
      <div class="r-params">${esc(res.params_text || "")}</div>
      ${summary}${warns}
      ${res.derived && withClose ? `<div class="btn-row derived-actions">
        ${derivedButtons(res.derived.labels.length)}</div>` : ""}
      ${plots ? `<div class="r-plots">${plots}${(res.plots || []).length ? '<div class="fig-tools" data-figtools></div>' : ""}</div>` : ""}
      ${tables}
    </div>`;
  el.addEventListener("click", (e) => {
    const c = e.target.closest("[data-csv]");
    if (c) { const t = res.tables[+c.dataset.csv]; downloadText(`${(t.title || "table").replace(/[\\/:*?"<>|]/g, "_")}.csv`, tableToCSV(t), "text/csv"); }
    if (e.target.closest("[data-close]")) el.remove();
    if (e.target.closest("[data-remove]") && confirm(`從結果簿移除「${res.title}」？`)) {
      S.results = S.results.filter((r) => r !== res);
      $("#resultCount").textContent = S.results.length;
      renderResultsPage();
    }
    const g = e.target.closest("[data-derived-go]");
    if (g && res.derived) gotoWithDerived(g.dataset.derivedGo, res);
  });
  if ((res.plots || []).length) figWire(el, res, withClose);   // 統計分析頁直接展開；結果簿先收起
  requestAnimationFrame(() => {
    $$("[data-plot]", el).forEach((d) => drawFig(d, res.plots[+d.dataset.plot], res));
  });
  return el;
}

// ---------------- ✂ 變數分群 ----------------
S.cutSurv = {};
function fillCutLevels(colId, levelId) {
  const c = currentCols().find((x) => x.name === $(colId).value), lv = (c && c.levels) || [];
  $(levelId).innerHTML = lv.map((v, i) => `<option value="${esc(v)}" ${v === "1" || (!lv.includes("1") && i === lv.length - 1) ? "selected" : ""}>${esc(v)}</option>`).join("");
}
function syncCutForm() {
  const m = $("#cutMethod").value;
  $$("[data-cut-for]").forEach((d) => { d.hidden = !d.dataset.cutFor.split(" ").includes(m); });
}
function renderCutPage() {
  if (!S.ds) return;
  if (S.cutFor !== S.ds.id) { S.cutFor = S.ds.id; S.cutSurv = {}; $("#cutOut").innerHTML = ""; }
  const cols = currentCols(), hint = new Set(S.ds.suggested_protected || []);
  const nums = cols.filter((c) => c.kind === "numeric" && !isDerived(c.name)), bins = cols.filter((c) => c.n_unique === 2 && !isDerived(c.name));
  const ticked = new Set($$("#cutVars input:checked").map((i) => i.value));
  $("#cutVars").innerHTML = nums.map((c) => `<label><input type="checkbox" value="${esc(c.name)}" ${ticked.has(c.name) ? "checked" : ""}> ${esc(c.name)}</label>`).join("")
    || "<span class='tiny'>這份資料沒有尺度變數</span>";
  const fill = (id, list, re) => {   // 保留使用者已選的欄位；第一次選像是時間 / 事件的欄位
    const old = $(id).value, pick = list.find((c) => c.name === old) || list.find((c) => re && re.test(c.name)) || list.find((c) => hint.has(c.name)) || list[0];
    $(id).innerHTML = list.map((c) => `<option value="${esc(c.name)}" ${c === pick ? "selected" : ""}>${esc(c.name)}</option>`).join("");
    return !pick || pick.name !== old;
  };
  fill("#cutTime", nums, /time|month|days|surviv|follow|時間|追蹤|存活|月數|天數/i);
  if (fill("#cutEvent", bins, /death|dead|died|event|status|死亡|事件/i)) fillCutLevels("#cutEvent", "#cutEventLevel");
  if (fill("#cutOutcome", bins, /outcome|response|disease|結果|反應/i)) fillCutLevels("#cutOutcome", "#cutOutcomeLevel");
  $("#cutVersion").textContent = S.version === "clean" ? "清理後資料 (Clean)" : "原始資料";
  const dv = S.ds.derived || [];
  $("#cutList").innerHTML = dv.length ? `<h2 class="sec-title">已建立的分群變數</h2><div class="table-scroll sunken"><table class="grid">
    <thead><tr><th>新變數</th><th>來源</th><th>切分方式</th><th>組別</th><th>拿去分析</th></tr></thead><tbody>${dv.map((d) => `<tr data-cut-row="${esc(d.name)}">
      <td><b>${esc(d.name)}</b></td><td>${esc(d.source)}</td><td>${esc(d.method || "")}</td><td>${d.labels.map(esc).join("<br>")}</td>
      <td><div class="cut-go">${derivedButtons(d.labels.length)}</div></td></tr>`).join("")}</tbody></table></div><div class="tiny">要刪除分群變數，請按頁首「目前資料」裡該變數旁的 ×。</div>` : "";
  syncCutForm();
}
$("#cutMethod").addEventListener("change", syncCutForm);
$("#cutEvent").addEventListener("change", () => fillCutLevels("#cutEvent", "#cutEventLevel"));
$("#cutOutcome").addEventListener("change", () => fillCutLevels("#cutOutcome", "#cutOutcomeLevel"));
$("#cutMore").addEventListener("click", (e) => { e.preventDefault(); go("analysis"); selectMethod("cutpoint"); });
$("#cutList").addEventListener("click", (e) => {
  const b = e.target.closest("[data-derived-go]");
  if (!b) return;
  const name = b.closest("[data-cut-row]").dataset.cutRow;
  gotoWithDerived(b.dataset.derivedGo, { derived: { name }, kmPreset: S.cutSurv[name] });
});
$("#btnCut").addEventListener("click", async () => {
  const method = $("#cutMethod").value, vars = $$("#cutVars input:checked").map((i) => i.value);
  if (!vars.length) { toast("請至少勾選一個尺度變數", true); return; }
  const base = { method, labels: $("#cutLabels").value, minprop: 0.1, n_perm: "1000", add: true };
  if (method === "opt_surv") Object.assign(base, { time: $("#cutTime").value, event: $("#cutEvent").value, event_level: $("#cutEventLevel").value });
  if (method === "opt_binary") Object.assign(base, { outcome: $("#cutOutcome").value, outcome_level: $("#cutOutcomeLevel").value });
  if (method === "opt_surv" && !(base.time && base.event) || method === "opt_binary" && !base.outcome) { toast("這份資料缺少最佳切分值需要的欄位（二元的事件 / 結果，存活另需追蹤時間）", true); return; }
  if (vars.includes(base.time)) { toast(`「${base.time}」是追蹤時間，不能同時拿來找最佳切分值`, true); return; }
  const made = [], failed = [];
  $("#cutOut").innerHTML = "";
  for (const x of vars) {
    const params = Object.assign({ x }, base);
    try {
      const res = await menacing(`${x} 分群中…（${made.length + failed.length + 1}/${vars.length}）`, () => API.post("/api/analyze", { method: "cutpoint", params, version: S.version, dataset_id: S.ds.id }));
      Object.assign(res, { time: new Date().toLocaleString(), version: S.version, dataset: S.ds.name, method: "cutpoint", params, dataset_id: S.ds.id, cleanSeq: S.cleanSeq });
      takeDerived(res, params);
      addResult(res);
      $("#cutOut").appendChild(renderResult(res));
      made.push(res.derived.name);
    } catch (err) { failed.push(`${x}：${err.message}`); }
  }
  $$("#cutVars input").forEach((i) => { i.checked = false; });
  if (failed.length) toast((made.length ? `已建立 ${made.length} 個；` : "") + "分群失敗：" + failed.join("；"), true);
  else toast(`✂ 已建立 ${made.join("、")}`);
});

// ---------------- 第4部「只畫圖」：seaborn 圖形（不做檢定） ----------------
// 上方只選變數；畫出來後和分析結果一樣，所有樣式都在圖的正下方調整
async function loadCharts() {
  try {
    S.charts = await API.get("/api/charts");
    const cats = [];
    for (const c of S.charts) {
      let g = cats.find((x) => x.name === c.category);
      if (!g) { g = { name: c.category, items: [] }; cats.push(g); }
      g.items.push(c);
    }
    $("#chartTree").innerHTML = cats.map((c) => `
      <details class="method-cat ${c.name.startsWith("★") ? "core" : ""}" ${c.name.startsWith("★") ? "open" : ""}><summary>${esc(c.name)} <span class="tiny">(${c.items.length})</span></summary>
        <ul>${c.items.map((m) => `<li><a data-chart="${m.id}">${esc(m.name)}${m.level === "figure" ? ' <span class="fg-tag" title="圖形層級函式：回傳 FacetGrid / PairGrid / JointGrid，以 g.figure 輸出">FIG</span>' : ""}</a></li>`).join("")}</ul></details>`).join("");
  } catch (err) {
    $("#chartTree").innerHTML = `<div class="r-warn">無法載入圖形清單：${esc(err.message)}</div>`;
  }
}
$("#chartTree").addEventListener("click", (e) => {
  const a = e.target.closest("[data-chart]");
  if (a) selectChart(a.dataset.chart);
});
function chartTop(c) {   // 上方表單只放變數（和決定要選哪些變數的選項），其餘留給圖下方的面板
  const cols = c.params.filter(isColParam);
  if (!cols.length) return Object.assign({}, c, { params: c.params.filter((p) => !p.group) });
  const keys = new Set(cols.flatMap((p) => Object.keys(p.show_if || {})));
  return Object.assign({}, c, { params: c.params.filter((p) => isColParam(p) || keys.has(p.name)) });
}
function selectChart(id, preset) {
  const c = chartSpec(id);
  if (!c) return;
  S.chart = c;
  const det = $(`#chartTree [data-chart="${id}"]`).closest("details");
  if (det) det.open = true;
  renderChartForm(c, preset);
}
function renderChartForm(c, preset) {
  S.mode = "chart";
  S.chartTop = chartTop(c);
  showTree("chart");
  markActive();
  $("#formTitle").textContent = `${c.name}.exe`;
  $("#methodDesc").innerHTML = esc(c.description || "") + (c.level === "figure"
    ? `<div class="fg-note">ℹ 圖形層級函式：回傳的是 <code>FacetGrid</code> / <code>PairGrid</code> / <code>JointGrid</code>，不是 <code>ax</code>。本站以 <code>g.figure</code> 取得整張圖輸出（Streamlit 請用 <code>st.pyplot(g.figure)</code>）。</div>` : "")
    + `<div class="cut-hint">🎨 先選變數畫圖，顏色、字體、大小等樣式都在<b>圖的下方</b>調整。</div>`;
  const needsData = c.needs_data !== false;
  $("#formNeedsData").hidden = !(needsData && !S.ds);
  fillForm($("#methodForm"), S.chartTop, preset || collectParams(true));   // 換圖時沿用相同名稱的變數（x / y / hue…）
  $("#runRow").hidden = needsData && !S.ds;
  $("#btnExample").hidden = !(c.example && (!needsData || (S.ds && S.ds.name === "demo_clinical.csv")));
  applyShowIf();
}
async function runChart(preset) {
  const c = S.chart;
  if (!c) return;
  const top = collectParams(), miss = preset ? null : missingParam(S.chartTop, top);
  if (miss) { toast(missText(miss), true); return; }
  const fig = { view: "sns", full: true, sns: { chart: c.id, params: preset || Object.assign(snsCarry(c, S.snsLast, true), top) } };
  const res = { title: c.name, time: new Date().toLocaleString(), version: S.version, dataset: S.ds ? S.ds.name : "", dataset_id: S.ds ? S.ds.id : null,
    cleanSeq: S.cleanSeq, summary: [], warnings: [], tables: [], plots: [fig] };
  try {
    await menacing(`${c.name} 繪製中… ドドドド`, () => snsRender(fig, res));
    showResult(res);
  } catch (err) { toast("繪圖失敗：" + err.message, true); }
}

// ---------------- 第6部 結果簿 ----------------
function renderResultsPage() {
  const out = $("#resultsOut");
  if (!S.results.length) {
    out.innerHTML = `<div class="memo">還沒有任何分析結果。到 <a href="#analysis" data-nav="analysis">第4部</a> 執行分析或畫圖後，結果會自動收進這裡。</div>`;
    return;
  }
  out.innerHTML = "";
  S.results.forEach((r) => out.appendChild(renderResult(r, false)));
}
$("#btnClearResults").addEventListener("click", () => {
  if (!S.results.length || !confirm("確定要清空結果簿？")) return;
  S.results = [];
  $("#resultCount").textContent = "0";
  renderResultsPage();
});
$("#btnExport").addEventListener("click", async () => {
  if (!S.results.length) { toast("結果簿是空的", true); return; }
  await menacing("產生報告中…", async () => {
    let body = "";
    for (const r of S.results) {
      let imgs = "";
      for (const p of r.plots || []) {
        try {   // 匯出的圖就是目前調整後的樣子
          const url = p.view === "sns" ? p.sns.image : await figImage(p, r, "png", 1.5);
          imgs += `<img src="${url}" style="max-width:100%;border:1px solid #999;margin:6px 0">`;
        } catch (e) { /* skip */ }
      }
      for (const src of r.images || []) imgs += `<img src="${src}" style="max-width:100%;border:1px solid #999;margin:6px 0">`;
      const sns = (r.plots || []).filter((p) => p.view === "sns"), code = sns.map((p) => p.sns.code).filter(Boolean).join("\n\n");
      const warns = (r.warnings || []).concat(sns.flatMap((p) => p.sns.warnings || []));
      body += `<section><h2>${esc(r.title)}</h2><p class="meta">${esc(r.time)}｜資料：${esc(r.dataset)}（${r.version === "clean" ? "清理後" : "原始"}）</p>
        ${r.params_text ? `<p class="meta">${esc(r.params_text)}</p>` : ""}
        ${(r.summary || []).map((s) => `<p>► ${esc(s)}</p>`).join("")}
        ${warns.map((s) => `<p class="warn">⚠ ${esc(s)}</p>`).join("")}
        ${imgs}
        ${code ? `<details><summary>Python 程式碼</summary><pre style="background:#111;color:#7CFC00;padding:8px;overflow:auto">${esc(code)}</pre></details>` : ""}
        ${(r.tables || []).map((t) => `<h3>${esc(t.title || "")}</h3>${tableHTML(t)}${t.note ? `<p class="meta">${esc(t.note)}</p>` : ""}`).join("")}
      </section>`;
    }
    const html = `<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>丁—丁 統計報告</title>
      <style>body{font:14px/1.6 "Microsoft JhengHei",sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#111}
      h1{color:#4b0082;border-bottom:4px solid #ff2d95}h2{color:#4b0082;margin-top:32px;border-left:8px solid #ffd400;padding-left:8px}
      table{border-collapse:collapse;width:100%;font-size:12px;margin:6px 0}th,td{border:1px solid #999;padding:3px 6px;text-align:left}
      th{background:#4b0082;color:#fff}td.num{text-align:right;font-family:Consolas,monospace}td.sig{color:#c00;font-weight:bold}
      .meta{color:#666;font-size:12px}.warn{color:#c00}section{page-break-inside:avoid}</style></head>
      <body><h1>丁—丁 Dr. J 研究所 ─ 分析報告</h1><p class="meta">匯出時間：${new Date().toLocaleString()}</p>${body}</body></html>`;
    downloadText(`dingding_report_${Date.now()}.html`, html, "text/html");
  });
});

// ---------------- 第5部 資料檢視 ----------------
async function loadViewer() {
  if (!S.ds) return;
  const ver = $("#viewVersion").value;
  try {
    const d = await API.get(`/api/datasets/${S.ds.id}/rows?version=${ver}&offset=${S.viewOffset}&limit=${S.viewLimit}`);
    $("#viewTable").innerHTML = tableHTML({ columns: ["#", ...d.columns], rows: d.rows.map((r, i) => [d.offset + i + 1, ...r]) }, { markNA: false });
    const end = Math.min(d.offset + d.rows.length, d.total);
    $("#viewPageInfo").textContent = `第 ${d.total ? d.offset + 1 : 0}–${end} 列，共 ${d.total} 列`;
    $("#viewPrev").disabled = d.offset <= 0;
    $("#viewNext").disabled = end >= d.total;
  } catch (err) { toast("讀取失敗：" + err.message, true); }
}
$("#viewVersion").addEventListener("change", () => { S.viewOffset = 0; loadViewer(); });
$("#viewPrev").addEventListener("click", () => { S.viewOffset = Math.max(0, S.viewOffset - S.viewLimit); loadViewer(); });
$("#viewNext").addEventListener("click", () => { S.viewOffset += S.viewLimit; loadViewer(); });
$("#viewDownload").addEventListener("click", () => {
  if (!S.ds) return;
  saveURL(`/api/datasets/${S.ds.id}/download?version=${$("#viewVersion").value}`, "");
});

// ---------------- 啟動 ----------------
async function boot() {
  await Promise.all([loadMethods(), loadCharts()]);
  try {
    const cur = await API.get("/api/current");
    if (cur && cur.dataset) {
      S.version = cur.dataset.has_clean ? "clean" : "raw";
      setDataset(cur.dataset);
      renderUploadResult(cur.dataset);
    }
  } catch (e) { /* 尚無資料 */ }
  if (S.methods.length) selectMethod(S.methods[0].id);
  go(location.hash.slice(1) || "home");
  // ?chart=圖形id：自動填入範例並畫圖（示範用）
  const ch = new URLSearchParams(location.search).get("chart");
  if (ch && chartSpec(ch)) {
    go("analysis");
    const ex = Object.assign({}, chartSpec(ch).example || {});
    selectChart(ch, ex);
    await runChart(ex);
  }
  // ?run=方法id：自動填入範例並執行（示範用）
  const run = new URLSearchParams(location.search).get("run");
  if (run && S.methods.find((m) => m.id === run)) {
    go("analysis");
    selectMethod(run);
    if (S.method.example) renderForm(S.method, S.method.example);
    await runAnalysis();
    // &then=km：再按結果上的「用新變數畫 KM」按鈕並執行（示範 / 測試用）
    const then = new URLSearchParams(location.search).get("then");
    const btn = then && $(`#analysisOut [data-derived-go="${then}"]`);
    if (btn) { btn.click(); await runAnalysis(); }
  }
}
boot();
})();
