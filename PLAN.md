# Camera (Tildagon badge app): plan

A camera app for the Tildagon badge, using an **Arducam B0400** (Arducam Mega 3MP,
SPI) on a hexpansion port: live preview on the round screen, take photos, save
them, look at them.

Written 2026-12-20. Nothing built yet.

## 1. The camera

The B0400 is the **Arducam Mega 3MP**: a 2048 x 1536 rolling-shutter camera for
microcontrollers. The useful part is that it does the hard work itself:

- It has its own processor and frame buffer, and talks **SPI** (4 wires + power).
- It gives finished **JPEG** pictures (also RGB565 and YUV), at sizes from about
  96 x 96 up to 2048 x 1536, so the badge never has to compress anything.
- It can be powered down and is ready again within about 100 ms.
- It comes with a 6-pin cable: VCC, GND, SCK, MISO, MOSI, CS. It runs on 3.3 V
  (3.3 to 5 V).

Programming it: Arducam's own SDK is C/C++. **Core Electronics wrote a
MicroPython driver** for the Mega on the Raspberry Pi Pico
(github.com/CoreElectronics/CE-Arducam-MicroPython). That is the starting point:
port it to the badge rather than writing one from the datasheet. Its register
list and timings must be checked against Arducam's C source in Phase 0, not
trusted blindly.

## 2. Connecting it to the badge

Each hexpansion port has four fast pins (HS_F..HS_I) wired straight to ESP32-S3
GPIOs, exactly enough for SPI, plus 3.3 V (up to ~600 mA) and ground:

| Port | HS_F | HS_G | HS_H | HS_I |
|------|-----:|-----:|-----:|-----:|
| 1 (A) | 39 | 40 | 41 | 42 |
| 2 (B) | 35 | 36 | 37 | 38 |
| 3 (C) | 34 | 33 | 47 | 48 |
| 4 (D) | 11 | 14 | 13 | 12 |
| 5 (E) | 18 | 16 | 15 | 17 |
| 6 (F) | 3 | 4 | 5 | 6 |

