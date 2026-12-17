# How it works

You don't need any of this to use the dashboard. It's for people who want to change it, or are curious.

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
| Draw a button and remember its rectangle | `c.chip(...)` in [`screen_focus.py`](../src/screen_focus.py) |
| Pass the tap to the right screen | `do_action` in [`screens.py`](../src/screens.py) |
| Change the timer | `action` in [`screen_focus.py`](../src/screen_focus.py) |
| Tell KOReader which part will change | `send` in [`kindle_opts.py`](../src/kindle_opts.py) |
| Update one square on a schedule | `dashLive` in [`2-kindle-dash.lua`](../src/2-kindle-dash.lua) |

## Why it is built like this

| Decision | Why | What it costs |
| --- | --- | --- |
| **The server runs on the Kindle**, not on a phone, home server or cloud | It works on any Wi-Fi with nothing else switched on, and there is no hosting to pay for | A slow chip and a battery, so all work has to be kept small |
| **Two programs** instead of one Lua plugin | kindle-trmnl already worked this way. Python has Pillow for drawing, and a server crash doesn't take KOReader down | Python takes memory while the dashboard is open |
| **HTTP between them** | The plugin already spoke it, so moving the server onto the Kindle meant changing one address | A little overhead on each request |
| **Python borrowed from another plugin** | [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin) ships a Python and Pillow that run on the Kindle. The installer takes only those. `dash.sh` starts Python with its own system libraries, so it doesn't depend on Amazon's | About 31 MB on the Kindle |
| **Patches instead of edited copies** | The original server and plugin stay almost untouched. Our code swaps in its own version of a function and calls the original from inside it | A change in the original could break a patch, so the installer uses one fixed version of it |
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

`kindle.py` carries the files from `src/` inside it, so people only download one file. After changing something in `src/`, run `python src/build.py` to rebuild it.

| File | Runs on | What it does |
| --- | --- | --- |
| [`laptop_tool.py`](../src/laptop_tool.py) | Computer | `kindle.py` without the packed files |
| [`music.py`](../src/music.py) | Kindle | The Music screen and the Spotify calls |
| [`screen_focus.py`](../src/screen_focus.py) | Kindle | The focus timer, and a full example of a screen |
| [`screens.py`](../src/screens.py) | Kindle | Turns any `screen_<name>.py` into a screen |
| [`kindle_opts.py`](../src/kindle_opts.py) | Kindle | Adapts the server to the Kindle: timings, the spinning record, the studio |
| [`2-kindle-dash.lua`](../src/2-kindle-dash.lua) | Kindle | KOReader's side: starts and stops the server, moves parts of the screen |
| [`dash.sh`](../src/dash.sh), [`run.py`](../src/run.py) | Kindle | Start, stop and test the server |

New here? Read `screen_focus.py`, then `screens.py`, then `dashLive` in the Lua file.

## Make your own screen

Run `python kindle.py pull` to copy the code to your computer, then save this as `kindle-code/screen_hello.py`:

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

See it with `python kindle.py preview hello`, then send it with `python kindle.py push`. It joins the sidebar if one of the 7 places is free. If not, swap it in with the studio. The top of [`screens.py`](../src/screens.py) lists what else a screen can do.

`push` tests your files on the Kindle first, and puts the old ones back if the test fails.

## Security

- The server listens only inside the Kindle. **Open studio on phone** also opens it to your Wi-Fi, behind a secret link, until it has gone unused for 10 minutes.
- `kindle.py studio` goes through SSH, so it opens nothing on the Wi-Fi.
- The installer downloads from two other projects. It uses one fixed version of each and checks every file's fingerprint.
- The Spotify login is stored on the Kindle in `/mnt/us/kindle-dash/server/spotify.json`. Anyone who plugs the Kindle into a computer could read it. No client secret is used.
