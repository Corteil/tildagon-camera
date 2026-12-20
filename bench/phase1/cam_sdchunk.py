import gc, sys, time
sys.path.insert(0, "/")
from camera import Camera
gc.collect(); print("free heap KB", gc.mem_free() // 1024)
cam = Camera(port=5)
cam.start(); time.sleep_ms(500)
for i in range(5):
    cam.jpeg()
for chunk in (4096, 16384, 32768, 65536):
    t = time.ticks_ms()
    cam.capture("2048x1536")
    with open("/sdcard/DCIM/C%d.JPG" % chunk, "wb") as f:
        n = cam.read_jpeg(f, chunk)
    print("chunk %5d: %d bytes in %d ms" % (chunk, n, time.ticks_diff(time.ticks_ms(), t)))
    gc.collect()
# whole photo in memory, then one write
t = time.ticks_ms()
cam.capture("2048x1536")
buf = bytearray(cam.length)
t1 = time.ticks_ms()
cam.cs(0); cam.spi.write(b"\x3c\x00"); cam.fast.readinto(buf); cam.cs(1)
t2 = time.ticks_ms()
e = buf.find(b"\xff\xd9")
with open("/sdcard/DCIM/WHOLE.JPG", "wb") as f:
    f.write(memoryview(buf)[:e + 2])
t3 = time.ticks_ms()
print("whole: %d bytes, capture %d ms, read %d ms, write %d ms" % (e + 2, time.ticks_diff(t1, t), time.ticks_diff(t2, t1), time.ticks_diff(t3, t2)))
cam.close()
print("== done")
