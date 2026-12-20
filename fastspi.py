# Fast SPI read for the camera when only software SPI is free (the badge's two
# hardware SPI hosts belong to the screen and the SD card).
# Bit-bangs SPI mode 0 reads straight on the ESP32-S3 GPIO registers in viper:
# MOSI held low, SCK high -> sample MISO -> SCK low, MSB first.
import micropython

_OUT_W1TS = (0x60004008, 0x60004014)    # GPIO 0-31, GPIO 32-48
_OUT_W1TC = (0x6000400C, 0x60004018)
_IN = (0x6000403C, 0x60004040)


@micropython.viper
def _read(buf, n: int, sck: int, miso_shift: int, set_reg: int, clr_reg: int, in_reg: int, wait: int):
    b = ptr8(buf)
    s = ptr32(set_reg)
    c = ptr32(clr_reg)
    i = ptr32(in_reg)
    k = 0
    while k < n:
        v = 0
        j = 0
        while j < 8:
            s[0] = sck
            w = 0
            while w < wait:         # let MISO settle before sampling
                x = i[0]
                w += 1
            v = (v << 1) | ((i[0] >> miso_shift) & 1)
            c[0] = sck
            w = 0
            while w < wait:         # keep SCK low long enough for the next bit
                x = i[0]
                w += 1
            j += 1
        b[k] = v
        k += 1


class FastRead:
    def __init__(self, sck, mosi, miso, wait=0):
        self.wait = wait
        self.sck = 1 << (sck & 31)
        self.sbank = sck >> 5
        self.mbank = miso >> 5
        self.mshift = miso & 31
        self.mosi = 1 << (mosi & 31)
        self.mosi_clr = _OUT_W1TC[mosi >> 5]

    def readinto(self, buf):
        _poke(self.mosi_clr, self.mosi)
        _read(buf, len(buf), self.sck, self.mshift,
              _OUT_W1TS[self.sbank], _OUT_W1TC[self.sbank], _IN[self.mbank], self.wait)


@micropython.viper
def _poke(addr: int, val: int):
    p = ptr32(addr)
    p[0] = val


# Python slice copies (buf[a:b] = data) are very slow on the badge (~5 ms per
# 512 bytes); these viper loops are ~50x faster.
@micropython.viper
def copy(dst, doff: int, src, soff: int, n: int):
    d = ptr8(dst)
    s = ptr8(src)
    if ((doff | soff | n) & 3) == 0 and ((int(d) | int(s)) & 3) == 0:
        d4 = ptr32(int(d) + doff)
        s4 = ptr32(int(s) + soff)
        i = 0
        m = n >> 2
        while i < m:
            d4[i] = s4[i]
            i += 1
        return
    i = 0
    while i < n:
        d[doff + i] = s[soff + i]
        i += 1


@micropython.viper
def find_end(buf, start: int, stop: int) -> int:
    """Index just past the JPEG end marker FF D9 in buf[start:stop], or -1."""
    b = ptr8(buf)
    i = start
    while i < stop - 1:
        if b[i] == 0xFF and b[i + 1] == 0xD9:
            return i + 2
        i += 1
    return -1
