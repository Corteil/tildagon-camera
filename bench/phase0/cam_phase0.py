# Camera Phase 0: bench test of the Arducam Mega 3MP (B0400) in hexpansion port 5.
# Runs on the badge (badge dev run cam_phase0.py). Prints what it finds; saves a
# small JPEG to flash and a full-size one to the SD card.
#
# Protocol from Core Electronics' MIT-licensed MicroPython driver
# (github.com/CoreElectronics/CE-Arducam-MicroPython), checked against
# Arducam's C SDK: write = (reg | 0x80, value); read = reg, a dummy byte, value.
import gc
import os
import time
from machine import Pin, SPI, SoftSPI

# Port 5 (E): HS_F=18 MOSI, HS_G=16 CS, HS_H=15 SCK, HS_I=17 MISO
MOSI, CS, SCK, MISO = 18, 16, 15, 17

REG_RESET, RESET_ON = 0x07, 0x40
REG_SENSOR_ID = 0x40
REG_STATE = 0x44            # bits 0-1: 2 = idle; bit 2 (in ARDUCHIP_TRIG 0x44) = capture done
REG_DEBUG_ADDR, DEVICE_ADDR = 0x0A, 0x78
REG_FORMAT, FMT_JPEG = 0x20, 0x01
REG_RESOLUTION = 0x21
RES = {"320x240": 0x01, "640x480": 0x02, "1280x720": 0x04, "1600x1200": 0x06,
       "1920x1080": 0x07, "2048x1536": 0x08, "96x96": 0x0A, "128x128": 0x0B}
REG_FIFO, FIFO_CLEAR, FIFO_START = 0x04, 0x01, 0x02
CAP_DONE = 0x04
FIFO_SIZE = (0x45, 0x46, 0x47)
BURST_READ = 0x3C
SENSORS = {0x81: "5MP", 0x82: "3MP", 0x83: "5MP", 0x84: "3MP"}

spi = None
cs = Pin(CS, Pin.OUT, value=1)


