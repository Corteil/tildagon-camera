"""Camera: live preview and photos from an Arducam Mega 3MP (B0400) on a
hexpansion port, saved to the SD card as DCIM/IMG_0001.JPG ...

    CONFIRM       take a photo (after the self-timer, if one is set)
    UP / DOWN     choose a setting: photo size, timer, preview, card
    LEFT / RIGHT  change it
With two or more SD cards in, it asks once which to use; that is a setting too.
    CANCEL        leave (the camera sleeps)
With no camera found, LEFT / RIGHT choose the port and CONFIRM tries again.
"""
import os
import time

import app

from . import sdcards
from .camera import Camera, CameraError

try:
    from .fastspi import copy as _copy
except ImportError:             # no viper (PC tests)
    def _copy(dst, doff, src, soff, n):
        dst[doff:doff + n] = src[soff:soff + n]

try:
    import vfs
except ImportError:
    vfs = None
try:
    import settings
except ImportError:
    settings = None
try:
    from .inputs import Inputs
    from system.eventbus import eventbus
    from system.patterndisplay.events import PatternDisable, PatternEnable
    from tildagonos import tildagonos
except ImportError:         # PC tests
    Inputs = eventbus = tildagonos = None

# preview size -> where it is drawn. 128x128 scaled up runs ~8 fps; 320x240
# is sharper but ~4 fps (decoding the JPEG is the slow part)
PREVIEWS = (("Fast", "128x128", (-120, -120, 240, 240)),
            # the middle 240x240 of the picture, pixel for pixel (clip x, y, w, h)
            ("Sharp", "320x240", (-120, -120, 240, 240, 40, 0, 240, 240)))
ROWS = ("Photo", "Timer", "Preview")     # the settings UP/DOWN step through
SIZES = (("3MP", "2048x1536"), ("1080p", "1920x1080"), ("720p", "1280x720"), ("VGA", "640x480"))
TIMERS = (0, 3, 10)
DCIM = "/DCIM"          # on the SD card
RAM = "/camera_ram"
SAVED_MS = 2000


def _get(key, default):
    try:
        return settings.get("camera_" + key, default)
    except Exception:
        return default


def _put(key, value):
    try:
        settings.set("camera_" + key, value)
        settings.save()
    except Exception:
        pass


class _RamDisk:
    """A small FAT disk in PSRAM: ctx.image() only draws from a file path."""
    def __init__(self, blocks):
        self.data = bytearray(blocks * 512)
        self.mv = memoryview(self.data)
        self.blocks = blocks

    def readblocks(self, n, buf, off=0):
        _copy(buf, 0, self.data, n * 512 + off, len(buf))

    def writeblocks(self, n, buf, off=0):
        _copy(self.data, n * 512 + off, buf, 0, len(buf))

    def ioctl(self, op, arg):
        if op == 4:
            return self.blocks
        if op == 5:
            return 512
        return 0


def next_name(folder):
    """IMG_0001.JPG, or one past the highest IMG_ number in the folder."""
    top = 0
    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    for n in names:
        if n.startswith("IMG_") and n.upper().endswith(".JPG"):
            try:
                top = max(top, int(n[4:-4]))
            except ValueError:
                pass
    return "IMG_%04d.JPG" % (top + 1)


