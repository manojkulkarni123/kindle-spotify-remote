"""Adds a Spotify screen to kindle-trmnl: a record with its cover, and play / skip / volume buttons.

Run from the kindle-trmnl folder:
  python spotify_live.py            install, and log in to Spotify
  python spotify_live.py --login    log in again (Spotify asks for this every 6 months)
  python spotify_live.py --check    test whether this device can nudge the Kindle
  python spotify_live.py --undo     remove the screen and the saved login

Needs Spotify Premium and your own app from developer.spotify.com with this redirect URI:
  http://127.0.0.1:8888/callback
The login is saved only on this device, in server/spotify.json. No client secret is used."""
import base64, hashlib, json, os, re, secrets, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.getcwd()
SERVER = os.path.join(ROOT, "server", "server.py")
CFG = os.path.join(ROOT, "server", "config.json")
AUTH = os.path.join(ROOT, "server", "spotify.json")
BEGIN, END = "# >>> nowplaying", "# <<< nowplaying"
MAIN = 'if __name__ == "__main__":'
REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"

BLOCK = r'''# >>> nowplaying
import urllib.error
LABELS["music"] = "Music"
SP_AUTH = os.path.join(HERE, "spotify.json")
_sp = {"at": 0, "t": None, "msg": None, "access": None, "exp": 0, "for": None, "wait": 0, "art_for": None, "art": None, "heard": 0}
_sp_lock = threading.RLock()
_sp_relogin = "Spotify login expired. In Termux run: python spotify_live.py --login"


class SpotifyError(Exception):
    """The message is safe to show on screen."""


def _sp_token():
    auth = load_json(SP_AUTH, {})
    if not auth.get("refresh_token"):
        raise SpotifyError(_sp_relogin if auth.get("client_id") else "Not logged in. In Termux run: python spotify_live.py")
    if _sp["access"] and _sp["for"] == auth.get("login_at") and time.time() < _sp["exp"] - 60:
        return _sp["access"]
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": auth["refresh_token"],
                                   "client_id": auth["client_id"]}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request("https://accounts.spotify.com/api/token", data=body), timeout=6) as r:
            tok = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 400 and b"invalid_grant" in e.read():
            auth.pop("refresh_token")
            _sp_save(auth)
            raise SpotifyError(_sp_relogin)
        raise SpotifyError(f"Spotify login problem (error {e.code}).")
    if tok.get("refresh_token"):  # Spotify may swap it; the old one then stops working
        auth["refresh_token"] = tok["refresh_token"]
        _sp_save(auth)
    _sp.update(access=tok["access_token"], exp=time.time() + tok.get("expires_in", 3600), **{"for": auth.get("login_at")})
    return _sp["access"]


def _sp_save(auth):
    tmp = SP_AUTH + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(auth, f)
    os.replace(tmp, SP_AUTH)


def _sp_call(method, path, retry=True):
    if time.time() < _sp["wait"]:
        raise SpotifyError("Spotify asked us to slow down. Trying again soon.")
    req = urllib.request.Request("https://api.spotify.com/v1" + path, method=method, data=None if method == "GET" else b"",
                                 headers={"Authorization": "Bearer " + _sp_token()})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            raw = r.read()
            return json.loads(raw) if r.status == 200 and raw.strip().startswith(b"{") else None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        if e.code == 401 and retry:
            _sp["access"] = None
            return _sp_call(method, path, retry=False)
        if e.code == 429:
            after = str(e.headers.get("Retry-After") or "")
            pause = int(after) if after.isdigit() else 60
            _sp["wait"] = time.time() + (max(pause, 900) if "QUOTA_EXCEEDED" in body else max(pause, 30))
            raise SpotifyError("Spotify asked us to slow down. Trying again soon.")
        if e.code == 404:
            raise SpotifyError("Open Spotify on your phone or laptop first.")
        if e.code == 403:
            raise SpotifyError("Spotify needs Premium for this." if "PREMIUM" in body.upper() else "Spotify can't do that right now.")
        raise SpotifyError(f"Spotify error {e.code}.")


def _sp_fetch(force=False):
    with _sp_lock:
        if not force and time.time() - _sp["at"] < 4:
            return
        _sp["at"] = time.time()
        try:
            r = _sp_call("GET", "/me/player?additional_types=track,episode")
            _sp["msg"] = None
        except SpotifyError as e:
            _sp["msg"] = str(e)
            if _sp["t"]:
                _sp["t"]["playing"] = False
            return
        except Exception as e:
            _sp["msg"] = "Can't reach Spotify. Check the phone's internet."
            print("spotify failed:", type(e).__name__, flush=True)
            return
        it = (r or {}).get("item")
        if not it:  # nothing open, or an ad: keep showing the last song
            _sp["t"] = {**(_sp["t"] or S.get("sp_last") or {}), "playing": False, "vol": None} if (_sp["t"] or S.get("sp_last")) else None
        else:
            show = it.get("show") or {}
            alb = it.get("album") or {}
            dev = r.get("device") or {}
            imgs = alb.get("images") or it.get("images") or show.get("images") or []
            _sp["t"] = {"id": it.get("id") or it.get("uri") or it.get("name", ""), "title": it.get("name", ""),
                        "artist": ", ".join(a.get("name", "") for a in it.get("artists") or []) or show.get("name", ""),
                        "album": alb.get("name", ""), "playing": bool(r.get("is_playing")), "pos": r.get("progress_ms") or 0,
                        "dur": it.get("duration_ms") or 0, "got": time.time(), "img": imgs[0].get("url") if imgs else "",
                        "vol": dev.get("volume_percent") if dev.get("supports_volume", True) else None, "dev": dev.get("name", "")}
            S["sp_last"] = _sp["t"]
            if _sp["t"]["playing"]:
                _sp["heard"] = time.time()
        t = _sp["t"]
        if t and t.get("img") != _sp["art_for"]:
            _sp.update(art_for=t.get("img"), art=None)
            if t.get("img"):
                try:
                    with urllib.request.urlopen(t["img"], timeout=6) as f:
                        im = Image.open(io.BytesIO(f.read())).convert("L")
                    _sp["art"] = ImageOps.autocontrast(ImageOps.fit(im, (164, 164), Image.LANCZOS), cutoff=1)
                except Exception as e:
                    _sp["art_for"] = None  # try again next time
                    print("cover failed:", type(e).__name__, flush=True)


def _sp_pos(t):
    return min(t.get("dur", 0), t.get("pos", 0) + (int((time.time() - t.get("got", 0)) * 1000) if t.get("playing") else 0))


def _sp_action(v):
    """Runs a tap with as few Spotify calls as possible. Problems are shown on the screen itself."""
    with _sp_lock:
        t = _sp["t"]
        if v == "refresh" or not t:
            return _sp_fetch(force=True)
        try:
            if v == "toggle":  # do what the button on screen said, then show it straight away
                want = not t.get("playing")
                _sp_call("PUT", "/me/player/" + ("play" if want else "pause"))
                t.update(pos=_sp_pos(t), got=time.time(), playing=want)
                _sp.update(at=time.time(), msg=None, heard=time.time())
            elif v in ("up", "down"):
                if t.get("vol") is None:
                    raise SpotifyError("This device's volume can't be changed from here.")
                vol = max(0, min(100, t["vol"] + (10 if v == "up" else -10)))
                _sp_call("PUT", f"/me/player/volume?volume_percent={vol}")
                t["vol"] = vol
                _sp.update(at=time.time(), msg=None)
            else:
                old = (t.get("id"), _sp_pos(t))
                _sp_call("POST", "/me/player/" + v)
                for _ in range(3):  # usually ready on the first look
                    time.sleep(.35)
                    _sp_fetch(force=True)
                    if _sp["msg"] or _sp["t"].get("id") != old[0] or _sp_pos(_sp["t"]) < old[1]:
                        break
        except SpotifyError as e:
            msg = str(e)
            if v == "toggle" and "right now" in msg:  # it was already changed on the phone: just catch up
                return _sp_fetch(force=True)
            _sp_fetch(force=True)
            _sp["msg"] = msg
        except Exception as e:
            _sp["msg"] = "Can't reach Spotify. Check the phone's internet."
            print("spotify tap failed:", type(e).__name__, flush=True)


_disc = {}


def _sp_record(im, x, y, s, t):
    """A record with the cover as its label. The label turns at 33 rpm; the arm moves inward as the song plays."""
    import math
    k = 3
    if s not in _disc:  # the black part never changes, so it is drawn once
        big = Image.new("L", (s * k, s * k), 255)
        bd, c = ImageDraw.Draw(big), s * k / 2
        bd.ellipse((0, 0, s * k - 1, s * k - 1), fill=0)
        for f in (.95, .90, .85, .80, .75, .70, .65, .60, .55):
            r = c * f
            bd.ellipse((c - r, c - r, c + r, c + r), outline=85, width=k)
        for a0 in (28, 208):  # light catching the grooves
            for f in range(54, 96, 2):
                r = c * f / 100
                bd.arc((c - r, c - r, c + r, c + r), a0, a0 + 24, fill=120, width=k)
        mask = Image.new("L", (s * k, s * k), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, s * k - 1, s * k - 1), fill=255)
        lm = Image.new("L", (164 * k, 164 * k), 0)
        ImageDraw.Draw(lm).ellipse((0, 0, 164 * k - 1, 164 * k - 1), fill=255)
        _disc[s] = (big.resize((s, s), Image.LANCZOS), mask.resize((s, s), Image.LANCZOS), lm.resize((164, 164), Image.LANCZOS))
    disc, mask, lmask = _disc[s]
    im.paste(disc, (x, y), mask)
    pos = _sp_pos(t)
    label = _sp["art"]
    if not label:
        label = Image.new("L", (164, 164), 225)
        ld = ImageDraw.Draw(label)
        ld.rectangle((30, 34, 134, 40), fill=60)
        ld.rectangle((50, 48, 114, 52), fill=130)
    cx, cy = x + s // 2, y + s // 2
    im.paste(label, (cx - 82, cy - 82), lmask)
    d = ImageDraw.Draw(im)
    d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=255, outline=0, width=2)
    # tonearm: pivot outside the record, needle on the groove for this point of the song
    R, px, py = s / 2, x + s + 14, y + 34
    if t.get("playing"):
        frac = .4
        r, dist = R * (.95 - .38 * min(1, frac)), math.hypot(px - cx, py - cy)
        arm = R * 1.18
        base = math.atan2(cy - py, cx - px)
        off = math.acos(max(-1, min(1, (arm ** 2 + dist ** 2 - r ** 2) / (2 * arm * dist))))
        ang = base - off
    else:
        arm, ang = R * 1.18, math.radians(92)
    nx, ny = px + arm * math.cos(ang), py + arm * math.sin(ang)
    w, h = s + 60, s + 40
    for width, col in ((13, 255), (7, 0)):  # white edge keeps it visible over the black
        m = Image.new("L", (w * 2, h * 2), 0)
        md = ImageDraw.Draw(m)
        P = lambda a, b: ((a - x) * 2, (b - y + 10) * 2)
        md.line((P(px, py), P(nx, ny)), fill=255, width=width * 2)
        hx, hy = nx - 26 * math.cos(ang), ny - 26 * math.sin(ang)
        md.line((P(hx, hy), P(nx, ny)), fill=255, width=(width + 9) * 2)
        q, e = P(px, py), (width + 12)
        md.ellipse((q[0] - e * 1.4, q[1] - e * 1.4, q[0] + e * 1.4, q[1] + e * 1.4), fill=255)
        im.paste(col, (x, y - 10), m.resize((w, h), Image.LANCZOS))


def _sp_button(c, box, kind):
    d = c.d
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    main = kind in ("play", "pause")
    d.rounded_rectangle(box, radius=16, outline=0, width=2, fill=0 if main else 255)
    col = 255 if main else 0
    if kind == "play":
        d.polygon([(cx - 13, cy - 20), (cx - 13, cy + 20), (cx + 21, cy)], fill=col)
    elif kind == "pause":
        d.rectangle((cx - 15, cy - 19, cx - 5, cy + 19), fill=col)
        d.rectangle((cx + 5, cy - 19, cx + 15, cy + 19), fill=col)
    elif kind in ("next", "previous"):
        m = 1 if kind == "next" else -1
        d.polygon([(cx - 15 * m, cy - 16), (cx - 15 * m, cy + 16), (cx + 10 * m, cy)], fill=col)
        d.rectangle((min(cx + 10 * m, cx + 15 * m), cy - 16, max(cx + 10 * m, cx + 15 * m), cy + 16), fill=col)
    else:
        d.polygon([(cx - 30, cy - 6), (cx - 22, cy - 6), (cx - 12, cy - 15), (cx - 12, cy + 15), (cx - 22, cy + 6), (cx - 30, cy + 6)], fill=col)
        d.rectangle((cx + 4, cy - 2, cx + 26, cy + 2), fill=col)
        if kind == "up":
            d.rectangle((cx + 13, cy - 11, cx + 17, cy + 11), fill=col)
    c.zone(box, a="music", v="toggle" if main else kind)


def draw_music():
    _sp_fetch()
    t = _sp["t"]
    playing = bool(t and t.get("playing"))
    c = Canvas("music", "Now playing" if playing else ("Paused" if t else "Music"))
    d = c.d
    if not t:
        for k, ln in enumerate(wrap(d, _sp["msg"] or "Start a song in Spotify, then tap here.", F(22, "Medium"), CR - CX)):
            d.text((CX, 110 + k * 30), ln, font=F(22, "Medium"), fill=0)
        c.zone((CX, HEAD, CR, LH), a="music", v="refresh")
        return c.finish()
    ax, ay, s = CX + 2, HEAD + 30, 350
    _sp_record(c.im, ax, ay, s, t)
    tx = ax + s + 58
    size = 34 if len(t["title"]) < 18 else 26
    y = ay + 4
    for ln in wrap(d, t["title"], F(size, "Bold"), CR - tx, 5):
        d.text((tx, y), ln, font=F(size, "Bold"), fill=0)
        y += int(size * 1.2)
    y += 10
    for ln in wrap(d, t["artist"], F(20, "SemiBold"), CR - tx, 3):
        d.text((tx, y), ln, font=F(20, "SemiBold"), fill=0)
        y += 25
    if t.get("album") and t["album"] != t["title"]:
        y += 5
        for ln in wrap(d, t["album"], F(16), CR - tx, 2):
            d.text((tx, y), ln, font=F(16), fill=MID)
            y += 20
    weight = "SemiBold" if _sp["msg"] else "Regular"
    foot = _sp["msg"] or ("On " + t["dev"] if t.get("dev") else "")
    flines = wrap(d, foot, F(15, weight), CR - tx, 3) if foot else []
    for k, ln in enumerate(flines):
        d.text((tx, ay + s - 20 * (len(flines) - k)), ln, font=F(15, weight), fill=0 if _sp["msg"] else MID)
    kinds = ["previous", "pause" if playing else "play", "next"]
    if t.get("vol") is not None:
        kinds = ["down"] + kinds + ["up"]
    bw = (CR - ax - 12 * (len(kinds) - 1)) / len(kinds)
    for i, k in enumerate(kinds):
        x0 = int(ax + i * (bw + 12))
        _sp_button(c, (x0, 472, int(x0 + bw), 572), k)
    c.zone((CX, HEAD, CR, 466), a="music", v="refresh")
    return c.finish()


DRAW["music"] = draw_music
_np_icon, _np_refresh, _np_action = icon, refresh_seconds, do_action


def icon(d, key, cx, cy, col):
    if key != "music":
        return _np_icon(d, key, cx, cy, col)
    d.ellipse((cx - 11, cy + 4, cx - 2, cy + 12), fill=col)
    d.ellipse((cx + 3, cy + 1, cx + 12, cy + 9), fill=col)
    d.line((cx - 3, cy + 8, cx - 3, cy - 10), fill=col, width=3)
    d.line((cx + 11, cy + 5, cx + 11, cy - 13), fill=col, width=3)
    d.line((cx - 3, cy - 9, cx + 11, cy - 12), fill=col, width=5)


def refresh_seconds():
    """While Music is on screen: when the song is due to end. _np_watch nudges the Kindle for everything else."""
    base = _np_refresh()
    if S.get("last_screen") != "music" or not _sp["t"]:
        return base
    if time.time() < _sp["wait"]:
        return max(60, int(_sp["wait"] - time.time()))
    if _sp["t"].get("playing"):
        left = (_sp["t"].get("dur", 0) - _sp_pos(_sp["t"])) / 1000
        return int(max(3, left + 1))
    if time.time() - _sp["heard"] < 600:  # paused a moment ago: notice quickly when it starts again
        return base
    t, (qs, qe) = now(), CFG.get("quiet_hours", [23, 7])
    return base if t.hour >= qs or t.hour < qe else base


def do_action(q):
    if q.get("a") != "music":
        return _np_action(q)
    if q.get("v") not in ("toggle", "next", "previous", "up", "down", "refresh"):
        return False
    _sp_action(q["v"])
    with LOCK:
        S["pin"] = "music"
    save()
    return True


# ---- nudges: this device watches Spotify, and the Kindle only redraws when something really changed
_np_get = Handler.do_GET
_np_push = {"shown": None, "tried": None, "n": 0, "at": 0, "why": None, "busy": 0}


def _np_sig():
    t = _sp["t"]
    return (t.get("id"), bool(t.get("playing"))) if t else None


def _np_do_get(self):
    if self.headers.get("access-token") == CFG["device_key"]:
        _np_push["busy"] = time.time()  # the Kindle is already updating, so it needs no nudge
    _np_get(self)
    if self.path.split("?")[0] == "/api/display" and self.headers.get("access-token") == CFG["device_key"]:
        if S.get("kindle_ip") != self.client_address[0]:  # follows the Kindle when the hotspot changes its address
            S["kindle_ip"] = self.client_address[0]
            save()
        if S.get("last_screen") == "music":
            _np_push.update(shown=_np_sig(), n=0)


Handler.do_GET = _np_do_get


def _np_kindle(path):
    with urllib.request.urlopen(f"http://{S['kindle_ip']}:8080/koreader/" + path, timeout=4) as r:
        return r.read().decode("utf-8", "replace").strip()


def _np_nudge():
    """Asks KOReader to fetch, but only while the dashboard is open, so it never jumps over a book."""
    try:
        if _np_kindle("ui/trmnl/auto_refresh_enabled") != "true":
            why = "dashboard is closed on the Kindle"
        else:
            _np_kindle("broadcast/TrmnlFetch")
            why = "sent"
    except Exception as e:
        why = f"Kindle not reachable ({type(e).__name__}): is KOReader's HTTP inspector on?"
    if why != _np_push["why"]:
        print("nudge:", why, flush=True)
    _np_push["why"] = why
    return why == "sent"


def _np_tick():
    """One look at Spotify. Returns the seconds until the next one."""
    if S.get("last_screen") != "music" or not S.get("kindle_ip") or S.get("static"):
        return 10
    if time.time() < _sp["wait"]:
        return 30
    if time.time() - _np_push["busy"] < 4:
        return 3
    _sp_fetch()
    sig, p = _np_sig(), _np_push
    if sig and not _sp["msg"] and sig != p["shown"]:
        if sig != p["tried"]:
            p.update(tried=sig, n=0, at=0)
        if p["n"] < 3 and time.time() - p["at"] > 20:  # a few tries per change, never a stream of them
            p.update(n=p["n"] + 1, at=time.time())
            _np_nudge()
    if _sp["t"] and _sp["t"].get("playing"):
        return 8
    return 10 if time.time() - _sp["heard"] < 600 else 30


def _np_watch():
    time.sleep(5)
    while True:
        try:
            wait = _np_tick()
        except Exception as e:
            print("watch failed:", type(e).__name__, flush=True)
            wait = 30
        time.sleep(wait)


if __name__ == "__main__" and "--print-keys" not in sys.argv:
    threading.Thread(target=_np_watch, daemon=True).start()
# <<< nowplaying


'''


