#!/usr/bin/env python3
"""EXCUSES vs EFFORT vs SACRIFICE - climbing a mountain, 365 days.
Usage: python3 render.py [--day N] [--full]  ->  out/day-NN.mp4 + out/day-NN-preview.jpg
Scenes: mountain (day 1), bar (day 2), boulder (day 3), swim (day 4), run (day 5), barbell (day 6). Words/unit/thoughts come from content/plan.json.
"""
import argparse, json, math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ap = argparse.ArgumentParser()
ap.add_argument("--full", action="store_true", help="render 1080x1920")
ap.add_argument("--day", type=int, default=1)
args = ap.parse_args()
PLAN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "content", "plan.json")))[args.day - 1]
SCENE, UNIT = PLAN["scene"], PLAN["unit"]

FPS = 30
DW, DH = 1080, 1920                      # design space
W, H = (1080, 1920) if args.full else (720, 1280)
S = W / DW
SS = 2                                    # supersampling for the stickmen
K = S * SS
TOTAL = 42.0
NF = int(TOTAL * FPS)

FONT = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
_fc = {}
def F(size):
    k = max(4, int(round(size * S)))
    if k not in _fc:
        _fc[k] = ImageFont.truetype(FONT, k)
    return _fc[k]

WORDS = PLAN["words"]
CX = [205, 540, 875]                      # lane centres
WHITE = (246, 242, 234)
RED = (255, 48, 48)

# ---------------------------------------------------------------- timeline
DAYS = [(1, 0.0, 12.0), (30, 13.5, 21.0), (100, 22.5, 30.0), (365, 31.5, 39.0)]
_th = PLAN["thoughts"]
CARDS = [(12.0, 13.5, "30 DAYS", "LATER", "\u201c" + _th["d30"] + "\u201d", False),
         (21.0, 22.5, "100 DAYS", "LATER", "\u201c" + _th["d100"] + "\u201d", False),
         (30.0, 31.5, "365 DAYS", "LATER", _th["d365"], True)]
Q0 = 39.0

def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)

def prof(x, a, b):
    """normalised distance for a speed profile with ease-in a and ease-out b"""
    x = min(max(x, 0.0), 1.0)
    tot = 1 - a / 2 - b / 2
    if a > 0 and x < a:
        area = x * x / (2 * a)
    elif b > 0 and x > 1 - b:
        area = a / 2 + (1 - b - a) + (b / 2 - (1 - x) ** 2 / (2 * b))
    else:
        area = a / 2 + (x - a)
    return area / tot

# metres climbed at the start/end of each DAY segment (summit = 1000 m)
RNG = {0: [(0, 60), (60, 60), (60, 60), (60, 60)],
       1: [(0, 180), (180, 340), (340, 480), (480, 600)],
       2: [(0, 240), (240, 500), (500, 760), (760, 1000)]}
QUIT_T = 5.2      # excuses stops climbing
SUMMIT_T = 6.3    # sacrifice reaches the top

def mfun(c, di, u, dur):
    u = min(max(u, 0.0), dur)
    m0, m1 = RNG[c][di]
    if c == 0:
        return m1 * smooth(u / QUIT_T) if di == 0 else m1
    if c == 1:
        return m0 + (m1 - m0) * prof(u / dur, 0.1 if di == 0 else 0, 0.4 if di == 3 else 0)
    if di == 3:
        return m0 + (m1 - m0) * prof(u / SUMMIT_T, 0, 0.35)
    return m0 + (m1 - m0) * prof(u / dur, 0.08 if di == 0 else 0, 0)

def day_at(t):
    for di, (_, t0, t1) in enumerate(DAYS):
        if t0 <= t < t1:
            return di, t - t0, t1 - t0
    return None

def char_state(c, di, u, dur):
    if SCENE == "barbell":
        return lift_state(c, di, u, dur)
    if SCENE == "run":
        return run_state(c, di, u, dur)
    if SCENE == "swim":
        return swim_state(c, di, u, dur)
    if SCENE == "boulder":
        return boulder_state(c, di, u, dur)
    if SCENE == "bar":
        return bar_state(c, di, u, dur)
    m = mfun(c, di, u, dur)
    sp = (mfun(c, di, u + .05, dur) - mfun(c, di, u - .05, dur)) / .1 * 0.83   # px/s
    ws = wh = 0.0
    if c == 0:
        ws = smooth((u - 4.3) / 1.4) if di == 0 else 1.0
    if c == 2 and di == 3:
        wh = smooth((u - 6.0) / 0.8)
    fat = [0, .3, .6, 1.0][di] if c == 1 else 0.0
    slump = [0, .3, .7, 1.0][di] if c == 0 else 0.0
    cad = (0.5 + 0.03 * sp) * (1 - 0.3 * fat) * (1 - ws) * (1 - wh) if sp > 0.3 else 0.5 * (1 - ws) * (1 - wh)
    return dict(m=m, ws=ws, wh=wh, fat=fat, slump=slump, cad=cad)


# ---------------------------------------------------------------- skeleton
def ik(a, t, l1, l2, pref):
    dx, dy = t[0] - a[0], t[1] - a[1]
    dist = math.hypot(dx, dy) or 1e-6
    d = min(max(dist, abs(l1 - l2) + .5), l1 + l2 - .5)
    ux, uy = dx / dist, dy / dist
    al = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(l1 * l1 - al * al, 0))
    mx, my = a[0] + ux * al, a[1] + uy * al
    c1 = (mx - uy * h, my + ux * h)
    c2 = (mx + uy * h, my - ux * h)
    dot = lambda p: (p[0] - mx) * pref[0] + (p[1] - my) * pref[1]
    mid = c1 if dot(c1) >= dot(c2) else c2
    return mid, (a[0] + ux * d, a[1] + uy * d)

LEG, ARM = 60, 48

def limbs(J, hip, sh, feet, hands, kpref, epref):
    for side in (0, 1):
        k, f = ik(hip, feet[side], LEG, LEG, kpref[side])
        e, h = ik(sh, hands[side], ARM, ARM, epref[side])
        J["kL" if side == 0 else "kR"] = k
        J["fL" if side == 0 else "fR"] = f
        J["eL" if side == 0 else "eR"] = e
        J["hL" if side == 0 else "hR"] = h

def pose_climb(ph, fat):
    bob = 3.5 * math.sin(2 * ph) * (1 + fat)
    hip = (0, -114 + bob + fat * 6)
    sh = (hip[0] + 8 + fat * 14, hip[1] - 72 + fat * 5)
    head = (sh[0] + 7 + fat * 8, sh[1] - 37 + fat * 6)
    feet, hands = [], []
    for side in (0, 1):
        p = ph + math.pi * side
        lift = max(0, math.sin(p))
        feet.append((24 + 12 * lift, -3 - 46 * lift))
        q = ph + math.pi * (0.5 + side)
        l2 = 0.5 + 0.5 * math.sin(q)
        hands.append((sh[0] + 48 + 4 * l2, sh[1] + 30 - 64 * l2))
    J = dict(hip=hip, sh=sh, head=head)
    limbs(J, hip, sh, feet, hands, [(1, 0)] * 2, [(-1, .5)] * 2)
    return J

