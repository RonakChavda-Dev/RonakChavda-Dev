#!/usr/bin/env python3
"""Generates every graphic used by the RonakChavda-Dev profile README.

    python assets/build-graphics.py --static   banner, hero card, social badges   (needs fonttools + Pillow)
    python assets/build-graphics.py --stats    GitHub stats cards + contribution graph (needs fonttools)

--stats reads only public data: github.com/users/<user>/contributions and the public REST API.
The daily workflow (.github/workflows/refresh-stats.yml) runs --stats. If any fetch or sanity
check fails, it exits before writing, so the previous cards stay in place (never a broken image).
"""
import argparse, base64, datetime as dt, io, json, os, re, sys, urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
USER = "RonakChavda-Dev"

# Silver Gelatin palette + pure black/white (see details.md)
BLACK, INK, ACCENT, SUPPORT, MID, PAPER, WHITE = "#000000", "#060709", "#23262B", "#4D535C", "#AEB4BD", "#FAFBFF", "#FFFFFF"
# Obsidian tones, used only to tell language segments apart
OBS_ACCENT, OBS_MID, OBS_SUPPORT = "#8B80A1", "#CCC6D9", "#322D41"


def num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------- type → outlines
class Face:
    """Draws text as SVG outlines (fonts can't load inside README images)."""

    def __init__(self, filename):
        self.font = TTFont(ASSETS / "fonts" / filename)
        self.glyphs = self.font.getGlyphSet()
        self.cmap = self.font.getBestCmap()
        self.upm = self.font["head"].unitsPerEm
        self.hmtx = self.font["hmtx"]
        self.cap = self.font["OS/2"].sCapHeight / self.upm
        self.kern = self._kerning()

    def _kerning(self):
        pairs = {}
        if "GPOS" not in self.font:
            return pairs
        order = self.font.getGlyphOrder()
        for lookup in self.font["GPOS"].table.LookupList.Lookup:
            for st in lookup.SubTable:
                if lookup.LookupType == 9:
                    if st.ExtensionLookupType != 2:
                        continue
                    st = st.ExtSubTable
                elif lookup.LookupType != 2:
                    continue
                cov = st.Coverage.glyphs
                if st.Format == 1:
                    for g1, ps in zip(cov, st.PairSet):
                        for r in ps.PairValueRecord:
                            xa = getattr(r.Value1, "XAdvance", 0) if r.Value1 else 0
                            if xa:
                                pairs.setdefault((g1, r.SecondGlyph), xa)
                else:
                    c1 = st.ClassDef1.classDefs
                    c2 = st.ClassDef2.classDefs
                    for g1 in cov:
                        row = st.Class1Record[c1.get(g1, 0)]
                        for g2 in order:
                            v = row.Class2Record[c2.get(g2, 0)].Value1
                            xa = getattr(v, "XAdvance", 0) if v else 0
                            if xa:
                                pairs.setdefault((g1, g2), xa)
        return pairs

    def _names(self, s):
        return [self.cmap.get(ord(ch), ".notdef") for ch in s]

    def width(self, s, size, track=0):
        names = self._names(s)
        w = sum(self.hmtx[g][0] for g in names)
        w += sum(self.kern.get(p, 0) for p in zip(names, names[1:]))
        return w * size / self.upm + track * max(len(s) - 1, 0)

    def text(self, s, x, y, size, fill, track=0, anchor="start", extra=""):
        if anchor == "middle":
            x -= self.width(s, size, track) / 2
        elif anchor == "end":
            x -= self.width(s, size, track)
        scale = size / self.upm
        names = self._names(s)
        parts = []
        for i, g in enumerate(names):
            pen = SVGPathPen(self.glyphs, ntos=num)
            self.glyphs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
            parts.append(pen.getCommands())
            x += self.hmtx[g][0] * scale + track
            if i + 1 < len(names):
                x += self.kern.get((g, names[i + 1]), 0) * scale
        d = "".join(p for p in parts if p)
        return f'<path d="{d}" fill="{fill}"{extra}/>'


SANS = Face("WorkSans-Regular.ttf")
SANS_SB = Face("WorkSans-SemiBold.ttf")
SERIF = Face("Domine-Medium.ttf")