class CameraApp(app.App):
    def __init__(self):
        super().__init__()
        self._keys = []             # what was pressed since the last frame
        self.inputs = Inputs(self) if Inputs else None
        self.port = int(_get("port", 5))
        self.size_no = int(_get("size", 0)) % len(SIZES)
        self.timer_no = int(_get("timer", 0)) % len(TIMERS)
        self.preview_no = int(_get("preview", 0)) % len(PREVIEWS)
        self.row = 0
        self.cam = None
        self.state = "start"        # start, error, preview, countdown, saving, saved, card
        self.choice = sdcards.Choice("camera_card")
        self.card_no = 0            # the highlighted line when asking for a card
        self._saved_to = ""
        self.error = ""
        self.frame = None           # path of the last preview frame
        self._flip = 0
        self._ram_ok = False
        self._count_end = 0
        self._saved_name = ""
        self._saved_at = 0
        self._fps = 0.0
        self._last = 0
        self._count = 0
        self._rect = PREVIEWS[0][2]
        self._leds = False
        self._pending = False       # a preview capture is under way
        self._buf = bytearray(32768)

    # -- camera -----------------------------------------------------------
    def _open(self):
        try:
            self.cam = Camera(port=self.port)
            self.cam.start()
            self.cam.set(0x2B, 1)   # rotate 180: the camera is mounted upside down
            self._pending = False
            self.state = "preview"
            self._ask()
        except (CameraError, OSError) as e:
            self._close()
            self.error = str(e) or type(e).__name__
            self.state = "error"

    def _close(self):
        if self.cam:
            try:
                self._drain()           # don't put it to sleep halfway through a picture
                self.cam.sleep(True)
            except Exception:
                pass
            self.cam.close()
        self.cam = None
        self._pending = False

    def dev_stop(self):
        """Dev Update is about to start a newer version: give everything back."""
        self.state, self.frame = "stopped", None
        self._ring(None)
        self._close()
        if self._ram_ok:
            vfs.umount(RAM)
            self._ram_ok = False

    def _ram(self):
        if self._ram_ok or vfs is None:
            return self._ram_ok
        try:
            disk = _RamDisk(256)            # 128 KB
            vfs.VfsFat.mkfs(disk)
            vfs.mount(vfs.VfsFat(disk), RAM)
            self._ram_ok = True
        except Exception as e:
            print("camera: no RAM disk:", repr(e))
        return self._ram_ok

    def _preview(self):
        """Show the picture the camera took while the last frame was drawn,
        then start the next one."""
        if not self._ram():
            raise CameraError("no RAM disk for the preview")
        if not self._pending:
            self.cam.start_capture(PREVIEWS[self.preview_no][1])
        self.cam.finish_capture()
        self._pending = False
        if self.cam.length > len(self._buf):
            self._buf = bytearray(self.cam.length)
        buf = self._buf
        n = self.cam.read_into(buf)
        self.cam.start_capture(PREVIEWS[self.preview_no][1])
        self._pending = True
        # two files in turn, so a frame is never rewritten while it is drawn.
        # ctx keeps pictures by path, so each frame gets its own "?n" (ctx
        # drops that part when it opens the file)
        self._flip ^= 1
        path = "%s/p%d.jpg" % (RAM, self._flip)
        with open(path, "wb") as f:
            f.write(memoryview(buf)[:n])
        self._count += 1
        self.frame = "%s?%d" % (path, self._count)
        self._rect = PREVIEWS[self.preview_no][2]
        now = time.ticks_ms()
        if self._last:
            ms = time.ticks_diff(now, self._last)
            if ms > 0:
                self._fps = self._fps * 0.8 + 200 / ms
        self._last = now

    def _drain(self):
        """Finish a preview capture still under way (before a photo)."""
        if self._pending:
            try:
                self.cam.finish_capture()
            except CameraError:
                pass
            self._pending = False

    def _ask(self, again=False):
        """The card for the photos. With several in and none chosen, asks: the state is "card"."""
        cards, card = self.choice.look(again)
        if cards and not card:
            self.card_no = 0
            for i, c in enumerate(cards):       # start on one that has photos
                try:
                    os.listdir(c.path + DCIM)
                    self.card_no = i
                    break
                except OSError:
                    pass
            self.state = "card"
        return card

    def _rows(self):
        return ROWS + (("Card",) if len(self.choice.look()[0]) > 1 else ())

    def _save(self):
        card = self._ask(True)
        if not card:
            self._ring(None)
            if self.state != "card":
                self._toast("No SD card")
            return
        folder = card.path + DCIM
        try:
            os.mkdir(folder)
        except OSError:
            pass
        name = next_name(folder)
        try:
            self._drain()
            self._ring((1, 1, 1))           # flash
            self.cam.save(folder + "/" + name, SIZES[self.size_no][1])
            self._toast(name + " saved", "to " + card.title if len(self.choice.cards) > 1 else "")
        except Exception as e:
            self._toast("Save failed: " + type(e).__name__)
        finally:
            self._ring(None)

    def _toast(self, text, to=""):
        self._saved_name, self._saved_to = text, to
        self._saved_at = time.ticks_ms()
        self.state = "saved"

    # -- LEDs -------------------------------------------------------------
    def _ring(self, rgb, lit=12):
        if tildagonos is None:
            return
        if rgb is None:
            for i in range(1, 13):
                tildagonos.leds[i] = (0, 0, 0)
            tildagonos.leds.write()
            if self._leds:
                eventbus.emit(PatternEnable())
                self._leds = False
            return
        if not self._leds:
            eventbus.emit(PatternDisable())
            self._leds = True
        c = tuple(int(v * 255) for v in rgb)
        for i in range(1, 13):
            tildagonos.leds[i] = c if i <= lit else (0, 0, 0)
        tildagonos.leds.write()

    # -- input ------------------------------------------------------------
    def _pressed(self, name):
        if name in self._keys:
            self._keys.remove(name)
            return True
        return False

    def _change(self, step):
        rows = self._rows()
        row = rows[self.row % len(rows)]
        if row == "Photo":
            self.size_no = (self.size_no + step) % len(SIZES)
            _put("size", self.size_no)
        elif row == "Timer":
            self.timer_no = (self.timer_no + step) % len(TIMERS)
            _put("timer", self.timer_no)
        elif row == "Card":
            cards, card = self.choice.look()
            self.choice.use(cards[(cards.index(card) + step) % len(cards)] if card else cards[0])
        else:
            if self.cam:
                self._drain()           # a frame of the old size may be under way
            self.preview_no = (self.preview_no + step) % len(PREVIEWS)
            _put("preview", self.preview_no)
            self._fps = 0.0

    def value(self, row):
        if row == "Photo":
            return SIZES[self.size_no][0]
        if row == "Timer":
            secs = TIMERS[self.timer_no]
            return "%d s" % secs if secs else "Off"
        if row == "Card":
            card = self.choice.look()[1]
            return card.title if card else "choose"
        return PREVIEWS[self.preview_no][0]

    def update(self, delta):
        if self.inputs:
            self._keys = self.inputs.keys(delta)
        if self._pressed("CANCEL"):
            self._ring(None)
            self._close()
            self.state = "start"
            self._keys = []
            self._last = 0
            self.minimise()
            return
        if self.state == "start":
            self._open()
            return
        if self.state == "error":
            if self._pressed("LEFT") or self._pressed("RIGHT"):
                self.port = self.port % 6 + 1
                _put("port", self.port)
            elif self._pressed("CONFIRM"):
                self.state = "start"
            return
        if self.state == "saving":
            self._save()
            if self.inputs:
                self.inputs.flush()     # a C still down from this photo doesn't take the next
            return
        if self.state == "card":
            cards, card = self.choice.look()
            if card or not cards:           # only one is left, or none
                self.state = "preview"
            else:
                self.card_no %= len(cards)
                if self._pressed("CONFIRM"):
                    self.choice.use(cards[self.card_no])
                    self._keys = []
                    self.state = "preview"
                elif self._pressed("UP"):
                    self.card_no = (self.card_no - 1) % len(cards)
                elif self._pressed("DOWN"):
                    self.card_no = (self.card_no + 1) % len(cards)
            return
        if self.state == "saved" and time.ticks_diff(time.ticks_ms(), self._saved_at) > SAVED_MS:
            self.state = "preview"
        if self.state == "countdown":
            left = time.ticks_diff(self._count_end, time.ticks_ms())
            if left <= 0:
                self.state = "saving"
            else:
                secs = TIMERS[self.timer_no]
                self._ring((1, 0.2, 0), lit=max(1, (left * 12 + secs * 999) // (secs * 1000)))
            if self._pressed("CONFIRM"):  # press again to stop the timer
                self._ring(None)
                self.state = "preview"
        elif self.state in ("preview", "saved"):
            if self._pressed("CONFIRM"):
                secs = TIMERS[self.timer_no]
                if secs:
                    self._count_end = time.ticks_add(time.ticks_ms(), secs * 1000)
                    self.state = "countdown"
                else:
                    self.state = "saving"
            elif self._pressed("UP"):
                self.row = (self.row - 1) % len(self._rows())
            elif self._pressed("DOWN"):
                self.row = (self.row + 1) % len(self._rows())
            elif self._pressed("LEFT"):
                self._change(-1)
            elif self._pressed("RIGHT"):
                self._change(1)
        if self.cam and self.state != "saving":
            try:
                self._preview()
            except Exception as e:
                self._close()
                self.error = str(e) if isinstance(e, CameraError) else "camera lost (%s)" % type(e).__name__
                self.state = "error"

    # -- drawing ----------------------------------------------------------
    def _text(self, ctx, text, y, size=14, rgb=(1, 1, 1), bg=True):
        ctx.font_size = size
        ctx.text_align = ctx.CENTER
        ctx.text_baseline = ctx.MIDDLE
        if bg:
            w = len(text) * size * 0.6 + 12
            ctx.rgb(0, 0, 0).rectangle(-w / 2, y - size * 0.7, w, size * 1.4).fill()
        ctx.rgb(*rgb).move_to(0, y).text(text)

    def draw(self, ctx):
        ctx.rgb(0, 0, 0).rectangle(-120, -120, 240, 240).fill()
        if self.state in ("start", "error"):
            self._text(ctx, "Camera", -50, 22, (0.5, 0.8, 1), bg=False)
            if self.state == "start":
                self._text(ctx, "Starting camera...", 0, bg=False)
            else:
                self._text(ctx, self.error[:24], -10, 13, (1, 0.5, 0.4), bg=False)
                self._text(ctx, "Port %d" % self.port, 20, 18, bg=False)
                self._text(ctx, "L/R port  OK try again", 50, 12, bg=False)
            return
        if self.state == "card":
            self._text(ctx, "Photos on which card?", -70, 15, (0.5, 0.8, 1), bg=False)
            cards = self.choice.cards
            top = max(0, min(self.card_no - 2, len(cards) - 5))
            for i, c in enumerate(cards[top:top + 5]):
                on = top + i == self.card_no
                self._text(ctx, ("> %s <" if on else "%s") % c.title, -36 + i * 22, 15,
                           (1, 0.9, 0.4) if on else (0.8, 0.8, 0.8), bg=False)
            self._text(ctx, "C: use it", 88, 12, (0.7, 0.7, 0.7), bg=False)
            return
        if self.frame:
            try:
                ctx.image(self.frame, *self._rect)
            except Exception as e:
                self._text(ctx, "can't draw: " + type(e).__name__, 0)
        rows = self._rows()
        row = rows[self.row % len(rows)]
        self._text(ctx, "%s  %s  %s" % tuple(self.value(r) for r in ROWS), 76, 11, (0.8, 0.8, 0.8))
        self._text(ctx, "< %s: %s >" % (row, self.value(row)), 95, 14, (1, 0.9, 0.4))
        self._text(ctx, "%.0f fps" % self._fps, -100, 10, (0.7, 0.7, 0.7))
        if self.state == "countdown":
            left = max(0, time.ticks_diff(self._count_end, time.ticks_ms()))
            self._text(ctx, str(left // 1000 + 1), 0, 48, (1, 0.6, 0.2))
        elif self.state == "saving":
            self._text(ctx, "Saving...", 0, 20, (1, 1, 0.4))
        elif self.state == "saved":
            self._text(ctx, self._saved_name, 0, 16, (0.5, 1, 0.5))
            if self._saved_to:
                self._text(ctx, self._saved_to, 22, 13, (0.5, 1, 0.5))


__app_export__ = CameraApp