def pose_sit(t, slump):
    br = 1.6 * math.sin(2 * math.pi * 0.4 * t)
    hip = (-24, -16)
    sh = (-8 + 8 * slump, -74 + 7 * slump + br)
    head = (sh[0] + 13 + 9 * slump, sh[1] - 31 + 11 * slump)
    feet = [(30, -3), (50, -3)]
    J = dict(hip=hip, sh=sh, head=head)
    ks = [ik(hip, feet[s], LEG, LEG, (0, -1))[0] for s in (0, 1)]
    hands = [(ks[0][0] + 8, ks[0][1] - 6), (ks[1][0] + 8, ks[1][1] - 6)]
    limbs(J, hip, sh, feet, hands, [(0.3, -1)] * 2, [(-.3, 1)] * 2)
    return J

def pose_cheer(t):
    b = math.sin(2 * math.pi * 1.5 * t)
    hip = (0, -116 + 4 * b)
    sh = (0, hip[1] - 76)
    head = (0, sh[1] - 38 + 1.5 * b)
    w = 5 * math.sin(2 * math.pi * 1.5 * t + 1)
    feet = [(-22, -2), (22, -2)]
    hands = [(sh[0] - 56 - w, sh[1] - 86), (sh[0] + 56 + w, sh[1] - 86)]
    J = dict(hip=hip, sh=sh, head=head)
    limbs(J, hip, sh, feet, hands, [(-1, 0), (1, 0)], [(-1, 0), (1, 0)])
    return J

KEYS = ["hip", "sh", "head", "kL", "fL", "kR", "fR", "eL", "hL", "eR", "hR"]
TILT = math.radians(13)
SC = 1.28   # character scale

def joints_world(c, st, t):
    if SCENE == "barbell":
        return lift_geom(c, st, t)[0]
    if SCENE == "run":
        return run_joints(c, st, t)
    if SCENE == "swim":
        return swim_joints(c, st, t)
    if SCENE == "boulder":
        return boulder_joints(c, st, t)
    if SCENE == "bar":
        return bar_joints(c, st, t)
    ws, wh = st["ws"], st["wh"]
    wc = max(0.0, 1 - ws - wh)
    acc = {k: [0.0, 0.0] for k in KEYS}
    for w, fn in ((wc, lambda: pose_climb(st["ph"], st["fat"])),
                  (ws, lambda: pose_sit(t, st["slump"])),
                  (wh, lambda: pose_cheer(t))):
        if w <= 1e-4:
            continue
        J = fn()
        for k in KEYS:
            acc[k][0] += J[k][0] * w
            acc[k][1] += J[k][1] * w
    f = st["m"] / 1000.0
    ax = CX[c] - 150 + 220 * f - 22 * SC + 30 * ws
    ay = 1760 - 830 * f
    tilt = TILT * (1 - 0.5 * ws) * (1 - wh)
    ct, sn = math.cos(tilt), math.sin(tilt)
    out = {}
    for k in KEYS:
        x, y = acc[k][0] * SC, acc[k][1] * SC
        out[k] = (ax + x * ct - y * sn, ay + x * sn + y * ct)
    return out


# ---------------------------------------------------------------- bar scene (pull-up bar)
BAR_Y, FLOOR = 1000, 1700
SC_BAR = SC if "SC" in globals() else 1.28
_BAR_RANGES = {0: [(0, 4.5)] + [(4.5, 4.5)] * 3,
               1: [(0, 12), (12, 90), (90, 300), (300, 600)],
               2: [(0, 12), (12, 300), (300, 1800), (1800, 3600)]}
BAR_RELEASE, BAR_G = 4.5, 3800.0

def hang_local(pu, trem, sag, t, c):
    """pose relative to the bar (hands at y=0), design units before scaling"""
    shy = 92 * (1 - 0.65 * pu) + 1.2 * math.sin(2 * math.pi * 0.4 * t + c)
    tx = trem * 0.6 * math.sin(2 * math.pi * 8.5 * t + c)
    ty = trem * 0.6 * math.sin(2 * math.pi * 7.3 * t + 2 * c)
    sh = (tx * 0.5, shy + ty)
    head = (sh[0], sh[1] - 34 - 26 * pu)
    hip = (sh[0] * 0.6, sh[1] + 74)
    hands = [(-17, 0), (17, 0)]
    feet = [(-9 - 3 * sag, hip[1] + 112 - 24 * sag), (9 + 3 * sag, hip[1] + 112 - 24 * sag)]
    J = dict(hip=hip, sh=sh, head=head)
    limbs(J, hip, sh, feet, hands, [(-1, .15), (1, .15)], [(-1, .6), (1, .6)])
    return J

_FOOT0 = max(hang_local(0.1, 0, 0, 0, 0)["fL"][1], hang_local(0.1, 0, 0, 0, 0)["fR"][1])
BAR_DMAX = FLOOR - (BAR_Y + SC_BAR * _FOOT0)

def bar_state(c, di, u, dur):
    ws = wh = 0.0
    dy = 0.0
    pu = trem = sag = slump = sway = 0.0
    m0, m1 = _BAR_RANGES[c][di]
    if c == 0:
        m = min(u, 4.5) if di == 0 else 4.5
        if di == 0:
            pu = 0.1 * (1 - smooth((u - 2.0) / 2.5))
            trem = 0.8 + 3.0 * smooth((u - 2.5) / 2.0)
            tau = max(0.0, u - BAR_RELEASE)
            dy = min(0.5 * BAR_G * tau * tau, BAR_DMAX)
            if tau > 0:
                trem = 0
            ws = smooth((u - (BAR_RELEASE + 0.55)) / 0.7)
        else:
            ws, dy, slump = 1.0, BAR_DMAX, [0, .3, .7, 1.0][di]
    elif c == 1:
        m = m0 + (m1 - m0) * u / dur
        pu = [0.12, 0.08, 0.04, 0.0][di]
        trem = [1.0, 1.8, 2.6, 3.6][di]
        sag = [0.0, 0.3, 0.6, 1.0][di]
        sway = 0.02
    else:
        m = m0 + (m1 - m0) * u / dur
        pu = [0.1, 0.2, 0.3, 0.4][di]
        trem = 0.5
        sway = 0.012
        if di == 3:
            wh = smooth((u - 6.0) / 0.8)
            pu += 0.55 * wh
    return dict(m=m, ws=ws, wh=wh, dy=dy, pu=pu, trem=trem, sag=sag, slump=slump, sway=sway, cad=0.0)

def bar_joints(c, st, t):
    cx = CX[c]
    L = hang_local(st["pu"], st["trem"], st["sag"], t, c)
    ang = st["sway"] * math.sin(2 * math.pi * 0.35 * t + c)
    ca, sa = math.cos(ang), math.sin(ang)
    hang = {k: (cx + SC_BAR * (x * ca - y * sa), BAR_Y + st["dy"] + SC_BAR * (x * sa + y * ca))
            for k, (x, y) in L.items()}
    ws = st["ws"]
    if ws <= 1e-4:
        return hang
    sit = pose_sit(t, st["slump"])
    sit = {k: (cx - 10 + SC_BAR * x, FLOOR + SC_BAR * y) for k, (x, y) in sit.items()}
    return {k: (hang[k][0] * (1 - ws) + sit[k][0] * ws, hang[k][1] * (1 - ws) + sit[k][1] * ws) for k in KEYS}



