"""Run your Kindle dashboard from a laptop. Needs only Python, and the Kindle on the same Wi-Fi with KOReader's SSH server on.

  python kindle.py setup     let this laptop log in to the Kindle (once)
  python kindle.py studio    open the studio in this laptop's browser
  python kindle.py update    install this script's version of the server on the Kindle
  python kindle.py pull      copy the dashboard's code to the folder kindle-code, to edit it here
  python kindle.py preview focus    draw one screen on this laptop and open the picture (needs: pip install pillow)
  python kindle.py push      test the files you changed on the Kindle, and keep them only if they work
  python kindle.py login     log in to Spotify again (every 6 months)
  python kindle.py log       show the server's messages

The Kindle is found by itself. If that fails, add its address: python kindle.py studio --ip 192.168.1.50"""
import base64, concurrent.futures, hashlib, io, json, os, re, secrets, socket, subprocess, sys, tarfile, time
import urllib.error, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

K, KO = "/mnt/us/kindle-dash", "/mnt/us/koreader"
PATCH, KEYS = KO + "/patches/2-kindle-dash.lua", KO + "/settings/SSH/authorized_keys"
REMEMBER = os.path.join(os.path.expanduser("~"), ".kindle-dash.json")
CODE = os.path.join(os.getcwd(), "kindle-code")
REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "user-read-playback-state user-modify-playback-state user-read-currently-playing"

FILES = {}  # build.py puts the files from src/ in here


def args(ip, *more):
    return ["ssh", "-p", "2222", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=" + os.devnull, "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=8", *more, "root@" + ip]


def ssh(ip, cmd, data=None, timeout=300):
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
    if "--ip" in sys.argv[:-1]:
        return sys.argv[sys.argv.index("--ip") + 1]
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
        sys.exit("This laptop isn't on Wi-Fi.")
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
        sys.exit("The Kindle doesn't accept this laptop yet. Run: python kindle.py setup" if "denied" in err.lower() else
                 "Can't log in to " + ip + ". Is the SSH server on in KOReader?\n" + err[:200])
    with open(REMEMBER, "w") as f:
        json.dump({"ip": ip}, f)
    if need_server and ssh(ip, f"[ -f {K}/server/server.py ]")[0]:
        sys.exit("The server isn't on the Kindle yet. Install it once with kindle_server.py.")
    return ip


def setup():
    home = os.path.join(os.path.expanduser("~"), ".ssh")
    key = next((os.path.join(home, n) for n in ("id_ed25519", "id_rsa") if os.path.exists(os.path.join(home, n + ".pub"))), None)
    if not key:
        os.makedirs(home, exist_ok=True)
        key = os.path.join(home, "id_ed25519")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key], check=True)
    ip = find()
    if ssh(ip, "echo ok")[0] == 0:
        print("This laptop can already log in. Nothing to do.")
        return connect(False)
    pub = open(key + ".pub").read().strip()
    print("\nOn the Kindle, in KOReader > Network > SSH server:\n  1. stop the server\n  2. untick 'Login with key only', tick 'Login without password'\n"
          "  3. start it again\n")
    input("Press Enter here when that's done...")
    print("If it asks for a password, just press Enter.")
    line = pub.replace("'", "")
    subprocess.run([*args(ip), f"mkdir -p {KO}/settings/SSH && echo '{line}' >> {KEYS}"])
    if ssh(ip, "echo ok")[0]:
        sys.exit("That didn't work. If your key has a passphrase, run ssh-add first. Otherwise check the three steps and try again.")
    connect(False)
    print("\nDone. Now switch the Kindle back to 'Login with key only'. Don't skip this.")


def tar(items):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for name, data in items.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), int(time.time())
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
    install(ip, {n if n in ("dash.sh", "2-kindle-dash.lua") else "server/" + n: t.encode() for n, t in FILES.items()})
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
        sys.exit("Say which screen, for example: python kindle.py preview focus")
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


def login():
    ip = connect()
    _, out, _ = ssh(ip, f"cat {K}/server/spotify.json")
    try:
        cid = json.loads(out).get("client_id", "")
    except ValueError:
        cid = ""
    cid = cid or input("Spotify Client ID: ").strip()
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
    jobs = {"setup": setup, "studio": studio, "update": update, "pull": pull, "preview": preview, "push": push, "login": login, "log": log}
    job = jobs.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not job:
        sys.exit(__doc__)
    try:
        job()
    except KeyboardInterrupt:
        print("\nStopped.")
    except FileNotFoundError as e:
        if e.filename and "ssh" not in str(e.filename):
            raise
        sys.exit("Windows' SSH is missing. Add 'OpenSSH Client' under Settings > System > Optional features.")
    except subprocess.TimeoutExpired:
        sys.exit("The Kindle stopped answering. Keep its screen awake and try again.")
