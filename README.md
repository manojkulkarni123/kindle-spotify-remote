# Kindle Spotify Remote

A Spotify screen for a jailbroken Kindle: the current song on a record, with play/pause, skip and volume buttons. The e-ink screen redraws when the song changes, not on a constant timer.

![The Music screen, shown with a made-up song](preview.png)

This is an add-on for [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) by Divy Kairoth, which turns a Kindle into a dashboard. Set that up first.

## How it works

```
Spotify  <--->  server (phone, laptop or homelab)  <--->  Kindle (KOReader)
```

1. The server checks Spotify every 8 to 10 seconds while the Music screen is open.
2. When the song changes, pauses or resumes, it sends the Kindle one nudge through KOReader's built-in HTTP inspector.
3. The Kindle fetches the new picture and redraws once.

Taps on the Kindle go to the server, which passes them to Spotify. Nothing is nudged while the dashboard is closed, so it won't appear over a book.

## You need

- A Kindle running [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) in KOReader
- Spotify Premium
- Your own app from the [Spotify dashboard](https://developer.spotify.com/dashboard), with this redirect URI: `http://127.0.0.1:8888/callback`

## Install

Copy `spotify_live.py` into your `kindle-trmnl` folder on the server, then run:

```bash
cd ~/kindle-trmnl
python scripts/start_server.py --stop
python spotify_live.py
python scripts/start_server.py
```

Paste your app's Client ID when asked and approve the login in a browser on the same device. The client secret is not needed.

On the Kindle, start the nudge listener: **Tools > More tools > KOReader HTTP inspector > Start HTTP server**. Then open **Music** on the dashboard and test it:

```bash
python spotify_live.py --check
```

| Command | What it does |
| --- | --- |
| `python spotify_live.py` | Install or update the Music screen |
| `python spotify_live.py --login` | Log in again (Spotify logins last 6 months) |
| `python spotify_live.py --check` | Test the connection to the Kindle |
| `python spotify_live.py --undo` | Remove the screen and the saved login |

Stop the server before installing or undoing, and start it again afterwards.

## Security

- **The HTTP inspector has no password.** Anyone on the same network can control KOReader while it is on. Use it only on a network you trust, and stop it on shared Wi-Fi.
- Your Spotify login is stored only on the server, in `server/spotify.json`. Never commit that file.

## Limits

- Song changes made on another device take roughly 10 to 15 seconds to show.
- Titles in scripts such as Devanagari or Kannada may show as boxes, because the dashboard's font doesn't include them.
- Used on a Kindle (10th generation) with an Android phone running Termux as the server. Other setups are untested.

## Credits

Built on [kindle-trmnl](https://github.com/kairothq/kindle-trmnl) (MIT) and [KOReader](https://github.com/koreader/koreader). Written with Claude. Not affiliated with Spotify or Amazon.
