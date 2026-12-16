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
FILES = {}  # build.py puts the files from src/ in here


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
