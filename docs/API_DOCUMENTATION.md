# API documentation

Interactive documentation (generated automatically, always up to date): **`/docs`** on the running server,
e.g. http://127.0.0.1:8000/docs. This page summarises the endpoints and conventions.

* JSON everywhere; decimal odds; probabilities between 0 and 1; times in **UTC** ISO format
  (`start_utc`), plus `start_local` formatted in the logged-in user's time zone where useful.
* Authentication: `Authorization: Bearer <token>` from `/api/v1/auth/login` or `/register`.
  Personal endpoints return `401` without a valid token. Users can only ever see their own data
  (another user's slip returns `404`).
* Errors: `{"detail": "<plain-language message>"}` with status 401 / 403 / 404 / 409 / 422 / 429.

## Android app API (`/api/v1`)

### Accounts
| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/register` | – | `{username, password, device?, timezone?}` → `{token, username}` (disabled when `SPORTPRED_ALLOW_SIGNUP=false`) |
| POST | `/auth/login` | – | `{username, password, device?}` → `{token, username}`; 5 wrong passwords → `429` for 15 min |
| POST | `/auth/logout` | token | revokes the token |
| GET | `/me` | token | username, time zone, settings (notifications, bankroll, default stake, limits) |
| PATCH | `/me` | token | `{timezone?, settings?}` partial update, validated |
| GET | `/me/export` | token | all personal data as JSON |
| DELETE | `/me` | token | `{password}` → permanently deletes the account and all personal data |

### Sports data and predictions (public)
| Method | Path | Purpose |
|---|---|---|
| GET | `/home` | overview: counts by class, top 3 suggestions, data freshness, model status (+ open picks / unread notifications when logged in) |
| GET | `/sports` | supported sports with connection status (only football is connected) |
| GET | `/competitions?sport=football` | competitions, enabled flag, upcoming fixture counts |
| GET | `/fixtures?league=E1&days=14` | upcoming fixtures with 1X2 probabilities and best class |
| GET | `/events/{match_id}` | match analysis: every market's suggestion, explanation, bookmaker prices, form, table, missing info |
| GET | `/suggestions` | ranked suggestions. Filters: `classes` (comma list of `higher_confidence,potential_value,higher_risk,no_bet`), `league`, `market` (`1X2`/`OU25`), `date_from`, `date_to`, `min_odds`, `min_ev`, `confidence`, `risk`; `sort` = `score`·`ev`·`confidence`·`probability`·`odds`·`uncertainty`. Returns `message: "No qualifying betting opportunities currently identified."` when nothing qualifies |
| GET | `/strategies` | strategy recommendations with qualifying picks, combinations, historical evidence and status, risks, assumptions |
| GET | `/performance/model` | backtest, paper trading, live predictions — kept separate |
| GET | `/reports/latest?kind=morning\|update\|evening` | Daily Sports Intelligence report |
| GET | `/responsible-gambling` | guidance, help links, supported limits |

**Suggestion object** (abridged): `prediction_id, match_id, sport, competition, event, start_utc, market,
selection, selection_label, best_odds, bookmaker, model_prob, prob_low, prob_high, implied_prob,
fair_prob, edge, expected_value, ev_low, confidence, class, class_label, risk, score, reasons[],
uncertainties[], stake_range{min,max,min_pct,max_pct,method}, evidence{strategy,bets,flat_yield,avg_clv,status,...},
odds_age_hours, model`.

### Simulated picks (token required)
| Method | Path | Purpose |
|---|---|---|
| POST | `/slips/preview` | `{prediction_ids[], stake}` → combined odds / probability / EV / return; flags same-match conflicts (nothing stored) |
| POST | `/slips` | `{prediction_ids[1-6], stake, source}` → saves a slip; **the server** copies odds, probability, EV and reasons into a frozen snapshot |
| GET | `/slips?group=upcoming\|live\|awaiting\|won\|lost\|void\|cancelled` | my slips |
| GET | `/slips/{id}` | one slip with legs, snapshot and history timeline |
| POST | `/slips/{id}/cancel` | cancel before the first event starts |
| GET | `/performance/me` | totals, win rate, stakes, returns, P/L, yield, ROI, average odds, breakdown by sport / league / market / strategy / month, cumulative curve |

Rules enforced on save: event not started, odds available, max 6 legs, no two legs from the same match
(correlated), optional daily / monthly stake and open-slip limits (`409` when exceeded).

### Notifications (token required)
| Method | Path | Purpose |
|---|---|---|
| GET | `/notifications` | in-app inbox (newest first) |
| POST | `/notifications/read` | `{ids?}` mark read (all when omitted) |
| GET | `/push/public-key` | VAPID public key for `pushManager.subscribe` |
| POST | `/push/subscribe` / `/push/unsubscribe` | register / remove this device (`https` endpoint required) |
| POST | `/push/test` | create a test notification and push it immediately |

Notification kinds: `reminder`, `kickoff` (scheduled time), `result` (a leg of a multiple), `settled`,
`daily_summary`, `data_change` (postponed / rescheduled / cancelled), `test`. Each has a unique
`dedupe_key` per user, so duplicates cannot be created; push delivery status is stored.

## Original research API (unchanged)

`/health`, `/status`, `/leagues`, `/fixtures`, `/predictions`, `/predictions/{match_id}`, `/performance`,
`/paper-bets`, `/quality`, `POST /calculator`, `POST /backtest` — see `/docs`.

## Command line (same functionality, for automation)

`sportpred tick` (settle + notify), `sportpred report --kind morning`, `sportpred create-user NAME`,
`sportpred schedule` (daily job + tick every 10 min), plus the original commands in the README.
