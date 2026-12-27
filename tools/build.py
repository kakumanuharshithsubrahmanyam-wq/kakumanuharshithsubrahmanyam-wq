#!/usr/bin/env python3
"""Build the animated GitHub profile SVGs in assets/{dark,light}/.

GitHub READMEs can't run JavaScript, so every bit of motion is CSS keyframes
or SMIL inside the SVGs (GitHub plays both in <img> tags). Fonts are embedded
as base64 because GitHub's image proxy blocks external requests. Text is
measured with fontTools so per-letter animation and marquees line up exactly.

Each section is built four times: desktop and mobile (name-m.svg, 600 px wide
with larger type), each in a dark and a light palette. README.md picks one with
<picture> sources keyed on screen width and prefers-color-scheme.

Live numbers and the latest pushed repos come from the GitHub GraphQL API when
GITHUB_TOKEN/GH_TOKEN is set (the workflow passes one); cached in assets/stats.json.

    pip install fonttools
    GITHUB_TOKEN=... python tools/build.py

Icons: Lucide (ISC). Fonts: Unbounded, Geist, Geist Mono, Instrument Serif (SIL OFL 1.1).
"""

from __future__ import annotations

import base64
import codecs
import datetime as dt
import json
import math
import os
import re
import struct
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
TOOLS = Path(__file__).resolve().parent
LOGIN = os.environ.get("PROFILE_LOGIN", "kakumanuharshithsubrahmanyam-wq")

# ------------------------------------------------------------------ themes
THEMES = {
    "dark": dict(
        BG="#07070B", PANEL="#0E0E16", EDGE="rgba(255,255,255,0.08)", EDGE2="rgba(255,255,255,0.18)",
        TEXT="#F4F4F5", MUTED="#8B8B9E", FAINT="#ffffff", CODE_BG="#0a0a12",
        LIME="#D4FF3A", LIME_FILL="#D4FF3A", INK="#07070B", VIOLET="#8B5CF6", CYAN="#22D3EE", PINK="#FF4D8D",
        DISC1="#8B5CF6", DISC2="#2a1a5e", DISC3="#0d0d1a", GLOW=1.0, BAND2="#15151F", GRID=0.28,
    ),
    "light": dict(
        BG="#F6F5EF", PANEL="#FFFFFF", EDGE="rgba(10,10,20,0.10)", EDGE2="rgba(10,10,20,0.22)",
        TEXT="#0B0B12", MUTED="#55556A", FAINT="#000000", CODE_BG="#F3F2EA",
        LIME="#4D7C0F", LIME_FILL="#D4FF3A", INK="#0B0B12", VIOLET="#6D28D9", CYAN="#0E7490", PINK="#DB2777",
        DISC1="#A78BFA", DISC2="#C4B5FD", DISC3="#EDE9FE", GLOW=0.5, BAND2="#0B0B12", GRID=0.22,
    ),
}
THEME = "dark"
globals().update(THEMES["dark"])


def use_theme(name: str) -> None:
    global THEME
    THEME = name
    globals().update(THEMES[name])


def C(key: str) -> str:
    """Resolve a palette key at call time (for data defined at import time)."""
    return globals()[key]


# ------------------------------------------------------------------ fonts
class Font:
    def __init__(self, family: str, file: str, weight: int = 400, style: str = "normal"):
        self.family, self.weight, self.style = family, weight, style
        path = TOOLS / "fonts" / file
        tt = TTFont(path)
        self.upm = tt["head"].unitsPerEm
        self.cmap = tt.getBestCmap()
        self.hmtx = tt["hmtx"].metrics
        self.data = base64.b64encode(path.read_bytes()).decode("ascii")

    def width(self, text: str, size: float, spacing: float = 0.0) -> float:
        adv = 0
        for ch in text:
            g = self.cmap.get(ord(ch))
            adv += self.hmtx[g][0] if g else self.upm * 0.6
        return adv / self.upm * size + spacing * len(text)

    def fit(self, text: str, max_w: float, start: float, spacing: float = 0.0) -> float:
        size = start
        while self.width(text, size, spacing) > max_w and size > 6:
            size -= 1
        return size

    def face(self) -> str:
        return (f"@font-face{{font-family:'{self.family}';font-weight:{self.weight};font-style:{self.style};"
                f"src:url(data:font/woff;base64,{self.data}) format('woff')}}")

    def attrs(self, size: float, fill: str | None = None, spacing: float = 0.0, extra: str = "") -> str:
        fill = TEXT if fill is None else fill
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        st = ' font-style="italic"' if self.style == "italic" else ""
        return (f'font-family="\'{self.family}\', ui-sans-serif, system-ui, sans-serif" font-weight="{self.weight}"{st} '
                f'font-size="{size}" fill="{fill}"{ls} {extra}').strip()


DISPLAY = Font("Unbounded", "Unbounded-800.woff", 800)
DISPLAY_M = Font("Unbounded", "Unbounded-500.woff", 500)
SANS = Font("Geist", "Geist-400.woff", 400)
SANS_B = Font("Geist", "Geist-600.woff", 600)
MONO = Font("Geist Mono", "GeistMono-400.woff", 400)
SERIF = Font("Instrument Serif", "InstrumentSerif-Italic.woff", 400, "italic")


def wrap(text: str, font: Font, size: float, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if font.width(trial, size) > max_w and cur:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


# ------------------------------------------------------------------ motion
# Base styles always show the finished frame; animations only add an entrance
# or a loop, so a renderer without CSS animation still shows everything.
MOTION = """
.rise{animation:rise .9s cubic-bezier(.2,.8,.2,1) both}
@keyframes rise{from{opacity:0;transform:translateY(18px)}to{opacity:1;transform:none}}
.fade{animation:fade 1.1s ease both}
@keyframes fade{from{opacity:0}to{opacity:1}}
.pop{transform-box:fill-box;transform-origin:center;animation:pop .7s cubic-bezier(.3,1.5,.5,1) both}
@keyframes pop{from{opacity:0;transform:scale(.6)}to{opacity:1;transform:none}}
.grow{transform-box:fill-box;transform-origin:left center;animation:grow 1.2s cubic-bezier(.7,0,.2,1) both}
@keyframes grow{from{transform:scaleX(0)}to{transform:none}}
.draw{stroke-dasharray:1;animation:draw 2s cubic-bezier(.65,0,.25,1) both}
@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}
.pulse{animation:pulse 1.8s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.25}}
.spin{transform-box:fill-box;transform-origin:center;animation:spin 30s linear infinite}
.spin-r{transform-box:fill-box;transform-origin:center;animation:spin 40s linear infinite reverse}
@keyframes spin{to{transform:rotate(360deg)}}
.d1{animation:d1 16s ease-in-out infinite alternate}
.d2{animation:d2 19s ease-in-out infinite alternate}
.d3{animation:d3 13s ease-in-out infinite alternate}
@keyframes d1{to{transform:translate(-220px,90px)}}
@keyframes d2{to{transform:translate(260px,-80px)}}
@keyframes d3{to{transform:translate(-140px,-120px)}}
.run{stroke-dasharray:.14 .86;animation:run 6s linear infinite}
@keyframes run{to{stroke-dashoffset:-1}}
.letter{transform-box:fill-box;animation:drop .9s cubic-bezier(.2,.9,.2,1) both,wave 7s ease-in-out infinite}
@keyframes drop{from{transform:translateY(130px)}to{transform:none}}
@keyframes wave{0%,86%,100%{transform:none}90%{transform:translateY(-12px)}94%{transform:translateY(2px)}}
.ping{transform-box:fill-box;transform-origin:center;animation:ping 1.8s ease-out infinite}
@keyframes ping{from{transform:scale(1);opacity:1}to{transform:scale(4);opacity:0}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
"""


def style(*fs: Font, extra: str = "") -> str:
    return f"<style>{''.join(f.face() for f in fs)}{MOTION}{extra}</style>"


def dl(sec: float) -> str:
    return f'style="animation-delay:{sec:.2f}s"'


def out_name(name: str, mobile: bool = False) -> str:
    return f"{THEME}/{name}{'-m' if mobile else ''}.svg"


def write(rel: str, svg: str) -> None:
    path = ASSETS / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    svg = re.sub(r"\n\s*\n", "\n", svg)
    path.write_text(svg)
    print(f"wrote assets/{rel} ({len(svg) // 1024} KB)")


def svg_open(w: int, h: float, label: str, comment: str = "") -> str:
    note = f"<!--\n{comment}\n-->\n" if comment else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h:.0f}" '
            f'viewBox="0 0 {w} {h:.0f}" role="img" aria-label="{escape(label)}">\n{note}<title>{escape(label)}</title>')