def check():
    state = os.path.join(ROOT, "server", "state.json")
    ip = json.load(open(state)).get("kindle_ip") if os.path.exists(state) else None
    if not ip:
        sys.exit("The Kindle hasn't contacted the server yet. Tap a button on the dashboard, wait 10 seconds, then try again.")
    print("Kindle address:", ip)
    try:
        with urllib.request.urlopen(f"http://{ip}:8080/koreader/ui/trmnl/auto_refresh_enabled", timeout=5) as r:
            state = r.read().decode().strip()
    except urllib.error.HTTPError as e:
        sys.exit(f"The HTTP inspector answered, but not as expected (error {e.code}). Start the dashboard on the Kindle and try again.")
    except Exception as e:
        sys.exit(f"Can't reach it ({type(e).__name__}). On the Kindle, start KOReader HTTP inspector, then try again.")
    print("Working. Song changes will show by themselves." if state == "true" else "Connected, but the dashboard is closed. Start it on the Kindle.")


def strip(src):
    if BEGIN not in src:
        return src
    a, b = src.index(BEGIN), src.index(END) + len(END)
    return src[:a] + src[b:].lstrip("\n")


def write_private(path, data):
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def login():
    old = json.load(open(AUTH)) if os.path.exists(AUTH) else {}
    cid = input("Spotify Client ID" + (" [keep current]" if old.get("client_id") else "") + ": ").strip() or old.get("client_id", "")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", cid):
        sys.exit("That isn't a Client ID. It's the 32 letters and numbers on your app's page. Nothing was changed.")
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(16)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = "https://accounts.spotify.com/authorize?" + urllib.parse.urlencode(
        {"client_id": cid, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES, "state": state,
         "code_challenge_method": "S256", "code_challenge": challenge})
    got = {}

    def take(link):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(link).query))
        if q.get("state") == state and (q.get("code") or q.get("error")):
            got.update(q)
            return True
        return False

    class Back(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path.startswith("/callback") and take(self.path)
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h2>You can go back to Termux now.</h2>" if ok else b"Not found")

        def log_message(self, *a):
            pass

    print("\nOpen this link in the browser on THIS device and tap Agree:\n\n" + url + "\n")
    if shutil.which("termux-open-url"):
        subprocess.run(["termux-open-url", url], capture_output=True)
    try:
        srv = HTTPServer(("127.0.0.1", 8888), Back)
        srv.timeout = 5
        print("Waiting up to 3 minutes...")
        end = time.time() + 180
        while not got and time.time() < end:
            srv.handle_request()
        srv.server_close()
    except OSError:
        print("Port 8888 is busy, so finish by hand.")
    if not got:
        print("If the browser ended on a 127.0.0.1 page that didn't load, copy that page's full address.")
        if not take(input("Paste it here: ").strip()):
            sys.exit("That address didn't match this login. Run the script again.")
    if not got.get("code"):
        sys.exit("Spotify said: " + got.get("error", "no code") + ". Nothing was changed.")
    body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT,
                                   "client_id": cid, "code_verifier": verifier}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request("https://accounts.spotify.com/api/token", data=body), timeout=20) as r:
            tok = json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"Spotify refused the login (error {e.code}). Run the script again.")
    write_private(AUTH, {"client_id": cid, "refresh_token": tok["refresh_token"], "login_at": int(time.time())})
    print("Logged in to Spotify.")


