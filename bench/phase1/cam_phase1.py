# Camera Phase 1 badge test: driver over software SPI with the SD card mounted.
import gc, os, sys, time
sys.path.insert(0, "/")
from camera import Camera, CameraError

def ms_since(t):
    return time.ticks_diff(time.ticks_ms(), t)

print("SD mounted:", "sdcard" in os.listdir("/"))
cam = Camera(port=5)
print("bus:", cam.bus, cam.spi)
print("sensor:", cam.start(), "version", cam.version())
time.sleep_ms(500)

def warm(n=10, size="320x240"):
    for i in range(n):
        cam.jpeg(size)

# exposure: auto as it starts, auto switched on, then manual
results = []
warm(15)
d = cam.jpeg(); open("/cam_p1_default.jpg", "wb").write(d); results.append(("default", len(d)))
cam.auto(); warm(15)
d = cam.jpeg(); open("/cam_p1_auto.jpg", "wb").write(d); results.append(("auto", len(d)))
cam.exposure(1000); cam.gain(16); warm(5)
d = cam.jpeg(); open("/cam_p1_manual.jpg", "wb").write(d); results.append(("manual", len(d)))
print("exposure tests:", results)
del d; gc.collect()

# preview speed over this bus
for size in ("96x96", "128x128", "320x240"):
    t = time.ticks_ms()
    total = 0
    for i in range(10):
        total += len(cam.jpeg(size))
    print("preview %s: %.1f fps, %d bytes a frame" % (size, 10000 / ms_since(t), total // 10))
    gc.collect()

# full size to the SD card
cam.auto()
warm(5)
try:
    os.mkdir("/sdcard/DCIM")
except OSError:
    pass
for size in ("640x480", "2048x1536"):
    t = time.ticks_ms()
    n = cam.save("/sdcard/DCIM/TEST_%s.JPG" % size, size)
    print("saved %s to SD: %d bytes in %d ms" % (size, n, ms_since(t)))

# sleep and wake
t = time.ticks_ms(); cam.sleep(True); cam.sleep(False)
print("sleep + wake %d ms, picture after wake %d bytes" % (ms_since(t), len(cam.jpeg())))
cam.close()
print("SD still fine:", sorted(os.listdir("/sdcard/DCIM")))
print("== done")