def icon(name: str, x: float, y: float, size: float, color: str, sw: float = 2, cls: str = "", delay: float = 0) -> str:
    raw = (TOOLS / "icons" / f"{name}.svg").read_text()
    inner = raw[raw.index(">", raw.index("<svg")) + 1: raw.rindex("</svg>")]
    inner = re.sub(r"<!--.*?-->", "", inner, flags=re.S).strip()
    if cls:
        inner = re.sub(r"<(path|line|polyline|circle|rect|polygon)\b", rf'<\1 pathLength="1" class="{cls}" {dl(delay)}', inner)
    return (f'<g transform="translate({x:.1f} {y:.1f}) scale({size / 24:.3f})" fill="none" stroke="{color}" '
            f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{inner}</g>')


def sparkle(cx: float, cy: float, r: float, fill: str) -> str:
    """Four-point star separator (the fonts have no ✦ glyph)."""
    k = r * 0.28
    return (f'<path d="M{cx:.1f} {cy - r:.1f}Q{cx + k:.1f} {cy - k:.1f} {cx + r:.1f} {cy:.1f}Q{cx + k:.1f} {cy + k:.1f} {cx:.1f} {cy + r:.1f}'
            f'Q{cx - k:.1f} {cy + k:.1f} {cx - r:.1f} {cy:.1f}Q{cx - k:.1f} {cy - k:.1f} {cx:.1f} {cy - r:.1f}Z" fill="{fill}"/>')


def aurora(spots: list[tuple[float, float, float, str, str, float]]) -> str:
    blobs = "".join(f'<circle class="{cls}" cx="{cx}" cy="{cy}" r="{r}" fill="{c}" opacity="{o * GLOW:.2f}"/>' for cx, cy, r, c, cls, o in spots)
    return (f'<filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="80"/></filter>'
            f'<g filter="url(#blur)">{blobs}</g>')


def dots_pattern() -> str:
    return f'<pattern id="dots" width="10" height="10" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.1" fill="{FAINT}" opacity=".08"/></pattern>'


def grid_floor(w: int, top: float, bottom: float, color: str, opacity: float, spacing: float = 120) -> str:
    vp_y = top - 70
    cx = w / 2
    t = (top - vp_y) / (bottom - vp_y)
    verts = "".join(f"M{cx + i * spacing * t:.1f} {top}L{cx + i * spacing:.1f} {bottom}" for i in range(-14, 15))
    step = 26
    horiz = "".join(f'<path d="M0 {top + k * step}H{w}"/>' for k in range(-1, int((bottom - top) / step) + 2))
    return f'''<defs>
  <linearGradient id="floorFade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity="1"/></linearGradient>
  <mask id="floorMask"><rect x="0" y="{top}" width="{w}" height="{bottom - top}" fill="url(#floorFade)"/></mask>
  <clipPath id="floorClip"><rect x="0" y="{top}" width="{w}" height="{bottom - top}"/></clipPath>
</defs>
<g mask="url(#floorMask)" clip-path="url(#floorClip)" stroke="{color}" stroke-opacity="{opacity}" stroke-width="1" fill="none">
  <path d="{verts}"/>
  <g class="floor">{horiz}</g>
</g>
<style>.floor{{animation:floor 1.4s linear infinite}}@keyframes floor{{to{{transform:translateY({step}px)}}}}</style>'''


def png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def ago(iso: str, today: dt.date) -> str:
    d = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).date()
    n = (today - d).days
    if n <= 0:
        return "pushed today"
    if n == 1:
        return "pushed yesterday"
    if n < 30:
        return f"pushed {n} days ago"
    m = n // 30
    return f"pushed {m} month{'s' if m > 1 else ''} ago"


# ------------------------------------------------------------------ hidden flag
# A small recon challenge for people who read the SVG source.
FLAG_1 = "flag{s0urc3_c0d3_"
FLAG_2 = "1s_th3_r34l_pr0f1l3}"
HERO_NOTE = (" Recon is step one. You opened the source, nice.\n"
             f" Part 1/2 (base64): {base64.b64encode(FLAG_1.encode()).decode()}\n"
             " Part 2/2 is hidden where the story ends.")
FOOTER_NOTE = (f" Part 2/2 (rot13): {codecs.encode(FLAG_2, 'rot13')}\n"
               " Put both parts together and send me the flag on LinkedIn.")


