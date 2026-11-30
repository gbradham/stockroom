"""Step 2 of the README demo: turn the screenshots from capture.js into docs/demo/out/demo.mp4 and demo.gif.

    node docs/demo/capture.js && python3 docs/demo/compose.py

Every screen in the video is a real screenshot of the extension, the helper's result and the Stockroom; this
script adds the browser frame around them, the cursor, the step captions and the end card. Needs Pillow,
ffmpeg, and the Inter font (Linux: fonts-inter).
"""
import json
import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FRAMES = os.path.join(HERE, "out", "frames")
OUT = os.path.join(HERE, "out")
FONTS = "/usr/share/fonts/opentype/inter"
F = 1.5                                  # output pixels per CSS pixel: 1280x800 -> 1920x1200
W, H, BAR = 1280, 800, 64
FPS = 30
ICON = (1186, 32)                        # the Stockroom button in the toolbar
POPUP = (W - 360 - 16, BAR + 6)          # where Chrome opens the popup


def px(v):
    return int(round(v * F))


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), px(size))


def load(name, size=None):
    im = Image.open(os.path.join(FRAMES, name)).convert("RGBA")
    if size:
        im = im.resize((px(size[0]), px(size[1])), Image.LANCZOS)
    return im


meta = json.load(open(os.path.join(FRAMES, "meta.json")))
PRODUCT = load("product.png", (W, H - BAR))
SITE = load("site.png", (W, H - BAR))
POP = load("popup.png", (360, meta["popup"]["h"]))
DONE = load("popup-done.png", (360, meta["doneH"]))
TERM = load("terminal.png", (W, H))
ICON16 = Image.open(os.path.join(ROOT, "browser", "extension", "icons", "icon128.png")).convert("RGBA").resize((px(22), px(22)), Image.LANCZOS)
LOGO = Image.open(os.path.join(ROOT, "assets", "logo-dark.png")).convert("RGBA")
LOGO = LOGO.resize((px(760), int(px(760) * LOGO.height / LOGO.width)), Image.LANCZOS)

SANS = font("Inter-Regular.otf", 14)
SANS_M = font("Inter-Medium.otf", 14)
CAP = font("Inter-SemiBold.otf", 23)
CAP_N = font("Inter-Bold.otf", 19)
DEMO = font("Inter-SemiBold.otf", 11)
URLF = font("Inter-Regular.otf", 15)


def shadow(img, radius=18, offset=(0, 8), alpha=90):
    """img on a soft drop shadow, returns (image, pad)."""
    pad = px(radius * 2)
    sh = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    mask = Image.new("L", img.size, alpha)
    sh.paste((0, 0, 0, 255), (pad + px(offset[0]), pad + px(offset[1])), mask)
    sh = sh.filter(ImageFilter.GaussianBlur(px(radius / 2)))
    sh.alpha_composite(img, (pad, pad))
    return sh, pad


def rounded(img, r=10):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), px(r), fill=255)
    out = img.copy()
    out.putalpha(mask)
    return out


POP_S = shadow(rounded(POP))
DONE_S = shadow(rounded(DONE))


