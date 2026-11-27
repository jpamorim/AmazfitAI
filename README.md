# AmazfitAI

Turn a retired **Amazfit GTR 3** into a docked desk display for your AI subscription usage:
**Claude, ChatGPT/Codex, Gemini (Antigravity) and Grok Bot**, each with its 5-hour session and weekly
limit, reset countdowns and a pace marker. The look follows the Vorssaint macOS menu-bar app.

```
Mac collector ──HTTPS over Tailscale──▶ Zepp app on the phone ──Bluetooth──▶ watch app
 your logins stay here                   only usage percentages pass through
```

- **Mac collector** (`collector/`, Python, no dependencies) reads each service's usage with the logins
  already on your Mac and serves a small JSON snapshot, protected by a shared key.
- **Watch app** (`watch/`, Zepp OS 1.0): a home screen with all four services, one detail card per service.
  Its side service runs inside the Zepp phone app and fetches the snapshot from the Mac.

Everything specific to your setup (Tailscale URL, shared key, Grok cookie, app ID, watch MAC address)
lives in one file, `.env`. Nothing personal is in the code.

## What you need

| Where | What |
|---|---|
| Mac | macOS, Python ≥ 3.11, Node.js ≥ 18, git, [Tailscale](https://tailscale.com/download) |
| Mac logins | Any of: [Claude Code](https://claude.com/claude-code) (`claude`), Codex CLI (`codex login`), Antigravity, Grok Bot. Services you don't use just show as errors. |
| Phone | Android or iPhone with the **Zepp** app, paired with the GTR 3, and the **Tailscale** app on the same tailnet as the Mac |
| Watch | Amazfit GTR 3 (Zepp OS 1.0). Other round 454×454 Zepp OS 1.0 watches may work but are untested. |
| Account | A free Zepp developer account (sign in at the Zepp developer console with your Zepp app login) |

## Setup

### 1. Clone the repo

```sh
git clone https://github.com/jpamorim/AmazfitAI.git
cd AmazfitAI
```

### 2. Create your `.env`

```sh
cp .env.example .env
chmod 600 .env
```

Open `.env` and fill in the two required values:

| Variable | What to put |
|---|---|
| `COLLECTOR_KEY` | A random shared key. Generate one: `python3 -c "import secrets; print(secrets.token_urlsafe(18))"` |
| `COLLECTOR_URL` | `https://<your-mac>.<your-tailnet>.ts.net:8787`. Find the name with `tailscale status` or in the Tailscale menu (e.g. `my-mac.tail1234.ts.net`). Use the port from `COLLECTOR_PORT` (default 8787). |

Optional values, all explained in `.env.example`:

| Variable | Default | Purpose |
|---|---|---|
| `COLLECTOR_HOST` | `127.0.0.1` | Address the collector listens on. Keep the default; Tailscale publishes it. |
| `COLLECTOR_PORT` | `8787` | Port for the collector and for the Tailscale HTTPS route |
| `COLLECTOR_INTERVAL` | `30` | Seconds between refreshes |
| `GROK_SESSION_TOKEN` | (empty) | Grok Bot cookie for live data, see [Grok Bot](#grok-bot) |
| `ZEPP_APP_ID` | `1093847` | Your own app ID, if the Zepp developer console gave you one |
| `GTR3_MAC`, `GTR3_AUTH_KEY` | (empty) | Watch Bluetooth address and auth key. Only for connecting without the Zepp app (Gadgetbridge); the normal install doesn't need them. |

### 3. Test the collector

```sh
python3 -m collector once
```

It prints a snapshot with one entry per service. `"ok": true` means that service works. An error such as
`claude CLI not found` or `auth failed` means that login is missing on this Mac.

### 4. Run it in the background

```sh
deploy/install-launchd.sh
```

This copies the collector and your `.env` to `~/Library/Application Support/AmazfitAI/` (launchd can't run
reliably from `~/Documents`) and starts it at every login on `127.0.0.1:8787`. Check it:

```sh
curl -s localhost:8787/healthz                                 # -> ok
curl -s -H "X-Watch-Key: <your key>" localhost:8787/usage.json # -> the snapshot
```

Re-run `deploy/install-launchd.sh` whenever you change `.env` or the collector code.

### 5. Publish it to your tailnet

Make sure Tailscale is connected on the Mac, then:

```sh
tailscale serve --bg --https=8787 http://127.0.0.1:8787
```

Use your `COLLECTOR_PORT` in both places if you changed it. With the Mac App Store or standalone Tailscale
app, the CLI is `/Applications/Tailscale.app/Contents/MacOS/Tailscale`. The route is private to your
tailnet. Test it from the Mac: `curl -s -H "X-Watch-Key: <your key>" <COLLECTOR_URL>/usage.json`.

The Mac has to be awake for the numbers to update. Prevent sleep while plugged in under System Settings →
Battery (or Energy), or run `caffeinate -s` in a terminal.

### 6. Prepare the phone

1. Install **Tailscale**, sign in to the same tailnet and turn it on. Open your `COLLECTOR_URL` +
   `/healthz` in the phone browser: it should say `ok`.
2. In the **Zepp** app, make sure the GTR 3 is paired and connected.
3. Turn on Zepp **developer mode**: Profile → Settings → About, then tap the Zepp logo 7 times.
   A **Developer Mode** entry appears under Profile → Settings.

### 7. Build and install the watch app

```sh
cd watch
npm install
npx zeus login           # opens the browser: sign in with your Zepp account
npm run preview          # builds with your .env and shows a QR code
```

On the phone, open Zepp → Profile → Settings → Developer Mode → **Scan**, and scan the QR code. The Zepp
app installs **AI Usage** on the watch. Open it from the watch's app list.

`npm run preview`, `npm run build` and `npm run dev` first run `npm run configure`. It writes
`watch/app.json` (with `ZEPP_APP_ID`) and `watch/app-side/config.js` (with `COLLECTOR_URL` and `COLLECTOR_KEY`
as the phone's default settings). Both files are generated and gitignored. Rebuild and reinstall after
changing those values.

Developer installs from `zeus preview` can expire after a while. If the app disappears or stops
opening, run `npm run preview` again and rescan.

### 8. Phone settings (optional)

The URL and key from `.env` are already built in. To override them without rebuilding, open Zepp →
Profile → your GTR 3 → App settings → AI Usage, and enter a different collector URL or key.
Leave both blank to use the built-in values.

### 9. Dock it

Put the watch on its charger and open AI Usage. The app keeps the screen on while it's open, polls
every 30 seconds and returns to the home screen after 30 seconds idle.

## Using the watch app

| Action | Result |
|---|---|
| Turn the crown | Next/previous card (Home → Claude → Codex → Gemini → Grok → Home) |
| Press the crown | On home: refresh now. On a card: back to home. |
| Tap a row | Open that service's card |
| Swipe up/down | Same as turning the crown |
| Swipe right | Exit the app |

Percentages turn amber at 80% and red at 95%. A row goes grey with "⚠ 12m old" when its data is stale, for
example while a login has expired. The other rows keep updating.

## Services

| Service | How it's read | Login it uses |
|---|---|---|
| Claude | Claude Code's cached usage in `~/.claude.json`, else a `get_usage` request to the `claude` CLI (no prompt, uses no quota), at most every 5 minutes | Claude Code |
| Codex | `chatgpt.com/backend-api/wham/usage` | `~/.codex/auth.json` from the Codex CLI |
| Gemini | Antigravity's `retrieveUserQuotaSummary` (Gemini Models group) | Antigravity's keychain login |
| Grok Bot | `cursor.com/api/dashboard/get-sand-usage-status` (weekly) | `GROK_SESSION_TOKEN`, else keychain, else Grok Bot's local cache |

These are the same unofficial endpoints the providers' own apps use. They can change without notice.
The collector reads your logins but never refreshes or modifies them, and only usage percentages leave the Mac.

### Grok Bot

Without a cookie, Grok data comes from Grok Bot's local cache, which is only fresh while Grok Bot is running.
For live data, copy the `WorkosCursorSessionToken` cookie (grok.com/dashboard → DevTools → Application →
Cookies) into `GROK_SESSION_TOKEN` in `.env` and re-run `deploy/install-launchd.sh`. The cookie expires after
about two months.

To keep it in the keychain instead of `.env`:

```sh
security delete-generic-password -s watch-grok -a session 2>/dev/null
printf 'add-generic-password -s watch-grok -a session -w "%s"\n' "$(pbpaste)" | security -i
```

Don't use the interactive `security ... -w` prompt: it silently cuts the cookie off at 128 characters.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Watch says `set collector URL` | `COLLECTOR_URL` was empty at build time. Fill it in, then `npm run preview` again. |
| `wrong key` | The key on the phone doesn't match `COLLECTOR_KEY`. Re-run the installer and rebuild, or fix it in the phone settings. |
| `Mac unreachable` | Tailscale is off on the phone or the Mac, the Mac is asleep, or the Serve route is missing (`tailscale serve status`). |
| One row grey | That service's login expired. Log in again with its own app or CLI on the Mac. |
| `launchctl bootstrap` fails with `5: Input/output error` | Run it again: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.amazfitai.collector.plist` |

Logs: `~/Library/Application Support/AmazfitAI/out/collector.log`.
Stop the collector: `launchctl bootout "gui/$(id -u)/com.amazfitai.collector"`.

## Development

```sh
uv run --no-project --with pytest python -m pytest -q   # collector tests
cd watch && npm test                                    # watch view-model tests
python3 -m collector serve                              # run in the foreground (flags override .env)
```

Layout: `collector/` (Mac side, `providers/` has one module per service), `watch/` (Zepp OS app: `page/` on
the watch, `app-side/` in the phone's Zepp app, `setting/` the phone settings page, `utils/model.js` the
tested view model), `deploy/` (launchd installer).

## License

MIT, see [LICENSE](LICENSE). Not affiliated with Amazfit/Zepp, Anthropic, OpenAI, Google, xAI or Vorssaint.
