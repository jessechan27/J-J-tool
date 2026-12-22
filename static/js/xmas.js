/* 耶誕裝飾：像素耶誕樹＋擬真煙火。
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
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;   // 系統設定減少動畫時：不閃燈、不自動放煙火
const trees = document.querySelectorAll(".xmas-tree");
// 每棵樹是一張 21×25 的小畫布再放大；燈泡若各自用 CSS 動畫，會讓整個網頁變慢
const pens = [...trees].map((el) => {
  const c = document.createElement("canvas");
  c.width = 21; c.height = 25;
  c.setAttribute("aria-hidden", "true");
  el.appendChild(c);
  return c.getContext("2d");
});
const lamps = [];
ART.forEach((row, y) => [...row].forEach((c, x) => {
  if (c === ".") return;
  pens.forEach((g) => { g.fillStyle = COLOR[c]; g.fillRect(x, y, 1, 1); });
  if ("rbp".includes(c) || (c === "y" && y > 4)) lamps.push([x, y, COLOR[c]]);
}));
let tick = 0;
if (!calm) setInterval(() => {
  if (document.hidden) return;
  tick++;
  lamps.forEach(([x, y, c], i) => pens.forEach((g) => { g.fillStyle = (i + tick) % 3 ? c : "#0a5c2a"; g.fillRect(x, y, 1, 1); }));
}, 500);

// ---------------- 擬真煙火 ----------------
// 畫布在所有方塊「後面」，只在頁首與兩側的夜空看得到，不會遮到任務／繳交；下緣止於「最新消息」上方。
const HUES = [[45, 100, 65], [350, 100, 62], [205, 100, 65], [130, 85, 60], [285, 95, 70], [22, 100, 60], [0, 0, 95]];
const rand = (a, b) => a + Math.random() * (b - a);
const hsl = (c, a, l = c[2]) => `hsla(${c[0]},${c[1]}%,${l}%,${a})`;
let running = false;
function fireworks(ms) {
  const news = document.getElementById("newsBox");
  if (running || !news || !news.offsetParent) return;
  running = true;
  const limit = () => Math.round(news.getBoundingClientRect().top + scrollY) - 10;
  const cv = document.createElement("canvas");
  cv.className = "fireworks";
  cv.setAttribute("aria-hidden", "true");
  const W = cv.width = document.documentElement.clientWidth, H = cv.height = limit();
  cv.style.height = H + "px";
  document.body.appendChild(cv);
  requestAnimationFrame(() => cv.classList.add("on"));
  const g = cv.getContext("2d");
  const rockets = [], sparks = [], flashes = [], start = performance.now();
  let next = 0, last = start;

  const box = document.querySelector(".layout").getBoundingClientRect();
  const side = box.left + 16, head = document.querySelector(".masthead").offsetHeight;
  const launch = () => {
    const bottom = Math.min(scrollY + innerHeight, H);          // 從目前看得到的範圍底部升空
    const sky = scrollY < head * .6, wide = side > 50;
    let x, ty;
    if (sky && (!wide || Math.random() < .55)) { x = W * rand(.08, .92); ty = rand(.25, .75) * head; }   // 頁首
    else {                                                       // 左右兩側
      x = Math.random() < .5 ? rand(.2, .9) * side : W - rand(.2, .9) * side;
      ty = scrollY + (bottom - scrollY) * rand(.15, .6);
    }
    const y = bottom;
    if (y - ty < 60) return;
    rockets.push({ x, y, vx: rand(-12, 12), vy: -Math.sqrt(2 * 420 * (y - ty)), c: HUES[Math.floor(rand(0, HUES.length))] });
  };
  const burst = (x, y, c) => {
    const kind = Math.random(), willow = kind < .25, ring = kind > .85;
    const c2 = Math.random() < .5 ? c : HUES[Math.floor(rand(0, HUES.length))];
    const n = ring ? 70 : 170, power = rand(270, 400);
    flashes.push({ x, y, life: 1, c });
    for (let i = 0; i < n; i++) {
      const a = rand(0, Math.PI * 2), z = rand(-1, 1);       // 球面均勻分布，投影後中間密、外圈亮
      const v = power * (ring ? 1 : Math.sqrt(1 - z * z)) * rand(.88, 1.05);
      const life = willow ? rand(1.8, 2.8) : rand(1.1, 1.9);
      sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v * (ring ? .45 : 1), life, max: life,
        c: willow ? HUES[0] : i % 3 ? c : c2, drag: willow ? 1.7 : 2.1, w: rand(1.2, 2.4), tw: Math.random() < .35 });
    }
  };
  const line = (x0, y0, x1, y1, w, style) => {
    g.strokeStyle = style; g.lineWidth = w; g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
  };
  const frame = (now) => {
    const all = Math.min((now - last) / 1000, .6), t = now - start, live = t < ms;
    last = now;
    if (live && t >= next) {
      const k = t > ms - 2200 ? 2 : Math.random() < .3 ? 2 : 1;    // 最後加碼齊放
      for (let i = 0; i < k; i++) launch();
      next = t + (t > ms - 2200 ? rand(180, 320) : rand(380, 800));
    }
    const steps = Math.max(1, Math.ceil(all / .034));      // 電腦較慢、格數低時分段補算，速度才不會變慢
    for (let i = 0; i < steps; i++) step(all / steps);
    if (live || rockets.length || sparks.length) { requestAnimationFrame(frame); return; }
    cv.classList.remove("on");
    setTimeout(() => { cv.remove(); running = false; }, 600);
  };
  const step = (dt) => {
    g.globalCompositeOperation = "destination-out";     // 舊畫面逐漸淡出，形成拖尾
    g.fillStyle = `rgba(0,0,0,${1 - Math.exp(-dt * 7)})`;
    g.fillRect(0, 0, W, H);
    g.globalCompositeOperation = "lighter";
    g.lineCap = "round";
    for (let i = rockets.length - 1; i >= 0; i--) {
      const r = rockets[i], x = r.x, y = r.y;
      r.vy += 420 * dt; r.x += r.vx * dt; r.y += r.vy * dt;
      line(x, y, r.x, r.y, 2.5, "rgba(255,225,160,.95)");
      if (Math.random() < .7) sparks.push({ x: r.x, y: r.y, vx: rand(-18, 18), vy: rand(20, 70), life: .45, max: .45, c: HUES[5], drag: 1, w: 1, tw: true });
      if (r.vy > -45) { burst(r.x, r.y, r.c); rockets.splice(i, 1); }
    }
    for (let i = flashes.length - 1; i >= 0; i--) {
      const f = flashes[i], R = 190;
      const gr = g.createRadialGradient(f.x, f.y, 0, f.x, f.y, R);
      gr.addColorStop(0, `rgba(255,255,255,${.3 * f.life})`); gr.addColorStop(.25, hsl(f.c, .1 * f.life)); gr.addColorStop(1, hsl(f.c, 0));
      g.fillStyle = gr; g.fillRect(f.x - R, f.y - R, R * 2, R * 2);
      if ((f.life -= dt * 5) <= 0) flashes.splice(i, 1);
    }
    for (let i = sparks.length - 1; i >= 0; i--) {
      const s = sparks[i], x = s.x, y = s.y, k = Math.exp(-s.drag * dt);
      s.life -= dt;
      if (s.life <= 0) { sparks.splice(i, 1); continue; }
      s.vx *= k; s.vy = s.vy * k + 95 * dt;
      s.x += s.vx * dt; s.y += s.vy * dt;
      const p = s.life / s.max;
      if (s.tw && p < .45 && Math.random() < .55) continue;        // 熄滅前閃爍
      line(x, y, s.x, s.y, s.w * (.5 + p * .7), hsl(s.c, Math.min(1, p * 1.6), p > .82 ? 92 : s.c[2]));
    }
  };
  for (let i = 0; i < 3; i++) launch();
  requestAnimationFrame(frame);
}
trees.forEach((el) => el.addEventListener("click", () => fireworks(7000)));
if (!calm && /^#?(home)?$/.test(location.hash)) setTimeout(() => fireworks(15000), 600);
})();
