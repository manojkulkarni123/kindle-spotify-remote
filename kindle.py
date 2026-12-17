"""A desk dashboard for a jailbroken Kindle: Spotify, a focus timer, tasks, calendar, habits and weather. Run it on a computer on the same Wi-Fi.

  python kindle.py install     set everything up on the Kindle
  python kindle.py login       log in to Spotify (again every 6 months)
  python kindle.py studio      choose screens and settings in the browser
  python kindle.py update      install this file's version on the Kindle
  python kindle.py log         show the server's messages
  python kindle.py uninstall   remove everything it added

To change the code:
  python kindle.py pull              copy it to the folder kindle-code
  python kindle.py preview music     draw one screen here (needs: python -m pip install pillow)
  python kindle.py push              test the files you changed on the Kindle, and keep them only if they work

Needs Python 3.8 or newer and ssh. On the Kindle, start KOReader > Network > SSH server first.
Options: --ip 192.168.1.50 if the Kindle isn't found, --client-id <id> for Spotify, --yes to skip questions."""
import base64, concurrent.futures, hashlib, io, json, os, re, secrets, shutil, socket, stat, subprocess, sys, tarfile, tempfile, time
import urllib.error, urllib.parse, urllib.request, webbrowser, zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

K, KO = "/mnt/us/kindle-dash", "/mnt/us/koreader"
PLUGIN = KO + "/plugins/trmnl.koplugin"
PATCH, KEYS = KO + "/patches/2-kindle-dash.lua", KO + "/settings/SSH/authorized_keys"
REMEMBER = os.path.join(os.path.expanduser("~"), ".kindle-dash.json")
CODE = os.path.join(os.getcwd(), "kindle-code")
REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"

# The dashboard this is built on, at one fixed version. Each file is checked against its fingerprint.
BASE = "https://raw.githubusercontent.com/kairothq/kindle-trmnl/e9cba26f56777482cf0404d6d9e553478c7e5291/"
BASE_FILES = {
    "catalog/larapaper_recipes.json": "8963165c0315f49944499d604008aeb1d82d767e812f07c7f066728cb3ff3fe7",
    "catalog/trmnl_plugins.json": "7174ecba4d6ad2b0001065487906a233e6a7da267f8ff00168b70c7aefb285d1",
    "kindle/trmnl.koplugin/LICENSE": "b0072c65e49d76b9ac6b64f080360dea1610db67cac5131884d83d001641771d",
    "kindle/trmnl.koplugin/_meta.lua": "ad26c091fb4fd5c2ba2e88f00b414a790b0f70bdea2199c7e2a7574d2e6ca331",
    "kindle/trmnl.koplugin/apikey.txt": "8a812e2fa82bb3579562c2a69285e43cd4bab7d17da99075337d72d8e5021736",
    "kindle/trmnl.koplugin/main.lua": "a944db84638ebe2aa1f6d6c6818a6e1a4613a12ab7260818f19b0f922cdbeb87",
    "server/fonts/IBMPlexMono-Bold.ttf": "ac27abd6450a64dd94467580a02fe6235156d5b92f2926ebbc8e7489df64e0be",
    "server/fonts/IBMPlexSans.ttf": "3b031aa4216174205bd8471f88a49b91f093169e9e87bd5262242bc5967fe2e3",
    "server/fonts/OFL.txt": "7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da",
    "server/server.py": "3702e25339bccddff8620707d27aa125dd22f418210a523eae1c8df939ce2fd4",
    "server/studio.html": "045d66064f6985999adb524aefe2e350ffe838cdd11fd5712008d153e1afee16",
}
# Python and Pillow for the Kindle. Only dist/bin and dist/lib are used, not the plugin around them.
PYTHON_ZIP = "https://github.com/kaikozlov/kindle.koplugin/releases/download/v0.0.11/kindle-koplugin-armv7.zip"
PYTHON_SHA = "fbbda29e0d46a54ab9d3d8ddf9b606f02341ef789f45bd3463bcda05d853b330"

