# Camera

A camera app for the [Tildagon](https://tildagon.badge.emfcamp.org/) badge,
using an **Arducam Mega 3MP** SPI camera (Arducam B0400) on a hexpansion port.
Live preview on the round screen, photos up to 2048 x 1536 saved to the SD card.

## Wiring

The camera's 6-pin cable goes to one hexpansion port (port 5 by default; the
app lets you pick another if it finds no camera):

| Camera pin | Hexpansion signal | Port 5 GPIO |
|---|---|---:|
| VCC | +3V3 | - |
| GND | GND | - |
| MOSI | HS_F | 18 |
| CS | HS_G | 16 |
| SCK | HS_H | 15 |
| MISO | HS_I | 17 |

Use 3.3 V. Other ports: see `PORT_PINS` in `camera.py`.

## Controls

| Button | |
|---|---|
| Confirm | take a photo (press again during the self-timer to stop it) |
| Up / Down | choose a setting: Photo, Timer, Preview, and Card with two or more SD cards in |
| Left / Right | change it |
| Cancel | leave (the camera sleeps) |

- **Photo:** 3MP (2048x1536), 1080p, 720p, VGA
- **Timer:** off, 3 s, 10 s (the LED ring counts down)
- **Preview:** Fast (128x128 scaled to the screen, ~8 fps) or Sharp (the middle
  240x240 of a 320x240 picture, ~4 fps)

Photos go to `DCIM/IMG_0001.JPG`, `IMG_0002.JPG` ... on the SD card. With two or more cards in, the app
asks once which to use, and remembers it; the Card setting changes it. An SD card
hexpansion is needed to save photos.

## How fast

The badge's two hardware SPI hosts belong to the screen and the SD card, so
the camera is read by a bit-banged SPI loop in viper (`fastspi.py`), about
280 KB/s. A full 3MP photo (~400 KB) reads in ~1.5 s; writing it to the SD
card takes ~3 s more (the SD card's own speed). With no SD card mounted, the
driver uses hardware SPI instead.

The camera is mounted upside down on the test rig, so the app turns pictures
180 degrees in the camera (register 0x2B).

## Files

- `app.py`: the badge app
- `camera.py`: Arducam Mega driver (MicroPython)
- `fastspi.py`: viper SPI read, buffer copy and JPEG end search
- `tests/`: PC tests (`cd tests && python3 -m unittest test_camera test_app`)
- `bench/`: the bench test scripts used while bringing the camera up
- `PLAN.md`: plan and measured results

## Credits

The camera protocol follows Core Electronics'
[CE-Arducam-MicroPython](https://github.com/CoreElectronics/CE-Arducam-MicroPython)
(MIT) and Arducam's [Arducam_Mega](https://github.com/ArduCAM/Arducam_Mega) SDK.
