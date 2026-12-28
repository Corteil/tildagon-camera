"""Camera: live preview and photos from an Arducam Mega 3MP (B0400) on a
hexpansion port, saved to the SD card as DCIM/IMG_0001.JPG ...

    C        take a photo (after the self-timer, if one is set; C again stops it)
    A / D    brighter, darker
    B        settings: A / D pick a line, E / B or C change it
    E        the last photo, as it was on the preview
    F        back; from the main screen, leave (the camera sleeps)
With two or more SD cards in, it asks once which to use; that is a setting too.
"""
import math
import os
import time

import app

from . import look, sdcards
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
SIZES = (("3MP", "2048x1536"), ("1080p", "1920x1080"), ("720p", "1280x720"), ("VGA", "640x480"))
TIMERS = (0, 3, 10)
DCIM = "/DCIM"          # on the SD card
RAM = "/camera_ram"
SAVED_MS = 2500         # a message
STRIP_MS = 3000         # the strip over the picture, unless it always shows
LEVEL = 4               # brightness goes from -4 to 4
EFFECTS = (("None", "normal"), ("Black/white", "mono"), ("Warm", "warm"), ("Cool", "cool"),
           ("Negative", "negative"))
ROW_Y = (-61, -33, -5, 23, 51)       # the lines of the settings page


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


def _number(key, most):
    """A saved number from 0 to most - 1."""
    try:
        return int(_get(key, 0)) % most
    except (TypeError, ValueError):
        return 0


