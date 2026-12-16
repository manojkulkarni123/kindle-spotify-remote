"""Moves the kindle-trmnl dashboard server onto the Kindle itself, so it needs no phone or computer.

Run in Termux from the kindle-trmnl folder, with KOReader's SSH server on:
  python kindle_server.py --ip 192.168.1.50            test the Kindle, then install if it passes
  python kindle_server.py --ip 192.168.1.50 --test     only test it (the dashboard keeps using this phone)
  python kindle_server.py --ip 192.168.1.50 --login    log in to Spotify again (every 6 months)
  python kindle_server.py --ip 192.168.1.50 --undo     go back to this phone as the server

The server runs only while the dashboard is open. Closing it, opening a book or leaving KOReader stops it."""
import argparse, io, json, os, re, subprocess, sys, tarfile, time

ROOT = os.getcwd()
SRV = os.path.join(ROOT, "server")
K, KO = "/mnt/us/kindle-dash", "/mnt/us/koreader"
PLUGIN, PATCH = KO + "/plugins/trmnl.koplugin", KO + "/patches/2-kindle-dash.lua"
BUNDLE = KO + "/plugins/kindle.koplugin/dist"
PRIVATE = ("config.json", "state.json", "spotify.json")
FILES = {
    'kindle_opts.py': r'''"""Runs the dashboard server on the Kindle itself, tuned for a slow chip, little memory and a battery."""
import gc, http.client, json, os, sys, threading, time

T0 = time.time()
import server as s
import screens
from PIL import Image, ImageDraw

TMP = "/tmp/kindle-dash"
NUDGE = os.path.join(TMP, "nudge")
os.makedirs(os.path.join(TMP, "img"), exist_ok=True)
s.IMG_DIR = os.path.join(TMP, "img")           # pictures live in memory, not on the Kindle's flash
s.Handler.log_message = lambda *a: None
s._sp_relogin = "Spotify login expired. On your laptop run: python kindle.py login"


# ---- drawing: light compression, and the record is drawn once and kept on disk
def render(screen, for_kindle=True, cfg_override=None):
    with s.LOCK:
        saved = dict(s.CFG)
        if cfg_override:
            s.CFG.update(cfg_override)
        try:
            c = s.DRAW[screen]()
        finally:
            s.CFG.clear()
            s.CFG.update(saved)
    if not for_kindle:
        buf = s.io.BytesIO()
        c.im.save(buf, "PNG", compress_level=1)
        return buf.getvalue()
    im, zones = s.rotate_for_kindle(c.im, c.zones, s.CFG.get("rotation", 90))
    name = f"{screen}-{s.hashlib.md5(im.tobytes()).hexdigest()[:10]}"
    path = os.path.join(s.IMG_DIR, name + ".png")
    if not os.path.exists(path):
        im.save(path, compress_level=1)
        for old in sorted((os.path.join(s.IMG_DIR, f) for f in os.listdir(s.IMG_DIR)), key=os.path.getmtime)[:-4]:
            os.remove(old)
    return name, zones


s.render = render
_base, _record = {}, s._sp_record
_label_mask = Image.new("L", (164 * 2, 164 * 2), 0)
ImageDraw.Draw(_label_mask).ellipse((0, 0, 327, 327), fill=255)
_label_mask = _label_mask.resize((164, 164), Image.LANCZOS)


def record(im, x, y, size, t):
    key = "on" if t.get("playing") else "off"
    spin = spinning(t)
    box = (x, y - 10, x + size + 50, y + size + 10)
    if key not in _base:
        path = os.path.join(s.HERE, f"record-{key}-{size}.png")
        try:
            _base[key] = Image.open(path).convert("L")
        except Exception:
            blank, art, s._sp["art"] = Image.new("L", im.size, 255), s._sp["art"], None
            try:
                _record(blank, x, y, size, {"playing": t.get("playing"), "pos": 40, "dur": 100, "got": time.time()})
            finally:
                s._sp["art"] = art
            _base[key] = blank.crop(box)
            _base[key].save(path)
    im.paste(_base[key], box[:2])
    cx, cy = x + size // 2, y + size // 2
    if spin:  # plain black around the label, so only the label's own square ever has to change
        ImageDraw.Draw(im).ellipse((cx - 118, cy - 118, cx + 118, cy + 118), fill=0)
        im.paste(spin_frame(s._sp["art"], 0), (cx - 82, cy - 82))
        _spin["box"] = (cx - 82, cy - 82)
        return
    if s._sp["art"]:
        im.paste(s._sp["art"], (cx - 82, cy - 82), _label_mask)
    d = ImageDraw.Draw(im)
    d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=255, outline=0, width=2)


s._sp_record = record


# ---- spin: the label is drawn at 24 angles in pure black and white, and KOReader flips through them
FRAMES, SPEEDS = 24, {1: 1000, 2: 350}  # milliseconds per step
_spin = {"box": None, "building": None}
_hard_mask = _label_mask.point(lambda v: 255 if v > 127 else 0)
_bayer = [0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22,
          3, 35, 11, 43, 1, 33, 9, 41, 51, 19, 59, 27, 49, 17, 57, 25, 15, 47, 7, 39, 13, 45, 5, 37, 63, 31, 55, 23, 61, 29, 53, 21]
_dots = Image.new("L", (164, 164))
_dots.putdata([_bayer[(y % 8) * 8 + x % 8] * 4 + 1 for y in range(164) for x in range(164)])


def spinning(t):
    return bool(t and t.get("playing") and s._sp["art"] and s.S.get("spin") in SPEEDS)


def spin_frame(art, i):
    from PIL import ImageChops
    face = art.rotate(-360 * i / FRAMES, resample=Image.BICUBIC) if i else art
    out = Image.new("L", (164, 164), 0)
    out.paste(ImageChops.subtract(face, _dots).point(lambda v: 255 if v else 0), (0, 0), _hard_mask)
    ImageDraw.Draw(out).ellipse((76, 76, 88, 88), fill=255, outline=0, width=2)
    return out


def spin_info():
    """What KOReader needs to turn the label by itself. The frames are made once per song, in the background."""
    if not spinning(s._sp["t"]) or not _spin["box"]:
        return None
    art, angle = s._sp["art"], s.CFG.get("rotation", 90)
    path = os.path.join(TMP, "spin-" + s.hashlib.md5(art.tobytes() + bytes([angle % 251])).hexdigest()[:10] + ".raw")

    def build():
        data = b"".join(spin_frame(art, i).rotate(angle, expand=True).tobytes() for i in range(FRAMES))
        for old in os.listdir(TMP):
            if old.startswith("spin-"):
                os.remove(os.path.join(TMP, old))
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        _spin["building"] = None
    if not os.path.exists(path) and _spin["building"] != path:
        _spin["building"] = path
        threading.Thread(target=build, daemon=True).start()
    x, y = to_kindle(_spin["box"], (164, 164), angle)
    return {"file": path, "x": x, "y": y, "size": 164, "n": FRAMES,
            "ms": SPEEDS[s.S["spin"]], "sw": s.LH, "sh": s.LW}


def to_kindle(box, size, angle):
    """Where a part of the 800x600 picture ends up on the Kindle's upright screen."""
    z = {"x": box[0] / s.LW, "y": box[1] / s.LH, "w": size[0] / s.LW, "h": size[1] / s.LH}
    z = s.rotate_for_kindle(Image.new("L", (1, 1)), [z], angle)[1][0]
    return round(z["x"] * s.LH), round(z["y"] * s.LW)


def live_part(name):
    mod = screens.MODS.get(name)
    with s.LOCK:
        return mod.live() if hasattr(mod, "live") else None


_send = s.Handler.send


def send(self, body, *a, **k):
    if isinstance(body, dict) and "image_url" in body:
        part = live_part(s.S.get("last_screen"))
        if part:
            x, y = to_kindle(part["box"], part["im"].size, s.CFG.get("rotation", 90))
            h, w = part["im"].size
            body["live"] = {"next": part["next"], "x": x, "y": y, "w": w, "h": h, "sw": s.LH, "sh": s.LW}
    if isinstance(body, dict) and "image_url" in body and s.S.get("last_screen") == "music":
        info = spin_info()
        if info:
            body["spin"] = info
    return _send(self, body, *a, **k)


s.Handler.send = send
_action = s.do_action


def do_action(q):
    if q.get("a") != "set_spin":
        return _action(q)
    if q.get("v") not in ("0", "1", "2"):
        return False
    with s.LOCK:
        s.S["spin"] = int(q["v"])
        s.S["pin"] = "controls"
    s.save()
    return True


s.do_action = do_action


# ---- Spotify: one connection kept open, so each check costs a fraction of a new secure connection
_conn = {"c": None, "used": 0}


def api(method, path, headers):
    fresh = False
    if _conn["c"] is None or (method != "GET" and time.time() - _conn["used"] > 20):
        if _conn["c"]:
            _conn["c"].close()
        _conn["c"], fresh = http.client.HTTPSConnection("api.spotify.com", timeout=8), True
    try:
        _conn["c"].request(method, "/v1" + path, headers={**headers, "Content-Length": "0"} if method != "GET" else headers)
        r = _conn["c"].getresponse()
        out = r.status, dict((k.lower(), v) for k, v in r.getheaders()), r.read()
        _conn["used"] = time.time()
        return out
    except (OSError, http.client.HTTPException):
        _conn["c"].close()
        _conn["c"] = None
        if method == "GET" and not fresh:  # the kept connection had gone stale
            return api(method, path, headers)
        raise


def sp_call(method, path, retry=True):
    if time.time() < s._sp["wait"]:
        raise s.SpotifyError("Spotify asked us to slow down. Trying again soon.")
    code, head, raw = api(method, path, {"Authorization": "Bearer " + s._sp_token()})
    if code < 300:
        return json.loads(raw) if code == 200 and raw.strip().startswith(b"{") else None
    body = raw.decode("utf-8", "replace")
    if code == 401 and retry:
        s._sp["access"] = None
        return sp_call(method, path, retry=False)
    if code == 429:
        after = str(head.get("retry-after") or "")
        pause = int(after) if after.isdigit() else 60
        s._sp["wait"] = time.time() + (max(pause, 900) if "QUOTA_EXCEEDED" in body else max(pause, 30))
        raise s.SpotifyError("Spotify asked us to slow down. Trying again soon.")
    if code == 404:
        raise s.SpotifyError("Open Spotify on your phone or laptop first.")
    if code == 403:
        raise s.SpotifyError("Spotify needs Premium for this." if "PREMIUM" in body.upper() else "Spotify can't do that right now.")
    raise s.SpotifyError(f"Spotify error {code}.")


s._sp_call = sp_call


# ---- nudges: touch one file, and KOReader redraws. No open port needed.
def nudge():
    with open(NUDGE, "w") as f:
        f.write(str(time.time()))


_seen = {"shown": None, "tried": None, "n": 0, "at": 0, "busy": 0}


def sig():
    t = s._sp["t"]
    return (t.get("id"), bool(t.get("playing"))) if t else None


def tick():
    """One look at Spotify. Returns the seconds until the next: 15 playing, 30 just paused, 120 after ten idle minutes."""
    if s.S.get("last_screen") != "music" or s.S.get("static"):
        return 10
    if time.time() < s._sp["wait"]:
        return 60
    if time.time() - _seen["busy"] < 4:
        return 3
    s._sp_fetch()
    now = sig()
    if now and not s._sp["msg"] and now != _seen["shown"]:
        if now != _seen["tried"]:
            _seen.update(tried=now, n=0, at=0)
        if _seen["n"] < 3 and time.time() - _seen["at"] > 20:
            _seen.update(n=_seen["n"] + 1, at=time.time())
            nudge()
    if s._sp["t"] and s._sp["t"].get("playing"):
        return 15
    return 30 if time.time() - max(s._sp["heard"], T0) < 600 else 120


# ---- the studio is closed unless you ask for it from the Kindle's menu
_studio = {"srv": None, "used": 0}
_get = s.Handler.do_GET
_post = s.Handler.do_POST
STUDIO = os.path.join(TMP, "studio")  # exists while the studio is open
RULE = ["INPUT", "-p", "tcp", "--dport", "8788", "-j", "ACCEPT"]


def firewall(flag):
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    try:
        subprocess.run(["iptables", flag, *RULE], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except Exception:
        pass


def close_studio():
    """Closes by itself after 10 minutes without use."""
    if _studio["srv"] and time.time() - _studio["used"] > 600:
        srv, _studio["srv"] = _studio["srv"], None
        firewall("-D")
        srv.shutdown()
        srv.server_close()
        if os.path.exists(STUDIO):
            os.remove(STUDIO)
    return 20


def open_studio():
    import socket
    c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        c.connect(("8.8.8.8", 80))
        ip = c.getsockname()[0]
    finally:
        c.close()
    _studio["used"] = time.time()
    if not _studio["srv"]:
        srv = _studio["srv"] = s.ThreadingHTTPServer(("0.0.0.0", 8788), s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        firewall("-D")
        firewall("-A")
        open(STUDIO, "w").close()
    return f"http://{ip}:8788/studio?k={s.CFG['studio_token']}"


def in_use(self):
    if self.server is _studio["srv"] and f"k={s.CFG['studio_token']}" in self.path:
        _studio["used"] = time.time()


def do_post(self):
    in_use(self)
    _post(self)
    if self.path.startswith(("/studio/save", "/studio/tasks", "/studio/photo")):
        nudge()  # show the change on the Kindle straight away


s.Handler.do_POST = do_post
_controls = s.DRAW["controls"]


def draw_controls():
    """Controls, with an 'Open studio' button next to 'Refresh now'."""
    c = _controls()
    back = s.S.get("return_to") or (s.CFG["screens"] or ["today"])[0]
    y0, y1, mid = s.HEAD + 12, s.HEAD + 62, (s.CX + s.CR) // 2
    c.zones = [z for z in c.zones if not (z.get("a") == "show" and abs(z["y"] - y0 / s.LH) < .001 and z["x"] > s.SB / s.LW)]
    c.d.rectangle((s.CX - 2, y0 - 2, s.CR + 2, y1 + 2), fill=255)
    kept, c.zones = c.zones, []
    c.chip((s.CX, y0, mid - 5, y1), "Refresh now", on=True, size=20, a="show", screen=back)
    c.chip((mid + 5, y0, s.CR, y1), "Open studio on phone", size=20, a="studio")
    y, bw = s.HEAD + 78 + 370, (s.CR - s.CX - 16) / 3
    c.d.text((s.CX, y), "RECORD ON THE MUSIC SCREEN", font=s.F(14, "Bold"), fill=0)
    for i, name in enumerate(("Still", "Slow spin", "Fast spin")):
        x0 = int(s.CX + i * (bw + 8))
        c.chip((x0, y + 22, int(x0 + bw), y + 62), name, on=(s.S.get("spin") or 0) == i, size=16, a="set_spin", v=i)
    c.zones += kept
    return c


s.DRAW["controls"] = draw_controls


def do_get(self):
    in_use(self)
    mine = self.headers.get("access-token") == s.CFG["device_key"]
    if mine:
        _seen["busy"] = time.time()
    if self.path == "/kindle/studio":
        if not mine:
            return self.send({"error": "bad key"}, code=403)
        try:
            return self.send(open_studio().encode(), "text/plain")
        except OSError:
            return self.send({"error": "no Wi-Fi"}, code=503)
    if self.path == "/kindle/live":  # the changing part of the screen: seconds until the next change, then its pixels
        if not mine:
            return self.send({"error": "bad key"}, code=403)
        part = live_part(s.S.get("last_screen"))
        if not part:
            return self.send(b"0\n", "application/octet-stream")
        im = part["im"].rotate(s.CFG.get("rotation", 90), expand=True)
        return self.send(b"%.2f\n" % part["next"] + im.tobytes(), "application/octet-stream")
    _get(self)
    if mine and self.path.split("?")[0] == "/api/display" and s.S.get("last_screen") == "music":
        _seen.update(shown=sig(), n=0)


s.Handler.do_GET = do_get


screens.load(s)


def loop(fn, first):
    time.sleep(first)
    while True:
        try:
            wait = fn()
        except Exception as e:
            print(fn.__name__, "failed:", type(e).__name__, flush=True)
            wait = 60
        time.sleep(wait)


_first = [True]


def data():
    """Weather, calendar and so on: shortly after opening, then every 30 minutes."""
    s.refresh_all()
    gc.collect()
    if _first[0] and s.S.get("last_screen") in ("today", "calendar", "weather", "news", "quote", *(n for n, m in screens.MODS.items() if hasattr(m, "refresh"))):
        nudge()
    _first[0] = False
    return 1800


def parent_gone():
    """Never outlive KOReader."""
    pid = os.environ.get("DASH_PARENT", "")
    if pid.isdigit() and not os.path.exists("/proc/" + pid):
        os._exit(0)
    return 20


def mem(field, path="/proc/self/status"):
    try:
        return next(int(l.split()[1]) // 1024 for l in open(path) if l.startswith(field + ":"))
    except Exception:
        return 0


def selftest():
    out = {"python": sys.version.split()[0], "start_s": round(time.time() - T0, 1), "clock": s.now().strftime("%H:%M %z"), "draw_s": {}}
    try:
        s.http_get("https://api.open-meteo.com/v1/forecast?latitude=52.52&longitude=13.41", timeout=15)
        out["internet"] = "ok"
    except Exception as e:
        out["internet"] = type(e).__name__ + ": " + str(e)[:120]
    for name in [n for n in s.CFG["screens"] if n in s.DRAW] + [n for n in screens.MODS if n not in s.CFG["screens"]]:
        s.render(name)
        t = time.time()
        s.render(name)
        out["draw_s"][name] = round(time.time() - t, 2)
    out["bad"] = screens.ERRORS
    new = [n for n in screens.MODS if n not in s.S.get("known_screens", []) and n not in s.CFG["screens"]]
    out["no_room"] = [s.LABELS[n] for n in new][max(0, 7 - len(s.CFG["screens"])):]
    out["spotify"] = s._sp["msg"] or "ok"
    try:
        srv = s.ThreadingHTTPServer(("127.0.0.1", 8787), s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        out["local"] = "ok" if json.loads(s.http_get("http://127.0.0.1:8787/health", timeout=5)).get("ok") else "bad"
    except Exception as e:
        out["local"] = type(e).__name__ + ": " + str(e)[:80]
    out["server_mb"], out["free_mb"] = mem("VmRSS"), mem("MemAvailable", "/proc/meminfo") or mem("MemFree", "/proc/meminfo")
    print("RESULT " + json.dumps(out), flush=True)
    os._exit(0)


def main():
    if "--selftest" in sys.argv:
        return selftest()
    screens.add_to_sidebar(s)
    for mod in screens.MODS.values():
        if hasattr(mod, "watch"):
            threading.Thread(target=mod.watch, args=(nudge,), daemon=True).start()
    for fn, first in ((tick, 6), (data, 8), (parent_gone, 20), (close_studio, 20)):
        threading.Thread(target=loop, args=(fn, first), daemon=True).start()
    gc.collect()
    gc.freeze()
    print("ready in", round(time.time() - T0, 1), "s", flush=True)
    s.ThreadingHTTPServer(("127.0.0.1", 8787), s.Handler).serve_forever()
''',
    'screens.py': r'''"""Finds extra screens. Any file named screen_<name>.py next to this one becomes a screen.

A screen file needs draw(). Everything else is optional:
  LABEL          the word under its icon (default: the file's name)
  draw()         returns a finished picture: c = s.Canvas("<name>", "Title"), draw on c.d, return c.finish()
  icon(d, cx, cy, col)   draws its sidebar icon, about 24 pixels wide (default: its first letter)
  refresh()      fetches data. Runs in the background when the dashboard opens, then every 30 minutes
  action(q)      handles taps on zones made with a="<name>". q holds the zone's other values
  live()         lets one part of the picture change by itself, see screen_focus.py"""
import glob, importlib, os, sys, traceback

MODS, ERRORS = {}, {}


def note(name):
    ERRORS[name] = traceback.format_exc(limit=-3)
    print(f"screen_{name}.py:", ERRORS[name], flush=True)


def load(s):
    for path in sorted(glob.glob(os.path.join(s.HERE, "screen_*.py"))):
        name = os.path.basename(path)[7:-3]
        mod = None
        try:
            mod = importlib.import_module("screen_" + name)
            mod.draw
        except Exception:
            note(name)
        MODS[name] = mod
        s.LABELS[name] = str(getattr(mod, "LABEL", name.title()))[:9]
        s.DRAW[name] = drawer(s, name, mod)
    base_icon, base_action, base_refresh = s.icon, s.do_action, s.refresh_all

    def icon(d, key, cx, cy, col):
        if key not in MODS:
            return base_icon(d, key, cx, cy, col)
        if hasattr(MODS[key], "icon"):
            try:
                return MODS[key].icon(d, cx, cy, col)
            except Exception:
                note(key)
        f, letter = s.F(26, "Bold"), s.LABELS[key][:1]
        d.text((cx - d.textlength(letter, font=f) / 2, cy - 17), letter, font=f, fill=col)

    def do_action(q):
        mod = MODS.get(q.get("a"))
        if not hasattr(mod, "action"):
            return base_action(q)
        mod.action(q)
        with s.LOCK:
            s.S["pin"] = q["a"]
        s.save()
        return True

    def refresh_all():
        base_refresh()
        refresh()

    s.icon, s.do_action, s.refresh_all = icon, do_action, refresh_all


def refresh():
    for name, mod in MODS.items():
        if hasattr(mod, "refresh"):
            try:
                mod.refresh()
            except Exception as e:  # usually just no Wi-Fi: keep showing the last data
                print(f"screen_{name}.py refresh failed: {type(e).__name__}: {str(e)[:200]}", flush=True)


def drawer(s, name, mod):
    def draw():
        if hasattr(mod, "draw"):
            try:
                ERRORS.pop(name, None)
                c = mod.draw()
                c.im, c.zones
                return c
            except Exception:
                note(name)
        c = s.Canvas(name, s.LABELS[name])
        c.d.text((s.CX, s.HEAD + 24), f"screen_{name}.py has a problem:", font=s.F(20, "Bold"), fill=0)
        for i, line in enumerate(s.wrap(c.d, ERRORS[name].strip().splitlines()[-1], s.F(18), s.CR - s.CX, 8)):
            c.d.text((s.CX, s.HEAD + 60 + i * 26), line, font=s.F(18), fill=0)
        return c.finish()
    return draw


def add_to_sidebar(s):
    """Each new screen gets a place in the sidebar once, if one is free. After that the studio decides."""
    known = s.S.setdefault("known_screens", [])
    new = [n for n in MODS if n not in known]
    for n in new:
        known.append(n)
        if n not in s.CFG["screens"] and len(s.CFG["screens"]) < 7:
            s.CFG["screens"] = s.CFG["screens"] + [n]
            s.save_cfg()
    if new:
        s.save()


if __name__ == "__main__":  # on a laptop: python screens.py <name> <picture.png>
    import server as s
    load(s)
    name, out = sys.argv[1], sys.argv[2]
    if name not in s.DRAW:
        sys.exit(f"No screen called {name}. There are: " + ", ".join(s.DRAW))
    if hasattr(MODS.get(name), "refresh"):
        try:
            MODS[name].refresh()
        except Exception:
            print("refresh() failed:\n" + traceback.format_exc(limit=-3))
    data = s.render(name, for_kindle=False)
    with open(out, "wb") as f:
        f.write(data)
    sys.exit(1 if name in ERRORS else 0)
''',
    'screen_focus.py': r'''"""Focus timer: a ring that empties in place. When it ends it can pause Spotify."""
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
''',
    'run.py': r'''import kindle_opts
kindle_opts.main()
''',
    'dash.sh': r'''#!/bin/sh
# start | stop | test : the dashboard server on this Kindle
D=/mnt/us/kindle-dash
P=$D/py
T=/tmp/kindle-dash
mkdir -p $T
alive() { [ -f $T/pid ] && grep -q run.py "/proc/$(cat $T/pid)/cmdline" 2>/dev/null; }
setup() {
  z=$(date +%z)
  [ "$z" = "+0000" ] && [ -f $D/tz ] && z=$(cat $D/tz)
  r=${z#?}; h=${r%??}; m=${r#??}
  case "$z" in +*) o=- ;; *) o=+ ;; esac
  export TZ="<$z>$o$h:$m"
  export PYTHONHOME=$P MALLOC_ARENA_MAX=2 PYTHONOPTIMIZE=1
  for c in /mnt/us/koreader/data/ca-bundle.crt /etc/ssl/certs/ca-certificates.crt /etc/ssl/cert.pem; do
    [ -f $c ] && export SSL_CERT_FILE=$c && break
  done
  cd $D/server || exit 1
}
run() { $P/lib/runtime/ld-linux-armhf.so.3 --library-path $P/lib/runtime:$P/lib/external $P/bin/python3 run.py "$@"; }
case "$1" in
  start)
    alive && exit 0
    setup
    exec </dev/null >$T/log 2>&1
    nice -n 5 $P/lib/runtime/ld-linux-armhf.so.3 --library-path $P/lib/runtime:$P/lib/external $P/bin/python3 run.py &
    echo $! >$T/pid ;;
  stop)
    alive && kill "$(cat $T/pid)"
    iptables -D INPUT -p tcp --dport 8788 -j ACCEPT 2>/dev/null
    rm -rf $T/pid $T/img $T/studio $T/spin-* ;;
  test) setup; run --selftest ;;
esac
''',
    '2-kindle-dash.lua': r'''-- Runs the dashboard server on this Kindle only while the dashboard is open.
-- Delete this file to switch it off.
local userpatch = require("userpatch")
local UIManager = require("ui/uimanager")
local InfoMessage = require("ui/widget/infomessage")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")

local SH = "/bin/sh /mnt/us/kindle-dash/dash.sh "
local NUDGE = "/tmp/kindle-dash/nudge"
local opened_once = false  -- the dashboard opens by itself once per KOReader start, not after every book
local active               -- the plugin instance that owns the running server

local function http_get(path, key, timeout)
    local http, ltn12 = require("socket.http"), require("ltn12")
    local old, out = http.TIMEOUT, {}
    http.TIMEOUT = timeout or 1
    local ok, code = http.request{ url = "http://127.0.0.1:8787" .. path, sink = ltn12.sink.table(out),
                                   headers = { ["access-token"] = key } }
    http.TIMEOUT = old
    return ok == 1 and code == 200 and table.concat(out) or nil
end

local function server_start()
    os.execute("DASH_PARENT=$PPID " .. SH .. "start")
end

local function server_stop()
    os.execute(SH .. "stop")
end

local function patch(Trmnl)
    if Trmnl.kindle_dash then return end
    Trmnl.kindle_dash = true
    local o_start, o_stop, o_suspend, o_resume = Trmnl.startAutoRefresh, Trmnl.stopAutoRefresh, Trmnl.onSuspend, Trmnl.onResume
    local o_online, o_toggle, o_interactive, o_menu =
        Trmnl.whenOnline, Trmnl.createAutoRefreshToggle, Trmnl.onTrmnlStartInteractive, Trmnl.addToMainMenu

    -- start the server if needed, wait until it answers, then carry on
    function Trmnl:withServer(cb)
        if http_get("/health") then return cb() end
        if self.dash_wait then return end
        server_start()
        local msg = InfoMessage:new{ text = "Starting dashboard…" }
        UIManager:show(msg)
        local tries = 0
        self.dash_wait = function()
            tries = tries + 1
            if http_get("/health") then
                self.dash_wait = nil
                UIManager:close(msg)
                cb()
            elseif tries >= 45 then
                self.dash_wait = nil
                UIManager:close(msg)
                server_stop()
                UIManager:show(InfoMessage:new{ text = "The dashboard server didn't start.\nDetails: /tmp/kindle-dash/log" })
            else
                UIManager:scheduleIn(1, self.dash_wait)
            end
        end
        self.dash_msg = msg
        UIManager:scheduleIn(1, self.dash_wait)
    end

    function Trmnl:dashWatch()
        local last = lfs.attributes(NUDGE, "modification")
        if self.dash_poll then UIManager:unschedule(self.dash_poll) end
        self.dash_poll = function()
            if not self.auto_refresh_enabled then return end
            local at = lfs.attributes(NUDGE, "modification")
            if at and at ~= last then
                last = at
                self:fetchAndDisplay()
            end
            UIManager:scheduleIn(4, self.dash_poll)
        end
        UIManager:scheduleIn(4, self.dash_poll)
    end

    function Trmnl:startAutoRefresh()
        local by_hand = self.dash_by_hand
        self.dash_by_hand = nil
        if not by_hand then
            if opened_once then
                self.auto_refresh_enabled = false
                return
            end
        end
        opened_once = true
        active = self
        self:withServer(function()
            o_start(self)
            self:dashWatch()
        end)
    end

    function Trmnl:dashCancelWait()
        if self.dash_wait then
            UIManager:unschedule(self.dash_wait)
            UIManager:close(self.dash_msg)
            self.dash_wait = nil
        end
    end

    function Trmnl:stopAutoRefresh()
        self:dashCancelWait()
        if self.dash_poll then UIManager:unschedule(self.dash_poll); self.dash_poll = nil end
        self:dashSpinStop()
        o_stop(self)
        if active == self then
            active = nil
            server_stop()
        end
    end

    function Trmnl:onSuspend()
        self:dashSpinStop()
        self:dashCancelWait()
        o_suspend(self)
        if active == self then
            if self.dash_poll then UIManager:unschedule(self.dash_poll) end
            server_stop()
        end
    end

    function Trmnl:onResume()
        if active ~= self then return o_resume(self) end
        self:withServer(function()
            if self.auto_refresh_enabled then
                o_resume(self)
            else  -- it went to sleep before the dashboard had opened
                o_start(self)
            end
            self:dashWatch()
        end)
    end

    -- the server is on this device: no need to wait for Wi-Fi to settle, or for Wi-Fi at all
    -- (withServer also restarts the server if it ever died)
    function Trmnl:_doFetchAndDisplay()
        active = active or self
        self:withServer(function() self:_performFetch() end)
    end
    function Trmnl:whenOnline(cb)
        local done = false
        local function once() if not done then done = true; cb() end end
        o_online(self, once)  -- switches Wi-Fi on in the background when it is off
        once()
    end

    function Trmnl:createAutoRefreshToggle()
        local item = o_toggle(self)
        local cb = item.callback
        item.callback = function(...)
            self.dash_by_hand = true
            return cb(...)
        end
        return item
    end
    function Trmnl:onTrmnlStartInteractive()
        self.dash_by_hand = true
        return o_interactive(self)
    end

    function Trmnl:addToMainMenu(items)
        o_menu(self, items)
        table.insert(items.trmnl.sub_item_table, 4, {
            text = "Open studio on phone",
            callback = function() self:openStudio() end,
        })
    end

    -- show a QR code for the studio; it closes by itself after 10 minutes without use
    function Trmnl:openStudio()
        self:withServer(function()
            local url = http_get("/kindle/studio", self.settings.api_key, 5)
            if not url then
                UIManager:show(InfoMessage:new{ text = "Turn on Wi-Fi first." })
                return
            end
            active = active or self
            if not self.auto_refresh_enabled then  -- opened from the menu: stop the server once the studio closes
                local function check()
                    if active ~= self or self.auto_refresh_enabled then return end
                    if lfs.attributes("/tmp/kindle-dash/studio", "modification") then
                        UIManager:scheduleIn(60, check)
                    else
                        active = nil
                        server_stop()
                    end
                end
                UIManager:scheduleIn(60, check)
            end
            local Screen = require("device").screen
            local size = math.floor(math.min(Screen:getWidth(), Screen:getHeight()) * 0.8)
            UIManager:show(require("ui/widget/qrmessage"):new{ text = url, width = size, height = size })
        end)
    end

    -- spin the record: swap only the label's square, using the e-ink screen's fast black and white mode
    local o_display, o_fetch = Trmnl.displayImage, Trmnl.fetchScreenMetadata
    function Trmnl:fetchScreenMetadata()
        local response, reason = o_fetch(self)
        self.dash_spin_info = type(response) == "table" and response.spin or nil
        self.dash_live_info = type(response) == "table" and response.live or nil
        return response, reason
    end
    function Trmnl:dashSpinStop()
        if self.dash_spin then UIManager:unschedule(self.dash_spin); self.dash_spin = nil end
    end
    -- when a menu or message closes, KOReader repaints the whole picture: put the latest part back on top of it
    local function keep(widget, info, part)
        local o_paint = widget.paintTo
        if not o_paint then return end
        widget.paintTo = function(w, bb, x, y)
            o_paint(w, bb, x, y)
            local p = part()
            if p then bb:blitFrom(p, info.x, info.y, 0, 0, info.w or info.size, info.h or info.size) end
        end
    end

    -- a part of the picture that changes by itself, such as the timer: ask the server for it when it is due
    function Trmnl:dashLive(info)
        local Screen, Blitbuffer = require("device").screen, require("ffi/blitbuffer")
        local widget, now, misses = self.image_widget, nil, 0
        keep(widget, info, function() return now end)
        self.dash_spin = function()
            if self.image_widget ~= widget then return end
            local wait = 1  -- under a menu: look again in a second
            if UIManager:getTopmostVisibleWidget() == widget then
                local data = http_get("/kindle/live", self.settings.api_key, 5)
                local nl = data and data:find("\n", 1, true)
                local due = nl and tonumber(data:sub(1, nl - 1))
                if due and #data - nl == info.w * info.h then
                    local old = now
                    now = Blitbuffer.fromstring(info.w, info.h, Blitbuffer.TYPE_BB8, data:sub(nl + 1), info.w)
                    if old then old:free() end
                    Screen.bb:blitFrom(now, info.x, info.y, 0, 0, info.w, info.h)
                    Screen:refreshUI(info.x, info.y, info.w, info.h)
                    wait, misses = math.max(1, due), 0
                elseif due then
                    return  -- it ended: the server asks for a new picture
                else
                    misses = misses + 1
                    if misses > 5 then return self:fetchAndDisplay() end  -- this restarts the server if it died
                    wait = 2
                end
            end
            UIManager:scheduleIn(wait, self.dash_spin)
        end
        UIManager:scheduleIn(info.next, self.dash_spin)
    end

    function Trmnl:displayImage(path)
        self:dashSpinStop()
        local shown = o_display(self, path)
        local live = self.dash_live_info
        if shown ~= false and live then
            local Screen = require("device").screen
            if Screen:getWidth() == live.sw and Screen:getHeight() == live.sh then self:dashLive(live) end
            return shown
        end
        local info = self.dash_spin_info
        local Screen = require("device").screen
        if shown == false or not info or Screen:getWidth() ~= info.sw or Screen:getHeight() ~= info.sh then return shown end
        local Blitbuffer = require("ffi/blitbuffer")
        local widget, size, step = self.image_widget, info.size, info.ms / 1000
        local frames, i, turns = nil, 0, 0
        keep(widget, info, function() return frames and frames[i + 1] end)
        self.dash_spin = function()
            if self.image_widget ~= widget then return end
            if not frames then
                local f = io.open(info.file, "rb")
                local data = f and f:read("*all")
                if f then f:close() end
                if data and #data == size * size * info.n then
                    frames = {}
                    for k = 1, info.n do
                        frames[k] = Blitbuffer.fromstring(size, size, Blitbuffer.TYPE_BB8, data:sub((k - 1) * size * size + 1, k * size * size), size)
                    end
                end
            elseif UIManager:getTopmostVisibleWidget() == widget then  -- paused under pop-ups and menus
                i = i + 1
                if i == info.n then i, turns = 0, turns + 1 end
                Screen.bb:blitFrom(frames[i + 1], info.x, info.y, 0, 0, size, size)
                if i == 0 and turns % 10 == 0 then
                    Screen:refreshUI(info.x, info.y, size, size)  -- wipes off ghosting
                else
                    Screen:refreshA2(info.x, info.y, size, size)
                end
            end
            UIManager:scheduleIn(frames and step or 0.5, self.dash_spin)
        end
        UIManager:scheduleIn(1, self.dash_spin)
        return shown
    end

    local o_action = Trmnl.sendAction
    function Trmnl:sendAction(params)
        if params.a == "studio" then return self:openStudio() end
        return o_action(self, params)
    end
end

userpatch.registerPatchPluginFunc("trmnl", function(plugin)
    local ok, err = pcall(patch, plugin)
    if not ok then logger.err("kindle-dash patch failed:", err) end
end)
''',
}


