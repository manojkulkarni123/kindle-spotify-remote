"""Focus timer: a ring that empties in place. When it ends it can pause Spotify."""
import threading, time
import server as s
from PIL import Image, ImageDraw

LABEL = "Focus"
SIZE, X, Y = 360, s.CX + 14, s.HEAD + 14  # the square that changes by itself
LENGTHS, BREAK = (5, 25, 45, 60), 5
TICKS = 60
_wake = threading.Event()


def st():
    f = s.S.setdefault("focus", {})
    for k, v in {"min": 25, "left": 1500, "end": 0, "run": False, "done": False, "music": True, "log": {}, "msg": ""}.items():
        f.setdefault(k, v)
    return f


def left(f):
    return max(0.0, f["end"] - time.time()) if f["run"] else float(f["left"])


def up(x):
    return int(-(-x // 1))


def ring(f):
    """The ring and the number, drawn at double size and shrunk so the edges are smooth."""
    sec, total = left(f), f["min"] * 60
    on = 0 if f["done"] else min(TICKS, up(sec / total * TICKS))
    im = Image.new("L", (SIZE * 2, SIZE * 2), 255)
    d = ImageDraw.Draw(im)
    step, r = 360 / TICKS, SIZE - 4
    for i in range(TICKS):
        a = -90 - (i + 1) * step  # empties clockwise from the top
        d.pieslice((SIZE - r, SIZE - r, SIZE + r, SIZE + r), a + 1, a + step - 1, fill=0 if i < on else 205)
    r -= 74
    d.ellipse((SIZE - r, SIZE - r, SIZE + r, SIZE + r), fill=255)
    im = im.reduce(2)
    d = ImageDraw.Draw(im)
    if f["done"]:
        big, small, size = "Done", "", 72
    elif sec > 60:
        big, small, size = str(up(sec / 60)), "min left", 128
    else:
        big, small, size = str(up(sec / 5) * 5), "seconds left", 128
    font, sub, mid = s.F(size, "Bold"), s.F(20, "SemiBold"), SIZE / 2
    d.text((mid, mid - (14 if small else 0)), big, font=font, fill=0, anchor="mm")
    if small:
        d.text((mid, mid + 62), small if f["run"] or sec == total else "paused", font=sub, fill=0, anchor="mm")
    return im


def next_change(f):
    """Seconds until the picture is different: the next tick, the next minute, or every 5 s in the last minute."""
    sec, tick = left(f), f["min"] * 60 / TICKS
    if sec <= 0:
        return 0
    marks = [sec - (up(sec / tick) - 1) * tick, sec - (up(sec / 60) - 1) * 60 if sec > 60 else sec - (up(sec / 5) - 1) * 5]
    return max(1.0, min(marks) + .05)


def live():
    f = st()
    if not f["run"]:
        return None
    return {"box": (X, Y), "im": ring(f), "next": next_change(f)}


def draw():
    f = st()
    c = s.Canvas("focus", "Focus")
    d, x0, x1 = c.d, X + SIZE + 26, s.CR
    c.im.paste(ring(f), (X, Y))
    n = f["log"].get(s.today().isoformat(), 0)
    d.text((x0, Y + 6), "TODAY", font=s.F(14, "Bold"), fill=0)
    d.text((x0, Y + 22), f"{n // 60}h {n % 60}m" if n >= 60 else f"{n} min", font=s.F(44, "Bold"), fill=0)
    d.text((x0, Y + 76), "of focus", font=s.F(17, "Medium"), fill=s.MID)
    d.text((x0, Y + 122), "LENGTH", font=s.F(14, "Bold"), fill=0)
    w = (x1 - x0 - 10) // 2
    for i, m in enumerate(LENGTHS):
        bx, by = x0 + i % 2 * (w + 10), Y + 146 + i // 2 * 56
        c.chip((bx, by, bx + w, by + 46), "5 min break" if m == BREAK else f"{m} min", on=m == f["min"], size=16, a="focus", v=m)
    d.text((x0, Y + 270), "WHEN IT ENDS", font=s.F(14, "Bold"), fill=0)
    c.chip((x0, Y + 294, x1, Y + 340), "Pause Spotify", on=f["music"], size=16, a="focus", v="music")
    if f["msg"]:
        d.text((x0, Y + 348), s.fit(d, f["msg"], s.F(14, "SemiBold"), x1 - x0), font=s.F(14, "SemiBold"), fill=0)
    total = f["min"] * 60
    word = "Pause" if f["run"] else "Start again" if f["done"] else "Start" if f["left"] >= total else "Continue"
    by = Y + SIZE + 26
    mid = X + int((x1 - X) * .64)
    c.chip((X, by, mid - 6, by + 92), word, on=True, size=30, a="focus", v="toggle")
    c.chip((mid + 6, by, x1, by + 92), "Reset", size=26, a="focus", v="reset")
    c.zone((s.CX, s.HEAD + 1, s.CR, s.LH), a="show", screen="focus")  # a tap anywhere else changes nothing
    return c.finish()


def icon(d, cx, cy, col):
    d.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), outline=col, width=3)
    d.line((cx, cy + 1, cx, cy - 7), fill=col, width=3)
    d.line((cx, cy, cx + 5, cy + 3), fill=col, width=3)


def action(q):
    v = str(q.get("v", ""))
    with s.LOCK:
        f = st()
        f["msg"] = ""
        if v == "music":
            f["music"] = not f["music"]
        elif v == "toggle" and f["run"]:
            if left(f) > 0:  # at zero the watcher is about to finish it
                f.update(left=left(f), run=False)
        elif v == "toggle":
            sec = f["left"] if f["left"] > 0 and not f["done"] else f["min"] * 60
            f.update(end=time.time() + sec, run=True, done=False)
        elif v == "reset" or v in map(str, LENGTHS):
            f["min"] = f["min"] if v == "reset" else int(v)
            f.update(left=f["min"] * 60, run=False, done=False)
    _wake.set()


def finish():
    """Ends a timer that has run out. None if there was nothing to end, else whether the music should stop."""
    with s.LOCK:
        f = st()
        if not f["run"] or left(f) > 0:
            return None
        late = time.time() - f["end"]
        f.update(run=False, done=True, left=0)
        if f["min"] != BREAK:
            day = s.datetime.fromtimestamp(f["end"]).date().isoformat()
            f["log"][day] = f["log"].get(day, 0) + f["min"]
            f["log"] = dict(sorted(f["log"].items())[-60:])
        s.S["pin"] = "focus"
        s.save()
        return f["music"] and f["min"] != BREAK and late < 60


def pause_music():
    """True when the music is off, False when Spotify couldn't be reached."""
    with s._sp_lock:
        s._sp_fetch(force=True)
        if not s._sp["msg"] and (s._sp["t"] or {}).get("playing"):
            s._sp_action("toggle")
        return not s._sp["msg"] and not (s._sp["t"] or {}).get("playing")


def watch(nudge):
    while True:
        with s.LOCK:
            f = st()
            wait = min(20, left(f)) if f["run"] else None
        if wait is None or wait > 0:
            _wake.wait(wait)
            _wake.clear()
            continue
        music = finish()
        if music is None:
            continue
        ok = not music or pause_music()
        nudge()
        for pause in (6, 10, 15):  # Wi-Fi may have been off: the nudge switches it on, so try again
            if ok or st()["run"]:
                break
            time.sleep(pause)
            ok = pause_music()
        if not ok and not st()["run"]:
            with s.LOCK:
                st()["msg"] = "Couldn't pause Spotify."
            nudge()
