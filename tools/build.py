#!/usr/bin/env python3
"""Build the animated GitHub profile SVGs in assets/.

GitHub READMEs can't run JavaScript, so every bit of motion here is CSS
keyframes or SMIL inside the SVGs (GitHub plays both in <img> tags).
Fonts are embedded as base64 because GitHub's image proxy blocks external
requests. Text is measured with fontTools so per-letter animation and
seamless marquees line up exactly.

Live numbers come from the GitHub GraphQL API when GITHUB_TOKEN/GH_TOKEN is
set (the workflow passes one) and are cached in assets/stats.json.

    pip install fonttools
    GITHUB_TOKEN=... python tools/build.py

Icons: Lucide (ISC). Fonts: Unbounded, Geist, Geist Mono, Instrument Serif (SIL OFL 1.1).
"""

from __future__ import annotations

import base64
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

# ------------------------------------------------------------------ palette
BG = "#07070B"
PANEL = "#0E0E16"
EDGE = "rgba(255,255,255,0.08)"
TEXT = "#F4F4F5"
MUTED = "#8B8B9E"
LIME = "#D4FF3A"
VIOLET = "#8B5CF6"
CYAN = "#22D3EE"
PINK = "#FF4D8D"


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

    def face(self) -> str:
        return (f"@font-face{{font-family:'{self.family}';font-weight:{self.weight};font-style:{self.style};"
                f"src:url(data:font/woff;base64,{self.data}) format('woff')}}")

    def attrs(self, size: float, fill: str = TEXT, spacing: float = 0.0, extra: str = "") -> str:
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