# ---------------------------------------------------------------- boulder scene (push a boulder uphill)
# the camera follows the boulder: the hill scrolls under it. Doubt loses it, Hope stalls, Rage tops the crest.
A_ANG = math.radians(24)
COSA, SINA, TANA = math.cos(A_ANG), math.sin(A_ANG), math.tan(A_ANG)
PXM = 0.62                  # screen px of slope per metre
LP = 1000 * PXM             # slope length to the crest
BR = 95                     # boulder radius
BSC = 1.15                  # character scale in this scene
CONTACT = (75, 1150)        # boulder contact point, x relative to lane centre
TICK = 60
_B_RANGES = {1: [(0, 90), (90, 230), (230, 380), (380, 520)],
             2: [(0, 150), (150, 420), (420, 720), (720, 1000)]}
DOUBT_MAX, DOUBT_LOSE = 40.0, 3.4

def b_fwd(c, di, u, dur):
    u = min(max(u, 0.0), dur)
    if c == 0:
        return DOUBT_MAX * smooth(u / 3.0) if di == 0 else DOUBT_MAX
    m0, m1 = _B_RANGES[c][di]
    if c == 1:
        return m0 + (m1 - m0) * prof(u / dur, 0.1 if di == 0 else 0, 0.4 if di == 3 else 0)
    if di == 3:
        return m0 + (m1 - m0) * prof(u / SUMMIT_T, 0, 0.35)
    return m0 + (m1 - m0) * prof(u / dur, 0.08 if di == 0 else 0, 0)

def boulder_state(c, di, u, dur):
    m = b_fwd(c, di, u, dur)
    s, ws, wh, bx, nb = m, 0.0, 0.0, 0.0, 0.0
    fat = [0, .3, .6, 1.0][di] if c == 1 else 0.0
    slump = [0, .3, .7, 1.0][di] if c == 0 else 0.0
    if c == 0:
        if di == 0:
            tau = u - DOUBT_LOSE
            if tau > 0:
                s = DOUBT_MAX * (1 - min(1.0, tau / 0.9) ** 2)
                ws = smooth((tau - 0.3) / 0.8)
        else:
            s, ws = 0.0, 1.0
    if c == 2 and di == 3:
        tau = u - SUMMIT_T
        if tau > 0:
            bx = 600 * tau * tau
            nb = smooth(tau / 0.5)
        wh = smooth((u - SUMMIT_T - 0.6) / 0.9)
    sp = (b_fwd(c, di, u + .05, dur) - b_fwd(c, di, u - .05, dur)) / .1 * PXM
    cad = (0.5 + 0.03 * sp) * (1 - 0.3 * fat) * (1 - ws) * (1 - wh) if sp > 0.3 else 0.5 * (1 - ws) * (1 - wh)
    return dict(m=m, s=s, ws=ws, wh=wh, bx=bx, nb=nb, fat=fat, slump=slump, cad=cad)

def b_surf_y(cx, sp, x):
    cxp, cyp = cx + CONTACT[0], CONTACT[1]
    c0x, c0y = cxp - sp * COSA, cyp + sp * SINA
    c1x, c1y = cxp + (LP - sp) * COSA, cyp - (LP - sp) * SINA
    if x <= c0x:
        return c0y
    if x >= c1x:
        return c1y
    return cyp - (x - cxp) * TANA

def ball_center(cx, st):
    nb = st["nb"]
    nx, ny = -SINA * (1 - nb), -COSA * (1 - nb) - nb
    return (cx + CONTACT[0] + nx * BR + st["bx"], CONTACT[1] + ny * BR)

def boulder_joints(c, st, t):
    cx = CX[c]
    sp = st["s"] * PXM
    ws, wh, fat = st["ws"], st["wh"], st["fat"]
    ctr = ball_center(cx, st)
    ctr = (ctr[0] - st["bx"] * (1 if c == 2 else 0), ctr[1]) if c == 2 else ctr
    T = (ctr[0] - 0.7 * BR, ctr[1] - 0.7 * BR)
    ph = st["ph"]
    hipx = T[0] - 98
    bob = 3 * math.sin(2 * ph) * (1 + fat)
    hip = (hipx, b_surf_y(cx, sp, hipx) - 100 + bob + 6 * fat)
    sh = (hip[0] + 26 + 8 * fat, hip[1] - 78 + 4 * fat)
    head = (sh[0] + 9, sh[1] - 44 + 5 * fat)
    feet = []
    for side in (0, 1):
        p = ph + math.pi * side
        fx = hip[0] + 12 - 30 * math.cos(p)
        feet.append((fx, b_surf_y(cx, sp, fx) - 20 * max(0, math.sin(p))))
    hands = [(T[0], T[1] - 12), (T[0] + 6, T[1] + 14)]
    push = dict(hip=hip, sh=sh, head=head)
    for side in (0, 1):
        k, f = ik(hip, feet[side], LEG * BSC, LEG * BSC, (1, -.2))
        e, h = ik(sh, hands[side], ARM * BSC, ARM * BSC, (-.3, 1))
        n = "LR"[side]
        push["k" + n], push["f" + n], push["e" + n], push["h" + n] = k, f, e, h
    pw = max(0.0, 1 - ws - wh)
    acc = {k: [push[k][0] * pw, push[k][1] * pw] for k in KEYS}
    for w, fn, ax in ((ws, lambda: pose_sit(t, st["slump"]), cx - 120),
                      (wh, lambda: pose_cheer(t), cx + 115)):
        if w <= 1e-4:
            continue
        L = fn()
        ay = b_surf_y(cx, sp, ax)
        for k in KEYS:
            acc[k][0] += (ax + BSC * L[k][0]) * w
            acc[k][1] += (ay + BSC * L[k][1]) * w
    return {k: tuple(v) for k, v in acc.items()}

_FADE = {}
def lane_fade(c):
    if c not in _FADE:
        xd = (CX[c] - CROP_X) + (np.arange(PW) + .5) / S
        yd = CROP_Y + (np.arange(PH_) + .5) / S
        fx = np.clip((178 - np.abs(xd - CX[c])) / 60, 0, 1)
        fy = np.clip((1600 - yd) / 300, 0, 1)
        _FADE[c] = (fy[:, None] * fx[None, :]).astype(np.float32)
    return _FADE[c]

def paste_color(arr, mask, c, color, light, over=1.0):
    cx = CX[c]
    x0 = int(round((cx - CROP_X) * S)); y0 = int(round(CROP_Y * S))
    xa, ya = max(x0, 0), max(y0, 0)
    xb, yb = min(x0 + PW, W), min(y0 + PH_, H)
    if xa >= xb or ya >= yb:
        return
    sub = mask[ya - y0:yb - y0, xa - x0:xb - x0][..., None] * over
    col = np.array(color, np.float32) * VIGA[ya:yb, xa:xb] + LIGHTV[ya:yb, xa:xb] * light
    reg = arr[ya:yb, xa:xb]
    reg *= (1 - sub)
    reg += sub * col

