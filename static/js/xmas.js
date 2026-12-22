/* 耶誕裝飾：像素耶誕樹＋復古煙火。
   開啟首頁時放一輪（約 15 秒），點耶誕樹可再放一次。過完節要移除：刪掉 index.html 的 #xmas 區塊與本檔的 <script>。 */
(() => {
"use strict";
const box = document.getElementById("xmas");
if (!box) return;

// ---------------- 像素耶誕樹 ----------------
const ART = [
  "..........y..........",
  ".........yyy.........",
  "........yyyyy........",
  ".........yyy.........",
  ".........ygy.........",
  ".........gGg.........",
  "........gGrGg........",
  ".......gGGGGGg.......",
  "......gGbGGGyGg......",
  ".....ssgGGGGGgss.....",
  ".......gGGpGg........",
  "......gGGGGGGGg......",
  ".....gGyGGGGrGGg.....",
  "....gGGGGbGGGGGGg....",
  "...ssgGGGGGGGyGgss...",
  "......gGpGGGGGg......",
  ".....gGGGGGrGGGg.....",
  "....gGGyGGGGGGbGg....",
  "...gGGGGGGpGGGGGGg...",
  "..gGrGGGGGGGGyGGrGg..",
  ".ssssgGGbGGGGGGgssss.",
  ".........ttt.........",
  ".........tTt.........",
  "......RRRRRRRRR......",
  "......RwRRwRRwR......",
];
const COLOR = { y: "#ffd800", g: "#0a5c2a", G: "#12a14b", s: "#fff", r: "#ff2d3d", b: "#35c8ff", p: "#ff5cc8",
  t: "#6b3a12", T: "#9a5a22", R: "#d11a2a", w: "#ffd800" };
let px = "", lamp = 0;
ART.forEach((row, y) => [...row].forEach((c, x) => {
  if (c === ".") return;
  const light = "rbp".includes(c) || (c === "y" && y > 4);
  px += `<rect x="${x}" y="${y}" width="1.03" height="1.03" fill="${COLOR[c]}"${light ? ` class="lamp l${lamp++ % 3}"` : ""}/>`;
}));
const trees = document.querySelectorAll(".xmas-tree");
trees.forEach((el) => { el.innerHTML = `<svg viewBox="0 0 21 25" shape-rendering="crispEdges" aria-hidden="true">${px}</svg>`; });

// ---------------- 復古煙火（低解析度像素） ----------------
const PX = 4, COLORS = ["#ffd800", "#ff2d95", "#35e0ff", "#7dff5a", "#ff8a00", "#ffffff", "#b06bff"];
const pick = (a) => a[Math.floor(Math.random() * a.length)];
let running = false;
function fireworks(ms) {
  if (running) return;
  running = true;
  const cv = document.createElement("canvas");
  cv.className = "fireworks";
  cv.setAttribute("aria-hidden", "true");
  document.body.appendChild(cv);
  const g = cv.getContext("2d");
  const W = cv.width = Math.ceil(innerWidth / PX), H = cv.height = Math.ceil(innerHeight / PX);
  const rockets = [], sparks = [], start = performance.now();
  let next = 0, last = start, volley = 4;   // 一開始先齊放
  const burst = (x, y) => {
    const c = pick(COLORS), c2 = pick(COLORS), n = 90;
    for (let i = 0; i < n; i++) {
      const a = i / n * Math.PI * 2, v = [1, .7, .4][i % 3] * (75 + Math.random() * 25);
      sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1.7, c: i % 2 ? c : c2 });
    }
  };
  const dot = (c, x, y, w, h) => {   // 深色外框，白底上也看得清楚
    g.fillStyle = "rgba(20,0,50,.75)"; g.fillRect((x | 0) - 1, (y | 0) - 1, w + 2, h + 2);
    g.fillStyle = c; g.fillRect(x | 0, y | 0, w, h);
  };
  const frame = (now) => {
    while (volley > 0) burst(W * (volley-- * .22 - .05), H * (.2 + Math.random() * .3));
    const dt = Math.min((now - last) / 1000, .05), t = now - start;
    last = now;
    if (t < ms && t >= next) {
      rockets.push({ x: W * (.08 + Math.random() * .84), y: H, top: H * (.12 + Math.random() * .35), c: pick(COLORS) });
      next = t + 250 + Math.random() * 250;
    }
    g.clearRect(0, 0, W, H);
    for (let i = rockets.length - 1; i >= 0; i--) {
      const r = rockets[i];
      r.y -= H * 1.1 * dt;
      dot(r.c, r.x, r.y, 1, 6);
      if (r.y <= r.top) { burst(r.x, r.y); rockets.splice(i, 1); }
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i];
      s.life -= dt;
      if (s.life <= 0) { sparks.splice(i, 1); continue; }
      s.vx *= 1 - 1.3 * dt; s.vy = s.vy * (1 - 1.3 * dt) + 14 * dt;
      s.x += s.vx * dt; s.y += s.vy * dt;
      if (s.life < .5 && Math.random() < .4) continue;   // 熄滅前閃爍
      const z = s.life > .7 ? 2 : 1; dot(s.c, s.x, s.y, z, z);
    }
    if (t < ms || rockets.length || sparks.length) requestAnimationFrame(frame);
    else { cv.remove(); running = false; }
  };
  requestAnimationFrame(frame);
}
trees.forEach((el) => el.addEventListener("click", () => fireworks(6000)));
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;   // 系統設定減少動畫時不自動播放
if (!calm && /^#?(home)?$/.test(location.hash)) fireworks(15000);
})();