(From the badge firmware's port table, as used for the HDMI hexpansion.)

Suggested wiring, the same roles as the HDMI hexpansion:

| Camera wire | Hexpansion pin |
|---|---|
| MOSI | HS_F |
| CS | HS_G |
| SCK | HS_H |
| MISO | HS_I |
| VCC | +3V3 |
| GND | GND |

Hardware needed: a hexpansion prototype or breakout board with a 6-pin header
(or the camera cable's Dupont ends soldered to it). The app will ask which port
it is in (like Ace Commander's sound port), so any free port works. Port 4 is
taken by the keyboard on the dev badge.

**Speed:** the matrix-routed pins allow up to ~40 MHz, but the camera's own
limit is lower (Arducam quotes up to 8 MHz for most boards; Phase 0 finds the
real maximum). At 8 MHz a 320 x 240 JPEG (~10-15 KB) reads in about 15 ms and a
full 2048 x 1536 JPEG (~300-600 KB) in under a second.

**Things that could clash** (from earlier projects):
- **SD card hexpansion:** it uses one of the ESP32-S3's SPI hosts, and the HDMI
  mirror already showed two drivers fighting over a host. The camera on another
  host should be fine, but **camera + SD card together is the first thing Phase
  0 must prove**, because saving photos to the card is the obvious place for them.
  Fall-backs: save to flash, or use SoftSPI for the camera.
- **HDMI mirror:** same SPI-host question; test with it detached first.
- The screen itself has its own SPI bus, separate from the hexpansion pins.

### Decided 2026-12-20

- The app is called **Camera**.
- The camera goes in **port 5 (E)**. The SD card hexpansion is in **port 1** on the
  dev badge (checked on the badge: hexpansions found in ports 1 and 4; 4 is the
  keyboard), so camera and card are on different ports.

Port 5 wiring:

| Camera pin | Hexpansion signal | ESP32-S3 GPIO |
|---|---|---:|
| VCC | +3V3 | - |
| GND | GND | - |
| MOSI | HS_F | 18 |
| CS | HS_G | 16 |
| SCK | HS_H | 15 |
| MISO | HS_I | 17 |

## 3. How the app works

```
camera  --SPI-->  JPEG bytes  --> RAM disk file --> ctx.image()  (preview)
                              --> SD card / flash (photo, streamed in 4 KB pieces)
```

- **Preview:** the camera makes small JPEGs (320 x 240, or 240 x 240 cropped for
  the round screen). The badge draws JPEGs with `ctx.image()`, which only takes a
  file path, so each frame goes into a small **RAM disk** in PSRAM, as Gallery's
  slideshow already does (`stage.py`). Target: 5-10 frames a second.
- **Taking a photo:** switch the camera to the chosen size (up to 2048 x 1536),
  capture, then copy its buffer straight to a file in 4 KB pieces, so a big photo
  never has to fit in memory. Then back to preview size.
- **Saving:** `/sdcard/DCIM/IMG_0001.JPG` when a card is in, else `/photos/` on
  flash (with a free-space check: flash is small).
- **Looking at photos:** a simple last-photo view in the app; for browsing, hand
  over to the **Gallery** app (it already shows and shrinks JPEGs).
- **Controls:** badge buttons (confirm = shutter, up/down = settings), the
  keyboard too when it's there. LEDs for a self-timer countdown and a "flash"
  (the ring at full white), a click sound if sound is on.

## 4. Phases

**Phase 0: prove it on the bench** (a test script, no app)
1. Wire the camera to a port; read its ID register over SPI.
2. Take one 320 x 240 JPEG, save it to flash, copy it to the Pi and look at it.
3. Take one full-size JPEG; time the read; find the fastest reliable SPI speed.
4. With the SD card hexpansion in another port: mount the card and save a photo
   to it. If they clash, decide between flash, SoftSPI or a firmware change.
5. Measure the current the camera draws.

**Phase 1: the driver** (`camera.py`)
- Port the Core Electronics driver: init, ID check, size, format (JPEG), capture,
  "is it ready", buffer length, read the buffer in pieces, power down/up.
- Settings the camera offers: brightness, contrast, saturation, white balance,
  special effects (mono, sepia ...), auto exposure.
- PC tests with a pretend SPI camera, as the other badge apps have.

**Phase 2: the app**
- Port picker on first run (saved in settings).
- Live preview through the RAM disk; frame rate shown in a debug corner.
- Shutter: capture full size, save, show it briefly, back to preview.
- Self-timer (LED countdown), ring "flash", click sound.
- Errors in plain words: "No camera in port 3", "SD card full", ...

**Phase 3: settings and polish**
- Photo size (3MP / 1080p / 720p / VGA), quality, effects, brightness.
- Open the last photo in Gallery.
- Camera powered down when the app is in the background (saves battery).
- Release to the app store (Corteil/tildagon-camera, topic tildagon-app).

**Later ideas** (only if wanted): time-lapse to the SD card; a QR code reader; a
small "photo booth" mode with frames drawn on; showing photos on the HDMI
hexpansion.

## 5. Open questions for Brian

1. Is there a hexpansion prototype board to wire it to, or should it be a
   proper little hexpansion PCB later?
2. Photos on the SD card by default, flash as the fall-back: OK?
3. Should the camera also work as a screen for other apps (e.g. a webcam view on
   the Pi over USB)? Not planned for now.

## 6. Risks

| Risk | What we do |
|---|---|
| Camera and SD card fight over SPI | Phase 0 step 4 first; fall-backs above |
| Preview too slow | Smaller preview (160 x 120 or 96 x 96), or RGB565 frames drawn with `ctx.texture` (RGBA8: RGB565 textures are decoded wrongly on this firmware) |
| `ctx.image` decode uses a lot of RAM | Preview frames are tiny; big photos are never decoded in the camera app (Gallery shrinks them) |
| Flash fills up | Free-space check before saving; SD card preferred |
| The Core Electronics driver doesn't match the B0400 | Check against Arducam's C SDK in Phase 0 |

Sources: Arducam Mega 3MP product page and datasheet (B0400), DigiKey listing,
Core Electronics Camera Bridge SHIM page (driver link), CNX Software's Arducam
Mega article; the badge port table and SPI notes from
rp2350-hdmi-hexpansion/HISTORY.md; RAM-disk preview idea from Tildagon-gallery/stage.py.

## 7. Phase 0 results (2026-12-20, dev badge 7c4fad, camera in port 5)

- **The camera answers:** sensor id 0x82 = 3MP (the older "3MP_1" sensor), camera
  firmware dated 2023-03-03, FPGA v32.
- **Pictures are real JPEGs** (start FFD8, end FFD9). With manual exposure the
  Christmas tree showed clearly. With **auto exposure the pictures came out almost
  black** (mean brightness 5/255) in a dim room: needs looking at in Phase 1
  (try in daylight; the auto-exposure target; or our own exposure loop).
- **Speed (hardware SPI 1):** 8, 16, 20 and 26.7 MHz all read good JPEGs;
  **40 MHz gives broken pictures**. Use 20 MHz. A 320x240 capture takes ~50 ms
  and reads in 2-4 ms; **12 frames a second** capture + read.
- **Full size 2048x1536:** captured in ~150 ms, 73 KB in that dim room.
- **SPI hosts:** when the badge's normal system is running, **both hardware SPI
  hosts (1 and 2) are already in use**, even with no SD card mounted. Software
  SPI works (about 1.2 MHz real): 320x240 reads in ~19 ms, still **10 frames a
  second**. Full-size photos will be slower (~0.5 s per 73 KB). Phase 1: find
  out who holds the second host; maybe share it (machine.SPI on the same host
  with its own CS) rather than open a new one.
- **SD card:** was not mounted during the tests (/sdcard missing although the SD
  hexpansion is in port 1), so the camera + SD card test is still to do.
- Pictures copied to ~/Pictures/tildagon-captures/camera/.

## 8. Phase 1 results (2026-12-20)

- The SD card failure ("Mount failed 16") was the card's contact: reseated, it
  mounts. The two hardware SPI hosts belong to the **screen (SPI3)** and the **SD
  card hexpansion (SDCard slot 3 = SPI2)**, so the camera uses **software SPI**
  whenever a card is mounted. camera.py tries hardware first, then SoftSPI.
- **Auto exposure works.** The black Phase 0 pictures were the camera pointed at
  a lamp. Room with lights on: mean brightness 46-54/255, clear picture.
- **Pictures come out rotated 90 degrees** (the camera is mounted sideways):
  turn them in the app, or try register 0x2B (rotation; may be 5MP-only).
- **Software SPI speeds** (real ~450 kbit/s):
  - preview 96x96 13.7 fps, 128x128 9.4 fps, 320x240 6.8 fps (9 KB frames)
  - 640x480 to SD: 57 KB in 1.0 s
  - **2048x1536 to SD: 469 KB in 8.3 s**: too slow. Next: a faster bit-banged
    read (viper with direct GPIO registers), or borrow the SD card's SPI host
    for the read (risky).
- Sleep + wake: 105 ms, pictures fine after.
- camera.py + 8 PC tests (tests/test_camera.py) pass.

## 9. Fast read (viper) results (2026-12-20)

- fastspi.py bit-bangs SPI mode 0 reads on the ESP32-S3 GPIO registers in viper;
  camera.py uses it whenever it falls back to software SPI ("soft+viper").
- **Full 2048x1536 read: ~1.35-1.65 s** (vs 3.1 s SoftSPI, ~280 KB/s).
  Checked by JPEG structure (no broken FF pairs, end marker where expected) on
  10 full-size reads, plus 3 full photos on the SD card decoded on the Pi.
  The camera's buffer cannot simply be read twice, so byte-compare is not possible.
  An optional settle pause (`wait`) exists; 0 is clean, so 0 is the default.
- One corrupted full photo earlier came from the first viper version (no wait
  loop at all, slightly faster): not seen since.
- **SD card writes ~140 KB/s whatever the write size** (4 KB-64 KB, or one
  write): a full photo saves in **~4.3 s** in total. That limit is the SD card
  hexpansion's driver, not ours. Ideas: show "Saving..." with LEDs; medium
  quality for smaller files; or a faster SD clock (needs the SD app).
- Note: `badge dev run` runs inside the badge OS and keeps imported modules,
  so restart the badge after copying a new camera.py/fastspi.py.
- **Photos are upside down** (Brian): rotate 180 in the app, or try the
  camera's rotation register 0x2B.

## 10. Phase 2: first app (2026-12-20)

- app.py (CameraApp), on the dev badge at /apps/tildagon_camera (not on git yet).
- Camera register 0x2B = 1 turns pictures 180 degrees (tested), so saved
  photos are the right way up; the app sets it at start.
- Preview: 320x240 JPEGs into a 128 KB RAM disk (/camera_ram), drawn at native
  size; two file names in turn.
- Controls: CONFIRM shutter (again during a countdown = stop), UP/DOWN photo
  size (3MP, 1080p, 720p, VGA), LEFT/RIGHT self-timer (off, 3 s, 10 s), CANCEL
  leave (camera sleeps). No camera: L/R port, CONFIRM retry. Settings saved.
- LEDs: orange ring counting down, white "flash" while saving.
- Photos: /sdcard/DCIM/IMG_0001.JPG ... ("No SD card" if none).
- 12 PC tests (tests/test_camera.py, tests/test_app.py).

## 11. Preview speed (2026-12-20)

Brian: 2-3 fps, buttons slow. Measured per 320x240 frame: capture 60, read 49,
RAM disk write 176, draw 92 ms (the 92 was ctx re-showing a cached picture).
- Python slice copies are ~5 ms per 512 bytes on the badge; the RAM disk now
  copies with viper (write 2 ms). Frames read straight into one buffer.
- ctx.image caches by path: each frame is drawn as "p0.jpg?n" (ctx strips ?n).
- The camera takes the next frame while the badge draws (start/finish_capture).
- Buttons: ButtonDownEvent queue, so no press is lost between frames.
- Decode+draw is now the limit: 320x240 217 ms (3.9 fps), 128x128 scaled to
  240 104 ms (8.3 fps), 96x96 88 ms (9.8 fps). Default preview 128x128.
- Controls changed (Brian asked for a preview setting): UP/DOWN pick a setting
  (Photo, Timer, Preview), LEFT/RIGHT change it. Preview: Fast (128x128) or
  Sharp (320x240), remembered. Bottom of screen: all three values, and the
  chosen one as "< Preview: Fast >".
- Sharp preview = centre 240x240 of the 320x240 frame, drawn 1:1 with ctx.image clip arguments (Brian: looks OK).