def draw_terrain_ball(arr, c, st):
    cx = CX[c]
    sp = st["s"] * PXM
    ox, oy = cx - CROP_X, CROP_Y
    P = lambda x, y: ((x - ox) * K, (y - oy) * K)
    size = (PW * SS, PH_ * SS)
    fill, edge, tick = (Image.new("L", size, 0) for _ in range(3))
    fd, ed, td = ImageDraw.Draw(fill), ImageDraw.Draw(edge), ImageDraw.Draw(tick)
    c0x = cx + CONTACT[0] - sp * COSA
    c1x = cx + CONTACT[0] + (LP - sp) * COSA
    xs = sorted({cx - 200, cx + 200} | {x for x in (c0x, c1x) if cx - 200 < x < cx + 200})
    poly = [(x, b_surf_y(cx, sp, x)) for x in xs]
    fd.polygon([P(*p) for p in poly] + [P(cx + 200, 1840), P(cx - 200, 1840)], fill=255)
    ed.line([P(*p) for p in poly], fill=255, width=int(8 * K), joint="curve")
    k0 = int(math.floor((sp - 260) / TICK)); k1 = int(math.ceil((sp + 260) / TICK))
    for k in range(k0, k1 + 1):
        pos = k * TICK
        if pos < 0 or pos > LP:
            continue
        x = cx + CONTACT[0] + (pos - sp) * COSA
        y = CONTACT[1] - (pos - sp) * SINA
        td.line([P(x, y), P(x + SINA * 20, y + COSA * 20)], fill=255, width=int(5 * K))
    fade = lane_fade(c)
    ds = lambda im: np.asarray(im.resize((PW, PH_), Image.BOX), np.float32) / 255 * fade
    paste_color(arr, ds(fill), c, (20, 20, 25), 0.9)
    paste_color(arr, ds(tick), c, (80, 76, 72), 0.9)
    paste_color(arr, ds(edge), c, (84, 80, 76), 0.9)
    # boulder
    ctr = ball_center(cx, st)
    roll = (st["s"] * PXM + st["bx"]) / BR
    bf, br_, bc = (Image.new("L", size, 0) for _ in range(3))
    cp = P(*ctr)
    r = BR * K
    ImageDraw.Draw(bf).ellipse([cp[0] - r, cp[1] - r, cp[0] + r, cp[1] + r], fill=255)
    ImageDraw.Draw(br_).ellipse([cp[0] - r, cp[1] - r, cp[0] + r, cp[1] + r], outline=255, width=int(6 * K))
    cd = ImageDraw.Draw(bc)
    for a0 in (0.0, 2.1, 4.2):
        a = roll + a0
        p1 = (cp[0] + math.cos(a) * 0.2 * r, cp[1] + math.sin(a) * 0.2 * r)
        p2 = (cp[0] + math.cos(a) * 0.62 * r, cp[1] + math.sin(a) * 0.62 * r)
        p3 = (cp[0] + math.cos(a + .35) * 0.88 * r, cp[1] + math.sin(a + .35) * 0.88 * r)
        p4 = (cp[0] + math.cos(a - .4) * 0.85 * r, cp[1] + math.sin(a - .4) * 0.85 * r)
        w = int(5 * K)
        cd.line([p1, p2, p3], fill=255, width=w)
        cd.line([p2, p4], fill=255, width=w)
    ds2 = lambda im: np.asarray(im.resize((PW, PH_), Image.BOX), np.float32) / 255
    paste_color(arr, ds2(bf), c, (66, 63, 60), 0.7)
    paste_color(arr, ds2(bc) * ds2(bf), c, (26, 24, 24), 0.0)
    paste_color(arr, ds2(br_), c, (178, 172, 162), 0.9)



# ---------------------------------------------------------------- swim scene (swim across an ocean)
# the camera follows the swimmer; waves, the starting shore and the far coast scroll past.
WY, LAND_Y, BOTTOM_Y = 1150, 1105, 1470
PXK = 100.0                 # screen px per km
LPK = 10 * PXK              # ocean width in px (10 km)
SWSC = 0.95
_S_RANGES = {1: [(0, 1.2), (1.2, 3.0), (3.0, 4.6), (4.6, 6.2)],
             2: [(0, 2.0), (2.0, 4.6), (4.6, 7.6), (7.6, 10.0)]}
FEAR_MAX, FEAR_T = 0.3, 3.0

def s_fwd(c, di, u, dur):
    u = min(max(u, 0.0), dur)
    if c == 0:
        return FEAR_MAX * smooth(u / 2.8) if di == 0 else FEAR_MAX
    m0, m1 = _S_RANGES[c][di]
    if c == 1:
        return m0 + (m1 - m0) * prof(u / dur, 0.1 if di == 0 else 0, 0.4 if di == 3 else 0)
    if di == 3:
        return m0 + (m1 - m0) * prof(u / SUMMIT_T, 0, 0.35)
    return m0 + (m1 - m0) * prof(u / dur, 0.08 if di == 0 else 0, 0)

def swim_state(c, di, u, dur):
    m = s_fwd(c, di, u, dur)
    ws = wh = wp = dy = 0.0
    bub = 0.0
    fat = [0, .3, .6, 1.0][di] if c == 1 else 0.0
    slump = [0, .3, .7, 1.0][di] if c == 0 else 0.0
    if c == 0:
        if di == 0:
            wp = smooth((u - 2.4) / 0.5)
            tau = u - FEAR_T
            if tau > 0:
                dy = (BOTTOM_Y - WY - 35) * smooth(tau / 2.2)
                ws = smooth((tau - 1.0) / 1.2)
                bub = smooth((tau - 0.4) / 0.4)
        else:
            ws, dy, bub = 1.0, BOTTOM_Y - WY - 35, 1.0
    if c == 2 and di == 3:
        wh = smooth((u - SUMMIT_T) / 1.0)
    sp = (s_fwd(c, di, u + .05, dur) - s_fwd(c, di, u - .05, dur)) / .1 * PXK
    cad = (0.75 + 0.012 * sp) * (1 - 0.35 * fat) * (1 - ws) * (1 - wh) if sp > 0.3 else 0.7 * (1 - ws) * (1 - wh)
    if wp > 0:
        cad = max(cad, 1.6 * wp * (1 - ws))
    return dict(m=m, s=m, ws=ws, wh=wh, wp=wp, dy=dy, bub=bub, fat=fat, slump=slump, cad=cad)

def wave_y(x, t, sp):
    return WY + 5 * np.sin((x - sp) * 0.045 + t * 1.4) + 2.5 * np.sin((x - sp) * 0.11 + 1 + t * 2.1)

def swim_joints(c, st, t):
    cx = CX[c]
    sx = cx - 10
    sp = st["s"] * PXK
    ay = float(wave_y(sx, t, sp))
    ph, fat, wp = st["ph"], st["fat"], st["wp"]
    S = (0, -4 + 1.5 * math.sin(2 * ph) + 3 * fat)
    head = (S[0] + 38, S[1] - 24 + 5 * fat)
    hip = (-68, 8 + 3 * fat)
    feet, hands, kp, ep = [], [], [], []
    for side in (0, 1):
        feet.append((hip[0] - 108, hip[1] + 4 + 20 * math.sin(3 * ph + side * math.pi)))
        th = ph + side * math.pi
        r = 92 if math.sin(th) < 0 else 78
        h = (S[0] + r * math.cos(th), S[1] + r * math.sin(th))
        hp = (S[0] + (-34 if side == 0 else 40), S[1] - 90 + 26 * math.sin(14 * t + side * 2))
        hands.append((h[0] * (1 - wp) + hp[0] * wp, h[1] * (1 - wp) + hp[1] * wp))
        kp.append((0, -1))
        ep.append((-.3, -1) if math.sin(th) < 0 or wp > 0.5 else (-.5, .6))
    J = dict(hip=hip, sh=S, head=head)
    limbs(J, hip, S, feet, hands, kp, ep)
    ws, wh = st["ws"], st["wh"]
    sw = {k: (sx + SWSC * x, ay + st["dy"] + SWSC * y) for k, (x, y) in J.items()}
    pw = max(0.0, 1 - ws - wh)
    acc = {k: [sw[k][0] * pw, sw[k][1] * pw] for k in KEYS}
    for w, fn, ax, ayy in ((ws, lambda: pose_sit(t, st["slump"]), sx, BOTTOM_Y),
                           (wh, lambda: pose_cheer(t), sx + 110, LAND_Y)):
        if w <= 1e-4:
            continue
        L = fn()
        for k in KEYS:
            acc[k][0] += (ax + 1.15 * L[k][0]) * w
            acc[k][1] += (ayy + 1.15 * L[k][1]) * w
    return {k: tuple(v) for k, v in acc.items()}