class CameraApp(app.App):
    """state: start, error, preview, countdown, saving, saved, card, settings, last, stopped"""
    def __init__(self):
        super().__init__()
        self._keys = []             # what was pressed since the last frame
        self.inputs = Inputs(self) if Inputs else None
        self.port = int(_get("port", 5))
        self.size_no = _number("size", len(SIZES))
        self.timer_no = _number("timer", len(TIMERS))
        self.preview_no = _number("preview", len(PREVIEWS))
        self.effect_no = _number("effect", len(EFFECTS))
        try:
            self.level = max(-LEVEL, min(LEVEL, int(_get("brightness", 0))))
        except (TypeError, ValueError):
            self.level = 0
        self.grid = bool(_get("grid", False))
        self.strip_stays = bool(_get("strip", False))
        self.row = 0                # the picked line in the settings
        self.cam = None
        self.state = "start"
        self.choice = sdcards.Choice("camera_card")
        self.card_no = 0            # the picked line when asking for a card
        self.error = ""
        self.frame = None           # path of the last preview frame
        self._size = 0              # and how long its file is
        self.last = None            # the last photo: its small picture's path, where to draw it, its name
        self._flip = 0
        self._ram_ok = False
        self._count_end = 0
        self._said = ("", "", "OK")     # a message: what happened, more about it, its colour
        self._said_at = 0
        self._strip_at = 0          # when the strip came up
        self._note = None           # on the strip in place of the size and timer: the brightness
        self._count = 0
        self._rect = PREVIEWS[0][2]
        self._leds = False
        self._pending = False       # a preview capture is under way
        self._buf = bytearray(32768)
        look.load()

    # -- camera -----------------------------------------------------------
    def _open(self):
        try:
            self.cam = Camera(port=self.port)
            self.cam.start()
            self.cam.set(0x2B, 1)   # rotate 180: the camera is mounted upside down
            self._pending = False
            if self.level:
                self.cam.brightness(self.level)
            if self.effect_no:
                self.cam.effect(EFFECTS[self.effect_no][1])
            self._show()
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
        self.state, self.frame, self.last = "stopped", None, None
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
        self._size = n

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

    def _keep_last(self, name):
        """Keep the preview from just before a photo: the photo itself is too big for the badge to draw."""
        try:
            with open(RAM + "/last.jpg", "wb") as f:
                f.write(memoryview(self._buf)[:self._size])
            self._count += 1
            self.last = ("%s/last.jpg?%d" % (RAM, self._count), self._rect, name)
        except OSError:
            self.last = None

    def _save(self):
        card = self._ask(True)
        if not card:
            self._ring(None)
            if self.state != "card":
                self._say("No SD card", "Put one in", "WARN")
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
            if self.frame:
                self._keep_last(name)
            self._say("Saved", name[:-4] + ("\n" + card.title if len(self.choice.cards) > 1 else ""))
        except Exception as e:
            print("camera: not saved:", repr(e))
            full = isinstance(e, OSError) and e.args and e.args[0] == 28
            self._say("Not saved", "Card is full" if full else "Try again", "BAD")
        finally:
            self._ring(None)

    def _say(self, what, more="", colour="OK"):
        self._said = (what, more, colour)
        self._said_at = time.ticks_ms()
        self.state = "saved"

    def _show(self):
        """To the main screen, with its strip up."""
        self.state = "preview"
        self._strip_at = time.ticks_ms()
        self._note = None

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

    # -- settings ---------------------------------------------------------
    def rows(self):
        out = ["Photo size", "Self-timer", "Brightness", "Effect", "Grid lines", "Show strip", "Preview"]
        if len(self.choice.look()[0]) > 1:
            out.append("Card")
        return out + ["Camera port", "Colours"]

    def value(self, row):
        if row == "Photo size":
            return SIZES[self.size_no][0]
        if row == "Self-timer":
            secs = TIMERS[self.timer_no]
            return "%d s" % secs if secs else "Off"
        if row == "Brightness":
            return "%+d" % self.level if self.level else "0"
        if row == "Effect":
            return EFFECTS[self.effect_no][0]
        if row == "Grid lines":
            return "On" if self.grid else "Off"
        if row == "Show strip":
            return "Always" if self.strip_stays else "3 s"
        if row == "Preview":
            return PREVIEWS[self.preview_no][0]
        if row == "Card":
            card = self.choice.look()[1]
            return card.title if card else "Select"
        if row == "Camera port":
            return str(self.port)
        return look.NAMES[look.which()]

    def change(self, row, step):
        if row == "Photo size":
            self.size_no = (self.size_no + step) % len(SIZES)
            _put("size", self.size_no)
        elif row == "Self-timer":
            self.timer_no = (self.timer_no + step) % len(TIMERS)
            _put("timer", self.timer_no)
        elif row == "Brightness":
            level = max(-LEVEL, min(LEVEL, self.level + step))
            if level != self.level:
                self.level = level
                _put("brightness", level)
                self._tell(lambda cam: cam.brightness(level))
        elif row == "Effect":
            self.effect_no = (self.effect_no + step) % len(EFFECTS)
            _put("effect", self.effect_no)
            self._tell(lambda cam: cam.effect(EFFECTS[self.effect_no][1]))
        elif row == "Grid lines":
            self.grid = not self.grid
            _put("grid", self.grid)
        elif row == "Show strip":
            self.strip_stays = not self.strip_stays
            _put("strip", self.strip_stays)
        elif row == "Preview":
            self._tell(lambda cam: None)        # a frame of the old size may be under way
            self.preview_no = (self.preview_no + step) % len(PREVIEWS)
            _put("preview", self.preview_no)
        elif row == "Card":
            cards, card = self.choice.look()
            self.choice.use(cards[(cards.index(card) + step) % len(cards)] if card else cards[0])
        elif row == "Camera port":
            self._close()                       # looked for again on the way out
            self.port = (self.port - 1 + step) % 6 + 1
            _put("port", self.port)
        else:
            look.change(step)

    def _tell(self, what):
        """Change something in the camera, between two pictures."""
        if self.cam:
            try:
                self._drain()
                what(self.cam)
            except Exception as e:
                self._lost(e)

    def _lost(self, e):
        self._ring(None)
        self._close()
        self.error = str(e) if isinstance(e, CameraError) else type(e).__name__
        self.state = "error"

    # -- input ------------------------------------------------------------
    def _key(self, key):
        state = self.state
        if state == "settings":
            self._settings_key(key)
        elif state == "last":
            if key in ("CANCEL", "LEFT", "RIGHT", "CONFIRM"):
                self._show()
        elif state == "card" and key in ("UP", "DOWN", "CONFIRM"):
            cards = self.choice.look()[0]
            if not cards:
                return
            self.card_no %= len(cards)
            if key == "CONFIRM":
                self.choice.use(cards[self.card_no])
                self._show()
            else:
                self.card_no = (self.card_no + (1 if key == "DOWN" else -1)) % len(cards)
        elif state == "countdown" and key in ("CONFIRM", "CANCEL"):
            self._ring(None)
            self._show()
        elif key == "CANCEL":
            self._leave()
        elif state == "error":
            if key == "CONFIRM":
                self.state = "start"
            elif key == "RIGHT":
                self.state = "settings"
                self.row = self.rows().index("Camera port")
        elif state in ("preview", "saved"):
            self._main_key(key)

    def _main_key(self, key):
        if key not in ("CONFIRM", "UP", "DOWN", "LEFT", "RIGHT"):
            return
        self._show()
        if key == "CONFIRM":
            secs = TIMERS[self.timer_no]
            self._count_end = time.ticks_add(time.ticks_ms(), secs * 1000)
            self.state = "countdown" if secs else "saving"
        elif key == "RIGHT":
            self.state, self.row = "settings", 0
        elif key == "LEFT":
            if self.last:
                self.state = "last"
            else:
                self._say("No photos yet", self.hint(C="photo"), "TEXT")
        else:
            self.change("Brightness", 1 if key == "UP" else -1)
            self._note = "Brightness " + self.value("Brightness")

    def _settings_key(self, key):
        rows = self.rows()
        self.row = min(self.row, len(rows) - 1)
        if key == "CANCEL":
            if self.cam:
                self._show()
            else:
                self.state = "start"
        elif key in ("UP", "DOWN"):
            self.row = (self.row + (1 if key == "DOWN" else -1)) % len(rows)
        elif key in ("LEFT", "RIGHT", "CONFIRM"):
            self.change(rows[self.row], -1 if key == "LEFT" else 1)

    def _leave(self):
        self._ring(None)
        self._close()
        self.state = "start"
        self._keys = []
        self.minimise()

    def hint(self, **does):
        if self.inputs:
            return self.inputs.hint(**does)
        return "  ".join("%s: %s" % (k, does[k]) for k in sorted(does, key=lambda k: (k == "F", k != "C", k)))

    def update(self, delta):
        if self.inputs:
            self._keys = self.inputs.keys(delta)
        if self.state == "stopped":
            return
        keys, self._keys = self._keys, []
        for key in keys:
            was = self.state
            self._key(key)
            if self.state != was:
                break               # what was pressed next was meant for the page that has gone
        if self.state == "start":
            if not keys:
                look.load()         # another app may have changed the colours
                self._open()
            return
        if self.state == "saving":
            if keys:
                return              # one frame first, that says so
            self._save()
            if self.inputs:
                self.inputs.flush()     # a C still down from this photo doesn't take the next
            return
        if self.state == "card":
            cards, card = self.choice.look()
            if card or not cards:       # only one is left, or none
                self._show()
            else:
                self.card_no %= len(cards)
            return
        now = time.ticks_ms()
        if self.state == "saved" and time.ticks_diff(now, self._said_at) > SAVED_MS:
            self.state = "preview"
        if self.state == "countdown":
            left = time.ticks_diff(self._count_end, now)
            if left <= 0:
                self.state = "saving"
                return
            secs = TIMERS[self.timer_no]
            self._ring((1, 0.4, 0), lit=max(1, (left * 12 + secs * 999) // (secs * 1000)))
        if self.cam and self.state in ("preview", "saved", "countdown"):
            try:
                self._preview()
            except Exception as e:
                self._lost(e)

    # -- drawing ----------------------------------------------------------
    def _strip_up(self):
        return self.strip_stays or time.ticks_diff(time.ticks_ms(), self._strip_at) < STRIP_MS

    def _band(self, ctx, y):
        """Darkens the bottom of the picture, from y down."""
        ctx.rgba(0, 0, 0, 0.7).rectangle(-120, y, 240, 120 - y).fill()

    def _strip(self, ctx, info, hint):
        """A line about what is on, and the buttons under it: in one row, or two if that is too wide."""
        size = look.tiny()
        ctx.font_size = size
        rows = [hint] if ctx.text_width(hint) <= look.width(84, size) else hint.split("  ")
        ys = (62, 84) if len(rows) == 1 else (46, 66, 86)
        self._band(ctx, ys[0] - 14)
        look.text(ctx, info, ys[0])
        for row, y in zip(rows, ys[1:]):
            look.text(ctx, row, y, "MUTED", size)

    def _picture(self, ctx, picture):
        if picture:
            try:
                ctx.image(picture[0], *picture[1])
            except Exception as e:
                print("camera: can't draw:", repr(e))

    def draw(self, ctx):
        look.clear(ctx)
        state = self.state
        if state == "start":
            look.title(ctx, "Camera")
            look.text(ctx, "Starting..", 0)
        elif state == "error":
            self._draw_error(ctx)
        elif state == "card":
            self._draw_cards(ctx)
        elif state == "settings":
            self._draw_settings(ctx)
        elif state == "last":
            self._picture(ctx, self.last)
            self._strip(ctx, self.last[2][:-4], self.hint(F="back"))
        elif state != "stopped":
            self._draw_main(ctx, state)

    def _draw_main(self, ctx, state):
        self._picture(ctx, self.frame and (self.frame, self._rect))
        if self.grid:
            ctx.rgba(1, 1, 1, 0.5)
            for v in (-40, 40):
                ctx.rectangle(v, -120, 1, 240).fill()
                ctx.rectangle(-120, v, 240, 1).fill()
        if state == "countdown":
            left = max(0, time.ticks_diff(self._count_end, time.ticks_ms()))
            ctx.rgba(0, 0, 0, 0.35).rectangle(-120, -120, 240, 240).fill()
            ctx.rgb(*look.colour("WARN"))
            ctx.line_width = 7
            part = min(1, left / (TIMERS[self.timer_no] * 1000))
            if part > 0.01:
                ctx.begin_path()
                ctx.arc(0, 0, 112, -math.pi / 2, -math.pi / 2 + 2 * math.pi * part, 0).stroke()
            look.text(ctx, str(max(1, (left + 999) // 1000)), -4, size=96)
            look.text(ctx, self.hint(C="stop"), 84, size=look.tiny())
        elif state == "saving":
            self._band(ctx, 48)
            look.text(ctx, "Saving..", 66)
        elif state == "saved":
            what, more, colour = self._said
            rows = more.split("\n")
            y = 58 if len(rows) == 1 else 50
            self._band(ctx, y - 16)
            look.text(ctx, what, y, colour)
            for i, row in enumerate(rows):
                look.text(ctx, row, y + 22 + 19 * i, size=look.tiny())
        elif self._strip_up():
            if self._note and time.ticks_diff(time.ticks_ms(), self._strip_at) < STRIP_MS:
                info = self._note
            else:
                secs = TIMERS[self.timer_no]
                info = self.value("Photo size") + ("   Timer %d s" % secs if secs else "")
            self._strip(ctx, info, self.hint(C="photo", B="settings"))

    def _draw_error(self, ctx):
        look.title(ctx, "Camera")
        if self.error.startswith("no camera"):
            what, rows = "No camera", ("Looked on port %d." % self.port, "Is its cable in?")
        else:
            what, rows = "Camera stopped", (self.error, "Check its cable")
        look.text(ctx, what, -36, "WARN", look.BIG)
        for row, y in zip(rows, (0, 25)):
            look.text(ctx, row, y)
        ctx.font_size = look.tiny()
        for row, y in zip((self.hint(C="try again"), self.hint(B="settings")), (67, 87)):
            look.text(ctx, row, y, "MUTED", look.tiny())

    def _draw_cards(self, ctx):
        look.title(ctx, "Select card")
        look.text(ctx, "for the photos", -68, "MUTED", look.tiny())
        cards = self.choice.cards
        top = max(0, min(self.card_no - 2, len(cards) - 4))
        for i, c in enumerate(cards[top:top + 4]):
            look.line(ctx, c.title, -36 + i * 29, top + i == self.card_no)
        look.hint(ctx, self.hint(C="select"))

    def _draw_settings(self, ctx):
        look.title(ctx, "Settings")
        rows = self.rows()
        row = min(self.row, len(rows) - 1)
        top = max(0, min(row - 2, len(rows) - len(ROW_Y) + 1))      # the last line isn't at the narrow end
        for i, y in enumerate(ROW_Y):
            if top + i == len(rows):
                break
            name = rows[top + i]
            picked = top + i == row
            half = min(109, look.width(y, 26) / 2)
            if picked:
                ctx.rgb(*look.colour("DIM")).rectangle(-half, y - 13, 2 * half, 26).fill()
            edge = half - 6
            ctx.font_size = look.SMALL
            ctx.text_baseline = ctx.MIDDLE
            ctx.text_align = ctx.LEFT
            ctx.rgb(*look.colour("ACCENT" if picked else "TEXT")).move_to(-edge, y).text(name)
            room = 2 * edge - ctx.text_width(name) - 6
            value = self.value(name)
            if picked:
                wide = "< %s >" % value
                value = wide if ctx.text_width(wide) <= room else "<%s>" % look.fit(ctx, value, room - ctx.text_width("<>"))
            else:
                value = look.fit(ctx, value, room)
                ctx.rgb(*look.colour("MUTED"))
            ctx.move_to(edge - ctx.text_width(value), y).text(value)
        if top:
            self._arrow(ctx, -79, -1)
        if top + len(ROW_Y) < len(rows):
            self._arrow(ctx, 68, 1)
        if self.inputs and self.inputs.keyboard:
            look.hint(ctx, "Arrows: change  Esc: back")
        else:
            look.hint(ctx, "E, B: change  F: back")

    def _arrow(self, ctx, y, way):
        ctx.rgb(*look.colour("MUTED")).begin_path()
        ctx.move_to(-6, y - 3 * way).line_to(6, y - 3 * way).line_to(0, y + 3 * way).close_path().fill()


__app_export__ = CameraApp
