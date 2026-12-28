# Arducam Mega (B0400, 3MP) driver for the Tildagon badge.
#
# The badge's two hardware SPI hosts belong to the screen and the SD card
# hexpansion, so the camera normally uses software SPI on its port's HS pins.
# Hardware SPI is tried first (it is free when no SD card is mounted).
#
# Register protocol from Arducam's C SDK (Arducam_Mega) and Core Electronics'
# MIT-licensed MicroPython driver (CE-Arducam-MicroPython):
#   write: CS low, (reg | 0x80), value, CS high
#   read:  CS low, reg, one dummy byte, value, CS high
import time
from machine import Pin, SPI, SoftSPI

# Hexpansion port -> GPIOs (HS_F, HS_G, HS_H, HS_I) = (MOSI, CS, SCK, MISO)
PORT_PINS = {
    1: (39, 40, 41, 42), 2: (35, 36, 37, 38), 3: (34, 33, 47, 48),
    4: (11, 14, 13, 12), 5: (18, 16, 15, 17), 6: (3, 4, 5, 6),
}

_RESET, _RESET_ON = 0x07, 0x40
_POWER = 0x02
_DEBUG_ADDR, _DEVICE_ADDR = 0x0A, 0x78
_FORMAT, _JPEG = 0x20, 0x01
_SIZE = 0x21
_BRIGHTNESS, _CONTRAST, _SATURATION, _EV = 0x22, 0x23, 0x24, 0x25
_WB, _EFFECT, _SHARPNESS, _QUALITY = 0x26, 0x27, 0x28, 0x2A
_AUTO = 0x30                    # bit 7 = on; low bits: 0 gain, 1 exposure, 2 white balance
_GAIN_HI, _GAIN_LO = 0x31, 0x32
_EXP = (0x33, 0x34, 0x35)       # exposure bits 19-16, 15-8, 7-0
_FIFO, _FIFO_CLEAR, _FIFO_START = 0x04, 0x01, 0x02
_LEN = (0x45, 0x46, 0x47)
_BURST = 0x3C
_ID, _YEAR, _MONTH, _DAY, _FPGA = 0x40, 0x41, 0x42, 0x43, 0x49
_STATE = 0x44                   # bits 0-1 == 2: idle; bit 2: capture done

try:
    try:
        from .fastspi import find_end
    except ImportError:
        from fastspi import find_end
except ImportError:             # no viper (PC tests)
    def find_end(buf, start, stop):
        i = bytes(buf[start:stop]).find(b"\xff\xd9")
        return start + i + 2 if i >= 0 else -1

SENSORS = {0x81: "5MP", 0x82: "3MP", 0x83: "5MP", 0x84: "3MP"}

SIZES = {                       # name -> register value (3MP / legacy table)
    "96x96": 0x0A, "128x128": 0x0B, "320x240": 0x01, "320x320": 0x0C,
    "640x480": 0x02, "1280x720": 0x04, "1600x1200": 0x06,
    "1920x1080": 0x07, "2048x1536": 0x08,
}

# -N .. +N levels as the camera encodes them (0, +1=1, -1=2, +2=3, -2=4 ...)
def _level(n):
    return 0 if n == 0 else (2 * n - 1 if n > 0 else -2 * n)

EFFECTS = {"normal": 0, "cool": 1, "warm": 2, "mono": 4, "negative": 5,
           "green": 6, "yellow": 9}
WHITE_BALANCE = {"auto": 0, "sunny": 1, "office": 2, "cloudy": 3, "home": 4}
QUALITY = {"high": 0, "medium": 1, "low": 2}


class CameraError(Exception):
    pass