_SFADE, _SM = {}, {}
def swim_fade(c):
    if c not in _SFADE:
        xd = (CX[c] - CROP_X) + (np.arange(PW) + .5) / S
        yd = CROP_Y + (np.arange(PH_) + .5) / S
        fx = np.clip((178 - np.abs(xd - CX[c])) / 60, 0, 1)
        fy = np.clip((1720 - yd) / 260, 0, 1)
        _SFADE[c] = (fy[:, None] * fx[None, :]).astype(np.float32)
    return _SFADE[c]

def draw_swim_bg(arr, c, st, t):
    cx = CX[c]
    sx, sp = cx - 10, st["s"] * PXK
    x0 = int(round((cx - CROP_X) * S)); y0 = int(round(CROP_Y * S))
    xa, ya = max(x0, 0), max(y0, 0)
    xb, yb = min(x0 + PW, W), min(y0 + PH_, H)
    if xa >= xb or ya >= yb:
        _SM[c] = None
        return
    xd = (np.arange(xa, xb) + .5) / S
    yd = ((np.arange(ya, yb) + .5) / S)[:, None]
    wave = wave_y(xd, t, sp)[None, :]
    fade = swim_fade(c)[ya - y0:yb - y0, xa - x0:xb - x0]
    shore_x, far_x = sx - 90 - sp, sx + LPK - sp
    land = np.maximum(np.clip((shore_x - xd) / 3 + .5, 0, 1), np.clip((xd - far_x) / 3 + .5, 0, 1))[None, :]
    wm = np.clip((yd - wave) / 2 + .5, 0, 1) * (1 - land)
    lm = land * np.clip((yd - LAND_Y) / 3 + .5, 0, 1)
    vig, lig = VIGA[ya:yb, xa:xb], LIGHTV[ya:yb, xa:xb]
    reg = arr[ya:yb, xa:xb]
    wcol = np.array((12, 22, 34), np.float32) * vig + lig * 0.5
    lcol = np.array((24, 24, 28), np.float32) * vig + lig * 0.8
    a = (wm * fade)[..., None]; reg *= (1 - a); reg += a * wcol
    a = (lm * fade)[..., None]; reg *= (1 - a); reg += a * lcol
    # drifting foam dashes
    for k in range(8):
        wx = k * 71 + (k * 37) % 53
        dx = cx - 170 + ((wx - sp) % 340)
        dyy = WY + 26 + (k * 47) % 200
        m = (np.abs(xd - dx - 14) < 14)[None, :] * (np.abs(yd - dyy) < 1.6) * wm * fade
        reg += m[..., None] * np.array((70, 90, 112), np.float32) * 0.5
    _SM[c] = (xa, ya, xb, yb, xd, yd, wave, wm, fade, vig)

def draw_swim_fg(arr, c, st, t):
    sm = _SM.get(c)
    if sm is None:
        return
    xa, ya, xb, yb, xd, yd, wave, wm, fade, vig = sm
    reg = arr[ya:yb, xa:xb]
    a = (wm * fade * 0.5)[..., None]          # submerged parts look dimmer
    reg *= (1 - a); reg += a * np.array((8, 14, 24), np.float32)
    line = np.clip(1 - np.abs(yd - wave) / 2.6, 0, 1) * (wm > 0.01) * fade
    reg += line[..., None] * np.array((110, 130, 150), np.float32) * 0.8
    if c == 0 and st["bub"] > 0:               # bubbles rising from the sunk swimmer
        sx = CX[0] - 10
        for j in range(6):
            fr = ((t + j * 0.43) % 2.6) / 2.6
            by = BOTTOM_Y - 90 - fr * (BOTTOM_Y - 90 - WY)
            bxx = sx + 16 * math.sin(t * 2 + j) + (j - 2.5) * 6
            r = (4 + j % 3 * 2)
            g = np.exp(-(((xd - bxx) ** 2)[None, :] + (yd - by) ** 2) / (2 * (r * .7) ** 2))
            reg += (g * fade * 0.55 * st["bub"] * (1 - fr * .6))[..., None] * np.array((150, 175, 200), np.float32)



# ---------------------------------------------------------------- run scene (running laps on a track)
GY, SCR = 1330, 1.2
_R_RANGES = {1: [(0, 3), (3, 15), (15, 45), (45, 100)],
             2: [(0, 5), (5, 40), (40, 130), (130, 365)]}
RUN_CAD = {1: [1.4, 1.3, 1.1, 0.9], 2: [1.6, 1.8, 2.0, 2.2]}
LAZY_STOP = 4.6

def run_state(c, di, u, dur):
    ws = 0.0
    fat = [0, .3, .6, 1.0][di] if c == 1 else 0.0
    drv = [0, .3, .6, 1.0][di] if c == 2 else 0.0
    slump = 0.0
    if c == 0:
        if di == 0:
            slow = 1 - smooth((u - 1.5) / 3.0)
            cad = 1.2 * max(slow, 0.3)
            ws = smooth((u - LAZY_STOP) / 1.2)
            cad *= (1 - ws)
            m = 1.9 * smooth(u / LAZY_STOP)
        else:
            cad, ws, m, slump = 0.0, 1.0, 1.9, [0, .3, .7, 1.0][di]
    else:
        m0, m1 = _R_RANGES[c][di]
        m = m0 + (m1 - m0) * u / dur
        cad = RUN_CAD[c][di]
    return dict(m=m, ws=ws, wh=0.0, fat=fat, drv=drv, slump=slump, cad=cad, vel=200 * cad)

def run_pose(ph, fat, drv):
    hip = (0, -104 + 6 * math.cos(2 * ph))
    sh = (hip[0] + 10 + drv * 14 + fat * 8, hip[1] - 70 + fat * 6)
    head = (sh[0] + 9, sh[1] - 36 + fat * 5)
    feet, hands = [], []
    for side in (0, 1):
        p = ph + side * math.pi
        feet.append((46 * math.cos(p), -(48 + 14 * drv) * max(0, -math.sin(p))))
        q = p + math.pi
        hands.append((sh[0] + 40 * math.cos(q) + 10, sh[1] + 40 + 18 * math.sin(q)))
    J = dict(hip=hip, sh=sh, head=head)
    limbs(J, hip, sh, feet, hands, [(1, -.1)] * 2, [(-1, .3)] * 2)
    return J

def run_joints(c, st, t):
    cx = CX[c]
    ws = st["ws"]
    out = {}
    run = run_pose(st["ph"], st["fat"], st["drv"])
    sit = pose_sit(t, st["slump"]) if ws > 1e-4 else None
    for k in KEYS:
        x, y = run[k]
        X, Y = cx + SCR * x, GY + SCR * y
        if sit is not None:
            sx_, sy_ = cx - 10 + SCR * sit[k][0], GY + SCR * sit[k][1]
            X, Y = X * (1 - ws) + sx_ * ws, Y * (1 - ws) + sy_ * ws
        out[k] = (X, Y)
    return out

