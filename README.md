# Kindle Spotify Remote

Turn a jailbroken Kindle into a Spotify remote. See what's playing on a spinning record, and play, pause, skip or change the volume with a tap.

![The Music screen with the record turning](docs/spin.gif)

*Drawn by the code with a made-up song, not a photo.*

It runs on the Kindle itself, so nothing else has to stay on. Change the song on your phone or laptop, and the Kindle follows.

## Set it up

**You need:** a Kindle, a computer with Python 3.8 or newer on the same Wi-Fi, and Spotify Premium.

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

It finds the Kindle, installs everything and walks you through connecting Spotify. Then restart KOReader, and the Music screen opens by itself.

When you're done, switch SSH back to **Login with key only**.

### Or let your AI agent do it

After step 1, tell Claude Code, Codex or any agent that runs on your computer:

> Read https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/INSTRUCTIONS.md and set up my Kindle.

## Use it

- **Spin the record:** tap the top bar, then choose Slow spin or Fast spin.
- **Read a book:** close the Music screen. It stops completely until you open it again.
- **Update:** download `kindle.py` again, then `python kindle.py update`
- **Remove everything:** `python kindle.py uninstall`

It's built on Divy's dashboard, so you can also switch on screens for tasks, a calendar, habits or weather: `python kindle.py studio`

## If something goes wrong

| Problem | Fix |
| --- | --- |
| Can't find the Kindle | Same Wi-Fi? SSH server on? If so, add the address KOReader shows: `--ip 192.168.1.50` |
| "Not logged in" or "expired" | `python kindle.py login` (needed every 6 months) |
| "Open Spotify on your phone or laptop first" | Spotify has to be open somewhere. The Kindle is only the remote |
| Anything else | `python kindle.py log` shows what happened |

## Good to know

- Built on one Kindle: 10th generation, firmware 5.18.1.1.1. Others may work. The spinning record needs a 600 x 800 screen.
- The one-command install is new. It tests everything before switching on, but if it fails for you, please open an issue.
- It keeps the Kindle awake while open, so plug it in for long sessions.
- Jailbreaking is at your own risk.

Want to change it or add a screen? See [How it works](docs/HOW_IT_WORKS.md).

## Credits

Built on [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) by Divy Kairoth and [KOReader](https://github.com/koreader/koreader), with Python from [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin). Written with Claude. Not affiliated with Spotify or Amazon.