# ---------------------------------------------------------------- shared card frame
GLOW_DEFS = f'''<radialGradient id="glow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate({{gx}} {{gy}}) scale({{gr}})">
      <stop offset="0" stop-color="{MID}" stop-opacity="0.13"/>
      <stop offset="1" stop-color="{MID}" stop-opacity="0"/>
    </radialGradient>'''


def card(w, h, title, desc, body, glow=(0, 0, 360), fill=INK, extra_defs="", glow_on_top=False):
    glow_rect = f'    <rect width="{w}" height="{h}" fill="url(#glow)"/>'
    gx, gy, gr = glow
    defs = GLOW_DEFS.replace("{gx}", num(gx)).replace("{gy}", num(gy)).replace("{gr}", num(gr))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc">
  <title id="title">{escape(title)}</title>
  <desc id="desc">{escape(desc)}</desc>
  <defs>
    <clipPath id="frame"><rect width="{w}" height="{h}" rx="16"/></clipPath>
    {defs}
    {extra_defs}
  </defs>
  <g clip-path="url(#frame)">
    <rect width="{w}" height="{h}" fill="{fill}"/>
{"" if glow_on_top else glow_rect}
{body}
{glow_rect if glow_on_top else ""}
  </g>
  <rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="15.5" fill="none" stroke="{ACCENT}"/>
