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


class Flow(unittest.TestCase):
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
            real = camera_app.sd_cards
            camera_app.sd_cards = lambda: [d]
            try:
                a.update(0)
                self.assertEqual(a.state, "saving")
                a.update(0)
            finally:
                camera_app.sd_cards = real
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

    def test_cards(self):
        fake = types.ModuleType("vfs")
        sys.modules["vfs"] = fake
        try:
            for names, want in ((["/sdcard"], "/sdcard"), (["/sdcard_1"], "/sdcard_1"),
                                (["/sdcard_6_2", "/sdcard_5"], "/sdcard_5")):
                fake.mount = lambda: [(None, p) for p in ["/", "/hexpansion_6"] + names]
                self.assertEqual(camera_app.sd_folder("/DCIM"), want + "/DCIM")
            fake.mount = lambda: [(None, "/")]
            self.assertIsNone(camera_app.sd_folder("/DCIM"))
        finally:
            del sys.modules["vfs"]
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/b/DCIM")
            real, camera_app.sd_cards = camera_app.sd_cards, lambda: [d + "/a", d + "/b"]
            try:
                self.assertEqual(camera_app.sd_folder("/DCIM"), d + "/b/DCIM")    # the one in use
            finally:
                camera_app.sd_cards = real


if __name__ == "__main__":
    unittest.main()