def browser(page, title, url, badge=""):
    im = Image.new("RGBA", (px(W), px(H)), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, px(W), px(BAR)), fill=(222, 225, 230, 255))
    for i, c in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        x = px(22 + i * 20)
        d.ellipse((x - px(6), px(32) - px(6), x + px(6), px(32) + px(6)), fill=c)
    d.rounded_rectangle((px(92), px(13), px(1150), px(51)), px(19), fill=(255, 255, 255, 255))
    d.text((px(112), px(32)), url, font=URLF, fill=(60, 64, 67), anchor="lm")
    uw = d.textlength(url, font=URLF)
    x0 = px(112) + uw + px(12)
    d.rounded_rectangle((x0, px(22), x0 + px(84), px(42)), px(10), fill=(255, 237, 213))
    d.text((x0 + px(42), px(32)), "DEMO PAGE", font=DEMO, fill=(154, 52, 18), anchor="mm")
    d.rounded_rectangle((px(ICON[0] - 17), px(15), px(ICON[0] + 17), px(49)), px(9), fill=(206, 210, 217, 255))
    im.alpha_composite(ICON16, (px(ICON[0]) - ICON16.width // 2, px(ICON[1]) - ICON16.height // 2))
    if badge:
        bx, by = px(ICON[0] + 8), px(ICON[1] + 7)
        color = (37, 99, 235) if badge == "…" else (22, 163, 74)
        d.rounded_rectangle((bx - px(9), by - px(7), bx + px(9), by + px(7)), px(7), fill=color)
        d.text((bx, by), badge, font=font("Inter-Bold.otf", 11), fill="white", anchor="mm")
    for dy in (-6, 0, 6):                                   # Chrome's menu button
        d.ellipse((px(1222) - px(2), px(32 + dy) - px(2), px(1222) + px(2), px(32 + dy) + px(2)), fill=(95, 99, 104))
    im.alpha_composite(page, (0, px(BAR)))
    return im


def popup_on(base, pop_s, t=1.0):
    im = base.copy()
    img, pad = pop_s
    if t < 1:
        img = img.copy()
        img.putalpha(img.getchannel("A").point(lambda a: int(a * t)))
    im.alpha_composite(img, (px(POPUP[0]) - pad, px(POPUP[1]) - pad + int((1 - t) * px(8))))
    return im


CURSOR = [(0, 0), (0, 17), (4.5, 13), (7.5, 20), (10, 19), (7, 12.2), (12.5, 12.2)]


def cursor(im, x, y):
    d = ImageDraw.Draw(im)
    pts = [(px(x + cx), px(y + cy)) for cx, cy in CURSOR]
    d.polygon(pts, fill=(20, 20, 20, 255), outline=(255, 255, 255, 255), width=max(2, px(1.4)))


def ripple(im, x, y, t):
    """A click: a ring that grows and fades over t in [0, 1]."""
    if not 0 <= t <= 1:
        return
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    r = px(8 + 26 * t)
    a = int(170 * (1 - t))
    d.ellipse((px(x) - r, px(y) - r, px(x) + r, px(y) + r), outline=(79, 70, 229, a), width=px(3))
    im.alpha_composite(layer)


def caption(im, n, text, alpha=1.0):
    if alpha <= 0:
        return
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    tw = d.textlength(text, font=CAP)
    w = tw + px(78)
    x0 = (im.width - w) / 2
    y0, y1 = px(H - 92), px(H - 40)
    d.rounded_rectangle((x0, y0, x0 + w, y1), px(26), fill=(17, 17, 39, int(232 * alpha)))
    cx, cy = x0 + px(28), (y0 + y1) / 2
    d.ellipse((cx - px(15), cy - px(15), cx + px(15), cy + px(15)), fill=(251, 191, 36, int(255 * alpha)))
    d.text((cx, cy), str(n), font=CAP_N, fill=(30, 27, 75, int(255 * alpha)), anchor="mm")
    d.text((cx + px(26), cy), text, font=CAP, fill=(255, 255, 255, int(255 * alpha)), anchor="lm")
    im.alpha_composite(layer)


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def path(points, t):
    """Cursor position at time t on a list of (time, x, y) keyframes, eased between them."""
    if t <= points[0][0]:
        return points[0][1:]
    for (t0, x0, y0), (t1, x1, y1) in zip(points, points[1:]):
        if t <= t1:
            k = ease((t - t0) / (t1 - t0)) if t1 > t0 else 1
            return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
    return points[-1][1:]


P = meta["popup"]
LIB = (POPUP[0] + P["library"]["x"], POPUP[1] + P["library"]["y"])
STORE = (POPUP[0] + P["store"]["x"], POPUP[1] + P["store"]["y"])
GO = (POPUP[0] + P["go"]["x"], POPUP[1] + P["go"]["y"])
DL = (meta["download"]["x"], BAR + meta["download"]["y"])
URL1 = "www.digikey.com/en/products/detail/raspberry-pi/RP2040"
URL2 = "www.snapeda.com/parts/RP2040/Raspberry Pi/view-part"

B_PRODUCT = browser(PRODUCT, meta["productTitle"], URL1)
B_SITE_WAIT = browser(SITE, meta["siteTitle"], URL2, "…")
B_SITE_DONE = browser(SITE, meta["siteTitle"], URL2, "✓")


def end_card():
    im = Image.new("RGBA", (px(W), px(H)), (13, 17, 23, 255))
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((px(340), px(170), px(940), px(630)), fill=(79, 70, 229, 70))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(px(90))))
    im.alpha_composite(LOGO, ((im.width - LOGO.width) // 2, px(300)))
    d = ImageDraw.Draw(im)
    d.text((im.width / 2, px(520)), "github.com/gbradham/stockroom", font=font("Inter-Medium.otf", 26),
           fill=(180, 176, 208), anchor="mm")
    return im


END = end_card()

# (seconds, step, caption, draw(t) -> frame)
SCENES = [
    (2.6, 1, "On a DigiKey or Mouser part page, click Stockroom", lambda t: scene_a(t)),
    (4.8, 2, "Check the part, pick the library and what to store", lambda t: scene_b(t)),
    (3.8, 3, "The model site opens on the part: download the KiCad zip", lambda t: scene_c(t)),
    (4.0, 4, "It's filed into your Stockroom and committed", lambda t: scene_d(t)),
    (4.2, 5, "Symbol, footprint, 3D model and datasheet, ready in KiCad", lambda t: scene_e(t)),
    (2.6, 0, "", lambda t: END.copy()),
]


def scene_a(t):
    im = B_PRODUCT.copy()
    x, y = path([(0, 700, 560), (0.3, 700, 560), (1.5, ICON[0] + 2, ICON[1] + 2)], t)
    ripple(im, ICON[0], ICON[1], (t - 1.55) / 0.5)
    cursor(im, x, y)
    return im


def scene_b(t):
    im = popup_on(B_PRODUCT, POP_S, ease(t / 0.25))
    x, y = path([(0, ICON[0] + 2, ICON[1] + 2), (1.0, LIB[0] + 40, LIB[1]), (1.6, LIB[0] + 40, LIB[1]),
                 (2.3, STORE[0], STORE[1]), (2.9, STORE[0], STORE[1]), (3.7, GO[0] + 30, GO[1])], t)
    ripple(im, GO[0] + 30, GO[1], (t - 3.8) / 0.5)
    cursor(im, x, y)
    return im


def scene_c(t):
    im = (B_SITE_DONE if t > 2.7 else B_SITE_WAIT).copy()
    x, y = path([(0, GO[0] + 30, GO[1]), (0.3, GO[0] + 30, GO[1]), (1.4, DL[0] + 20, DL[1] + 2)], t)
    ripple(im, DL[0] + 20, DL[1], (t - 1.5) / 0.5)
    cursor(im, x, y)
    return im


def scene_d(t):
    base = B_SITE_DONE
    x, y = path([(0, DL[0] + 20, DL[1] + 2), (0.9, ICON[0] + 2, ICON[1] + 2)], t)
    im = popup_on(base, DONE_S, ease((t - 1.1) / 0.25)) if t > 1.1 else base.copy()
    ripple(im, ICON[0], ICON[1], (t - 0.95) / 0.5)
    cursor(im, x, y)
    return im


def scene_e(t):
    return TERM.copy()


def frames():
    fade = 0.35
    rendered = []
    for i, (dur, n, text, draw) in enumerate(SCENES):
        count = int(dur * FPS)
        for k in range(count):
            t = k / FPS
            im = draw(t)
            if n:
                caption(im, n, text, alpha=ease(t / 0.3) * ease((dur - t) / 0.3) if i else ease((dur - t) / 0.3))
            rendered.append(im)
        # crossfade into the next scene
        if i + 1 < len(SCENES):
            nxt_dur, nn, ntext, ndraw = SCENES[i + 1]
            last = rendered[-1]
            for k in range(int(fade * FPS)):
                a = (k + 1) / (fade * FPS)
                nxt = ndraw(0)
                rendered.append(Image.blend(last, nxt, ease(a)))
    return rendered


def main():
    os.makedirs(OUT, exist_ok=True)
    mp4 = os.path.join(OUT, "demo.mp4")
    gif = os.path.join(OUT, "demo.gif")
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "%dx%d" % (px(W), px(H)), "-r", str(FPS), "-i", "-",
                            "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", mp4], stdin=subprocess.PIPE)
    n = 0
    for im in frames():
        enc.stdin.write(im.convert("RGB").tobytes())
        n += 1
    enc.stdin.close()
    if enc.wait():
        sys.exit("ffmpeg failed")
    # GIF: 960 wide, 15 fps, one palette for the whole clip
    vf = "fps=15,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=192:stats_mode=full[p];[b][p]paletteuse=dither=sierra2_4a"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf", vf, "-loop", "0", gif], check=True)
    for f in (mp4, gif):
        print("%s  %.1f MB" % (f, os.path.getsize(f) / 1e6))
    print("%d frames, %.1f s" % (n, n / FPS))


if __name__ == "__main__":
    main()
