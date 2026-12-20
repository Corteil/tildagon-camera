import sys, time
sys.path.insert(0, "/")
from camera import Camera
cam = Camera(port=5)
print(cam.bus, cam.start()); time.sleep_ms(500)
for i in range(5):
    cam.jpeg()
for r in range(3):
    t = time.ticks_ms()
    n = cam.save("/sdcard/DCIM/F%d.JPG" % r)
    print("full photo %d: %d bytes in %d ms" % (r, n, time.ticks_diff(time.ticks_ms(), t)))
cam.close()
print("== done")
