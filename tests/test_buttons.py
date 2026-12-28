"""A held C takes one photo, and F always gets out. The badge sends a held button again every 0.2 s, and
taking a photo stops everything for longer than that. Run: python3 tests/test_buttons.py"""
import sys
import types

NOW, HANDLERS = [1000], []


class Button:
    def __init__(self, name, group="System", parent=None):
        self.name, self.group, self.parent = name, group, parent

    def __contains__(self, o):
        return o is self or self.parent is not None and o in self.parent

    def find_parent_in_group(self, g):
        return self if self.group == g else self.parent.find_parent_in_group(g) if self.parent else None


T = {n: Button(n) for n in ("CONFIRM", "CANCEL", "UP", "DOWN", "LEFT", "RIGHT")}
C, F, B = (Button(k, "Badge", T[n]) for k, n in (("C", "CONFIRM"), ("F", "CANCEL"), ("B", "RIGHT")))
Down, Up = type("Down", (), {}), type("Up", (), {})


class Leds(dict):
    def write(self):
        pass


for name, d in {"events": {}, "events.input": dict(BUTTON_TYPES=T, ButtonDownEvent=Down, ButtonUpEvent=Up), "system": {},
                "system.eventbus": dict(eventbus=types.SimpleNamespace(on=lambda k, f, a: HANDLERS.append((k, f)), emit=lambda e: None)),
                "system.patterndisplay": {}, "system.patterndisplay.events": dict(PatternDisable=object, PatternEnable=object),
                "tildagonos": dict(tildagonos=types.SimpleNamespace(leds=Leds()))}.items():
    sys.modules[name] = types.ModuleType(name)
    sys.modules[name].__dict__.update(d)
import test_app  # noqa: E402
time = test_app.camera_app.time
import time as _t  # noqa: E402
_t.ticks_ms, _t.ticks_diff, _t.ticks_add = lambda: NOW[0], lambda a, b: a - b, lambda a, b: a + b
time.ticks_ms = lambda: NOW[0]
time.ticks_diff, time.ticks_add = lambda a, b: a - b, lambda a, b: a + b


class Badge:
    def __init__(self):
        del HANDLERS[:]
        self.app = test_app.camera_app.CameraApp()
        self.app.cam, self.app.state, self.photos = test_app.FakeCam(), "preview", 0
        self.app._preview, self.app.minimised = lambda: None, False
        self.app._ask = lambda again=False: types.SimpleNamespace(path="/none", title="CARD")
        self.app.cam.save = self.photo
        self.held = {}
        self.last = NOW[0]

    def photo(self, path, size):
        self.photos += 1
        NOW[0] += 1500                  # nothing else runs meanwhile

    def send(self, kind, b):
        for k, f in HANDLERS:
            if k is kind:
                f(types.SimpleNamespace(button=b))

    def press(self, b):
        self.held[b] = NOW[0]
        self.send(Down, b)

    def let_go(self, b):
        del self.held[b]
        self.send(Up, b)

    def run(self, ms):
        end = NOW[0] + ms
        while NOW[0] < end and not self.app.minimised:
            self.app.update(NOW[0] - self.last)
            self.last = NOW[0]
            NOW[0] += 120
            for b in self.held:
                if NOW[0] - self.held[b] > 200:
                    self.held[b] = NOW[0]
                    self.send(Down, b)


b = Badge()
b.run(1000)
for ms in (80, 900, 5000):              # a tap, a long press, a very long one
    was = b.photos
    b.press(C), b.run(ms), b.let_go(C), b.run(4000)
    assert b.photos == was + 1, "%d photos from one press of %d ms" % (b.photos - was, ms)
b.press(B), b.run(100), b.let_go(B), b.run(500)
assert b.app.state == "settings"        # the other buttons still work

b = Badge()
b.run(1000)
b.press(C), b.run(60000)                # the badge missed that C was let go
assert b.photos == 1, "%d photos: stuck" % b.photos
b.press(F), b.run(3000)
assert b.app.minimised, "F doesn't get out"
print("ok buttons")
