"""Generate the retro 丁—丁 logo (static/img/logo.svg) and favicon.

The glyphs are drawn as vector paths, so the logo looks the same without any installed font.
Run: python tools/make_logo.py
"""
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, "static", "img")

DING = "M6 10 H94 V30 H59 V82 L51 94 L28 87 L31 76 L41 78 V30 H6 Z"
GO = "M15 18 H86 V90 H15 V77 H72 V31 H15 Z M80 0 L88 -2 L95 13 L87 15 Z M93 -3 L101 -5 L108 10 L100 12 Z"


def star(cx, cy, ro, ri, n, rot=0.0):
    pts = []
    for i in range(2 * n):
        r = ro if i % 2 == 0 else ri
        a = math.pi * i / n + rot
        pts.append(f"{cx + r * math.cos(a):.1f},{cy + r * math.sin(a):.1f}")
    return " ".join(pts)


def spark(x, y, s):
    q = s * 0.25
    return (f'<path d="M{x} {y - s} L{x + q} {y - q} L{x + s} {y} L{x + q} {y + q} L{x} {y + s} '
            f'L{x - q} {y + q} L{x - s} {y} L{x - q} {y - q} Z" fill="#fff" stroke="#000" stroke-width="2"/>')


def go_mark(tx, ty, rot, sc):
    return (f'<g transform="translate({tx} {ty}) rotate({rot}) scale({sc})">'
            f'<use xlink:href="#go" href="#go" fill="#000" transform="translate(6 6)"/>'
            f'<use xlink:href="#go" href="#go" fill="#8a2be2" stroke="#fff" stroke-width="5" '
            f'stroke-linejoin="round" paint-order="stroke"/></g>')


def use(extra):
    return f'<use xlink:href="#word" href="#word" {extra}/>'


def build_logo():
    burst = star(360, 118, 175, 120, 22, 0.1)
    burst2 = star(360, 118, 150, 105, 22, 0.25)
    extrude = "".join(use(f'transform="translate({d} {d})" fill="#24003d"') for d in range(2, 15, 2))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 720 270" role="img" aria-label="丁—丁 BIOSTAT LAB">
<defs>
  <linearGradient id="chrome" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#fffbe0"/><stop offset=".46" stop-color="#ffe14d"/>
    <stop offset=".5" stop-color="#ff8a00"/><stop offset="1" stop-color="#ff2d95"/>
  </linearGradient>
  <linearGradient id="ribbon" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#00e5d4"/><stop offset=".5" stop-color="#b8fcff"/><stop offset="1" stop-color="#00e5d4"/>
  </linearGradient>
  <pattern id="dots" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
    <circle cx="3.5" cy="3.5" r="1.4" fill="#7a00a8"/>
  </pattern>
  <g id="word">
    <path transform="translate(60 22) scale(1.9)" d="{DING}"/>
    <rect transform="translate(270 22) scale(1.9)" x="4" y="42" width="88" height="17"/>
    <path transform="translate(470 22) scale(1.9)" d="{DING}"/>
  </g>
  <path id="go" d="{GO}"/>
</defs>
<polygon points="{burst}" fill="#ff2d95" stroke="#000" stroke-width="4"/>
<polygon points="{burst2}" fill="url(#dots)" opacity=".55"/>
<g transform="translate(26 0) skewX(-9)">
  {extrude}
  {use('transform="translate(14 14)" fill="none" stroke="#000" stroke-width="4" stroke-linejoin="round"')}
  {use('fill="none" stroke="#000" stroke-width="5" stroke-linejoin="round"')}
  {use('fill="url(#chrome)"')}
  {use('fill="url(#dots)" opacity=".22"')}
  {use('fill="none" stroke="#fff" stroke-width=".9" opacity=".85" transform="translate(-2 -2)"')}
</g>
{go_mark(628, 18, 12, .62)}
{go_mark(16, 150, -14, .5)}
<g transform="translate(40 198) skewX(-14)">
  <rect x="6" y="6" width="560" height="50" fill="#000"/>
  <rect x="0" y="0" width="560" height="50" fill="url(#ribbon)" stroke="#000" stroke-width="4"/>
  <text x="280" y="35" text-anchor="middle" font-family="Arial Black, Impact, Microsoft JhengHei, sans-serif" font-weight="900" font-size="26" letter-spacing="3" fill="#24003d">BIOSTAT LAB ★ Dr. J 研究所</text>
</g>
{spark(48, 40, 16)}{spark(700, 205, 13)}{spark(612, 150, 9)}{spark(250, 14, 8)}
</svg>
'''


def build_favicon():
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="6" fill="#4b0082"/>'
            f'<path transform="translate(9 9) scale(.46)" d="{DING}" fill="#000" stroke="#000" stroke-width="8" stroke-linejoin="round"/>'
            f'<path transform="translate(7 7) scale(.46)" d="{DING}" fill="#ffd400" stroke="#000" stroke-width="6" stroke-linejoin="round"/></svg>')


if __name__ == "__main__":
    os.makedirs(IMG, exist_ok=True)
    with open(os.path.join(IMG, "logo.svg"), "w", encoding="utf-8") as f:
        f.write(build_logo())
    with open(os.path.join(IMG, "favicon.svg"), "w", encoding="utf-8") as f:
        f.write(build_favicon())
    print("logo.svg + favicon.svg written to", IMG)