# ------------------------------------------------------------------ live stats
STATS = ASSETS / "stats.json"
QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    allRepos: repositories(privacy: PUBLIC) { totalCount }
    owned: repositories(privacy: PUBLIC, ownerAffiliations: OWNER, isFork: false, first: 100) {
      nodes { stargazerCount languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } } }
    }
    recent: repositories(privacy: PUBLIC, ownerAffiliations: OWNER, isFork: false, first: 8, orderBy: {field: PUSHED_AT, direction: DESC}) {
      nodes { name description pushedAt url primaryLanguage { name } }
    }
    contributionsCollection {
      totalCommitContributions totalPullRequestContributions
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


def fetch_stats() -> dict:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        if STATS.exists():
            print("no token: using cached assets/stats.json")
            return json.loads(STATS.read_text())
        raise SystemExit("set GITHUB_TOKEN (or GH_TOKEN) to fetch live stats")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "readme-svg-build"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    if payload.get("errors"):
        raise SystemExit(f"GraphQL error: {payload['errors']}")
    u = payload["data"]["user"]
    cc = u["contributionsCollection"]
    days = [d["contributionCount"] for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    longest = run = 0
    for c in days:
        run = run + 1 if c else 0
        longest = max(longest, run)
    current, rev = 0, days[::-1]
    if rev and rev[0] == 0:
        rev = rev[1:]  # today may simply not have activity yet
    for c in rev:
        if not c:
            break
        current += 1
    langs: dict[str, int] = {}
    for repo in u["owned"]["nodes"]:
        for e in repo["languages"]["edges"]:
            langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
    recent = [
        {"name": r["name"], "description": r["description"] or "", "pushed": r["pushedAt"], "url": r["url"],
         "language": (r["primaryLanguage"] or {}).get("name", "")}
        for r in u["recent"]["nodes"] if r["name"].lower() != LOGIN.lower()
    ][:3]
    stats = {
        "updated": dt.date.today().isoformat(),
        "public_repos": u["allRepos"]["totalCount"],
        "followers": u["followers"]["totalCount"],
        "stars": sum(r["stargazerCount"] for r in u["owned"]["nodes"]),
        "contributions": cc["contributionCalendar"]["totalContributions"],
        "commits": cc["totalCommitContributions"],
        "prs": cc["totalPullRequestContributions"],
        "current_streak": current,
        "longest_streak": longest,
        "days": days,
        "languages": sorted(langs.items(), key=lambda kv: -kv[1])[:5],
        "recent": recent,
    }
    STATS.write_text(json.dumps(stats, indent=1) + "\n")
    return stats


# ------------------------------------------------------------------ shared pieces
def header(num: str, title: str, aside: str, w: int, y: float = 70, mobile: bool = False) -> str:
    x = 30 if mobile else 40
    size = DISPLAY.fit(title, w - (110 if mobile else 420), 40 if mobile else 44)
    aside_svg = "" if mobile else f'<text class="fade" {dl(.4)} x="{w - 40}" y="{y}" text-anchor="end" {MONO.attrs(11.5, MUTED, 1.6)}>{escape(aside)}</text>'
    return f'''<text class="rise" x="{x}" y="{y}" {MONO.attrs(15 if mobile else 13, LIME, 2)}>{num}</text>
<text class="rise" {dl(.1)} x="{x + 40}" y="{y + 2}" {DISPLAY.attrs(size, TEXT)}>{escape(title)}</text>
{aside_svg}
<rect class="grow" {dl(.3)} x="{x}" y="{y + 26}" width="{w - 2 * x}" height="1" fill="{EDGE}"/>
<rect class="grow" {dl(.5)} x="{x}" y="{y + 25}" width="90" height="3" fill="{LIME}"/>'''


def tile(x: float, y: float, w: float, h: float, delay: float, glow: str, inner: str) -> str:
    gid = f"tg{int(x)}_{int(y)}"
    return f'''<g class="rise" {dl(delay)}>
  <radialGradient id="{gid}" cx="100%" cy="0%" r="90%"><stop offset="0" stop-color="{glow}" stop-opacity=".16"/><stop offset="1" stop-color="{glow}" stop-opacity="0"/></radialGradient>
  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="22" fill="{PANEL}"/>
  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="22" fill="url(#{gid})"/>
  <rect x="{x + .5}" y="{y + .5}" width="{w - 1}" height="{h - 1}" rx="21.5" fill="none" stroke="{EDGE}"/>
  {inner}
</g>'''


def chip_icon(x: float, y: float, ic: str, color: str, delay: float, size: float = 40) -> str:
    return (f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{size * .28:.0f}" fill="{color}" fill-opacity=".12" stroke="{color}" stroke-opacity=".4"/>'
            + icon(ic, x + size * .225, y + size * .225, size * .55, color, cls="draw", delay=delay + .3))


# ------------------------------------------------------------------ hero
ROLES = ["secure systems.", "AI-powered tools.", "CTF exploits.", "full-stack apps."]
HERO_STATS = [("TOP 8%", "TryHackMe"), ("2×", "CTF podiums"), ("64+", "hands-on labs"), ("10+", "projects shipped")]
TAGLINE = "Third-year Cyber Security student. I break things to understand them, then build the tools that defend them."
HERO_LABEL = "Harshith Subrahmanyam Kakumanu — cybersecurity student and builder"
HERO_CSS = """
.word{animation:word 10.4s cubic-bezier(.7,0,.2,1) infinite both}
@keyframes word{0%{opacity:0;transform:translateY(40px)}4%,22%{opacity:1;transform:none}26%,100%{opacity:0;transform:translateY(-40px)}}
.ring{stroke-dasharray:6 10}
"""


def hero_portrait(cx: float, cy: float, r: float, ih: float, orbit_rx: float, orbit_ry: float, orbit_dy: float, chip: float) -> str:
    photo = ASSETS / "portrait.png"
    pw0, ph0 = png_size(photo)
    uri = "data:image/png;base64," + base64.b64encode(photo.read_bytes()).decode("ascii")
    iw = ih * pw0 / ph0
    ix, iy = cx - iw / 2, cy + r - ih + 8
    orbit = f"M{cx - orbit_rx} {cy + orbit_dy} a{orbit_rx} {orbit_ry} 0 1 0 {2 * orbit_rx} 0 a{orbit_rx} {orbit_ry} 0 1 0 {-2 * orbit_rx} 0"
    chips = "".join(f'''<g>
  <animateMotion dur="18s" begin="-{i * 4.5}s" repeatCount="indefinite" path="{orbit}"/>
  <rect x="{-chip / 2}" y="{-chip / 2}" width="{chip}" height="{chip}" rx="{chip * .27:.0f}" fill="{PANEL}" stroke="{col}" stroke-opacity=".8"/>
  {icon(ic, -chip / 4, -chip / 4, chip / 2, col)}
</g>''' for i, (ic, col) in enumerate([("shield-check", LIME), ("brain-circuit", CYAN), ("key-round", VIOLET), ("terminal", PINK)]))
    return f'''<defs>
  <radialGradient id="disc" cx="40%" cy="30%" r="80%"><stop offset="0" stop-color="{DISC1}"/><stop offset=".6" stop-color="{DISC2}"/><stop offset="1" stop-color="{DISC3}"/></radialGradient>
  <clipPath id="pop"><circle cx="{cx}" cy="{cy}" r="{r}"/><rect x="{cx - r - 40}" y="0" width="{2 * r + 80}" height="{cy}"/></clipPath>
</defs>
<g class="pop" {dl(.4)}>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#disc)"/>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#dots)"/>
  <circle class="ring spin" cx="{cx}" cy="{cy}" r="{r + 22}" fill="none" stroke="{LIME}" stroke-width="2" stroke-opacity=".7"/>
  <circle cx="{cx}" cy="{cy}" r="{r + 46}" fill="none" stroke="{FAINT}" stroke-opacity=".1"/>
  <circle r="5" fill="{CYAN}"><animateMotion dur="9s" repeatCount="indefinite" path="M{cx} {cy - r - 46}a{r + 46} {r + 46} 0 1 1 -0.1 0z"/></circle>
  <g clip-path="url(#pop)"><image href="{uri}" xlink:href="{uri}" x="{ix:.1f}" y="{iy:.1f}" width="{iw:.1f}" height="{ih:.1f}"/></g>
</g>
<g class="fade" {dl(1.4)}>{chips}</g>'''


def name_letters(text: str, x: float, y: float, size: float, spacing: float = 2) -> str:
    out = []
    for i, ch in enumerate(text):
        out.append(f'<text class="letter" style="animation-delay:{0.25 + i * 0.06:.2f}s,{3 + i * 0.09:.2f}s" x="{x:.1f}" y="{y}" {DISPLAY.attrs(size, TEXT)}>{escape(ch)}</text>')
        x += DISPLAY.width(ch, size, spacing)
    return "".join(out)


def name_gradient(gid: str = "nameG", dur: int = 9) -> str:
    return f'''<linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="{LIME}"/><stop offset=".5" stop-color="{CYAN}"/><stop offset="1" stop-color="{VIOLET}"/>
    <animate attributeName="x1" values="0;-1;0" dur="{dur}s" repeatCount="indefinite"/><animate attributeName="x2" values="1;0;1" dur="{dur}s" repeatCount="indefinite"/>
  </linearGradient>'''


def rotator(x: float, y: float, lead_size: float, word_size: float, delay: float) -> str:
    lead = "I build"
    lw = SANS.width(lead + " ", lead_size)
    words = "".join(
        f'<text class="word" style="animation-delay:{i * 2.6:.1f}s;{"" if i == 0 else "opacity:0"}" x="{x + lw:.1f}" y="{y}" {SERIF.attrs(word_size, LIME)}>{escape(w)}</text>'
        for i, w in enumerate(ROLES))
    return f'''<clipPath id="wordClip"><rect x="0" y="{y - word_size}" width="2000" height="{word_size * 1.4:.0f}"/></clipPath>
<text class="rise" {dl(delay)} x="{x}" y="{y}" {SANS.attrs(lead_size)}>{lead}</text>
<g clip-path="url(#wordClip)">{words}</g>'''


def stat_strip(x: float, y: float, num_size: float, lab_size: float, gap: float, delay: float) -> str:
    out = []
    for i, (num, lab) in enumerate(HERO_STATS):
        wnum = max(DISPLAY.width(num, num_size), MONO.width(lab.upper(), lab_size, 1.2))
        out.append(f'''<g class="rise" {dl(delay + i * 0.1)}>
  <text x="{x:.1f}" y="{y}" {DISPLAY.attrs(num_size, LIME)}>{escape(num)}</text>
  <text x="{x:.1f}" y="{y + lab_size + 13}" {MONO.attrs(lab_size, MUTED, 1.2)}>{escape(lab.upper())}</text>
</g>''')
        x += wnum + gap
        if i < len(HERO_STATS) - 1:
            out.append(f'<rect class="fade" {dl(delay + .1 + i * 0.1)} x="{x - gap / 2:.1f}" y="{y - num_size}" width="1" height="{num_size + lab_size + 22}" fill="{EDGE}"/>')
    return "".join(out)


def stat_grid(x: float, y: float, col_w: float, row_h: float, num_size: float, lab_size: float, delay: float) -> str:
    out = []
    for i, (num, lab) in enumerate(HERO_STATS):
        cx, cy = x + (i % 2) * col_w, y + (i // 2) * row_h
        out.append(f'''<g class="rise" {dl(delay + i * 0.1)}>
  <rect x="{cx}" y="{cy - num_size - 18}" width="3" height="{num_size + lab_size + 30}" rx="1.5" fill="{LIME}" opacity=".6"/>
  <text x="{cx + 18}" y="{cy}" {DISPLAY.attrs(num_size, LIME)}>{escape(num)}</text>
  <text x="{cx + 18}" y="{cy + lab_size + 12}" {MONO.attrs(lab_size, MUTED, 1.2)}>{escape(lab.upper())}</text>
</g>''')
    return "".join(out)


def status_pill(x: float, y: float, size: float) -> str:
    label = "OPEN TO INTERNSHIPS"
    w = MONO.width(label, size, 1.2) + size * 3.4
    h = size * 2.6
    return f'''<g class="fade" {dl(.3)}>
  <rect x="{x - w:.1f}" y="{y}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" fill="{LIME}" fill-opacity=".08" stroke="{LIME}" stroke-opacity=".6"/>
  <circle class="pulse" cx="{x - w + size * 1.6:.1f}" cy="{y + h / 2:.1f}" r="{size * .38:.1f}" fill="{LIME}"/>
  <text x="{x - w + size * 2.6:.1f}" y="{y + h / 2 + size * .38:.1f}" {MONO.attrs(size, LIME, 1.2)}>{label}</text>
</g>'''


def build_hero() -> None:
    W, H = 1200, 640
    size = DISPLAY.fit("HARSHITH", 640, 112, 2)
    tag = wrap(TAGLINE, SANS, 17, 600)
    svg = f'''{svg_open(W, H, HERO_LABEL, HERO_NOTE)}
{style(DISPLAY, DISPLAY_M, SANS, MONO, SERIF, extra=HERO_CSS)}
<defs>{name_gradient()}<clipPath id="nameClip"><rect x="0" y="120" width="760" height="150"/></clipPath>{dots_pattern()}</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{aurora([(960, 160, 230, VIOLET, "d1", .55), (260, 560, 200, CYAN, "d2", .28), (700, 600, 150, LIME, "d3", .18)])}
<rect width="{W}" height="{H}" fill="url(#dots)"/>
{grid_floor(W, 440, H, LIME, GRID)}
<text class="fade" x="60" y="56" {MONO.attrs(13, LIME, 1)}>HARSHITH.SYS</text>
<text class="fade" {dl(.15)} x="{60 + MONO.width('HARSHITH.SYS', 13, 1) + 14:.0f}" y="56" {MONO.attrs(13, MUTED, 1)}>/ cybersecurity · ai/ml · full-stack</text>
{status_pill(1160, 34, 12)}
<g clip-path="url(#nameClip)">{name_letters("HARSHITH", 60, 250, size)}</g>
<text class="rise" {dl(.8)} x="62" y="300" {DISPLAY_M.attrs(25, "url(#nameG)", 7)}>SUBRAHMANYAM KAKUMANU</text>
{rotator(60, 378, 30, 42, 1)}
{"".join(f'<text class="rise" {dl(1.1 + i * .05)} x="60" y="{430 + i * 24}" {SANS.attrs(17, MUTED)}>{escape(l)}</text>' for i, l in enumerate(tag))}
{stat_strip(60, 532, 28, 10.5, 34, 1.3)}
{hero_portrait(930, 318, 196, 470, 228, 70, 150, 44)}
</svg>'''
    write(out_name("hero"), svg)


def build_hero_m() -> None:
    W = 600
    size = DISPLAY.fit("HARSHITH", 530, 110, 2)
    sub = DISPLAY_M.fit("SUBRAHMANYAM KAKUMANU", 530, 26, 4)
    tag = wrap(TAGLINE, SANS, 22, 530)
    ny = 580
    ty = ny + 196
    gy = ty + len(tag) * 31 + 62
    H = gy + 140
    svg = f'''{svg_open(W, H, HERO_LABEL, HERO_NOTE)}
{style(DISPLAY, DISPLAY_M, SANS, MONO, SERIF, extra=HERO_CSS)}
<defs>{name_gradient()}<clipPath id="nameClip"><rect x="0" y="{ny - size * 1.05:.0f}" width="{W}" height="{size * 1.3:.0f}"/></clipPath>{dots_pattern()}</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{aurora([(480, 200, 200, VIOLET, "d1", .55), (100, H - 200, 180, CYAN, "d2", .28), (420, H - 60, 130, LIME, "d3", .18)])}
<rect width="{W}" height="{H}" fill="url(#dots)"/>
{grid_floor(W, H - 170, H, LIME, GRID, spacing=80)}
<text class="fade" x="30" y="62" {MONO.attrs(17, LIME, 1)}>HARSHITH.SYS</text>
{status_pill(570, 38, 14)}
{hero_portrait(300, 300, 160, 400, 205, 52, 128, 44)}
<g clip-path="url(#nameClip)">{name_letters("HARSHITH", (W - DISPLAY.width("HARSHITH", size, 2)) / 2, ny, size)}</g>
<text class="rise" {dl(.8)} x="300" y="{ny + 46}" text-anchor="middle" {DISPLAY_M.attrs(sub, "url(#nameG)", 4)}>SUBRAHMANYAM KAKUMANU</text>
{rotator(34, ny + 126, 32, 44, 1)}
{"".join(f'<text class="rise" {dl(1.1 + i * .05)} x="34" y="{ty + i * 31}" {SANS.attrs(22, MUTED)}>{escape(l)}</text>' for i, l in enumerate(tag))}
{stat_grid(34, gy, 270, 100, 34, 14, 1.3)}
</svg>'''
    write(out_name("hero", True), svg)


# ------------------------------------------------------------------ marquee
def marquee_row(words: list[str], font: Font, size: float, fill: str, y: float, speed: float, reverse: bool,
                star: str, uid: str, outline: bool = False, total_w: float = 1400) -> tuple[str, str]:
    gap = size * 1.1
    items, x = [], 0.0
    for w in words:
        paint = f'{font.attrs(size, "none")} stroke="{fill}" stroke-width="1.2"' if outline else font.attrs(size, fill)
        items.append(f'<text x="{x:.1f}" y="{y}" {paint}>{escape(w)}</text>')
        x += font.width(w, size) + gap
        items.append(sparkle(x - gap / 2, y - size * 0.36, size * 0.32, star))
    period = x
    reps = math.ceil((total_w + period) / period)
    seq = "".join(f'<g transform="translate({k * period:.1f} 0)">{"".join(items)}</g>' for k in range(reps))
    frm, to = (f"-{period:.1f}px", "0px") if reverse else ("0px", f"-{period:.1f}px")
    css = f".{uid}{{animation:{uid} {period / speed:.1f}s linear infinite}}@keyframes {uid}{{from{{transform:translateX({frm})}}to{{transform:translateX({to})}}}}"
    return f'<g class="{uid}">{seq}</g>', css


MARQ_TOP = ["CYBERSECURITY", "NETWORK SECURITY", "APPLIED CRYPTOGRAPHY", "AI / ML", "CTF PLAYER"]
MARQ_BOT = ["SECURE BACKENDS", "THREAT DETECTION", "POST-QUANTUM", "FULL-STACK", "OPEN SOURCE"]


def build_marquee(mobile: bool = False) -> None:
    W = 600 if mobile else 1200
    H, size, band = (150, 30, 58) if mobile else (170, 26, 52)
    cy = H / 2
    r1, c1 = marquee_row(MARQ_TOP, DISPLAY, size, "#07070B", cy + size * .4, 70, False, "#07070B", "mqa", total_w=W + 300)
    r2, c2 = marquee_row(MARQ_BOT, DISPLAY, size, "#F4F4F5", cy + size * .5, 55, True, "#8B5CF6", "mqb", outline=True, total_w=W + 300)
    svg = f'''{svg_open(W, H, "Cybersecurity, network security, applied cryptography, AI/ML, CTF player, secure backends, threat detection")}
{style(DISPLAY, extra=c1 + c2)}
<rect width="{W}" height="{H}" fill="{BG}"/>
<g transform="rotate(2.5 {W / 2} {cy})"><rect x="-100" y="{cy - band / 2 + 3}" width="{W + 200}" height="{band}" fill="{BAND2}"/><g transform="translate(-100 0)">{r2}</g></g>
<g transform="rotate(-2.5 {W / 2} {cy})"><rect x="-100" y="{cy - band / 2}" width="{W + 200}" height="{band}" fill="{LIME_FILL}"/><g transform="translate(-100 0)">{r1}</g></g>
</svg>'''
    write(out_name("marquee", mobile), svg)


# ------------------------------------------------------------------ what I do
TILES = [
    ("radar", "CYAN", "Network Security", "Live packet capture, traffic dashboards and rule-based attack detection: port scans, SYN/ARP/DNS floods."),
    ("key-round", "LIME", "Cryptography", "Post-quantum migration and crypto-agility tooling."),
    ("brain-circuit", "CYAN", "AI / ML", "ML monitoring, incident investigation and churn models."),
]
WINS = [("2nd place", "Inception CTF · VIT Bhopal", "trophy", "LIME"), ("2nd place", "HackZero CTF · VIT Bhopal", "trophy", "LIME"),
        ("Top 8%", "TryHackMe · 64+ labs", "shield-check", "VIOLET")]
CODE = [("@PreAuthorize", "(\"hasRole('ADMIN')\")", "VIOLET"), ("String jwt", " = tokens.issue(user);", "CYAN"),
        ("String hash", " = bcrypt.encode(pw);", "LIME"), ("@Version", " long version;", "PINK")]
NOW = ["Threat detection: log analysis and mapping attack techniques", "ModelOps: live recovery gated on human approval",
       "Looking for a security internship"]
BENTO_LABEL = "What I do: network security, cryptography, AI/ML, CTF (2nd place at Inception CTF and HackZero CTF, top 8% TryHackMe), secure backends"
BENTO_CSS = """
.algA{animation:algA 5s ease-in-out infinite}.algB{animation:algB 5s ease-in-out infinite}
@keyframes algA{0%,40%{opacity:1}50%,90%{opacity:0}100%{opacity:1}}
@keyframes algB{0%,40%{opacity:0}50%,90%{opacity:1}100%{opacity:0}}
"""


def art_wave(x: float, y: float, w: float, h: float, uid: str) -> tuple[str, str]:
    step, pts = 8, []
    for i in range(0, int((w + 400) / step)):
        v = math.sin(i * 0.45) * h * .06 + math.sin(i * 0.13) * h * .035
        if i % 37 == 18:
            v = -h * .3
        elif i % 37 == 19:
            v = h * .25
        pts.append(f"{i * step},{v:.1f}")
    period = 37 * step
    svg = f'''<clipPath id="{uid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14"/></clipPath>
<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{CODE_BG}" stroke="{EDGE}"/>
<g clip-path="url(#{uid})">
  <path d="M{x} {y + h / 2}h{w}M{x} {y + h / 4}h{w}M{x} {y + 3 * h / 4}h{w}" stroke="{FAINT}" stroke-opacity=".05"/>
  <g transform="translate({x} {y + h / 2})"><polyline class="{uid}w" points="{' '.join(pts)}" fill="none" stroke="{CYAN}" stroke-width="2"/></g>
</g>'''
    return svg, f".{uid}w{{animation:{uid}w 3s linear infinite}}@keyframes {uid}w{{to{{transform:translateX(-{period}px)}}}}"


def art_alert(x: float, y: float, size: float) -> str:
    label = "ALERT · PORT SCAN"
    w = MONO.width(label, size, 1) + size * 3.4
    h = size * 2.5
    return f'''<g class="pulse" style="animation-duration:2.4s">
  <rect x="{x}" y="{y}" width="{w:.0f}" height="{h:.0f}" rx="{h / 2:.0f}" fill="{PINK}" fill-opacity=".14" stroke="{PINK}" stroke-opacity=".6"/>
  <circle cx="{x + size * 1.45:.1f}" cy="{y + h / 2:.1f}" r="{size * .36:.1f}" fill="{PINK}"/>
  <text x="{x + size * 2.5:.1f}" y="{y + h / 2 + size * .36:.1f}" {MONO.attrs(size, PINK, 1)}>{label}</text>
</g>'''


def art_lattice(cx: float, cy: float, sw: float, sh: float, size: float, spacing: float = 24) -> str:
    lattice = "".join(f'<circle cx="{(i - 2) * spacing}" cy="{(j - 2) * spacing}" r="2" fill="{LIME}" opacity="{.25 + .1 * ((i + j) % 3)}"/>' for i in range(5) for j in range(5))
    return f'''<g transform="translate({cx} {cy})"><g class="spin-r">{lattice}</g></g>
<rect x="{cx - sw / 2}" y="{cy - sh / 2}" width="{sw}" height="{sh}" rx="10" fill="{BG}" stroke="{LIME}" stroke-opacity=".5"/>
<text class="algA" x="{cx}" y="{cy + size * .36:.1f}" text-anchor="middle" {MONO.attrs(size, TEXT, 1)}>RSA-2048</text>
<text class="algB" x="{cx}" y="{cy + size * .36:.1f}" text-anchor="middle" {MONO.attrs(size, LIME, 1)} opacity="0">ML-KEM-768</text>'''


def art_net(x: float, y: float, w: float, h: float, uid: str) -> str:
    cols = [3, 4, 2]
    layers = [[(x + w * (c + .5) / 3, y + h * (k + .5) / n) for k in range(n)] for c, n in enumerate(cols)]
    edges, pulses, n = [], [], 0
    for a, b in zip(layers, layers[1:]):
        for (x1, y1) in a:
            for (x2, y2) in b:
                edges.append(f'<path id="{uid}{n}" d="M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}"/>')
                if n % 3 == 0:
                    pulses.append(f'<circle r="2.8" fill="{CYAN}"><animateMotion dur="1.8s" begin="{(n * .23) % 1.8:.2f}s" repeatCount="indefinite"><mpath href="#{uid}{n}" xlink:href="#{uid}{n}"/></animateMotion></circle>')
                n += 1
    nodes = "".join(f'<circle class="pulse" style="animation-delay:{i * .2:.1f}s;animation-duration:2.6s" cx="{px:.1f}" cy="{py:.1f}" r="6" fill="{PANEL}" stroke="{CYAN}" stroke-width="2"/>'
                    for i, (px, py) in enumerate(p for l in layers for p in l))
    return f'<g stroke="{FAINT}" stroke-opacity=".14" fill="none">{"".join(edges)}</g>{"".join(pulses)}{nodes}'


def win_rows(x: float, y: float, w: float, row_h: float, t1: float, t2: float, ic_size: float) -> str:
    return "".join(f'''<g class="rise" {dl(.6 + i * .15)}>
  <rect x="{x}" y="{y + i * (row_h + 10)}" width="{w}" height="{row_h}" rx="12" fill="{FAINT}" fill-opacity=".03" stroke="{EDGE}"/>
  {icon(ic, x + 14, y + i * (row_h + 10) + (row_h - ic_size) / 2, ic_size, C(col))}
  <text x="{x + 28 + ic_size}" y="{y + i * (row_h + 10) + row_h * .44:.1f}" {SANS_B.attrs(t1, TEXT)}>{escape(a)}</text>
  <text x="{x + 28 + ic_size}" y="{y + i * (row_h + 10) + row_h * .44 + t2 + 5:.1f}" {MONO.attrs(t2, MUTED)}>{escape(b)}</text>
</g>''' for i, (a, b, ic, col) in enumerate(WINS))


def code_box(x: float, y: float, w: float, size: float, line_h: float) -> tuple[str, float]:
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{line_h * 4 + 24}" rx="12" fill="{CODE_BG}" stroke="{EDGE}"/>']
    for i, (a, b, col) in enumerate(CODE):
        cw = MONO.width(a + b, size)
        ly = y + 12 + line_h * (i + 1) - line_h * .3
        out.append(f'''<clipPath id="cl{i}"><rect x="{x + 24}" y="{ly - size}" height="{size * 1.5:.0f}" width="{cw + 4:.0f}">
  <animate attributeName="width" values="0;{cw + 4:.0f};{cw + 4:.0f};0" keyTimes="0;{.08 + i * .08:.2f};.85;1" dur="8s" begin=".8s" repeatCount="indefinite" calcMode="spline" keySplines=".5 0 .5 1;0 0 1 1;.5 0 .5 1"/></rect></clipPath>
<text x="{x + 10}" y="{ly:.1f}" {MONO.attrs(size * .95, MUTED)}>{i + 1}</text>
<text clip-path="url(#cl{i})" x="{x + 26}" y="{ly:.1f}" {MONO.attrs(size, C(col))}>{escape(a)}<tspan fill="{TEXT}">{escape(b)}</tspan></text>''')
    return "".join(out), line_h * 4 + 24


def now_list(x: float, y: float, w: float, size: float) -> tuple[str, float]:
    out, ny = [], y
    for i, item in enumerate(NOW):
        lines = wrap(item, SANS, size, w - 30)
        out.append(f'<g class="rise" {dl(.8 + i * .15)}>' + sparkle(x + 8, ny - size * .34, size * .4, PINK if i == 2 else LIME)
                   + "".join(f'<text x="{x + 26}" y="{ny + k * size * 1.38:.1f}" {SANS.attrs(size, TEXT if i == 2 else MUTED)}>{escape(l)}</text>' for k, l in enumerate(lines)) + "</g>")
        ny += size * 1.38 * len(lines) + size * 1.2
    return "".join(out), ny - y


def now_badge(x: float, y: float, size: float) -> str:
    return (f'<circle class="pulse" cx="{x + 12}" cy="{y}" r="{size * .55:.1f}" fill="{PINK}"/><circle cx="{x + 12}" cy="{y}" r="{size * 1.05:.1f}" fill="none" stroke="{PINK}" stroke-opacity=".4"/>'
            f'<text x="{x + 34}" y="{y + size * .38:.1f}" {MONO.attrs(size, PINK, 2)}>RIGHT NOW</text>')


def build_bento() -> None:
    W, H = 1200, 800
    parts, css = [], [BENTO_CSS]

    def head(x, y, w, k, delay):
        ic, col, title, desc = TILES[k]
        lines = wrap(desc, SANS, 14.5, w - 56)
        return chip_icon(x + 28, y + 28, ic, C(col), delay) + f'<text x="{x + 28}" y="{y + 96}" {DISPLAY_M.attrs(21, TEXT)}>{escape(title)}</text>' + \
            "".join(f'<text x="{x + 28}" y="{y + 124 + i * 21}" {SANS.attrs(14.5, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))

    x, y, w, h = 40, 140, 560, 310
    wave, c = art_wave(x + 300, y + 40, w - 330, 200, "wv")
    css.append(c)
    parts.append(tile(x, y, w, h, .1, CYAN, head(x, y, 300, 0, .1) + wave + art_alert(x + 316, y + 256, 11)))
    x, y, w, h = 620, 140, 260, 310
    parts.append(tile(x, y, w, h, .2, LIME, head(x, y, w, 1, .2) + art_lattice(x + 130, y + 236, 152, 36, 13)))
    x, y, w, h = 900, 140, 260, 310
    parts.append(tile(x, y, w, h, .3, CYAN, head(x, y, w, 2, .3) + art_net(x + 30, y + 176, 200, 116, "nn")))

    x, y, w, h = 40, 470, 360, 290
    parts.append(tile(x, y, w, h, .4, LIME, chip_icon(x + 28, y + 28, "flag", LIME, .4)
                      + f'<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>CTF &amp; Offense</text>'
                      + win_rows(x + 28, y + 108, w - 56, 46, 14.5, 11, 22)))
    x, y, w, h = 420, 470, 360, 290
    box, _ = code_box(x + 20, y + 106, w - 40, 12.5, 26)
    parts.append(tile(x, y, w, h, .5, VIOLET, chip_icon(x + 28, y + 28, "code-xml", VIOLET, .5)
                      + f'<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>Secure Backends</text>' + box
                      + f'<text x="{x + 28}" y="{y + 258}" {SANS.attrs(14, MUTED)}>JWT auth, RBAC and concurrency-safe APIs.</text>'))
    x, y, w, h = 800, 470, 360, 290
    lst, _ = now_list(x + 30, y + 124, w - 60, 14.5)
    parts.append(tile(x, y, w, h, .6, PINK, now_badge(x + 28, y + 46, 12)
                      + f'<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>Currently</text>' + lst))

    svg = f'''{svg_open(W, H, BENTO_LABEL)}
{style(DISPLAY, DISPLAY_M, SANS, SANS_B, MONO, extra="".join(css))}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("01", "WHAT I DO", "THE SHORT VERSION", W)}
{"".join(parts)}
</svg>'''
    write(out_name("what-i-do"), svg)


def build_bento_m() -> None:
    W, x, w = 600, 30, 540
    T, D = 27, 20  # title and body sizes
    parts, css, y = [], [BENTO_CSS], 130

    def head(k, y, delay):
        ic, col, title, desc = TILES[k]
        lines = wrap(desc, SANS, D, w - 56)
        svg = chip_icon(x + 28, y + 28, ic, C(col), delay, 46) + f'<text x="{x + 28}" y="{y + 112}" {DISPLAY_M.attrs(T, TEXT)}>{escape(title)}</text>' + \
            "".join(f'<text x="{x + 28}" y="{y + 148 + i * 28}" {SANS.attrs(D, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))
        return svg, 148 + (len(lines) - 1) * 28

    hd, hy = head(0, y, .1)
    wave, c = art_wave(x + 28, y + hy + 26, w - 56, 120, "wv")
    css.append(c)
    h = hy + 26 + 120 + 20 + 36 + 28
    parts.append(tile(x, y, w, h, .1, CYAN, hd + wave + art_alert(x + 28, y + hy + 166, 14)))
    y += h + 20

    hd, hy = head(1, y, .2)
    h = hy + 150
    parts.append(tile(x, y, w, h, .2, LIME, hd + art_lattice(x + w / 2, y + hy + 80, 220, 48, 18, 30)))
    y += h + 20

    hd, hy = head(2, y, .3)
    h = hy + 180
    parts.append(tile(x, y, w, h, .3, CYAN, hd + art_net(x + 60, y + hy + 26, w - 120, 130, "nn")))
    y += h + 20

    h = 136 + 3 * 70 + 20
    parts.append(tile(x, y, w, h, .4, LIME, chip_icon(x + 28, y + 28, "flag", LIME, .4, 46)
                      + f'<text x="{x + 28}" y="{y + 112}" {DISPLAY_M.attrs(T, TEXT)}>CTF &amp; Offense</text>'
                      + win_rows(x + 28, y + 136, w - 56, 60, 19, 14, 26)))
    y += h + 20

    box, bh = code_box(x + 24, y + 134, w - 48, 16, 32)
    h = 134 + bh + 66
    parts.append(tile(x, y, w, h, .5, VIOLET, chip_icon(x + 28, y + 28, "code-xml", VIOLET, .5, 46)
                      + f'<text x="{x + 28}" y="{y + 112}" {DISPLAY_M.attrs(T, TEXT)}>Secure Backends</text>' + box
                      + f'<text x="{x + 28}" y="{y + 134 + bh + 42}" {SANS.attrs(D, MUTED)}>JWT auth, RBAC and concurrency-safe APIs.</text>'))
    y += h + 20

    lst, lh = now_list(x + 30, y + 154, w - 60, D)
    h = 154 + lh
    parts.append(tile(x, y, w, h, .6, PINK, now_badge(x + 28, y + 50, 15)
                      + f'<text x="{x + 28}" y="{y + 112}" {DISPLAY_M.attrs(T, TEXT)}>Currently</text>' + lst))
    y += h + 30

    svg = f'''{svg_open(W, y, BENTO_LABEL)}
{style(DISPLAY, DISPLAY_M, SANS, SANS_B, MONO, extra="".join(css))}
<rect width="{W}" height="{y}" fill="{BG}"/>
{header("01", "WHAT I DO", "", W, mobile=True)}
{"".join(parts)}
</svg>'''
    write(out_name("what-i-do", True), svg)


# ------------------------------------------------------------------ projects
PROJECTS = [
    ("01", "NetScope", "CustomPacketSniffer", "PACKET SNIFFER · TRAFFIC ANALYZER", "CYAN",
     "Desktop tool for live packet capture with real-time dashboards and rule-based attack detection.",
     ["Python", "Scapy", "PySide6", "PyQtGraph", "SQLite"], "bars"),
    ("02", "CryptoNex", "CryptoNex", "POST-QUANTUM MIGRATION PLATFORM", "LIME",
     "11-phase static analyzer that inventories crypto usage in a codebase and plans the move to post-quantum algorithms.",
     ["Python", "FastAPI", "SQLAlchemy", "React", "TypeScript"], "scan"),
    ("03", "MatchForge", "MatchForge", "SECURE MATCHMAKING BACKEND", "VIOLET",
     "REST backend with JWT auth, role-based access control and concurrency-safe operations.",
     ["Java 21", "Spring Boot", "Spring Security", "PostgreSQL", "Docker"], "match"),
    ("04", "ModelOps", "ModelOps", "ML INCIDENT INVESTIGATION", "PINK",
     "Monitors ML models, detects incidents and runs evidence-backed investigations with human approval.",
     ["Python", "FastAPI", "MLflow", "React", "MCP"], "anomaly"),
]
WORK_CSS = """
.scanbar{animation:scanbar 3.2s cubic-bezier(.6,0,.4,1) infinite}@keyframes scanbar{from{transform:translateY(0)}to{transform:translateY(118px)}}
.hit{animation:hit 3.2s steps(1) infinite}@keyframes hit{0%,20%{opacity:0}21%,60%{opacity:.9}61%,100%{opacity:0}}
"""


def project_art(kind: str, color: str) -> str:
    """Art drawn in a 200 x 130 box at the origin."""
    if kind == "bars":
        out = []
        for i in range(10):
            vals = [20 + ((i * 37 + k * 53) % 90) for k in range(5)]
            vs = ";".join(str(v) for v in vals + vals[:1])
            ys = ";".join(str(120 - v) for v in vals + vals[:1])
            dur = f"{2.4 + (i % 3) * .4:.1f}s"
            out.append(f'<rect x="{8 + i * 19}" y="{120 - vals[0]}" width="12" height="{vals[0]}" rx="3" fill="{color}" opacity="{.35 + .06 * i:.2f}">'
                       f'<animate attributeName="height" values="{vs}" dur="{dur}" repeatCount="indefinite"/>'
                       f'<animate attributeName="y" values="{ys}" dur="{dur}" repeatCount="indefinite"/></rect>')
        return "".join(out)
    if kind == "scan":
        bars = "".join(f'<rect x="{10 + (i % 2) * 14}" y="{12 + i * 18}" width="{150 - (i * 23) % 70}" height="7" rx="3.5" fill="{FAINT}" opacity=".14"/>' for i in range(6))
        hits = "".join(f'<rect class="hit" style="animation-delay:{d}s" x="{10 + (i % 2) * 14}" y="{12 + i * 18}" width="{150 - (i * 23) % 70}" height="7" rx="3.5" fill="{PINK}" opacity="0"/>' for i, d in [(1, .6), (4, 1.6)])
        return (bars + hits + f'<g class="scanbar"><rect x="0" y="0" width="190" height="2" fill="{color}"/>'
                f'<rect x="0" y="-24" width="190" height="24" fill="url(#scanG)"/></g>')
    if kind == "match":
        cx, cy = 100, 64
        return (f'<circle cx="{cx}" cy="{cy}" r="52" fill="none" stroke="{FAINT}" stroke-opacity=".12" stroke-dasharray="4 6"/>'
                f'<g><animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="8s" repeatCount="indefinite"/>'
                f'<circle cx="{cx - 52}" cy="{cy}" r="12" fill="{PANEL}" stroke="{color}" stroke-width="2"/><circle cx="{cx + 52}" cy="{cy}" r="12" fill="{PANEL}" stroke="{CYAN}" stroke-width="2"/>'
                f'<path class="pulse" d="M{cx - 40} {cy}H{cx + 40}" stroke="{color}" stroke-dasharray="3 5"/></g>'
                f'<circle cx="{cx}" cy="{cy}" r="20" fill="{color}" fill-opacity=".15" stroke="{color}"/>' + icon("lock", cx - 10, cy - 10, 20, color))
    pts = "M0 90" + "".join(f" L{i * 12} {90 - (math.sin(i * .9) * 8) - (52 if i == 11 else 0):.0f}" for i in range(1, 17))
    return (f'<path d="M0 110H192" stroke="{FAINT}" stroke-opacity=".14"/>'
            f'<path class="draw" pathLength="1" style="animation-duration:2.6s" d="{pts}" fill="none" stroke="{color}" stroke-width="2"/>'
            f'<circle cx="132" cy="38" r="5" fill="{color}"/><circle class="ping" cx="132" cy="38" r="5" fill="none" stroke="{color}" stroke-width="2"/>')


def card_frame(W: float, H: float, color: str) -> str:
    return f'''<defs>
  <radialGradient id="glow" cx="90%" cy="0%" r="90%"><stop offset="0" stop-color="{color}" stop-opacity=".22"/><stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>
  <linearGradient id="scanG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{color}" stop-opacity="0"/><stop offset="1" stop-color="{color}" stop-opacity=".25"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
<rect width="{W}" height="{H}" rx="26" fill="{PANEL}"/>
<rect width="{W}" height="{H}" rx="26" fill="url(#glow)"/>
<rect x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="25.25" fill="none" stroke="{EDGE}" stroke-width="1.5"/>
<rect class="run" x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="25.25" fill="none" stroke="{color}" stroke-width="1.5" pathLength="1"/>'''


def pills(stack: list[str], x: float, y: float, max_x: float, size: float, h: float, color: str) -> str:
    out, px = [], x
    for i, s in enumerate(stack):
        pw = MONO.width(s, size) + size * 1.9
        if px + pw > max_x:
            break
        out.append(f'<g class="rise" {dl(.5 + i * .06)}><rect x="{px:.1f}" y="{y}" width="{pw:.1f}" height="{h}" rx="{h / 2}" fill="{color}" fill-opacity=".08" stroke="{color}" stroke-opacity=".4"/>'
                   f'<text x="{px + size * .95:.1f}" y="{y + h / 2 + size * .36:.1f}" {MONO.attrs(size, TEXT)}>{escape(s)}</text></g>')
        px += pw + 8
    return "".join(out)


def arrow_badge(cx: float, cy: float, r: float, color: str, ckey: str) -> str:
    return (f'<g class="pop" {dl(.3)}><circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}"/>'
            + icon("arrow-up-right", cx - r / 2, cy - r / 2, r, "#07070B" if ckey == "LIME" or THEME == "dark" and ckey == "CYAN" else "#ffffff", sw=2.4) + "</g>")


def build_projects(mobile: bool = False) -> None:
    for num, name, repo, sub, ckey, summary, stack, art in PROJECTS:
        color = C(ckey)
        if mobile:
            W, H = 600, 540
            lines = wrap(summary, SANS, 21, W - 64)[:3]
            body = f'''<text class="rise" x="32" y="62" {MONO.attrs(16, color, 2)}>{num}</text>
{arrow_badge(W - 56, 56, 26, color, ckey)}
<g class="fade" {dl(.2)} transform="translate({W / 2 - 150} 96) scale(1.5)">{project_art(art, color)}</g>
<text class="rise" {dl(.15)} x="32" y="340" {DISPLAY.attrs(DISPLAY.fit(name, W - 64, 46), TEXT)}>{escape(name)}</text>
<text class="rise" {dl(.25)} x="32" y="372" {MONO.attrs(MONO.fit(sub, W - 64, 15, 1.4), color, 1.4)}>{escape(sub)}</text>
{"".join(f'<text class="rise" {dl(.35 + i * .06)} x="32" y="{410 + i * 28}" {SANS.attrs(21, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))}
{pills(stack, 32, H - 56, W - 32, 15, 34, color)}'''
        else:
            W, H = 1200, 300
            lines = wrap(summary, SANS, 18, 640)[:2]
            body = f'''<text class="rise" x="40" y="62" {MONO.attrs(14, color, 2)}>{num}</text>
<text class="rise" {dl(.15)} x="40" y="128" {DISPLAY.attrs(50, TEXT)}>{escape(name)}</text>
<text class="rise" {dl(.25)} x="42" y="158" {MONO.attrs(13, color, 1.8)}>{escape(sub)}</text>
{"".join(f'<text class="rise" {dl(.35 + i * .06)} x="40" y="{198 + i * 26}" {SANS.attrs(18, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))}
{pills(stack, 40, H - 56, 720, 12.5, 28, color)}
<g class="fade" {dl(.2)} transform="translate(800 50) scale(1.55)">{project_art(art, color)}</g>
{arrow_badge(W - 56, 56, 24, color, ckey)}'''
        svg = f'''{svg_open(W, H, f"{name} — {summary}")}
{style(DISPLAY, SANS, MONO, extra=WORK_CSS)}
{card_frame(W, H, color)}
{body}
</svg>'''
        write(out_name(f"work-{name.lower()}", mobile), svg)

    W, H = (600, 120) if mobile else (1200, 120)
    svg = f'''{svg_open(W, H, "Selected work")}
{style(DISPLAY, MONO)}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("02", "SELECTED WORK", "CLICK A CARD TO OPEN THE REPO", W, y=62, mobile=mobile)}
</svg>'''
    write(out_name("work-header", mobile), svg)


# ------------------------------------------------------------------ latest pushes
def build_latest(s: dict, mobile: bool = False) -> None:
    today = dt.date.fromisoformat(s["updated"])
    repos = s.get("recent") or []
    accents = [LIME, CYAN, VIOLET]
    W = 600 if mobile else 1200
    cards = []

    def label(name: str, max_w: float, start: float) -> tuple[str, float]:
        if name.lower().endswith(".github.io"):
            name = "Portfolio site"
        size = max(DISPLAY_M.fit(name, max_w, start), start * .75)
        while DISPLAY_M.width(name, size) > max_w and len(name) > 4:
            name = name[:-2].rstrip(" .-_") + "…"
        return name, size

    def live_dot(cx, cy, r, col):
        return (f'<circle class="ping" cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{col}" stroke-width="2"/>'
                f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{col}"/>')

    if mobile:
        y = 150
        for i, r in enumerate(repos):
            lines = wrap(r["description"] or "No description yet.", SANS, 20, 470)[:2]
            h = 128 + 28 * len(lines)
            cards.append(tile(30, y, 540, h, .15 + i * .12, accents[i], f'''
{icon("folder-git-2", 58, y + 30, 28, accents[i])}
<text x="100" y="{y + 54}" {DISPLAY_M.attrs(label(r["name"], 390, 24)[1], TEXT)}>{escape(label(r["name"], 390, 24)[0])}</text>
{"".join(f'<text x="58" y="{y + 96 + k * 28}" {SANS.attrs(20, MUTED)}>{escape(l)}</text>' for k, l in enumerate(lines))}
<circle cx="64" cy="{y + h - 30}" r="6" fill="{accents[i]}"/>
<text x="80" y="{y + h - 24}" {MONO.attrs(16, MUTED)}>{escape(r["language"] or "—")}  ·  {ago(r["pushed"], today)}</text>
{live_dot(536, y + 44, 6, accents[i]) if i == 0 else ""}'''))
            y += h + 18
        H = y + 20
    else:
        H = 330
        for i, r in enumerate(repos):
            x, y, w, h = 40 + i * 380, 130, 360, 170
            lines = wrap(r["description"] or "No description yet.", SANS, 14.5, w - 56)[:2]
            cards.append(tile(x, y, w, h, .15 + i * .12, accents[i], f'''
{icon("folder-git-2", x + 28, y + 28, 22, accents[i])}
<text x="{x + 62}" y="{y + 46}" {DISPLAY_M.attrs(label(r["name"], w - 120, 19)[1], TEXT)}>{escape(label(r["name"], w - 120, 19)[0])}</text>
{"".join(f'<text x="{x + 28}" y="{y + 84 + k * 21}" {SANS.attrs(14.5, MUTED)}>{escape(l)}</text>' for k, l in enumerate(lines))}
<circle cx="{x + 33}" cy="{y + h - 32}" r="5" fill="{accents[i]}"/>
<text x="{x + 46}" y="{y + h - 28}" {MONO.attrs(11.5, MUTED)}>{escape(r["language"] or "—")}  ·  {ago(r["pushed"], today)}</text>
{live_dot(x + w - 34, y + 38, 5, accents[i]) if i == 0 else ""}'''))
    updated = f"LIVE · UPDATED {s['updated']}"
    sub = f'<text class="fade" x="30" y="128" {MONO.attrs(14, MUTED, 1.4)}>{updated}</text>' if mobile else ""
    svg = f'''{svg_open(W, H, "Latest pushes: " + ", ".join(r["name"] for r in repos))}
{style(DISPLAY, DISPLAY_M, SANS, MONO)}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("03", "LATEST PUSHES", updated, W, mobile=mobile)}
{sub}
{"".join(cards)}
</svg>'''
    write(out_name("latest", mobile), svg)


# ------------------------------------------------------------------ stack
STACK = [
    ["Python", "Java", "C", "SQL", "TypeScript", "JavaScript", "Solidity", "Nmap", "Wireshark", "Scapy", "Linux"],
    ["FastAPI", "Flask", "Spring Boot", "Spring Security", "PostgreSQL", "SQLite", "SQLAlchemy", "MLflow", "XGBoost", "SHAP"],
    ["React", "Next.js", "Docker", "Git", "GitHub Actions", "pytest", "JUnit", "Testcontainers", "AWS VPC & IAM", "Raspberry Pi"],
]


def build_stack(mobile: bool = False) -> None:
    W = 600 if mobile else 1200
    size, ph, row_gap, top = (21, 60, 80, 140) if mobile else (17, 52, 76, 150)
    rows, css = [], []
    for r, (items, col) in enumerate(zip(STACK, [LIME, CYAN, VIOLET])):
        y = top + r * row_gap
        x, pl = 0.0, []
        for it in items:
            pw = SANS_B.width(it, size) + size * 2.6
            pl.append(f'<rect x="{x:.1f}" y="{y}" width="{pw:.1f}" height="{ph}" rx="{ph / 2}" fill="{col}" fill-opacity=".07" stroke="{col}" stroke-opacity=".4"/>'
                      f'<circle cx="{x + size * 1.3:.1f}" cy="{y + ph / 2}" r="{size * .24:.1f}" fill="{col}"/>'
                      f'<text x="{x + size * 2:.1f}" y="{y + ph / 2 + size * .36:.1f}" {SANS_B.attrs(size, TEXT)}>{escape(it)}</text>')
            x += pw + 14
        period = x
        reps = math.ceil((W + period) / period) + 1
        seq = "".join(f'<g transform="translate({k * period:.1f} 0)">{"".join(pl)}</g>' for k in range(reps))
        frm, to = (-period, 0) if r % 2 else (0, -period)
        css.append(f".s{r}{{animation:s{r} {period / (32 + r * 6):.1f}s linear infinite}}@keyframes s{r}{{from{{transform:translateX({frm:.1f}px)}}to{{transform:translateX({to:.1f}px)}}}}")
        rows.append(f'<g class="s{r}">{seq}</g>')
    H = top + 3 * row_gap + 30
    svg = f'''{svg_open(W, H, "Stack: " + ", ".join(i for row in STACK for i in row))}
{style(DISPLAY, SANS_B, MONO, extra="".join(css))}
<defs>
  <linearGradient id="edge" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".08" stop-color="#fff"/><stop offset=".92" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  <mask id="fadeX"><rect width="{W}" height="{H}" fill="url(#edge)"/></mask>
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("04", "THE STACK", "TOOLS I SHIP WITH", W, mobile=mobile)}
<g mask="url(#fadeX)">{"".join(rows)}</g>
</svg>'''
    write(out_name("stack", mobile), svg)


# ------------------------------------------------------------------ stats
def odometer(value: int, x: float, y: float, size: float, fill: str, delay: float, uid: str) -> tuple[str, str]:
    digits = str(value)
    cw = max(DISPLAY.width(str(d), size) for d in range(10)) * .86
    lh = size * 1.15
    parts = [f'<clipPath id="{uid}"><rect x="{x}" y="{y - size}" width="{cw * len(digits) + 6:.0f}" height="{size * 1.2:.0f}"/></clipPath><g clip-path="url(#{uid})">']
    css = []
    for i, ch in enumerate(digits):
        dgt = int(ch)
        col = "".join(f'<text x="{x + i * cw + cw / 2:.1f}" y="{y + k * lh:.1f}" text-anchor="middle" {DISPLAY.attrs(size, fill)}>{k % 10}</text>' for k in range(10 + dgt + 1))
        target = -(10 + dgt) * lh
        name = f"{uid}d{i}"
        css.append(f".{name}{{animation:{name} {1.8 + i * .35:.2f}s cubic-bezier(.2,.8,.15,1) {delay:.2f}s both}}"
                   f"@keyframes {name}{{from{{transform:translateY(0)}}to{{transform:translateY({target:.1f}px)}}}}")
        parts.append(f'<g class="{name}" transform="translate(0 {target:.1f})">{col}</g>')
    parts.append("</g>")
    return "".join(parts), "".join(css)


def lang_block(s: dict, x: float, y: float, w: float, size: float) -> str:
    langs = s["languages"] or [["n/a", 1]]
    total = sum(v for _, v in langs) or 1
    cols = [LIME, CYAN, VIOLET, PINK, MUTED]
    bar, legend, bx, lx, ly = [], [], x, x, y + 32 + size
    for i, (n, v) in enumerate(langs):
        bw = w * v / total
        bar.append(f'<rect class="grow" {dl(1 + i * .12)} x="{bx:.1f}" y="{y}" width="{max(bw - 3, 2):.1f}" height="10" rx="5" fill="{cols[i]}"/>')
        bx += bw
        label = f"{n} {100 * v / total:.0f}%"
        lw = MONO.width(label, size) + size * 2.4
        if lx + lw > x + w:
            lx, ly = x, ly + size * 1.9
        legend.append(f'<g class="fade" {dl(1.3 + i * .1)}><circle cx="{lx + size * .45:.1f}" cy="{ly - size * .36:.1f}" r="{size * .4:.1f}" fill="{cols[i]}"/>'
                      f'<text x="{lx + size * 1.35:.1f}" y="{ly:.1f}" {MONO.attrs(size, MUTED)}>{escape(label)}</text></g>')
        lx += lw
    return f'<rect x="{x}" y="{y}" width="{w}" height="10" rx="5" fill="{FAINT}" fill-opacity=".06"/>' + "".join(bar) + "".join(legend)


def streak_block(s: dict, x: float, y: float, r: float, lab: float, num: float) -> tuple[str, str]:
    longest = max(s["longest_streak"], 1)
    frac = min(1.0, s["current_streak"] / longest)
    circ = 2 * math.pi * r
    css = f".ring{{animation:ring 1.8s cubic-bezier(.2,.8,.2,1) .6s both}}@keyframes ring{{from{{stroke-dashoffset:{circ:.1f}}}to{{stroke-dashoffset:{circ * (1 - frac):.1f}}}}}"
    unit = "day" if s["current_streak"] == 1 else "days"
    tx = x + r + 40
    svg = f'''<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{FAINT}" stroke-opacity=".08" stroke-width="{r * .2:.0f}"/>
<circle class="ring" cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{CYAN}" stroke-width="{r * .2:.0f}" stroke-linecap="round" stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - frac):.1f}" transform="rotate(-90 {x} {y})"/>
{icon("flame", x - r * .26, y - r * .26, r * .52, CYAN)}
<text x="{tx}" y="{y - num * .6:.0f}" {MONO.attrs(lab, MUTED, 1.6)}>CURRENT STREAK</text>
<text x="{tx}" y="{y + num * .45:.0f}" {DISPLAY.attrs(num, TEXT)}>{s["current_streak"]}<tspan {DISPLAY_M.attrs(num * .36, MUTED)}> {unit}</tspan></text>
<text x="{tx}" y="{y + num * .45 + lab * 2.4:.0f}" {MONO.attrs(lab * .96, MUTED)}>best: {s["longest_streak"]} days</text>'''
    return svg, css


def trio_block(s: dict, x: float, y: float, step: float, ic: float, num: float, lab: float) -> str:
    trio = [("folder-git-2", s["public_repos"], "REPOS", VIOLET), ("star", s["stars"], "STARS", LIME), ("users", s["followers"], "FOLLOWERS", PINK)]
    return "".join(f'''{icon(i_, x + k * step, y, ic, col)}
<text x="{x + k * step}" y="{y + ic + num * 1.15:.0f}" {DISPLAY.attrs(num, TEXT)}>{val}</text>
<text x="{x + k * step}" y="{y + ic + num * 1.15 + lab * 2.2:.0f}" {MONO.attrs(lab, MUTED, 1.4)}>{label}</text>''' for k, (i_, val, label, col) in enumerate(trio))


def heatmap(s: dict, x: float, y: float, weeks: int, cell: float, gap: float) -> tuple[str, str]:
    days = s["days"]
    partial = len(days) % 7 or 7  # the calendar starts on a Sunday, so rows are weekdays
    recent = days[max(0, len(days) - partial - (weeks - 1) * 7):]
    peak = max(recent) if recent and max(recent) else 1
    cells = []
    for i, v in enumerate(recent):
        ci, ri = divmod(i, 7)
        lvl = 0 if v == 0 else min(4, 1 + int(3 * v / peak))
        cells.append(f'<rect class="cell" style="animation-delay:{.5 + ci * .025 + ri * .02:.2f}s" x="{x + ci * (cell + gap):.1f}" y="{y + ri * (cell + gap):.1f}" '
                     f'width="{cell}" height="{cell}" rx="{cell * .25:.1f}" fill="{FAINT if lvl == 0 else LIME}" fill-opacity="{[.06, .3, .55, .8, 1][lvl]}"/>')
    span = weeks * (cell + gap)
    css = (".cell{transform-box:fill-box;transform-origin:center;animation:cell .5s cubic-bezier(.3,1.6,.5,1) both}@keyframes cell{from{transform:scale(0)}to{transform:none}}"
           f".sweep{{animation:sweep 6s cubic-bezier(.6,0,.4,1) 2s infinite}}@keyframes sweep{{0%{{transform:translateX(0);opacity:0}}10%{{opacity:1}}90%{{opacity:1}}100%{{transform:translateX({span:.0f}px);opacity:0}}}}")
    sweep = (f'<defs><linearGradient id="sw" x1="0" x2="1"><stop offset="0" stop-color="{LIME}" stop-opacity="0"/><stop offset="1" stop-color="{LIME}" stop-opacity=".35"/></linearGradient></defs>'
             f'<rect class="sweep" x="{x - 30}" y="{y - 4}" width="30" height="{7 * (cell + gap)}" fill="url(#sw)"/>')
    return "".join(cells) + sweep, css


def build_stats(s: dict) -> None:
    W, H = 1200, 600
    css, parts = [], []
    x, y, w, h = 40, 140, 420, 420
    odo, c = odometer(s["contributions"], x + 32, y + 150, 92, LIME, .4, "oc")
    css.append(c)
    parts.append(tile(x, y, w, h, .1, LIME, f'''{odo}
<text x="{x + 32}" y="{y + 60}" {MONO.attrs(11.5, MUTED, 1.6)}>CONTRIBUTIONS · LAST 12 MONTHS</text>
<text class="fade" {dl(1)} x="{x + 32}" y="{y + 196}" {SANS.attrs(15, MUTED)}><tspan fill="{TEXT}" font-weight="600">{s["commits"]}</tspan> commits  ·  <tspan fill="{TEXT}" font-weight="600">{s["prs"]}</tspan> pull requests</text>
<rect x="{x + 32}" y="{y + 232}" width="{w - 64}" height="1" fill="{EDGE}"/>
<text x="{x + 32}" y="{y + 290}" {MONO.attrs(11.5, MUTED, 1.6)}>LANGUAGES · OWNED PUBLIC REPOS</text>
{lang_block(s, x + 32, y + 312, w - 64, 11)}'''))
    sb, c = streak_block(s, 558, 240, 50, 11.5, 46)
    css.append(c)
    parts.append(tile(480, 140, 330, 200, .2, CYAN, sb))
    parts.append(tile(830, 140, 330, 200, .3, VIOLET, trio_block(s, 860, 176, 100, 22, 40, 10.5)))
    hm, c = heatmap(s, 508, 416, 34, 14, 4)
    css.append(c)
    parts.append(tile(480, 360, 680, 200, .4, LIME, f'<text x="508" y="398" {MONO.attrs(11.5, MUTED, 1.6)}>LAST 34 WEEKS</text>' + hm))
    svg = f'''{svg_open(W, H, f"Live GitHub stats: {s['contributions']} contributions in the last year, {s['commits']} commits, current streak {s['current_streak']} days, {s['public_repos']} public repositories")}
{style(DISPLAY, DISPLAY_M, SANS, MONO, extra="".join(css))}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("05", "LIVE FROM GITHUB", f"AUTO-UPDATED DAILY · {s['updated']}", W)}
{"".join(parts)}
</svg>'''
    write(out_name("stats"), svg)


def build_stats_m(s: dict) -> None:
    W, x, w = 600, 30, 540
    css, parts, y = [], [], 150
    odo, c = odometer(s["contributions"], x + 32, y + 170, 110, LIME, .4, "oc")
    css.append(c)
    h = 470
    parts.append(tile(x, y, w, h, .1, LIME, f'''{odo}
<text x="{x + 32}" y="{y + 56}" {MONO.attrs(15, MUTED, 1.6)}>CONTRIBUTIONS · 12 MONTHS</text>
<text class="fade" {dl(1)} x="{x + 32}" y="{y + 222}" {SANS.attrs(21, MUTED)}><tspan fill="{TEXT}" font-weight="600">{s["commits"]}</tspan> commits  ·  <tspan fill="{TEXT}" font-weight="600">{s["prs"]}</tspan> pull requests</text>
<rect x="{x + 32}" y="{y + 256}" width="{w - 64}" height="1" fill="{EDGE}"/>
<text x="{x + 32}" y="{y + 304}" {MONO.attrs(15, MUTED, 1.6)}>LANGUAGES</text>
{lang_block(s, x + 32, y + 328, w - 64, 15)}'''))
    y += h + 20
    sb, c = streak_block(s, x + 100, y + 110, 62, 15, 58)
    css.append(c)
    parts.append(tile(x, y, w, 220, .2, CYAN, sb))
    y += 240
    parts.append(tile(x, y, w, 200, .3, VIOLET, trio_block(s, x + 40, y + 36, 170, 28, 52, 14)))
    y += 220
    hm, c = heatmap(s, x + 30, y + 74, 26, 15.5, 3.4)
    css.append(c)
    parts.append(tile(x, y, w, 230, .4, LIME, f'<text x="{x + 30}" y="{y + 50}" {MONO.attrs(15, MUTED, 1.6)}>LAST 26 WEEKS</text>' + hm))
    y += 260
    svg = f'''{svg_open(W, y, f"Live GitHub stats: {s['contributions']} contributions in the last year, current streak {s['current_streak']} days")}
{style(DISPLAY, DISPLAY_M, SANS, MONO, extra="".join(css))}
<rect width="{W}" height="{y}" fill="{BG}"/>
{header("05", "LIVE FROM GITHUB", "", W, mobile=True)}
<text class="fade" x="30" y="128" {MONO.attrs(14, MUTED, 1.4)}>AUTO-UPDATED DAILY · {s["updated"]}</text>
{"".join(parts)}
</svg>'''
    write(out_name("stats", True), svg)


# ------------------------------------------------------------------ footer
def build_footer(mobile: bool = False) -> None:
    W, H = (600, 540) if mobile else (1200, 440)
    big = "LET'S BUILD"
    size = DISPLAY.fit(big, (W - 70) if mobile else 900, 104, 2)
    by = 240 if mobile else 196
    x0 = (W - DISPLAY.width(big, size, 2)) / 2
    l2 = "something secure."
    s2 = SERIF.fit(l2, W - 60, 92)
    l2w = SERIF.width(l2, s2)
    y2 = by + s2 + (24 if mobile else 6)
    if mobile:
        lw = MONO.width("HYDERABAD, IN", 16, 1.4)
        loc_svg = (f'<g class="fade" {dl(1.5)}>{icon("map-pin", (W - lw) / 2 - 26, y2 + 64, 18, MUTED)}'
                   f'<text x="{(W - lw) / 2:.0f}" y="{y2 + 78}" {MONO.attrs(16, MUTED, 1.4)}>HYDERABAD, IN</text>'
                   f'<text x="{W / 2}" y="{y2 + 110}" text-anchor="middle" {MONO.attrs(16, LIME, 1.4)}>OPEN TO SECURITY INTERNSHIPS</text></g>')
    else:
        txt = "HYDERABAD, IN  ·  OPEN TO SECURITY INTERNSHIPS"
        tw = MONO.width(txt, 12, 1.4)
        loc_svg = (f'<g class="fade" {dl(1.5)}>{icon("map-pin", (W - tw) / 2 - 22, y2 + 50, 16, MUTED)}'
                   f'<text x="{(W - tw) / 2:.0f}" y="{y2 + 63}" {MONO.attrs(12, MUTED, 1.4)}>{txt}</text></g>')
    svg = f'''{svg_open(W, H, "Let's build something secure.", FOOTER_NOTE)}
{style(DISPLAY, SERIF, MONO)}
<defs>
  <clipPath id="bigClip"><rect x="0" y="{by - size * 1.05:.0f}" width="{W}" height="{size * 1.35:.0f}"/></clipPath>
  {name_gradient("g2", 8)}
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{aurora([(W * .25, 120, 220, VIOLET, "d2", .45), (W * .75, 300, 200, CYAN, "d1", .25), (W * .5, H, 160, LIME, "d3", .15)])}
{grid_floor(W, H - 150, H, VIOLET, .35, spacing=80 if mobile else 120)}
<text class="fade" x="{W / 2}" y="{62 if mobile else 52}" text-anchor="middle" {MONO.attrs(16 if mobile else 12, LIME, 3)}>06 · END OF FILE</text>
<g clip-path="url(#bigClip)">{name_letters(big, x0, by, size)}</g>
<text class="rise" {dl(.7)} x="{W / 2}" y="{y2:.0f}" text-anchor="middle" {SERIF.attrs(s2, "url(#g2)")}>{escape(l2)}</text>
<path class="draw" style="animation-delay:1.2s" pathLength="1" d="M{W / 2 - l2w / 2 + 20:.0f} {y2 + 26:.0f} Q{W / 2} {y2 + 8:.0f} {W / 2 + l2w / 2 - 20:.0f} {y2 + 24:.0f}" fill="none" stroke="{LIME}" stroke-width="3" stroke-linecap="round"/>
{loc_svg}
</svg>'''
    write(out_name("footer", mobile), svg)


# ------------------------------------------------------------------ buttons
BUTTONS = [("portfolio", "Portfolio", "globe", True), ("linkedin", "LinkedIn", "linkedin", False),
           ("tryhackme", "TryHackMe", "flag", False), ("email", "Email", "mail", False), ("top", "Back to top", "arrow-up", False)]


def build_buttons() -> None:
    for key, label, ic, primary in BUTTONS:
        tw = SANS_B.width(label, 15)
        w, h = 30 + 22 + 10 + tw + 26 + (26 if primary else 0), 44
        fg = "#0B0B12" if primary else TEXT
        arrow = icon("arrow-up-right", w - 40, 13, 18, fg, sw=2.4) if primary else ""
        svg = f'''{svg_open(int(w), h, label)}
<style>{SANS_B.face()}.sh{{animation:sh 3.6s ease-in-out infinite}}@keyframes sh{{0%,60%{{transform:translateX(0)}}100%{{transform:translateX({w + 90:.0f}px)}}}}@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>
<defs><linearGradient id="s" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity="{.5 if primary else .18}"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<clipPath id="c"><rect width="{w:.0f}" height="{h}" rx="22"/></clipPath></defs>
<rect x=".75" y=".75" width="{w - 1.5:.1f}" height="{h - 1.5}" rx="21.25" fill="{LIME_FILL if primary else PANEL}" stroke="{LIME_FILL if primary else EDGE2}" stroke-width="1.5"/>
<g clip-path="url(#c)"><rect class="sh" x="-80" width="60" height="{h}" fill="url(#s)"/></g>
{icon(ic, 24, 12, 20, fg)}
<text x="56" y="28" {SANS_B.attrs(15, fg)}>{escape(label)}</text>
{arrow}
</svg>'''
        write(f"{THEME}/btn-{key}.svg", svg)


def main() -> None:
    stats = fetch_stats()
    for theme in THEMES:
        use_theme(theme)
        build_hero()
        build_hero_m()
        build_buttons()
        build_bento()
        build_bento_m()
        build_stats(stats)
        build_stats_m(stats)
        for m in (False, True):
            build_marquee(m)
            build_projects(m)
            build_latest(stats, m)
            build_stack(m)
            build_footer(m)


if __name__ == "__main__":
    main()
