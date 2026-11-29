# Development status (project status)

_Last updated: 2026-11-25 (session 2 — Android app extension). Read this first when resuming work.
This file is the project's PROJECT_STATUS document._

## Where we are

* **Research platform (session 1):** data pipeline, models, walk-forward evaluation, Streamlit dashboard,
  research API — complete and unchanged.
* **Android sports-intelligence app (session 2):** installable web app with Best Suggestions,
  Strategies, Test My Picks, My Picks, settlement, notifications, Daily Intelligence and Performance,
  served by the same server and database. The full pick lifecycle is tested end to end.

```
sportpred update → sportpred predict → sportpred serve-api (app at /app/) + sportpred schedule
```

## Existing architecture (inspected at the start of session 2)

Python 3.11+ · FastAPI · SQLAlchemy (SQLite default / PostgreSQL) · Streamlit · pandas / SciPy / LightGBM ·
Typer CLI · Docker compose · GitHub Actions. Data: football-data.co.uk (connected), The Odds API (optional
client). Models: market consensus (live default), blend, Dixon-Coles, Elo, LightGBM, ensemble. No mobile
front end, no user accounts, no notifications existed before session 2. Details: `docs/ARCHITECTURE.md`.

## Extension plan and gap analysis (master prompt "Android sports intelligence app")

✅ done and tested · 🟡 partly done · ⬜ not started · ⛔ blocked by missing data provider / money

| # | Requirement | Status | Notes |
|---|---|---|---|
| 1 | Inspect existing project, integration plan, status file | ✅ | this file; nothing existing was removed or rebuilt |
| 2 | Android app connected to the existing backend | ✅ | installable web app (PWA) at `/app/`, same FastAPI server and database; choice explained in `docs/ANDROID_SETUP.md` |
| 2 | Play Store package | ⬜ | possible later via Trusted Web Activity wrapper, no rewrite |
| 3 | Multi-sport data (basketball, tennis, NFL, MLB, NHL, …) | ⛔/⬜ | only football has a connected source. Tennis (free) is next; the others need paid providers — evaluation and costs in `docs/DATA_SOURCES.md` §6 |
| 3 | Advanced football stats | 🟡 | shots, shots on target, corners, cards, xG (from 2026/27) stored; xA, possession, pressing not available from the free source |
| 3 | Odds: 1X2, over/under, Asian handicap, pre-closing + closing, best price, bookmaker differences | ✅ | stored; player props, team totals, period markets ⛔ (no provider) |
| 3 | Injuries, suspensions, line-ups, weather, coaching changes | ⛔ | no provider connected; every prediction lists this as missing information |
| 3 | Source + timestamp for all data; missing data handled transparently | ✅ | `data_updates` audit log, `source`, `collected_at`, data labels |
| 4 | Probability engine, calibration, walk-forward, per league/market tracking | ✅ | from session 1 (multi-sport ⬜) |
| 5 | BEST SUGGESTIONS: ranking, classes, risk, stake range, reasons, uncertainties, freshness, filters, sorting, "no qualifying opportunities" message | ✅ | `services/suggestions.py`, ranking formula documented in the code |
| 6 | BETTING STRATEGIES: single, multiple (correlation rule), low-variance, value, bankroll, by league | ✅ | historical status from `reports/strategy_evidence.csv`; sport-specific = football only |
| 7 | TEST MY PICKS: slip, singles / multiple, virtual stake, combined odds / probability / return / profit, frozen snapshot | ✅ | snapshot made by the server; never overwritten |
| 8 | MY PICKS: tabs, detail history, statistics by sport / league / market / strategy / month, charts | ✅ | |
| 9 | Notifications: reminders, kick-off, result, settled, daily summary, data changes; preferences; dedupe; multi-device; delivery status; postponed / abandoned / cancelled / void; time zones; deep links | ✅ | Web Push (VAPID) + in-app inbox. **Live match status ⛔** (kick-off = scheduled time); **injury/line-up alerts ⛔** |
| 9 | Result settlement engine, market-specific rules, verified results only | ✅ | 1X2, double chance, over/under (incl. quarter lines), Asian handicap (incl. quarter lines), BTTS, multiples |
| 10 | DAILY SPORTS INTELLIGENCE (morning / update / evening) | ✅ | changes and market movements versus the previous prediction run |
| 11 | Backtesting integration; four separate datasets; strategy status labels | ✅ | performance by odds range only via the low-variance strategy 🟡 |
| 12 | Database / backend extension without duplication | ✅ | 7 new tables in the existing schema; `/api/v1` router added to the existing API |
| 13 | Navigation (8 areas) | ✅ | 5 bottom tabs (Home, Suggestions, Test picks, My picks, More) + More menu (Sports, Strategies, Performance, Daily intelligence, Notifications, Settings) |
| 14 | Professional dark UI, charts, accessible labels, explanations | ✅ | validated colour palette; classes always shown with icon + text |
| 15 | Security, privacy, responsible use | ✅ | scrypt password hashes, hashed tokens, throttling, per-user isolation, data export and deletion, virtual stake limits, help links; no real-money betting |
| 16 | Tests incl. complete workflow end to end | ✅ | 93 tests; Pixel 7 emulation of the whole lifecycle. Real-phone push and load tests: manual (see `docs/TESTING_GUIDE.md`) |
| 18 | Documentation | ✅ | README, `docs/ANDROID_SETUP.md`, `docs/API_DOCUMENTATION.md`, `docs/TESTING_GUIDE.md`, updated ROADMAP (development roadmap), DATA_SOURCES (data providers), ARCHITECTURE, DEPLOYMENT |

