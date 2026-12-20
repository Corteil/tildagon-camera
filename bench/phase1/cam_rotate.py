import sys, time
sys.path.insert(0, "/")
from camera import Camera
cam = Camera(port=5); cam.start(); time.sleep_ms(500)
for i in range(8): cam.jpeg()
for rot in (0, 1):
    cam.set(0x2B, rot)
    for i in range(4): cam.jpeg()
    with open("/cam_rot%d.jpg" % rot, "wb") as f:
        f.write(cam.jpeg())
    print("rotation", rot, "saved")
cam.close()