FILES = {
    'music.py': r'''# >>> nowplaying: the Music screen. kindle.py adds this to the end of kindle-trmnl's server.py
import urllib.error
LABELS["music"] = "Music"
SP_AUTH = os.path.join(HERE, "spotify.json")
_sp = {"at": 0, "t": None, "msg": None, "access": None, "exp": 0, "for": None, "wait": 0, "art_for": None, "art": None, "heard": 0}
_sp_lock = threading.RLock()
_sp_relogin = "Spotify login expired. On your computer run: python kindle.py login"


class SpotifyError(Exception):
    """The message is safe to show on screen."""


def _sp_token():
    auth = load_json(SP_AUTH, {})
    if not auth.get("refresh_token"):
        raise SpotifyError(_sp_relogin if auth.get("client_id") else "Not logged in. On your computer run: python kindle.py login")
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
            _sp["msg"] = "Can't reach Spotify. Check the Wi-Fi."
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
            _sp["msg"] = "Can't reach Spotify. Check the Wi-Fi."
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
''',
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
''',
    'screens.py': r'''"""Finds extra screens. Any file named screen_<name>.py next to this one becomes a screen.

A screen file needs draw(). Everything else is optional:
  LABEL          the word under its icon (default: the file's name)
  draw()         returns a finished picture: c = s.Canvas("<name>", "Title"), draw on c.d, return c.finish()
  icon(d, cx, cy, col)   draws its sidebar icon, about 24 pixels wide (default: its first letter)
  refresh()      fetches data. Runs in the background when the dashboard opens, then every 30 minutes
  action(q)      handles taps on zones made with a="<name>". q holds the zone's other values
  live()         lets one part change by itself: {"box": (x, y), "im": its new picture, "next": seconds to the next change}.
                 screen_focus.py uses it"""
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

    -- a part of the picture that changes by itself: ask the server for it when it is due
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
MAIN = 'if __name__ == "__main__":'


def say(q):
    """Ask a yes/no question. --yes answers it."""
    return "--yes" in sys.argv or input(q + " Type yes to go on: ").strip().lower() == "yes"


def option(name):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else ""


def args(ip, *more):
    return ["ssh", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=" + os.devnull, "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=8", *more, "root@" + ip]


def ssh(ip, cmd, data=None, timeout=900):
    r = subprocess.run([*args(ip, "-o", "BatchMode=yes"), cmd], input=data if data is not None else b"", capture_output=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr.decode(errors="replace").strip()


def must(ip, what, cmd, data=None):
    code, out, err = ssh(ip, cmd, data)
    if code:
        sys.exit(f"{what} failed. {err[:300]}")
    return out


def port_open(ip, timeout=.8):
    try:
        with socket.create_connection((ip, 2222), timeout=timeout):
            return ip
    except OSError:
        return None


def find():
    """The address given with --ip, else the last one that worked, else whatever answers on this Wi-Fi."""
    if option("--ip"):
        return option("--ip")
    try:
        last = json.load(open(REMEMBER))["ip"]
        if port_open(last, 2):
            return last
    except (OSError, ValueError, KeyError):
        pass
    print("Looking for the Kindle...")
    c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        c.connect(("8.8.8.8", 80))
        base = c.getsockname()[0].rsplit(".", 1)[0]
    except OSError:
        sys.exit("This computer isn't on Wi-Fi.")
    finally:
        c.close()
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        hits = [x for x in ex.map(port_open, [f"{base}.{i}" for i in range(1, 255)]) if x]
    if len(hits) != 1:
        sys.exit(("Found several: " + ", ".join(hits) + ". Add --ip and the right one.") if hits else
                 "Can't find the Kindle. Put both on the same Wi-Fi, start the SSH server in KOReader, then try again.\n"
                 "If it still fails, add the address KOReader shows: --ip 192.168.1.50")
    return hits[0]


def connect(need_server=True):
    ip = find()
    code, _, err = ssh(ip, "echo ok")
    if code:
        sys.exit("The Kindle doesn't accept this computer yet. Run: python kindle.py install" if "denied" in err.lower() else
                 "Can't log in to " + ip + ". Is the SSH server on in KOReader?\n" + err[:200])
    with open(REMEMBER, "w") as f:
        json.dump({"ip": ip}, f)
    if need_server and ssh(ip, f"[ -f {K}/server/server.py ]")[0]:
        sys.exit("The dashboard isn't on the Kindle yet. Run: python kindle.py install")
    return ip


STEPS = """
The Kindle has to let this computer in once. In KOReader > Network > SSH server:
  1. Stop the server.
  2. Untick 'Login with key only' and tick 'Login without password'.
  3. Start it again.
(If that's already done and it still fails: an SSH key with a passphrase needs ssh-add first.)
"""


def first_login(ip, cmd):
    """Log in with the empty password that 'Login without password' accepts."""
    if os.name == "nt":  # Windows' ssh can't be given the empty password by a script
        if not sys.stdin.isatty():
            sys.exit("This step needs a person at the keyboard. In a normal terminal window, run: python kindle.py install")
        print("If it asks for a password, just press Enter.")
        return subprocess.run([*args(ip), cmd]).returncode == 0
    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write("#!/bin/sh\necho\n")
    os.chmod(f.name, stat.S_IRWXU)
    try:
        env = {**os.environ, "SSH_ASKPASS": f.name, "SSH_ASKPASS_REQUIRE": "force", "DISPLAY": ":0"}
        return subprocess.run([*args(ip, "-o", "NumberOfPasswordPrompts=1"), cmd], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode == 0
    finally:
        os.remove(f.name)


def pair():
    """Put this computer's key on the Kindle, so later commands log in by themselves. True if it was needed."""
    home = os.path.join(os.path.expanduser("~"), ".ssh")
    key = next((os.path.join(home, n) for n in ("id_ed25519", "id_rsa") if os.path.exists(os.path.join(home, n + ".pub"))), None)
    if not key:
        os.makedirs(home, exist_ok=True)
        key = os.path.join(home, "id_ed25519")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
    ip = find()
    if ssh(ip, "echo ok")[0] == 0:
        return False
    with open(key + ".pub") as f:
        line = f.read().strip().replace("'", "")
    add = f"mkdir -p {KO}/settings/SSH && echo '{line}' >> {KEYS}"
    show = os.name == "nt"  # there, a first try without these steps would only ask for a password nobody has
    while show or not first_login(ip, add) or ssh(ip, "echo ok")[0]:
        show = False
        print(STEPS)
        if not sys.stdin.isatty():
            sys.exit("Do those steps on the Kindle, then run the same command again.")
        input("Press Enter here when that's done (Ctrl+C to stop)...")
    return True


def download(url, sha, what):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kindle.py"}), timeout=60) as r:
            data = r.read()
    except OSError as e:
        sys.exit(f"Couldn't download {what}: {e}\nNothing was changed on the Kindle.")
    if hashlib.sha256(data).hexdigest() != sha:
        sys.exit(f"{what} isn't the file this was made for, so it wasn't used. Nothing was changed on the Kindle.")
    return data


def python_files():
    """The Kindle's Python, without the parts we don't need."""
    z = zipfile.ZipFile(io.BytesIO(download(PYTHON_ZIP, PYTHON_SHA, "Python for the Kindle")))
    top, items = "kindle.koplugin/dist/", {}
    for n in z.namelist():
        if n.endswith("/") or not n.startswith(tuple(top + x for x in ("bin/", "lib/runtime/", "lib/external/", "lib/python3.11/"))):
            continue
        if re.search(r"/site-packages/(lxml|Crypto|pycryptodome|bs4|beautifulsoup4)", n):
            continue
        items["py/" + n[len(top):]] = z.read(n)
    items["py/.done"] = b""
    return items


def timezone():
    return time.strftime("%z").encode()


def ours():
    """Our files, by their place on the Kindle."""
    items = {n if n in ("dash.sh", "2-kindle-dash.lua") else "server/" + n: t.encode() for n, t in FILES.items() if n != "music.py"}
    return {**items, "tz": timezone()}


def install_all():
    paired = pair()
    ip = connect(False)
    if ssh(ip, f"[ -d {KO}/plugins ]")[0]:
        sys.exit("Can't find KOReader on the Kindle. Install it first: type ;kpm install koreader in the Kindle's search bar.")
    if ssh(ip, f"[ -f {PATCH} ] && [ -f {K}/server/server.py ]")[0] == 0:
        print("It's already on this Kindle, so this updates it. Your settings stay.")
        return update()
    free = must(ip, "Checking space", "df -Pk /mnt/us | tail -n 1").decode().split()
    if len(free) > 3 and free[3].isdigit() and int(free[3]) < 100 * 1024:
        sys.exit("The Kindle needs 100 MB of free space. Delete something, then try again.")
    old = ssh(ip, f"[ -d {PLUGIN} ]")[0] == 0
    if old and not say("This Kindle already shows a dashboard from another device. This replaces it. Its tasks and settings stay on that device."):
        sys.exit("Nothing was changed.")

    print("Downloading (about 25 MB)...")
    base = {n: download(BASE + n, sha, n) for n, sha in BASE_FILES.items()}
    server = base.pop("server/server.py").decode()
    if server.count(MAIN) != 1:
        sys.exit("The dashboard's code looks different than expected. Nothing was changed.")
    plugin = {n.rsplit("/", 1)[1]: base.pop(n) for n in list(base) if n.startswith("kindle/")}
    _, out, _ = ssh(ip, f"cat {K}/server/config.json")
    try:
        cfg = json.loads(out)  # left by an attempt that didn't finish
    except ValueError:
        cfg = {}
    cfg = {"port": 8787, "device_key": secrets.token_urlsafe(16), "studio_token": secrets.token_urlsafe(9),
           "screens": ["today", "calendar", "habits", "days", "weather", "music", "focus"], **cfg}
    items = {**base, "server/server.py": server.replace(MAIN, FILES["music.py"] + "\n\n" + MAIN).encode(),
             "server/config.json": json.dumps(cfg, indent=2).encode(), **ours()}
    if ssh(ip, f"[ -f {K}/py/.done ]")[0]:
        items.update(python_files())
    print("Copying to the Kindle (a few minutes, keep its screen on)...")
    must(ip, "Copying", f"mkdir -p {K} && cd {K} && tar -xf -", tar(items))
    if not passes(ip):
        sys.exit("\nThe test failed, so nothing was switched on. Your Kindle works as before.")

    plugin["main.lua"] = plugin["main.lua"].replace(b"http://SERVER_URL_HERE", b"http://127.0.0.1:8787").replace(b"show_notifications = true,", b"show_notifications = false,")
    plugin["apikey.txt"] = cfg["device_key"].encode() + b"\n"
    plugin["server.txt"] = b"http://127.0.0.1:8787\n"
    keep = f"[ -d {K}/old_plugin ] || cp -r {PLUGIN} {K}/old_plugin && " if old else ""
    must(ip, "Switching it on", keep + f"cd {KO}/plugins && tar -xf - && mkdir -p {KO}/patches && cp {K}/2-kindle-dash.lua {PATCH}",
         tar({"trmnl.koplugin/" + n: d for n, d in plugin.items()}))
    print("\nInstalled.")
    if option("--client-id") or sys.stdin.isatty():
        print("\nNow Spotify. You need Premium and a free app of your own:\n"
              "  1. Open https://developer.spotify.com/dashboard and choose Create app.\n"
              f"  2. Redirect URI: {REDIRECT}   Tick Web API, then save.\n"
              "  3. Copy the Client ID from the app's settings. You don't need the secret.")
        try:
            login(optional=True)
        except SystemExit as e:  # the dashboard is in place, so still show the last steps
            print(f"{e}\nEverything else is installed. Try again later with: python kindle.py login")
    else:
        print("Spotify is not connected yet. Run: python kindle.py login --client-id <id>")
    print("\nOn the Kindle:\n  - KOReader > Exit > Restart KOReader. The dashboard opens by itself.\n  - Then run this to set your city, calendar and habits: python kindle.py studio")
    if paired:
        print("  - Network > SSH server: switch back to 'Login with key only'. Don't skip this.")


def uninstall():
    ip = connect()
    if not say("This deletes the dashboard from the Kindle, with its tasks, settings and Spotify login. Your books aren't touched."):
        sys.exit("Nothing was changed.")
    must(ip, "Stopping", f"sh {K}/dash.sh stop; true")
    must(ip, "Removing", f"if [ ! -f {PATCH} ]; then true; elif [ -d {K}/old_plugin ]; then rm -rf {PLUGIN} && cp -r {K}/old_plugin {PLUGIN}; "
                         f"elif [ -f {K}/old_server.txt ]; then cp {K}/old_server.txt {PLUGIN}/server.txt; else rm -rf {PLUGIN}; fi; rm -rf {PATCH} {K}")
    print("Removed. On the Kindle: KOReader > Exit > Restart KOReader.")


def tar(items):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, data in items.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), int(time.time()), 0o755 if name.startswith("py/") else 0o644
            t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def passes(ip, strict=False):
    print("Testing on the Kindle...")
    _, out, err = ssh(ip, f"sh {K}/dash.sh test 2>&1")
    text = out.decode(errors="replace")
    m = re.search(r"^RESULT (.*)$", text, re.M)
    if not m:
        print("\n" + (text + err)[-1500:])
        return False
    r = json.loads(m[1])
    print(f"  Slowest screen {max(r['draw_s'].values(), default=0)} s, memory left {r['free_mb']} MB, internet {r['internet']}, Spotify {r['spotify']}")
    for name, why in r.get("bad", {}).items():
        print(f"\nscreen_{name}.py has a problem:\n{why}")
    if r.get("no_room"):
        print("  The sidebar is full (7 screens). In the studio, untick one, then tick " + " and ".join(r["no_room"]) + ".")
    return r["local"] == "ok" and not (strict and r.get("bad"))


def install(ip, items, strict=False):
    """Swap files in, test, and put the old ones back if the test fails. Settings and logins are never touched."""
    must(ip, "Stopping", f"sh {K}/dash.sh stop; true")
    names = " ".join(items)
    must(ip, "Backing up", f"cd {K} && rm -rf undo && mkdir -p undo/server && for f in {names}; do [ ! -f $f ] || cp $f undo/$f; done")
    must(ip, "Copying", f"cd {K} && tar -xf -", tar(items))
    if not passes(ip, strict):
        must(ip, "Restoring", f"cd {K} && for f in {names}; do if [ -f undo/$f ]; then cp undo/$f $f; else rm -f $f; fi; done")
        sys.exit("\nNot installed. The Kindle is back on the version it had.")


def update():
    ip = connect()
    install(ip, ours())
    must(ip, "Updating KOReader's part", f"mkdir -p {KO}/patches && cp {K}/2-kindle-dash.lua {PATCH}")
    print("\nUpdated. On the Kindle: Exit > Restart KOReader.")


def plain(data):
    return data.replace(b"\r\n", b"\n")


def digest(data):
    return hashlib.sha256(plain(data)).hexdigest()


def mine(n):
    with open(os.path.join(CODE, n), "rb") as f:
        return plain(f.read())


def remember(hashes):
    with open(os.path.join(CODE, ".pulled.json"), "w") as f:
        json.dump(hashes, f)


def pull():
    ip = connect()
    names = must(ip, "Listing", f"cd {K}/server && ls *.py studio.html").decode().split()
    os.makedirs(os.path.join(CODE, "fonts"), exist_ok=True)
    new = {n: must(ip, "Copying " + n, f"cat {K}/server/{n}") for n in names}
    changed = [n for n in names if os.path.exists(os.path.join(CODE, n)) and mine(n) != plain(new[n])]
    if changed and input(f"This replaces your copy of {', '.join(changed)}. Type yes to go on: ").strip().lower() != "yes":
        sys.exit("Nothing was changed.")
    for n in must(ip, "Listing fonts", f"cd {K}/server/fonts && ls").decode().split():
        if not os.path.exists(os.path.join(CODE, "fonts", n)):
            new["fonts/" + n] = must(ip, "Copying " + n, f"cat {K}/server/fonts/{n}")
    for n, data in new.items():
        with open(os.path.join(CODE, n), "wb") as f:
            f.write(data)
    remember({n: digest(new[n]) for n in names})
    print(f"Copied to {CODE}. Your logins stay on the Kindle.")


def preview():
    name = sys.argv[2] if len(sys.argv) > 2 else ""
    if not re.fullmatch(r"\w+", name):
        sys.exit("Say which screen, for example: python kindle.py preview music")
    if not os.path.exists(os.path.join(CODE, "screens.py")):
        sys.exit("Run this first: python kindle.py pull")
    if subprocess.run([sys.executable, "-c", "import PIL"], capture_output=True).returncode:
        sys.exit("Drawing needs Pillow. Run: python -m pip install pillow")
    out = os.path.join(CODE, "preview.png")
    if os.path.exists(out):
        os.remove(out)
    subprocess.run([sys.executable, "screens.py", name, out], cwd=CODE, env={**os.environ, "PYTHONUTF8": "1"})
    if os.path.exists(out):
        print("Picture: " + out)
        webbrowser.open("file:///" + out.replace(os.sep, "/").lstrip("/"))


def push():
    try:
        with open(os.path.join(CODE, ".pulled.json")) as f:
            known = json.load(f)
    except (OSError, ValueError):
        sys.exit("Run this first: python kindle.py pull\n(If you already edited files in kindle-code, rename that folder first to keep them.)")
    items, hashes = {}, {}
    for n in sorted(os.listdir(CODE)):
        if not (n.endswith(".py") or n == "studio.html") or digest(mine(n)) == known.get(n):
            continue
        if not re.fullmatch(r"[\w.-]+", n):
            sys.exit(f"Rename {n}: use only letters, numbers, dots, _ and -.")
        if n.endswith(".py"):
            try:
                compile(mine(n), n, "exec")
            except SyntaxError as e:
                sys.exit(f"{n}, line {e.lineno}: {e.msg}. Nothing was sent.")
        items["server/" + n], hashes[n] = mine(n), digest(mine(n))
    if not items:
        sys.exit("You haven't changed anything since the last pull or push.")
    ip = connect()
    for n in hashes:  # don't undo something that changed on the Kindle in the meantime, such as after an update
        code, out, _ = ssh(ip, f"cat {K}/server/{n}")
        if code == 0 and digest(out) not in (known.get(n), hashes[n]):
            sys.exit(f"{n} on the Kindle is newer than the one you started from. Copy your version somewhere, pull, then redo your change.")
    print("Sending " + ", ".join(hashes))
    install(ip, items, strict=True)
    remember({**known, **hashes})
    print("\nInstalled. Close and reopen the dashboard to see it.")


def studio():
    ip = connect()
    cfg = json.loads(must(ip, "Reading settings", f"cat {K}/server/config.json"))
    print("Connecting...")
    tunnel = subprocess.Popen([*args(ip, "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes", "-N", "-L", "127.0.0.1:18787:127.0.0.1:8787")],
                              stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(12):
            time.sleep(1)
            try:
                with urllib.request.urlopen("http://127.0.0.1:18787/health", timeout=5) as r:
                    if json.loads(r.read()).get("ok"):
                        break
            except (OSError, ValueError):
                pass
            if tunnel.poll() is not None:
                break
        else:
            sys.exit("Connected, but the server isn't running. Open the dashboard on the Kindle, then try again.")
        if tunnel.poll() is not None:
            sys.exit("Couldn't open the connection. On the Kindle, use Controls > Open studio on phone instead.")
        webbrowser.open("http://127.0.0.1:18787/studio?k=" + cfg["studio_token"])
        input("The studio is open in your browser. Keep this window open while you use it.\nPress Enter to close it...")
    finally:
        tunnel.terminate()


def login(optional=False):
    ip = connect()
    _, out, _ = ssh(ip, f"cat {K}/server/spotify.json")
    try:
        cid = json.loads(out).get("client_id", "")
    except ValueError:
        cid = ""
    cid = option("--client-id") or cid or input("Spotify Client ID" + (" (or Enter to skip for now)" if optional else "") + ": ").strip()
    if optional and not cid:
        return print("Skipped. Later, run: python kindle.py login")
    if not re.fullmatch(r"[0-9a-fA-F]{32}", cid):
        sys.exit("That isn't a Client ID. It's the 32 letters and numbers on your app's page.")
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
            self.wfile.write(b"<h2>Done. You can close this tab.</h2>" if ok else b"Not found")

        def log_message(self, *a):
            pass

    print("\nYour browser should open. If not, open this link and click Agree:\n\n" + url + "\n")
    webbrowser.open(url)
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
    data = json.dumps({"client_id": cid, "refresh_token": tok["refresh_token"], "login_at": int(time.time())}).encode()
    must(ip, "Saving the login", f"cat > {K}/server/spotify.json.new && mv {K}/server/spotify.json.new {K}/server/spotify.json", data)
    print("Logged in. The login is saved only on the Kindle.")


def log():
    print(must(connect(), "Reading the log", "tail -n 40 /tmp/kindle-dash/log 2>/dev/null; true").decode(errors="replace") or "Nothing logged.")


if __name__ == "__main__":
    jobs = {"install": install_all, "setup": install_all, "uninstall": uninstall, "studio": studio, "update": update, "pull": pull, "preview": preview, "push": push, "login": login, "log": log}
    job = jobs.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not job:
        sys.exit(__doc__)
    if not shutil.which("ssh"):
        sys.exit("ssh is missing. On Windows, add 'OpenSSH Client' under Settings > System > Optional features.")
    try:
        job()
    except KeyboardInterrupt:
        print("\nStopped.")
    except EOFError:
        sys.exit("\nThis step needs a person at the keyboard. Run it in a normal terminal window.")
    except subprocess.TimeoutExpired:
        sys.exit("The Kindle stopped answering. Keep its screen awake and try again.")
