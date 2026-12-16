# Kindle Spotify Remote

A Spotify remote, focus timer and dashboard that runs entirely on a jailbroken Kindle. No phone, computer or cloud server has to stay on. The Kindle only needs Wi-Fi, and only for things that live online.

| Music | Focus timer |
| --- | --- |
| ![The Music screen with the record turning](docs/spin.gif) | ![The focus timer with 17 minutes left](docs/focus.png) |

*These pictures are drawn by this code with made-up data. They are not photos of the screen.*

- **Music:** the current song on a record, with play, skip and volume. The label can spin without the screen flashing.
- **Focus:** a ring that empties in place. When it ends, it pauses Spotify.
- **The rest** (today, calendar, habits, weather and more) comes from [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) by Divy Kairoth. This project is an add-on for it.

**Contents:** [The big picture](#the-big-picture) · [What happens when you tap](#what-happens-when-you-tap) · [Why it is built like this](#why-it-is-built-like-this) · [Moving pictures on e-ink](#moving-pictures-on-e-ink) · [When things run](#when-things-run) · [The files](#the-files) · [Install](#install) · [Make your own screen](#make-your-own-screen) · [Security](#security) · [Limits](#limits)

## The big picture

A Kindle is a small Linux computer. Two programs run on it and split the work:

```mermaid
flowchart TB
    subgraph Kindle
        Screen["E-ink screen<br/>pixels and touch"]
        KO["KOReader (Lua)<br/>shows pictures, reports taps"]
        Server["Dashboard server (Python)<br/>remembers, decides, draws"]
        Screen -- "tap at x, y" --> KO
        KO -- "picture" --> Screen
        KO -- "HTTP on 127.0.0.1" --> Server
        Server -- "PNG and tap areas" --> KO
    end
    Server <-- "Wi-Fi" --> Net["Spotify, weather, calendars"]
```

- **[KOReader](https://github.com/koreader/koreader)** owns the screen and touch. It knows nothing about songs or timers.
- **The server** knows everything else, but can't touch the screen. It draws each screen as one picture.

They talk over HTTP at `127.0.0.1`, an address that means "this same device". Nothing leaves the Kindle, so the dashboard opens even with Wi-Fi off.

**The main idea: there are no real buttons.** Each screen is a flat picture plus a list of rectangles. The server sends both. KOReader checks which rectangle your finger landed in and reports its label back.

## What happens when you tap

You tap **Start** on the focus timer:

```mermaid
sequenceDiagram
    participant You
    participant KO as KOReader (Lua)
    participant S as Server (Python)
    You->>KO: tap
    Note over KO: find the rectangle under the finger
    KO->>S: /kindle/act?a=focus&v=toggle
    Note over S: end = now + 25 min, save the state
    KO->>S: /api/display
    Note over S: draw the whole screen again
    S-->>KO: picture address, tap areas, next change
    KO->>S: get the picture
    KO->>You: show it
    loop about every 25 seconds
        KO->>S: /kindle/live
        S-->>KO: pixels of the ring, seconds until the next change
        KO->>You: update only that square
    end
```

| Step | Code |
| --- | --- |
| Draw a button and remember its rectangle | `c.chip(...)` in [`screen_focus.py`](src/screen_focus.py) |
| Pass the tap to the right screen | `do_action` in [`screens.py`](src/screens.py) |
| Change the timer | `action` in [`screen_focus.py`](src/screen_focus.py) |
| Tell KOReader which part will change | `send` in [`kindle_opts.py`](src/kindle_opts.py) |
| Update one square on a schedule | `dashLive` in [`2-kindle-dash.lua`](src/2-kindle-dash.lua) |

## Why it is built like this

| Decision | Why | What it costs |
| --- | --- | --- |
| **The server runs on the Kindle**, not on a phone, home server or cloud | It works on any Wi-Fi with nothing else switched on, and there is no hosting to pay for | A slow chip and a battery, so all work has to be kept small |
| **Two programs** instead of one Lua plugin | kindle-trmnl already worked this way. Python has Pillow for drawing, and a server crash doesn't take KOReader down | Python takes memory while the dashboard is open |
| **HTTP between them** | The plugin already spoke it, so moving the server onto the Kindle meant changing one address | A little overhead on each request |
| **Python borrowed from another plugin** | [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin) already ships a Python and Pillow that run on the Kindle. `dash.sh` starts it with its own system libraries, so it doesn't depend on Amazon's | You have to install that plugin first |
| **Patches instead of edited copies** | The original server and plugin stay untouched. Our code swaps in its own version of a function and calls the original from inside it | An update to the original can rename a function and break a patch |
| **The server sleeps when you read** | Closing the dashboard ends the process, so Linux takes all its memory back | Opening the dashboard takes a moment |
| **A touched file instead of a push message** | The server touches `/tmp/kindle-dash/nudge` and KOReader checks its time every 4 seconds. No extra port or password is needed | Up to 4 seconds of delay |
| **Asking Spotify again and again** | Spotify's Web API doesn't announce song changes. So we ask every 15 seconds while playing, 30 when paused and 120 after ten idle minutes, and only on the Music screen | A song change takes up to about 20 seconds to appear |
| **Login without a client secret (PKCE)** | A secret stored on a device can be read from it. With PKCE there is none to steal | You log in again every 6 months |

## Moving pictures on e-ink

Each e-ink dot holds black and white particles that voltage pushes around. They stay put without power, so a still picture costs almost nothing. They also move imperfectly and leave faint **ghosts**, which is why e-readers flash now and then.

The flash isn't required, though. The screen can update one rectangle in a chosen mode:

| Mode | Greys | Speed | Used for |
| --- | --- | --- | --- |
| A2 | No, pure black and white | Fastest | The spinning label |
| UI | Yes | Slower | The timer ring, and clearing ghosts |

### The record: do the slow work once

Turning a picture several times a second is too much for this chip. So the server draws the label at 24 angles **once per song** and saves them as raw pixels, about 650 KB. KOReader then only copies the next 164 x 164 square to the screen.

A2 has no greys, so the cover is **dithered**: grey becomes a pattern of black and white dots. Every 10 turns, one UI update wipes the ghosts.

### The timer: draw only when something changes

The timer doesn't count down. It stores **the moment it ends**, and works out the rest when needed:

```python
left = end - time.time()
```

A counter would drift, and would be lost when the server stops. An end time is still right after you open a book and come back. While paused there is no end time, so it stores the seconds left instead.

The server also works out when the ring or the number will next look different. KOReader waits exactly that long. A 25-minute session takes 89 small updates instead of 1,500.

## When things run

```mermaid
stateDiagram-v2
    [*] --> Off
    Off --> Running: open the dashboard
    Running --> Off: close it, or open a book
    Running --> Asleep: power button
    Asleep --> Running: wake up
    Running --> Running: crashed, so restart it
    Running --> Off: KOReader quits
```

- KOReader starts the server and waits until it answers.
- `dash.sh` checks that the saved process ID really belongs to the server. Checking only that the ID exists isn't enough, because a dead process can leave its ID behind.
- The server also watches KOReader and quits by itself if KOReader is gone.
- Finished pictures are kept in `/tmp`, which is memory, to avoid wearing out the Kindle's storage.

## The files

| File | Runs on | What it does |
| --- | --- | --- |
| [`spotify_live.py`](spotify_live.py) | Phone or computer, once | Adds the Music screen to kindle-trmnl |
| [`kindle_server.py`](kindle_server.py) | Phone or computer, once | Moves the server onto the Kindle |
| [`kindle.py`](kindle.py) | Laptop, whenever you like | Updates, studio, editing and logs |

`kindle.py` and `kindle_server.py` carry the Kindle's files inside them, so you only download one file. **To read the code, look in `src/`:**

| Source | What it does |
| --- | --- |
| [`src/kindle_opts.py`](src/kindle_opts.py) | Adapts the server to the Kindle: Spotify checks, the record, the studio, timings |
| [`src/screens.py`](src/screens.py) | Turns any `screen_<name>.py` into a screen |
| [`src/screen_focus.py`](src/screen_focus.py) | The focus timer, and a full example of a screen |
| [`src/2-kindle-dash.lua`](src/2-kindle-dash.lua) | KOReader's side: starts and stops the server, moves parts of the screen |
| [`src/dash.sh`](src/dash.sh), [`src/run.py`](src/run.py) | Start, stop and test the server |
| [`src/laptop_tool.py`](src/laptop_tool.py), [`src/installer.py`](src/installer.py) | `kindle.py` and `kindle_server.py` without the packed files |

After changing something in `src/`, run `python build.py` to rebuild the two tools.

New here? Read `screen_focus.py` first, then `screens.py`, then `dashLive` in the Lua file.

## Install

**You need**

- A jailbroken Kindle with [KOReader](https://github.com/koreader/koreader) and [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) already working
- The [Kindle Library](https://github.com/kaikozlov/kindle.koplugin) plugin in KOReader, for its Python
- Spotify Premium, and your own app from the [Spotify dashboard](https://developer.spotify.com/dashboard) with this redirect URI: `http://127.0.0.1:8888/callback`

Do steps 1 and 2 on the device that set up kindle-trmnl, such as a phone with Termux.

**1. Add the Music screen**

```bash
cd ~/kindle-trmnl
curl -fLO https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/spotify_live.py
python scripts/start_server.py --stop
python spotify_live.py
```

Paste your app's Client ID and approve the login. The client secret is not needed.

**2. Move the server onto the Kindle**

Start the SSH server in KOReader (Network > SSH server), then:

```bash
curl -fLO https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/kindle_server.py
python kindle_server.py --ip <kindle-ip>
```

It tests speed, memory and internet first, and switches nothing over if a check fails. When it says `Installed`, restart KOReader.

`--test` only runs the checks. `--undo` goes back to the phone or computer as the server.

**3. Use your laptop from now on**

Download [`kindle.py`](kindle.py). It needs Python and OpenSSH, with the laptop and Kindle on the same Wi-Fi and KOReader's SSH server on.

| Command | What it does |
| --- | --- |
| `python kindle.py setup` | Let this laptop log in to the Kindle (once) |
| `python kindle.py update` | Install this version on the Kindle |
| `python kindle.py studio` | Choose screens and settings in your browser |
| `python kindle.py login` | Log in to Spotify again (every 6 months) |
| `python kindle.py log` | Show the server's messages |
| `python kindle.py pull` | Copy the Kindle's code to `kindle-code/` |
| `python kindle.py preview focus` | Draw one screen on the laptop |
| `python kindle.py push` | Send the files you changed |

`update` and `push` test the new files on the Kindle and put the old ones back if the test fails.

**Spinning the record:** tap the top bar for Controls, then choose Slow spin or Fast spin. It uses more battery.

## Make your own screen

Run `python kindle.py pull`, then save this as `kindle-code/screen_hello.py`:

```python
import server as s

LABEL = "Hello"


def draw():
    c = s.Canvas("hello", "Hello")
    c.d.text((s.CX, s.HEAD + 40), f"Tapped {s.S.get('hello', 0)} times", font=s.F(44, "Bold"), fill=0)
    c.chip((s.CX, 300, s.CX + 240, 380), "Tap me", on=True, size=26, a="hello")
    return c.finish()


def action(q):
    s.S["hello"] = s.S.get("hello", 0) + 1
```

- `draw()` paints the whole screen from saved data. Never use the internet in it.
- `a="hello"` on the button sends its taps to this file's `action()`.
- `s.S` is the dashboard's memory. It is saved for you after each tap.

See it with `python kindle.py preview hello`, then send it with `python kindle.py push`. It joins the sidebar if one of the 7 places is free. If not, swap it in with the studio. The top of [`screens.py`](src/screens.py) lists what else a screen can do.

## Security

- The server listens only inside the Kindle. Opening the studio on a phone also opens it to your Wi-Fi, behind a secret link, until it has gone unused for 10 minutes.
- `kindle.py studio` goes through SSH, so it opens nothing on the Wi-Fi.
- `kindle.py setup` asks you to allow login without a password for a moment. **Switch back to "Login with key only" afterwards.**
- The Spotify login is stored on the Kindle in `/mnt/us/kindle-dash/server/spotify.json`. Anyone who plugs the Kindle into a computer could read it.
- Never commit `spotify.json`, `config.json` or `state.json`.

## Limits

- The dashboard keeps the Kindle awake while open, so plug it in for long sessions.
- The timer can't pause Spotify while you read, because the server is off. It still keeps the right time.
- The Kindle has no speaker, so the end of a timer is silent.
- Titles in scripts such as Devanagari or Kannada may show as boxes, because the dashboard's font doesn't include them.
- Used on one Kindle (10th generation, firmware 5.18.1.1.1). Other models are untested. The spin and the timer need a 600 x 800 screen.

### Without moving the server

`spotify_live.py` also works with the server on another device. Song changes then need **Tools > More tools > KOReader HTTP inspector** switched on. It has no password, so use it only on a network you trust. Check it with `python spotify_live.py --check`.

## Credits

Built on [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) (MIT) and [KOReader](https://github.com/koreader/koreader), using the Python bundled with [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin) (MIT). Written with Claude. Not affiliated with Spotify or Amazon.
