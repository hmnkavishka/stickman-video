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

WHITE, GOLD, DIM = (232, 238, 250), (232, 184, 74), (96, 108, 128)
GY = 1250            # ground line of every story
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
        s.L = {k: Image.new("L", (W * SS, H * SS), 0) for k in ("w", "d", "g")}
        s.D = {k: ImageDraw.Draw(v) for k, v in s.L.items()}
        s.texts = []

    def line(s, pts, w=5, layer="w", val=255):
        P = [(x * K, y * K) for x, y in pts]
        d = s.D[layer]
        d.line(P, fill=int(val), width=max(1, int(round(w * K))), joint="curve")
        r = w * K / 2
        for p in (P[0], P[-1]):
            d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=int(val))

    def circle(s, c, r, w=5, layer="w", val=255, fill=False):
        x, y = c[0] * K, c[1] * K
        rr = r * K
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

def draw_fig(cv, J, layer="w", val=255, face=1, headr=25):
    for a, b in (("hip", "sh"), ("hip", "kL"), ("kL", "fL"), ("hip", "kR"), ("kR", "fR"),
                 ("sh", "eL"), ("eL", "hL"), ("sh", "eR"), ("eR", "hR")):
        cv.line([J[a], J[b]], 5, layer, val)
    hx, hy = J["head"]
    dx, dy = J["sh"][0] - hx, J["sh"][1] - hy
    n = math.hypot(dx, dy) or 1
    cv.line([(hx + dx / n * headr, hy + dy / n * headr), J["sh"]], 5, layer, val)
    cv.circle((hx, hy), headr, 5, layer, val)
    cv.circle((hx + face * 9, hy - 3), 2.6, layer=layer, val=val, fill=True)

def stand(x, t, sc=1.3, hands=None, lean=0.0, phase=0.0, sag=0.0):
    br = 1.6 * math.sin(2 * math.pi * 0.35 * t + phase)
    hip = (x, GY - 108 * sc + sag)
    sh = (x + lean, hip[1] - 72 * sc + br)
    head = (sh[0] + 3 + lean * .2, sh[1] - 38 * sc * .85 + br * .3)
    feet = [(x - 14 * sc, GY), (x + 14 * sc, GY)]
    if hands is None:
        hands = [(sh[0] - 8, sh[1] + 86 * sc), (sh[0] + 10, sh[1] + 86 * sc)]
    return rig(hip, sh, head, feet, hands, sc=sc)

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

# ------------------------------------------------------------------ frame composition
def make_bg():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xd, yd = xx / S, yy / S
    t = yd / DH
    top, bot = np.array((14, 22, 40), np.float32), np.array((6, 9, 18), np.float32)
    bg = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]
    vr = np.sqrt(((xd - 540) / 540) ** 2 + ((yd - 900) / 1000) ** 2)
    return bg * np.clip(1.05 - 0.45 * vr ** 2, 0.35, 1.0)[..., None]

BG = make_bg()

def spaced(d, txt, cx, cy, font, fill, spacing):
    widths = [font.getlength(ch) for ch in txt]
    total = sum(widths) + spacing * S * (len(txt) - 1)
    x = cx * S - total / 2
    for ch, w in zip(txt, widths):
        d.text((x, cy * S), ch, font=font, fill=fill, anchor="lm")
        x += w + spacing * S

def compose(cv, fade):
    arr = BG.copy()
    m = {k: np.asarray(v.resize((W, H), Image.BOX), np.float32) / 255 * fade for k, v in cv.L.items()}
    gl_w = np.asarray(cv.L["w"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(7 * S)), np.float32) / 255 * fade
    gl_g = np.asarray(cv.L["g"].resize((W, H), Image.BOX).filter(ImageFilter.GaussianBlur(9 * S)), np.float32) / 255 * fade
    arr += gl_w[..., None] * np.array(WHITE, np.float32) * 0.28
    arr += gl_g[..., None] * np.array(GOLD, np.float32) * 0.55
    arr = arr * (1 - m["w"][..., None] * 0.9) + m["w"][..., None] * np.array(WHITE, np.float32)
    arr = arr * (1 - m["d"][..., None] * 0.9) + m["d"][..., None] * np.array(DIM, np.float32)
    arr = arr * (1 - m["g"][..., None] * 0.95) + m["g"][..., None] * np.array(GOLD, np.float32)
    img = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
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
    cv.text("•  •  •", 540, 1790, 20, DIM, alpha, 6)
    cv.text("DAILY MINDSET", 540, 1830, 22, DIM, alpha, 8)

def story_frame(si, u):
    st = VID["stories"][si]
    cv = Cv()
    ground(cv)
    info = SCENES[(VID["id"][:3], si)](cv, u)
    fade = smooth(u / 0.5) * smooth((STORY_T - u) / 0.4)
    gold = smooth((u - 7.9) / 0.5)          # punchline moment
    lab = lambda txt, x, g: cv.text(txt.upper(), x, 140, 40, tuple(int(a + (b - a) * g) for a, b in zip(WHITE, GOLD)), 1, 4)
    lab(st["left"], LX, 0.0)
    lab(st["right"], RX, gold)
    cv.text(info["lc"], LX, 205, 30, DIM, 1, 3)
    cv.text(info["rc"], RX, 205, 30, tuple(int(a + (b - a) * gold) for a, b in zip(DIM, GOLD)), 1, 3)
    cv.text(st["punchline"], 540, 1560, 58, GOLD, gold, 5)
    brand(cv, 1)
    return compose(cv, fade)

def close_frame(u):
    cv = Cv()
    fade = smooth(u / 0.8)
    lines = [s.strip() for s in VID["closing"].replace(". ", ".|").split("|")]
    y0 = 900 - 60 * (len(lines) - 1)
    for i, ln in enumerate(lines):
        cv.text(ln.upper(), 540, y0 + i * 120, 64, GOLD, 1, 4)
    cv.line([(480, y0 + len(lines) * 120 - 20), (600, y0 + len(lines) * 120 - 20)], 3, "g", 200)
    brand(cv, 1)
    return compose(cv, fade)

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
