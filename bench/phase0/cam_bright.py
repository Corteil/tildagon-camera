# Camera Phase 0b: why are pictures black? Turn on auto exposure/gain/white
# balance, read the camera's firmware date, save pictures at a few settings.
import time
from machine import Pin, SPI
MOSI, CS, SCK, MISO = 18, 16, 15, 17
cs = Pin(CS, Pin.OUT, value=1)
try:
    spi = SPI(1, baudrate=8_000_000, sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
except Exception:
    from machine import SoftSPI
    spi = SoftSPI(baudrate=2_000_000, sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
print(spi)

def wreg(r, v):
    cs(0); spi.write(bytes((r | 0x80, v))); cs(1); time.sleep_ms(1)
def rreg(r):
    cs(0); spi.write(bytes((r & 0x7F,))); spi.read(1); v = spi.read(1)[0]; cs(1); return v
def idle():
    end = time.ticks_add(time.ticks_ms(), 2000)
    while (rreg(0x44) & 3) != 2 and time.ticks_diff(end, time.ticks_ms()) > 0:
        time.sleep_ms(2)
def snap(res=0x01):
    wreg(0x20, 1); idle(); wreg(0x21, res); idle()
    wreg(0x04, 1); idle(); wreg(0x04, 2)
    end = time.ticks_add(time.ticks_ms(), 5000)
    while not rreg(0x44) & 4 and time.ticks_diff(end, time.ticks_ms()) > 0:
        time.sleep_ms(5)
    n = rreg(0x45) | rreg(0x46) << 8 | rreg(0x47) << 16
    cs(0); spi.write(b"\x3c"); spi.read(1)
    buf = bytearray(n); spi.readinto(buf); cs(1)
    e = buf.find(b"\xff\xd9")
    return buf[:e + 2] if e > 0 else buf

wreg(0x07, 0x40); time.sleep_ms(100); idle()
print("id 0x%02x  fw date 20%02d-%02d-%02d  fpga v%d" % (rreg(0x40), rreg(0x41) & 0x3F, rreg(0x42) & 0x0F, rreg(0x43) & 0x1F, rreg(0x49)))
wreg(0x0A, 0x78); idle()
wreg(0x02, 0x05); idle()            # power control: normal (Arducam lowPowerOff for 3MP_1)
for sym in (0x80 | 0x01, 0x80 | 0x00, 0x80 | 0x02):   # auto exposure, auto gain, auto white balance
    wreg(0x30, sym); idle()
wreg(0x2A, 0); idle()               # quality high
time.sleep_ms(1000)
for i in range(15):
    snap()
tests = [("auto", ()),
         ("man_e1000_g16", ((0x30, 0x01), (0x33, 0), (0x34, 0x03), (0x35, 0xE8), (0x30, 0x00), (0x31, 0), (0x32, 16))),
         ("man_e8000_g64", ((0x30, 0x01), (0x33, 0), (0x34, 0x1F), (0x35, 0x40), (0x30, 0x00), (0x31, 0), (0x32, 64))),
         ("man_e30000_g200", ((0x30, 0x01), (0x33, 0), (0x34, 0x75), (0x35, 0x30), (0x30, 0x00), (0x31, 0), (0x32, 200)))]
for name, regs in tests:
    for r, v in regs:
        wreg(r, v); idle()
    for i in range(6):
        snap()
    d = snap()
    open("/cam_%s.jpg" % name, "wb").write(d)
    print(name, len(d), "bytes, starts", bytes(d[:2]))
spi.deinit()
print("done")
