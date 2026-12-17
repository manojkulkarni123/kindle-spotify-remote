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

FILES = {}  # build.py puts the files from src/ in here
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
