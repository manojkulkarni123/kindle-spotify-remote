"""Moves the kindle-trmnl dashboard server onto the Kindle itself, so it needs no phone or computer.

Run in Termux from the kindle-trmnl folder, with KOReader's SSH server on:
  python kindle_server.py --ip 192.168.1.50            test the Kindle, then install if it passes
  python kindle_server.py --ip 192.168.1.50 --test     only test it (the dashboard keeps using this phone)
  python kindle_server.py --ip 192.168.1.50 --login    log in to Spotify again (every 6 months)
  python kindle_server.py --ip 192.168.1.50 --undo     go back to this phone as the server

The server runs only while the dashboard is open. Closing it, opening a book or leaving KOReader stops it."""
import argparse, io, json, os, re, shutil, subprocess, sys, tarfile, time

ROOT = os.getcwd()
SRV = os.path.join(ROOT, "server")
K, KO = "/mnt/us/kindle-dash", "/mnt/us/koreader"
PLUGIN, PATCH = KO + "/plugins/trmnl.koplugin", KO + "/patches/2-kindle-dash.lua"
BUNDLE = KO + "/plugins/kindle.koplugin/dist"
PRIVATE = ("config.json", "state.json", "spotify.json")
FILES = {
    'kindle_opts.py': r'''"""Runs the dashboard server on the Kindle itself, tuned for a slow chip, little memory and a battery."""
import gc, http.client, json, os, sys, threading, time, urllib.parse

T0 = time.time()
import server as s
from PIL import Image, ImageDraw

TMP = "/tmp/kindle-dash"
NUDGE = os.path.join(TMP, "nudge")
os.makedirs(os.path.join(TMP, "img"), exist_ok=True)
s.IMG_DIR = os.path.join(TMP, "img")           # pictures live in memory, not on the Kindle's flash
s.Handler.log_message = lambda *a: None
s._sp_relogin = "Spotify login expired. In Termux run: python kindle_server.py --login"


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
    if s._sp["art"]:
        im.paste(s._sp["art"], (cx - 82, cy - 82), _label_mask)
    d = ImageDraw.Draw(im)
    d.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=255, outline=0, width=2)


s._sp_record = record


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
_studio = {"srv": None}
_get = s.Handler.do_GET


def open_studio(minutes=10):
    import socket
    if not _studio["srv"]:
        srv = _studio["srv"] = s.ThreadingHTTPServer(("0.0.0.0", 8788), s.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def close():
            _studio["srv"] = None
            srv.shutdown()
            srv.server_close()
        t = threading.Timer(minutes * 60, close)
        t.daemon = True
        t.start()
    c = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        c.connect(("8.8.8.8", 80))
        return f"http://{c.getsockname()[0]}:8788/studio?k={s.CFG['studio_token']}"
    finally:
        c.close()


def do_get(self):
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
    _get(self)
    if mine and self.path.split("?")[0] == "/api/display" and s.S.get("last_screen") == "music":
        _seen.update(shown=sig(), n=0)


s.Handler.do_GET = do_get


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
    if _first[0] and s.S.get("last_screen") in ("today", "calendar", "weather", "news", "quote"):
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
        s.http_get("https://api.open-meteo.com/v1/forecast?latitude=18.5&longitude=73.8", timeout=15)
        out["internet"] = "ok"
    except Exception as e:
        out["internet"] = type(e).__name__ + ": " + str(e)[:120]
    for name in [n for n in s.CFG["screens"] if n in s.DRAW]:
        s.render(name)
        t = time.time()
        s.render(name)
        out["draw_s"][name] = round(time.time() - t, 2)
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
    for fn, first in ((tick, 6), (data, 8), (parent_gone, 20)):
        threading.Thread(target=loop, args=(fn, first), daemon=True).start()
    gc.collect()
    gc.freeze()
    print("ready in", round(time.time() - T0, 1), "s", flush=True)
    s.ThreadingHTTPServer(("127.0.0.1", 8787), s.Handler).serve_forever()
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
alive() { [ -f $T/pid ] && kill -0 "$(cat $T/pid)" 2>/dev/null; }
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
    rm -rf $T/pid $T/img ;;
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

    function Trmnl:stopAutoRefresh()
        if self.dash_wait then
            UIManager:unschedule(self.dash_wait)
            UIManager:close(self.dash_msg)
            self.dash_wait = nil
        end
        if self.dash_poll then UIManager:unschedule(self.dash_poll); self.dash_poll = nil end
        o_stop(self)
        if active == self then
            active = nil
            server_stop()
        end
    end

    function Trmnl:onSuspend()
        o_suspend(self)
        if active == self then
            if self.dash_poll then UIManager:unschedule(self.dash_poll) end
            server_stop()
        end
    end

    function Trmnl:onResume()
        if active ~= self then return o_resume(self) end
        self:withServer(function()
            o_resume(self)
            self:dashWatch()
        end)
    end

    -- the server is on this device: no need to wait for Wi-Fi to settle, or for Wi-Fi at all
    function Trmnl:_doFetchAndDisplay() self:_performFetch() end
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
            text = "Open studio on phone (10 min)",
            callback = function()
                self:withServer(function()
                    local url = http_get("/kindle/studio", self.settings.api_key, 5)
                    if not url then
                        UIManager:show(InfoMessage:new{ text = "Turn on Wi-Fi first." })
                        return
                    end
                    active = active or self
                    local rule = " INPUT -p tcp --dport 8788 -j ACCEPT"
                    os.execute("iptables -D" .. rule .. " 2>/dev/null; iptables -A" .. rule)
                    UIManager:scheduleIn(600, function()
                        os.execute("iptables -D" .. rule .. " 2>/dev/null")
                        if active and not active.auto_refresh_enabled then active = nil; server_stop() end
                    end)
                    local Screen = require("device").screen
                    UIManager:show(require("ui/widget/qrmessage"):new{
                        text = url, width = Screen:getWidth(), height = Screen:getHeight(),
                    })
                end)
            end,
        })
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