def main():
    if not os.path.exists(SERVER):
        sys.exit("Run this from inside the kindle-trmnl folder.")
    src = strip(open(SERVER, encoding="utf-8").read())
    if "--undo" in sys.argv:
        open(SERVER, "w", encoding="utf-8").write(src)
        if os.path.exists(AUTH):
            os.remove(AUTH)
        print("Music screen and Spotify login removed. Restart the server.")
        return
    if "--login" in sys.argv:
        return login()
    if "--check" in sys.argv:
        return check()
    if src.count(MAIN) != 1 or not all(x in src for x in ("def refresh_seconds", "def icon(", "def do_action(")):
        sys.exit("server.py looks different from the version this was made for. Nothing was changed.")
    new = src.replace(MAIN, BLOCK + MAIN)
    compile(new, SERVER, "exec")
    if os.path.exists(AUTH) and json.load(open(AUTH)).get("refresh_token"):
        print("Using your saved Spotify login.")
    else:
        login()
    cfg = json.load(open(CFG, encoding="utf-8")) if os.path.exists(CFG) else {}
    cfg.pop("lastfm", None)
    cfg.pop("listenbrainz", None)
    screens = cfg.get("screens") or ["today", "calendar", "habits", "days", "weather"]
    if "music" not in screens and len(screens) < 7:
        screens.append("music")
    cfg["screens"] = screens
    cfg.pop("music_seconds", None)
    if not os.path.exists(SERVER + ".bak"):
        shutil.copy(SERVER, SERVER + ".bak")
    open(SERVER, "w", encoding="utf-8").write(new)
    write_private(CFG, cfg)
    ig = os.path.join(ROOT, ".gitignore")  # never commit the login
    text = open(ig, encoding="utf-8").read() if os.path.exists(ig) else ""
    if "server/spotify.json" not in text:
        open(ig, "a", encoding="utf-8").write(("" if text.endswith("\n") or not text else "\n") + "server/spotify.json*\n")
    print("Done." if "music" in screens else "Done. You already have 7 screens: untick one in the studio and tick Music.")
    print("Now run: python scripts/start_server.py")


if __name__ == "__main__":
    main()
