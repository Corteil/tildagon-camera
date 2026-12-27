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
    def close(self): pass


class Ctx:
    """Takes any drawing, and keeps the words."""
    CENTER = MIDDLE = 0
    def __init__(self): self.words = []
    def __getattr__(self, name): return lambda *a: self
    def text(self, t): self.words.append(t); return self


class Flow(unittest.TestCase):
    def setUp(self):
        SET.clear()

    def make(self):
        a = camera_app.CameraApp()
        a.cam = FakeCam()
        a.state = "preview"
        a._ram = lambda: True
        return a

    def test_preview_starts_next_capture_and_writes_frame(self):
        a = self.make()
        with tempfile.TemporaryDirectory() as d:
            camera_app.RAM = d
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
        presses = ["CONFIRM"]
        a._pressed = lambda n: bool(presses) and presses[0] == n and presses.pop(0)
        with tempfile.TemporaryDirectory() as d:
            camera_app.RAM = d
            self.cards({d: ""})
            camera_app.sdcards.label.SD_PREFIX = d
            try:
                a.update(0)
                self.assertEqual(a.state, "saving")
                a.update(0)
            finally:
                self.cards({})
            self.assertEqual(a.cam.saved, [(d + "/DCIM/IMG_0001.JPG", "2048x1536")])
            self.assertEqual(a.state, "saved")

    def test_timer_counts_down_then_saves(self):
        a = self.make()
        a.timer_no = 1      # 3 s
        presses = ["CONFIRM"]
        a._pressed = lambda n: bool(presses) and presses[0] == n and presses.pop(0)
        with tempfile.TemporaryDirectory() as d:
            camera_app.RAM = d
            for i in (0, 1):
                open("%s/p%d.jpg" % (d, i), "wb").write(bytes(64))
            a.update(0)
            self.assertEqual(a.state, "countdown")
            a._count_end = time.ticks_ms() - 1
            a.update(0)
            self.assertEqual(a.state, "saving")

    def test_settings_row(self):
        a = self.make()
        presses = ["RIGHT", "DOWN", "RIGHT", "DOWN", "RIGHT", "UP", "UP", "UP", "LEFT"]
        a._pressed = lambda n: bool(presses) and presses[0] == n and presses.pop(0)
        with tempfile.TemporaryDirectory() as d:
            camera_app.RAM = d
            for i in range(len(presses) + 2):
                a.update(0)
        self.assertEqual(presses, [])
        self.assertEqual(a.value("Photo"), "1080p")
        self.assertEqual(a.value("Timer"), "3 s")
        self.assertEqual(a.value("Preview"), "Fast")   # Sharp, then three UPs wrap to Preview, LEFT back to Fast
        self.assertEqual(a.row, 2)
        self.assertEqual(a.timer_no, 1)

    def test_no_sd_card(self):
        a = self.make()
        a.state = "saving"
        a.update(0)
        self.assertEqual(a._saved_name, "No SD card")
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
        presses = []
        a._pressed = lambda n: bool(presses) and presses[0] == n and bool(presses.pop(0))
        real = os.mkdir, os.listdir
        os.mkdir = lambda p: None
        os.listdir = lambda p: ["IMG_0007.JPG"] if p == "/sdcard_6_1/DCIM" else real[1](p)
        a._preview = lambda: None
        try:
            self.cards({"/sdcard_5": ""})
            a._ask()
            self.assertEqual((a.state, a._rows()), ("preview", camera_app.ROWS))    # one: nothing to ask
            self.cards({"/sdcard_5": "MUSIC", "/sdcard_6_1": "PHOTOS"})
            presses[:] = ["CONFIRM"]
            a.update(0)
            a.update(0)
            self.assertEqual((a.state, a.card_no, a.cam.saved), ("card", 1, []))    # on the one with photos
            ctx = Ctx()
            a.draw(ctx)
            self.assertEqual(ctx.words[1:3], ["MUSIC (5)", "> PHOTOS (6_1) <"])
            presses[:] = ["DOWN", "UP", "CONFIRM"]
            for _ in range(3):
                a.update(0)
            self.assertEqual((a.state, a.cam.saved), ("preview", []))               # chosen, no photo yet
            presses[:] = ["CONFIRM"]
            a.update(0)
            a.update(0)
            self.assertEqual(a.cam.saved[-1][0], "/sdcard_6_1/DCIM/IMG_0008.JPG")
            self.assertEqual((a._saved_name, a._saved_to), ("IMG_0008.JPG saved", "to PHOTOS (6_1)"))
            ctx = Ctx()
            a.draw(ctx)
            self.assertIn("to PHOTOS (6_1)", ctx.words)
            b = self.make()
            b._ask()
            self.assertEqual((b.state, b.value("Card")), ("preview", "PHOTOS (6_1)"))    # remembered
            b.row = 3
            b._change(1)
            self.assertEqual(b.value("Card"), "MUSIC (5)")                           # changed in the settings
            self.cards({"/sdcard_1_1": "NEW", "/sdcard_6_1": "PHOTOS"})              # that one was taken out
            b.state = "saving"
            b.update(0)
            self.assertEqual((b.state, b.cam.saved), ("card", []))                   # asks, saves nowhere else
            self.cards({"/sdcard_6_1": "PHOTOS"})
            b.update(0)
            self.assertEqual((b.state, b._rows()[b.row % len(b._rows())]), ("preview", "Photo"))
            self.cards({})
            b.state = "saving"
            b.update(0)
            self.assertEqual(b._saved_name, "No SD card")
        finally:
            os.mkdir, os.listdir = real
            self.cards({})


if __name__ == "__main__":
    unittest.main()
