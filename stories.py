#!/usr/bin/env python3
"""'3 stories' Shorts engine (thin glowing line art, gold punchlines).
Usage: python3 stories.py --id 01A [--full]  ->  out/stories-01A.mp4 + preview + upload pack
Story scenes live in SCENES (key = video id + story number). Plan: content/stories_plan.json
"""
import argparse, json, math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ap = argparse.ArgumentParser()
ap.add_argument("--id", required=True)
ap.add_argument("--full", action="store_true")
ap.add_argument("--style", choices=["old", "new"], default="old", help="old = thin navy line art, new = dark store look")
args = ap.parse_args()
HERE = os.path.dirname(os.path.abspath(__file__))
PLAN = {v["id"]: v for v in json.load(open(os.path.join(HERE, "content", "stories_plan.json")))}
VID = PLAN[args.id]

FPS, DW, DH = 30, 1080, 1920
W, H = (1080, 1920) if args.full else (720, 1280)
S = W / DW
SS = 2
K = S * SS
STORY_T, CLOSE_T = 10.0, 5.0
TOTAL = 3 * STORY_T + CLOSE_T
NF = int(TOTAL * FPS)

FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
_fc = {}
def F(size):
    k = max(4, int(round(size * S)))
    if k not in _fc:
        _fc[k] = ImageFont.truetype(FONT, k)
    return _fc[k]

WHITE, GOLD, DIM = (240, 240, 238), (232, 184, 74), (118, 118, 122)
BACKC, DARKC = (150, 150, 152), (22, 22, 24)
PROPC, REDC = (64, 64, 69), (214, 46, 52)
GY = 1250            # ground line (a scene set can change it via GYS)
GYS = {"05B": 1420, "05A": 1420, "04B": 1420, "04A": 1420, "02A": 1420, "02B": 1420, "03A": 1420, "03B": 1420}
PUNCH_Y = {"05B": 1650, "05A": 1650, "04B": 1650, "04A": 1650, "02A": 1650, "02B": 1650, "03A": 1650, "03B": 1650}
LX, RX = 270, 810    # column centres

def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)

def bump(t, a, b, c, d):
    """0 -> 1 between a..b, hold to c, back to 0 by d"""
    return smooth((t - a) / max(b - a, 1e-6)) * (1 - smooth((t - c) / max(d - c, 1e-6)))

# ------------------------------------------------------------------ canvas
class Cv:
    def __init__(s):
        s.L = {k: Image.new("L", (W * SS, H * SS), 0) for k in ("w", "d", "g", "b", "k", "p", "r")}
        s.D = {k: ImageDraw.Draw(v) for k, v in s.L.items()}
        s.texts = []
        s.tf = None            # (scale, cx, cy): pulls the whole drawn scene back, text is not affected

    def T(s, x, y):
        if not s.tf:
            return x, y
        k, cx, cy = s.tf
        return cx + (x - cx) * k, cy + (y - cy) * k

    def ts(s):
        return s.tf[0] if s.tf else 1.0

    def line(s, pts, w=5, layer="w", val=255):
        w = w * s.ts()
        P = [(s.T(x, y)[0] * K, s.T(x, y)[1] * K) for x, y in pts]
        d = s.D[layer]
        d.line(P, fill=int(val), width=max(1, int(round(w * K))), joint="curve")
        r = w * K / 2
        for p in (P[0], P[-1]):
            d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=int(val))

    def poly(s, pts, layer="p", val=255):
        s.D[layer].polygon([(s.T(x, y)[0] * K, s.T(x, y)[1] * K) for x, y in pts], fill=int(val))

    def circle(s, c, r, w=5, layer="w", val=255, fill=False):
        x, y = s.T(c[0], c[1])
        x, y = x * K, y * K
        rr = r * K * s.ts()
        w = w * s.ts()
        d = s.D[layer]
        if fill:
            d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=int(val))
        else:
            d.ellipse([x - rr, y - rr, x + rr, y + rr], outline=int(val), width=max(1, int(round(w * K))))

    def rect(s, x0, y0, x1, y1, w=5, layer="w", val=255):
        s.line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], w, layer, val)

    def text(s, txt, x, y, size, col=WHITE, alpha=1.0, spacing=0.0):
        s.texts.append((txt, x, y, size, col, alpha, spacing))

# ------------------------------------------------------------------ rig
def ik(a, t, l1, l2, pref):
    dx, dy = t[0] - a[0], t[1] - a[1]
    dist = math.hypot(dx, dy) or 1e-6
    d = min(max(dist, abs(l1 - l2) + .5), l1 + l2 - .5)
    ux, uy = dx / dist, dy / dist
    al = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(l1 * l1 - al * al, 0))
    mx, my = a[0] + ux * al, a[1] + uy * al
    c1, c2 = (mx - uy * h, my + ux * h), (mx + uy * h, my - ux * h)
    dot = lambda p: (p[0] - mx) * pref[0] + (p[1] - my) * pref[1]
    return (c1 if dot(c1) >= dot(c2) else c2), (a[0] + ux * d, a[1] + uy * d)

LEG, ARM = 60, 48

def rig(hip, sh, head, feet, hands, kpref=((1, 0), (1, 0)), epref=((-1, .4), (-1, .4)), sc=1.3, asc=None):
    asc = asc or sc
    J = dict(hip=hip, sh=sh, head=head)
    for i, n in enumerate("LR"):
        k, f = ik(hip, feet[i], LEG * sc, LEG * sc, kpref[i])
        e, h = ik(sh, hands[i], ARM * asc, ARM * asc, epref[i])
        J["k" + n], J["f" + n], J["e" + n], J["h" + n] = k, f, e, h
    return J

def draw_fig(cv, J, layer="w", val=255, face=1, headr=25, eyes="dot", hscale=1.0):
    """solid white figure with a shaded (grey) far side, like a cut-out puppet"""
    back = "b" if layer == "w" else layer
    lw = 17
    for a, b in (("hip", "kL"), ("kL", "fL"), ("sh", "eL"), ("eL", "hL")):
        cv.line([J[a], J[b]], lw, back, val)
    cv.line([J["hip"], J["sh"]], lw + 3, layer, val)
    for a, b in (("hip", "kR"), ("kR", "fR"), ("sh", "eR"), ("eR", "hR")):
        cv.line([J[a], J[b]], lw, layer, val)
    hx, hy = J["head"]
    cv.line([J["sh"], (hx, hy)], 11, layer, val)
    cv.circle((hx, hy), 24, 0, layer, val, fill=True)
    if eyes == "x":
        ex, ey = hx + face * 8, hy - 2
        cv.line([(ex - 5, ey - 5), (ex + 5, ey + 5)], 3, "k", 255)
        cv.line([(ex - 5, ey + 5), (ex + 5, ey - 5)], 3, "k", 255)

def stand(x, t, sc=1.3, hands=None, lean=0.0, phase=0.0, sag=0.0, asc=None):
    br = 1.6 * math.sin(2 * math.pi * 0.35 * t + phase)
    hip = (x, GY - 108 * sc + sag)
    sh = (x + lean, hip[1] - 72 * sc + br)
    head = (sh[0] + 3 + lean * .2, sh[1] - 38 * sc * .85 + br * .3)
    feet = [(x - 14 * sc, GY), (x + 14 * sc, GY)]
    if hands is None:
        hands = [(sh[0] - 8, sh[1] + 86 * sc), (sh[0] + 10, sh[1] + 86 * sc)]
    return rig(hip, sh, head, feet, hands, sc=sc, asc=asc)

def sit(x, gy, t, sc=1.2, slump=0.5, foot_tap=0.0):
    br = 1.4 * math.sin(2 * math.pi * 0.4 * t)
    hip = (x, gy - 14 * sc)
    sh = (x - 6 + 8 * slump, hip[1] - 66 * sc + 8 * slump + br)
    head = (sh[0] + 12 + 10 * slump, sh[1] - 30 * sc + 12 * slump)
    feet = [(x + 50 * sc, gy + 18 + foot_tap), (x + 74 * sc, gy + 18)]
    ks = [ik(hip, feet[i], LEG * sc, LEG * sc, (0, -1))[0] for i in (0, 1)]
    hands = [(ks[0][0] + 6, ks[0][1] - 8), (ks[1][0] + 6, ks[1][1] - 8)]
    return rig(hip, sh, head, feet, hands, kpref=((0.3, -1), (0.3, -1)), epref=((-.2, 1), (-.2, 1)), sc=sc)

def lying(x0, y, hand_target, t, sc=1.0):
    """lying on the back, head to the left; hand_target = world point for the right hand"""
    br = 1.2 * math.sin(2 * math.pi * 0.35 * t)
    sh = (x0 + 58, y - 4 + br)
    head = (x0, y - 12 + br * .5)
    hip = (sh[0] + 72 * sc, y - 4)
    feet = [(hip[0] + 112 * sc, y - 2), (hip[0] + 118 * sc, y - 10)]
    hands = [(sh[0] + 34, sh[1] - 8), hand_target]
    J = rig(hip, sh, head, feet, hands, kpref=((0, -1), (0, -1)), epref=((0, -1), (0, -1)), sc=sc, asc=1.3)
    return J

# ------------------------------------------------------------------ props
def clock(cv, c, ring, t, layer="w", r=30, label="5:00"):
    ox = 3 * math.sin(t * 90) if ring else 0
    x, y = c[0] + ox, c[1]
    cv.circle((x, y), r, 4, layer)
    cv.line([(x, y), (x, y - r * .6)], 3, layer)
    cv.line([(x, y), (x + r * .4, y + r * .15)], 3, layer)
    cv.line([(x - r * .6, y - r - 6), (x - r * .2, y - r - 12)], 3, layer)
    cv.line([(x + r * .6, y - r - 6), (x + r * .2, y - r - 12)], 3, layer)
    if ring:
        for sgn in (-1, 1):
            for k, rad in enumerate((r + 14, r + 26)):
                a0 = -0.6 + 0.0
                pts = [(x + sgn * (rad * math.cos(a0 + i * .25)), y - rad * math.sin(a0 + i * .25) * 0.9 - 4) for i in range(0, 5)]
                cv.line(pts, 3, layer, 150 - 40 * k)

def stool(cv, x, ytop, w=70):
    cv.line([(x - w / 2, ytop), (x + w / 2, ytop)], 4)
    cv.line([(x - w / 2 + 8, ytop), (x - w / 2 + 8, GY)], 4)
    cv.line([(x + w / 2 - 8, ytop), (x + w / 2 - 8, GY)], 4)

def ground(cv):
    cv.line([(40, GY), (1040, GY)], 3, "d", 120)

def dumbbell(cv, c, layer="w"):
    cv.line([(c[0] - 20, c[1]), (c[0] + 20, c[1])], 5, layer)
    for sx in (-20, 20):
        cv.line([(c[0] + sx, c[1] - 12), (c[0] + sx, c[1] + 12)], 8, layer)

