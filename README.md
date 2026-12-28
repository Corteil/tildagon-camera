# Camera

A camera app for the [Tildagon](https://tildagon.badge.emfcamp.org/) badge,
using an **Arducam Mega 3MP** SPI camera (Arducam B0400) on a hexpansion port.
Live preview on the round screen, photos up to 2048 x 1536 saved to the SD card.

## Install

From the badge's app store. You also need the camera, and an SD card hexpansion to save photos.

## Wiring

The camera's 6-pin cable goes to one hexpansion port (port 5 by default; the
app's settings have another):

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

The strip at the bottom shows the photo size, the timer and the buttons. It goes after 3 seconds, and any
button brings it back. **Show strip** in the settings keeps it there.

| Button | Main screen | Settings |
|---|---|---|
| C | take a photo; during the self-timer, stop it | change the line |
| A / D | brighter, darker | select a line |
| B | settings | change the line |
| E | the last photo | change the line, the other way |
| F | leave (the camera sleeps) | back |

The joystick and a keyboard's arrows, Enter and Esc do the same.

**The last photo** is the preview picture from just before it was taken, as the badge hasn't the memory to
draw a whole photo. It is kept until the badge restarts. The [Gallery](https://github.com/Corteil/Tildagon-gallery)
app shows smaller copies of the photos themselves.

## Settings

| Setting | |
|---|---|
| Photo size | 3MP (2048x1536), 1080p, 720p, VGA |
| Self-timer | off, 3 s, 10 s: a ring on the screen and the badge's lights run down |
| Brightness | -4 to +4, also A and D on the main screen |
| Effect | none, black and white, warm, cool, negative: in the preview and the photos |
| Grid lines | lines a third of the way in, to keep a photo level |
| Show strip | for 3 s, or always |
| Preview | Fast (128x128 scaled to the screen, ~8 a second) or Sharp (the middle 240x240 of a 320x240 picture, ~4 a second) |
| Card | with two or more SD cards in |
| Camera port | where the camera is plugged in, 1 to 6 |
| Colours | normal, high contrast or colour blind, for every app that has the setting |

Photos go to `DCIM/IMG_0001.JPG`, `IMG_0002.JPG` ... on the SD card. With two or more cards in, the app
asks once which to use, and remembers it. An SD card hexpansion is needed to save photos.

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
- `look.py`, `inputs.py`, `sdcards.py`, `label.py`: shared with our other apps
- `tests/`: PC tests (`cd tests && python3 -m unittest test_camera test_app`, then `test_buttons.py`,
  `test_reopen.py` and `render.py`, which draws every screen and checks that the text fits)
- `bench/`: the bench test scripts used while bringing the camera up
- `PLAN.md`: plan and measured results
- `tools/`: makes the `release` branch, which is what the app store installs

## Credits

The camera protocol follows Core Electronics'
[CE-Arducam-MicroPython](https://github.com/CoreElectronics/CE-Arducam-MicroPython)
(MIT) and Arducam's [Arducam_Mega](https://github.com/ArduCAM/Arducam_Mega) SDK.
