# Kindle Spotify Remote

A Spotify remote and dashboard that runs entirely on a jailbroken Kindle. No phone, computer or cloud server: the Kindle only needs Wi-Fi.

![The Music screen, shown with a made-up song](preview.png)

It shows the current song on a record, with play/pause, skip and volume buttons. The e-ink screen redraws when the song changes, not on a constant timer.

This is an add-on for [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) by Divy Kairoth, which provides the dashboard. Set that up first.

| File | What it does |
| --- | --- |
| `spotify_live.py` | Adds the Music screen to the dashboard server |
| `kindle_server.py` | Moves that server from your phone or computer onto the Kindle |

## How it works

```
Spotify  <-- Wi-Fi -->  [ dashboard server  <-->  KOReader ]
                                  on the Kindle
```

- **The server** (Python) fetches the song, draws each screen as a PNG and handles taps.
- **KOReader** (Lua) shows that picture and reports where you tapped. A small patch starts the server when the dashboard opens and stops it when you close it, open a book, put the Kindle to sleep or quit.
- **When the song changes,** the server touches a file that the patch watches, and the Kindle redraws once. No port has to be open.

### Keeping it light

- Nothing runs while you read.
- One Spotify connection is kept open instead of a new secure handshake for every check.
- Checks run every 15 seconds while playing, 30 when just paused, and 120 after ten idle minutes.
- The record is drawn once and cached. Finished pictures are kept in memory, not written to flash.

## You need

- A jailbroken Kindle running [KOReader](https://github.com/koreader/koreader) and [kindle-trmnl](https://github.com/kairothq/kindle-trmnl)
- The [Kindle Library](https://github.com/kaikozlov/kindle.koplugin) plugin in KOReader. The server's Python and Pillow are copied from it
- Spotify Premium, and your own app from the [Spotify dashboard](https://developer.spotify.com/dashboard) with this redirect URI: `http://127.0.0.1:8888/callback`

## Install

Run these on the device that set up kindle-trmnl, such as a phone with Termux.

**1. Add the Music screen**

```bash
cd ~/kindle-trmnl
curl -fLO https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/spotify_live.py
python scripts/start_server.py --stop
python spotify_live.py
```

Paste your app's Client ID and approve the login. The client secret is not needed.

**2. Move the server onto the Kindle**

Start the SSH server in KOReader, then:

```bash
curl -fLO https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/kindle_server.py
python kindle_server.py --ip <kindle-ip>
```

It tests speed, memory and internet on your Kindle first, and changes nothing if a check fails. When it says `Installed`, restart KOReader.

| Command | What it does |
| --- | --- |
| `python kindle_server.py --ip <kindle-ip>` | Test, then install or update |
| `python kindle_server.py --ip <kindle-ip> --test` | Only test |
| `python kindle_server.py --ip <kindle-ip> --login` | Log in to Spotify again (logins last 6 months) |
| `python kindle_server.py --ip <kindle-ip> --undo` | Go back to the phone or computer as the server |

To change screens and settings, use **TRMNL Display > Open studio on phone** in KOReader. It shows a QR code that works for 10 minutes on the same Wi-Fi.

### Without moving the server

`spotify_live.py` also works with the server on another device. Song changes then need **Tools > More tools > KOReader HTTP inspector** switched on. It has no password, so use it only on a network you trust. Check it with `python spotify_live.py --check`.

## Security

- The server listens only inside the Kindle, except during the 10 minutes when you open the studio.
- The Spotify login is stored on the Kindle in `/mnt/us/kindle-dash/server/spotify.json`, so anyone who plugs the Kindle into a computer could read it.
- Never commit `spotify.json` or `config.json`.

## Limits

- The dashboard keeps the Kindle awake while it is open, so plug it in for long sessions.
- Song changes made on another device take roughly 20 seconds to show.
- Titles in scripts such as Devanagari or Kannada may show as boxes, because the dashboard's font doesn't include them.
- Used on a Kindle (10th generation), firmware 5.18.1.1.1. Other models are untested.

## Credits

Built on [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) (MIT) and [KOReader](https://github.com/koreader/koreader), using the Python bundled with [kindle.koplugin](https://github.com/kaikozlov/kindle.koplugin) (MIT). Written with Claude. Not affiliated with Spotify or Amazon.
