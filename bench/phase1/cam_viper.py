# Camera: plain SoftSPI read vs viper read, SD card mounted.
import gc, os, sys, time
sys.path.insert(0, "/")
from camera import Camera

def ms_since(t):
    return time.ticks_diff(time.ticks_ms(), t)

cam = Camera(port=5)
print("bus:", cam.bus)
print("sensor:", cam.start())
time.sleep_ms(500)
for i in range(10):
    cam.jpeg()
fast = cam.fast
for name, f in (("soft", None), ("viper", fast)):
    cam.fast = f
    t = time.ticks_ms()
    for i in range(10):
        d = cam.jpeg("320x240")
    ok = d[:2] == b"\xff\xd8" and d[-2:] == b"\xff\xd9"
    print("%s: 320x240 %.1f fps, %d bytes, JPEG %s" % (name, 10000 / ms_since(t), len(d), "OK" if ok else "BAD"))
    open("/cam_v_%s.jpg" % name, "wb").write(d)
    d = None; gc.collect()
    for size in ("640x480", "2048x1536"):
        t = time.ticks_ms()
        cam.capture(size)
        t_cap = ms_since(t)
        with open("/sdcard/DCIM/V_%s_%s.JPG" % (name, size), "wb") as fh:
            n = cam.read_jpeg(fh)
        print("%s: %s %d bytes, capture %d ms, read+save %d ms" % (name, size, n, t_cap, ms_since(t) - t_cap))
# read only (to memory) for the full size, to separate SD write time
cam.fast = fast
cam.capture("2048x1536")
buf = bytearray(4096)
t = time.ticks_ms()
left = cam.length
cam.cs(0); cam.spi.write(b"\x3c\x00")
while left > 0:
    k = min(4096, left)
    fast.readinto(memoryview(buf)[:k]); left -= k
cam.cs(1)
print("viper read only: %d bytes in %d ms" % (cam.length, ms_since(t)))
cam.close()
print("== done")