</svg>
'''


def write(rel, svg):
    path = ASSETS / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8", newline="\n")
    print(f"  wrote assets/{rel}  ({len(svg.encode()) // 1024} KB)")


def kicker(s, x, y, fill=MID, anchor="start"):
    return SANS_SB.text(s.upper(), x, y, 11.5, fill, track=1.6, anchor=anchor)


# ================================================================ STATIC GRAPHICS
def build_banner():
    raw = (ASSETS / "ASCII art.txt").read_bytes().decode("utf-8")
    lines = [l.rstrip() for l in raw.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    FS, CW, LH, PX, PY = 12, 7.2, 15.6, 40, 34   # pitch ≈ 2.17 × char width, as in ascii-art-text.png
    W = round(PX * 2 + max(map(len, lines)) * CW)
    H = round(PY * 2 + (len(lines) - 1) * LH + FS * 0.75)
    rows = []
    for i, l in enumerate(lines):
        y = PY + FS * 0.75 + i * LH
        spans = "".join(
            f'<tspan x="{num(PX + m.start() * CW)}" textLength="{num(len(m.group()) * CW)}" '
            f'lengthAdjust="spacingAndGlyphs">{escape(m.group(), {chr(34): "&quot;"})}</tspan>'
            for m in re.finditer(r"\S+", l))
        rows.append(f'      <text y="{num(y)}">{spans}</text>')
    mono = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', 'Courier New', monospace"
    body = f'''    <g filter="url(#letterglow)" fill="{PAPER}" font-family="{mono}" font-size="{FS}">
{chr(10).join(rows)}
    </g>'''
    defs = f'''<filter id="letterglow" x="-5%" y="-20%" width="110%" height="140%">
      <feGaussianBlur in="SourceAlpha" stdDeviation="2.4" result="blur"/>
      <feFlood flood-color="{MID}" flood-opacity="0.45"/>
      <feComposite in2="blur" operator="in" result="halo"/>
      <feMerge><feMergeNode in="halo"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>'''
    write("ronak-chavda-banner.svg", card(
        W, H, "Ronak Chavda", "Ronak Chavda in large ASCII-art lettering.", body,
        glow=(W / 2, H / 2, W * 0.55), extra_defs=defs))


def build_hero():
    from PIL import Image

    W, H = 820, 440
    src = Image.open(ASSETS / "Ronak 2.png").convert("RGB")
    ph = H                                     # photo fits the card height exactly; width keeps the original ratio
    pw = ph * src.width / src.height
    shift = 52                                 # pulls the face left so it sits balanced, not against the edge
    px, py = W - pw - shift, 0
    img = src.resize((round(pw * 2), round(ph * 2)), Image.LANCZOS)   # 2x for sharp retina rendering
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86, optimize=True, progressive=True)
    data = base64.b64encode(buf.getvalue()).decode()

    X = 56
    lines = [("Aspiring developer,",), ("re-learning", " to code.")]
    maxw = px - X - 8
    size = min(46, maxw / SANS_SB.width(lines[0][0], 1), maxw / (SERIF.width(lines[1][0], 1) + SANS_SB.width(lines[1][1], 1)))
    size = round(size, 1)
    y1 = 266
    y2 = y1 + size * 1.18
    l2a = SERIF.text(lines[1][0], X, y2, size, MID)
    l2b = SANS_SB.text(lines[1][1], X + SERIF.width(lines[1][0], size), y2, size, PAPER)

    fade_w = pw * 0.42                         # left part of the photo melts into the card
    body = f'''    <image x="{num(px)}" y="{py}" width="{num(pw)}" height="{ph}" preserveAspectRatio="xMidYMid meet" xlink:href="data:image/jpeg;base64,{data}" href="data:image/jpeg;base64,{data}"/>
    <rect x="{num(px - 1)}" y="0" width="{num(fade_w + 1)}" height="{H}" fill="url(#photofade)"/>
    {kicker("Ronak Chavda", X, 70)}
    <rect x="{X}" y="84" width="28" height="1" fill="{SUPPORT}"/>
    {SANS.text("Hey, I'm Ronak", X, 206, 19, MID)}
    {SANS_SB.text(lines[0][0], X, y1, size, PAPER)}
    {l2a}
    {l2b}
    {SANS.text("15 years old", X, 382, 14.5, MID)}
    <circle cx="{num(X + SANS.width("15 years old", 14.5) + 14)}" cy="377" r="1.6" fill="{SUPPORT}"/>
    {SANS.text("Gujarat, India", X + SANS.width("15 years old", 14.5) + 28, 382, 14.5, MID)}'''
    defs = f'''<linearGradient id="photofade" x1="0" x2="1" y1="0" y2="0">
      <stop offset="0" stop-color="{BLACK}" stop-opacity="1"/>
      <stop offset="0.25" stop-color="{BLACK}" stop-opacity="0.55"/>
      <stop offset="1" stop-color="{BLACK}" stop-opacity="0"/>
    </linearGradient>'''
    write("hero-card.svg", card(
        W, H, "Hey, I'm Ronak",
        "Aspiring developer, re-learning to code. 15 years old, Gujarat, India. Portrait of Ronak Chavda: "
        "a teenager with dark, tousled hair and thin metal-framed glasses, lit from one side against black.",
        body, glow=(40, 40, 560), fill=BLACK, extra_defs=defs, glow_on_top=True))


def icon_path(name, x, y, size, fill):
    d = re.search(r' d="([^"]+)"', (ASSETS / "icons" / f"{name}.svg").read_text(encoding="utf-8")).group(1)
    return f'<path transform="translate({num(x)} {num(y)}) scale({num(size / 24)})" d="{d}" fill="{fill}"/>'


def build_badges():
    from PIL import Image

    logo = Image.open(ASSETS / "Logo.png").convert("RGB").resize((96, 96), Image.LANCZOS)
    buf = io.BytesIO()
    logo.save(buf, "PNG", optimize=True)
    logo_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    badges = [  # file, label, value, value background, icon
        ("website", "Website", "ronakchavda.dev", PAPER, "logo"),
        ("email", "Email", "Say hello", PAPER, "mail"),
        ("x", "X", "@RonakChavda_Dev", MID, "x"),
        ("linkedin", "LinkedIn", "Ronak Chavda", MID, "linkedin"),
        ("instagram", "Instagram", "@ronak_chavda_dev", MID, "instagram"),
        ("github", "GitHub", "RonakChavda-Dev", MID, "github"),
        ("discord", "Discord", "Send a DM", MID, "discord"),
    ]
    H, FS, TR, IS = 36, 11.5, 1.5, 16
    base = H / 2 + SANS_SB.cap * FS / 2
    for file, label, value, vbg, icon in badges:
        lw = 14 + IS + 9 + SANS_SB.width(label.upper(), FS, TR) + 14
        vw = 15 + SANS_SB.width(value.upper(), FS, TR) + 15
        W = round(lw + vw)
        iy = (H - IS) / 2
        if icon == "logo":
            ico = f'<image x="{num(14 - 4)}" y="{num(iy - 4)}" width="{IS + 8}" height="{IS + 8}" xlink:href="{logo_uri}" href="{logo_uri}"/>'
        elif icon == "mail":
            ico = (f'<g fill="none" stroke="{PAPER}" stroke-width="1.6" stroke-linejoin="round">'
                   f'<rect x="14.8" y="{num(iy + 2.3)}" width="14.4" height="11.4" rx="2"/>'
                   f'<path d="M15.6 {num(iy + 3.6)} 22 {num(iy + 8.6)} 28.4 {num(iy + 3.6)}"/></g>')
        else:
            ico = icon_path(icon, 14, iy, IS, PAPER)
        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(label)}: {escape(value)}">
  <title>{escape(label)}: {escape(value)}</title>
  <clipPath id="r"><rect width="{W}" height="{H}" rx="8"/></clipPath>
  <g clip-path="url(#r)">
    <rect width="{W}" height="{H}" fill="{BLACK}"/>
    <rect x="{num(lw)}" width="{num(vw)}" height="{H}" fill="{vbg}"/>
    {ico}
    {SANS_SB.text(label.upper(), 14 + IS + 9, base, FS, PAPER, TR)}
    {SANS_SB.text(value.upper(), lw + 15, base, FS, INK, TR)}
  </g>
  <rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="7.5" fill="none" stroke="{ACCENT}"/>
</svg>
'''
        write(f"badges/{file}.svg", svg)


