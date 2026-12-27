"""Leaving Camera and opening it again. The pretend camera takes no notice of a reset while it is asleep,
and stays busy if it was put to sleep halfway through a picture. Run: python3 tests/test_reopen.py"""
import test_app
import time

camera = test_app.importlib.import_module("camapp.camera")
NOW = [0]
time.ticks_ms = lambda: NOW[0]
time.sleep_ms = lambda ms: NOW.__setitem__(0, NOW[0] + ms)
time.ticks_diff, time.ticks_add = lambda a, b: a - b, lambda a, b: a + b


class Chip:
    """The camera itself: it stays the same while Camera objects come and go."""
    asleep = stuck = False
    done, deaf, bad_sleeps = 0, 0, 0

    def write(self, reg, val):
        if reg == 0x02:
            if val == 0x07 and NOW[0] < self.done:
                self.stuck, self.bad_sleeps = True, self.bad_sleeps + 1
            self.asleep = val == 0x07
        elif self.asleep:
            pass
        elif reg == 0x07:
            if self.deaf:
                self.deaf -= 1
            else:
                self.stuck = False
        elif reg == 0x04 and val == 0x02:
            self.done = NOW[0] + 80

    def read(self, reg):
        NOW[0] += 1
        if self.asleep or self.stuck or self.deaf:
            return 0
        if reg == 0x44:
            return 0x02 | (0x04 if NOW[0] >= self.done else 0)
        return {0x40: 0x82, 0x45: 4}.get(reg, 0)


chip = Chip()


class Cam(camera.Camera):
    def __init__(self, port=5):
        self.size, self.length = None, 0
        self.write, self.read = chip.write, chip.read

    def close(self):
        pass


test_app.camera_app.Camera = Cam
assert 0x82 in camera.SENSORS
a = test_app.camera_app.CameraApp()
for n in range(20):
    a._open()
    assert a.state != "error", "opening it for time %d: %s" % (n + 1, a.error)
    a.cam.start_capture()
    a._pending = True                   # F is pressed while the next picture is under way
    a._close()
    assert chip.asleep and not chip.bad_sleeps, "put to sleep halfway through a picture"
chip.deaf = 1                           # misses one reset
a._open()
assert a.state != "error"
a._close()
chip.deaf, t = 99, NOW[0]               # no camera: says so, soon
a._open()
assert a.state == "error" and "no camera" in a.error and NOW[0] - t < 5000, (a.error, NOW[0] - t)
print("ok reopen")
