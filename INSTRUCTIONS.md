# Instructions for AI agents

Your job: install this dashboard on the user's Kindle. `kindle.py` does the work. You run it, and guide the user through the steps only they can do.

## Rules

- Run on the user's own computer, on the same Wi-Fi as the Kindle. A cloud sandbox can't reach it. If that's where you are, say so and give the user the README steps.
- Don't run your own commands on the Kindle. Use `kindle.py`.
- Never ask for the Spotify password or client secret. Only the Client ID is needed.
- Give the user one step at a time and wait for them.
- Jailbreaking carries some risk. Make sure the user knows before they start.

## 1. Check the starting point

Ask: **"Is your Kindle jailbroken, with KOReader installed?"**

- **Yes:** go to step 2.
- **Jailbroken, no KOReader:** have them type `;kpm update`, then `;kpm install koreader` in the Kindle's search bar.
- **No:** have them keep the Kindle in Airplane Mode so it can't update itself. Send them this video: https://youtu.be/1kqDAyrl8jI. The right jailbreak depends on the model and firmware (Settings > Device options > Device info), so use https://kindlemodding.org/jailbreak-wizard.html and don't guess. They can stop once KOReader is installed. The phone, Termux and Tailscale parts of the video aren't needed.

## 2. Get the Kindle ready

Ask the user to do this in KOReader:

1. Turn Wi-Fi on, with the same network as the computer.
2. Open Network > SSH server.
3. Tick **Login without password**, then start the server.
4. Tell you the IP address it shows.

## 3. Install

Check that `python --version` is 3.8 or newer (it may be `python3`) and that `ssh -V` works. Then:

```bash
curl -fLO https://raw.githubusercontent.com/manojkulkarni123/kindle-spotify-remote/main/kindle.py
python kindle.py install --ip <kindle-ip>
```

Allow 10 minutes. It downloads about 25 MB, copies it, tests it on the Kindle and only then switches it on.

| Output | What to do |
| --- | --- |
| `Installed.` | Go to step 4 |
| `The Kindle has to let this computer in once` | The user does the listed steps. Run it again |
| `This step needs a person at the keyboard` | Normal on Windows. The user runs the same command in their own terminal window and presses Enter if asked for a password |
| `This Kindle already shows a dashboard from another device` | Ask the user if it may be replaced. Only if they agree, add `--yes` |
| `The test failed` | Nothing was switched on. Show the user the error. Don't work around it |
| `Can't log in` or `Can't find the Kindle` | Check the Wi-Fi, the IP address and that the SSH server is on |

## 4. Connect Spotify

This needs Spotify Premium. The user can skip it, and everything except Music and the timer's "Pause Spotify" still works.

1. The user opens https://developer.spotify.com/dashboard and chooses **Create app**. Any name works.
2. Redirect URI, exactly: `http://127.0.0.1:8888/callback`
3. They tick **Web API**, save, and send you the **Client ID**.
4. Run this. It opens a browser on the same computer and waits 3 minutes for the user to click Agree:

```bash
python kindle.py login --ip <kindle-ip> --client-id <client-id>
```

It worked if it prints `Logged in.`

## 5. Finish

Ask the user to:

1. Go to Network > SSH server and switch back to **Login with key only**. Don't let them skip this: until then, anyone on the Wi-Fi can log in.
2. Choose Exit > Restart KOReader. The dashboard opens by itself.
3. Play a song in Spotify and tap **Music**.

Then run `python kindle.py studio` with them, so they can set their city, calendar, habits and a date to count down to. Until they do, those screens are mostly empty.

Also tell them: tapping the top bar gives **Slow spin** and **Fast spin** for the record.

## Later

| The user wants | Command |
| --- | --- |
| The newest version | Download `kindle.py` again, then `python kindle.py update` |
| Spotify to work again after 6 months | `python kindle.py login` |
| To know what went wrong | `python kindle.py log` |
| Everything removed | Ask first, because it deletes their tasks and settings. Then `python kindle.py uninstall --yes` |
| A new screen or a change | Read `docs/HOW_IT_WORKS.md`, then use `pull`, `preview` and `push` |
