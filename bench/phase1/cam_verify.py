# Check reads by JPEG structure: inside the picture data every 0xFF must be
# followed by 0x00, a restart marker (D0-D7) or the end marker D9.
import gc, sys, time
sys.path.insert(0, "/")
from camera import Camera

cam = Camera(port=5)
cam.start(); time.sleep_ms(500)
for i in range(5):
    cam.jpeg()
fast = cam.fast

def check(reader):
    cam.capture("2048x1536")
    n = cam.length
    buf = bytearray(4097)
    mv = memoryview(buf)
    bad = 0; end = -1; sos = -1; got = 0; prev_ff = False
    t = time.ticks_ms()
    cam.cs(0); cam.spi.write(b"\x3c\x00")
    while got < n and end < 0:
        k = min(4096, n - got)
        reader(mv[:k])
        chunk = bytes(mv[:k])
        if sos < 0:
            sos = chunk.find(b"\xff\xda")
            i = sos + 2 if sos >= 0 else k
        else:
            i = 0
        if prev_ff and sos >= 0:
            b = chunk[0]
            if b == 0xD9: end = got
            elif b != 0 and not 0xD0 <= b <= 0xD7: bad += 1
        while end < 0:
            i = chunk.find(b"\xff", i)
            if i < 0 or i == k - 1:
                break
            b = chunk[i + 1]
            if b == 0xD9: end = got + i
            elif b != 0 and not 0xD0 <= b <= 0xD7 and b != 0xFF: bad += 1
            i += 1
        prev_ff = chunk[k - 1] == 0xFF
        got += k
    cam.cs(1)
    return n, end, bad, time.ticks_diff(time.ticks_ms(), t)

for name, reader, wait in [("soft", cam.spi.readinto, None)] + [("viper", fast.readinto, w) for w in (0, 1, 2, 4)]:
    if wait is not None:
        fast.wait = wait
    for r in range(2):
        n, end, bad, ms = check(reader)
        print("%s wait %s: buffer %d, JPEG end at %d, %d bad pairs, %d ms" % (name, wait, n, end, bad, ms))
    gc.collect()
cam.close()
print("== done")
