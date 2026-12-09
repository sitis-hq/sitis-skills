# overlay-cover-text.py — cover-text overlay (Pillow).
# LEFT vertical black band, Bebas Neue, text reads BOTTOM-TO-TOP, geometric centre on both axes.
# Usage: python3 -I overlay-cover-text.py <in_image> <out_image> <TEXT> <font.ttf>
import sys
from PIL import Image, ImageDraw, ImageFont

IN, OUT, TEXT, FONT = sys.argv[1:5]
BAND_FRAC, LEN_FRAC, TRACK_FRAC, CAP_MAX = 0.151, 0.74, 0.05, 0.80   # band=15% width, text length=74% height

def strip(font, tr):
    adv = sum(font.getlength(c) for c in TEXT) + tr * (len(TEXT) - 1)
    asc, desc = font.getmetrics()
    im = Image.new("RGBA", (int(adv) + 8, asc + desc + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im); x = 4.0
    for c in TEXT:
        d.text((x, 4), c, font=font, fill=(255, 255, 255, 255)); x += font.getlength(c) + tr
    bb = im.getbbox(); return im.crop(bb) if bb else im

img = Image.open(IN).convert("RGB"); W, H = img.size; bw = int(BAND_FRAC * W)
s = None
for sz in range(10, 1200, 2):
    f = ImageFont.truetype(FONT, sz); cand = strip(f, int(sz * TRACK_FRAC))
    if cand.height > CAP_MAX * bw: break          # too thick for the band
    s = cand
    if cand.width >= LEN_FRAC * H: break           # long enough
rot = s.rotate(-90, expand=True); rw, rh = rot.size   # -90 => reads bottom-to-top
ImageDraw.Draw(img).rectangle([0, 0, bw, H], fill=(0, 0, 0))
img.paste(rot, ((bw - rw) // 2, (H - rh) // 2), rot)   # geometric centre, both axes
img.save(OUT)