def draw_run_bg(arr, c, st, ticks=True):
    cx, sc = CX[c], st["sc"]
    x0 = int(round((cx - CROP_X) * S)); y0 = int(round(CROP_Y * S))
    xa, ya = max(x0, 0), max(y0, 0)
    xb, yb = min(x0 + PW, W), min(y0 + PH_, H)
    if xa >= xb or ya >= yb:
        return
    xd = (np.arange(xa, xb) + .5) / S
    yd = ((np.arange(ya, yb) + .5) / S)[:, None]
    fade = lane_fade(c)[ya - y0:yb - y0, xa - x0:xb - x0]
    vig, lig = VIGA[ya:yb, xa:xb], LIGHTV[ya:yb, xa:xb]
    reg = arr[ya:yb, xa:xb]
    gm = np.clip((yd - GY) / 2 + .5, 0, 1) * np.ones_like(xd)[None, :]
    col = np.array((22, 22, 26), np.float32) * vig + lig * 0.9
    a = (gm * fade)[..., None]; reg *= (1 - a); reg += a * col
    line = np.clip(1 - np.abs(yd - GY) / 3.5, 0, 1) * np.ones_like(xd)[None, :] * fade
    reg += line[..., None] * np.array((84, 80, 76), np.float32) * 0.9
    if not ticks:
        return
    # ticks every 60 px, lap stripe every 400 px (scroll with the runner)
    base_tick = int(math.floor((sc - 200) / 60))
    for k in range(base_tick, base_tick + 10):
        tx = cx + k * 60 - sc
        m = (np.abs(xd - tx) < 1.6)[None, :] * ((yd > GY + 8) & (yd < GY + 26)) * fade
        reg += m[..., None] * np.array((84, 80, 76), np.float32) * 0.6
    base_lap = int(math.floor((sc - 200) / 400))
    for k in range(base_lap, base_lap + 3):
        tx = cx + k * 400 - sc
        m = (np.abs(xd - tx) < 5)[None, :] * ((yd > GY + 4) & (yd < GY + 160)) * fade
        reg += m[..., None] * np.array((150, 146, 138), np.float32) * 0.7



# ---------------------------------------------------------------- barbell scene (deadlift reps, the bar gets heavier)
LGY, SCL = 1420, 1.5
_L_RANGES = {1: [(0, 50), (50, 90), (90, 130), (130, 180)],
             2: [(0, 60), (60, 150), (150, 260), (260, 400)]}
LIFT_CAD = {1: [0.6, 0.52, 0.45, 0.38], 2: [0.55, 0.5, 0.46, 0.42]}
WISH_STOP, OVERHEAD_T = 4.8, 6.2

def lift_state(c, di, u, dur):
    ws = wh = 0.0
    amp, slump = 1.0, 0.0
    fat = [0, .3, .6, 1.0][di] if c == 1 else 0.0
    if c == 0:
        if di == 0:
            k = smooth(u / WISH_STOP)
            m, amp = 20 * k, 1 - 0.65 * k
            cad = 0.45 * (1 - smooth((u - WISH_STOP + 0.3) / 0.6))
            ws = smooth((u - WISH_STOP) / 1.2)
        else:
            m, cad, ws, slump = 20.0, 0.0, 1.0, [0, .3, .7, 1.0][di]
            amp = 0.0
    else:
        m0, m1 = _L_RANGES[c][di]
        m = m0 + (m1 - m0) * u / dur
        cad = LIFT_CAD[c][di]
        if c == 2 and di == 3:
            wh = smooth((u - OVERHEAD_T) / 0.8)
    return dict(m=m, ws=ws, wh=wh, amp=amp, fat=fat, slump=slump, cad=cad)

def lift_geom(c, st, t):
    cx = CX[c]
    ox = cx - 20
    r_w = 42 + 0.19 * st["m"]
    r = r_w / SCL
    ws, wh, fat = st["ws"], st["wh"], st["fat"]
    rho = st["amp"] * (0.5 - 0.5 * math.cos(st["ph"]))
    rho = rho + (1 - rho) * wh
    lerp = lambda a, b: (a[0] + (b[0] - a[0]) * rho, a[1] + (b[1] - a[1]) * rho)
    sh_b = (12, -r - 88); hip_b = (sh_b[0] - 48, sh_b[1] + 56); bar_b = (24, -r)
    sh_t = (-3, -182); hip_t = (-3, -110); bar_t = (11, -90)
    sh, hip, bar = lerp(sh_b, sh_t), lerp(hip_b, hip_t), lerp(bar_b, bar_t)
    sh = (sh[0], sh[1] + 5 * fat)
    bar = (bar[0] * (1 - wh) + (sh_t[0] + 2) * wh, bar[1] * (1 - wh) + (sh_t[1] - 94) * wh)
    dx, dy = sh[0] - hip[0], sh[1] - hip[1]
    n = math.hypot(dx, dy) or 1
    head = (sh[0] + dx / n * 40, sh[1] + dy / n * 40)
    feet = [(-12, 0), (14, 0)]
    hands = [(bar[0] - 3, bar[1]), (bar[0] + 3, bar[1])]
    J = dict(hip=hip, sh=sh, head=head)
    limbs(J, hip, sh, feet, hands, [(1, 0)] * 2, [(-1, .4)] * 2)
    world = {k: (ox + SCL * x, LGY + SCL * y) for k, (x, y) in J.items()}
    if ws > 1e-4:
        sit = pose_sit(t, st["slump"])
        sw = {k: (cx - 80 + SCL * sit[k][0], LGY + SCL * sit[k][1]) for k in KEYS}
        world = {k: (world[k][0] * (1 - ws) + sw[k][0] * ws, world[k][1] * (1 - ws) + sw[k][1] * ws) for k in KEYS}
    bar_w = (ox + SCL * bar[0], LGY + SCL * bar[1])
    return world, bar_w, r_w

def draw_lift_bg(arr, c, st, t):
    stg = dict(sc=0.0)
    global GY
    old, GY = GY, LGY
    draw_run_bg(arr, c, stg, ticks=False)
    GY = old
    _, bar_w, r_w = lift_geom(c, st, t)
    cx = CX[c]
    ox, oy = cx - CROP_X, CROP_Y
    P = lambda x, y: ((x - ox) * K, (y - oy) * K)
    size = (PW * SS, PH_ * SS)
    bf, br_, bh = (Image.new("L", size, 0) for _ in range(3))
    cp = P(*bar_w)
    def disc(im, rad, **kw):
        q = rad * K
        ImageDraw.Draw(im).ellipse([cp[0] - q, cp[1] - q, cp[0] + q, cp[1] + q], **kw)
    disc(bf, r_w, fill=255)
    disc(br_, r_w, outline=255, width=int(6 * K))
    disc(br_, r_w * 0.62, outline=150, width=int(3 * K))
    disc(bh, max(9, r_w * 0.16), fill=255)
    ds = lambda im: np.asarray(im.resize((PW, PH_), Image.BOX), np.float32) / 255
    paste_color(arr, ds(bf), c, (58, 56, 54), 0.6)
    paste_color(arr, ds(br_), c, (176, 170, 160), 0.9)
    paste_color(arr, ds(bh), c, (150, 146, 138), 0.9)

