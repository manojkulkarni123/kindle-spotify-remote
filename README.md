# Kindle Spotify Remote

Turn a jailbroken Kindle into a Spotify remote, focus timer and desk dashboard. It all runs on the Kindle, so nothing else has to stay on.

| Music | Focus timer |
| --- | --- |
| ![The Music screen with the record turning](docs/spin.gif) | ![The focus timer with 17 minutes left](docs/focus.png) |

*Drawn by the code with made-up data, not photos.*

You also get today's tasks, a calendar, habits and weather.

## Set it up

**You need:** a Kindle, a computer with Python 3.8 or newer on the same Wi-Fi, and Spotify Premium for the Music screen.

### 1. Jailbreak the Kindle

Follow this video by Divy Kairoth: **[Why everyone is JAILBREAKING their kindles](https://youtu.be/1kqDAyrl8jI)**

Stop once KOReader is installed. You don't need the Android phone, Termux or Tailscale parts.

Already jailbroken? Type `;kpm install koreader` in the Kindle's search bar.

### 2. Let your computer in

On the Kindle, open KOReader > Network > SSH server. Tick **Login without password**, then start it.

### 3. Install

Download [`kindle.py`](https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/kindle.py) (right-click > Save as), open a terminal in that folder and run:

```bash
python kindle.py install
```

It finds the Kindle, installs everything and walks you through connecting Spotify. Then restart KOReader, and the dashboard opens by itself.

When you're done, switch SSH back to **Login with key only**.

### Or let your AI agent do it

After step 1, tell Claude Code, Codex or any agent that runs on your computer:

> Read https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/INSTRUCTIONS.md and set up my Kindle.

## Use it

- **Spin the record:** tap the top bar, then choose Slow spin or Fast spin.
- **Read a book:** close the dashboard. It stops completely until you open it again.
- **Change screens, city, calendar or habits:** `python kindle.py studio`
- **Update:** download `kindle.py` again, then `python kindle.py update`
- **Remove everything:** `python kindle.py uninstall`

## If something goes wrong

| Problem | Fix |
| --- | --- |
| Can't find the Kindle | Same Wi-Fi? SSH server on? If so, add the address KOReader shows: `--ip 192.168.1.50` |
| Music says "Not logged in" or "expired" | `python kindle.py login` (needed every 6 months) |
| Anything else | `python kindle.py log` shows what happened |

## Good to know

- Built on one Kindle: 10th generation, firmware 5.18.1.1.1. Others may work. The spinning record and the timer's moving ring need a 600 x 800 screen.
- The one-command install is new. It tests everything before switching on, but if it fails for you, please open an issue.
- The dashboard keeps the Kindle awake, so plug it in for long sessions.
- Jailbreaking is at your own risk.

Want to change it or add a screen? See [How it works](docs/HOW_IT_WORKS.md).

## Credits

Built on [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) by Divy Kairoth and [KOReader](https://github.com/koreader/koreader), with Python from [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin). Written with Claude. Not affiliated with Spotify or Amazon.
