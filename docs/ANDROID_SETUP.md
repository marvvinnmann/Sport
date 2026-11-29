# Android app — setup guide

## What the Android app is

sportpred's Android app is an **installable web app (PWA)** served by the existing sportpred server.
On an Android phone you open it in Chrome and tap **Install app**. It then gets its own icon, opens
full-screen without a browser bar, works offline for already-loaded screens, and receives **push
notifications**, like a native app.

### Why this approach (and not Kotlin, Flutter or React Native)

| Criterion | Installable web app (chosen) | Native Kotlin / Compose | Flutter / React Native |
|---|---|---|---|
| Works with the existing Python backend | ✅ served by the same FastAPI server, same database | ✅ via REST | ✅ via REST |
| Second programming language / toolchain | JavaScript only, **no build step**, no Android Studio | Kotlin + Gradle + Android SDK | Dart or JS + native toolchains |
| Push notifications on Android | ✅ Web Push (VAPID) — no Firebase account needed | ✅ Firebase Cloud Messaging | ✅ FCM |
| Updates | instant (refresh) | Play Store review | Play Store review |
| Can be tested automatically in this project's CI | ✅ Playwright in Android phone emulation | needs emulator + SDK | needs emulator + SDK |
| Play Store listing | possible later via a Trusted Web Activity wrapper (no rewrite) | ✅ | ✅ |

The deciding factors were maintainability for a single developer working with AI tools, zero extra
toolchain, push support without a Firebase project, and that the whole pick lifecycle can be tested
end to end automatically. The Android SDK was not even downloadable in the development sandbox, so a
native app could not have been built or tested there. If you later want a Play Store app, the same web
app can be wrapped with Google's Bubblewrap / PWABuilder (Trusted Web Activity). The API stays the same
for any future native app.

## 1. Start the server

The server must run somewhere your phone can reach: your PC, a home server or a small cloud machine.

```bash
source .venv/bin/activate
sportpred update                  # data (first time: 10–15 min)
sportpred predict                 # current predictions
sportpred create-user marvin      # your account (asks for a password)
sportpred serve-api               # http://127.0.0.1:8000  (app at /app/, API docs at /docs)
```

Background work (settling picks, notifications, daily reports) needs the scheduler running
continuously in a second terminal:

```bash
sportpred schedule                # daily job every 12 h + notification tick every 10 min
```

With Docker: `docker compose up -d` starts the database, API + app (port 8000), dashboard and scheduler.

## 2. Make it reachable from your phone over HTTPS

Chrome only allows installing the app and push notifications over **HTTPS** (or on `localhost`).
Pick one option:

| Option | Cost | Who can reach it | How |
|---|---|---|---|
| **Tailscale (recommended for personal use)** | free | only your own devices | Install Tailscale on the server and the phone, then on the server run `tailscale serve --bg 8000`. Open the `https://<machine>.<tailnet>.ts.net/app/` address it prints. |
| Cloudflare Tunnel | free | anyone with the link | `cloudflared tunnel --url http://localhost:8000` prints a public https URL. **Then set `SPORTPRED_ALLOW_SIGNUP=false`** in `.env` so strangers cannot create accounts. |
| Small cloud server + Caddy | ~€4–6/month | anyone with the link | Run `docker compose up -d`, point a domain at the server, and let Caddy (`reverse_proxy localhost:8000`) obtain the certificate automatically. Disable sign-up as above. |
| Same Wi-Fi, plain http | free | your network | `sportpred serve-api --host 0.0.0.0` and open `http://<pc-ip>:8000/app/`. Browsing works, but **install and push will not** (no HTTPS). Only use on a trusted network. |

## 3. Install on the phone

1. Open the https address + `/app/` in **Chrome** on Android.
2. Log in (or create the account if sign-up is enabled).
3. Chrome menu ⋮ → **Install app** (older versions: **Add to Home screen**).
4. Open sportpred from the home screen → **Settings → Push on this device → Enable** and allow notifications.
5. Tap **Send test notification**. You should get a push within seconds.

## 4. Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `SPORTPRED_ALLOW_SIGNUP` | `true` | Set to `false` after creating your account if the server is reachable from the internet |
| `SPORTPRED_TOKEN_DAYS` | `90` | How long a login stays valid |
| `SPORTPRED_VAPID_SUBJECT` | `mailto:admin@localhost` | Contact address push services may use; put your own e-mail address here |
| `SPORTPRED_VAPID_PRIVATE_KEY_FILE` | `data/vapid/private_key.pem` | Push signing key, generated automatically on first use. **Back it up**: if it changes, devices must re-enable push |

## 5. What each section does

| Bottom tab / menu | What you get |
|---|---|
| Home | today's overview, best current suggestions, data freshness, model status |
| Suggestions (Best Suggestions) | every prediction ranked and classified: higher confidence / potential value / higher risk / no bet, with filters and sorting |
| Test picks (Test My Picks) | the simulated slip: singles or a multiple, virtual stake, combined odds, win chance, EV, return; saving freezes odds and probabilities |
| My picks | upcoming / live / awaiting result / won / lost / void / cancelled, with full history for each pick |
| More → Sports | sports and competitions, fixtures and match analysis |
| More → Strategies | value singles, low-variance singles, doubles, bankroll management, league evidence, and why model-only betting is not recommended |
| More → Performance | four separate datasets: your picks, automatic paper trading, model accuracy, historical backtest |
| More → Daily intelligence | morning report, update report when predictions change, evening summary |
| Settings | account, time zone, virtual bankroll, notification categories, push, limits, data export / deletion, help links |

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| No "Install app" in Chrome | The page is not served over HTTPS; use one of the options in step 2 |
| "Push needs a secure (https) connection" | Same as above |
| Push enabled but nothing arrives | Check that `sportpred schedule` (or the Docker scheduler) is running; tap *Send test notification*; check Android settings → Apps → Chrome → Notifications |
| Picks stay "Awaiting result" | Results come from football-data.co.uk (updated a few times per week); the scheduler settles them on the next tick. A pick is void if no verified result exists 72 h after kick-off |
| "No qualifying betting opportunities" every day | This is normal: markets are efficient and the app never forces a pick. Tick *No bet* to browse every prediction anyway |
| Logged out unexpectedly | Login tokens expire after 90 days (configurable) |

## Not available yet (stated honestly in the app)

* Other sports: only football has a connected data source; see `docs/DATA_SOURCES.md`.
* Live match status: "event started" uses the **scheduled** kick-off time.
* Injury / suspension / line-up alerts: no provider connected.
* Play Store listing (Trusted Web Activity wrapper): roadmap.