# pre-pass: climbing phase must be integrated over time
STATE = [None] * NF
phase = [0.0, 1.3, 2.6]
scroll = [0.0, 0.0, 0.0]
for i in range(NF):
    t = i / FPS
    d = day_at(t)
    if d is None:
        continue
    di, u, dur = d
    row = []
    for c in range(3):
        s = char_state(c, di, u, dur)
        phase[c] += s["cad"] * 2 * math.pi / FPS
        s["ph"] = phase[c]
        scroll[c] += s.get("vel", 0.0) / FPS
        s["sc"] = scroll[c]
        row.append(s)
    STATE[i] = row

# ---------------------------------------------------------------- backgrounds
def make_backgrounds():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    xd, yd = xx / S, yy / S
    base = np.zeros((H, W, 3), np.float32) + np.array([7, 7, 9], np.float32)

    # mountains (supersampled mask)
    m = Image.new("L", (W * 2, H * 2), 0)
    md = ImageDraw.Draw(m)
    e = Image.new("L", (W * 2, H * 2), 0)
    ed = ImageDraw.Draw(e)
    bm = Image.new("L", (W * 2, H * 2), 0)
    bd = ImageDraw.Draw(bm)
    def line(dr, a, b, w):
        pa, pb = (a[0] * S * 2, a[1] * S * 2), (b[0] * S * 2, b[1] * S * 2)
        dr.line([pa, pb], fill=255, width=int(w * S * 2))
        r = w * S
        for p in (pa, pb):
            dr.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=255)
    for cx in CX:
        if SCENE != "mountain":
            if SCENE == "bar" and cx == CX[0]:   # one shared bar, two posts, one floor line
                line(ed, (30, FLOOR), (1050, FLOOR), 8)
                line(ed, (45, FLOOR), (45, BAR_Y), 12)
                line(ed, (1035, FLOOR), (1035, BAR_Y), 12)
                line(bd, (45, BAR_Y), (1035, BAR_Y), 18)
            continue
        pts = [(cx - 150, 1760), (cx + 70, 930), (cx + 140, 1760)]
        sp = [(x * S * 2, y * S * 2) for x, y in pts]
        md.polygon(sp, fill=255)
        ed.line(sp + [sp[0]], fill=255, width=int(8 * S * 2), joint="curve")
        for p in sp:
            r = 4 * S * 2
            ed.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=255)
    m = np.asarray(m.resize((W, H), Image.BOX), np.float32)[..., None] / 255
    e = np.asarray(e.resize((W, H), Image.BOX), np.float32)[..., None] / 255
    scene = base * (1 - m) + np.array([20, 20, 25], np.float32) * m
    scene = scene * (1 - e) + np.array([84, 80, 76], np.float32) * e
    b = np.asarray(bm.resize((W, H), Image.BOX), np.float32)[..., None] / 255
    scene = scene * (1 - b) + np.array([170, 166, 158], np.float32) * b

    # warm spotlights from below
    light = np.zeros((H, W, 3), np.float32)
    for cx in CX:
        g = np.exp(-(((xd - cx) ** 2) / (2 * 210 ** 2) + ((yd - 1980) ** 2) / (2 * 760 ** 2)))
        light += g[..., None] * np.array([255, 150, 60], np.float32) * 0.42
    scene = scene + light * ((0.55 + 0.45 * m) if SCENE != "bar" else 0.8)

    vr = np.sqrt(((xd - 540) / 540) ** 2 + ((yd - 960) / 960) ** 2)
    vig = np.clip(1.0 - 0.5 * vr ** 2, 0.25, 1.0)[..., None]
    global LIGHTV, VIGA
    LIGHTV = light * vig
    VIGA = vig
    plain = base * vig
    scene = scene * vig
    if SCENE in ("boulder", "swim", "run", "barbell"):
        scene = plain + LIGHTV * 0.3
    return np.clip(scene, 0, 255), np.clip(plain, 0, 255)

BG_SCENE, BG_PLAIN = make_backgrounds()

# dust specks
rng = np.random.default_rng(7)
DUST = [(rng.uniform(0, DW), rng.uniform(0, DH), rng.uniform(-6, 6), -rng.uniform(5, 15),
         rng.uniform(1.4, 3.2), rng.uniform(55, 120), rng.uniform(0, 6.28)) for _ in range(38)]

def add_dust(arr, t):
    for x0, y0, vx, vy, r, b, ph in DUST:
        x = (x0 + vx * t + 12 * math.sin(t * 0.4 + ph)) % DW * S
        y = (y0 + vy * t) % DH * S
        rr = max(1.0, r * S)
        tw = 0.65 + 0.35 * math.sin(t * 1.3 + ph)
        n = int(math.ceil(rr * 2.5))
        xi, yi = int(x), int(y)
        xa, xb, ya, yb = max(xi - n, 0), min(xi + n + 1, W), max(yi - n, 0), min(yi + n + 1, H)
        if xa >= xb or ya >= yb:
            continue
        gx, gy = np.meshgrid(np.arange(xa, xb) - x, np.arange(ya, yb) - y)
        g = np.exp(-(gx ** 2 + gy ** 2) / (2 * (rr * .6) ** 2)) * b * tw
        arr[ya:yb, xa:xb] += g[..., None] * np.array([1.0, .88, .72], np.float32)

# ---------------------------------------------------------------- stickmen
CROP_X, CROP_W, CROP_Y, CROP_H = 240, 480, 450, 1500
PW, PH_ = int(round(CROP_W * S)), int(round(CROP_H * S))

def char_mask(J, cx):
    ox, oy = cx - CROP_X, CROP_Y
    img = Image.new("L", (PW * SS, PH_ * SS), 0)
    d = ImageDraw.Draw(img)
    P = lambda p: ((p[0] - ox) * K, (p[1] - oy) * K)
    lw = 14 * K
    r = lw / 2

    def seg(a, b):
        pa, pb = P(a), P(b)
        d.line([pa, pb], fill=255, width=int(round(lw)))
        for q in (pa, pb):
            d.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=255)
    seg(J["hip"], J["sh"])
    seg(J["sh"], J["head"])
    seg(J["hip"], J["kL"]); seg(J["kL"], J["fL"])
    seg(J["hip"], J["kR"]); seg(J["kR"], J["fR"])
    seg(J["sh"], J["eL"]); seg(J["eL"], J["hL"])
    seg(J["sh"], J["eR"]); seg(J["eR"], J["hR"])
    hc = P(J["head"]); hr = 31 * K
    d.ellipse([hc[0] - hr, hc[1] - hr, hc[0] + hr, hc[1] + hr], fill=255)
    return img.resize((PW, PH_), Image.BOX)

def paste_layer(arr, layer, cx, mode, color=None):
    """layer: float array (PH_,PW) 0..1 ; blends into arr with clipping"""
    x0 = int(round((cx - CROP_X) * S)); y0 = int(round(CROP_Y * S))
    xa, ya = max(x0, 0), max(y0, 0)
    xb, yb = min(x0 + PW, W), min(y0 + PH_, H)
    if xa >= xb or ya >= yb:
        return
    sub = layer[ya - y0:yb - y0, xa - x0:xb - x0][..., None]
    reg = arr[ya:yb, xa:xb]
    if mode == "add":
        reg += sub * np.array(color, np.float32)
    else:
        reg *= (1 - sub)
        reg += sub * np.array(WHITE, np.float32)