### Files added in session 2
`src/sportpred/auth.py`, `src/sportpred/api/app_api.py`, `src/sportpred/services/{users,slips,settlement,notifications,suggestions,strategies,evidence,reports}.py`,
`src/sportpred/web/` (index.html, app.js, pages.js, components.js, api.js, styles.css, sw.js, manifest, icons, vendored Preact+htm),
`reports/strategy_evidence.csv`, `tests/test_app_backend.py`, `tests/test_e2e_app.py`, `tests/e2e/app_flow.e2e.js`, new docs.

### Files modified in session 2
`db.py` (new tables), `config.py` (account/push settings), `api/main.py` (router + app mount), `cli.py` (`tick`,
`report`, `create-user`, scheduler tick), `services/jobs.py` (daily job settles picks and stores reports),
`scripts/research_tables.py` (strategy evidence), `pyproject.toml` (pywebpush, tzdata, web files), CI workflow.

### Compatibility notes
* New tables are created automatically on start-up (`create_all`); existing tables are untouched. Future
  *changes* to existing columns will need a migration tool (Alembic) — not needed yet.
* The app needs HTTPS for install and push (see `docs/ANDROID_SETUP.md`).

## Earlier work (session 1, still valid)

| Area | What | Verified by |
|---|---|---|
| Data | football-data.co.uk downloader + parser for every column layout 2012/13–2026/27; audit log; quality checks; CSV import | `test_parser.py`, `test_ingest_quality.py`; 301 real files, 0 failures |
| Models | Dixon-Coles, Elo, LightGBM, blend, ensemble, market consensus; walk-forward with leakage test | `test_models.py`; 53,459 out-of-sample matches |
| Betting | odds maths, backtests, staking, Monte Carlo | `test_odds.py`, `test_backtest_staking.py` |
| Apps | Streamlit dashboard (7 pages), research API | AppTest + Playwright |
| Ops | CLI, daily job, Docker compose (image build untested), backups, CI | |

## Next steps (in priority order)

1. **Run the app on your phone** (`docs/ANDROID_SETUP.md`) and paper-trade for at least 3 months.
2. **Tennis** as the second sport (tennis-data.co.uk: free results + odds) — needs the host allowed in the
   cloud environment, a parser and a player-rating model.
3. With an Odds API key: fresher odds in the daily job (closer to kick-off), and odds movement history.
4. Docker image build on a normal machine; optional Play Store wrapper (Trusted Web Activity).
5. Injury / line-up provider (e.g. API-Football, ~$19/month) once paper trading justifies it.
6. Alembic migrations before changing existing columns; load testing.

## Known bugs / limitations

* **Only football has data.** Other sports are listed as "not connected" in the app.
* **Odds snapshots are Tue/Fri.** Best prices may have moved by the time you see them; odds age is shown.
* **No live scores, injuries or line-ups.** "Event started" = scheduled kick-off; predictions list missing information.
* **Pinnacle data ended in 2025/26.** Live anchor = de-vigged market average; recent evidence is thin (≈300 bets).
* **Push delivery to a real phone was not testable in the sandbox** (no real device / Google push service);
  the code path is tested with a stand-in sender. Use *Send test notification* after installing.
* Settlement waits for football-data.co.uk results (published a few times per week); picks can show
  "awaiting result" for a day or two.
* Database size: ~0.5 GB for the full 20-league research database; the default 12-league install is smaller.
* The Docker image has not been built successfully yet (sandbox limitation) — run `docker compose build`.
* `backtest_runs` table exists but backtests are not yet saved to it.

## How the cloud development environment is set up

Claude Code cloud sessions for this repo should use the personal environment **"sport"** (created in
session 1). It allows `football-data.co.uk` and `www.football-data.co.uk` plus package registries.
Node.js and Playwright Chromium are preinstalled there (used by the end-to-end test). Its setup script
(added in session 2) creates `.venv` and installs the project with `pip install -e ".[dev]"` when a fresh
container starts; the downloaded data (`data/`) is not kept between containers — run `sportpred update`.

## GitHub workflow

* `main` is the default branch and holds the reviewed code.
* New work happens on a separate branch and reaches `main` through a pull request.
* Every push and pull request runs CI (lint + full test suite including the Android end-to-end test).

## Session log

| Session | Date | Summary |
|---|---|---|
| 1 | 2026-11-25 | Research, full MVP + Phase 3 models, 20-league walk-forward screening, dashboard, API, tests, docs. GitHub connected; `main` created; CI passing |
| 2 | 2026-11-25 | Android app extension: accounts, Best Suggestions, Strategies, Test My Picks, My Picks, settlement engine, Web Push notifications, Daily Intelligence, Performance; 37 new tests incl. end-to-end |