class Camera:
    def __init__(self, port=5, baud=20_000_000, spi=None, cs=None):
        if spi is not None:     # tests pass a pretend bus
            self.spi, self.cs, self.bus = spi, cs, "test"
        else:
            mosi, csn, sck, miso = PORT_PINS[port]
            self.cs = Pin(csn, Pin.OUT, value=1)
            self.spi, self.bus = None, "soft"
            for host in (1, 2):
                try:
                    self.spi = SPI(host, baudrate=baud, sck=Pin(sck),
                                   mosi=Pin(mosi), miso=Pin(miso))
                    self.bus = "SPI(%d)" % host
                    break
                except (OSError, ValueError):
                    pass
            if self.spi is None:
                self.spi = SoftSPI(baudrate=baud, sck=Pin(sck),
                                   mosi=Pin(mosi), miso=Pin(miso))
                try:
                    try:
                        from .fastspi import FastRead
                    except ImportError:
                        from fastspi import FastRead
                    self.fast = FastRead(sck, mosi, miso)
                    self.bus = "soft+viper"
                except ImportError:
                    pass
        if not hasattr(self, "fast"):
            self.fast = None
        self._b1 = bytearray(1)
        self._b2 = bytearray(2)
        self.size = None
        self.length = 0

    # -- registers --------------------------------------------------------
    def write(self, reg, val):
        self._b2[0] = reg | 0x80
        self._b2[1] = val
        self.cs(0)
        self.spi.write(self._b2)
        self.cs(1)

    def read(self, reg):
        self._b2[0] = reg & 0x7F
        self._b2[1] = 0
        self.cs(0)
        self.spi.write(self._b2)        # register + dummy byte
        self.spi.readinto(self._b1)
        self.cs(1)
        return self._b1[0]

    def wait_idle(self, ms=1000):
        end = time.ticks_add(time.ticks_ms(), ms)
        while (self.read(_STATE) & 0x03) != 0x02:
            if time.ticks_diff(end, time.ticks_ms()) < 0:
                raise CameraError("camera busy")
            time.sleep_ms(1)

    def set(self, reg, val):
        self.write(reg, val)
        self.wait_idle()

    # -- start ------------------------------------------------------------
    def start(self):
        """Wake and reset the camera; returns its sensor name ("3MP"). Raises
        CameraError when nothing answers."""
        for n in range(3):
            self.sleep(False)       # it may still be asleep from the last time
            self.write(_RESET, _RESET_ON)
            time.sleep_ms(100)
            try:
                self.wait_idle(1000)
                break
            except CameraError:
                if n == 2:
                    raise CameraError("no camera")
        sid = self.read(_ID)
        if sid not in SENSORS:
            raise CameraError("no camera (id 0x%02x)" % sid)
        self.sensor = SENSORS[sid]
        self.set(_DEBUG_ADDR, _DEVICE_ADDR)
        self.set(_FORMAT, _JPEG)
        self.size = None
        return self.sensor

    def version(self):
        return "20%02d-%02d-%02d v%d" % (self.read(_YEAR) & 0x3F, self.read(_MONTH) & 0x0F,
                                         self.read(_DAY) & 0x1F, self.read(_FPGA))

    # -- settings ---------------------------------------------------------
    def auto(self, gain=True, exposure=True, white_balance=True):
        for bit, on in ((0, gain), (1, exposure), (2, white_balance)):
            self.set(_AUTO, (0x80 if on else 0) | bit)

    def exposure(self, lines):
        """Manual exposure (0..0xFFFFF); turns auto exposure off."""
        self.set(_AUTO, 1)
        self.set(_EXP[0], (lines >> 16) & 0x0F)
        self.set(_EXP[1], (lines >> 8) & 0xFF)
        self.set(_EXP[2], lines & 0xFF)

    def gain(self, value):
        """Manual gain (0..1023); turns auto gain off."""
        self.set(_AUTO, 0)
        self.set(_GAIN_HI, (value >> 8) & 0x03)
        self.set(_GAIN_LO, value & 0xFF)

    def brightness(self, n):    # -4..4
        self.set(_BRIGHTNESS, _level(n))

    def contrast(self, n):      # -3..3
        self.set(_CONTRAST, _level(n))

    def saturation(self, n):    # -3..3
        self.set(_SATURATION, _level(n))

    def ev(self, n):            # -3..3
        self.set(_EV, _level(n))

    def effect(self, name):
        self.set(_EFFECT, EFFECTS[name])

    def white_balance(self, name):
        self.set(_WB, WHITE_BALANCE[name])

    def quality(self, name):
        self.set(_QUALITY, QUALITY[name])

    def sleep(self, on=True):
        """Low power between uses (3MP: power register 7 = off, 5 = on)."""
        self.write(_POWER, 0x07 if on else 0x05)
        time.sleep_ms(5 if on else 100)

    # -- pictures ---------------------------------------------------------
    def start_capture(self, size="320x240"):
        """Start taking a picture and return at once (the camera works on its
        own); finish_capture() waits for it."""
        if size != self.size:
            self.set(_SIZE, SIZES[size])
            self.size = size
        self.write(_FIFO, _FIFO_CLEAR)
        self.wait_idle()
        self.write(_FIFO, _FIFO_START)

    def finish_capture(self, timeout_ms=3000):
        """Wait for the picture; returns the camera's buffer length (the JPEG
        is that long or a little shorter)."""
        end = time.ticks_add(time.ticks_ms(), timeout_ms)
        while not self.read(_STATE) & 0x04:
            if time.ticks_diff(end, time.ticks_ms()) < 0:
                raise CameraError("capture timed out")
            time.sleep_ms(2)
        n = self.read(_LEN[0]) | self.read(_LEN[1]) << 8 | self.read(_LEN[2]) << 16
        if not 0 < n < 0x800000:
            raise CameraError("bad picture length %d" % n)
        self.length = n
        return n

    def capture(self, size="320x240", timeout_ms=3000):
        """Take a picture; returns the camera's buffer length."""
        self.start_capture(size)
        return self.finish_capture(timeout_ms)

    def read_jpeg(self, out, chunk=4096):
        """Read the last picture; out is a file opened "wb" or a bytearray.
        Stops at the JPEG end marker. Returns the JPEG length."""
        n = self.length
        buf = bytearray(chunk)
        mv = memoryview(buf)
        got = 0
        prev = 0
        self.cs(0)
        try:
            self._b2[0] = _BURST
            self._b2[1] = 0
            self.spi.write(self._b2)    # command + dummy byte
            readinto = self.fast.readinto if self.fast else self.spi.readinto
            while got < n:
                k = min(chunk, n - got)
                readinto(mv[:k])
                if got == 0 and buf[0:2] != b"\xff\xd8":
                    raise CameraError("not a JPEG")
                if prev == 0xFF and buf[0] == 0xD9:
                    end = 1
                else:
                    end = bytes(mv[:k]).find(b"\xff\xd9")
                    end = end + 2 if end >= 0 else -1
                keep = end if end >= 0 else k
                self._put(out, mv[:keep])
                got += keep
                if end >= 0:
                    return got
                prev = buf[k - 1]
        finally:
            self.cs(1)
        return got

    def read_into(self, buf, chunk=4096):
        """Read the last picture straight into buf (at least self.length
        bytes long); returns the JPEG length. No copies: the fast way."""
        n = self.length
        mv = memoryview(buf)
        got = 0
        readinto = self.fast.readinto if self.fast else self.spi.readinto
        self.cs(0)
        try:
            self._b2[0] = _BURST
            self._b2[1] = 0
            self.spi.write(self._b2)
            while got < n:
                k = min(chunk, n - got)
                readinto(mv[got:got + k])
                if got == 0 and (buf[0] != 0xFF or buf[1] != 0xD8):
                    raise CameraError("not a JPEG")
                end = find_end(buf, max(0, got - 1), got + k)
                got += k
                if end >= 0:
                    return end
        finally:
            self.cs(1)
        return got

    @staticmethod
    def _put(out, data):
        if isinstance(out, bytearray):
            out.extend(data)
        else:
            out.write(data)

    def jpeg(self, size="320x240"):
        """Capture and return a JPEG as a bytearray (small sizes only)."""
        self.capture(size)
        out = bytearray()
        self.read_jpeg(out)
        return out

    def save(self, path, size="2048x1536"):
        """Capture and write straight to a file; returns its length."""
        self.capture(size)
        with open(path, "wb") as f:
            return self.read_jpeg(f)

    def close(self):
        try:
            self.spi.deinit()
        except Exception:
            pass