def ssh(ip, cmd, data=None, timeout=600):
    r = subprocess.run(["ssh", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "LogLevel=ERROR",
                        "-o", "ConnectTimeout=8", "-o", "BatchMode=yes", "root@" + ip, cmd], input=data, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr.decode(errors="replace").strip()


def must(ip, what, cmd, data=None):
    code, out, err = ssh(ip, cmd, data)
    if code:
        raise RuntimeError(f"{what} failed. {err[:300]}")
    return out


def phone(cmd):
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "start_server.py"), *cmd], capture_output=True)


def pack():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        def add(name, data):
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), int(time.time())
            tar.addfile(info, io.BytesIO(data))
        for base, _, names in os.walk(SRV):
            rel = os.path.relpath(base, SRV)
            if rel.split(os.sep)[0] in ("images", "__pycache__"):
                continue
            for n in names:
                if n.endswith((".log", ".bak", ".tmp", ".moved", ".pyc")):
                    continue
                add(os.path.normpath(os.path.join("server", rel, n)), open(os.path.join(base, n), "rb").read())
        cat = os.path.join(ROOT, "catalog")
        for n in os.listdir(cat) if os.path.isdir(cat) else []:
            add("catalog/" + n, open(os.path.join(cat, n), "rb").read())
        for n, text in FILES.items():
            add({"dash.sh": n, "2-kindle-dash.lua": n}.get(n, "server/" + n), text.encode())
        add("tz", time.strftime("%z").encode())
    return buf.getvalue()