def fonts(*fs: Font) -> str:
    return "".join(f.face() for f in fs)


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
.spin-fast{transform-box:fill-box;transform-origin:center;animation:spin 12s linear infinite}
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
@media (prefers-reduced-motion:reduce){*{animation:none!important}}
"""


def style(*fs: Font, extra: str = "") -> str:
    return f"<style>{fonts(*fs)}{MOTION}{extra}</style>"


def dl(sec: float) -> str:
    return f'style="animation-delay:{sec:.2f}s"'


def write(name: str, svg: str) -> None:
    path = ASSETS / name
    path.parent.mkdir(parents=True, exist_ok=True)
    svg = re.sub(r"\n\s*\n", "\n", svg)
    path.write_text(svg)
    print(f"wrote assets/{name} ({len(svg) // 1024} KB)")


def svg_open(w: int, h: int, label: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}"><title>{escape(label)}</title>')


def icon(name: str, x: float, y: float, size: float, color: str, sw: float = 2, cls: str = "", delay: float = 0) -> str:
    raw = (TOOLS / "icons" / f"{name}.svg").read_text()
    inner = raw[raw.index(">", raw.index("<svg")) + 1: raw.rindex("</svg>")]
    inner = re.sub(r"<!--.*?-->", "", inner, flags=re.S).strip()
    if cls:
        inner = re.sub(r"<(path|line|polyline|circle|rect|polygon)\b", rf'<\1 pathLength="1" class="{cls}" {dl(delay)}', inner)
    return (f'<g transform="translate({x:.1f} {y:.1f}) scale({size / 24:.3f})" fill="none" stroke="{color}" '
            f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round">{inner}</g>')


def sparkle(cx: float, cy: float, r: float, fill: str) -> str:
    """Four-point star used as a separator (the fonts have no ✦ glyph)."""
    k = r * 0.28
    return (f'<path d="M{cx} {cy - r}Q{cx + k} {cy - k} {cx + r} {cy}Q{cx + k} {cy + k} {cx} {cy + r}'
            f'Q{cx - k} {cy + k} {cx - r} {cy}Q{cx - k} {cy - k} {cx} {cy - r}Z" fill="{fill}"/>')


def aurora(w: int, h: int, spots: list[tuple[float, float, float, str, str, float]]) -> str:
    """Big blurred colour blobs that drift slowly. spots: (cx, cy, r, color, drift_class, opacity)."""
    blobs = "".join(f'<circle class="{cls}" cx="{cx}" cy="{cy}" r="{r}" fill="{c}" opacity="{o}"/>' for cx, cy, r, c, cls, o in spots)
    return (f'<filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="80"/></filter>'
            f'<g filter="url(#blur)">{blobs}</g>')


def grid_floor(w: int, top: float, bottom: float, color: str = LIME, vp_y: float | None = None, opacity: float = 0.35) -> str:
    """Perspective grid floor whose horizontal lines scroll toward the viewer."""
    vp_y = top - 70 if vp_y is None else vp_y
    cx = w / 2
    verts = []
    for i in range(-14, 15):
        xb = cx + i * 120
        # intersection of the line from the vanishing point with y=top
        t = (top - vp_y) / (bottom - vp_y)
        xt = cx + (xb - cx) * t
        verts.append(f"M{xt:.1f} {top}L{xb:.1f} {bottom}")
    step = 26
    horiz = "".join(f'<path d="M0 {top + k * step}H{w}"/>' for k in range(-1, int((bottom - top) / step) + 2))
    return f'''<defs>
  <linearGradient id="floorFade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity="1"/></linearGradient>
  <mask id="floorMask"><rect x="0" y="{top}" width="{w}" height="{bottom - top}" fill="url(#floorFade)"/></mask>
  <clipPath id="floorClip"><rect x="0" y="{top}" width="{w}" height="{bottom - top}"/></clipPath>
</defs>
<g mask="url(#floorMask)" clip-path="url(#floorClip)" stroke="{color}" stroke-opacity="{opacity}" stroke-width="1" fill="none">
  <path d="{''.join(verts)}"/>
  <g class="floor">{horiz}</g>
</g>
<style>.floor{{animation:floor 1.4s linear infinite}}@keyframes floor{{to{{transform:translateY({step}px)}}}}</style>'''


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    return struct.unpack(">II", head[16:24])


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
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-builder"},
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
    first_day = cc["contributionCalendar"]["weeks"][0]["contributionDays"][0]["date"]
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
        "first_day": first_day,
        "days": days,
        "languages": sorted(langs.items(), key=lambda kv: -kv[1])[:5],
    }
    STATS.write_text(json.dumps(stats, indent=1) + "\n")
    return stats


# ------------------------------------------------------------------ hero
def build_hero() -> None:
    W, H = 1200, 640
    photo = ASSETS / "portrait.png"
    pw0, ph0 = png_size(photo)
    uri = "data:image/png;base64," + base64.b64encode(photo.read_bytes()).decode("ascii")

    # big name, one <text> per letter so each can animate on its own
    name = "HARSHITH"
    size = 112
    while DISPLAY.width(name, size, 2) > 640:
        size -= 2
    x, letters = 60.0, []
    for i, ch in enumerate(name):
        letters.append(f'<text class="letter" style="animation-delay:{0.25 + i * 0.06:.2f}s,{3 + i * 0.09:.2f}s" x="{x:.1f}" y="250" {DISPLAY.attrs(size, TEXT)}>{ch}</text>')
        x += DISPLAY.width(ch, size, 2)

    # rotating word
    words = ["secure systems.", "AI-powered tools.", "CTF exploits.", "full-stack apps."]
    lead = "I build"
    lead_w = SANS.width(lead + " ", 30)
    rot = "".join(
        f'<text class="word" style="animation-delay:{i * 2.6:.1f}s;{"" if i == 0 else "opacity:0"}" x="{60 + lead_w:.1f}" y="378" {SERIF.attrs(42, LIME)}>{escape(w)}</text>'
        for i, w in enumerate(words)
    )

    stats = [("TOP 8%", "TryHackMe"), ("2×", "CTF podiums"), ("64+", "hands-on labs"), ("10+", "projects shipped")]
    sx, stat_svg = 60.0, []
    for i, (num, lab) in enumerate(stats):
        wnum = max(DISPLAY.width(num, 28), MONO.width(lab.upper(), 10.5, 1.2))
        stat_svg.append(f'''<g class="rise" {dl(1.3 + i * 0.1)}>
  <text x="{sx:.1f}" y="532" {DISPLAY.attrs(28, LIME)}>{escape(num)}</text>
  <text x="{sx:.1f}" y="556" {MONO.attrs(10.5, MUTED, 1.2)}>{escape(lab.upper())}</text>
</g>''')
        sx += wnum + 34
        if i < len(stats) - 1:
            stat_svg.append(f'<rect class="fade" {dl(1.4 + i * 0.1)} x="{sx - 18:.1f}" y="506" width="1" height="54" fill="{EDGE}"/>')

    # portrait: pops out of a ring (clip = circle + everything above its centre)
    cx, cy, r = 930, 318, 196
    ih = 470
    iw = ih * pw0 / ph0
    ix, iy = cx - iw / 2, cy + r - ih + 8
    chips = []
    orbit = f"M{cx - 228} {cy + 150} a228 70 0 1 0 456 0 a228 70 0 1 0 -456 0"
    for i, (ic, col) in enumerate([("shield-check", LIME), ("brain-circuit", CYAN), ("key-round", VIOLET), ("terminal", PINK)]):
        chips.append(f'''<g>
  <animateMotion dur="18s" begin="-{i * 4.5}s" repeatCount="indefinite" path="{orbit}"/>
  <rect x="-22" y="-22" width="44" height="44" rx="12" fill="{PANEL}" stroke="{col}" stroke-opacity=".8"/>
  {icon(ic, -11, -11, 22, col)}
</g>''')

    svg = f'''{svg_open(W, H, "Harshith Subrahmanyam Kakumanu — cybersecurity student and builder")}
{style(DISPLAY, DISPLAY_M, SANS, MONO, SERIF, extra=f"""
.letter{{transform-box:fill-box;animation:drop .9s cubic-bezier(.2,.9,.2,1) both,wave 7s ease-in-out infinite}}
@keyframes drop{{from{{transform:translateY(120px)}}to{{transform:none}}}}
@keyframes wave{{0%,86%,100%{{transform:none}}90%{{transform:translateY(-12px)}}94%{{transform:translateY(2px)}}}}
.word{{animation:word 10.4s cubic-bezier(.7,0,.2,1) infinite both}}
@keyframes word{{0%{{opacity:0;transform:translateY(40px)}}4%,22%{{opacity:1;transform:none}}26%,100%{{opacity:0;transform:translateY(-40px)}}}}
.ring{{stroke-dasharray:6 10}}
""")}
<defs>
  <radialGradient id="disc" cx="40%" cy="30%" r="80%"><stop offset="0" stop-color="{VIOLET}"/><stop offset=".6" stop-color="#2a1a5e"/><stop offset="1" stop-color="#0d0d1a"/></radialGradient>
  <linearGradient id="nameG" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="{LIME}"/><stop offset=".5" stop-color="{CYAN}"/><stop offset="1" stop-color="{VIOLET}"/>
    <animate attributeName="x1" values="0;-1;0" dur="9s" repeatCount="indefinite"/><animate attributeName="x2" values="1;0;1" dur="9s" repeatCount="indefinite"/>
  </linearGradient>
  <clipPath id="nameClip"><rect x="0" y="120" width="760" height="150"/></clipPath>
  <clipPath id="wordClip"><rect x="0" y="336" width="760" height="58"/></clipPath>
  <clipPath id="pop"><circle cx="{cx}" cy="{cy}" r="{r}"/><rect x="{cx - r - 40}" y="0" width="{2 * r + 80}" height="{cy}"/></clipPath>
  <pattern id="dots" width="10" height="10" patternUnits="userSpaceOnUse"><circle cx="1.5" cy="1.5" r="1.1" fill="#fff" opacity=".08"/></pattern>
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{aurora(W, H, [(960, 160, 230, VIOLET, "d1", .55), (260, 560, 200, CYAN, "d2", .28), (700, 600, 150, LIME, "d3", .18)])}
<rect width="{W}" height="{H}" fill="url(#dots)"/>
{grid_floor(W, 440, H, LIME, opacity=.28)}

<!-- top bar -->
<text class="fade" x="60" y="56" {MONO.attrs(13, LIME, 1)}>HARSHITH.SYS</text>
<text class="fade" {dl(.15)} x="{60 + MONO.width('HARSHITH.SYS', 13, 1) + 14:.0f}" y="56" {MONO.attrs(13, MUTED, 1)}>/ cybersecurity · ai/ml · full-stack</text>
<g class="fade" {dl(.3)}>
  <rect x="938" y="34" width="222" height="32" rx="16" fill="{LIME}" fill-opacity=".08" stroke="{LIME}" stroke-opacity=".6"/>
  <circle class="pulse" cx="958" cy="50" r="4.5" fill="{LIME}"/>
  <text x="972" y="55" {MONO.attrs(12, LIME, 1.2)}>OPEN TO INTERNSHIPS</text>
</g>

<!-- name -->
<g clip-path="url(#nameClip)">{"".join(letters)}</g>
<text class="rise" {dl(.8)} x="62" y="300" {DISPLAY_M.attrs(25, "url(#nameG)", 7)}>SUBRAHMANYAM KAKUMANU</text>

<!-- rotating line -->
<text class="rise" {dl(1)} x="60" y="378" {SANS.attrs(30, TEXT)}>{lead}</text>
<g clip-path="url(#wordClip)">{rot}</g>
<text class="rise" {dl(1.1)} x="60" y="430" {SANS.attrs(17, MUTED)}>Third-year Cyber Security student. I break things to understand them,</text>
<text class="rise" {dl(1.15)} x="60" y="454" {SANS.attrs(17, MUTED)}>then build the tools that defend them.</text>
{"".join(stat_svg)}

<!-- portrait -->
<g class="pop" {dl(.4)}>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#disc)"/>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#dots)"/>
  <circle class="ring spin" cx="{cx}" cy="{cy}" r="{r + 22}" fill="none" stroke="{LIME}" stroke-width="2" stroke-opacity=".7"/>
  <circle cx="{cx}" cy="{cy}" r="{r + 48}" fill="none" stroke="#fff" stroke-opacity=".1"/>
  <circle r="5" fill="{CYAN}"><animateMotion dur="9s" repeatCount="indefinite" path="M{cx} {cy - r - 48}a{r + 48} {r + 48} 0 1 1 -0.1 0z"/></circle>
  <g clip-path="url(#pop)"><image href="{uri}" xlink:href="{uri}" x="{ix:.1f}" y="{iy:.1f}" width="{iw:.1f}" height="{ih:.1f}"/></g>
</g>
<g class="fade" {dl(1.4)}>{"".join(chips)}</g>
</svg>'''
    write("hero.svg", svg)


# ------------------------------------------------------------------ marquee
def marquee_row(words: list[str], font: Font, size: float, fill: str, y: float, speed: float, reverse: bool,
                star: str, outline: bool = False, total_w: float = 1400) -> tuple[str, str]:
    gap = size * 1.1
    items, x = [], 0.0
    for w in words:
        if outline:
            items.append(f'<text x="{x:.1f}" y="{y}" {font.attrs(size, "none")} stroke="{fill}" stroke-width="1.2">{escape(w)}</text>')
        else:
            items.append(f'<text x="{x:.1f}" y="{y}" {font.attrs(size, fill)}>{escape(w)}</text>')
        x += font.width(w, size) + gap
        items.append(sparkle(x - gap / 2, y - size * 0.36, size * 0.32, star))
    period = x
    reps = math.ceil((total_w + period) / period)
    seq = "".join(f'<g transform="translate({k * period:.1f} 0)">{"".join(items)}</g>' for k in range(reps))
    name = f"mq{abs(hash((y, reverse))) % 10000}"
    dur = period / speed
    frm, to = (f"-{period:.1f}px", "0px") if reverse else ("0px", f"-{period:.1f}px")
    css = f".{name}{{animation:{name} {dur:.1f}s linear infinite}}@keyframes {name}{{from{{transform:translateX({frm})}}to{{transform:translateX({to})}}}}"
    return f'<g class="{name}">{seq}</g>', css


def build_marquee() -> None:
    W, H = 1200, 170
    top = ["CYBERSECURITY", "NETWORK SECURITY", "APPLIED CRYPTOGRAPHY", "AI / ML", "CTF PLAYER"]
    bot = ["SECURE BACKENDS", "THREAT DETECTION", "POST-QUANTUM", "FULL-STACK", "OPEN SOURCE"]
    r1, c1 = marquee_row(top, DISPLAY, 26, BG, 95, 70, False, BG, total_w=1500)
    r2, c2 = marquee_row(bot, DISPLAY, 26, TEXT, 98, 55, True, VIOLET, outline=True, total_w=1500)
    svg = f'''{svg_open(W, H, "Cybersecurity, network security, applied cryptography, AI/ML, CTF player, secure backends, threat detection")}
{style(DISPLAY, extra=c1 + c2)}
<rect width="{W}" height="{H}" fill="{BG}"/>
<g transform="rotate(2.5 600 85)"><rect x="-100" y="62" width="1400" height="52" fill="#15151F"/><g transform="translate(-100 0)">{r2}</g></g>
<g transform="rotate(-2.5 600 85)"><rect x="-100" y="59" width="1400" height="52" fill="{LIME}"/><g transform="translate(-100 0)">{r1}</g></g>
</svg>'''
    write("marquee.svg", svg)


# ------------------------------------------------------------------ section header
def header(num: str, title: str, aside: str, y: float = 70) -> str:
    return f'''<text class="rise" x="40" y="{y}" {MONO.attrs(13, LIME, 2)}>{num}</text>
<text class="rise" {dl(.1)} x="80" y="{y + 2}" {DISPLAY.attrs(44, TEXT)}>{escape(title)}</text>
<text class="fade" {dl(.4)} x="1160" y="{y}" text-anchor="end" {MONO.attrs(11.5, MUTED, 1.6)}>{escape(aside)}</text>
<rect class="grow" {dl(.3)} x="40" y="{y + 26}" width="1120" height="1" fill="{EDGE}"/>
<rect class="grow" {dl(.5)} x="40" y="{y + 25}" width="90" height="3" fill="{LIME}"/>'''


def tile(x: float, y: float, w: float, h: float, delay: float, glow: str, inner: str) -> str:
    gid = f"tg{int(x)}{int(y)}"
    return f'''<g class="rise" {dl(delay)}>
  <radialGradient id="{gid}" cx="100%" cy="0%" r="90%"><stop offset="0" stop-color="{glow}" stop-opacity=".16"/><stop offset="1" stop-color="{glow}" stop-opacity="0"/></radialGradient>
  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="22" fill="{PANEL}"/>
  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="22" fill="url(#{gid})"/>
  <rect x="{x + .5}" y="{y + .5}" width="{w - 1}" height="{h - 1}" rx="21.5" fill="none" stroke="{EDGE}"/>
  {inner}
</g>'''


def tile_head(x: float, y: float, ic: str, color: str, title: str, desc: str, w: float, delay: float) -> str:
    lines = wrap(desc, SANS, 14.5, w - 56)
    desc_svg = "".join(f'<text x="{x + 28}" y="{y + 124 + i * 21}" {SANS.attrs(14.5, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))
    return f'''<rect x="{x + 28}" y="{y + 28}" width="40" height="40" rx="11" fill="{color}" fill-opacity=".12" stroke="{color}" stroke-opacity=".4"/>
{icon(ic, x + 37, y + 37, 22, color, cls="draw", delay=delay + .3)}
<text x="{x + 28}" y="{y + 96}" {DISPLAY_M.attrs(21, TEXT)}>{escape(title)}</text>
{desc_svg}'''


# ------------------------------------------------------------------ what I do (bento)
def build_bento() -> None:
    W, H = 1200, 800
    parts = []

    # T1 network security: scrolling waveform + alert
    x, y, w, h = 40, 140, 560, 310
    wave_pts, step = [], 8
    for i in range(0, 161):
        px = i * step
        v = math.sin(i * 0.45) * 10 + math.sin(i * 0.13) * 6
        if i % 37 in (18, 19):
            v = -48 if i % 37 == 18 else 40
        wave_pts.append(f"{px},{v:.1f}")
    period = 37 * step
    wave = " ".join(wave_pts)
    t1 = tile_head(x, y, "radar", CYAN, "Network Security", "Live packet capture, traffic dashboards and rule-based attack detection: port scans, SYN/ARP/DNS floods.", 300, .1)
    t1 += f'''<clipPath id="wclip"><rect x="{x + 300}" y="{y + 40}" width="{w - 330}" height="200" rx="14"/></clipPath>
<rect x="{x + 300}" y="{y + 40}" width="{w - 330}" height="200" rx="14" fill="#0a0a12" stroke="{EDGE}"/>
<g clip-path="url(#wclip)">
  <path d="M{x + 300} {y + 140}h{w - 330}M{x + 300} {y + 90}h{w - 330}M{x + 300} {y + 190}h{w - 330}" stroke="#fff" stroke-opacity=".05"/>
  <g transform="translate({x + 300} {y + 140})"><polyline class="wv" points="{wave}" fill="none" stroke="{CYAN}" stroke-width="2"/></g>
</g>
<g class="pulse" style="animation-duration:2.4s">
  <rect x="{x + 316}" y="{y + 256}" width="170" height="28" rx="14" fill="{PINK}" fill-opacity=".14" stroke="{PINK}" stroke-opacity=".6"/>
  <circle cx="{x + 332}" cy="{y + 270}" r="4" fill="{PINK}"/>
  <text x="{x + 344}" y="{y + 274}" {MONO.attrs(11, PINK, 1)}>ALERT · PORT SCAN</text>
</g>
<text x="{x + w - 30}" y="{y + 274}" text-anchor="end" {MONO.attrs(11, MUTED, 1)}>pkts/s</text>'''
    parts.append(tile(x, y, w, h, .1, CYAN, t1))
    wave_css = f".wv{{animation:wv 3s linear infinite}}@keyframes wv{{to{{transform:translateX(-{period}px)}}}}"

    # T2 cryptography: rotating lattice + algorithm swap
    x, y, w, h = 620, 140, 260, 310
    lattice = "".join(f'<circle cx="{(i - 2) * 24}" cy="{(j - 2) * 24}" r="2" fill="{LIME}" opacity="{.25 + .1 * ((i + j) % 3)}"/>' for i in range(5) for j in range(5))
    t2 = tile_head(x, y, "key-round", LIME, "Cryptography", "Post-quantum migration and crypto-agility tooling.", w, .2)
    t2 += f'''<g transform="translate({x + 130} {y + 228})"><g class="spin-r">{lattice}</g></g>
<rect x="{x + 54}" y="{y + 210}" width="152" height="36" rx="10" fill="{BG}" stroke="{LIME}" stroke-opacity=".5"/>
<text class="algA" x="{x + 130}" y="{y + 233}" text-anchor="middle" {MONO.attrs(13, TEXT, 1)}>RSA-2048</text>
<text class="algB" x="{x + 130}" y="{y + 233}" text-anchor="middle" {MONO.attrs(13, LIME, 1)} opacity="0">ML-KEM-768</text>'''
    parts.append(tile(x, y, w, h, .2, LIME, t2))

    # T3 AI/ML: neural net with travelling pulses
    x, y, w, h = 900, 140, 260, 310
    layers = [[(x + 60, y + 196 + k * 34) for k in range(3)], [(x + 130, y + 180 + k * 33) for k in range(4)], [(x + 200, y + 213 + k * 34) for k in range(2)]]
    edges, pulses = [], []
    n = 0
    for a, b in zip(layers, layers[1:]):
        for (x1, y1) in a:
            for (x2, y2) in b:
                edges.append(f'<path id="nn{n}" d="M{x1} {y1}L{x2} {y2}"/>')
                if n % 3 == 0:
                    pulses.append(f'<circle r="2.6" fill="{CYAN}"><animateMotion dur="1.8s" begin="{(n * .23) % 1.8:.2f}s" repeatCount="indefinite"><mpath href="#nn{n}" xlink:href="#nn{n}"/></animateMotion></circle>')
                n += 1
    nodes = "".join(f'<circle class="pulse" style="animation-delay:{i * .2:.1f}s;animation-duration:2.6s" cx="{px}" cy="{py}" r="6" fill="{PANEL}" stroke="{CYAN}" stroke-width="2"/>' for i, (px, py) in enumerate(p for l in layers for p in l))
    t3 = tile_head(x, y, "brain-circuit", CYAN, "AI / ML", "ML monitoring, incident investigation and churn models.", w, .3)
    t3 += f'<g stroke="#fff" stroke-opacity=".12" fill="none">{"".join(edges)}</g>{"".join(pulses)}{nodes}'
    parts.append(tile(x, y, w, h, .3, CYAN, t3))

    # T4 CTF wins
    x, y, w, h = 40, 470, 360, 290
    wins = [("2nd place", "Inception CTF · VIT Bhopal", "trophy", LIME), ("2nd place", "HackZero CTF · VIT Bhopal", "trophy", LIME), ("Top 8%", "TryHackMe · 64+ labs", "shield-check", VIOLET)]
    rows = "".join(f'''<g class="rise" {dl(.6 + i * .15)}>
  <rect x="{x + 28}" y="{y + 108 + i * 56}" width="{w - 56}" height="46" rx="12" fill="#ffffff" fill-opacity=".03" stroke="{EDGE}"/>
  {icon(ic, x + 42, y + 119 + i * 56, 22, col)}
  <text x="{x + 76}" y="{y + 128 + i * 56}" {SANS_B.attrs(14.5, TEXT)}>{escape(a)}</text>
  <text x="{x + 76}" y="{y + 145 + i * 56}" {MONO.attrs(11, MUTED)}>{escape(b)}</text>
</g>''' for i, (a, b, ic, col) in enumerate(wins))
    t4 = f'''<rect x="{x + 28}" y="{y + 28}" width="40" height="40" rx="11" fill="{LIME}" fill-opacity=".12" stroke="{LIME}" stroke-opacity=".4"/>
{icon("flag", x + 37, y + 37, 22, LIME, cls="draw", delay=.7)}
<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>CTF &amp; Offense</text>{rows}'''
    parts.append(tile(x, y, w, h, .4, LIME, t4))

    # T5 secure backends: code lines typing in
    x, y, w, h = 420, 470, 360, 290
    code = [("@PreAuthorize", "(\"hasRole('ADMIN')\")", VIOLET), ("String jwt", " = tokens.issue(user);", CYAN), ("String hash", " = bcrypt.encode(pw);", LIME), ("@Version", " long version;", PINK)]
    code_svg, cy0 = [], y + 128
    for i, (a, b, col) in enumerate(code):
        cw = MONO.width(a + b, 12.5)
        code_svg.append(f'''<clipPath id="cl{i}"><rect x="{x + 44}" y="{cy0 + i * 26 - 14}" height="20" width="{cw + 4:.0f}">
  <animate attributeName="width" values="0;{cw + 4:.0f};{cw + 4:.0f};0" keyTimes="0;{.08 + i * .08:.2f};.85;1" dur="8s" begin="{.8}s" repeatCount="indefinite" calcMode="spline" keySplines=".5 0 .5 1;0 0 1 1;.5 0 .5 1"/></rect></clipPath>
<text x="{x + 28}" y="{cy0 + i * 26}" {MONO.attrs(12, MUTED)}>{i + 1}</text>
<text clip-path="url(#cl{i})" x="{x + 46}" y="{cy0 + i * 26}" {MONO.attrs(12.5, col)}>{escape(a)}<tspan fill="{TEXT}">{escape(b)}</tspan></text>''')
    t5 = f'''<rect x="{x + 28}" y="{y + 28}" width="40" height="40" rx="11" fill="{VIOLET}" fill-opacity=".12" stroke="{VIOLET}" stroke-opacity=".4"/>
{icon("code-xml", x + 37, y + 37, 22, VIOLET, cls="draw", delay=.8)}
<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>Secure Backends</text>
<rect x="{x + 20}" y="{y + 106}" width="{w - 40}" height="118" rx="12" fill="#0a0a12" stroke="{EDGE}"/>
{"".join(code_svg)}
<text x="{x + 28}" y="{y + 256}" {SANS.attrs(14, MUTED)}>JWT auth, RBAC and concurrency-safe APIs.</text>'''
    parts.append(tile(x, y, w, h, .5, VIOLET, t5))

    # T6 right now
    x, y, w, h = 800, 470, 360, 290
    now = ["Threat detection: log analysis and mapping attack techniques",
           "ModelOps: live recovery gated on human approval",
           "Looking for a security internship"]
    now_svg, ny = [], y + 124
    for i, item in enumerate(now):
        lines = wrap(item, SANS, 14.5, w - 90)
        now_svg.append(f'<g class="rise" {dl(.8 + i * .15)}>' + sparkle(x + 38, ny - 5, 6, PINK if i == 2 else LIME)
                       + "".join(f'<text x="{x + 56}" y="{ny + k * 20}" {SANS.attrs(14.5, TEXT if i == 2 else MUTED)}>{escape(l)}</text>' for k, l in enumerate(lines)) + "</g>")
        ny += 20 * len(lines) + 18
    t6 = f'''<g><circle class="pulse" cx="{x + 40}" cy="{y + 46}" r="7" fill="{PINK}"/><circle cx="{x + 40}" cy="{y + 46}" r="13" fill="none" stroke="{PINK}" stroke-opacity=".4"/></g>
<text x="{x + 62}" y="{y + 51}" {MONO.attrs(12, PINK, 2)}>RIGHT NOW</text>
<text x="{x + 28}" y="{y + 92}" {DISPLAY_M.attrs(21, TEXT)}>Currently</text>{"".join(now_svg)}'''
    parts.append(tile(x, y, w, h, .6, PINK, t6))

    svg = f'''{svg_open(W, H, "What I do: network security, cryptography, AI/ML, CTF (2nd place Inception CTF and HackZero CTF, top 8% TryHackMe), secure backends")}
{style(DISPLAY, DISPLAY_M, SANS, SANS_B, MONO, extra=wave_css + """
.algA{animation:algA 5s ease-in-out infinite}.algB{animation:algB 5s ease-in-out infinite}
@keyframes algA{0%,40%{opacity:1}50%,90%{opacity:0}100%{opacity:1}}
@keyframes algB{0%,40%{opacity:0}50%,90%{opacity:1}100%{opacity:0}}
""")}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("01", "WHAT I DO", "THE SHORT VERSION")}
{"".join(parts)}
</svg>'''
    write("what-i-do.svg", svg)


# ------------------------------------------------------------------ projects
PROJECTS = [
    ("01", "NetScope", "PACKET SNIFFER · TRAFFIC ANALYZER", CYAN,
     "Desktop tool for live packet capture with real-time dashboards and rule-based attack detection.",
     ["Python", "Scapy", "PySide6", "PyQtGraph", "SQLite"], "bars"),
    ("02", "CryptoNex", "POST-QUANTUM MIGRATION PLATFORM", LIME,
     "11-phase static analyzer that inventories crypto usage in a codebase and plans the move to post-quantum algorithms.",
     ["Python", "FastAPI", "SQLAlchemy", "React", "TypeScript"], "scan"),
    ("03", "MatchForge", "SECURE MATCHMAKING BACKEND", VIOLET,
     "REST backend with JWT auth, role-based access control and concurrency-safe operations.",
     ["Java 21", "Spring Boot", "Spring Security", "PostgreSQL", "Docker"], "match"),
    ("04", "ModelOps", "ML INCIDENT INVESTIGATION", PINK,
     "Monitors ML models, detects incidents and runs evidence-backed investigations with human approval.",
     ["Python", "FastAPI", "MLflow", "React", "MCP"], "anomaly"),
]


def project_art(kind: str, color: str) -> str:
    ox, oy = 360, 40  # art box top-left, 200 x 130
    if kind == "bars":
        out = []
        for i in range(10):
            vals = [20 + ((i * 37 + k * 53) % 90) for k in range(5)]
            vs = ";".join(str(v) for v in vals + vals[:1])
            ys = ";".join(str(oy + 120 - v) for v in vals + vals[:1])
            out.append(f'<rect x="{ox + 8 + i * 19}" y="{oy + 120 - vals[0]}" width="12" height="{vals[0]}" rx="3" fill="{color}" opacity="{.35 + .06 * i:.2f}">'
                       f'<animate attributeName="height" values="{vs}" dur="{2.4 + (i % 3) * .4:.1f}s" repeatCount="indefinite"/>'
                       f'<animate attributeName="y" values="{ys}" dur="{2.4 + (i % 3) * .4:.1f}s" repeatCount="indefinite"/></rect>')
        return "".join(out)
    if kind == "scan":
        bars = "".join(f'<rect x="{ox + 10 + (i % 2) * 14}" y="{oy + 12 + i * 18}" width="{150 - (i * 23) % 70}" height="7" rx="3.5" fill="#fff" opacity=".14"/>' for i in range(6))
        hits = "".join(f'<rect class="hit" style="animation-delay:{d}s" x="{ox + 10 + (i % 2) * 14}" y="{oy + 12 + i * 18}" width="{150 - (i * 23) % 70}" height="7" rx="3.5" fill="{PINK}" opacity="0"/>' for i, d in [(1, .6), (4, 1.6)])
        return (bars + hits + f'<g class="scanbar"><rect x="{ox}" y="{oy}" width="190" height="2" fill="{color}"/>'
                f'<rect x="{ox}" y="{oy - 24}" width="190" height="24" fill="url(#scanG)"/></g>')
    if kind == "match":
        cx, cy = ox + 100, oy + 64
        return (f'<circle cx="{cx}" cy="{cy}" r="52" fill="none" stroke="#fff" stroke-opacity=".1" stroke-dasharray="4 6"/>'
                f'<g><animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="8s" repeatCount="indefinite"/>'
                f'<circle cx="{cx - 52}" cy="{cy}" r="12" fill="{PANEL}" stroke="{color}" stroke-width="2"/><circle cx="{cx + 52}" cy="{cy}" r="12" fill="{PANEL}" stroke="{CYAN}" stroke-width="2"/>'
                f'<path class="pulse" d="M{cx - 40} {cy}H{cx + 40}" stroke="{color}" stroke-dasharray="3 5"/></g>'
                f'<circle cx="{cx}" cy="{cy}" r="20" fill="{color}" fill-opacity=".15" stroke="{color}"/>' + icon("lock", cx - 10, cy - 10, 20, color))
    # anomaly
    pts = "M{0} {1}".format(ox, oy + 90) + "".join(f" L{ox + i * 12} {oy + 90 - (math.sin(i * .9) * 8) - (52 if i == 11 else 0):.0f}" for i in range(1, 17))
    return (f'<path d="M{ox} {oy + 110}H{ox + 192}" stroke="#fff" stroke-opacity=".12"/>'
            f'<path class="draw" pathLength="1" style="animation-duration:2.6s" d="{pts}" fill="none" stroke="{color}" stroke-width="2"/>'
            f'<circle cx="{ox + 132}" cy="{oy + 38}" r="5" fill="{color}"/>'
            f'<circle class="ping" cx="{ox + 132}" cy="{oy + 38}" r="5" fill="none" stroke="{color}" stroke-width="2"/>')


def build_projects() -> None:
    W, H = 590, 390
    for num, name, sub, color, summary, stack, art in PROJECTS:
        lines = wrap(summary, SANS, 15.5, W - 64)[:3]
        sum_svg = "".join(f'<text class="rise" {dl(.35 + i * .06)} x="32" y="{262 + i * 22}" {SANS.attrs(15.5, MUTED)}>{escape(l)}</text>' for i, l in enumerate(lines))
        pills, px = [], 32.0
        for i, s in enumerate(stack):
            pw = MONO.width(s, 11.5) + 22
            if px + pw > W - 32:
                break
            pills.append(f'<g class="rise" {dl(.5 + i * .06)}><rect x="{px:.1f}" y="{H - 54}" width="{pw:.1f}" height="26" rx="13" fill="{color}" fill-opacity=".08" stroke="{color}" stroke-opacity=".35"/>'
                         f'<text x="{px + 11:.1f}" y="{H - 37}" {MONO.attrs(11.5, TEXT)}>{escape(s)}</text></g>')
            px += pw + 8
        svg = f'''{svg_open(W, H, f"{name} — {summary}")}
{style(DISPLAY, SANS, MONO, extra="""
.scanbar{animation:scanbar 3.2s cubic-bezier(.6,0,.4,1) infinite}@keyframes scanbar{from{transform:translateY(0)}to{transform:translateY(118px)}}
.hit{animation:hit 3.2s steps(1) infinite}@keyframes hit{0%,20%{opacity:0}21%,60%{opacity:.9}61%,100%{opacity:0}}
.ping{transform-box:fill-box;transform-origin:center;animation:ping 1.8s ease-out infinite}@keyframes ping{from{transform:scale(1);opacity:1}to{transform:scale(4);opacity:0}}
""")}
<defs>
  <radialGradient id="glow" cx="90%" cy="0%" r="90%"><stop offset="0" stop-color="{color}" stop-opacity=".22"/><stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>
  <linearGradient id="scanG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{color}" stop-opacity="0"/><stop offset="1" stop-color="{color}" stop-opacity=".25"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" rx="26" fill="{PANEL}"/>
<rect width="{W}" height="{H}" rx="26" fill="url(#glow)"/>
<rect x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="25.25" fill="none" stroke="{EDGE}" stroke-width="1.5"/>
<rect class="run" x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="25.25" fill="none" stroke="{color}" stroke-width="1.5" pathLength="1"/>
<text class="rise" x="32" y="54" {MONO.attrs(13, color, 2)}>{num}</text>
<g class="fade" {dl(.2)}>{project_art(art, color)}</g>
<g class="pop" {dl(.3)}><circle cx="{W - 48}" cy="48" r="22" fill="{color}"/>{icon("arrow-up-right", W - 59, 37, 22, BG, sw=2.4)}</g>
<text class="rise" {dl(.15)} x="32" y="208" {DISPLAY.attrs(38, TEXT)}>{escape(name)}</text>
<text class="rise" {dl(.25)} x="32" y="232" {MONO.attrs(11.5, color, 1.6)}>{escape(sub)}</text>
{sum_svg}
{"".join(pills)}
</svg>'''
        write(f"work/{name.lower()}.svg", svg)

    W2, H2 = 1200, 120
    svg = f'''{svg_open(W2, H2, "Selected work")}
{style(DISPLAY, MONO)}
<rect width="{W2}" height="{H2}" fill="{BG}"/>
{header("02", "SELECTED WORK", "CLICK A CARD TO OPEN THE REPO", y=62)}
</svg>'''
    write("work/header.svg", svg)


# ------------------------------------------------------------------ stack
STACK = [
    ["Python", "Java", "C", "SQL", "TypeScript", "JavaScript", "Solidity", "Nmap", "Wireshark", "Scapy", "Linux"],
    ["FastAPI", "Flask", "Spring Boot", "Spring Security", "PostgreSQL", "SQLite", "SQLAlchemy", "MLflow", "XGBoost", "SHAP"],
    ["React", "Next.js", "Docker", "Git", "GitHub Actions", "pytest", "JUnit", "Testcontainers", "AWS VPC & IAM", "Raspberry Pi"],
]


def build_stack() -> None:
    W, H = 1200, 400
    colors = [LIME, CYAN, VIOLET]
    rows, css = [], []
    for r, (items, col) in enumerate(zip(STACK, colors)):
        y = 150 + r * 76
        x, pills = 0.0, []
        for it in items:
            pw = SANS_B.width(it, 17) + 44
            pills.append(f'<rect x="{x:.1f}" y="{y}" width="{pw:.1f}" height="52" rx="26" fill="{col}" fill-opacity=".06" stroke="{col}" stroke-opacity=".35"/>'
                         f'<circle cx="{x + 22:.1f}" cy="{y + 26}" r="4" fill="{col}"/>'
                         f'<text x="{x + 34:.1f}" y="{y + 32}" {SANS_B.attrs(17, TEXT)}>{escape(it)}</text>')
            x += pw + 14
        period = x
        reps = math.ceil((W + period) / period) + 1
        seq = "".join(f'<g transform="translate({k * period:.1f} 0)">{"".join(pills)}</g>' for k in range(reps))
        rev = r % 2 == 1
        frm, to = (-period, 0) if rev else (0, -period)
        css.append(f".s{r}{{animation:s{r} {period / (32 + r * 6):.1f}s linear infinite}}@keyframes s{r}{{from{{transform:translateX({frm:.1f}px)}}to{{transform:translateX({to:.1f}px)}}}}")
        rows.append(f'<g class="s{r}">{seq}</g>')
    svg = f'''{svg_open(W, H, "Stack: " + ", ".join(i for row in STACK for i in row))}
{style(DISPLAY, SANS_B, MONO, extra="".join(css))}
<defs>
  <linearGradient id="edge" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".08" stop-color="#fff"/><stop offset=".92" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
  <mask id="fadeX"><rect width="{W}" height="{H}" fill="url(#edge)"/></mask>
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("03", "THE STACK", "TOOLS I SHIP WITH")}
<g mask="url(#fadeX)">{"".join(rows)}</g>
</svg>'''
    write("stack.svg", svg)


# ------------------------------------------------------------------ stats
def odometer(value: int, x: float, y: float, font: Font, size: float, fill: str, delay: float, uid: str) -> tuple[str, str, float]:
    """Digits that roll up to `value`, like a mechanical counter."""
    digits = str(value)
    cw = max(font.width(str(d), size) for d in range(10))
    lh = size * 1.15
    parts, css = [f'<clipPath id="{uid}"><rect x="{x}" y="{y - size}" width="{cw * len(digits) + 4:.0f}" height="{size * 1.2:.0f}"/></clipPath><g clip-path="url(#{uid})">'], []
    for i, ch in enumerate(digits):
        dgt = int(ch)
        stack = "".join(f'<text x="{x + i * cw + cw / 2:.1f}" y="{y + k * lh:.1f}" text-anchor="middle" {font.attrs(size, fill)}>{k % 10}</text>' for k in range(10 + dgt + 1))
        target = -(10 + dgt) * lh
        name = f"{uid}d{i}"
        css.append(f".{name}{{animation:{name} {1.8 + i * .35:.2f}s cubic-bezier(.2,.8,.15,1) {delay:.2f}s both}}"
                   f"@keyframes {name}{{from{{transform:translateY(0)}}to{{transform:translateY({target:.1f}px)}}}}")
        parts.append(f'<g class="{name}" transform="translate(0 {target:.1f})">{stack}</g>')
    parts.append("</g>")
    return "".join(parts), "".join(css), cw * len(digits)


def build_stats(s: dict) -> None:
    W, H = 1200, 600
    css = []
    parts = []

    # S1: contributions odometer + languages
    x, y, w, h = 40, 140, 420, 420
    odo, c, ow = odometer(s["contributions"], x + 32, y + 150, DISPLAY, 92, LIME, .4, "oc")
    css.append(c)
    langs = s["languages"] or [["n/a", 1]]
    total = sum(v for _, v in langs) or 1
    lcol = [LIME, CYAN, VIOLET, PINK, MUTED]
    bar, legend, lx, ly = [], [], x + 32.0, y + 344
    bx = x + 32.0
    for i, (n, v) in enumerate(langs):
        bw = (w - 64) * v / total
        bar.append(f'<rect class="grow" {dl(1 + i * .12)} x="{bx:.1f}" y="{y + 312}" width="{max(bw - 3, 2):.1f}" height="10" rx="5" fill="{lcol[i]}"/>')
        bx += bw
        label = f"{n} {100 * v / total:.0f}%"
        lw = MONO.width(label, 11) + 26
        if lx + lw > x + w - 20:
            lx, ly = x + 32.0, ly + 22
        legend.append(f'<g class="fade" {dl(1.3 + i * .1)}><circle cx="{lx + 5:.1f}" cy="{ly - 4}" r="4.5" fill="{lcol[i]}"/><text x="{lx + 15:.1f}" y="{ly}" {MONO.attrs(11, MUTED)}>{escape(label)}</text></g>')
        lx += lw
    s1 = f'''{odo}
<text x="{x + 32}" y="{y + 60}" {MONO.attrs(11.5, MUTED, 1.6)}>CONTRIBUTIONS · LAST 12 MONTHS</text>
<text class="fade" {dl(1)} x="{x + 32}" y="{y + 196}" {SANS.attrs(15, MUTED)}><tspan fill="{TEXT}" font-weight="600">{s["commits"]}</tspan> commits  ·  <tspan fill="{TEXT}" font-weight="600">{s["prs"]}</tspan> pull requests</text>
<rect x="{x + 32}" y="{y + 232}" width="{w - 64}" height="1" fill="{EDGE}"/>
<text x="{x + 32}" y="{y + 290}" {MONO.attrs(11.5, MUTED, 1.6)}>LANGUAGES · OWNED PUBLIC REPOS</text>
<rect x="{x + 32}" y="{y + 312}" width="{w - 64}" height="10" rx="5" fill="#fff" fill-opacity=".05"/>
{"".join(bar)}{"".join(legend)}'''
    parts.append(tile(x, y, w, h, .1, LIME, s1))

    # S2: streak ring
    x, y, w, h = 480, 140, 330, 200
    longest = max(s["longest_streak"], 1)
    frac = min(1.0, s["current_streak"] / longest)
    rcx, rcy, rr = x + 78, y + 100, 50
    circ = 2 * math.pi * rr
    css.append(f".ring{{animation:ring 1.8s cubic-bezier(.2,.8,.2,1) .6s both}}@keyframes ring{{from{{stroke-dashoffset:{circ:.1f}}}to{{stroke-dashoffset:{circ * (1 - frac):.1f}}}}}")
    s2 = f'''<circle cx="{rcx}" cy="{rcy}" r="{rr}" fill="none" stroke="#fff" stroke-opacity=".07" stroke-width="10"/>
<circle class="ring" cx="{rcx}" cy="{rcy}" r="{rr}" fill="none" stroke="{CYAN}" stroke-width="10" stroke-linecap="round" stroke-dasharray="{circ:.1f}" stroke-dashoffset="{circ * (1 - frac):.1f}" transform="rotate(-90 {rcx} {rcy})"/>
{icon("flame", rcx - 13, rcy - 13, 26, CYAN)}
<text x="{x + 156}" y="{y + 66}" {MONO.attrs(11.5, MUTED, 1.6)}>CURRENT STREAK</text>
<text x="{x + 156}" y="{y + 118}" {DISPLAY.attrs(46, TEXT)}>{s["current_streak"]}<tspan {DISPLAY_M.attrs(16, MUTED)}> {"day" if s["current_streak"] == 1 else "days"}</tspan></text>
<text x="{x + 156}" y="{y + 146}" {MONO.attrs(11, MUTED)}>best: {s["longest_streak"]} days</text>'''
    parts.append(tile(x, y, w, h, .2, CYAN, s2))

    # S3: repos / stars / followers
    x, y, w, h = 830, 140, 330, 200
    trio = [("folder-git-2", s["public_repos"], "REPOS", VIOLET), ("star", s["stars"], "STARS", LIME), ("users", s["followers"], "FOLLOWERS", PINK)]
    s3 = "".join(f'''{icon(ic, x + 30 + i * 100, y + 36, 22, col)}
<text x="{x + 30 + i * 100}" y="{y + 120}" {DISPLAY.attrs(40, TEXT)}>{val}</text>
<text x="{x + 30 + i * 100}" y="{y + 146}" {MONO.attrs(10.5, MUTED, 1.4)}>{lab}</text>''' for i, (ic, val, lab, col) in enumerate(trio))
    parts.append(tile(x, y, w, h, .3, VIOLET, s3))

    # S4: heatmap of recent weeks
    x, y, w, h = 480, 360, 680, 200
    days = s["days"]
    weeks = 34
    cell, gap = 14, 4
    # the calendar starts on a Sunday, so slicing on whole weeks keeps rows = weekdays
    partial = len(days) % 7 or 7
    start = max(0, len(days) - partial - (weeks - 1) * 7)
    recent = days[start:]
    peak = max(recent) if recent and max(recent) else 1
    cells = []
    for i, v in enumerate(recent):
        col_i, row_i = divmod(i, 7)
        if col_i >= weeks:
            break
        lvl = 0 if v == 0 else min(4, 1 + int(3 * v / peak))
        fill = "#ffffff" if lvl == 0 else LIME
        op = [.05, .3, .55, .8, 1][lvl]
        cells.append(f'<rect class="cell" style="animation-delay:{.5 + col_i * .025 + row_i * .02:.2f}s" x="{x + 28 + col_i * (cell + gap)}" y="{y + 56 + row_i * (cell + gap)}" width="{cell}" height="{cell}" rx="3.5" fill="{fill}" fill-opacity="{op}"/>')
    css.append(".cell{transform-box:fill-box;transform-origin:center;animation:cell .5s cubic-bezier(.3,1.6,.5,1) both}@keyframes cell{from{transform:scale(0)}to{transform:none}}"
               f".sweep{{animation:sweep 6s cubic-bezier(.6,0,.4,1) 2s infinite}}@keyframes sweep{{0%{{transform:translateX(0);opacity:0}}10%{{opacity:1}}90%{{opacity:1}}100%{{transform:translateX({weeks * (cell + gap)}px);opacity:0}}}}")
    s4 = f'''<text x="{x + 28}" y="{y + 38}" {MONO.attrs(11.5, MUTED, 1.6)}>LAST {weeks} WEEKS</text>
<g class="fade" {dl(.5)}><text x="{x + w - 28}" y="{y + 38}" text-anchor="end" {MONO.attrs(11, MUTED)}>less</text></g>
{"".join(cells)}
<defs><linearGradient id="sw" x1="0" x2="1"><stop offset="0" stop-color="{LIME}" stop-opacity="0"/><stop offset="1" stop-color="{LIME}" stop-opacity=".35"/></linearGradient></defs>
<rect class="sweep" x="{x + 28 - 30}" y="{y + 52}" width="30" height="{7 * (cell + gap)}" fill="url(#sw)"/>'''
    # replace "less" placeholder with a small legend
    legend = "".join(f'<rect x="{x + w - 28 - (5 - k) * 18 + 4}" y="{y + 27}" width="{cell}" height="{cell}" rx="3.5" fill="{"#ffffff" if k == 0 else LIME}" fill-opacity="{[.05, .3, .55, .8, 1][k]}"/>' for k in range(5))
    s4 = s4.replace(f'<g class="fade" {dl(.5)}><text x="{x + w - 28}" y="{y + 38}" text-anchor="end" {MONO.attrs(11, MUTED)}>less</text></g>',
                    f'<g class="fade" {dl(.5)}><text x="{x + w - 28 - 5 * 18 - 4}" y="{y + 38}" text-anchor="end" {MONO.attrs(11, MUTED)}>less</text>{legend}</g>')
    parts.append(tile(x, y, w, h, .4, LIME, s4))

    svg = f'''{svg_open(W, H, f"Live GitHub stats: {s['contributions']} contributions in the last year, {s['commits']} commits, current streak {s['current_streak']} days, {s['public_repos']} public repositories")}
{style(DISPLAY, DISPLAY_M, SANS, MONO, extra="".join(css))}
<rect width="{W}" height="{H}" fill="{BG}"/>
{header("04", "LIVE FROM GITHUB", f"AUTO-UPDATED DAILY · {s['updated']}")}
{"".join(parts)}
</svg>'''
    write("stats.svg", svg)


# ------------------------------------------------------------------ footer CTA
def build_footer() -> None:
    W, H = 1200, 440
    big = "LET'S BUILD"
    size = 104
    while DISPLAY.width(big, size, 2) > 900:
        size -= 2
    bw = DISPLAY.width(big, size, 2)
    x0 = (W - bw) / 2
    letters, x = [], x0
    for i, ch in enumerate(big):
        letters.append(f'<text class="letter" style="animation-delay:{.1 + i * .05:.2f}s,{3 + i * .08:.2f}s" x="{x:.1f}" y="196" {DISPLAY.attrs(size, TEXT)}>{escape(ch)}</text>')
        x += DISPLAY.width(ch, size, 2)
    line2 = "something secure."
    l2w = SERIF.width(line2, 92)
    svg = f'''{svg_open(W, H, "Let's build something secure.")}
{style(DISPLAY, SERIF, MONO, extra="""
.letter{transform-box:fill-box;animation:drop .9s cubic-bezier(.2,.9,.2,1) both,wave 7s ease-in-out infinite}
@keyframes drop{from{transform:translateY(130px)}to{transform:none}}
@keyframes wave{0%,86%,100%{transform:none}90%{transform:translateY(-12px)}94%{transform:translateY(2px)}}
""")}
<defs>
  <clipPath id="bigClip"><rect x="0" y="60" width="{W}" height="160"/></clipPath>
  <linearGradient id="g2" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{LIME}"/><stop offset=".5" stop-color="{CYAN}"/><stop offset="1" stop-color="{VIOLET}"/>
    <animate attributeName="x1" values="0;-1;0" dur="8s" repeatCount="indefinite"/><animate attributeName="x2" values="1;0;1" dur="8s" repeatCount="indefinite"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{aurora(W, H, [(300, 120, 220, VIOLET, "d2", .45), (900, 300, 200, CYAN, "d1", .25), (600, 420, 160, LIME, "d3", .15)])}
{grid_floor(W, 300, H, VIOLET, opacity=.35)}
<text class="fade" x="600" y="52" text-anchor="middle" {MONO.attrs(12, LIME, 3)}>05 · END OF FILE</text>
<g clip-path="url(#bigClip)">{"".join(letters)}</g>
<text class="rise" {dl(.7)} x="600" y="292" text-anchor="middle" {SERIF.attrs(92, "url(#g2)")}>{escape(line2)}</text>
<path class="draw" style="animation-delay:1.2s" pathLength="1" d="M{600 - l2w / 2 + 20:.0f} 318 Q600 300 {600 + l2w / 2 - 20:.0f} 316" fill="none" stroke="{LIME}" stroke-width="3" stroke-linecap="round"/>
<g class="fade" {dl(1.5)}>
  {icon("map-pin", 460, 362, 16, MUTED)}
  <text x="482" y="375" {MONO.attrs(12, MUTED, 1.4)}>HYDERABAD, IN  ·  OPEN TO SECURITY INTERNSHIPS</text>
</g>
</svg>'''
    write("footer.svg", svg)


# ------------------------------------------------------------------ buttons
def build_buttons() -> None:
    specs = [("portfolio", "Portfolio", "globe", True), ("linkedin", "LinkedIn", "linkedin", False),
             ("tryhackme", "TryHackMe", "flag", False), ("email", "Email", "mail", False), ("top", "Back to top", "arrow-up", False)]
    for key, label, ic, primary in specs:
        tw = SANS_B.width(label, 15)
        w, h = 30 + 22 + 10 + tw + 26 + (26 if primary else 0), 44
        fg = BG if primary else TEXT
        arrow = icon("arrow-up-right", w - 40, 13, 18, BG, sw=2.4) if primary else ""
        svg = f'''{svg_open(int(w), h, label)}
<style>{SANS_B.face()}.sh{{animation:sh 3.6s ease-in-out infinite}}@keyframes sh{{0%,60%{{transform:translateX(0)}}100%{{transform:translateX({w + 90:.0f}px)}}}}@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}</style>
<defs><linearGradient id="s" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity="{.5 if primary else .14}"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
<clipPath id="c"><rect width="{w:.0f}" height="{h}" rx="22"/></clipPath></defs>
<rect x=".75" y=".75" width="{w - 1.5:.1f}" height="{h - 1.5}" rx="21.25" fill="{LIME if primary else PANEL}" stroke="{LIME if primary else 'rgba(255,255,255,0.18)'}" stroke-width="1.5"/>
<g clip-path="url(#c)"><rect class="sh" x="-80" width="60" height="{h}" fill="url(#s)"/></g>
{icon(ic, 24, 12, 20, fg)}
<text x="56" y="28" {SANS_B.attrs(15, fg)}>{escape(label)}</text>
{arrow}
</svg>'''
        write(f"buttons/{key}.svg", svg)


def main() -> None:
    stats = fetch_stats()
    build_hero()
    build_buttons()
    build_marquee()
    build_bento()
    build_projects()
    build_stack()
    build_stats(stats)
    build_footer()


if __name__ == "__main__":
    main()