def calendar(cv, x0, y0, checks=0, layer="g", cell=47):
    cv.rect(x0, y0, x0 + 7 * cell, y0 + 40 + 5 * cell, 4, "w", 200)
    cv.line([(x0, y0 + 40), (x0 + 7 * cell, y0 + 40)], 3, "w", 200)
    for i in range(1, 7):
        cv.line([(x0 + i * cell, y0 + 40), (x0 + i * cell, y0 + 40 + 5 * cell)], 2, "d", 120)
    for j in range(1, 5):
        cv.line([(x0, y0 + 40 + j * cell), (x0 + 7 * cell, y0 + 40 + j * cell)], 2, "d", 120)
    cv.line([(x0 + 40, y0 - 14), (x0 + 40, y0 + 6)], 4)
    cv.line([(x0 + 7 * cell - 40, y0 - 14), (x0 + 7 * cell - 40, y0 + 6)], 4)
    return lambda i: (x0 + (i % 7) * cell + cell / 2, y0 + 40 + (i // 7) * cell + cell / 2)

def check(cv, c, p, layer="g", s=15):
    a = (c[0] - s, c[1] + 0), (c[0] - s * .3, c[1] + s * .8), (c[0] + s, c[1] - s * .8)
    n = max(0.0, min(1.0, p)) * 2
    pts = [a[0]]
    if n > 0:
        pts.append((a[0][0] + (a[1][0] - a[0][0]) * min(n, 1), a[0][1] + (a[1][1] - a[0][1]) * min(n, 1)))
    if n > 1:
        q = n - 1
        pts.append((a[1][0] + (a[2][0] - a[1][0]) * q, a[1][1] + (a[2][1] - a[1][1]) * q))
    if len(pts) > 1:
        cv.line(pts, 5, layer)

def bubble(cv, x, y, w, h, alpha=1.0, layer="w"):
    v = 200 * alpha
    cv.line([(x - w / 2 + 14, y - h / 2), (x + w / 2 - 14, y - h / 2)], 3, layer, v)
    cv.line([(x - w / 2 + 14, y + h / 2), (x + w / 2 - 14, y + h / 2)], 3, layer, v)
    cv.line([(x - w / 2, y - h / 2 + 14), (x - w / 2, y + h / 2 - 14)], 3, layer, v)
    cv.line([(x + w / 2, y - h / 2 + 14), (x + w / 2, y + h / 2 - 14)], 3, layer, v)
    cv.line([(x - 12, y + h / 2), (x - 22, y + h / 2 + 24), (x + 4, y + h / 2)], 3, layer, v)

# ------------------------------------------------------------------ the stories of 01A
def s01A_1(cv, u):
    # LEFT: lying in bed, snoozing the alarm.  RIGHT: already curling a dumbbell.
    T = [1.3 + 2.1 * k for k in range(4)]
    env = max(bump(u, T[k] - .5, T[k] - .1, T[k] + .1, T[k] + .5) for k in range(4))
    ring = (0.5 <= u < T[0]) or any(T[k] + 1.0 <= u < T[k + 1] for k in range(3)) or u >= T[3] + 1.0
    snoozes = sum(1 for k in range(4) if u > T[k] + .1)
    clock_c = (200, 1072)
    stool(cv, 200, 1104, 70)
    clock(cv, clock_c, ring and env < .5, u)
    # bed
    cv.line([(240, 1140), (540 - 20, 1140)], 4)
    cv.line([(240, 1140), (240, GY)], 4)
    cv.line([(520, 1140), (520, GY)], 4)
    cv.line([(240, 1126), (300, 1126)], 3, "d", 160)
    rest = (330 + 70, 1100)
    reach = (clock_c[0] + 22, clock_c[1] + 6)
    target = (rest[0] + (reach[0] - rest[0]) * env, rest[1] + (reach[1] - rest[1]) * env)
    J = lying(262, 1112, target, u)
    draw_fig(cv, J, face=1)
    cv.line([(330, 1130), (500, 1130)], 3, "d", 160)           # blanket line
    # right: curling
    ph = 0.5 - 0.5 * math.cos(2 * math.pi * u / 1.6)
    sh0 = (RX - 10, GY - 108 * 1.3 - 72 * 1.3)
    hand = (sh0[0] + 16 + 22 * ph, sh0[1] + 92 * 1.3 - 100 * ph)
    Jr = stand(RX - 10, u, hands=[(sh0[0] - 12, sh0[1] + 110), hand])
    draw_fig(cv, Jr)
    dumbbell(cv, Jr["hR"])
    stool(cv, 960, 1104, 70)
    clock(cv, (960, 1072), 0.5 <= u < 1.4, u)
    reps = int(max(0, u - 0.4) / 1.6)
    return dict(lc=f"SNOOZE  {snoozes}", rc=f"REPS  {reps}")

def s01A_2(cv, u):
    # LEFT: calendar stays empty, 'tomorrow'.  RIGHT: a gold check every day.
    day = 1 + int(max(0, u - 0.6) / 0.24)
    day = min(day, 28)
    calendar(cv, 170, 880)
    cellR = calendar(cv, 710, 880)
    n = min(28, int(max(0, u - 0.8) / 0.24) + 1) if u > 0.8 else 0
    for i in range(n):
        p = 1.0 if i < n - 1 else min(1.0, (u - 0.8 - i * 0.24) / 0.18)
        check(cv, cellR(i), p)
    # left figure: shrugs, bubble says TOMORROW
    sh0 = (100, GY - 108 * 1.3 - 72 * 1.3)
    shrug = 12 * math.sin(2 * math.pi * 0.5 * u) ** 2
    Jl = stand(100, u, hands=[(sh0[0] - 34, sh0[1] + 70 - shrug), (sh0[0] + 36, sh0[1] + 70 - shrug)], lean=-4)
    draw_fig(cv, Jl)
    bub = 0.5 + 0.5 * math.sin(2 * math.pi * 0.5 * u - 1.2)
    bubble(cv, 190, 700, 250, 70, 0.6 + 0.4 * bub)
    cv.texts.append(("TOMORROW.", 190, 700, 30, WHITE, 0.6 + 0.4 * bub, 2))
    # right figure: points & taps
    tap = 0.5 - 0.5 * math.cos(2 * math.pi * u / 0.24) if u > 0.8 else 0
    shr = (640, GY - 108 * 1.3 - 72 * 1.3)
    Jr = stand(640, u, hands=[(shr[0] - 10, shr[1] + 110), (shr[0] + 64 + 14 * tap, shr[1] + 30 - 8 * tap)])
    draw_fig(cv, Jr)
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

def s01A_3(cv, u):
    # LEFT: sits on a bench, waiting.  RIGHT: lays one brick a day, a wall grows.
    day = min(24, 1 + int(max(0, u - 0.6) / 0.28))
    # bench
    cv.line([(40, 1170), (300, 1170)], 4)
    cv.line([(70, 1170), (70, GY)], 4)
    cv.line([(270, 1170), (270, GY)], 4)
    cv.line([(40, 1090), (40, 1170)], 4)
    cv.line([(40, 1090), (300, 1090)], 4, "w", 120)
    tap = 6 * max(0, math.sin(2 * math.pi * 1.2 * u))
    Jl = sit(150, 1170, u, foot_tap=-tap)
    draw_fig(cv, Jl)
    # dim thought dots
    for i in range(3):
        a = 0.3 + 0.7 * max(0, math.sin(2 * math.pi * 0.6 * u - i * .7))
        cv.circle((230 + i * 30, 760 - i * 8), 6, 3, "d", 200 * a)
    # right: wall + builder
    bw, bh = 56, 26
    wx0, wy1 = 800, GY
    n = min(24, int(max(0, u - 0.8) / 0.28) + 1) if u > 0.8 else 0
    for i in range(24):
        row, col = i // 4, i % 4
        off = (bw / 2) if row % 2 else 0
        x = wx0 + col * bw + off - (bw if row % 2 and col == 3 else 0)
        y = wy1 - (row + 1) * bh
        tgt = (x + bw / 2, y + bh / 2)
        if i < n - 1 or (i == n - 1 and u - (0.8 + i * 0.28) > 0.22):
            cv.rect(x + 1, y + 1, x + bw - 1, y + bh - 1, 3, "g")
        elif i == n - 1:
            f = (u - (0.8 + i * 0.28)) / 0.22
            src = (640, GY - 130)
            px = src[0] + (tgt[0] - src[0]) * smooth(f)
            py = src[1] + (tgt[1] - src[1]) * smooth(f) - 70 * math.sin(math.pi * f)
            cv.rect(px - bw / 2, py - bh / 2, px + bw / 2, py + bh / 2, 3, "g")
    cyc = (u - 0.8) / 0.28 if u > 0.8 else 0
    sw = 0.5 - 0.5 * math.cos(2 * math.pi * cyc)
    shr = (650, GY - 108 * 1.3 - 72 * 1.3)
    Jr = stand(650, u, hands=[(shr[0] - 20 + 40 * sw, shr[1] + 80), (shr[0] + 30 + 40 * sw, shr[1] + 60 - 30 * sw)], lean=10)
    draw_fig(cv, Jr)
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

SCENES = {("01A", 0): s01A_1, ("01A", 1): s01A_2, ("01A", 2): s01A_3}


# ------------------------------------------------------------------ the stories of 01B
NOGROUND = {("01B", 1)}

def walker(x, t, sc=1.3, f=1.7, y=None):
    y = GY if y is None else y
    p = 2 * math.pi * f * t
    hip = (x, y - 106 * sc + 2.5 * abs(math.sin(p)))
    sh = (x + 3, hip[1] - 72 * sc)
    head = (sh[0] + 3, sh[1] - 33 * sc)
    feet = [(x + 24 * math.sin(p + i * math.pi), y - 16 * sc * max(0, math.cos(p + i * math.pi))) for i in (0, 1)]
    hands = [(sh[0] + 26 * math.sin(p + (i + 1) * math.pi) , sh[1] + 78 * sc - 6) for i in (0, 1)]
    return rig(hip, sh, head, feet, hands, sc=sc)

def jump_pose(x, y, sc=1.3):
    hip = (x, y - 100 * sc)
    sh = (x + 4, hip[1] - 70 * sc)
    head = (sh[0] + 4, sh[1] - 33 * sc)
    feet = [(x - 12 * sc, y - 22 * sc), (x + 20 * sc, y - 8 * sc)]
    hands = [(sh[0] - 22, sh[1] - 100), (sh[0] + 30, sh[1] - 92)]
    return rig(hip, sh, head, feet, hands, kpref=((0, -1), (1, 0)), sc=sc)

def brick(cv, c, layer="g", bw=56, bh=26):
    cv.rect(c[0] - bw / 2 + 1, c[1] - bh / 2 + 1, c[0] + bw / 2 - 1, c[1] + bh / 2 - 1, 3, layer)

def s01B_1(cv, u):
    # LEFT: talker, words float away.  RIGHT: doer, bricks pile up.
    words = ["SOON", "BIG PLAN", "SOMEDAY", "I WILL", "WATCH ME", "TRUST ME"]
    n = int(max(0, u - 0.5) / 0.55) + 1 if u > 0.5 else 0
    n = min(n, 13)
    sh0 = (150, GY - 108 * 1.3 - 72 * 1.3)
    ges = math.sin(2 * math.pi * 0.9 * u)
    Jl = stand(150, u, hands=[(sh0[0] - 40, sh0[1] + 60 - 28 * ges), (sh0[0] + 44, sh0[1] + 60 + 28 * ges)], lean=-4)
    draw_fig(cv, Jl)
    for i in range(n):
        age = u - (0.5 + i * 0.55)
        if age < 0 or age > 2.6:
            continue
        a = smooth(age / 0.3) * (1 - smooth((age - 1.6) / 1.0))
        x = 150 + 70 * math.sin(i * 1.7) + 26 * age
        y = 880 - 120 * age
        w = 150
        bubble(cv, x, y, w, 56, a, "d")
        cv.texts.append((words[i % 6], x, y, 22, DIM, a, 2))
    # right: doer
    bw, bh = 56, 26
    k = min(12, int(max(0, u - 0.8) / 0.55) + 1) if u > 0.8 else 0
    cyc = ((u - 0.8) / 0.55) % 1 if u > 0.8 else 0
    swing = 0.5 - 0.5 * math.cos(2 * math.pi * cyc)
    shr = (700, GY - 108 * 1.3 - 72 * 1.3)
    Jr = stand(700, u, hands=[(shr[0] - 20 + 36 * swing, shr[1] + 78), (shr[0] + 28 + 36 * swing, shr[1] + 60 - 26 * swing)], lean=10)
    draw_fig(cv, Jr)
    for i in range(12):
        row, col = i // 2, i % 2
        tgt = (880 + col * bw + bw / 2 + 16, GY - (row + 0.5) * bh)
        t0 = 0.8 + i * 0.55
        if u - t0 > 0.45:
            brick(cv, tgt)
        elif u - t0 > 0:
            f = (u - t0) / 0.45
            src = (780, GY - 150)
            brick(cv, (src[0] + (tgt[0] - src[0]) * smooth(f), src[1] + (tgt[1] - src[1]) * smooth(f) - 60 * math.sin(math.pi * f)))
    return dict(lc=f"WORDS  {n * 3}", rc=f"BRICKS  {max(0, k - 1) if u < 0.8 + 11 * 0.55 + 0.45 else 12}")

def s01B_2(cv, u):
    # a gap in the ground. LEFT: one big leap (falls, twice).  RIGHT: lays stepping stones and walks across.
    for x0, x1 in ((40, 170), (370, 540), (580, 710), (910, 1040)):
        cv.line([(x0, GY), (x1, GY)], 3, "d", 150)
    for x in (170, 370, 710, 910):
        cv.line([(x, GY), (x, GY + 150)], 3, "d", 90)
    # left: two failed leaps
    att = [(0.6, 1.5, 2.4), (4.4, 5.3, 6.2)]
    jumps = 0
    drawn = False
    for (r0, j0, j1) in att:
        if r0 - 0.3 <= u < j1 + 1.1:
            if u < r0:
                a = smooth((u - (r0 - 0.3)) / 0.3)
                J = stand(60, u, sc=1.3)
                draw_fig(cv, J, val=255 * a)
            elif u < j0:
                J = walker(60 + 90 * smooth((u - r0) / (j0 - r0)), u, f=2.4)
                draw_fig(cv, J)
            elif u < j1:
                f = (u - j0) / (j1 - j0)
                J = jump_pose(150 + 195 * f, GY - 120 * math.sin(math.pi * f))
                draw_fig(cv, J)
            else:
                tf = u - j1
                J = jump_pose(345 + 40 * tf, GY + 900 * tf * tf)
                draw_fig(cv, J, val=255 * (1 - smooth(tf / 0.8)))
            drawn = True
        if u > j0:
            jumps += 1
    if not drawn and u > 7.0:
        draw_fig(cv, stand(120, u, lean=-6, sag=0))
    # right: stones, then walk across
    stones = 4
    placed = [0.8 + 0.9 * i for i in range(stones)]
    for i, t0 in enumerate(placed):
        x = 710 + 24 + 48 * i
        if u > t0 + 0.4:
            cv.rect(x - 22, GY - 12, x + 22, GY + 6, 3, "g")
        elif u > t0:
            f = (u - t0) / 0.4
            cv.rect(x - 22, GY - 12 - 70 * (1 - f), x + 22, GY + 6 - 70 * (1 - f), 3, "g")
    if u < 4.4:
        px = 680 + 48 * max(0.0, (u - 0.8) / 0.9)
        px = min(px, 824)
        reach = 0.5 - 0.5 * math.cos(2 * math.pi * ((u - 0.8) / 0.9)) if u > 0.8 else 0
        shr = (px, GY - 108 * 1.3 - 72 * 1.3)
        Jr = stand(px, u, hands=[(shr[0] - 10, shr[1] + 90), (shr[0] + 50, shr[1] + 40 + 30 * reach)], lean=8)
    else:
        px = 824 + 140 * smooth((u - 4.4) / 2.6)
        Jr = walker(px, u, f=1.7) if u < 7.1 else stand(px, u)
    draw_fig(cv, Jr)
    placed_n = sum(1 for t0 in placed if u > t0 + 0.4)
    return dict(lc=f"LEAPS  {jumps}", rc=f"STONES  {placed_n}")

def s01B_3(cv, u):
    # LEFT: polishes one brick forever.  RIGHT: builds a whole house.
    day = min(24, 1 + int(max(0, u - 0.6) / 0.28))
    stool_x, ytop = 230, 1180
    cv.line([(stool_x - 40, ytop), (stool_x + 40, ytop)], 4)
    cv.line([(stool_x - 30, ytop), (stool_x - 30, GY)], 4)
    cv.line([(stool_x + 30, ytop), (stool_x + 30, GY)], 4)
    bc = (stool_x, ytop - 15)
    brick(cv, bc, "w")
    rub = 16 * math.sin(2 * math.pi * 2.0 * u)
    sh0 = (130 + 34, GY - 108 * 1.3 - 72 * 1.3 + 30)
    Jl = stand(120, u, hands=[(sh0[0] - 10, sh0[1] + 90), (bc[0] - 12 + rub, bc[1] - 14)], lean=34, asc=1.6)
    draw_fig(cv, Jl)
    for i in range(4):
        a = max(0.0, math.sin(2 * math.pi * 1.1 * u + i * 1.6))
        ang = -2.4 + i * 0.55
        c = (bc[0] + math.cos(ang) * 52, bc[1] + math.sin(ang) * 40)
        cv.line([(c[0] - 6, c[1]), (c[0] + 6, c[1])], 3, "w", 255 * a)
        cv.line([(c[0], c[1] - 6), (c[0], c[1] + 6)], 3, "w", 255 * a)
    polish = int(u * 2.0)
    # right: house drawn stroke by stroke
    paths = [[(800, GY), (800, 1050), (900, 960), (1000, 1050), (1000, GY)],
             [(800, 1050), (1000, 1050)],
             [(880, GY), (880, 1150), (920, 1150), (920, GY)],
             [(945, 1090), (985, 1090), (985, 1130), (945, 1130), (945, 1090)]]
    segs = []
    for p in paths:
        for a, b in zip(p[:-1], p[1:]):
            segs.append((a, b, math.hypot(b[0] - a[0], b[1] - a[1])))
    total = sum(sg[2] for sg in segs)
    done = total * smooth((u - 0.8) / 6.4)
    acc = 0.0
    tip = (800, GY)
    for a, b, ln in segs:
        if acc + ln <= done:
            cv.line([a, b], 4, "g")
            tip = b
        elif acc < done:
            f = (done - acc) / ln
            tip = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            cv.line([a, tip], 4, "g")
        acc += ln
    hit = math.sin(2 * math.pi * 2.2 * u)
    shr = (700, GY - 108 * 1.3 - 72 * 1.3)
    Jr = stand(700, u, hands=[(shr[0] - 12, shr[1] + 90), (shr[0] + 62 + 10 * hit, shr[1] + 20 - 14 * hit)], lean=8)
    draw_fig(cv, Jr)
    return dict(lc=f"POLISH  {polish}", rc=f"DAY  {day}")

SCENES.update({("01B", 0): s01B_1, ("01B", 1): s01B_2, ("01B", 2): s01B_3})


# ------------------------------------------------------------------ the stories of 02A
def blend(Ja, Jb, w):
    return {k: (Ja[k][0] * (1 - w) + Jb[k][0] * w, Ja[k][1] * (1 - w) + Jb[k][1] * w) for k in Ja}

def ell(cv, c, rx, ry, w=4, layer="w", val=255, rot=0.0):
    pts = []
    for i in range(33):
        a = 2 * math.pi * i / 32
        x, y = rx * math.cos(a), ry * math.sin(a)
        pts.append((c[0] + x * math.cos(rot) - y * math.sin(rot), c[1] + x * math.sin(rot) + y * math.cos(rot)))
    cv.line(pts, w, layer, val)

def flame(cv, cx, base, h, wdt, t, layer="w", val=255):
    if h < 4:
        return
    for sc, v in ((1.0, val), (0.55, val * 0.7)):
        left, right = [], []
        for i in range(21):
            y = i / 20
            hw = (wdt * sc / 2) * math.sin(math.pi * min(1.0, y) ** 0.62) ** 0.9 * (1 - 0.25 * y)
            wob = 5 * math.sin(t * 9 + y * 5) * y
            yy = base - h * sc * y
            left.append((cx - hw + wob, yy))
            right.append((cx + hw + wob, yy))
        cv.line(left + right[::-1], 4, layer, v)

def logs(cv, cx, y, layer="w", val=255):
    cv.line([(cx - 50, y), (cx + 40, y - 18)], 5, layer, val)
    cv.line([(cx + 50, y), (cx - 40, y - 18)], 5, layer, val)

def tick_ground(cv, x0, x1, scroll):
    span = x1 - x0
    for k in range(-1, 12):
        x = x0 + ((k * 70 - scroll) % span)
        cv.line([(x, GY + 10), (x, GY + 26)], 3, "d", 150)

def s02A_1(cv, u):
    # LEFT: sprints, collapses after 100 m.  RIGHT: walks steadily, far beyond.
    sc_l = sum(520 * (1 - smooth((k * 0.05 - 2.4) / 0.8)) * 0.05 for k in range(int(min(u, 3.2) / 0.05)))
    tick_ground(cv, 40, 520, sc_l)
    tick_ground(cv, 580, 1040, 100 * u)
    w = smooth((u - 2.9) / 0.9)
    Jr_ = walker(270, u, f=3.0 * (1 - 0.5 * smooth((u - 2.2) / 0.8)))
    Js = sit(270, GY, u, slump=1.0)
    for k in ("sh", "head"):                       # heaving breath once down
        Js[k] = (Js[k][0], Js[k][1] + 3 * math.sin(2 * math.pi * 1.1 * u) * w)
    draw_fig(cv, blend(Jr_, Js, w))
    draw_fig(cv, walker(810, u, f=1.25))
    ml = 100 * smooth(u / 3.1)
    mr = 1000 * min(1.0, max(0.0, (u - 0.4) / 7.4))
    return dict(lc=f"METERS  {int(ml)}", rc=f"METERS  {int(mr)}")

def s02A_2(cv, u):
    # LEFT: huge fire that dies.  RIGHT: small flame, fed a twig every day.
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    hl = 240 * smooth((u - 0.3) / 0.9) * (1 - smooth((u - 2.4) / 2.6))
    logs(cv, 400, GY)
    flame(cv, 400, GY - 16, hl, 130 * (0.5 + 0.5 * smooth((u - 0.3) / 0.9)), u)
    if u > 4.5:                                    # ash, a thin smoke line
        a = min(1.0, (u - 4.5) / 1.0)
        cv.line([(400, GY - 30), (392, GY - 80), (410, GY - 130), (398, GY - 190)], 3, "d", 130 * a * (1 - smooth((u - 7.0) / 1.5)))
    cold = smooth((u - 3.0) / 1.5)
    sh0 = (150, GY - 108 * 1.3 - 72 * 1.3)
    Jl = stand(150, u, hands=[(sh0[0] + 10, sh0[1] + 80 + 10 * cold), (sh0[0] + 40 - 20 * cold, sh0[1] + 60 + 30 * cold)], lean=14 * cold, sag=8 * cold)
    draw_fig(cv, Jl)
    # right
    cyc = ((u - 0.8) % 1.0) if u > 0.8 else 1.0
    fl = 22 * math.exp(-4 * cyc)
    logs(cv, 860, GY, "g")
    flame(cv, 860, GY - 16, 70 + fl + 4 * math.sin(u * 3), 48, u, "g")
    shr = (700, GY - 108 * 1.3 - 72 * 1.3)
    thr = smooth(cyc / 0.4) if cyc < 0.4 else 0
    Jr = stand(700, u, hands=[(shr[0] - 10, shr[1] + 86), (shr[0] + 40 + 20 * thr, shr[1] + 40 - 20 * thr)], lean=6)
    draw_fig(cv, Jr)
    if u > 0.8 and cyc < 0.45:
        f = cyc / 0.45
        p0 = (Jr["hR"][0], Jr["hR"][1])
        p1 = (860, GY - 40)
        tw = (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f - 60 * math.sin(math.pi * f))
        cv.line([(tw[0] - 10, tw[1] + 3), (tw[0] + 10, tw[1] - 3)], 4, "g")
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

def s02A_3(cv, u):
    # chains, one link per day.  LEFT: a missing link.  RIGHT: unbroken.
    day = min(22, 1 + int(max(0, u - 0.5) / 0.3))
    step, y = 22, 800
    def link(i, x, layer, val=255):
        if i % 2 == 0:
            ell(cv, (x, y), 17, 10, 4, layer, val)
        else:
            ell(cv, (x, y), 10, 7, 4, layer, val)
    for i in range(22):
        t0 = 0.5 + 0.3 * i
        a = smooth((u - t0) / 0.2)
        if a <= 0:
            continue
        link(i, 590 + i * step, "g", 255 * a)
        if i < 6 or i > 6:
            link(i, 60 + i * step, "w", 255 * a)
        else:
            ell(cv, (60 + i * step, y), 17, 10, 3, "d", 130 * a)
    if u > 0.5 + 0.3 * 6:
        cv.texts.append(("MISSED", 60 + 6 * step, y + 42, 22, DIM, smooth((u - 2.5) / 0.4), 3))
    sh0 = (270, GY - 108 * 1.3 - 72 * 1.3)
    Jl = sit(270, GY, u, slump=0.8) if u > 3.0 else stand(270, u)
    draw_fig(cv, Jl if u > 3.0 else blend(stand(270, u), sit(270, GY, u, slump=0.8), 0))
    shr = (810, GY - 108 * 1.3 - 72 * 1.3)
    pt = 0.5 - 0.5 * math.cos(2 * math.pi * u / 0.3)
    Jr = stand(810, u, hands=[(shr[0] - 10, shr[1] + 86), (shr[0] + 20, shr[1] - 40 - 40 * pt)], lean=0)
    draw_fig(cv, Jr)
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

SCENES.update({("02A", 0): s02A_1, ("02A", 1): s02A_2, ("02A", 2): s02A_3})


# ------------------------------------------------------------------ 02A v2: bigger, livelier scenes
SC2 = 1.6

def flat(x, t):
    """lying face-down after a collapse (head to the right)"""
    br = 1.5 * math.sin(2 * math.pi * 0.9 * t)
    hip = (x - 110, GY - 14)
    sh = (x, GY - 16 + br)
    head = (x + 54, GY - 28 + br)
    feet = [(hip[0] - 175, GY - 8), (hip[0] - 185, GY - 20)]
    hands = [(head[0] + 40, GY - 6), (head[0] + 70, GY - 10)]
    return rig(hip, sh, head, feet, hands, kpref=((0, -1), (0, -1)), epref=((0, -1), (0, -1)), sc=SC2)

def sign(cv, x, label, layer="w", val=255):
    cv.line([(x, GY), (x, GY - 190)], 4, layer, val)
    cv.rect(x - 62, GY - 250, x + 62, GY - 190, 4, layer, val)
    cv.texts.append((label, x, GY - 220, 28, GOLD if layer == "g" else WHITE, val / 255, 2))

def puff(cv, c, age, layer="w"):
    if age < 0 or age > 1.2:
        return
    a = 1 - age / 1.2
    for i, (dx, dy) in enumerate(((-40, 0), (0, -14), (44, 0))):
        cv.circle((c[0] + dx * (0.6 + age), c[1] + dy - 20 * age), 14 + 60 * age, 4, layer, 200 * a)

def s02A_1(cv, u):
    # LEFT: sprints with a rocket trail, collapses, the days pass.  RIGHT: calm steady walk past every milestone.
    sc_l = sum(900 * (1 - smooth((k * 0.05 - 2.7) / 0.5)) * 0.05 for k in range(int(min(u, 3.3) / 0.05)))
    tick_ground(cv, 40, 520, sc_l)
    tick_ground(cv, 580, 1040, 170 * u)
    # --- left
    tcol = 3.3
    if u < tcol + 0.2:
        for i in range(10):                                   # speed lines
            y = GY - 60 - (i * 37) % 300
            x = 520 - ((u * 900 + i * 97) % 520)
            ln = 70 + (i * 29) % 90
            cv.line([(max(30, x), y), (max(30, x) + ln * (1 - smooth((u - 2.7) / 0.5)), y)], 3, "d", 150 * (1 - smooth((u - 2.7) / 0.5)))
    run_f = 3.3 * (1 - 0.35 * smooth((u - 2.4) / 0.9))
    Jrun = walker(270, u, sc=SC2, f=run_f)
    if u < 3.2:
        for i in (3, 2, 1):                                   # ghost afterimages
            Jg = walker(270 - 38 * i, u - 0.04 * i, sc=SC2, f=run_f)
            draw_fig(cv, Jg, val=70 + (3 - i) * 20 if u > 0.4 else 0)
    w = smooth((u - 3.0) / 0.55)
    Jf = flat(340, u)
    J = blend(Jrun, Jf, w)
    draw_fig(cv, J, eyes="x" if u > 3.55 else "dot")
    puff(cv, (400, GY), u - 3.4)
    for i in range(5):                                        # sweat flying off
        a = u - (2.7 + i * .12)
        if 0 < a < .8:
            cv.circle((J["head"][0] + 20 + 120 * a * (1 + i * .1), J["head"][1] - 30 + 400 * a * a - 160 * a), 5, 3, "d", 220 * (1 - a / .8))
    if u > 4.3:
        for i in range(3):
            a = (u * 0.5 + i * 0.33) % 1
            cv.texts.append(("Z", J["head"][0] + 20 + 22 * i + 8 * a, J["head"][1] - 50 - 150 * a, 26 + 8 * i, DIM, (1 - a) * smooth((u - 4.3) / 0.5), 0))
    if u > 6.2:                                               # tumbleweed rolls past the fallen sprinter
        xw = 560 - (u - 6.2) * 230
        ang = -(u - 6.2) * 5
        cv.circle((xw, GY - 28), 28, 3, "d", 180)
        for k in range(3):
            ell(cv, (xw, GY - 28), 24, 9, 2, "d", 160, rot=ang + k * 1.05)
    # sign "100M": where the sprint ended
    sx_sign = 270 + 150 + (sc_l if u < 3.3 else sc_l) * 0 + 0
    if u > 3.5:
        sign(cv, 470, "100M", "w", 255 * smooth((u - 3.5) / 0.4))
    # --- right
    uk = [0.4 + 7.4 * k * 0.25 for k in (1, 2, 3, 4)]
    for k, lab in zip(uk, ("250M", "500M", "750M", "1000M")):
        x = 810 + (k - u) * 170 + 60
        if 570 < x < 1030:
            sign(cv, x, lab, "g" if x < 840 else "w", 255)
    draw_fig(cv, walker(810, u, sc=SC2, f=1.25))
    ml = 100 * smooth(u / 3.3)
    mr = 1000 * min(1.0, max(0.0, (u - 0.4) / 7.4))
    return dict(lc=f"METERS  {int(ml)}", rc=f"METERS  {int(mr)}")

def s02A_2(cv, u):
    # LEFT: a huge bonfire that burns out, then snow.  RIGHT: a small flame fed daily, warmth rings keep the snow away.
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    life = smooth((u - 0.3) / 0.7) * (1 - smooth((u - 2.6) / 2.2))
    for dx, k, wd in ((-55, .72, 95), (0, 1.0, 150), (55, .85, 105)):
        flame(cv, 410 + dx, GY - 16, 330 * life * k, wd * (0.55 + 0.45 * life), u + dx * .01)
    logs(cv, 410, GY)
    if u < 0.5 and u > 0.25:                                  # ignition flash ring
        cv.circle((410, GY - 40), 40 + 400 * (u - .25), 4, "w", 255 * (1 - (u - .25) / .25))
    for i in range(26):                                       # sparks
        tb = 0.5 + i * 0.13
        age = u - tb
        if 0 < age < 1.7 and tb < 3.8:
            x = 410 + 70 * math.sin(i * 2.3) + 34 * age * math.cos(i)
            y = GY - 60 - 330 * age * (0.6 + 0.4 * math.sin(i))
            cv.circle((x, y), 4, 3, "w", 255 * (1 - age / 1.7), fill=True)
    if u > 4.6:
        a = min(1.0, (u - 4.6) / 0.8)
        cv.line([(410, GY - 30), (400, GY - 90), (422, GY - 150), (408, GY - 220)], 3, "d", 120 * a * (1 - smooth((u - 7.5) / 1.5)))
    cold = smooth((u - 3.2) / 1.3)
    shv = 4 * math.sin(u * 55) * cold
    shw = (150 + shv, GY - 108 * SC2 - 72 * SC2)
    warm = stand(150, u, sc=SC2, hands=[(shw[0] - 46, shw[1] - 70 - 12 * math.sin(u * 3)), (shw[0] + 52, shw[1] - 66 + 12 * math.sin(u * 3))])
    chill = stand(150 + shv, u, sc=SC2, hands=[(shw[0] + 30, shw[1] + 40), (shw[0] - 30, shw[1] + 40)], lean=-8, sag=10)
    draw_fig(cv, blend(warm, chill, cold))
    # snow (both columns)
    sn = smooth((u - 3.4) / 1.0)
    for i in range(46):
        col = 0 if i < 23 else 1
        x = (60 + (i * 83) % 440) + (540 if col else 0) + 12 * math.sin(u * 1.5 + i)
        y = 480 + ((i * 53) + 140 * max(0.0, u - 3.4)) % (GY - 480)
        if col and math.hypot(x - 850, y - (GY - 60)) < 190:
            continue
        cv.circle((x, y), 3.4, 3, "w", 200 * sn, fill=True)
    # right: small gold flame, fed a twig every second
    cyc = ((u - 0.8) % 1.0) if u > 0.8 else 1.0
    fl = 30 * math.exp(-4 * cyc)
    logs(cv, 850, GY, "g")
    flame(cv, 850, GY - 16, 95 + fl + 5 * math.sin(u * 3), 60, u, "g")
    if u > 0.8:
        for j in range(3):                                    # warmth rings
            age = (u - 0.8 - j * 1.0) % 3.0 if False else ((u - 0.8) % 1.0) + j
            r = 50 + 150 * (age / 3.0)
            cv.circle((850, GY - 60), r, 3, "g", 170 * (1 - age / 3.0))
    shr = (690, GY - 108 * SC2 - 72 * SC2)
    thr = smooth(cyc / 0.4) if cyc < 0.4 else 0
    Jr = stand(690, u, sc=SC2, hands=[(shr[0] - 10, shr[1] + 100), (shr[0] + 50 + 26 * thr, shr[1] + 50 - 28 * thr)], lean=8)
    draw_fig(cv, Jr)
    if u > 0.8 and cyc < 0.45:
        f = cyc / 0.45
        p0, p1 = Jr["hR"], (850, GY - 50)
        tw = (p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f - 80 * math.sin(math.pi * f))
        cv.line([(tw[0] - 12, tw[1] + 4), (tw[0] + 12, tw[1] - 4)], 4, "g")
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

def climb_pose(x, fy, u, sc=SC2, still=False):
    p = 0 if still else u * 2 * math.pi * 1.1
    hip = (x, fy - 104 * sc)
    sh = (x, hip[1] - 72 * sc)
    head = (x, sh[1] - 36 * sc * .9)
    feet = [(x - 14, fy - 22 * max(0, math.sin(p + math.pi))), (x + 14, fy - 22 * max(0, math.sin(p)))]
    hands = [(x - 10, sh[1] - 84 + 38 * math.sin(p)), (x + 10, sh[1] - 84 - 38 * math.sin(p))]
    return rig(hip, sh, head, feet, hands, kpref=((-1, 0), (1, 0)), epref=((-1, .3), (1, .3)), sc=sc)

def tumble(J, ang, dy):
    cx, cy = J["hip"]
    ca, sa = math.cos(ang), math.sin(ang)
    return {k: (cx + (x - cx) * ca - (y - cy) * sa, cy + dy + (x - cx) * sa + (y - cy) * ca) for k, (x, y) in J.items()}

def star(cv, c, r, rot, val=255):
    for i in range(2):
        a = rot + i * math.pi / 2
        cv.line([(c[0] - r * math.cos(a), c[1] - r * math.sin(a)), (c[0] + r * math.cos(a), c[1] + r * math.sin(a))], 3, "w", val)

def s02A_3(cv, u):
    # two chains hang from a beam, one link per day.  LEFT: a missing link: the climber falls.  RIGHT: unbroken, climbs to the top.
    day = min(22, 1 + int(max(0, u - 0.5) / 0.3))
    beam, step = 560, 22
    cv.line([(60, beam), (1020, beam)], 5, "d", 200)
    gap_y, u_b, g = 900, 2.4, 2600.0
    # RIGHT: gold chain + climber
    for i in range(int((GY - beam) / step)):
        y = beam + 14 + i * step
        if i % 2 == 0:
            ell(cv, (810, y), 8, 14, 4, "g")
        else:
            ell(cv, (810, y), 5, 10, 4, "g")
    fyr = max(GY - 80 * max(0.0, u - 0.5), 890)
    draw_fig(cv, climb_pose(810, fyr, u, still=(fyr <= 890)))
    # LEFT: chain with a missing link
    sway = 3 * math.sin(u * 2.5)
    tau = u - u_b
    n_up = int((gap_y - 10 - beam) / step)
    for i in range(n_up):                                      # upper part stays on the beam
        y = beam + 14 + i * step
        x = 270 + sway * (1 - i / n_up) if tau > 0 else 270
        ell(cv, (x, y), 8 if i % 2 == 0 else 5, 14 if i % 2 == 0 else 10, 4, "w")
    for i in range(int((GY - gap_y - 14) / step)):             # lower part: falls when the climber arrives
        y0 = gap_y + 22 + i * step
        if tau <= 0:
            ell(cv, (270, y0), 8 if i % 2 == 0 else 5, 14 if i % 2 == 0 else 10, 4, "w")
        else:
            t2 = max(0.0, tau - i * 0.004)
            yy = min(y0 + 0.5 * g * t2 * t2, GY - 8 - (i % 3) * 6)
            xx = 270 + (24 + (i * 37) % 70) * (smooth(t2 / 0.5)) * (1 if i % 2 else -1)
            rot = 2.5 * min(t2, 0.6) * (1 if i % 2 else -1)
            ell(cv, (xx, yy), 14 if (i % 2 == 0) else 9, 8 if (i % 2 == 0) else 6, 4, "w", rot=rot)
    if tau <= 0:
        ell(cv, (270, gap_y), 8, 14, 3, "d", 130)             # the missing link, dashed ghost
        cv.texts.append(("MISSED", 270 + 70, gap_y, 22, DIM, smooth((u - 1.0) / 0.4), 3))
    fyl = GY - 80 * max(0.0, min(u, u_b) - 0.5)
    Jc = climb_pose(270, fyl, min(u, u_b))
    if tau <= 0:
        draw_fig(cv, Jc)
    else:
        dymax = GY - fyl
        tland = math.sqrt(2 * dymax / g)
        f = min(tau / tland, 1.0)
        J = tumble(Jc, 2 * math.pi * smooth(f) * -1, min(0.5 * g * tau * tau, dymax))
        if tau > tland:
            w = smooth((tau - tland - 0.1) / 0.5)
            J = blend(J, sit(270, GY, u, sc=SC2, slump=1.0), w)
            for i in range(3):
                a = u * 4 + i * 2.1
                star(cv, (J["head"][0] + 55 * math.cos(a), J["head"][1] - 48 + 12 * math.sin(a)), 9, a, 255 * w)
        draw_fig(cv, J, eyes="x" if tau > tland else "dot")
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

SCENES.update({("02A", 0): s02A_1, ("02A", 1): s02A_2, ("02A", 2): s02A_3})


# ------------------------------------------------------------------ the stories of 02B
def drop(cv, x, y, a, layer="w"):
    cv.circle((x, y), 4, 3, layer, 230 * a, fill=True)

def tree(cv, x, h, layer="g"):
    """a growing gold tree: trunk, branches, leaf rings, canopy"""
    if h < 6:
        return
    top = GY - h
    pts = [(x + 6 * math.sin(i / 5), GY - h * i / 10) for i in range(11)]
    cv.line(pts, 6, layer)
    for k in range(4):
        fy = 0.30 + 0.17 * k
        if h / 420 < fy - 0.05:
            continue
        g = smooth((h / 420 - (fy - 0.05)) / 0.2)
        y = GY - h * fy
        for sgn in (-1, 1):
            ex, ey = x + sgn * (36 + 14 * k) * g, y - 30 * g
            cv.line([(x, y), (ex, ey)], 4, layer)
            cv.circle((ex, ey - 8), 18 * g, 4, layer)
    cv.circle((x, top - 10), 56 * smooth(h / 420), 4, layer)
    if h > 380:
        cv.circle((x - 20, top - 10), 8, 3, layer, fill=True)
        cv.circle((x + 24, top + 6), 8, 3, layer, fill=True)

def s02B_1(cv, u):
    # LEFT: digs the seed up every day to check.  RIGHT: waters it and waits, a tree grows.
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    # --- left
    cyc = ((u - 0.3) % 1.6) / 1.6 if u > 0.3 else 0.0
    mx = 400
    cv.line([(mx - 80 + 160 * i / 16, GY - 30 * math.sin(math.pi * i / 16)) for i in range(17)], 4)
    lift = bump(cyc, 0.0, 0.2, 0.3, 0.5)
    up = bump(cyc, 0.3, 0.45, 0.6, 0.8)
    seed = (mx, GY - 22 - 150 * up)
    cv.circle(seed, 9, 4, "w")
    if up < 0.05:
        a = smooth(cyc / 0.3) * (1 - smooth((cyc - 0.9) / 0.1))
        cv.line([(mx, GY - 30), (mx - 3, GY - 30 - 14 * a)], 3, "w", 200)
    sh = (230, GY - 108 * SC2 - 72 * SC2)
    H = (sh[0] + 54, sh[1] + 92)
    T = (mx - 14, GY - 6 - 8 * lift + (1 - lift) * -30 * (1 - smooth(cyc / .1)) if False else GY - 10 - 40 * (1 - lift) * 0)
    T = (mx - 16, GY + 6 - 10 * lift - 150 * (1 - lift) * (1 if cyc < 0.45 and cyc > 0.0 and False else 0))
    stab = bump(cyc, 0.02, 0.15, 0.25, 0.4)
    T = (mx - 16 - 60 * (1 - stab), GY - 20 - 110 * (1 - stab) + 14 * stab)
    dx, dy = H[0] - T[0], H[1] - T[1]
    n = math.hypot(dx, dy)
    ux, uy = dx / n, dy / n
    top = (H[0] + ux * 70, H[1] + uy * 70)
    Jl = stand(210, u, sc=SC2, hands=[(sh[0] + 50, sh[1] + 70), H], lean=18)
    draw_fig(cv, Jl)
    cv.line([T, top], 5)
    px, py = -uy, ux
    cv.line([T, (T[0] + ux * 46 + px * 15, T[1] + uy * 46 + py * 15), (T[0] + ux * 46 - px * 15, T[1] + uy * 46 - py * 15), T], 4)
    if 0.12 < cyc < 0.45:                                   # flying soil
        a = (cyc - 0.12) / 0.33
        for i in range(6):
            cv.circle((mx + (i - 2.5) * 22 * a, GY - 40 - 90 * math.sin(math.pi * a) * (0.5 + i * 0.1)), 4, 3, "d", 200 * (1 - a), fill=True)
    # --- right
    h = 14 + 410 * smooth((u - 0.6) / 7.2)
    tree(cv, 850, h)
    cyc2 = ((u - 0.5) % 1.4) / 1.4 if u > 0.5 else 0.0
    pour = bump(cyc2, 0.1, 0.25, 0.75, 0.9)
    shr = (690, GY - 108 * SC2 - 72 * SC2)
    Hc = (shr[0] + 66, shr[1] + 62)
    Jr = stand(690, u, sc=SC2, hands=[(shr[0] - 10, shr[1] + 100), Hc], lean=6)
    draw_fig(cv, Jr)
    can = [(Hc[0] - 24, Hc[1] - 14), (Hc[0] + 26, Hc[1] - 14), (Hc[0] + 22, Hc[1] + 26), (Hc[0] - 24, Hc[1] + 26), (Hc[0] - 24, Hc[1] - 14)]
    cv.line(can, 4, "g")
    tip = (Hc[0] + 70, Hc[1] + 8 + 22 * pour)
    cv.line([(Hc[0] + 22, Hc[1] + 10), tip], 4, "g")
    if pour > 0.1:
        for j in range(6):
            a = ((u * 2.2 + j / 6) % 1)
            drop(cv, tip[0] + 8 + 6 * j * 0.3, tip[1] + 8 + (GY - 20 - tip[1]) * a, pour * (1 - a * .3), "g")
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

def oven(cv, x0, opened, layer="w", val=255):
    cv.rect(x0, GY - 260, x0 + 220, GY, 5, layer, val)
    cv.rect(x0 + 25, GY - 200, x0 + 195, GY - 60, 4, layer, val * (0.45 if opened < 0.5 else 0.9))
    for k in range(3):
        cv.circle((x0 + 50 + 60 * k, GY - 232), 9, 3, layer, val)
    if opened > 0.5:
        cv.line([(x0 + 15, GY - 45), (x0 + 205, GY - 45), (x0 + 188, GY - 6), (x0 + 32, GY - 6), (x0 + 15, GY - 45)], 4, layer, val)
    else:
        cv.line([(x0 + 25, GY - 130), (x0 + 195, GY - 130)], 2, layer, 120)

def clock_face(cv, c, minute, layer="w", r=36):
    cv.circle(c, r, 4, layer)
    for k in range(4):
        a = k * math.pi / 2
        cv.line([(c[0] + (r - 8) * math.cos(a), c[1] + (r - 8) * math.sin(a)), (c[0] + r * math.cos(a), c[1] + r * math.sin(a))], 3, layer)
    a = 2 * math.pi * minute / 60 - math.pi / 2
    cv.line([c, (c[0] + (r - 8) * math.cos(a), c[1] + (r - 8) * math.sin(a))], 4, layer)

def s02B_2(cv, u):
    # LEFT: pulls the cake out at minute 2, raw.  RIGHT: waits 30 minutes, a perfect cake.
    m_l = min(2.0, 2.0 * u / 1.2)
    m_r = 30 * min(1.0, max(0.0, (u - 0.4) / 6.2))
    open_l = u > 1.3
    oven(cv, 300, 1.0 if open_l else 0.0)
    clock_face(cv, (410, GY - 330), m_l)
    tray_y = GY - 62
    pan_t = smooth((u - 1.5) / 0.7)
    sh = (150, GY - 108 * SC2 - 72 * SC2)
    Hl = (sh[0] + 70, sh[1] + 70)
    if u > 1.3:
        px = 410 + (Hl[0] + 20 - 410) * pan_t
        py = tray_y + (Hl[1] + 16 - tray_y) * pan_t
    else:
        px, py = 410, tray_y
    if u < 1.3:
        cv.line([(340, tray_y + 6), (480, tray_y + 6)], 4, "w", 150)
    # raw cake: flat blob with drips
    cv.line([(px - 55, py + 8), (px + 55, py + 8)], 4)
    blob = [(px - 50 + 100 * i / 14, py + 4 - 14 * math.sin(math.pi * i / 14)) for i in range(15)]
    cv.line(blob, 4)
    if u > 1.7:
        k = smooth((u - 1.7) / 1.5)
        for dx in (-34, -4, 30):
            cv.line([(px + dx, py + 10), (px + dx, py + 10 + 46 * k)], 3, "w", 200)
            cv.circle((px + dx, py + 10 + 46 * k + 6), 5, 3, "w", 200)
        cv.texts.append(("RAW", px, py - 38, 26, DIM, smooth((u - 2.2) / 0.4), 3))
    slump = smooth((u - 2.2) / 0.8)
    Jl = stand(150, u, sc=SC2, hands=[(sh[0] + 20, sh[1] + 100), Hl if u > 1.3 else (sh[0] + 90, sh[1] + 60)], lean=22 * slump + 6 * (1 - slump), sag=8 * slump)
    draw_fig(cv, Jl)
    # right
    x0 = 830
    done = u > 6.7
    oven(cv, x0, 1.0 if done else 0.0, "w")
    clock_face(cv, (x0 + 110, GY - 330), m_r, "g")
    rise = smooth((u - 1.0) / 5.5)
    if not done:
        cv.line([(x0 + 40, tray_y + 6), (x0 + 180, tray_y + 6)], 4, "g", 160)
        if rise > 0.02:
            cv.line([(x0 + 60 + 100 * i / 18, tray_y + 2 - 14 * math.sin(math.pi * i / 18) - 70 * rise * math.sin(math.pi * i / 18) ** .8) for i in range(19)], 4, "g")
    # figure: sits and waits, then stands and lifts the perfect cake
    wk = smooth((u - 6.6) / 0.6)
    Js = sit(660, GY, u, sc=SC2, slump=0.1)
    if wk < 1:
        for k in range(3):
            a = (u * 0.5 + k * .33) % 1
            cv.texts.append(("Z", Js["head"][0] + 30 + 22 * k, Js["head"][1] - 46 - 130 * a, 24 + 6 * k, DIM, (1 - a) * (1 - wk), 0))
    shr = (660, GY - 108 * SC2 - 72 * SC2)
    cake_c = (x0 + 110, tray_y - 10)
    lift = smooth((u - 7.2) / 0.7)
    Hup = (shr[0] + 30, shr[1] - 120)
    hand_t = (cake_c[0] + (Hup[0] - cake_c[0]) * lift - 60 * (1 - lift) * 0, cake_c[1] + (Hup[1] - cake_c[1]) * lift)
    st = stand(660, u, sc=SC2, hands=[(shr[0] - 30 - 10 * lift, shr[1] + 100 - 190 * lift), (hand_t[0] if u > 7.0 else shr[0] + 130, hand_t[1] if u > 7.0 else shr[1] + 80)], lean=8)
    Jr = blend(Js, st, wk)
    draw_fig(cv, Jr)
    if done:
        cx = cake_c[0] + (Hup[0] + 40 - cake_c[0]) * lift
        cy = cake_c[1] + (Hup[1] - 6 - cake_c[1]) * lift
        cv.line([(cx - 52, cy + 10), (cx + 52, cy + 10)], 4, "g")
        cv.line([(cx - 48 + 96 * i / 18, cy + 8 - 52 * math.sin(math.pi * i / 18) ** .8) for i in range(19)], 4, "g")
        for k in range(3):
            a = (u * 0.8 + k * .33) % 1
            cv.line([(cx - 20 + 20 * k, cy - 50 - 90 * a), (cx - 14 + 20 * k, cy - 70 - 90 * a)], 3, "g", 200 * (1 - a))
        star(cv, (cx, cy - 66), 12, u * 3)
    return dict(lc=f"MINUTE  {int(m_l)}", rc=f"MINUTE  {int(m_r)}")

def s02B_3(cv, u):
    # two miners in a tunnel. LEFT stops 1 m from the gold, RIGHT keeps hacking and strikes it.
    ceil = 1010
    m_l = 99 * min(1.0, max(0.0, (u - 0.4) / 5.0))
    m_r = 100 * min(1.0, max(0.0, (u - 0.4) / 6.4))
    for (x0, m, col, gold_x) in ((40, m_l, 0, 462), (580, m_r, 1, 1002)):
        face = x0 + 290 + 1.2 * m
        cv.line([(x0, ceil), (face, ceil)], 4, "d", 200)
        cv.line([(face, ceil), (face, GY)], 4, "w", 230)
        for i in range(14):                                   # rock hatch beyond the face
            for j in range(7):
                xx, yy = face + 18 + i * 24, ceil + 24 + j * 58
                if xx < x0 + 490:
                    cv.line([(xx, yy), (xx + 12, yy - 10)], 2, "d", 120)
        cv.line([(face, ceil), (x0 + 495, ceil)], 4, "d", 200)
        cv.line([(x0 + 495, ceil), (x0 + 495, GY)], 4, "d", 200)
    # --- left miner: hacks, quits, walks away
    face_l = 40 + 290 + 1.2 * m_l
    quit_t = 5.6
    if u < quit_t:
        swing = 0.5 - 0.5 * math.cos(2 * math.pi * u / 0.55)
        px = face_l - 165
        sh = (px, GY - 108 * SC2 - 72 * SC2)
        Hh = (sh[0] + 80 - 90 * (1 - swing), sh[1] + 40 - 80 * (1 - swing))
        J = stand(px, u, sc=SC2, hands=[(Hh[0] - 10, Hh[1] + 10), Hh], lean=10)
        draw_fig(cv, J)
        tipx, tipy = face_l - 10, GY - 190 + 20 * swing
        cv.line([Hh, (tipx, tipy)], 5)
        cv.line([(tipx - 4, tipy - 34), (tipx - 4, tipy + 34)], 5)
        if swing > 0.9:
            for i in range(4):
                cv.circle((face_l - 14 - 20 * i, tipy - 20 + 30 * i * .3), 3, 3, "d", 220, fill=True)
    else:
        a = u - quit_t
        px = face_l - 165 - 90 * smooth(a / 2.0)
        J = walker(px, u, sc=SC2, f=0.9)
        draw_fig(cv, J, face=-1)
        if a < 1.2:                                          # throws the pickaxe away
            tx, ty = px + 80 - 220 * a, GY - 300 - 90 * math.sin(math.pi * a / 1.2) + 260 * a * a
            ang = a * 9
            cv.line([(tx - 30 * math.cos(ang), ty - 30 * math.sin(ang)), (tx + 30 * math.cos(ang), ty + 30 * math.sin(ang))], 5)
        else:
            cv.line([(px - 160, GY - 6), (px - 100, GY - 18)], 5)
            cv.line([(px - 140, GY - 40), (px - 140, GY + 8)], 5)
        g = smooth((u - 7.0) / 0.8)                          # the gold was one metre away
        gx = 462
        if g > 0:
            cv.line([(gx - 20, GY - 150), (gx, GY - 190), (gx + 24, GY - 150), (gx, GY - 110), (gx - 20, GY - 150)], 4, "g", 200 * g)
            star(cv, (gx + 36, GY - 200), 10, u * 3, 255 * g)
            cv.texts.append(("1 M", gx, GY - 70, 28, GOLD, g, 3))
    # --- right miner keeps hacking, then strikes gold
    face_r = 580 + 290 + 1.2 * m_r
    hit_t = 6.8
    swing = 0.5 - 0.5 * math.cos(2 * math.pi * u / 0.55)
    px = face_r - 165
    sh = (px, GY - 108 * SC2 - 72 * SC2)
    if u < hit_t + 0.3:
        Hh = (sh[0] + 80 - 90 * (1 - swing), sh[1] + 40 - 80 * (1 - swing))
        Jr = stand(px, u, sc=SC2, hands=[(Hh[0] - 10, Hh[1] + 10), Hh], lean=10)
        draw_fig(cv, Jr)
        tipx, tipy = face_r - 10, GY - 190 + 20 * swing
        cv.line([Hh, (tipx, tipy)], 5)
        cv.line([(tipx - 4, tipy - 34), (tipx - 4, tipy + 34)], 5)
    else:
        b = smooth((u - hit_t - 0.3) / 0.5)
        Jr = stand(px, u, sc=SC2, hands=[(sh[0] - 50 - 10 * b, sh[1] - 90 * b + 100 * (1 - b)), (sh[0] + 50 + 10 * b, sh[1] - 90 * b + 100 * (1 - b))], lean=0)
        draw_fig(cv, Jr)
    if u > hit_t:
        a = u - hit_t
        cx, cy = 1002, GY - 150
        cv.circle((cx, cy), 30 + 260 * a, 4, "g", 255 * max(0, 1 - a / 0.9))
        for i in range(16):
            ang = i * 0.39
            r1 = 40 + 220 * a
            cv.line([(cx + r1 * 0.6 * math.cos(ang), cy + r1 * 0.6 * math.sin(ang)), (cx + r1 * math.cos(ang), cy + r1 * math.sin(ang))], 3, "g", 255 * max(0, 1 - a / 1.2))
        for i in range(7):                                    # nuggets rain down
            nx = 940 + i * 20
            ny = min(GY - 12 - (i % 3) * 14, cy - 90 + 700 * (a - i * .04) ** 2 if a > i * .04 else cy)
            cv.line([(nx - 12, ny + 8), (nx - 4, ny - 10), (nx + 8, ny - 8), (nx + 12, ny + 8), (nx - 12, ny + 8)], 4, "g")
    return dict(lc=f"DEPTH  {int(m_l)} M", rc=f"DEPTH  {int(m_r)} M")

SCENES.update({("02B", 0): s02B_1, ("02B", 1): s02B_2, ("02B", 2): s02B_3})


# ------------------------------------------------------------------ the stories of 03A
def shifted(J, dx=0.0, dy=0.0):
    return {k: (x + dx, y + dy) for k, (x, y) in J.items()}

def solid_ell(cv, c, rx, ry, layer="p", val=255):
    cv.poly([(c[0] + rx * math.cos(2 * math.pi * i / 28), c[1] + ry * math.sin(2 * math.pi * i / 28)) for i in range(28)], layer, val)

def balloon(cv, c, layer="w", val=255, r=30):
    if layer == "g":
        solid_ell(cv, c, r, r * 1.25, "g", 255)
        ell(cv, (c[0] - r * .35, c[1] - r * .4), r * .22, r * .34, 3, "w", 120, rot=0.4)
    else:
        solid_ell(cv, c, r, r * 1.25, "p", val)
        ell(cv, c, r, r * 1.25, 3, "d", 200)
        ell(cv, (c[0] - r * .35, c[1] - r * .4), r * .2, r * .3, 3, "w", 110, rot=0.4)
    cv.line([(c[0] - 6, c[1] + r * 1.25 + 7), (c[0], c[1] + r * 1.25), (c[0] + 6, c[1] + r * 1.25 + 7)], 3, layer, val)

def burst(cv, c, age, layer="w", n=9, r0=20, r1=70):
    if age < 0 or age > 0.35:
        return
    a = age / 0.35
    for i in range(n):
        ang = i * 2 * math.pi / n + 0.3
        cv.line([(c[0] + (r0 + (r1 - r0) * a * .6) * math.cos(ang), c[1] + (r0 + (r1 - r0) * a * .6) * math.sin(ang)),
                 (c[0] + (r0 + (r1 - r0) * a) * math.cos(ang), c[1] + (r0 + (r1 - r0) * a) * math.sin(ang))], 3, layer, 255 * (1 - a))

def cloud(cv, c, s=1.0):
    for dx, dy, r in ((-34, 6, 22), (0, -8, 30), (36, 4, 24)):
        cv.circle((c[0] + dx * s, c[1] + dy * s), r * s, 3, "d", 150)

def s03A_1(cv, u):
    # LEFT: five balloons pull him five ways and pop.  RIGHT: one gold balloon lifts him into the sky.
    pulls = [-62, -26, 2, 30, 64]
    pop_t = {0: 2.2, 4: 3.3, 1: 4.4, 3: 5.5}
    alive = [i for i in range(5) if not (i in pop_t and u > pop_t[i])]
    frac = len(alive) / 5
    dx = 44 * math.sin(u * 1.9) * frac
    hop = 16 * abs(math.sin(u * 3.2)) * frac
    shy = GY - 108 * SC2 - 72 * SC2
    cx = 270 + dx
    J = shifted(stand(cx, u, sc=SC2, hands=[(cx - 14, shy - 80), (cx + 14, shy - 80)], lean=dx * 0.25), 0, -hop)
    draw_fig(cv, J)
    hc = (cx, shy - 80 - hop)
    for i in range(5):
        ang = math.radians(pulls[i] + 12 * math.sin(u * 2.1 + i * 1.3))
        b = (hc[0] + (250 + 14 * math.sin(u * 2.7 + i)) * math.sin(ang), hc[1] - (250 + 14 * math.sin(u * 2.7 + i)) * math.cos(ang))
        if i in pop_t and u > pop_t[i]:
            burst(cv, b if u < pop_t[i] + 0.4 else hc, u - pop_t[i])
            cv.line([hc, (hc[0] + (i - 2) * 9, hc[1] + 54 + 8 * math.sin(u * 3 + i))], 3, "w", 170)
            continue
        cv.line([hc, b], 3, "w", 200)
        balloon(cv, b)
    rise = 400 * smooth((u - 0.8) / 6.4)
    Jr = shifted(stand(810, u, sc=SC2, hands=[(810 - 12, shy - 80), (810 + 12, shy - 80)]), 8 * math.sin(u * 1.6) * smooth(rise / 60), -rise - 6)
    draw_fig(cv, Jr, )
    hr = (810 + 8 * math.sin(u * 1.6) * smooth(rise / 60), shy - 80 - rise - 6)
    bpos = (hr[0], hr[1] - 235)
    cv.line([hr, bpos], 3, "g", 220)
    balloon(cv, bpos, "g", r=34)
    for k, (cxk, cyk) in enumerate(((650, 700), (980, 860), (700, 1050), (960, 1180), (760, 560))):
        yy = cyk + rise * 0.8
        if 480 < yy < 1330:
            cloud(cv, (cxk, yy), 0.9)
    return dict(lc=f"BALLOONS  {len(alive)}", rc=f"ALTITUDE  {int(rise * 2)} M")

def s03A_2(cv, u):
    # LEFT: phone buzzes, notifications bury him.  RIGHT: reads; a gold dome bounces them off and the pages become stairs.
    n = min(12, int(max(0, u - 0.8) / 0.5) + 1) if u > 0.8 else 0
    Jl = sit(270, GY, u, sc=SC2, slump=0.4)
    buzz = max([bump(u, 0.8 + 0.5 * k, 0.85 + 0.5 * k, 0.9 + 0.5 * k, 1.1 + 0.5 * k) for k in range(12)] + [0])
    Jl["head"] = (Jl["head"][0] + 9 * buzz, Jl["head"][1])
    draw_fig(cv, Jl)
    ph = (Jl["hL"][0] + 8, Jl["hL"][1] - 12)
    sh = 3 * math.sin(u * 70) * (1 if n else 0)
    cv.poly([(ph[0] - 13 + sh, ph[1] - 22), (ph[0] + 13 + sh, ph[1] - 22), (ph[0] + 13 + sh, ph[1] + 22), (ph[0] - 13 + sh, ph[1] + 22)], "p")
    cv.rect(ph[0] - 13 + sh, ph[1] - 22, ph[0] + 13 + sh, ph[1] + 22, 2, "d", 220)
    for k in range(12):
        t0 = 0.8 + 0.5 * k
        age = u - t0
        if age < 0:
            continue
        side = -1 if k % 2 == 0 else 1
        sx, sy = 270 + side * 330, 760 + (k * 97) % 380
        tx = 270 + ((k % 4) - 1.5) * 52
        ty = GY - 44 - (k // 4) * 50
        f = smooth(age / 0.45)
        x, y = sx + (tx - sx) * f, sy + (ty - sy) * f
        x = min(max(x, 40), 520)
        cv.poly([(x - 24, y - 17), (x + 24, y - 17), (x + 24, y + 17), (x - 24, y + 17)], "r")
        cv.texts.append(("!", x, y - 1, 24, WHITE, 1.0, 0))
    # right
    cv.line([(805 + 235 * math.cos(a), GY - 40 + 235 * math.sin(a)) for a in [math.pi + i * math.pi / 30 for i in range(31)]], 4, "g", 150)
    for k in range(12):
        t0 = 0.8 + 0.5 * k
        age = u - t0
        if age < 0 or age > 0.9:
            continue
        side = -1 if k % 2 == 0 else 1
        sx, sy = 810 + side * 250, 760 + (k * 97) % 380
        tx, ty = 805 + side * 235 * 0.93, GY - 40 - 85
        f = min(1.0, age / 0.4)
        x, y = sx + (tx - sx) * f, sy + (ty - sy) * f
        if age < 0.4:
            cv.poly([(x - 24, y - 17), (x + 24, y - 17), (x + 24, y + 17), (x - 24, y + 17)], "r", 190)
        else:
            burst(cv, (tx, ty), age - 0.4, "g", 8, 10, 46)
    Jr = sit(790, GY, u, sc=SC2, slump=0.1)
    draw_fig(cv, Jr)
    pg = int(max(0, u - 0.6) / 0.5)
    bk = (Jr["hL"][0] + 22, Jr["hL"][1] - 20)
    cv.poly([(bk[0] - 32, bk[1] - 32), (bk[0], bk[1] - 24), (bk[0] + 32, bk[1] - 32), (bk[0] + 32, bk[1] - 6), (bk[0], bk[1] + 2), (bk[0] - 32, bk[1] - 6)], "p")
    cv.line([(bk[0] - 30, bk[1] - 8), (bk[0], bk[1]), (bk[0] + 30, bk[1] - 8)], 4, "g")
    cv.line([(bk[0] - 30, bk[1] - 30), (bk[0], bk[1] - 22), (bk[0] + 30, bk[1] - 30)], 3, "g", 200)
    cv.line([(bk[0] - 30, bk[1] - 30), (bk[0] - 30, bk[1] - 8)], 3, "g")
    cv.line([(bk[0] + 30, bk[1] - 30), (bk[0] + 30, bk[1] - 8)], 3, "g")
    for i in range(min(pg, 7)):
        x0 = 930 + i * 16
        cv.poly([(x0, GY - (i + 1) * 20), (x0 + 16, GY - (i + 1) * 20), (x0 + 16, GY), (x0, GY)], "p")
        cv.rect(x0, GY - (i + 1) * 20, x0 + 16, GY, 3, "g")
    return dict(lc=f"BUZZ  {n}", rc=f"PAGES  {pg}")

def s03A_3(cv, u):
    # LEFT: sprints on a treadmill, smokes, goes nowhere.  RIGHT: easy jog on a real road, finish arch appears.
    belt_y = GY - 30
    cv.poly([(100, belt_y), (440, belt_y), (440, belt_y + 24), (100, belt_y + 24)], "p")
    cv.line([(100, belt_y), (440, belt_y)], 5, "d", 230)
    cv.line([(100, belt_y), (100, belt_y + 22)], 4)
    cv.line([(440, belt_y), (440, belt_y + 22)], 4)
    for k in range(9):
        x = 100 + ((k * 40 - u * 420) % 340)
        cv.line([(x, belt_y + 5), (x, belt_y + 17)], 3, "d", 180)
    cv.line([(450, belt_y), (470, belt_y - 300), (360, belt_y - 330)], 4, "w", 200)
    cv.poly([(336, belt_y - 366), (404, belt_y - 366), (404, belt_y - 318), (336, belt_y - 318)], "p")
    cv.rect(336, belt_y - 366, 404, belt_y - 318, 3, "d", 220)
    J = walker(270, u, sc=SC2, f=3.4, y=belt_y)
    draw_fig(cv, J)
    for i in range(5):
        a = (u * 1.4 + i * .2) % 1
        cv.circle((J["head"][0] - 30 - 90 * a, J["head"][1] - 20 + 120 * a * a - 60 * a), 5, 3, "d", 220 * (1 - a))
    if u > 3.5:
        for i in range(3):
            a = (u * 0.6 + i * 0.33) % 1
            x = 120 + 14 * math.sin(u * 3 + i)
            cv.circle((x + 10 * i, belt_y - 20 - 190 * a), 10 + 22 * a, 3, "d", 150 * (1 - a) * smooth((u - 3.5) / 0.6))
    # right: road with trees
    sc_r = 210 * u
    tick_ground(cv, 580, 1040, sc_r)
    for k in range(-1, 6):
        x = 640 + ((k * 260 - sc_r) % 1300) - 60
        if 580 < x < 1040:
            cv.poly([(x - 6, GY), (x + 6, GY), (x + 4, GY - 130), (x - 4, GY - 130)], "p")
            solid_ell(cv, (x, GY - 170), 44, 46, "p")
    if u > 5.2:
        ax = 1100 - (u - 5.2) * 210
        ax = max(ax, 930)
        cv.line([(ax - 60, GY), (ax - 60, GY - 300), (ax + 60, GY - 300), (ax + 60, GY)], 6, "g")
        cv.texts.append(("FINISH", ax, GY - 330, 26, GOLD, smooth((u - 5.4) / 0.4), 3))
    Jr = walker(760, u, sc=SC2, f=1.6)
    draw_fig(cv, Jr)
    dist = 800 * min(1.0, max(0.0, (u - 0.4) / 5.6))
    return dict(lc="DISTANCE  0 M", rc=f"DISTANCE  {int(dist)} M")

SCENES.update({("03A", 0): s03A_1, ("03A", 1): s03A_2, ("03A", 2): s03A_3})

# ------------------------------------------------------------------ the stories of 03B
def arrow(cv, p0, p1, layer="w", val=255):
    cv.line([p0, p1], 4, layer, val)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    n = math.hypot(dx, dy) or 1
    ux, uy = dx / n, dy / n
    for s_ in (-1, 1):
        cv.line([p1, (p1[0] - ux * 14 - s_ * uy * 8, p1[1] - uy * 14 + s_ * ux * 8)], 3, layer, val)
    for s_ in (-1, 1):
        cv.line([p0, (p0[0] - ux * -12 - s_ * uy * 8 - ux * 14, p0[1] - uy * -12 + s_ * ux * 8 - uy * 14)], 3, layer, val * .8)

def target(cv, c, layer="w", val=255):
    cv.line([(c[0], c[1] + 56), (c[0], GY)], 4, layer, val)
    for r in (56, 36, 16):
        cv.circle(c, r, 4, layer, val)

def archer(cv, x, u, pull, layer="w"):
    shy = GY - 108 * SC2 - 72 * SC2
    front = (x + 120, shy + 16)
    back = (x + 120 - 70 * pull - 20, shy + 16)
    J = stand(x, u, sc=SC2, hands=[front, back], lean=4)
    draw_fig(cv, J)
    bx, by = front
    pts = [(bx - 40 * math.sin(math.pi * i / 12) + 0, by - 80 + 160 * i / 12) for i in range(13)]
    cv.line(pts, 5, layer)
    nock = (back[0], back[1]) if pull > 0.02 else (bx - 2, by)
    cv.line([pts[0], nock, pts[-1]], 3, layer, 220)
    return J, nock

def s03B_1(cv, u):
    # LEFT: ten arrows at once, all miss.  RIGHT: one arrow, bullseye, again and again.
    tl, tr = (470, GY - 190), (1010, GY - 190)
    target(cv, tl)
    target(cv, tr, "g")
    per = 2.0
    k = int(max(0, u - 0.2) // per) if u > 0.2 else 0
    ph = ((u - 0.2) % per) if u > 0.2 else 0
    pull = smooth(ph / 0.7) if ph < 0.8 else 0
    J, nock = archer(cv, 90, u, pull)
    fired = ph >= 0.8
    shy = GY - 108 * SC2 - 72 * SC2
    bow = (210, shy + 16)
    # ten arrows (this volley in flight, previous volleys stuck on the ground)
    for vol in range(k + 1):
        for j in range(10):
            ang = math.radians(-34 + 7.5 * j)
            land_x = 250 + 25 * j + 10 * math.sin(j * 5 + vol)
            if abs(land_x - 470) < 55:
                land_x = 570 if j % 2 else 330 + 8 * j
            if land_x > 536:
                land_x = 300 + 17 * j
            if vol < k:
                a = 1.0
            elif fired:
                a = min(1.0, (ph - 0.8) / 0.8)
            else:
                continue
            x = bow[0] + (land_x - bow[0]) * a
            y = bow[1] + (GY - 8 - bow[1]) * a - 330 * math.sin(math.pi * a) * (0.5 + 0.05 * j)
            if a >= 1.0:
                cv.line([(land_x, GY), (land_x - 22 * math.sin(ang) - 6, GY - 40)], 3, "w", 200)
            else:
                arrow(cv, (x - 20, y - 6 * math.sin(ang) * 0), (x, y))
    if not fired and pull > 0.02:
        for j in range(10):
            ang = math.radians(-34 + 7.5 * j)
            cv.line([nock, (bow[0] + 40 * math.cos(ang), bow[1] + 40 * math.sin(ang) * 0.8)], 3, "w", 170)
    # right: one arrow
    shyr = shy
    pullr = smooth(ph / 0.7) if ph < 0.8 else 0
    Jr, nockr = archer(cv, 640, u, pullr, "g")
    hits = k + (1 if ph >= 1.5 else 0)
    for vol in range(k + 1):
        if vol < k or ph >= 0.8:
            a = 1.0 if vol < k else min(1.0, (ph - 0.8) / 0.7)
            off = ((vol * 7) % 5 - 2) * 3
            tip = (tr[0] - 8, tr[1] + off)
            sx, sy = 760, shyr + 16
            x = sx + (tip[0] - sx) * a
            y = sy + (tip[1] - sy) * a - 30 * math.sin(math.pi * a)
            tail = (x - 90 * (1 if a >= 1 else 1), y + 0)
            if a >= 1.0:
                cv.line([tip, (tip[0] - 80, tip[1] - 6 + off * .2)], 4, "g")
            else:
                arrow(cv, (x - 70, y), (x, y), "g")
    if 1.5 <= ph < 2.0:
        cv.circle(tr, 20 + 80 * (ph - 1.5), 4, "g", 255 * (1 - (ph - 1.5) / 0.5))
    return dict(lc="HITS  0", rc=f"HITS  {hits}")

def s03B_2(cv, u):
    # LEFT: juggles four things and drops them all.  RIGHT: carries one box all the way and delivers it.
    drops = {0: 2.0, 1: 3.4, 2: 4.8, 3: 6.0}
    shy = GY - 108 * SC2 - 72 * SC2
    hy = shy + 40
    inair = sum(1 for i in range(4) if u < drops[i])
    mess = 1 - inair / 4
    J = stand(270, u, sc=SC2, hands=[(270 - 70 + 14 * math.sin(u * 5), hy + 6 * math.sin(u * 5)), (270 + 70 - 14 * math.sin(u * 5), hy - 6 * math.sin(u * 5))], lean=-4 * mess)
    draw_fig(cv, J)
    for i in range(4):
        phi = u * 5.0 + i * math.pi / 2
        bx = 270 + 70 * math.cos(phi)
        by = hy - 20 - 210 * abs(math.sin(phi * 0.5)) ** 1.0
        if u >= drops[i]:
            tau = u - drops[i]
            phd = drops[i] * 5.0 + i * math.pi / 2
            x0 = 270 + 70 * math.cos(phd)
            y0 = hy - 20 - 210 * abs(math.sin(phd * 0.5))
            yy = min(y0 + 1800 * tau * tau * 0.5, GY - 16)
            xx = x0 + (90 + 30 * i) * (1 - math.exp(-3 * tau)) * (1 if i % 2 else -1) * 0.8
            if yy >= GY - 16:
                yy = GY - 16 - 14 * abs(math.sin((tau - math.sqrt(2 * (GY - 16 - y0) / 1800)) * 7)) * math.exp(-(tau - 0.3) * 2.5) if tau > math.sqrt(2 * (GY - 16 - y0) / 1800) else yy
            cv.circle((min(max(xx, 40), 520), yy), 16, 4, "w", 230)
        else:
            cv.circle((bx, by), 16, 4, "w")
    # right
    sc_r = 150 * min(u, 6.3)
    tick_ground(cv, 580, 1040, sc_r)
    px = 1090 - 110 * max(0.0, u - 2.5)
    px = max(px, 930)
    cv.rect(px - 60, GY - 60, px + 60, GY, 4, "w", 200)
    done = u > 6.6
    shr = GY - 108 * SC2 - 72 * SC2
    if u < 6.4:
        Jr = walker(740, u, sc=SC2, f=1.4)
        for k in ("hL", "hR"):
            Jr[k] = (Jr["sh"][0] + 56, Jr["sh"][1] + 70)
        draw_fig(cv, Jr)
        bc = (Jr["sh"][0] + 78, Jr["sh"][1] + 60)
        cv.rect(bc[0] - 30, bc[1] - 28, bc[0] + 30, bc[1] + 28, 4, "g")
    else:
        b = smooth((u - 6.6) / 0.5)
        Jr = walker(740, 0, sc=SC2, f=0)
        Jr = stand(740, u, sc=SC2, hands=[(740 - 50, shr - 90 * b + 100 * (1 - b)), (740 + 50, shr - 90 * b + 100 * (1 - b))])
        draw_fig(cv, Jr)
        cv.rect(px - 30, GY - 90, px + 30, GY - 60, 4, "g")
        if u > 6.5:
            star(cv, (px, GY - 130), 14, u * 3)
    return dict(lc=f"IN THE AIR  {inair}", rc=f"DELIVERED  {1 if u > 6.5 else 0}")

def s03B_3(cv, u):
    # LEFT: drowned in noise.  RIGHT: calm inside a gold dome; the noise dies at the edge, one clear signal rises.
    words = ["LOL", "?!", "BUY NOW", "OMG", "WATCH", "NEWS", "!!!", "CLICK"]
    hy = GY - 300
    N = 16
    # left
    cx = 270
    for i in range(N):
        a = i * 2 * math.pi / N + 0.3
        R0, R1 = 300, 95
        pts = []
        for k in range(15):
            f = k / 14
            r = R0 + (R1 - R0) * f
            off = 16 * math.sin(u * 6 + i + k * 1.7) * (1 - f * 0.3)
            pts.append((cx + (r) * math.cos(a) - off * math.sin(a), hy + r * math.sin(a) * 0.9 + off * math.cos(a)))
        pts = [(min(max(x, 30), 530), y) for x, y in pts]
        cv.line(pts, 3, "d", 190)
    for i, w_ in enumerate(words):
        a = (u * 0.35 + i / len(words)) % 1
        ang = i * 0.8 + 0.5
        r = 280 - 190 * a
        cv.texts.append((w_, min(max(cx + r * math.cos(ang), 60), 480), hy + r * math.sin(ang) * 0.9, 26, DIM, 1 - 0.3 * a, 1))
    shy = GY - 108 * SC2 - 72 * SC2
    shake = 3 * math.sin(u * 40)
    Jl = stand(cx + shake, u, sc=SC2, hands=[(cx - 30 + shake, shy - 90), (cx + 38 + shake, shy - 90)], lean=-6, sag=6)
    draw_fig(cv, Jl, eyes="x")
    # right
    cx2 = 810
    pts = [(cx2 + 235 * math.cos(math.pi + i * math.pi / 40), hy + 150 + 235 * math.sin(math.pi + i * math.pi / 40)) for i in range(41)]
    cv.line(pts, 4, "g", 160)
    for i in range(N):
        a = i * 2 * math.pi / N + 0.3
        pts = []
        for k in range(8):
            f = k / 7
            r = 270 - 35 * f
            off = 16 * math.sin(u * 6 + i + k * 1.7) * (1 - f)
            pts.append((cx2 + r * math.cos(a) - off * math.sin(a), hy + 150 + r * math.sin(a) * 0.9 + off * math.cos(a)))
        pts = [(min(max(x, 575), 1050), y) for x, y in pts]
        if math.sin(a) < 0.35:
            cv.line(pts, 3, "d", 120)
    Jr = stand(cx2, u, sc=SC2)
    draw_fig(cv, Jr, eyes="dot")
    top = (Jr["head"][0], Jr["head"][1] - 34)
    sig = smooth((u - 1.0) / 1.5)
    sy = 700
    cv.line([top, (top[0], top[1] + (sy + 60 - top[1]) * sig)], 4, "g", 255)
    if sig > 0.99:
        star(cv, (cx2, sy), 26 + 4 * math.sin(u * 3), u * 1.2)
        star(cv, (cx2, sy), 18, -u * 1.2)
    noise = int(100 - 3 * min(u, 8)) if False else min(99, 40 + int(u * 8))
    return dict(lc=f"NOISE  {noise}%", rc=f"SIGNAL  {int(100 * sig)}%")

SCENES.update({("03B", 0): s03B_1, ("03B", 1): s03B_2, ("03B", 2): s03B_3})

# ---- old (thin line art, navy) look, kept for --style old
def draw_fig_old(cv, J, layer="w", val=255, face=1, headr=25, eyes="dot", hscale=1.0):
    for a, b in (("hip", "sh"), ("hip", "kL"), ("kL", "fL"), ("hip", "kR"), ("kR", "fR"),
                 ("sh", "eL"), ("eL", "hL"), ("sh", "eR"), ("eR", "hR")):
        cv.line([J[a], J[b]], 5, layer, val)
    hx, hy = J["head"]
    dx, dy = J["sh"][0] - hx, J["sh"][1] - hy
    n = math.hypot(dx, dy) or 1
    cv.line([(hx + dx / n * headr, hy + dy / n * headr), J["sh"]], 5, layer, val)
    cv.circle((hx, hy), headr, 5, layer, val)
    if eyes == "x":
        ex, ey = hx + face * 9, hy - 3
        cv.line([(ex - 4, ey - 4), (ex + 4, ey + 4)], 3, layer, val)
        cv.line([(ex - 4, ey + 4), (ex + 4, ey - 4)], 3, layer, val)
    else:
        cv.circle((hx + face * 9, hy - 3), 2.6, layer=layer, val=val, fill=True)

def make_bg_old():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xd, yd = xx / S, yy / S
    t = yd / DH
    top, bot = np.array((14, 22, 40), np.float32), np.array((6, 9, 18), np.float32)
    bg = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]
    vr = np.sqrt(((xd - 540) / 540) ** 2 + ((yd - 900) / 1000) ** 2)
    return bg * np.clip(1.05 - 0.45 * vr ** 2, 0.35, 1.0)[..., None]

def compose_old(cv, fade):
    arr = BG.copy()
    m = {k: np.asarray(v.resize((W, H), Image.BOX), np.float32) / 255 * fade for k, v in cv.L.items()}
    gl_w = np.asarray(cv.L["w"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(7 * S)), np.float32) / 255 * fade
    gl_g = np.asarray(cv.L["g"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(9 * S)), np.float32) / 255 * fade
    arr += gl_w[..., None] * np.array(WHITE, np.float32) * 0.28
    arr += gl_g[..., None] * np.array(GOLD, np.float32) * 0.55 * GLOWK
    arr = arr * (1 - m["w"][..., None] * 0.9) + m["w"][..., None] * np.array(WHITE, np.float32)
    arr = arr * (1 - m["d"][..., None] * 0.9) + m["d"][..., None] * np.array(DIM, np.float32)
    arr = arr * (1 - m["g"][..., None] * 0.95) + m["g"][..., None] * np.array(GOLD, np.float32)
    img = zoom_img(Image.fromarray(np.uint8(np.clip(arr, 0, 255))), ZOOM)
    d = ImageDraw.Draw(img)
    for txt, x, y, size, col, alpha, spacing in cv.texts:
        a = alpha * fade
        if a < 0.02:
            continue
        b = BG[min(H - 1, int(y * S)), min(W - 1, int(x * S))]
        c = tuple(int(b[k] + (col[k] - b[k]) * a) for k in range(3))
        while size > 20 and sum(F(size).getlength(ch) for ch in txt) + spacing * S * len(txt) > 960 * S:
            size -= 2
        spaced(d, txt, x, y, F(size), c, spacing)
    return img


# ------------------------------------------------------------------ frame composition
GY0 = GYS.get(VID["id"][:3], 1250)
LAMPS = [(135, 520), (540, 470), (945, 520)]

def make_bg():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xd, yd = xx / S, yy / S
    wall = np.array((19, 19, 21), np.float32) * (1 - yd[..., None] / DH * 0.5)
    fl = np.clip((yd - GY0) / (DH - GY0), 0, 1)
    floor = (np.array((27, 27, 29), np.float32) * (1 - fl[..., None]) + np.array((7, 7, 8), np.float32) * fl[..., None])
    isfloor = (yd >= GY0)[..., None]
    bg = np.where(isfloor, floor, wall)
    for lx, ly in LAMPS:                                   # pendant lamps: bulb glow + a pool of light on the floor
        d2 = (xd - lx) ** 2 + (yd - ly) ** 2
        bg = bg + np.exp(-d2 / (2 * 105 ** 2))[..., None] * np.array((255, 238, 205), np.float32) * 0.30
        pool = np.exp(-(((xd - lx) / 260) ** 2 + ((yd - GY0 - 20) / 50) ** 2) / 2)
        bg = bg + (pool * (yd >= GY0))[..., None] * np.array((255, 240, 215), np.float32) * 0.10
    img = Image.fromarray(np.uint8(np.clip(bg, 0, 255)))
    d = ImageDraw.Draw(img)
    for lx, ly in LAMPS:
        d.line([(lx * S, 300 * S), (lx * S, ly * S)], fill=(62, 62, 64), width=max(1, int(2 * S)))
        r = 9 * S
        d.ellipse([lx * S - r, ly * S - r, lx * S + r, ly * S + r], fill=(255, 246, 225))
    bg = np.asarray(img, np.float32)
    vr = np.sqrt(((xd - 540) / 560) ** 2 + ((yd - 900) / 1100) ** 2)
    return bg * np.clip(1.08 - 0.5 * vr ** 2, 0.3, 1.0)[..., None]

BG = make_bg()

def spaced(d, txt, cx, cy, font, fill, spacing):
    widths = [font.getlength(ch) for ch in txt]
    total = sum(widths) + spacing * S * (len(txt) - 1)
    x = cx * S - total / 2
    for ch, w in zip(txt, widths):
        d.text((x, cy * S), ch, font=font, fill=fill, anchor="lm")
        x += w + spacing * S

GYP = int(round(GY0 * S))
_RF = None
def reflect(mask):
    global _RF
    if _RF is None:
        n = min(H - GYP, GYP)
        i = np.arange(n, dtype=np.float32)
        _RF = (n, (0.36 * np.exp(-i / (105 * S)))[:, None])
    n, f = _RF
    out = np.zeros_like(mask)
    out[GYP:GYP + n] = mask[GYP - n:GYP][::-1] * f
    return out

def compose(cv, fade):
    arr = BG.copy()
    m = {k: np.asarray(v.resize((W, H), Image.BOX), np.float32) / 255 * fade for k, v in cv.L.items()}
    for k in ("w", "b", "d", "g", "p", "r"):
        m[k] = np.clip(m[k] + reflect(m[k]), 0, 1)
    gl_w = np.asarray(cv.L["w"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(9 * S)), np.float32) / 255 * fade
    gl_g = np.asarray(cv.L["g"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(9 * S)), np.float32) / 255 * fade
    arr += gl_w[..., None] * np.array(WHITE, np.float32) * 0.10
    arr += gl_g[..., None] * np.array(GOLD, np.float32) * 0.45 * GLOWK
    for k, col in (("p", PROPC), ("b", BACKC), ("w", WHITE), ("d", DIM), ("g", GOLD), ("r", REDC), ("k", DARKC)):
        a_ = m[k][..., None] * (0.95 if k != "k" else 1.0)
        arr = arr * (1 - a_) + a_ * np.array(col, np.float32)
    img = zoom_img(Image.fromarray(np.uint8(np.clip(arr, 0, 255))), ZOOM)
    d = ImageDraw.Draw(img)
    for txt, x, y, size, col, alpha, spacing in cv.texts:
        a = alpha * fade
        if a < 0.02:
            continue
        b = BG[min(H - 1, int(y * S)), min(W - 1, int(x * S))]
        c = tuple(int(b[k] + (col[k] - b[k]) * a) for k in range(3))
        while size > 20 and sum(F(size).getlength(ch) for ch in txt) + spacing * S * len(txt) > 960 * S:
            size -= 2
        spaced(d, txt, x, y, F(size), c, spacing)
    return img

def brand(cv, alpha):
    pass   # no footer / brand text on any video

# ---- retention helpers: slow push-in zoom, rising gold light, hook / round chips, wipe, pop-in text
ZOOM, GLOWK = 1.0, 1.0

def zoom_img(img, z):
    if z <= 1.002:
        return img
    fx, fy = W / 2, H * 0.62
    cw, ch = W / z, H / z
    left, top = fx * (1 - 1 / z), fy * (1 - 1 / z)
    return img.resize((W, H), Image.BICUBIC, box=(left, top, left + cw, top + ch))

def pop(g):
    """ease-out with a little overshoot, 0..1"""
    g = min(max(g, 0.0), 1.0)
    return 0.86 + 0.14 * smooth(g) + 0.07 * math.sin(math.pi * g)

def wipe(cv, u):
    """gold sweep that bridges one story into the next"""
    a = (u - (STORY_T - 0.5)) / 0.5
    if a <= 0 or a >= 1:
        return
    x = DW * (-0.05 + 1.1 * smooth(a))
    cv.line([(x, 360), (x, 1700)], 8, "g", 255)
    for k in range(1, 6):
        cv.line([(x - 22 * k, 360 + 30 * k), (x - 22 * k, 1700 - 30 * k)], 4, "g", 255 - 48 * k)

def progress_dots(cv, si):
    for i in range(3):
        cv.circle((540 + (i - 1) * 34, 78), 7, 3, "g" if i == si else "d", 255 if i == si else 160, fill=(i <= si))

def story_frame(si, u):
    st = VID["stories"][si]
    cv = Cv()
    global GY
    GY = GYS.get(VID["id"][:3], 1250)
    if (VID["id"][:3], si) not in NOGROUND:
        ground(cv)
    info = SCENES[(VID["id"][:3], si)](cv, u)
    global ZOOM, GLOWK
    ZOOM = 1.0 + 0.06 * (u / STORY_T)               # slow push-in so no segment ever sits still
    GLOWK = 1.0 + 0.9 * smooth(u / STORY_T)           # the winner's gold light keeps rising
    fade = smooth(u / 0.5) * smooth((STORY_T - u) / 0.4)
    gold = smooth((u - 7.9) / 0.5)          # punchline moment
    lab = lambda txt, x, g: cv.text(txt.upper(), x, 140, 40, tuple(int(a + (b - a) * g) for a, b in zip(WHITE, GOLD)), 1, 4)
    lab(st["left"], LX, 0.0)
    lab(st["right"], RX, gold)
    cv.text(info["lc"], LX, 205, 30, DIM, 1, 3)
    cv.text(info["rc"], RX, 205, 30, tuple(int(a + (b - a) * gold) for a, b in zip(DIM, GOLD)), 1, 3)
    cv.text(st["punchline"], 540, PUNCH_Y.get(VID["id"][:3], 1560), int(58 * pop((u - 7.9) / 0.6)), GOLD, gold, 5)
    # hook (video start) / round chip (re-hook at the start of stories 2 and 3)
    if si == 0 and u < 3.0:
        hk = VID.get("hook", "WHO WINS?")
        cv.text(hk, 540, 330, int(54 * pop(u / 0.6)), WHITE, smooth(u / 0.35) * (1 - smooth((u - 2.4) / 0.5)), 4)
    elif si > 0 and u < 1.6:
        chip = "ROUND 2" if si == 1 else "FINAL ROUND"
        cv.text(chip, 540, 330, int(54 * pop(u / 0.5)), GOLD, smooth(u / 0.25) * (1 - smooth((u - 1.1) / 0.5)), 6)
    progress_dots(cv, si)
    wipe(cv, u) if si < 2 else None
    brand(cv, 1)
    return compose(cv, fade)

def close_frame(u):
    cv = Cv()
    global ZOOM, GLOWK
    ZOOM, GLOWK = 1.0 + 0.04 * (u / CLOSE_T), 1.0
    fade = smooth(u / 0.8)
    lines = [s.strip() for s in VID["closing"].replace(". ", ".|").split("|")]
    y0 = 900 - 60 * (len(lines) - 1)
    la = (1 - smooth((u - 3.2) / 0.6)) if VID.get("loop") else 1.0
    for i, ln in enumerate(lines):
        cv.text(ln.upper(), 540, y0 + i * 120, 64, GOLD, la, 4)
    uy = y0 + len(lines) * 120 - 20
    if VID.get("loop"):
        global GY
        GY = GYS.get(VID["id"][:3], 1250)
        m = smooth((u - 3.4) / 0.8)
        yl = uy + (GY - uy) * m
        cv.line([(480 + (40 - 480) * m, yl), (600 + (1040 - 600) * m, yl)], 3, "g", 200)
        if u > 4.0:                                            # the pit from round 3 is where the loop starts again
            a = smooth((u - 4.0) / 0.4)
            cv.line([(170, GY), (176, GY + 300)], 3, "d", 170 * a)
            cv.line([(370, GY), (364, GY + 300)], 3, "d", 170 * a)
            draw_fig(cv, sit(270, GY + 300, u, sc=0.8, slump=0.9), val=255 * a)
        if u > 4.3:
            f = smooth((u - 4.3) / 0.6)
            sy = 320 + (GY + 236 - 320) * f
            cv.circle((270, sy), 10, 4, "g", 255, fill=True)
            for k in range(3):
                cv.line([(270, sy - 26 - 18 * k), (270, sy - 40 - 18 * k)], 3, "g", 160 * (1 - f))
        cv.text("DAY 1.", 540, 900, 84, GOLD, smooth((u - 4.6) / 0.3), 6)
    else:
        cv.line([(480, uy), (600, uy)], 3, "g", 200)
    brand(cv, 1)
    return compose(cv, fade)


# ------------------------------------------------------------------ the stories of 04A
NOGROUND |= {("04A", 2)}

def tower(cv, x0, by, layer="w"):
    cv.line([(x0, GY), (x0, by)], 5, layer, 220)
    cv.line([(x0 - 6, by), (x0 + 230, by)], 7, layer)
    for k in range(5):
        cv.line([(x0 - 12, GY - 70 - k * 80), (x0, GY - 70 - k * 80 + 0)], 3, layer, 150)
    # pool
    px = x0 + 262
    cv.line([(px, GY - 70), (px, GY), (px + 170, GY), (px + 170, GY - 70)], 4, "d", 200)
    cv.line([(px + 6 + 158 * i / 16, GY - 52 + 4 * math.sin(i * 1.6)) for i in range(17)], 3, "w", 150)

def splash(cv, c, age, layer="w"):
    if age < 0 or age > 0.9:
        return
    a = 1 - age / 0.9
    for k in range(3):
        r = 20 + 90 * age + 26 * k
        ell(cv, (c[0], c[1] + 6), r, r * 0.22, 3, layer, 230 * a)
    for i in range(7):
        ang = -math.pi * (0.15 + 0.7 * i / 6)
        d = 100 * age
        cv.circle((c[0] + d * math.cos(ang), c[1] - 160 * age * math.sin(-ang) + 260 * age * age), 4, 3, layer, 255 * a, fill=True)

def page(cv, c, ang, val=200):
    pts = []
    for dx, dy in ((-12, -16), (12, -16), (12, 16), (-12, 16), (-12, -16)):
        pts.append((c[0] + dx * math.cos(ang) - dy * math.sin(ang), c[1] + dx * math.sin(ang) + dy * math.cos(ang)))
    cv.line(pts, 3, "d", val)

def s04A_1(cv, u):
    # LEFT: stands on the high board "until ready", pages of the calendar blow away.  RIGHT: shaking, jumps anyway, again and again.
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    by = GY - 440
    x0l, x0r = 70, 610
    tower(cv, x0l, by)
    tower(cv, x0r, by, "g")
    xe = x0l + 200
    tre = 5 * math.sin(u * 45)
    Jl = shifted(stand(xe + tre * 0.3, u, sc=SC2, hands=[(xe - 10, GY - 300 + 20), (xe + 28, GY - 296 + 24)], lean=6, sag=10 + 4 * abs(math.sin(u * 20))), 0, -(GY - by))
    draw_fig(cv, Jl)
    for i in range(3):                                         # cobweb in the corner grows over the days
        a = smooth((u - 3.0) / 3.0)
        cv.line([(x0l, by + 20 * (i + 1)), (x0l + 26 * (i + 1), by)], 2, "d", 150 * a)
    for k in range(16):
        t0 = 0.5 + 0.5 * k
        age = u - t0
        if 0 < age < 2.2:
            f = age / 2.2
            page(cv, (560 - 560 * f, 760 + (k * 83) % 420 + 30 * math.sin(age * 4 + k)), age * 4 + k, 200 * (1 - f * .4))
    # right
    per = 2.7
    kk = int(max(0, u - 0.3) // per)
    cyc = ((u - 0.3) % per) if u > 0.3 else 0.0
    xe2 = x0r + 200
    xw = x0r + 262 + 85
    if u > 0.3:
        fade_in = smooth(cyc / 0.35)
        if cyc < 1.2:
            trem = max(0.0, 6 - 1.4 * kk) * math.sin(u * 50)
            crouch = 14 * smooth((cyc - 0.5) / 0.4) * (1 - smooth((cyc - 1.0) / 0.2))
            J = shifted(stand(xe2 + trem * 0.3, u, sc=SC2, hands=[(xe2 - 10, GY - 300 + 20), (xe2 + 28, GY - 296 + 24)], lean=6, sag=10 + crouch), 0, -(GY - by))
            draw_fig(cv, J, val=255 * fade_in)
        elif cyc < 1.95:
            f = (cyc - 1.2) / 0.75
            x = xe2 + (xw - xe2) * f
            y = by + (GY - 58 - by) * f * f - 190 * math.sin(math.pi * f) * (1 - f * 0.5)
            J = tumble(jump_pose(x, y, SC2), math.pi * 0.95 * smooth(f), 0)
            draw_fig(cv, J)
        splash(cv, (xw, GY - 54), cyc - 1.95, "g")
    return dict(lc=f"DAY  {day}", rc=f"JUMPS  {kk + (1 if u > 0.3 and cyc > 1.2 else 0)}")

def s04A_2(cv, u):
    # a dark tunnel. LEFT: walks up, shakes, runs away.  RIGHT: shaking too, but walks all the way through to the light.
    def tunnel(x0, layer="w"):
        cv.line([(x0, GY), (x0, GY - 300), (x0 + 130, GY - 300), (x0 + 130, GY)], 4, "d", 220)
        pts = [(x0 + 25 + 80 * i / 14, GY - 150 - 90 * math.sin(math.pi * i / 14)) for i in range(15)]
        cv.line([(x0 + 25, GY)] + pts + [(x0 + 105, GY)], 4, layer)
        for i in range(8):
            cv.line([(x0 + 28 + i * 10, GY - 6), (x0 + 36 + i * 10, GY - 150 - 60 * math.sin(math.pi * i / 8))], 2, "d", 90)
    tunnel(400)
    blink = 1 - bump(u % 3.0, 2.8, 2.85, 2.9, 2.95)
    for ex in (452, 478):
        cv.circle((ex, GY - 130), 7, 3, "w", 255 * blink, fill=True)
    if u < 2.6:
        x = 40 + (330 - 40) * smooth((u - 0.4) / 2.2) if u > 0.4 else 40
        draw_fig(cv, walker(x, u, sc=SC2, f=1.3 * (0.4 + 0.6 * (1 - smooth((u - 2.0) / 0.6)))))
    elif u < 4.0:
        sh = 4 * math.sin(u * 45)
        shy = GY - 108 * SC2 - 72 * SC2
        draw_fig(cv, stand(330 + sh, u, sc=SC2, hands=[(330 + sh - 40, shy + 40), (330 + sh + 40, shy + 40)], lean=-10, sag=8))
    elif u < 5.4:
        x = 330 - 240 * smooth((u - 4.0) / 1.3)
        draw_fig(cv, walker(x, u, sc=SC2, f=3.0), face=-1)
    else:
        w = smooth((u - 5.4) / 0.6)
        draw_fig(cv, blend(walker(90, u, sc=SC2, f=0.0), sit(90, GY, u, sc=SC2, slump=1.0), w), face=-1)
    # right
    tunnel(760, "g")
    for r in range(5):                                         # the light waiting on the far side
        cv.line([(895, GY - 150 + (r - 2) * 36), (990 + 30 * r % 40, GY - 150 + (r - 2) * 60)], 3, "g", 120)
    x = 580 + (950 - 580) * smooth((u - 0.4) / 6.0) if u > 0.4 else 580
    inside = 770 < x < 880
    shy = GY - 108 * SC2 - 72 * SC2
    if u < 6.6:
        J = walker(x + 3 * math.sin(u * 40) * (1 - smooth((u - 1.0) / 1.5)), u, sc=SC2, f=1.1)
    else:
        b = smooth((u - 6.6) / 0.5)
        J = stand(x, u, sc=SC2, hands=[(x - 50 - 8 * b, shy + 100 - 190 * b), (x + 50 + 8 * b, shy + 100 - 190 * b)])
    draw_fig(cv, J, val=90 if inside else 255)
    n = int(max(0, x - 760) / 8)
    return dict(lc="STEPS IN  0", rc=f"STEPS IN  {max(0, min(n, 28))}")

def s04A_3(cv, u):
    # LEFT: "what if it fails?" and the ground gives way.  RIGHT: "what if it works?" and stairs rise under every step.
    hw = 18 + 100 * smooth((u - 0.5) / 6.5)
    cv.line([(40, GY), (270 - hw, GY)], 3, "d", 120)
    cv.line([(270 + hw, GY), (520, GY)], 3, "d", 120)
    cv.line([(270 - hw, GY), (270 - hw + 6, GY + 380)], 3, "d", 150)
    cv.line([(270 + hw, GY), (270 + hw - 6, GY + 380)], 3, "d", 150)
    dy = 300 * smooth((u - 0.8) / 6.5)
    shy = GY - 108 * SC2 - 72 * SC2
    fl = 14 * math.sin(u * 7)
    Jl = shifted(stand(270, u, sc=SC2, hands=[(270 - 46, shy - 40 - fl), (270 + 50, shy - 40 + fl)], lean=-4, sag=0), 0, dy)
    draw_fig(cv, Jl)
    hy = Jl["head"][1] - 150
    bubble(cv, 270, max(hy, 560), 330, 74, 1.0, "w")
    cv.texts.append(("WHAT IF IT FAILS?", 270, max(hy, 560) - 2, 24, WHITE, 1.0, 1))
    for i in range(6):                                         # crumbs falling into the hole
        a = (u * 0.9 + i / 6) % 1
        cv.circle((270 + (i - 2.5) * hw * .35, GY + 20 + 300 * a), 4, 3, "d", 200 * (1 - a), fill=True)
    # right: stairs
    n = 10
    for i in range(n):
        t0 = 0.5 + 0.6 * i
        a = smooth((u - t0) / 0.35)
        if a <= 0:
            continue
        x = 690 + 32 * i
        h = 30 * (i + 1)
        cv.rect(x, GY - h * a, x + 32, GY, 4, "g", 255)
    p = min(float(n - 1), max(0.0, (u - 0.9) / 0.62))
    ip, fr = int(p), p - int(p)
    hg = 30 * (1 + ip + smooth(fr * 1.4))
    xf = 680 + 32 * p
    if u < 6.8:
        Jr = walker(xf, u, sc=SC2, f=1.5, y=GY - hg)
    else:
        b = smooth((u - 6.8) / 0.5)
        Jr = shifted(stand(xf, u, sc=SC2, hands=[(xf - 50, shy + 100 - 190 * b), (xf + 50, shy + 100 - 190 * b)]), 0, -hg)
    draw_fig(cv, Jr)
    if u > 6.4:
        top = (690 + 32 * (n - 1) + 16, GY - 30 * n)
        a = smooth((u - 6.4) / 0.4)
        cv.line([(top[0] + 14, top[1]), (top[0] + 14, top[1] - 90 * a)], 4, "g")
        cv.line([(top[0] + 14, top[1] - 90 * a), (top[0] + 64, top[1] - 74 * a), (top[0] + 14, top[1] - 56 * a)], 4, "g")
    by2 = max(Jr["head"][1] - 150, 560)
    bubble(cv, 820, by2, 330, 74, 1.0, "g")
    cv.texts.append(("WHAT IF IT WORKS?", 820, by2 - 2, 24, GOLD, 1.0, 1))
    return dict(lc=f"DEPTH  {int(dy / 10)} M", rc=f"HEIGHT  {int(hg / 3)} M")

SCENES.update({("04A", 0): s04A_1, ("04A", 1): s04A_2, ("04A", 2): s04A_3})


# ------------------------------------------------------------------ the stories of 04B
NOGROUND |= {("04B", 1), ("04B", 2)}

def arms_out(J, tx, ty, sc=SC2):
    """arms spread wide for balance"""
    for side, sgn in (("L", -1), ("R", 1)):
        e, h = ik(J["sh"], (J["sh"][0] + sgn * tx, J["sh"][1] + ty * sgn), ARM * sc, ARM * sc, (0, 1))
        J["e" + side], J["h" + side] = e, h
    return J

def s04B_1(cv, u):
    # a gap. LEFT: designs a perfect bridge in his head, forever.  RIGHT: lays one plank and crosses, wobbling.
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    for x0, x1 in ((40, 250), (440, 520), (580, 780), (950, 1040)):
        cv.line([(x0, GY), (x1, GY)], 3, "d", 150)
    for x in (250, 440, 780, 950):
        cv.line([(x, GY), (x, GY + 230)], 3, "d", 110)
    shy = GY - 108 * SC2 - 72 * SC2
    # left thinker
    Jl = stand(190, u, sc=SC2, hands=[(190 - 20, shy + 40), (190 + 24, shy - 30)], lean=6)
    draw_fig(cv, Jl)
    bx, by = 290, 760
    bubble(cv, bx, by, 430, 230, 1.0, "w")
    cyc = (u * 0.33) % 1
    pen = smooth(cyc / 0.8)
    erase = 1 - smooth((cyc - 0.88) / 0.1)
    cab = lambda x: by - 40 + ((x - 290) / 170) ** 2 * 110
    allsegs = [((120, by + 70), (460, by + 70))]
    xs = [120 + 340 * i / 14 for i in range(15)]
    allsegs += [((x0, cab(x0)), (x1, cab(x1))) for x0, x1 in zip(xs[:-1], xs[1:])]
    allsegs += [((x, by + 70), (x, cab(x))) for x in (168, 216, 264, 312, 360, 408)]
    total = len(allsegs)
    for i, (a, b) in enumerate(allsegs):
        f = min(1.0, max(0.0, pen * total - i))
        if f > 0:
            cv.line([a, (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)], 3, "d", 230 * erase)
    plans = int(u / 3.0) + 1
    cv.texts.append(("PLAN " + str(plans), bx, by - 92, 22, DIM, 1.0, 3))
    # right: plank + crossing
    ext = smooth((u - 0.8) / 1.0)
    cv.line([(770, GY - 6), (770 + 190 * ext, GY - 6)], 9, "g")
    t = u - 2.2
    if t < 0:
        J = stand(700, u, sc=SC2, hands=[(700 + 60, shy + 40 + 20 * math.sin(u * 3)), (700 - 20, shy + 90)], lean=8)
        draw_fig(cv, J)
    elif t < 4.6:
        x = 700 + 240 * smooth(t / 4.6)
        J = walker(x, u, sc=SC2, f=1.2)
        wob = 0.07 * math.sin(u * 4.5)
        J = arms_out(J, 118, 24 * math.sin(u * 4.5))
        J = tumble(J, wob, 0)
        draw_fig(cv, J)
    else:
        b = smooth((t - 4.6) / 0.5)
        J = stand(940, u, sc=SC2, hands=[(940 - 50, shy + 100 - 190 * b), (940 + 50, shy + 100 - 190 * b)])
        draw_fig(cv, J)
    steps = int(max(0.0, min(t, 4.6)) * 2.4)
    return dict(lc=f"PLANS  {plans}", rc=f"STEPS  {steps}")

def s04B_2(cv, u):
    # LEFT: hides in a box, nobody sees him.  RIGHT: on stage with shaking knees, the crowd claps.
    pls = 0
    # audience silhouettes (below the ground line), both columns
    for col, x0 in ((0, 60), (1, 600)):
        for i in range(8):
            x = x0 + 60 * i
            cv.circle((x, GY + 60 + 6 * (i % 2)), 19, 3, "d", 170)
            cv.line([(x - 26, GY + 128), (x - 22, GY + 92), (x + 22, GY + 92), (x + 26, GY + 128)], 3, "d", 120)
            if col == 1:
                a = smooth((u - 2.0 - 0.18 * i) / 0.4)
                osc = 8 * math.sin(u * 9 + i)
                cv.line([(x - 22, GY + 94), (x - 34, GY + 40 + osc)], 3, "w", 230 * a)
                cv.line([(x + 22, GY + 94), (x + 34, GY + 40 - osc)], 3, "w", 230 * a)
    # left: cardboard box
    bw, bh = 230, 200
    shake = 3 * math.sin(u * 17)
    cv.rect(150 + shake, GY - bh, 150 + bw + shake, GY, 4)
    cv.line([(150 + shake, GY - bh), (120 + shake, GY - bh - 44)], 4, "w", 200)
    cv.line([(150 + bw + shake, GY - bh), (180 + bw + shake, GY - bh - 44 + 14 * math.sin(u * 3))], 4, "w", 200)
    peek = smooth(1 - abs(math.sin(u * 0.9)))
    hx, hy = 265 + shake, GY - bh - 18 + 26 * (1 - peek)
    cv.circle((hx, hy), 25, 5)
    cv.circle((hx + 9, hy - 3), 2.8, 3, "w", 255, fill=True)
    cv.texts.append(("...", 265, GY - 100, 36, DIM, 0.7, 6))
    # right: stage, spotlight, speaker
    cv.rect(600, GY - 56, 1040, GY, 4, "g", 220)
    cv.line([(820, 600), (690, GY - 56)], 3, "g", 90)
    cv.line([(820, 600), (950, GY - 56)], 3, "g", 90)
    circ = smooth((u - 0.5) / 7.0)
    trem = 9 * (1 - circ) * math.sin(u * 38)
    shy = GY - 56 - 108 * SC2 - 72 * SC2
    sag = 10 * (1 - circ) * abs(math.sin(u * 19))
    J = stand(820, u, sc=SC2, hands=[(820 - 60, shy + 80), (820 + 80, shy + 40 + 20 * math.sin(u * 5))], sag=sag)
    J = shifted(J, 0, -56)
    for k in ("kL", "kR"):
        J[k] = (J[k][0] + trem * 0.5, J[k][1])
    draw_fig(cv, J)
    cv.line([(900, GY - 56), (900, GY - 56 - 220)], 4, "g")
    cv.circle((900, GY - 56 - 232), 12, 4, "g")
    for k in range(3):                                         # voice waves
        a = (u * 1.3 + k / 3) % 1
        ell(cv, (J["head"][0] + 30, J["head"][1] + 8), 20 + 70 * a, 14 + 50 * a, 3, "g", 200 * (1 - a) * smooth((u - 0.8) / 0.4), rot=0)
    claps = int(max(0.0, u - 2.0) * 9) if u > 2.0 else 0
    return dict(lc="SEEN  0", rc=f"CLAPS  {claps}")

def rot_pts(pts, c, ang):
    ca, sa = math.cos(ang), math.sin(ang)
    return [(c[0] + (x - c[0]) * ca - (y - c[1]) * sa, c[1] + (x - c[0]) * sa + (y - c[1]) * ca) for x, y in pts]

def ship(cv, x, wy, ang, layer, sail=1.0, u=0.0, figure=True):
    c = (x, wy)
    hull = [(x - 115, wy - 78), (x + 115, wy - 78), (x + 82, wy), (x - 82, wy), (x - 115, wy - 78)]
    cv.line(rot_pts(hull, c, ang), 5, layer)
    cv.line(rot_pts([(x + 6, wy - 78), (x + 6, wy - 340)], c, ang), 5, layer)
    bulge = 28 * sail
    sailp = [(x + 14, wy - 330), (x + 14 + bulge * 2, wy - 220), (x + 14 + bulge, wy - 130), (x + 14, wy - 112)]
    cv.line(rot_pts(sailp + [sailp[0]], c, ang), 4, layer, 230 if sail > 0.2 else 140)
    cv.line(rot_pts([(x - 10, wy - 112), (x + 120, wy - 112)], c, ang), 3, layer, 200)
    if figure:
        J = stand(x - 55, u, sc=0.9, hands=[(x - 28, wy - 78 - 120), (x - 28, wy - 78 - 118)], lean=4)
        J = shifted(J, 0, wy - 78 - GY)
        J = {k: rot_pts([p], c, ang)[0] for k, p in J.items()}
        return J
    return None

def waves(cv, x0, x1, wy, amp, t, speed, layer="w", val=200):
    pts = [(x, wy + amp * math.sin((x - speed * t) * 0.03) + amp * 0.4 * math.sin((x - speed * 1.6 * t) * 0.07 + 1)) for x in range(x0, x1 + 1, 10)]
    cv.line(pts, 4, layer, val)

def s04B_3(cv, u):
    # LEFT: ship tied up in the harbour for years.  RIGHT: ship out at sea in the swell, reaches the light.
    wy = GY - 6
    day = min(28, 1 + int(max(0, u - 0.4) / 0.26))
    waves(cv, 40, 520, wy, 3, u, 30, "d", 200)
    # pier + rope
    cv.line([(60, wy), (60, wy - 120)], 6)
    cv.line([(40, wy - 120), (90, wy - 120)], 5)
    cv.line([(60, wy - 108), (190, wy - 70)], 3, "w", 200)
    Jl = ship(cv, 330, wy, 0.012 * math.sin(u * 1.2), "w", sail=0.0 if u > 0.5 else 0.5, u=u)
    if Jl:
        draw_fig(cv, sit(300, wy - 78, u, sc=0.9, slump=0.8))
    for i in range(10):                                        # rust and cobweb creep in
        a = smooth((u - 1.5 - 0.5 * i) / 0.6)
        cv.circle((250 + (i * 37) % 160, wy - 30 - (i * 13) % 40), 4, 3, "d", 230 * a, fill=True)
    web = smooth((u - 3.0) / 3.0)
    for k in range(4):
        cv.line([(336, wy - 340), (336 - 20 * (k + 1), wy - 340 + 40 * (k + 1) * 0.5)], 2, "d", 160 * web)
    # right: open sea
    swell = 16
    for k, (am, sp, v) in enumerate(((swell, 90, 230), (10, 60, 140))):
        waves(cv, 570, 1040, wy + 8 * k, am, u, sp, "g" if k == 0 else "d", v)
    pitch = 0.09 * math.sin(u * 1.7)
    wyr = wy + swell * 0.6 * math.sin(u * 1.7 + 0.5)
    Jr = ship(cv, 790 + 3 * math.sin(u), wyr, pitch, "g", sail=1.0 + 0.2 * math.sin(u * 2), u=u)
    if Jr:
        draw_fig(cv, Jr)
    for i in range(5):                                         # spray
        a = (u * 1.1 + i * .21) % 1
        cv.circle((880 + 20 * i - 80 * a, wyr - 10 - 70 * a), 4, 3, "g", 220 * (1 - a), fill=True)
    if u > 5.0:                                                # lighthouse + beam
        g = smooth((u - 5.0) / 1.0)
        lx = 1012
        cv.line([(lx - 18, wy), (lx - 10, wy - 190), (lx + 10, wy - 190), (lx + 18, wy)], 4, "g", 255 * g)
        cv.rect(lx - 14, wy - 226, lx + 14, wy - 190, 4, "g", 255 * g)
        for k in range(3):
            cv.line([(lx - 14, wy - 208), (lx - 220 - 30 * k, wy - 208 + (k - 1) * 70)], 3, "g", 110 * g * (1 - k * .2))
    miles = int(1000 * smooth(u / 8.0))
    return dict(lc=f"DAYS IN PORT  {day}", rc=f"MILES  {miles}")

SCENES.update({("04B", 0): s04B_1, ("04B", 1): s04B_2, ("04B", 2): s04B_3})


# ------------------------------------------------------------------ 04B: "SAME DAY 1" (one long race, three rounds, loops)
def kf(keys, u):
    for (t0, v0), (t1, v1) in zip(keys[:-1], keys[1:]):
        if u <= t1:
            return v0 + (v1 - v0) * (smooth((u - t0) / (t1 - t0)) if t1 > t0 else 1.0)
    return keys[-1][1]

def dust(cv, c, age):
    puff(cv, c, age)
    puff(cv, (c[0] + 60, c[1]), age - 0.12)

def s04Bn_1(cv, u):
    # WAITING (bench, "perfect day", cobwebs, bench breaks) vs PLANTING (seed -> tree -> a branch lifts him to the sky)
    day = int(kf([(0, 1), (3.0, 1), (3.5, 30), (4.8, 90), (6.4, 365), (10, 365)], u))
    tb = u - 8.2
    brk = smooth(tb / 0.25) if tb > 0 else 0.0
    if tb <= 0:
        cv.line([(150, GY - 80), (380, GY - 80)], 6)
        cv.line([(170, GY - 80), (170, GY)], 5)
        cv.line([(360, GY - 80), (360, GY)], 5)
        cv.line([(150, GY - 80), (150, GY - 200)], 5)
    else:
        cv.line([(150, GY - 24), (265, GY - 62), (380, GY - 22)], 6)
        cv.line([(170, GY - 8), (214, GY - 18)], 5)
        cv.line([(330, GY - 6), (372, GY - 16)], 5)
        cv.line([(150, GY - 8), (86, GY - 34)], 5)
    gy_seat = GY - 80 + 80 * brk
    Jl = sit(265, gy_seat, u, sc=SC2, slump=0.2 + 0.7 * smooth((u - 3.0) / 4.0), foot_tap=-4 * max(0, math.sin(u * 2.2)) * (1 - brk))
    draw_fig(cv, Jl, eyes="x" if tb > 0.4 else "dot")
    if u < 3.2:
        a = smooth(u / 0.4) * (1 - smooth((u - 2.8) / 0.4))
        bubble(cv, 270, 740, 330, 86, a, "w")
        cv.texts.append(("PERFECT DAY", 270, 738, 26, WHITE, a, 3))
    web = smooth((u - 3.4) / 2.5)
    for k in range(1, 5):
        cv.line([(150, GY - 200), (150 + 34 * k, GY - 200 + 30 * k)], 2, "d", 200 * web * (1 - brk))
        cv.line([(150 + 34 * k, GY - 200 + 30 * k), (150 + 34 * (k + 1), GY - 200 + 30 * (k + 1) - 20)], 2, "d", 160 * web * (1 - brk))
    if tb > 0:
        dust(cv, (265, GY), tb)
    for k in range(16):                                        # calendar pages flutter past
        t0 = 3.1 + 0.26 * k
        age = u - t0
        if 0 < age < 2.0:
            f = age / 2.0
            page(cv, (1060 - 1100 * f, 700 + (k * 97) % 440 + 26 * math.sin(age * 5 + k)), age * 5 + k, 210)
    # right: plant
    x = 830
    if u < 1.0:
        sx, sy = 826, GY - 150 + (GY - 14 - (GY - 150)) * smooth(u / 0.9)
        cv.circle((sx, sy), 7, 4, "g", 255, fill=True)
    if u > 0.9:
        cv.line([(x - 30 + 60 * i / 12, GY - 14 * math.sin(math.pi * i / 12) * smooth((u - 0.9) / 0.5)) for i in range(13)], 4, "g", 200)
    h = kf([(1.6, 0), (2.4, 10), (3.0, 30), (3.5, 60), (4.8, 200), (6.4, 420), (10, 420)], u)
    tree(cv, x, h)
    bp = smooth((u - 6.8) / 2.4)
    shy = GY - 108 * SC2 - 72 * SC2
    if u < 1.7:
        k = smooth(u / 0.5)
        Jr = stand(690, u, sc=SC2, hands=[(760, GY - 30), (780, GY - 14)], lean=40 * k, sag=26 * k)
    else:
        up = smooth((u - 7.8) / 0.8)
        Jr = shifted(stand(715, u, sc=SC2, hands=[(715 - 50, shy + 100 - 190 * up), (715 + 50, shy + 100 - 190 * up)]), 0, -330 * bp)
    draw_fig(cv, Jr)
    if bp > 0:
        tip = (720, GY - 330 * bp)
        cv.line([(x, GY - 250), (780, GY - 250 - 40 * bp), tip], 9, "g")
    return dict(lc=f"DAY  {day}", rc=f"DAY  {day}")

def s04Bn_2(cv, u):
    # COLLECTING (idea boxes pile into a storm, then rain down) vs FINISHING (one plank at a time, then he crosses)
    n = int(kf([(0, 3), (3.0, 3), (7.0, 12), (10, 12)], u))
    cv.line([(40, GY), (520, GY)], 3, "d", 150)
    for x0, x1 in ((580, 700), (900, 1040)):
        cv.line([(x0, GY), (x1, GY)], 3, "d", 150)
    for x in (700, 900):
        cv.line([(x, GY), (x, GY + 230)], 3, "d", 110)
    shy = GY - 108 * SC2 - 72 * SC2
    tc = 7.4
    hy = GY - 360
    boxes_pos = []
    for i in range(12):
        if i >= n and u < tc:
            continue
        a = u * (1.4 + 0.08 * i) + i * 2.4
        bx = 270 + (80 + 22 * (i % 5)) * math.cos(a)
        by = hy - 70 - 26 * (i % 4) + 40 * math.sin(a)
        if u >= tc and i > 0:
            a0 = tc * (1.4 + 0.08 * i) + i * 2.4
            x0 = 270 + (80 + 22 * (i % 5)) * math.cos(a0)
            y0 = hy - 70 - 26 * (i % 4) + 40 * math.sin(a0)
            tau = u - tc - 0.04 * i
            if tau < 0:
                bx, by = x0, y0
            else:
                rest = GY - 22 - (i % 3) * 38
                by = min(y0 + 1900 * tau * tau * 0.5, rest)
                bx = x0 + (i - 5.5) * 7 * smooth(tau / 0.5)
        elif u >= tc:
            bx, by = 270 + 40, hy + 330
        ang = a * 0.4 if u < tc else 0.15 * i
        pts = [(bx + dx * math.cos(ang) - dy * math.sin(ang), by + dx * math.sin(ang) + dy * math.cos(ang)) for dx, dy in ((-20, -20), (20, -20), (20, 20), (-20, 20), (-20, -20))]
        cv.line(pts, 4, "w", 235)
        cv.line([pts[0], pts[2]], 2, "d", 160)
    arm = 30 * math.sin(u * 5) if u < tc else 0
    Jl = stand(270, u, sc=SC2, hands=[(270 - 62, shy - 30 + arm), (270 + 66, shy - 30 - arm)] if u < tc else [(270 - 20, shy + 100), (270 + 38, shy + 60)], lean=-4, sag=0)
    draw_fig(cv, Jl)
    if u >= tc:
        cv.rect(Jl["hR"][0] - 4, Jl["hR"][1] - 36, Jl["hR"][0] + 36, Jl["hR"][1] + 4, 4, "w", 235)
        if u - tc < 0.8:
            burst(cv, (270, hy), u - tc, "w", 10, 30, 120)
    # right: planks
    planks = 6
    t_pl = [0.9 + 0.95 * i for i in range(planks)]
    for i, t0 in enumerate(t_pl):
        px = 700 + 33 * i + 17
        if u > t0 + 0.4:
            cv.rect(px - 16, GY - 12, px + 16, GY + 4, 3, "g")
        elif u > t0:
            f = (u - t0) / 0.4
            cv.rect(px - 16, GY - 12 - 80 * (1 - f), px + 16, GY + 4 - 80 * (1 - f), 3, "g")
    done = sum(1 for t0 in t_pl if u > t0 + 0.4)
    if u < 7.0:
        xf = min(690 + 33 * max(0.0, (u - 0.9) / 0.95), 880)
        reach = 0.5 - 0.5 * math.cos(2 * math.pi * ((u - 0.9) / 0.95)) if u > 0.9 else 0
        Jr = stand(xf, u, sc=SC2, hands=[(xf - 10, shy + 90), (xf + 60, shy + 40 + 36 * reach)], lean=8)
    else:
        xx = 880 + 90 * smooth((u - 7.0) / 2.0)
        if u < 9.2:
            Jr = walker(xx, u, sc=SC2, f=1.4)
        else:
            b = smooth((u - 9.2) / 0.5)
            Jr = stand(xx, u, sc=SC2, hands=[(xx - 50, shy + 100 - 190 * b), (xx + 50, shy + 100 - 190 * b)])
    draw_fig(cv, Jr)
    return dict(lc=f"OPTIONS  {n}", rc=f"PLANKS  {done}")

def s04Bn_3(cv, u):
    # RUSHING (sprints... in a circle, ends in a pit) vs WALKING (steady, up the hill, sun rises)
    laps = int(kf([(0, 5), (3.0, 5), (7.0, 40), (10, 40)], u))
    s_ = 1.0 - 0.36 * smooth((u - 3.0) / 1.4)
    cv.tf = (s_, 540, GY) if u > 3.0 else None
    hw = 100 * smooth((u - 7.2) / 0.4)
    cv.line([(-600, GY), (270 - hw, GY)], 3, "d", 150)
    cv.line([(270 + hw, GY), (1700, GY)], 3, "d", 150)
    if hw > 1:
        cv.line([(270 - hw, GY), (270 - hw + 6, GY + 300)], 3, "d", 170)
        cv.line([(270 + hw, GY), (270 + hw - 6, GY + 300)], 3, "d", 170)
        cv.line([(270 - hw + 6, GY + 300), (270 + hw - 6, GY + 300)], 3, "d", 120)
    # left runner
    f_run = 3.3
    ex = smooth((u - 3.0) / 1.0)
    if u < 3.0:
        sc_l = 900 * u
        tick_ground(cv, 40, 520, sc_l)
        for i in range(8):
            y = GY - 60 - (i * 37) % 300
            x = 520 - ((u * 900 + i * 97) % 480)
            cv.line([(max(30, x), y), (max(30, x) + 90, y)], 3, "d", 150)
        for i in (3, 2, 1):
            draw_fig(cv, walker(270 - 38 * i, u - 0.04 * i, sc=SC2, f=f_run), val=60 + (3 - i) * 20)
        draw_fig(cv, walker(270, u, sc=SC2, f=f_run))
    elif u < 7.4:
        th = 0.6 + 3.0 * (u - 3.0)
        # track + footprints appear as the camera pulls back
        ell(cv, (270, GY + 8), 200, 36, 3, "d", 200 * ex)
        for k in range(1, 16):
            a = th - 0.22 * k
            cv.circle((270 + 200 * math.cos(a), GY + 8 + 36 * math.sin(a)), 4, 3, "d", 230 * ex * (1 - k / 17), fill=True)
        x = 270 + 200 * math.cos(th)
        yy = GY + 8 + 36 * math.sin(th)
        direction = -1 if -math.sin(th) < 0 else 1
        draw_fig(cv, walker(x, u, sc=SC2, f=f_run, y=yy), face=direction)
    else:
        tau = u - 7.4
        Jf = tumble(jump_pose(270, GY - 6 + 300 * smooth(tau / 0.6), SC2), 2.2 * smooth(tau / 0.6), 0) if tau < 0.7 else None
        if Jf is not None:
            draw_fig(cv, Jf)
        else:
            draw_fig(cv, sit(270, GY + 300, u, sc=1.0, slump=1.0), eyes="x")
            for k in range(2):
                cv.line([(270 + 6 * k, GY + 250), (270 + 6 * k - 8, GY + 190 - 14 * math.sin(u * 4 + k))], 3, "w", 200)
    # right: steady walk, milestones, hill, sun
    shy = GY - 108 * SC2 - 72 * SC2
    sc_r = 140 * min(u, 6.2)
    if u < 6.4:
        tick_ground(cv, 580, 1040, sc_r)
        for k in range(1, 4):
            xs = 810 + 320 * k - sc_r
            if 590 < xs < 1030:
                sign(cv, xs, f"{k * 3} KM", "g" if xs < 840 else "w", 255)
    xr = 810 + 190 * smooth((u - 6.2) / 2.6)
    yr = GY - max(0.0, (xr - 880)) * 1.6
    if u > 5.0:
        a = smooth((u - 5.0) / 0.8)
        cv.line([(880, GY), (1030, GY - 240), (1060, GY - 240)], 4, "d", 230 * a)
    if u < 9.0:
        Jr = walker(xr, u, sc=SC2, f=1.25, y=yr)
    else:
        b = smooth((u - 9.0) / 0.5)
        Jr = shifted(stand(xr, u, sc=SC2, hands=[(xr - 50, shy + 100 - 190 * b), (xr + 50, shy + 100 - 190 * b)]), 0, yr - GY)
    draw_fig(cv, Jr)
    if u > 8.6:
        g = smooth((u - 8.6) / 1.2)
        c = (940, GY - 330 - 20 * g)
        cv.circle(c, 74 * g, 5, "g", 255, fill=False)
        for i in range(12):
            ang = i * math.pi / 6 + u * 0.5
            cv.line([(c[0] + 90 * g * math.cos(ang), c[1] + 90 * g * math.sin(ang)), (c[0] + 130 * g * math.cos(ang), c[1] + 130 * g * math.sin(ang))], 4, "g", 230 * g)
    return dict(lc=f"LAPS  {laps}", rc=f"MILES  {int(12 * u / 10)}")

SCENES.update({("04B", 0): s04Bn_1, ("04B", 1): s04Bn_2, ("04B", 2): s04Bn_3})


# ------------------------------------------------------------------ the stories of 05A
NOGROUND |= set()

def hurdle(cv, x, layer="w", val=255, h=90):
    cv.line([(x - 26, GY), (x - 26, GY - h)], 5, layer, val)
    cv.line([(x + 26, GY), (x + 26, GY - h)], 5, layer, val)
    cv.line([(x - 30, GY - h), (x + 30, GY - h)], 8, layer, val)

def tally(cv, n, x0, y0, layer="g", gx=62, gy=62, per_row=5):
    for g in range(min(10, (n + 4) // 5)):
        cnt = min(5, n - g * 5)
        gxp, gyp = x0 + (g % per_row) * gx, y0 + (g // per_row) * gy
        for k in range(min(cnt, 4)):
            cv.line([(gxp + k * 9, gyp), (gxp + k * 9, gyp + 38)], 3, layer, 240)
        if cnt >= 5:
            cv.line([(gxp - 5, gyp + 30), (gxp + 41, gyp + 6)], 3, layer, 240)

def plaster(cv, p, layer="g"):
    cv.line([(p[0] - 9, p[1] - 9), (p[0] + 9, p[1] + 9)], 4, layer)
    cv.line([(p[0] - 9, p[1] + 9), (p[0] + 9, p[1] - 9)], 4, layer)

def s05A_1(cv, u):
    # both trip over the same low hurdle.  LEFT: stays down.  RIGHT: gets up every time, collects scars, finally clears it.
    shy = GY - 108 * SC2 - 72 * SC2
    hurdle(cv, 450)
    hurdle(cv, 950, "g")
    # left
    if u < 1.7:
        draw_fig(cv, walker(120 + 290 * smooth((u - 0.4) / 1.3), u, sc=SC2, f=2.5) if u > 0.4 else stand(120, u, sc=SC2))
    else:
        w = smooth((u - 1.7) / 0.35)
        Jf = flat(470, u)
        draw_fig(cv, blend(walker(410, u, sc=SC2, f=2.5), Jf, w), eyes="x" if u > 2.2 else "dot")
        if u < 2.3:
            burst(cv, (470, GY - 20), u - 1.8, "w", 8, 16, 70)
    for k in range(14):
        t0 = 2.6 + 0.4 * k
        age = u - t0
        if 0 < age < 2.0:
            f = age / 2.0
            page(cv, (560 - 560 * f, 700 + (k * 97) % 420 + 24 * math.sin(age * 5 + k)), age * 5 + k, 190 * (1 - f * .3))
    tally(cv, 1, 150, 640, "d")
    # right: failing cycles then success
    S_ = [0.4, 2.4, 3.9, 5.1, 6.1]
    D_ = [2.0, 1.5, 1.2, 1.0, 0.9]
    done = 0
    J = stand(800, u, sc=SC2)
    for k in range(5):
        c = (u - S_[k]) / D_[k]
        if c >= 1.0:
            done += 1
        elif c >= 0.0:
            if c < 0.45:
                J = walker(800 + 90 * smooth(c / 0.45), u, sc=SC2, f=2.4)
            elif c < 0.7:
                w = smooth((c - 0.45) / 0.1)
                J = blend(walker(890, u, sc=SC2, f=2.4), flat(910, u), w)
                if c < 0.62:
                    burst(cv, (910, GY - 20), (c - 0.5) * D_[k], "g", 8, 16, 60)
            elif c < 0.82:
                w = smooth((c - 0.7) / 0.12)
                J = blend(flat(910, u), stand(900, u, sc=SC2), w)
            else:
                J = walker(900 - 100 * smooth((c - 0.82) / 0.18), u, sc=SC2, f=1.6)
    t = u - 7.0
    if t >= 0:
        if t < 0.7:
            J = walker(800 + 90 * smooth(t / 0.7), u, sc=SC2, f=2.6)
        elif t < 1.5:
            f = (t - 0.7) / 0.8
            J = jump_pose(890 + 80 * f, GY - 190 * math.sin(math.pi * f), SC2)
        else:
            b = smooth((t - 1.5) / 0.5)
            J = stand(970, u, sc=SC2, hands=[(970 - 50, shy + 100 - 190 * b), (970 + 50, shy + 100 - 190 * b)])
        done = 5
    draw_fig(cv, J)
    for k, jn in enumerate(("kR", "eL", "sh", "kL", "hR")[:done]):
        plaster(cv, J[jn])
    nfall = int(kf([(0, 0), (0.4, 0), (7.0, 45), (8.4, 50), (10, 50)], u)) if "kf" in globals() else 0
    tally(cv, nfall, 650, 600)
    return dict(lc="FALLS  1", rc=f"FALLS  {nfall}")

def s05A_2(cv, u):
    # LEFT: kicks a wall that does not care.  RIGHT: studies the crack, which hides a door.
    def wall(x0, layer="w", val=230):
        cv.rect(x0, GY - 420, x0 + 120, GY, 4, layer, val)
        for r in range(1, 11):
            cv.line([(x0, GY - 42 * r), (x0 + 120, GY - 42 * r)], 2, "d", 130)
        for r in range(10):
            for c in (40, 80):
                off = 0 if r % 2 else 20
                cv.line([(x0 + c - off, GY - 42 * (r + 1)), (x0 + c - off, GY - 42 * r)], 2, "d", 110)
    crack = lambda x0: [(x0 + 60, GY - 330), (x0 + 48, GY - 280), (x0 + 70, GY - 235), (x0 + 52, GY - 190), (x0 + 66, GY - 150), (x0 + 58, GY - 110)]
    shy = GY - 108 * SC2 - 72 * SC2
    wall(400)
    cv.line(crack(400), 4, "w")
    # left kicker
    per = 1.4
    cyc = ((u - 0.5) % per) / per if u > 0.5 else 0.0
    kick = bump(cyc, 0.15, 0.3, 0.4, 0.6) if u > 0.5 else 0.0
    kicks = int(max(0.0, u - 0.5) / per)
    x = 215
    hop = 14 * bump(cyc, 0.45, 0.55, 0.62, 0.85) if u > 0.5 else 0
    hip = (x - 16 * kick, GY - 108 * SC2 - hop)
    sh = (hip[0] - 14 * kick, hip[1] - 72 * SC2)
    head = (sh[0] - 6 * kick, sh[1] - 34 * SC2)
    feet = [(x - 24 - 10 * kick, GY - hop), (x + 10 + (384 - x - 10) * kick, GY - 20 - 90 * kick - hop)]
    hands = [(sh[0] - 70, sh[1] - 40 + 20 * kick), (sh[0] + 54, sh[1] - 60)]
    J = rig(hip, sh, head, feet, hands, kpref=((1, 0), (1, 0)), epref=((-1, .4), (-1, .4)), sc=SC2)
    draw_fig(cv, J)
    if kick > 0.9:
        burst(cv, (404, GY - 110), 0.0 + (cyc - 0.28) * 2, "w", 8, 14, 60)
    if cyc > 0.4 and cyc < 0.85 and u > 0.5:
        cv.texts.append(("OUCH!", 250, GY - 460 - 20 * (cyc - 0.4), 28, DIM, 1 - (cyc - 0.4) / 0.45, 2))
    # right: studies the crack
    wall(900, "w", 230)
    cr = crack(900)
    glow = smooth((u - 3.6) / 1.2)
    cv.line(cr, 4, "g" if glow > 0.5 else "w")
    look = smooth((u - 0.6) / 0.8)
    hand = (790 + 20 * look, shy + 60 - 40 * look)
    fig = stand(735, u, sc=SC2, hands=[(735 - 20, shy + 100), hand], lean=14 * look)
    if u > 6.2:
        b = smooth((u - 6.2) / 0.5)
        fig = stand(735 + 90 * smooth((u - 6.4) / 1.8), u, sc=SC2, hands=[(735 - 50, shy + 100 - 190 * b), (735 + 50, shy + 100 - 190 * b)])
    draw_fig(cv, fig)
    if u < 6.2:
        lens = (hand[0] + 70, hand[1] - 40)
        cv.line([hand, (lens[0] - 40, lens[1] + 28)], 4, "w")
        cv.circle(lens, 44, 4, "w")
        # big inset: the magnified crack
        ic = (800, 760)
        cv.circle(ic, 150, 4, "w", 200)
        zoom = [(ic[0] + (px - 960) * 3.2, ic[1] + (py - (GY - 220)) * 1.1) for px, py in cr]
        cv.line([(ic[0] - 110, ic[1] - 108), (ic[0] - 60, ic[1] - 54), (ic[0] - 90, ic[1]), (ic[0] - 40, ic[1] + 56), (ic[0] - 80, ic[1] + 112)], 6, "g" if glow > 0.3 else "w")
        for k in range(3):
            cv.line([(lens[0] + 20 + 60 * k, lens[1] - 28 - 20 * k), (ic[0] - 140 + 10 * k, ic[1] + 100 - 30 * k)], 2, "d", 120)
        if glow > 0.2:
            star(cv, (ic[0] + 20, ic[1] - 20), 26 * glow, u * 2)
    else:
        g = smooth((u - 6.0) / 0.6)
        cv.rect(920, GY - 250 * g, 980, GY, 5, "g", 255)
        for k in range(7):
            ang = -0.7 + k * 0.23
            cv.line([(950, GY - 120), (950 - 280 * math.cos(ang), GY - 120 - 280 * math.sin(ang) * 0.8)], 3, "g", 130 * g)
    clues = min(5, int(max(0.0, u - 1.0) / 1.1))
    return dict(lc=f"KICKS  {kicks}", rc=f"CLUES  {clues}")

def s05A_3(cv, u):
    # a hoop each.  LEFT: never plays (dust, cobweb).  RIGHT: misses seven times, then the big win.
    def hoop(x, layer):
        cv.line([(x + 30, GY), (x + 30, GY - 420)], 5, layer, 220)
        cv.rect(x - 4, GY - 520, x + 30, GY - 400, 4, layer, 230)
        ell(cv, (x - 38, GY - 400), 42, 10, 4, layer)
        for k in range(5):
            cv.line([(x - 78 + 20 * k, GY - 398), (x - 62 + 12 * k, GY - 340)], 2, layer, 150)
    hoop(450, "w")
    hoop(990, "g")
    shy = GY - 108 * SC2 - 72 * SC2
    # left: turns away, arms crossed, the ball gathers dust
    draw_fig(cv, stand(180, u, sc=SC2, hands=[(180 + 40, shy + 52), (180 - 40, shy + 52)], lean=-12), face=-1)
    cv.circle((300, GY - 24), 24, 4, "w", 220)
    cv.line([(276, GY - 24), (324, GY - 24)], 2, "d", 150)
    for i in range(10):
        a = smooth((u - 1.0 - 0.6 * i) / 0.6)
        cv.circle((270 + (i * 17) % 60, GY - 50 - (i * 11) % 24 - 6 * i), 3, 3, "d", 200 * a, fill=True)
    web = smooth((u - 3.0) / 3.0)
    for k in range(1, 5):
        cv.line([(450 + 30, GY - 520), (450 + 30 - 22 * k, GY - 520 + 36 * k)], 2, "d", 170 * web)
    cv.texts.append(("NOT TODAY", 180, 700 + 0, 24, DIM, smooth((u - 0.8) / 0.4) * 0.8, 3))
    # right: shots
    per = 0.95
    k = int(max(0.0, u - 0.5) // per)
    f = ((u - 0.5) % per) / per if u > 0.5 else 0.0
    arm = bump(f, 0.0, 0.35, 0.5, 0.8)
    xr = 700
    Jr = stand(xr, u, sc=SC2, hands=[(xr + 50 + 20 * arm, shy - 20 - 70 * arm), (xr + 40 + 20 * arm, shy - 10 - 60 * arm)], lean=6)
    draw_fig(cv, Jr)
    losses = min(7, k + (1 if f > 0.6 else 0)) if u > 0.5 else 0
    shots = min(k, 7) if u < 0.5 + 8 * per else 8
    win_t = 0.5 + 7 * per
    if u > 0.5:
        sidx = min(k, 7)
        if u < win_t + per:
            start = (xr + 90, shy - 60)
            made = sidx == 7
            off = [(-150, 0), (110, -30), (-80, 60), (90, 70), (-120, -50), (60, 90), (-60, -70)][sidx % 7]
            target = (952 + (0 if made else off[0] * 0.35), GY - 395 + (0 if made else off[1] * 0.2))
            if f < 0.75:
                a = f / 0.75
                bx = start[0] + (target[0] - start[0]) * a
                by = start[1] + (target[1] - start[1]) * a - 360 * math.sin(math.pi * a)
                cv.circle((bx, by), 18, 4, "g", 255)
            elif not made:
                a = (f - 0.75) / 0.25
                cv.circle((target[0] + 30 * a, min(target[1] + 700 * a * a, GY - 18)), 18, 4, "g", 255 * (1 - a))
            else:
                a = (f - 0.75) / 0.25
                cv.circle((target[0], target[1] + 200 * a), 18, 4, "g", 255)
    win = smooth((u - (win_t + 0.75 * per)) / 0.4)
    if win > 0:
        for i in range(24):                                       # confetti
            ang = i * 0.55
            d_ = 50 + 340 * win
            cv.line([(952 + d_ * math.cos(ang), GY - 400 + d_ * math.sin(ang) * 0.8), (952 + (d_ + 18) * math.cos(ang), GY - 400 + (d_ + 18) * math.sin(ang) * 0.8)], 4, "g", 255 * (1 - win * 0.6))
        tg = smooth((u - (win_t + per)) / 0.8)
        cx, cy = 800, GY - 620 + 90 * (1 - tg)
        cv.poly([(cx - 46, cy - 60), (cx + 46, cy - 60), (cx + 34, cy + 10), (cx - 34, cy + 10)], "g", 255 * tg)
        cv.line([(cx, cy + 10), (cx, cy + 50)], 6, "g", 255 * tg)
        cv.line([(cx - 40, cy + 54), (cx + 40, cy + 54)], 8, "g", 255 * tg)
    return dict(lc="GAMES  0", rc=f"LOSSES  {losses}" if win < 0.5 else "BIG WIN  +100")

SCENES.update({("05A", 0): s05A_1, ("05A", 1): s05A_2, ("05A", 2): s05A_3})


# ------------------------------------------------------------------ the stories of 05B
def wob(x, amp, ph=0.0):
    return amp * math.sin(x * 0.09 + ph) + amp * 0.4 * math.sin(x * 0.23 + ph * 1.7)

def board(cv, x0, layer="w"):
    cv.rect(x0, GY - 540, x0 + 140, GY - 240, 4, layer, 230)
    cv.line([(x0 + 30, GY - 240), (x0 + 12, GY)], 4, layer, 200)
    cv.line([(x0 + 110, GY - 240), (x0 + 128, GY)], 4, layer, 200)

def s05B_1(cv, u):
    # draws one line.  LEFT: one wobbly try, stops.  RIGHT: ten thousand tries, the line gets perfect.
    shy = GY - 108 * SC2 - 72 * SC2
    board(cv, 300)
    board(cv, 840, "g")
    # left
    y0 = GY - 390
    p = smooth((u - 0.8) / 1.5)
    xs = [312 + 116 * i / 24 for i in range(25)]
    n = int(24 * p)
    if n > 0:
        cv.line([(x, y0 + wob(x, 13, 0.7)) for x in xs[:n + 1]], 4, "w" if u < 2.4 else "d", 255 if u < 2.4 else 200)
    tip = (xs[n], y0 + wob(xs[n], 13, 0.7))
    if u < 2.4:
        draw_fig(cv, stand(225, u, sc=SC2, hands=[(225 - 20, shy + 90), tip], lean=16, asc=2.0))
    else:
        sh_ = 10 * math.sin(u * 2)
        draw_fig(cv, stand(225, u, sc=SC2, hands=[(225 - 20, shy + 100), (225 + 40, shy + 70 - max(0, sh_))], lean=-6))
        cv.texts.append(("MEH.", 190, GY - 600, 28, DIM, smooth((u - 2.6) / 0.4), 3))
    # right
    rows = 10
    tipr = (872, GY - 390)
    for i in range(rows):
        t0 = 0.8 + 0.55 * i
        pr = smooth((u - t0) / 0.5)
        if pr <= 0:
            continue
        yy = GY - 515 + 26 * i
        amp = 13 * math.exp(-i / 2.6) + 0.5
        xs2 = [852 + 100 * k / 20 for k in range(21)]
        m = int(20 * pr)
        old = u > t0 + 0.55
        cv.line([(x, yy + wob(x, amp, i * 1.3)) for x in xs2[:m + 1]], 3, "d" if old else "w", 150 if old else 255)
        if pr < 1.0 and u < 6.4:
            tipr = (xs2[m], yy + wob(xs2[m], amp, i * 1.3))
    tries = int(kf([(0, 1), (0.8, 1), (6.4, 10000), (10, 10000)], u))
    f2 = smooth((u - 6.6) / 0.9)
    if u > 6.4:
        tipr = (852 + 100 * f2, GY - 390)
        cv.line([(852, GY - 390), (852 + 100 * f2, GY - 390)], 6, "g")
        if f2 > 0.99:
            star(cv, (982, GY - 390), 18, u * 3)
    if u < 8.0:
        draw_fig(cv, stand(765, u, sc=SC2, hands=[(765 - 20, shy + 90), tipr], lean=16, asc=2.0))
    else:
        b = smooth((u - 8.0) / 0.5)
        draw_fig(cv, stand(765, u, sc=SC2, hands=[(765 - 50, shy + 100 - 190 * b), (765 + 50, shy + 100 - 190 * b)]))
    return dict(lc="TRIES  1", rc=f"TRIES  {tries}")

def paper(cv, c, amp, layer="w", val=255, w=76, h=100):
    cv.rect(c[0] - w / 2, c[1] - h / 2, c[0] + w / 2, c[1] + h / 2, 3, layer, val)
    pts = []
    for i in range(25):
        a = 2 * math.pi * i / 24
        r = 26 + amp * math.sin(a * 3 + 1.2)
        pts.append((c[0] + r * math.cos(a), c[1] + r * math.sin(a)))
    cv.line(pts, 3, layer, val)

def s05B_2(cv, u):
    # LEFT: hides the mistake.  RIGHT: shows it, feedback arrives, the drawing gets better.
    shy = GY - 108 * SC2 - 72 * SC2
    for col, x0 in ((0, 60), (1, 600)):
        for i in range(8):
            x = x0 + 60 * i
            cv.circle((x, GY + 60 + 6 * (i % 2)), 19, 3, "d", 170)
            cv.line([(x - 26, GY + 128), (x - 22, GY + 92), (x + 22, GY + 92), (x + 26, GY + 128)], 3, "d", 120)
    # left
    hide = smooth((u - 1.6) / 0.8)
    if u < 1.6:
        draw_fig(cv, stand(270, u, sc=SC2, hands=[(270 - 10, shy + 100), (270 + 60, shy + 50)], lean=6))
        paper(cv, (270 + 82, shy + 48), 12)
        cv.texts.append(("OOPS.", 270, GY - 520, 28, DIM, smooth(u / 0.4), 3))
    else:
        sh = 3 * math.sin(u * 32) * hide
        J = stand(270 + sh, u, sc=SC2, hands=[(270 + sh - 40, shy + 70), (270 + sh - 22, shy + 90)], lean=-10 * hide)
        draw_fig(cv, J)
        cv.rect(270 + sh - 70, shy + 70, 270 + sh - 20, shy + 140, 3, "d", 120)          # the paper, behind his back
        for i in range(3):
            a = (u * 1.2 + i / 3) % 1
            cv.circle((J["head"][0] + 30 + 16 * i, J["head"][1] - 10 + 90 * a), 5, 3, "d", 220 * (1 - a), fill=True)
    # right
    arms = smooth((u - 0.8) / 0.6)
    fb = int(max(0.0, u - 1.4) / 0.7)
    fb = min(fb, 10)
    J = stand(810, u, sc=SC2, hands=[(810 - 36, shy + 100 - 230 * arms), (810 + 36, shy + 100 - 230 * arms)])
    draw_fig(cv, J)
    amp = 12 * math.exp(-fb / 2.2) + (0.3 if fb >= 10 else 0)
    pc = (810, shy - 190 + (1 - arms) * 200)
    paper(cv, pc, amp, "g" if fb >= 3 else "w")
    words = ["TRY THIS", "NICE!", "SMOOTHER", "KEEP GOING", "BETTER!", "LOVE IT", "ROUNDER", "ALMOST", "YES!", "PERFECT"]
    for k in range(10):
        t0 = 1.4 + 0.7 * k
        age = u - t0
        if 0 < age < 0.9:
            f = age / 0.9
            sx, sy = 640 + 60 * (k % 8), GY + 40
            x = sx + (810 - sx) * f
            y = sy + (pc[1] - sy) * f - 120 * math.sin(math.pi * f)
            bubble(cv, x, y, 150, 44, 1 - f * 0.3, "g" if k % 2 else "w")
            cv.texts.append((words[k], x, y - 2, 18, GOLD if k % 2 else WHITE, 1 - f * 0.3, 1))
    if u > 8.2:
        star(cv, (pc[0] + 60, pc[1] - 50), 20, u * 3)
    return dict(lc="SHARED  0", rc=f"FEEDBACK  {fb}")

def castle(cv, x, levels, layer="w", val=255, crumble=0.0, flag=0.0):
    full = int(levels)
    for j in range(full + (1 if levels - full > 0.01 else 0)):
        frac = 1.0 if j < full else levels - full
        w = max(60, 150 - 11 * j)
        y1, y2 = GY - 34 * j, GY - 34 * j - 34 * frac
        if crumble > 0:
            dx = (j - 3) * 18 * crumble
            fall = min(GY - y1, 40 * crumble * crumble * 10)
            ang = 0.3 * crumble * (1 if j % 2 else -1)
            pts = [(x + dx - w / 2, y2 + fall * 0.6), (x + dx + w / 2, y2 + fall * 0.6), (x + dx + w / 2, y1 + fall * 0.6), (x + dx - w / 2, y1 + fall * 0.6), (x + dx - w / 2, y2 + fall * 0.6)]
            cv.line(rot_pts(pts, (x + dx, y1), ang) if "rot_pts" in globals() else pts, 3, layer, val * (1 - 0.3 * crumble))
        else:
            cv.rect(x - w / 2, y2, x + w / 2, y1, 3, layer, val)
            if frac > 0.9:
                for c in (-1, 0, 1):
                    cv.rect(x + c * (w / 2 - 8) - 6, y2 - 10, x + c * (w / 2 - 8) + 6, y2, 3, layer, val)
    if flag > 0 and not crumble:
        top = GY - 34 * levels - 10
        cv.line([(x, top), (x, top - 70 * flag)], 4, layer, val)
        cv.line([(x, top - 70 * flag), (x + 40, top - 56 * flag), (x, top - 42 * flag)], 4, layer, val)

def wave(cv, x_from, x_to, age, layer="w"):
    if age < 0 or age > 1.3:
        return
    f = min(1.0, age / 0.9)
    xf = x_from + (x_to - x_from) * f
    a = 255 * (1 - smooth((age - 0.9) / 0.4))
    pts = [(xf + 60 * math.sin(math.pi * i / 14) * 0.2, GY - 150 * math.sin(math.pi * i / 14) ** 0.8) for i in range(15)]
    pts += [(xf - 30 - 60 * (1 - i / 8), GY - 150 - 20 * (i / 8)) for i in range(9)]
    cv.line(pts, 5, layer, a)
    cv.line([(xf + 80, GY - 4), (xf - 20, GY - 4)], 5, layer, a)

def s05B_3(cv, u):
    # sandcastles and waves.  LEFT: crashed once, walks away.  RIGHT: rebuilds every time, higher and higher.
    shy = GY - 108 * SC2 - 72 * SC2
    # left
    lv = kf([(0.3, 0), (1.6, 3), (10, 3)], u) if u < 2.0 else 3
    crumble = smooth((u - 2.25) / 0.7)
    castle(cv, 380, lv, "w", 255, crumble if u > 2.1 else 0.0)
    wave(cv, 560, 380, u - 1.5, "w")
    if u > 2.1:
        burst(cv, (400, GY - 60), u - 2.1, "w", 9, 30, 120)
    if u < 2.6:
        shl = 14 * math.sin(u * 4)
        draw_fig(cv, stand(200, u, sc=SC2, hands=[(200 + 60, shy + 80 + shl), (200 + 40, shy + 70 - shl)], lean=8))
    else:
        x = 200 - 300 * smooth((u - 2.6) / 2.4)
        draw_fig(cv, walker(x, u, sc=SC2, f=1.0), face=-1)
    # right
    builds = [(0.3, 1.6, 3), (2.6, 4.0, 5), (4.9, 7.2, 8)]
    wave_t = [1.5, 3.9, 7.1]
    xr = 905
    lvl, crumb, kind = 0.0, 0.0, "w"
    built = 0
    for k, (a, b, n_) in enumerate(builds):
        if u >= a:
            lvl = n_ * smooth((u - a) / (b - a))
            built = k + 1 if u >= b else k
            kind = "g" if k == 2 else "w"
            if k < 2 and u > wave_t[k] + 0.6:
                crumb = smooth((u - wave_t[k] - 0.6) / 0.7)
                if crumb >= 1.0 and u < builds[k + 1][0]:
                    lvl = 0.0
                elif u >= builds[k + 1][0]:
                    crumb = 0.0
            if k < 2 and u > wave_t[k] + 1.3 and u < builds[k + 1][0]:
                lvl = 0.0
    castle(cv, xr, lvl, kind, 255, crumb if lvl > 0 else 0.0, flag=smooth((u - 7.2) / 0.5) if u > 7.2 else 0.0)
    for wt in wave_t:
        wave(cv, 1080, xr + 10, u - (wt - 0.5), "g" if wt > 7 else "w")
        if wt - 0.5 + 0.9 < u < wt + 0.9:
            burst(cv, (xr + 20, GY - 70), u - (wt + 0.4 - 0.5), "g" if wt > 7 else "w", 9, 30, 120 if wt > 7 else 100)
    busy = 0.0
    for a, b, _n in builds:
        busy = max(busy, bump(u, a - 0.1, a + 0.1, b, b + 0.1))
    hv = 40 * math.sin(u * 9) * busy
    draw_fig(cv, stand(745, u, sc=SC2, hands=[(745 + 90, shy + 90 + hv), (745 + 84, shy + 70 - hv)], lean=14 * busy))
    if u > 8.4:
        pass
    return dict(lc="CASTLES  1", rc=f"CASTLES  {max(1, min(3, built))}")

SCENES.update({("05B", 0): s05B_1, ("05B", 1): s05B_2, ("05B", 2): s05B_3})

# ---- choose the look
if args.style == "old":
    draw_fig = draw_fig_old
    compose = compose_old
    BG = make_bg_old()

# ------------------------------------------------------------------ render
os.makedirs("out", exist_ok=True)
OUT = f"out/stories-{args.id}"
SHEET = [1.5, 5, 8.6, 12, 16, 19.5, 24, 28.5, 31.5, 34]
shots = {}
ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                       "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17",
                       "-preset", "medium", "-movflags", "+faststart", OUT + ".mp4"], stdin=subprocess.PIPE)
sheet_idx = {int(t * FPS) for t in SHEET}
for i in range(NF):
    t = i / FPS
    if t < 3 * STORY_T:
        si = int(t // STORY_T)
        img = story_frame(si, t - si * STORY_T)
    else:
        img = close_frame(t - 3 * STORY_T)
    if i in sheet_idx:
        shots[i] = img.copy()
    ff.stdin.write(img.tobytes())
    if i % 150 == 0:
        print(f"frame {i}/{NF}", file=sys.stderr, flush=True)
ff.stdin.close()
ff.wait()
tw, th = 216, 384
sheet = Image.new("RGB", (tw * 5 + 6 * 6, th * 2 + 3 * 6), (40, 40, 40))
for n, i in enumerate(sorted(shots)):
    sheet.paste(shots[i].resize((tw, th), Image.LANCZOS), (6 + (n % 5) * (tw + 6), 6 + (n // 5) * (th + 6)))
sheet.save(OUT + "-preview.jpg", quality=90)
print(OUT + ".mp4")