# ================================================================ LIVE STATS
def fetch(url, api=False):
    req = urllib.request.Request(url, headers={"User-Agent": "profile-graphics"})
    if api:
        req.add_header("Accept", "application/vnd.github+json")
        if os.environ.get("GITHUB_TOKEN"):
            req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def collect():
    page = fetch(f"https://github.com/users/{USER}/contributions")
    tips = {}
    for m in re.finditer(r'<tool-tip\b[^>]*\bfor="([^"]+)"[^>]*>([^<]*)', page):
        t = m.group(2).strip()
        c = re.match(r"([\d,]+) contributions?", t)
        tips[m.group(1)] = int(c.group(1).replace(",", "")) if c else 0 if t.startswith("No contributions") else None
    days = []
    for m in re.finditer(r"<td\b[^>]*\bdata-date=[^>]*>", page):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(0)))
        cnt = tips.get(a.get("id"))
        if cnt is None:
            raise SystemExit(f"no count for {a.get('data-date')}")
        days.append((dt.date.fromisoformat(a["data-date"]), int(a["data-level"]), cnt))
    days.sort()
    total = int(re.search(r"([\d,]+)\s+contributions?\s+in the last year", page).group(1).replace(",", ""))
    if len(days) < 360 or sum(d[2] for d in days) != total:
        raise SystemExit(f"sanity check failed: {len(days)} days, sum {sum(d[2] for d in days)} vs {total}")

    user = json.loads(fetch(f"https://api.github.com/users/{USER}", api=True))
    repos = json.loads(fetch(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner", api=True))
    own = [r for r in repos if not r["fork"]]
    langs = {}
    for r in own:
        if r["name"].lower() == USER.lower():      # skip this profile repo (it holds the generator script)
            continue
        for k, v in json.loads(fetch(r["languages_url"], api=True)).items():
            langs[k] = langs.get(k, 0) + v
    return dict(days=days, total=total, user=user, stars=sum(r["stargazers_count"] for r in own), langs=langs)


def fmt(d):
    return f"{d:%b} {d.day}"


def streaks(days):
    active = [d for d, _, c in days if c > 0]
    longest, cur_start, best = (None, None), None, 0
    run = 0
    for i, (d, _, c) in enumerate(days):
        if c > 0:
            run += 1
            if run == 1:
                cur_start = d
            if run > best:
                best, longest = run, (cur_start, d)
        else:
            run = 0
    # current streak: counts back from today, or from yesterday if today has no contributions yet
    idx = len(days) - 1
    if days[idx][2] == 0:
        idx -= 1
    cur, end = 0, days[idx][0]
    while idx >= 0 and days[idx][2] > 0:
        cur += 1
        idx -= 1
    cur_range = (days[idx + 1][0], end) if cur else (days[-1][0], days[-1][0])
    return dict(last=active[-1] if active else None, first=active[0] if active else None, best=best, best_range=longest, cur=cur, cur_range=cur_range)


def build_stats():
    s = collect()
    today = s["days"][-1][0]
    stamp = f"Updated {today.day} {today:%b %Y}  ·  refreshed daily"
    st = streaks(s["days"])
    u = s["user"]

    # ---- overview
    W, H = 400, 214
    cells = [(f"{s['total']:,}", "contributions, last year"), (str(u["public_repos"]), "public repositories"),
             (str(s["stars"]), "stars earned"), (str(u["followers"]), "followers")]
    body = [kicker("Overview", 32, 44), f'<rect x="32" y="58" width="{W - 64}" height="1" fill="{ACCENT}"/>']
    for i, (n, label) in enumerate(cells):
        x, y = 32 + (i % 2) * 180, 100 + (i // 2) * 56
        body += [SANS_SB.text(n, x, y, 28, PAPER), SANS.text(label, x, y + 20, 13, MID)]
    body.append(SANS.text(stamp, 32, H - 16, 10.5, MID))
    write("stats/overview.svg", card(W, H, f"GitHub overview for {USER}",
          f"{s['total']} contributions in the last year, {u['public_repos']} public repositories, "
          f"{s['stars']} stars earned, {u['followers']} followers. {stamp}.", "\n".join("    " + b for b in body)))

    # ---- languages
    total = sum(s["langs"].values()) or 1
    ranked = sorted(s["langs"].items(), key=lambda kv: -kv[1])
    top = ranked[:5]
    if len(ranked) > 5:
        top.append(("Other", sum(v for _, v in ranked[5:])))
    colors = [PAPER, OBS_ACCENT, MID, SUPPORT, OBS_SUPPORT, ACCENT]
    body = [kicker("Most used languages", 32, 44), f'<rect x="32" y="58" width="{W - 64}" height="1" fill="{ACCENT}"/>']
    bx, bw, gap = 32, W - 64, 3
    usable = bw - gap * (len(top) - 1)
    segs, x = [], bx
    for (name, v), col in zip(top, colors):
        w = max(usable * v / total, 2)
        segs.append(f'<rect x="{num(x)}" y="78" width="{num(w)}" height="8" fill="{col}"/>')
        x += w + gap
    body.append(f'<clipPath id="bar"><rect x="{bx}" y="78" width="{bw}" height="8" rx="4"/></clipPath>')
    body.append(f'<g clip-path="url(#bar)">{"".join(segs)}</g>')
    for i, ((name, v), col) in enumerate(zip(top, colors)):
        x, y = 32 + (i % 2) * 180, 120 + (i // 2) * 26
        body += [f'<circle cx="{x + 5}" cy="{y - 4.5}" r="5" fill="{col}" stroke="{SUPPORT}" stroke-width="0.8"/>',
                 SANS.text(name, x + 18, y, 13, PAPER), SANS.text(f"{100 * v / total:.1f}%", x + 160, y, 13, MID, anchor="end")]
    body.append(SANS.text(stamp, 32, H - 16, 10.5, MID))
    write("stats/languages.svg", card(W, H, f"Most used languages for {USER}",
          "By code size across his own public repositories: " + ", ".join(f"{n} {100 * v / total:.1f}%" for n, v in top) + f". {stamp}.",
          "\n".join("    " + b for b in body), glow=(W, 0, 360)))

    # ---- streak
    W, H = 820, 214
    third = W / 3
    rng = lambda a, b: f"{fmt(a)} – {fmt(b)}" if a != b else fmt(a)
    first = st["first"]
    body = [f'<rect x="{num(third)}" y="40" width="1" height="{H - 80}" fill="{ACCENT}"/>',
            f'<rect x="{num(2 * third)}" y="40" width="1" height="{H - 80}" fill="{ACCENT}"/>']
    cx = third / 2
    body += [SANS_SB.text(f"{s['total']:,}", cx, 100, 38, PAPER, anchor="middle"),
             SANS.text("Total contributions", cx, 132, 14, PAPER, anchor="middle"),
             SANS.text(f"{fmt(first)} – Present" if first else "—", cx, 154, 12.5, MID, anchor="middle")]
    cx = W / 2
    body += [f'<circle cx="{num(cx)}" cy="86" r="40" fill="none" stroke="{SUPPORT}" stroke-width="5"/>',
             f'<circle cx="{num(cx)}" cy="86" r="40" fill="none" stroke="{PAPER}" stroke-width="5" filter="url(#ringglow)" '
             f'stroke-dasharray="{num(2 * 3.14159 * 40 * min(st["cur"], 30) / 30)} 999" transform="rotate(-90 {num(cx)} 86)" stroke-linecap="round"/>'
             if st["cur"] else "",
             SANS_SB.text(str(st["cur"]), cx, 86 + SANS_SB.cap * 30 / 2, 30, PAPER, anchor="middle"),
             SANS_SB.text("Current streak", cx, 156, 14, PAPER, anchor="middle"),
             SANS.text(rng(*st["cur_range"]) if st["cur"] else (f"Last active {fmt(st['last'])}" if st["last"] else "—"), cx, 177, 12.5, MID, anchor="middle")]
    cx = 2.5 * third
    body += [SANS_SB.text(str(st["best"]), cx, 100, 38, PAPER, anchor="middle"),
             SANS.text("Longest streak", cx, 132, 14, PAPER, anchor="middle"),
             SANS.text(rng(*st["best_range"]) if st["best"] else "—", cx, 154, 12.5, MID, anchor="middle"),
             SANS.text(stamp, W - 24, H - 14, 10.5, MID, anchor="end")]
    defs = f'''<filter id="ringglow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="3.5" result="blur"/>
      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>'''
    write("stats/streak.svg", card(W, H, f"Contribution streaks for {USER}",
          f"{s['total']} contributions since {fmt(first) if first else '—'}. Current streak {st['cur']} days. "
          f"Longest streak {st['best']} days. {stamp}.", "\n".join("    " + b for b in body if b),
          glow=(W / 2, 0, 420), extra_defs=defs))

    # ---- contribution graph
    W, H = 820, 236
    days = s["days"]
    start = days[0][0]
    CS, GAP = 11, 3
    PITCH = CS + GAP
    cols = (days[-1][0] - start).days // 7 + 1
    gx = round((W - cols * PITCH + GAP) / 2 + 12)
    gy = 86
    level_fill = [ACCENT, SUPPORT, MID, PAPER, WHITE]
    body = [kicker("Contributions", 32, 44),
            SANS.text(f"{s['total']:,} in the last year", W - 32, 44, 13, PAPER, anchor="end"),
            f'<rect x="32" y="58" width="{W - 64}" height="1" fill="{ACCENT}"/>']
    last_label = -9
    for c in range(cols):
        d = start + dt.timedelta(days=7 * c)
        if d.day <= 7 and c - last_label >= 3:
            body.append(SANS.text(f"{d:%b}", gx + c * PITCH, gy - 9, 11, MID))
            last_label = c
    for r, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        body.append(SANS.text(name, gx - 8, gy + r * PITCH + 9, 10.5, MID, anchor="end"))
    cells, bright = [], []
    for d, lvl, cnt in days:
        c, r = (d - start).days // 7, (d.weekday() + 1) % 7
        rect = f'<rect x="{gx + c * PITCH}" y="{gy + r * PITCH}" width="{CS}" height="{CS}" rx="2.5" fill="{level_fill[lvl]}"/>'
        (bright if lvl == 4 else cells).append(rect)
    body += cells
    if bright:
        body.append(f'<g filter="url(#cellglow)">{"".join(bright)}</g>')
    ly = gy + 7 * PITCH + 18
    lx = W - 32 - 5 * PITCH - 34
    body.append(SANS.text("Less", lx - 8, ly + 9, 10.5, MID, anchor="end"))
    for i, f in enumerate(level_fill):
        body.append(f'<rect x="{lx + i * PITCH}" y="{ly}" width="{CS}" height="{CS}" rx="2.5" fill="{f}"/>')
    body.append(SANS.text("More", lx + 5 * PITCH + 4, ly + 9, 10.5, MID))
    body.append(SANS.text(stamp, 32, ly + 9, 10.5, MID))
    defs = f'''<filter id="cellglow" x="-100%" y="-100%" width="300%" height="300%">
      <feGaussianBlur stdDeviation="2.2" result="blur"/>
      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>'''
    write("stats/contributions.svg", card(W, H, f"Contribution graph for {USER}",
          f"{s['total']} contributions between {fmt(start)} {start.year} and {fmt(today)} {today.year}, "
          "one square per day, brighter squares mean more contributions. " + stamp + ".",
          "\n".join("    " + b for b in body), glow=(0, 0, 460), extra_defs=defs))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--static", action="store_true")
    ap.add_argument("--stats", action="store_true")
    a = ap.parse_args()
    if not (a.static or a.stats):
        ap.error("choose --static and/or --stats")
    if a.static:
        build_banner(); build_hero(); build_badges()
    if a.stats:
        build_stats()
