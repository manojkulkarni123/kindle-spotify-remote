"""Finds extra screens. Any file named screen_<name>.py next to this one becomes a screen.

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
