"""PC tests for camera.py with a pretend Arducam on a pretend SPI bus."""
import io
import os
import sys
import time
import types
import unittest

# MicroPython bits camera.py imports
machine = types.ModuleType("machine")
class _Pin:
    OUT = 1
    def __init__(self, *a, **k): self.v = k.get("value", 0)
    def __call__(self, v=None):
        if v is None: return self.v
        self.v = v
machine.Pin = _Pin
machine.SPI = machine.SoftSPI = None
sys.modules["machine"] = machine
time.sleep_ms = lambda ms: None
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_add = lambda a, b: a + b
time.ticks_diff = lambda a, b: a - b
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import camera  # noqa: E402


class FakeCam:
    """Talks the Arducam SPI protocol: register reads/writes and burst FIFO."""
    def __init__(self, jpeg, sensor=0x82, pad=40):
        self.regs = {0x40: sensor, 0x44: 0x02, 0x41: 23, 0x42: 3, 0x43: 3, 0x49: 32}
        self.jpeg, self.pad = jpeg, pad
        self.writes = []
        self.cs = _Pin(value=1)
        self.mode = None
        self.fifo = b""

    # bus
    def write(self, data):
        data = bytes(data)
        if self.mode is None:
            cmd = data[0]
            if cmd == 0x3C:
                self.mode, self.pos = "burst", 0
            elif cmd & 0x80:
                self._wreg(cmd & 0x7F, data[1])
            else:
                self.mode = ("read", cmd)

    def readinto(self, buf):
        if self.mode == "burst":
            n = len(buf)
            buf[:] = (self.fifo[self.pos:self.pos + n] + b"\0" * n)[:n]
            self.pos += n
        else:
            buf[0] = self.regs.get(self.mode[1], 0)

    def _wreg(self, reg, val):
        self.writes.append((reg, val))
        if reg == 0x04 and val == 0x02:
            self.fifo = self.jpeg + b"\0" * self.pad
            n = len(self.fifo)
            self.regs.update({0x45: n & 0xFF, 0x46: n >> 8 & 0xFF, 0x47: n >> 16, 0x44: 0x06})
        elif reg == 0x04 and val == 0x01:
            self.regs[0x44] = 0x02
        else:
            self.regs[reg] = val

    def end(self):
        self.mode = None


class CS(_Pin):
    def __init__(self, cam):
        super().__init__(value=1)
        self.cam = cam
    def __call__(self, v=None):
        if v == 1:
            self.cam.end()
        return super().__call__(v)


def make(jpeg=b"\xff\xd8" + bytes(range(256)) * 20 + b"\xff\xd9", **kw):
    fake = FakeCam(jpeg, **kw)
    cam = camera.Camera(spi=fake, cs=CS(fake))
    return cam, fake


class CameraTests(unittest.TestCase):
    def test_start_finds_3mp(self):
        cam, fake = make()
        self.assertEqual(cam.start(), "3MP")
        self.assertIn((0x07, 0x40), fake.writes)
        self.assertIn((0x20, 0x01), fake.writes)
        self.assertEqual(cam.version(), "2023-03-03 v32")

    def test_no_camera(self):
        cam, fake = make(sensor=0xFF)
        with self.assertRaises(camera.CameraError):
            cam.start()

    def test_jpeg_cut_at_end_marker(self):
        jpeg = b"\xff\xd8" + b"\x11" * 9000 + b"\xff\xd9"
        cam, fake = make(jpeg)
        cam.start()
        self.assertEqual(bytes(cam.jpeg()), jpeg)
        self.assertIn((0x21, 0x01), fake.writes)

    def test_end_marker_split_across_chunks(self):
        jpeg = b"\xff\xd8" + b"\x22" * (4096 - 3) + b"\xff\xd9"   # FF last of chunk 1
        cam, fake = make(jpeg)
        cam.start()
        cam.capture()
        out = bytearray()
        self.assertEqual(cam.read_jpeg(out), len(jpeg))
        self.assertEqual(bytes(out), jpeg)

    def test_save_to_file_and_size_written_once(self):
        cam, fake = make()
        cam.start()
        buf = io.BytesIO()
        cam.capture("2048x1536")
        n = cam.read_jpeg(buf)
        self.assertEqual(buf.getvalue(), fake.jpeg)
        self.assertEqual(n, len(fake.jpeg))
        cam.capture("2048x1536")
        self.assertEqual([w for w in fake.writes if w[0] == 0x21], [(0x21, 0x08)])

    def test_read_into_buffer(self):
        jpeg = b"\xff\xd8" + b"\x33" * (4096 - 3) + b"\xff\xd9"   # marker split across chunks
        cam, fake = make(jpeg)
        cam.start()
        cam.capture()
        buf = bytearray(cam.length)
        n = cam.read_into(buf)
        self.assertEqual(bytes(buf[:n]), jpeg)

    def test_not_a_jpeg(self):
        cam, fake = make(b"\x00\x00rubbish")
        cam.start()
        cam.capture()
        with self.assertRaises(camera.CameraError):
            cam.read_jpeg(bytearray())

    def test_levels_and_settings(self):
        cam, fake = make()
        cam.start()
        cam.brightness(4); cam.brightness(-4); cam.ev(0); cam.contrast(-1)
        self.assertEqual([v for r, v in fake.writes if r == 0x22], [7, 8])
        self.assertEqual(fake.regs[0x25], 0)
        self.assertEqual(fake.regs[0x23], 2)
        cam.effect("mono"); self.assertEqual(fake.regs[0x27], 4)

    def test_manual_exposure_and_gain(self):
        cam, fake = make()
        cam.start()
        cam.exposure(0x12345)
        cam.gain(300)
        w = fake.writes
        self.assertEqual(w[-7:], [(0x30, 1), (0x33, 1), (0x34, 0x23), (0x35, 0x45),
                                  (0x30, 0), (0x31, 1), (0x32, 44)])
        cam.auto()
        self.assertEqual(fake.writes[-3:], [(0x30, 0x80), (0x30, 0x81), (0x30, 0x82)])


if __name__ == "__main__":
    unittest.main()