def bring_back(ip):
    """Copy the live tasks, habits, settings and Spotify login back to this phone."""
    for n in PRIVATE:
        code, out, _ = ssh(ip, f"cat {K}/server/{n}")
        try:
            json.loads(out)
        except ValueError:
            continue
        if code == 0:
            path = os.path.join(SRV, n)
            with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(out)
            os.replace(path + ".tmp", path)


def test(ip):
    print("Testing on the Kindle (up to 2 minutes)...")
    code, out, err = ssh(ip, f"sh {K}/dash.sh test 2>&1", timeout=240)
    text = out.decode(errors="replace")
    m = re.search(r"^RESULT (.*)$", text, re.M)
    if not m:
        print((text + err)[-1500:])
        return ["the server doesn't run on this Kindle (details above)"]
    r = json.loads(m[1])
    slow = max(r["draw_s"].values(), default=0)
    print(f"  Start-up time   {r['start_s']} s\n  Slowest screen  {slow} s\n  Server memory   {r['server_mb']} MB\n"
          f"  Memory left     {r['free_mb']} MB\n  Clock           {r['clock']}\n  Internet        {r['internet']}\n"
          f"  Spotify         {r['spotify']}\n  Kindle to itself {r['local']}")
    bad = []
    if slow > 4:
        bad.append(f"drawing a screen takes {slow} s, which is too slow to be pleasant")
    if r["free_mb"] and r["free_mb"] < 50:
        bad.append(f"only {r['free_mb']} MB of memory is left")
    if r["internet"] != "ok":
        bad.append("the server can't reach the internet")
    if r["local"] != "ok":
        bad.append("the Kindle blocks the server's local connection")
    return bad


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ip", required=True)
    for f in ("--test", "--login", "--undo"):
        p.add_argument(f, action="store_true")
    a = p.parse_args()
    ip = a.ip
    if not os.path.exists(os.path.join(SRV, "server.py")):
        sys.exit("Run this from inside the kindle-trmnl folder.")
    code, _, err = ssh(ip, "echo ok")
    if code:
        sys.exit("Can't log in to the Kindle. Start the SSH server in KOReader and check the IP it shows.\n" + err[:200])

    if a.undo:
        must(ip, "Stopping", f"sh {K}/dash.sh stop; true")
        bring_back(ip)
        must(ip, "Restoring", f"[ -f {K}/old_server.txt ] && cp {K}/old_server.txt {PLUGIN}/server.txt; rm -f {PATCH}")
        phone([])
        print(f"This phone is the server again. On the Kindle: Exit > Restart KOReader.\nTo free the space too: ssh -p 2222 root@{ip} rm -r {K}")
        return

    if a.login:
        if subprocess.run([sys.executable, "spotify_live.py", "--login"]).returncode:
            sys.exit(1)
        path = os.path.join(SRV, "spotify.json")
        must(ip, "Copying the login", f"cat > {K}/server/spotify.json", open(path, "rb").read())
        os.replace(path, path + ".moved")
        print("Copied to the Kindle. Close and reopen the dashboard.")
        return

    if "def _np_tick" not in open(os.path.join(SRV, "server.py"), encoding="utf-8").read():
        sys.exit("Install the Music screen first: python spotify_live.py")
    installed = ssh(ip, f"[ -f {PATCH} ]")[0] == 0
    if ssh(ip, f"[ -x {K}/py/bin/python3 ] || [ -x {BUNDLE}/bin/python3 ]")[0]:
        sys.exit("The Kindle Library plugin is missing. It provides the Python this needs, so install it first.")

    print("Stopping the server on this phone...")
    if installed:
        must(ip, "Stopping", f"sh {K}/dash.sh stop; true")
        bring_back(ip)  # keep newer tasks and habits from the Kindle
    phone(["--stop"])
    ok = False
    try:
        print("Copying the server to the Kindle...")
        must(ip, "Copying", f"mkdir -p {K} && cd {K} && rm -rf server && tar -xf -", pack())
        print("Copying Python (the first time takes a few minutes)...")
        must(ip, "Copying Python", f"if [ ! -f {K}/py/.done ]; then rm -rf {K}/py && mkdir -p {K}/py/lib && cp -r {BUNDLE}/bin {K}/py/ && "
                                   f"cp -r {BUNDLE}/lib/runtime {BUNDLE}/lib/external {BUNDLE}/lib/python3.11 {K}/py/lib/ && "
                                   f"cd {K}/py/lib/python3.11/site-packages && rm -rf lxml* Crypto* pycryptodome* bs4* beautifulsoup4* && touch {K}/py/.done; fi")
        bad = test(ip)
        if bad:
            print("\nNot installed, because " + "; ".join(bad) + ".")
        elif a.test:
            print("\nPassed. Nothing was switched over. Run it again without --test to install.")
        else:
            must(ip, "Switching over", f"mkdir -p {KO}/patches && {{ [ -f {K}/old_server.txt ] || cp {PLUGIN}/server.txt {K}/old_server.txt; }} && "
                                       f"cp {K}/2-kindle-dash.lua {PATCH} && echo http://127.0.0.1:8787 > {PLUGIN}/server.txt")
            ok = True
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        print("\nStopped:", e)
    if ok:
        login = os.path.join(SRV, "spotify.json")
        if os.path.exists(login):  # one login can't be used by two servers: Spotify cancels the older copy
            os.replace(login, login + ".moved")
        print("\nInstalled. On the Kindle: Exit > Restart KOReader. You can close Termux now.")
    else:
        bring_back(ip)
        if installed:
            login = os.path.join(SRV, "spotify.json")
            if os.path.exists(login):
                os.replace(login, login + ".moved")
        else:
            phone([])
            print("This phone is still the server, as before.")
        sys.exit(0 if a.test else 1)


if __name__ == "__main__":
    main()