def open_spi(baud):
    global spi
    errors = []
    for host in (1, 2):
        try:
            spi = SPI(host, baudrate=baud, polarity=0, phase=0,
                      sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
            return host, errors
        except Exception as e:
            errors.append("SPI(%d): %r" % (host, e))
    spi = SoftSPI(baudrate=baud, polarity=0, phase=0, sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
    return "soft", errors


def wreg(reg, val):
    cs(0)
    spi.write(bytes((reg | 0x80, val)))
    cs(1)
    time.sleep_ms(1)


def rreg(reg):
    cs(0)
    spi.write(bytes((reg & 0x7F,)))
    spi.read(1)                 # dummy byte
    v = spi.read(1)[0]
    cs(1)
    return v


def wait_idle(ms=2000):
    end = time.ticks_add(time.ticks_ms(), ms)
    while (rreg(REG_STATE) & 0x03) != 0x02:
        if time.ticks_diff(end, time.ticks_ms()) < 0:
            return False
        time.sleep_ms(2)
    return True


def capture(res):
    wreg(REG_FORMAT, FMT_JPEG); wait_idle()
    wreg(REG_RESOLUTION, RES[res]); wait_idle()
    t0 = time.ticks_ms()
    wreg(REG_FIFO, FIFO_CLEAR); wait_idle()
    wreg(REG_FIFO, FIFO_START)
    end = time.ticks_add(t0, 5000)
    while not rreg(REG_STATE) & CAP_DONE:
        if time.ticks_diff(end, time.ticks_ms()) < 0:
            return None, None
        time.sleep_ms(5)
    t_cap = time.ticks_diff(time.ticks_ms(), t0)
    n = rreg(FIFO_SIZE[0]) | rreg(FIFO_SIZE[1]) << 8 | rreg(FIFO_SIZE[2]) << 16
    return n, t_cap


def read_fifo(n, path=None, chunk=4096):
    """Burst-read n bytes; to a file in pieces, or to a bytearray. Returns (data or
    bytes written, ms, starts FFD8, ends FFD9 found at)."""
    buf = bytearray(chunk)
    f = open(path, "wb") if path else None
    out = None if f else bytearray()
    t0 = time.ticks_ms()
    cs(0)
    spi.write(bytes((BURST_READ,)))
    spi.read(1)                 # dummy byte
    got, first, end_at, prev = 0, None, -1, 0
    while got < n:
        k = min(chunk, n - got)
        mv = memoryview(buf)[:k]
        spi.readinto(mv)
        if first is None:
            first = bytes(buf[:2])
        i = bytes(mv).find(b"\xff\xd9")
        if prev == 0xFF and k and buf[0] == 0xD9:
            i = -1; end_at = got + 1
        elif i >= 0:
            end_at = got + i + 2
        keep = (end_at - got) if end_at >= 0 else k
        if f:
            f.write(mv[:keep])
        else:
            out.extend(mv[:keep])
        got += k
        prev = buf[k - 1]
        if end_at >= 0:
            break
    cs(1)
    ms = time.ticks_diff(time.ticks_ms(), t0)
    if f:
        f.close()
    return (out if out is not None else end_at), ms, first == b"\xff\xd8", end_at


def sd_ok():
    try:
        with open("/sdcard/cam_sd_check.txt", "w") as f:
            f.write("ok")
        ok = open("/sdcard/cam_sd_check.txt").read() == "ok"
        os.remove("/sdcard/cam_sd_check.txt")
        return ok
    except Exception as e:
        return repr(e)


print("== Camera Phase 0, port 5")
try:
    import vfs
    print("mounted:", [p for f_, p in vfs.mount()])
except Exception as e:
    print("mounts?", e)
print("SD card before:", sd_ok())

host, errs = open_spi(8_000_000)
for e in errs:
    print("  ", e)
print("SPI host", host, ":", spi)

wreg(REG_RESET, RESET_ON)
time.sleep_ms(100)
print("idle after reset:", wait_idle(3000))
sid = rreg(REG_SENSOR_ID)
print("sensor id: 0x%02x = %s" % (sid, SENSORS.get(sid, "UNKNOWN (no camera? wiring? power?)")))
if sid not in SENSORS:
    raise SystemExit("camera not found")
wreg(REG_DEBUG_ADDR, DEVICE_ADDR); wait_idle()
time.sleep_ms(500)              # white balance settles

# Warm-up: throw-away pictures so auto exposure and white balance settle
sizes = []
for i in range(20):
    n, t = capture("320x240")
    if n:
        read_fifo(n)
    sizes.append(n)
print("warm-up captures (bytes):", sizes)

gc.collect()
print("\n-- 320x240 at 8 MHz")
n, t = capture("320x240")
print("captured in %s ms, FIFO length %s" % (t, n))
data, ms, soi, eoi = read_fifo(n)
print("read %d bytes in %d ms, JPEG start %s, end at %d" % (len(data), ms, soi, eoi))
with open("/cam_320.jpg", "wb") as f:
    f.write(data)
print("saved /cam_320.jpg")
del data
gc.collect()

print("\n-- SPI speed: 320x240 read at each speed")
for baud in ((8_000_000, 16_000_000, 20_000_000, 26_666_666, 40_000_000) if host != "soft" else (500_000, 2_000_000, 8_000_000)):
    spi.init(baudrate=baud)
    n, t = capture("320x240")
    try:
        data, ms, soi, eoi = read_fifo(n)
        ok = soi and eoi > 0 and len(data) == eoi
        print("%5.1f MHz (%s): %d bytes in %d ms, JPEG %s" % (baud / 1e6, spi, len(data), ms, "OK" if ok else "BAD"))
    except Exception as e:
        print("%5.1f MHz: %r" % (baud / 1e6, e))
    data = None
    gc.collect()
spi.init(baudrate=8_000_000)

print("\n-- preview speed: 10 frames of 320x240 (capture + read) at 8 MHz")
t0 = time.ticks_ms()
for i in range(10):
    n, t = capture("320x240")
    read_fifo(n)
print("%.1f frames a second" % (10000 / time.ticks_diff(time.ticks_ms(), t0)))
gc.collect()

print("\n-- full size 2048x1536 to the SD card")
print("SD card with camera on:", sd_ok())
n, t = capture("2048x1536")
print("captured in %s ms, FIFO length %s" % (t, n))
try:
    w, ms, soi, eoi = read_fifo(n, "/sdcard/cam_full.jpg")
    print("wrote %d bytes in %d ms, JPEG start %s" % (eoi, ms, soi))
except Exception as e:
    print("SD write failed: %r" % e)
print("SD card after:", sd_ok())
spi.deinit()
print("== done")
