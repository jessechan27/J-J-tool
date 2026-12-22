/* 瀏覽器內計算引擎（只用於打包後的單一 index.html）。
   以 Web Worker 執行 Pyodide，提供和 fetch() 相同介面的 DINGDING_ENGINE.fetch。
   使用者資料只留在這個分頁；網路只用來下載引擎與字型。 */
(() => {
"use strict";
const B = window.DINGDING_BUNDLE;
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/";

function workerMain() {
  const NPM = "https://cdn.jsdelivr.net/npm/@expo-google-fonts/";
  const FONTS = {   // 別名 → [一般, 粗體]
    "Microsoft JhengHei": ["noto-sans-tc@0.4.4/400Regular/NotoSansTC_400Regular.ttf", "noto-sans-tc@0.4.4/700Bold/NotoSansTC_700Bold.ttf"],
    "Arial": ["arimo@0.4.3/400Regular/Arimo_400Regular.ttf", "arimo@0.4.3/700Bold/Arimo_700Bold.ttf"],
    "Times New Roman": ["tinos@0.4.2/400Regular/Tinos_400Regular.ttf", "tinos@0.4.2/700Bold/Tinos_700Bold.ttf"],
    "Calibri": ["carlito@0.4.1/400Regular/Carlito_400Regular.ttf", "carlito@0.4.1/700Bold/Carlito_700Bold.ttf"],
    "DFKai-SB": ["lxgw-wenkai-tc@0.4.3/400Regular/LXGWWenKaiTC_400Regular.ttf", "lxgw-wenkai-tc@0.4.3/700Bold/LXGWWenKaiTC_700Bold.ttf"],
  };
  const NEED = {
    auto: ["Microsoft JhengHei"], arial: ["Arial", "Microsoft JhengHei"], helvetica: ["Arial", "Microsoft JhengHei"],
    times: ["Times New Roman", "Microsoft JhengHei"], times_kai: ["Times New Roman", "DFKai-SB"],
    calibri: ["Calibri", "Microsoft JhengHei"], kai: ["DFKai-SB"],
  };
  const PKGS = ["pandas", "scipy", "statsmodels", "scikit-learn", "matplotlib", "pillow", "autograd", "wrapt", "narwhals", "typing-extensions", "xlrd"];
  const say = (text) => postMessage({ status: text });
  const loaded = new Set();
  let py = null, mod = null;

  async function init(base, zip) {
    say("下載 Python 核心…");
    importScripts(base + "pyodide.js");
    py = await loadPyodide({ indexURL: base });
    let done = 0;
    const errors = [];
    await py.loadPackage(PKGS, {
      messageCallback: (m) => { if (/^(Loading|Loaded) /.test(m)) say(`下載統計套件…（${++done}）`); },
      errorCallback: (m) => errors.push(m),
    });
    const have = new Set(Object.keys(py.loadedPackages).map((n) => n.toLowerCase()));
    const miss = PKGS.filter((p) => !have.has(p));
    if (miss.length) throw new Error("套件下載失敗：" + miss.join("、") + " " + errors.join(" "));
    say("啟動計算引擎…");
    py.FS.mkdirTree("/app");
    py.unpackArchive(zip, "zip", { extractDir: "/app" });
    py.runPython("import sys, warnings; sys.path.insert(0, '/app'); warnings.filterwarnings('ignore')");
    mod = py.pyimport("server.browser");
  }
  async function fonts(body) {
    const p = (JSON.parse(body || "{}").params) || {};
    const jobs = [];
    for (const name of NEED[p.font] || NEED.auto) {
      for (const b of p.title || p.label_bold ? [0, 1] : [0]) {
        const file = FONTS[name][b];
        if (!loaded.has(file)) jobs.push([name, b, file]);
      }
    }
    if (!jobs.length) return;
    say("下載圖表字型（僅第一次）…");
    await Promise.all(jobs.map(async ([name, b, file]) => {
      const r = await fetch(NPM + file);
      if (!r.ok) throw new Error("字型下載失敗（" + r.status + "）");
      const path = "/tmp/" + file.split("/").pop();
      py.FS.writeFile(path, new Uint8Array(await r.arrayBuffer()));
      mod.add_font(path, name, !!b);
      loaded.add(file);
    }));
  }
  async function run(m) {
    if (/^\/api\/chart(\/download)?$/.test(m.url)) {
      try { await fonts(m.body); }
      catch (e) { throw new Error("圖表字型下載失敗，請確認網路連線後再試一次"); }
      finally { say(""); }
    }
    const buf = m.content ? py.toPy(m.content) : null;
    const content = buf ? buf.tobytes() : py.runPython("b''");
    let r = null;
    try {
      r = mod.dispatch(m.method, m.url, m.body || "", m.filename || "", content);
      const [status, type, disposition] = [r.get(0), r.get(1), r.get(2)];
      const d = r.get(3), view = d.getBuffer("u8"), data = view.data.slice();
      view.release(); d.destroy();
      return { status, type, disposition, data };
    } finally { if (r) r.destroy(); if (buf) buf.destroy(); }
  }
  let queue = null;
  onmessage = (e) => {
    const m = e.data;
    if (m.init) {
      queue = init(m.init, m.zip).then(() => postMessage({ ready: true }),
        (err) => postMessage({ fatal: String((err && err.message) || err) }));
      return;
    }
    queue = queue.then(() => run(m)).then(
      (r) => postMessage({ id: m.id, r }, [r.data.buffer]),
      (err) => postMessage({ id: m.id, error: String((err && err.message) || err) }));
  };
}

// ---------------- 狀態列 ----------------
const bar = document.createElement("div");
bar.id = "engineStatus";
bar.setAttribute("role", "status");
bar.style.cssText = "position:fixed;left:10px;bottom:10px;z-index:100000;max-width:min(460px,92vw);padding:8px 12px;background:#fff8c6;color:#111;"
  + "border:3px outset #ddd;font:14px/1.5 'Microsoft JhengHei',sans-serif;box-shadow:3px 3px 0 rgba(0,0,0,.4)";
bar.hidden = true;
document.body.appendChild(bar);
let hideTimer = null;
function show(text, ms) {
  clearTimeout(hideTimer);
  bar.textContent = text;
  bar.hidden = !text;
  if (ms) hideTimer = setTimeout(() => { bar.hidden = true; }, ms);
}

// ---------------- 與 Worker 溝通 ----------------
let ready = false, fatal = null, seq = 0, worker = null;
const pending = new Map();
function die(msg) {
  fatal = "計算引擎無法啟動。第一次使用需要網路下載引擎，請確認網路連線後重新整理本頁。（" + String(msg).trim().split("\n").pop() + "）";
  show("⚠ " + fatal);
  for (const p of pending.values()) p.reject(new Error(fatal));
  pending.clear();
}
const bytes = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
try {
  worker = new Worker(URL.createObjectURL(new Blob([`(${workerMain})()`], { type: "text/javascript" })));
  worker.onerror = (e) => { e.preventDefault(); die(e.message || "Worker 錯誤"); };
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.status !== undefined) { show(m.status && (ready ? "⏳ " + m.status : "⏳ 計算引擎準備中：" + m.status + " 可以先瀏覽網站或選檔。")); return; }
    if (m.ready) { ready = true; show("✔ 計算引擎已就緒，資料只在你的電腦上計算。", 4000); return; }
    if (m.fatal) { die(m.fatal); return; }
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.error) { p.reject(new Error(m.error)); return; }
    const headers = { "Content-Type": m.r.type };
    if (m.r.disposition) headers["Content-Disposition"] = m.r.disposition;
    p.resolve(new Response(m.r.data, { status: m.r.status, headers }));
  };
  const zip = bytes(B.zip);
  B.zip = null;
  worker.postMessage({ init: PYODIDE, zip }, [zip.buffer]);
} catch (e) { die(e.message); }

