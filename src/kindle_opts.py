"""Runs the dashboard server on the Kindle itself, tuned for a slow chip, little memory and a battery."""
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


_sidebar = s.Canvas._sidebar


def sidebar(self):
    """With a single screen, a small tab instead of one black bar down the whole side."""
    nav = [n for n in s.CFG["screens"] if n in s.LABELS]
    if len(nav) != 1:
        return _sidebar(self)
    d, f, col = self.d, s.F(15, "SemiBold"), 255 if nav[0] == self.active else 0
    d.line((s.SB, 0, s.SB, s.LH), fill=0, width=3)
    d.rectangle((0, 0, s.SB - 2, 99), fill=255 - col)
    s.icon(d, nav[0], s.SB / 2, 36, col)
    d.text(((s.SB - d.textlength(s.LABELS[nav[0]], font=f)) / 2, 62), s.LABELS[nav[0]], font=f, fill=col)
    self.zone((0, 0, s.SB, s.LH), a="show", screen=nav[0])


s.Canvas._sidebar = sidebar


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
