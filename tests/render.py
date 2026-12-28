"""Every screen, drawn with Pillow in the three colour sets and with the hints for a badge and a keyboard:
fails if text leaves the round screen, runs into other text or had to be shortened.
Pictures of them: python3 tests/render.py FOLDER [PHOTO.jpg]"""
import contextlib
import io
import math
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
import test_app as t

app, look, NOW = t.camera_app, t.camera_app.look, t.NOW
OUT = sys.argv[1] if len(sys.argv) > 1 else None
PHOTO = Image.open(sys.argv[2]).convert("RGB") if len(sys.argv) > 2 else Image.new("RGB", (240, 240), (120, 110, 90))
K, FONT = 2, "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"     # as wide as the badge's
MOST = 119                  # the glass


class Ctx:
    CENTER, MIDDLE, LEFT = "m", "mid", "l"

    def __init__(self):
        self.im = Image.new("RGB", (240 * K, 240 * K)); self.d = ImageDraw.Draw(self.im, "RGBA")
        self.font_size, self.text_align, self.line_width = 10, "m", 1
        self.path, self.at, self.c, self.boxes, self.saved = [], (0, 0), (255,) * 4, [], []

    def _p(self, x, y): return ((x + 120) * K, (y + 120) * K)
    def _f(self): return ImageFont.truetype(FONT, round(self.font_size * K))
    def text_width(self, s): return self._f().getlength(s) / K
    def rgb(self, *c): return self.rgba(*c, 1)
    def rgba(self, *c): self.c = tuple(round(255 * v) for v in c); return self
    def begin_path(self): self.path = []; return self
    def close_path(self): return self
    def move_to(self, x, y): self.at = (x, y); self.path = [(x, y)]; return self
    def line_to(self, x, y): self.path.append((x, y)); return self
    def rectangle(self, x, y, w, h): self.path = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]; return self
    def arc(self, x, y, r, a, b, _):
        self.path += [(x + r * math.cos(a + (b - a) * i / 90), y + r * math.sin(a + (b - a) * i / 90)) for i in range(91)]
        return self
    def fill(self):
        self.d.polygon([self._p(*p) for p in self.path], fill=self.c)
        if len(self.path) == 3:
            xs, ys = zip(*self.path); self.boxes.append([min(xs), min(ys), max(xs), max(ys), "an arrow"])
        self.path = []; return self
    def stroke(self): self.d.line([self._p(*p) for p in self.path], fill=self.c, width=round(self.line_width * K)); return self
    def clip(self): return self
    def save(self): return self
    def restore(self): return self
    def image(self, path, *a):
        w, h = PHOTO.size; m = min(w, h)
        self.im.paste(PHOTO.crop(((w - m) // 2, (h - m) // 2, (w + m) // 2, (h + m) // 2)).resize(self.im.size)); return self
    def text(self, s):
        w, h = self.text_width(s), self.font_size * .72
        x = self.at[0] - (w / 2 if self.text_align == "m" else 0)
        self.boxes.append([x, self.at[1] - h / 2, x + w, self.at[1] + h / 2, s])
        self.d.text(self._p(x, self.at[1]), s, font=self._f(), fill=self.c, anchor="lm"); return self


def check(name, c):
    out = []
    for i, (x0, y0, x1, y1, s) in enumerate(c.boxes):
        if max(math.hypot(x, y) for x in (x0, x1) for y in (y0, y1)) > MOST:
            out.append("%s: %r leaves the screen" % (name, s))
        if ".." in s[:-2] + "x" or s.endswith("..") and s not in ("Saving..", "Starting.."):
            out.append("%s: %r was shortened" % (name, s))
        for b in c.boxes[:i]:
            if x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1:
                out.append("%s: %r runs into %r" % (name, s, b[4]))
    return out


class Hints:
    """Only the hints of inputs.py."""
    KEYS = {"C": "Enter", "F": "Esc", "B": "Right"}
    def __init__(self, keyboard): self.keyboard = keyboard
    def keys(self, delta): return []
    def flush(self): pass
    def hint(self, **does):
        return "  ".join("%s: %s" % (self.KEYS[k] if self.keyboard else k, does[k]) for k in sorted(does, key=lambda k: (k == "F", k != "C", k)))


def screens(keyboard):
    flow = t.Flow()
    flow.cards({"/sdcard_5": "MUSIC", "/sdcard_6_1": "BLUE"})
    t.SET["camera_card"] = "BLUE@/sdcard_6_1"
    a = app.CameraApp()
    assert look.which() == look.SETS.index(t.SET["app_colours"])
    a.inputs, a.cam, a.frame = Hints(keyboard), t.FakeCam(), "photo"
    def shot(name):
        c = Ctx(); a.draw(c); return name, c
    a._show(); yield shot("main")
    a.timer_no = 2; yield shot("main-timer")
    a._main_key("UP"); yield shot("brightness")
    NOW[0] += 4000; yield shot("main-clear")
    a.grid = True; yield shot("grid"); a.grid = False
    a._main_key("CONFIRM"); NOW[0] += 4000; yield shot("countdown")
    a.state = "saving"; yield shot("saving")
    a._say("Saved", "IMG_0017\nBLUE (6_1)"); yield shot("saved")
    a._say("Not saved", "Card is full", "BAD"); yield shot("full")
    a._say("No SD card", "Put one in", "WARN"); yield shot("no-card")
    a.last = None; a._show(); a._main_key("LEFT"); yield shot("no-photos")
    a.last = ("photo", (-120, -120, 240, 240), "IMG_0017.JPG"); a.state = "last"; yield shot("last")
    a.state, a.effect_no = "settings", 1
    for a.row in range(len(a.rows())):
        yield shot("settings-%d" % a.row)
    a.state = "start"; yield shot("start")
    a.state, a.error = "error", "no camera"; yield shot("no-camera")
    a.error = "capture timed out"; yield shot("camera-stopped")
    a.state = "card"; a.choice.look(); a.card_no = 1; yield shot("card")


bad, n, keep = [], 0, {}
for which, colours in enumerate(look.SETS):
    t.SET["app_colours"] = colours
    for keyboard in (False, True):
        for name, c in screens(keyboard):
            bad += check("%s %s%s" % (colours, name, " keyboard" if keyboard else ""), c)
            keep[(which, keyboard, name)] = c.im
            n += 1
if OUT:
    os.makedirs(OUT, exist_ok=True)
    mask = Image.new("L", (480, 480)); ImageDraw.Draw(mask).ellipse((0, 0, 479, 479), fill=255)
    for (which, keyboard, name), im in keep.items():
        o = Image.new("RGB", im.size, (245, 245, 247)); o.paste(im, (0, 0), mask)
        o.save("%s/%d%d-%s.png" % (OUT, which, keyboard, name))
print("\n".join(bad) if bad else "ALL %d SCREENS FIT" % n)
sys.exit(bool(bad))