const json = (o) => new Response(JSON.stringify(o), { headers: { "Content-Type": "application/json" } });
async function engineFetch(url, opts = {}) {
  // 清單在打包時就產生好，引擎還在下載時畫面也能操作
  if (url === "/api/methods") return json(B.methods);
  if (url === "/api/charts") return json(B.charts);
  if (url === "/api/current" && !ready) return json({ dataset: null });
  const msg = { id: ++seq, method: opts.method || "GET", url };
  if (opts.body instanceof FormData) {
    const f = opts.body.get("file");
    msg.filename = f.name;
    msg.content = new Uint8Array(await f.arrayBuffer());
  } else if (opts.body) msg.body = opts.body;
  if (fatal) throw new Error(fatal);
  return new Promise((resolve, reject) => {
    pending.set(msg.id, { resolve, reject });
    worker.postMessage(msg, msg.content ? [msg.content.buffer] : []);
  });
}

// 下載連結（<a href="/api/…">）沒有伺服器可連，改由引擎產生檔案
document.addEventListener("click", async (e) => {
  const a = e.target.closest && e.target.closest('a[href^="/api/"]');
  if (!a) return;
  e.preventDefault();
  try {
    const r = await engineFetch(a.getAttribute("href"));
    if (!r.ok) throw new Error((await r.json()).detail);
    const name = decodeURIComponent((r.headers.get("Content-Disposition") || "").split("UTF-8''")[1] || "download");
    const url = URL.createObjectURL(await r.blob());
    const d = document.createElement("a");
    d.href = url; d.download = name;
    document.body.appendChild(d); d.click(); d.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (err) { show("⚠ 下載失敗：" + err.message, 7000); }
});

window.DINGDING_ENGINE = { fetch: engineFetch };
})();
