"""PC tests for app.py: photo names and the shutter/timer flow."""
import os
import sys
import tempfile
import types
import unittest

import test_camera  # noqa: F401  (sets up the pretend machine/time modules)
import time

app_mod = types.ModuleType("app")
class _App:
    def minimise(self): self.minimised = True
app_mod.App = _App
sys.modules["app"] = app_mod
MOUNTS, SET = [], {}
sys.modules["vfs"] = types.SimpleNamespace(mount=lambda *a: [(0, "/")] + [(0, p) for p in MOUNTS])
sys.modules["settings"] = types.SimpleNamespace(get=lambda k, d=None: SET.get(k, d), set=SET.__setitem__,
                                                save=lambda: None)

ROOT = os.path.join(os.path.dirname(__file__), "..")
pkg = types.ModuleType("camapp"); pkg.__path__ = [ROOT]
sys.modules["camapp"] = pkg
import importlib  # noqa: E402
camera_app = importlib.import_module("camapp.app")


class Names(unittest.TestCase):
    def test_next_name(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(camera_app.next_name(d), "IMG_0001.JPG")
            for n in ("IMG_0001.JPG", "IMG_0041.jpg", "IMG_XX.JPG", "other.jpg"):
                open(os.path.join(d, n), "w").close()
            self.assertEqual(camera_app.next_name(d), "IMG_0042.JPG")
        self.assertEqual(camera_app.next_name("/no/such/folder"), "IMG_0001.JPG")


class FakeCam:
    def __init__(self): self.saved = []
    length = 4
    def jpeg(self, size): return b"\xff\xd8\xff\xd9"
    def start_capture(self, size): self.started = getattr(self, "started", 0) + 1
    def finish_capture(self): return 4
    def read_jpeg(self, out): out.write(b"\xff\xd8\xff\xd9"); return 4
    def read_into(self, buf): buf[:4] = b"\xff\xd8\xff\xd9"; return 4
    def save(self, path, size): self.saved.append((path, size)); return 4
    def sleep(self, on): pass
    def brightness(self, n): self.told = getattr(self, "told", []) + [("brightness", n)]
    def effect(self, n): self.told = getattr(self, "told", []) + [("effect", n)]
    def close(self): pass


class Ctx:
    """Takes any drawing, and keeps the words."""
    CENTER = MIDDLE = LEFT = 0
    def __init__(self): self.words, self.images = [], []
    def __getattr__(self, name): return lambda *a: self
    def text_width(self, t): return 6.4 * len(t)
    def image(self, path, *a): self.images.append(path)
    def text(self, t): self.words.append(t); return self


NOW = [1000]
camera_app.time = types.SimpleNamespace(ticks_ms=lambda: NOW[0], ticks_diff=lambda a, b: a - b, ticks_add=lambda a, b: a + b)


class Flow(unittest.TestCase):
    def setUp(self):
        SET.clear()
        camera_app.look._set = 0
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = camera_app.RAM = tmp.name
        self.addCleanup(self.cards, {})

    def make(self):
        a = camera_app.CameraApp()
        a.cam = FakeCam()
        a._ram = lambda: True
        a._show()
        return a

    def press(self, a, *keys):
        """Each in a frame of its own; the words on the screen after the last."""
        for k in keys:
            a._keys = [k]
            a.update(0)
        return self.screen(a).words

    def screen(self, a):
        c = Ctx()
        a.draw(c)
        return c

    def one_card(self):
        self.cards({self.dir: ""})
        camera_app.sdcards.label.SD_PREFIX = self.dir

    def test_preview_starts_next_capture_and_writes_frame(self):
        a = self.make()
        a.update(0)
        self.assertTrue(a._pending)
        self.assertEqual(a.cam.started, 2)      # this frame and the next
        path, n = a.frame.split("?")
        self.assertEqual(open(path, "rb").read(), b"\xff\xd8\xff\xd9")
        a.update(0)
        self.assertNotEqual(a.frame.split("?")[1], n)   # new name for ctx's cache
        self.assertEqual(a.cam.started, 3)      # next one only

    def test_shutter_saves_after_one_frame_of_saving(self):
        a = self.make()
        self.one_card()
        a.update(0)
        self.assertIn("Saving..", self.press(a, "CONFIRM"))
        self.assertEqual(a.cam.saved, [])
        a.update(0)
        self.assertEqual(a.cam.saved, [(self.dir + "/DCIM/IMG_0001.JPG", "2048x1536")])
        self.assertEqual(self.screen(a).words, ["Saved", "IMG_0001"])
        NOW[0] += 3100
        a.update(0)
        self.assertEqual((a.state, self.screen(a).words), ("preview", []))

    def test_last_photo(self):
        a = self.make()
        self.one_card()
        a.update(0)
        self.assertEqual(self.press(a, "LEFT"), ["No photos yet", "C: photo"])
        self.press(a, "CONFIRM")
        a.update(0)
        self.assertIn("IMG_0001", self.press(a, "LEFT"))
        self.assertTrue(self.screen(a).images[0].startswith(self.dir + "/last.jpg?"))
        started = a.cam.started
        a.update(0)
        self.assertEqual((a.state, a.cam.started), ("last", started))      # the camera rests
        self.press(a, "CANCEL")
        self.assertEqual(a.state, "preview")

    def test_not_saved(self):
        for error, says in ((OSError(28, "ENOSPC"), "Card is full"), (OSError(5, "EIO"), "Try again")):
            a = self.make()
            self.one_card()
            def save(path, size): raise error
            a.cam.save = save
            self.press(a, "CONFIRM")
            a.update(0)
            self.assertEqual(self.screen(a).words, ["Not saved", says])
            self.assertIsNone(a.last)

    def test_timer_counts_down_then_saves(self):
        a = self.make()
        a.timer_no = 1      # 3 s
        self.assertEqual(self.press(a, "CONFIRM"), ["3", "C: stop"])
        NOW[0] += 2100
        a.update(0)
        self.assertEqual(self.screen(a).words[0], "1")
        NOW[0] += 1000
        a.update(0)
        self.assertEqual(a.state, "saving")
        for stop in ("CONFIRM", "CANCEL"):      # either stops it, and nothing is taken
            a._show()
            self.press(a, "CONFIRM", stop)
            self.assertEqual((a.state, a.cam.saved, getattr(a, "minimised", False)), ("preview", [], False))

    def test_strip(self):
        a = self.make()
        self.assertEqual(self.screen(a).words, ["3MP", "C: photo  B: settings"])
        NOW[0] += 2900
        self.assertTrue(self.screen(a).words)
        NOW[0] += 200
        self.assertEqual(self.screen(a).words, [])
        self.assertEqual(self.press(a, "UP")[0], "Brightness +1")          # any button brings it back
        NOW[0] += 3100
        a.change("Show strip", 1)
        self.assertEqual((a.value("Show strip"), self.screen(a).words[0]), ("Always", "3MP"))
        self.assertTrue(camera_app.CameraApp().strip_stays)                 # and it is kept
        a.change("Self-timer", 1)
        self.assertEqual(self.screen(a).words[0], "3MP   Timer 3 s")

    def test_brightness(self):
        a = self.make()
        self.press(a, *["UP"] * 6)
        self.assertEqual((a.level, a.cam.told), (4, [("brightness", n) for n in (1, 2, 3, 4)]))
        self.press(a, *["DOWN"] * 5)
        self.assertEqual((a.level, SET["camera_brightness"]), (-1, -1))

    def test_settings(self):
        a = self.make()
        words = self.press(a, "RIGHT")
        self.assertEqual(words[:5], ["Settings", "Photo size", "< 3MP >", "Self-timer", "Off"])
        started = getattr(a.cam, "started", 0)
        self.press(a, "RIGHT", "DOWN", "CONFIRM", "DOWN", "DOWN", "RIGHT", "DOWN", "RIGHT", "DOWN", "DOWN", "LEFT")
        self.assertEqual([a.value(r) for r in a.rows()],
                         ["1080p", "3 s", "0", "Black/white", "On", "3 s", "Sharp", "5", "Normal"])
        self.assertEqual(a.cam.told, [("effect", "mono")])
        self.assertEqual(getattr(a.cam, "started", 0), started)             # no preview meanwhile
        b = camera_app.CameraApp()
        self.assertEqual([b.value(r) for r in b.rows()], [a.value(r) for r in a.rows()])
        self.press(a, "CANCEL")
        self.assertEqual((a.state, a.cam.closed if hasattr(a.cam, "closed") else 0), ("preview", 0))
        self.press(a, "RIGHT", "UP")
        self.assertEqual(a.row, len(a.rows()) - 1)      # round to the end
        self.press(a, "RIGHT")
        self.assertEqual((a.value("Colours"), SET["app_colours"]), ("High contrast", "contrast"))

    def test_port(self):
        a = self.make()
        opened = []
        a._open = lambda: opened.append(a.port)
        a.cam, a.state, a.error = None, "error", "no camera"
        self.assertIn("Looked on port 5.", self.screen(a).words)
        self.assertIn("< 5 >", self.press(a, "RIGHT"))
        self.press(a, "RIGHT", "RIGHT")
        self.assertEqual((a.port, opened), (1, []))                         # 6, then round to 1
        self.press(a, "CANCEL")
        a.update(0)
        self.assertEqual((opened, SET["camera_port"]), ([1], 1))

    def test_camera_lost(self):
        a = self.make()
        def lost(): raise camera_app.CameraError("capture timed out")
        a.cam.finish_capture = lost
        a.update(0)
        self.assertEqual((a.state, a.cam), ("error", None))
        self.assertIn("Camera stopped", self.screen(a).words)
        self.press(a, "CANCEL")
        self.assertTrue(a.minimised)

    def test_no_sd_card(self):
        a = self.make()
        a.state = "saving"
        a.update(0)
        self.assertEqual(a._said[0], "No SD card")
        self.assertEqual(a.cam.saved, [])

    def cards(self, names):
        """Which cards are in: {"/sdcard_5": "MUSIC", ...}"""
        lab = camera_app.sdcards.label
        lab.SD_PREFIX = "/sdcard"
        MOUNTS[:] = list(names)
        lab.device, lab.read = lambda path, apps: path, lambda dev: names[dev]

    def test_dev_stop_gives_everything_back(self):
        a = self.make()
        closed, gone = [], []
        a.cam.close = lambda: closed.append(1)
        a._ram_ok, a.frame = True, "/camera_ram/p0.jpg?1"
        a._open = lambda: self.fail("it opened the camera again")
        real, camera_app.vfs = camera_app.vfs, types.SimpleNamespace(umount=gone.append)
        try:
            a.dev_stop()
            a.update(0)
            a.draw(Ctx())
            a.dev_stop()                # nothing left: no harm
        finally:
            camera_app.vfs = real
        self.assertEqual((closed, gone, a.cam), ([1], [camera_app.RAM], None))

    def test_asks_for_a_card_once(self):
        a = self.make()
        real = os.mkdir, os.listdir
        os.mkdir = lambda p: None
        os.listdir = lambda p: ["IMG_0007.JPG"] if p == "/sdcard_6_1/DCIM" else real[1](p)
        a._preview = lambda: None
        try:
            self.cards({"/sdcard_5": ""})
            a._ask()
            self.assertEqual((a.state, "Card" in a.rows()), ("preview", False))     # one: nothing to ask
            self.cards({"/sdcard_5": "MUSIC", "/sdcard_6_1": "PHOTOS"})
            self.press(a, "CONFIRM")
            a.update(0)
            self.assertEqual((a.state, a.card_no, a.cam.saved), ("card", 1, []))    # on the one with photos
            self.assertEqual(self.screen(a).words[2:4], ["MUSIC (5)", "PHOTOS (6_1)"])
            self.press(a, "DOWN", "UP", "CONFIRM")
            self.assertEqual((a.state, a.cam.saved), ("preview", []))               # chosen, no photo yet
            self.press(a, "CONFIRM")
            a.update(0)
            self.assertEqual(a.cam.saved[-1][0], "/sdcard_6_1/DCIM/IMG_0008.JPG")
            self.assertEqual(self.screen(a).words, ["Saved", "IMG_0008", "PHOTOS (6_1)"])
            b = self.make()
            b._ask()
            self.assertEqual((b.state, b.value("Card")), ("preview", "PHOTOS (6_1)"))    # remembered
            b.change("Card", 1)
            self.assertEqual(b.value("Card"), "MUSIC (5)")                           # changed in the settings
            self.cards({"/sdcard_1_1": "NEW", "/sdcard_6_1": "PHOTOS"})              # that one was taken out
            b.state = "saving"
            b.update(0)
            self.assertEqual((b.state, b.cam.saved), ("card", []))                   # asks, saves nowhere else
            self.cards({"/sdcard_6_1": "PHOTOS"})
            b.update(0)
            self.assertEqual(b.state, "preview")
            self.cards({"/sdcard_5": "", "/sdcard_6": ""})
            b.state = "card"
            self.cards({})
            self.press(b, "DOWN")                                                    # all taken out while it asks
            self.assertEqual(b.state, "preview")
        finally:
            os.mkdir, os.listdir = real


if __name__ == "__main__":
    unittest.main()