def draw_characters(arr, i, t):
    row = STATE[i]
    di = day_at(t)[0]
    gscale = 0.35 + 0.85 * min(t / 39.0, 1.0) + 0.07 * math.sin(2 * math.pi * 0.5 * t)
    gscale += 0.45 * row[2]["wh"]
    for c in range(3):
        if SCENE == "boulder":
            draw_terrain_ball(arr, c, row[c])
        if SCENE == "swim":
            draw_swim_bg(arr, c, row[c], t)
        if SCENE == "run":
            draw_run_bg(arr, c, row[c])
        if SCENE == "barbell":
            draw_lift_bg(arr, c, row[c], t)
        J = joints_world(c, row[c], t)
        small = char_mask(J, CX[c])
        a = np.asarray(small, np.float32) / 255.0
        if c == 2:
            b1 = np.asarray(small.filter(ImageFilter.GaussianBlur(9 * S)), np.float32) / 255
            b2 = np.asarray(small.filter(ImageFilter.GaussianBlur(26 * S)), np.float32) / 255
            glow = np.clip(b1 * 1.5, 0, 1) * 0.8 + np.clip(b2 * 2.6, 0, 1) * 0.65
            paste_layer(arr, np.clip(glow * gscale, 0, 1.6), CX[c], "add", RED)
        paste_layer(arr, a, CX[c], "over")
        if SCENE == "swim":
            draw_swim_fg(arr, c, row[c], t)

# ---------------------------------------------------------------- text
def tc(d, txt, cx, cy, size, fill, alpha=1.0, anchor="mm"):
    col = tuple(int(v * alpha) for v in fill)
    d.text((cx * S, cy * S), txt, font=F(size), fill=col, anchor=anchor)

def fit(txt, size, maxw):
    while F(size).getlength(txt) > maxw * S and size > 20:
        size -= 2
    return size

def draw_hud(d, row, di, u):
    dn = DAYS[di][0]
    pop = 1.0 + 0.14 * (1 - smooth(u / 0.45))
    tc(d, f"DAY {dn}", 540, 165, 165 * pop, WHITE)
    for c in range(3):
        st = row[c]
        col = RED if c == 2 else (235, 235, 235)
        tc(d, WORDS[c], CX[c], 335, fit(WORDS[c], 50, 300), col)
        num = f"{st['m']:.1f}" if UNIT == "km" else str(int(st["m"]))
        frozen = st["ws"]
        ncol = tuple(int(v * (1 - 0.55 * frozen)) for v in WHITE)
        size = 100
        while size > 50 and F(size).getlength(num) + F(size * .42).getlength(" " + UNIT) > 330 * S:
            size -= 4
        fn = F(size)
        total = fn.getlength(num) + F(size * .42).getlength(" " + UNIT)
        x = CX[c] * S - total / 2
        d.text((x, 440 * S), num, font=fn, fill=ncol, anchor="ls")
        d.text((x + fn.getlength(num), 440 * S), " " + UNIT, font=F(size * .42), fill=tuple(int(v * .6) for v in ncol), anchor="ls")

def draw_card(d, c_idx, u, dur):
    t0, t1, l1, l2, thought, red = CARDS[c_idx]
    a = min(1.0, u / 0.35, (dur - u) / 0.35)
    a = smooth(a)
    s1 = fit(l1, 170, 900)
    tc(d, l1, 540, 830, s1, WHITE, a)
    tc(d, l2, 540, 985, 120, (200, 200, 200), a)
    tc(d, thought, 540, 1230, fit(thought, 66, 900), RED if red else (170, 170, 170), a)

def draw_question(img_arr, t):
    u = t - Q0
    a = smooth(u / 0.5)
    pil = Image.fromarray(np.uint8(np.clip(img_arr, 0, 255)))
    d = ImageDraw.Draw(pil)
    size = fit("WHICH ONE", 160, 920)
    tc(d, "WHICH ONE", 540, 810, size, WHITE, a)
    parts = ["ARE ", "YOU", "?"]
    fn = F(size)
    widths = [fn.getlength(p) for p in parts]
    x = 540 * S - sum(widths) / 2
    y = 985 * S
    cols = [WHITE, RED, WHITE]
    # red glow behind YOU
    g = Image.new("L", (W, H), 0)
    ImageDraw.Draw(g).text((x + widths[0], y), parts[1], font=fn, fill=255, anchor="lm")
    gl = np.asarray(g.filter(ImageFilter.GaussianBlur(22 * S)), np.float32) / 255
    pulse = 0.75 + 0.25 * math.sin(2 * math.pi * 0.8 * u)
    out = np.asarray(pil, np.float32)
    out += np.clip(gl * 2.2, 0, 1)[..., None] * np.array(RED, np.float32) * 0.8 * a * pulse
    pil = Image.fromarray(np.uint8(np.clip(out, 0, 255)))
    d = ImageDraw.Draw(pil)
    for p, w, col in zip(parts, widths, cols):
        d.text((x, y), p, font=fn, fill=tuple(int(v * a) for v in col), anchor="lm")
        x += w
    return np.asarray(pil, np.float32)

# ---------------------------------------------------------------- compose
def compose(i):
    t = i / FPS
    d = day_at(t)
    if d is not None:
        di, u, dur = d
        arr = BG_SCENE.copy()
        add_dust(arr, t)
        draw_characters(arr, i, t)
        pil = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
        draw_hud(ImageDraw.Draw(pil), STATE[i], di, u)
        arr = np.asarray(pil, np.float32)
        f = smooth(u / 0.4) * smooth((dur - u) / 0.3)
        return np.uint8(np.clip(arr * f, 0, 255))
    arr = BG_PLAIN.copy()
    add_dust(arr, t)
    if t >= Q0:
        arr = draw_question(arr, t)
        return np.uint8(np.clip(arr, 0, 255))
    for ci, (t0, t1, *_r) in enumerate(CARDS):
        if t0 <= t < t1:
            pil = Image.fromarray(np.uint8(np.clip(arr, 0, 255)))
            draw_card(ImageDraw.Draw(pil), ci, t - t0, t1 - t0)
            return np.asarray(pil)
    return np.uint8(arr)

# ---------------------------------------------------------------- render
os.makedirs("out", exist_ok=True)
OUT_MP4 = f"out/day-{args.day:02d}.mp4"
OUT_JPG = f"out/day-{args.day:02d}-preview.jpg"
SHEET_T = [1.8, 8.0, 12.75, 18.0, 27.0, 35.0, 38.3, 41.5]
SHEET_I = {int(t * FPS): t for t in SHEET_T}
shots = {}
ff = subprocess.Popen(
    ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
     "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17",
     "-preset", "medium", "-movflags", "+faststart", OUT_MP4], stdin=subprocess.PIPE)
for i in range(NF):
    fr = compose(i)
    if i in SHEET_I:
        shots[i] = Image.fromarray(fr).copy()
    ff.stdin.write(fr.tobytes())
    if i % 120 == 0:
        print(f"frame {i}/{NF}", file=sys.stderr, flush=True)
ff.stdin.close()
ff.wait()

# contact sheet: 8 frames, 4 x 2
tw, th = 270, 480
sheet = Image.new("RGB", (tw * 4 + 5 * 6, th * 2 + 3 * 6), (40, 40, 40))
for n, i in enumerate(sorted(shots)):
    im = shots[i].resize((tw, th), Image.LANCZOS)
    sheet.paste(im, (6 + (n % 4) * (tw + 6), 6 + (n // 4) * (th + 6)))
sheet.save(OUT_JPG, quality=90)
print(OUT_MP4)
