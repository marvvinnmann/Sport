# System architecture

## Overview

```mermaid
flowchart LR
    subgraph Sources["Data providers"]
        FD["football-data.co.uk<br/>results · stats · xG · odds · fixtures<br/>(free CSV)"]
        OA["The Odds API<br/>live odds (optional key)"]
        CSV["Manual CSV import"]
    end

    subgraph Data["Data layer (sportpred.data)"]
        DL["Downloader + cache<br/>football_data.py"]
        PA["Parser / normaliser"]
        IN["Ingest (upsert, audit log)"]
        QC["Quality checks"]
    end

    DB[("Database<br/>SQLite (default) / PostgreSQL")]

    subgraph Engine["Prediction engine"]
        FE["Features<br/>Elo · form · rest"]
        MO["Models<br/>market consensus · blend<br/>Dixon-Coles · Elo · GBM"]
        VB["Value rules<br/>EV · edge · confidence · robustness"]
        WF["Walk-forward evaluation<br/>+ backtests"]
    end

    subgraph Apps["Interfaces"]
        CLI["CLI (Typer)<br/>sportpred …"]
        API["REST API (FastAPI)"]
        UI["Research dashboard (Streamlit)<br/>7 pages"]
        PWA["Android app (installable web app)<br/>/app/ — Suggestions · Strategies<br/>Test My Picks · My Picks · Reports"]
        SCH["Scheduler<br/>daily job"]
    end

    FD --> DL --> PA --> IN --> DB
    OA --> IN
    CSV --> PA
    DB --> QC
    DB --> FE --> MO --> VB --> DB
    DB --> WF
    WF --> REP["reports/ (parquet, JSON)"]
    DB --> API & UI
    API --> PWA
    SCH --> TICK["tick every 10 min<br/>settle · remind · Web Push"]
    TICK --> PUSH["Phones (push)"]
    REP --> UI & API
    CLI --> Data & Engine
    SCH --> CLI
```

Everything is Python. The dashboard, API and CLI all call the same library (`src/sportpred`),
so a calculation is implemented exactly once.

## Why this stack (decisions in plain language)

| Choice | Why | Alternative considered |
|---|---|---|
| **Python** for everything | All serious statistics/ML libraries are Python; one language is easier for a non-programmer and for AI coding tools | Python engine + TypeScript frontend (two languages, twice the code) |
| **Streamlit** dashboard | Pages are plain Python, charts in a few lines, easy for AI tools to edit; good enough for a single-user research tool | Next.js/React: nicer for a public product, but ~3× more code to maintain. The REST API already exists if a React UI is wanted later |
| **FastAPI** REST API | Standard, typed, automatic docs at `/docs`; lets other tools use the predictions | Flask (less typing / docs) |
| **SQLite** default, **PostgreSQL** optional | SQLite needs zero installation; the same SQLAlchemy schema runs on PostgreSQL via one setting (used by docker compose) | PostgreSQL only (needs a server from day one) |
| **SQLAlchemy 2.0** | One schema for both databases, safe parameterised queries | Raw SQL |
| **pandas / NumPy / SciPy** | Data wrangling and the Dixon-Coles optimiser (analytic gradient, ~40 ms per fit) | — |
| **scikit-learn + LightGBM** | Gradient boosting challenger model | XGBoost (similar; LightGBM is faster on CPU) |
| **Typer CLI** | Every job can run from a terminal or a scheduler | — |
| **Docker compose** | Reproducible deployment: db + dashboard + API + scheduler | Manual install (documented too) |

## Source layout

```
src/sportpred/
  config.py            environment settings (.env) + model settings (YAML)
  db.py                database schema (tables listed below) and sessions
  leagues.py           league catalogue and season helpers
  cli.py               command line: init, update, quality, evaluate, backtest, predict, daily, schedule…
  data/
    football_data.py   download + parse football-data.co.uk CSVs (all historical column layouts)
    odds_api.py        optional The Odds API client (only active with a key)
    ingest.py          upsert into the database, audit log, stale/rescheduled fixtures, CSV import
    quality.py         data quality checks and coverage report
    repository.py      analysis frames: matches + odds (wide) + fair reference probabilities
  features/
    elo.py             sequential Elo (no same-day leakage, promoted-team prior)
    form.py            pre-match rolling form (merge_asof, strictly earlier dates)
  models/
    base.py            model interface, per-league wrapper
    dixon_coles.py     Dixon-Coles with time decay, ridge, newcomer prior, bootstrap intervals
    elo_model.py       Elo + ordered logit
    gbm.py             LightGBM challenger (walk-forward)
    blend.py           log-linear pooling (blend / ensemble)
    registry.py        model names and factories
  betting/
    odds.py            implied probability, margin, de-vig (multiplicative/power/Shin), EV, Kelly, CLV
    staking.py         flat / fractional Kelly with exposure caps, Monte Carlo
  evaluation/
    metrics.py         log loss, Brier, RPS, calibration, bootstrap CIs, drawdown
    walkforward.py     rolling-origin validation with leakage guard
    backtest.py        bet selection, P&L, CLV, baselines, threshold sensitivity
  services/
    predictions.py     live predictions, value classification, explanations
    evaluation.py      walk-forward runs for all models, summaries, model versions
    paper.py           paper-trading ledger and settlement
    analysis.py        form tables, head-to-head, league table
    jobs.py            daily job + markdown report
  auth.py              accounts: scrypt password hashes, hashed bearer tokens, throttling
  services/users.py    user preferences, limits, time-zone conversion (provider times are UK time)
  services/suggestions.py  Best Suggestions: classes, risk, ranking score, stake range, reasons
  services/strategies.py   strategy recommendations with historical evidence and status
  services/evidence.py     reads reports/strategy_evidence.csv etc.
  services/slips.py        Test My Picks: simulated slips with frozen snapshots; My Picks statistics
  services/settlement.py   verified-result settlement for 1X2, DC, O/U, AH (quarter lines), BTTS, multiples
  services/notifications.py in-app inbox, deduplication, reminders, daily summary, Web Push (VAPID)
  services/reports.py      Daily Sports Intelligence (morning / update / evening)
  api/main.py          FastAPI app (research API) + mounts the app API and the Android web app
  api/app_api.py       Android app API under /api/v1
  web/                 the Android app: index.html, app.js (routing), pages.js, components.js, api.js,
                       styles.css, sw.js (offline + push), manifest, icons, vendored Preact+htm (13 KB)
app/                   Streamlit dashboard (main.py + pages/)
tests/                 pytest suite (simulated data only)
scripts/               league screening, database backup
config/                default_settings.yaml (committed defaults)
reports/               committed research evidence (screening, evaluation summary)
data/                  local only: database, raw downloads, walk-forward files (git-ignored)
```

## Database tables

| Table | Purpose |
|---|---|
| `matches` | one row per match: league, season, date, teams, status (`finished`/`scheduled`/`stale`/`superseded`), score, shots, cards, xG, provenance, `data_label` (`live`/`sample`/`simulated`) |
| `odds` | prices per match × bookmaker × market (1X2, OU, AH) × line × pre-closing/closing, with `collected_at` |
| `data_updates` | audit log of every download/import: source, file, time, status, rows, SHA-256 of the file |
| `model_versions` | every model configuration that produced stored predictions or evaluation metrics |
| `predictions` | append-only predictions (one `run_id` per run) with probabilities, intervals, odds, EV, verdict, reasons |
| `paper_bets` | hypothetical bets for value recommendations, settled after the match with CLV |
| `backtest_runs` | saved backtest configurations and summaries (reserved for future use) |
| `users` / `auth_tokens` | app accounts (password hash only) and login tokens (SHA-256 fingerprint only) |
| `slips` / `slip_legs` | users' simulated picks; each leg stores a frozen JSON snapshot of odds and prediction |
| `notifications` | in-app inbox + push delivery status; unique `(user_id, dedupe_key)` prevents duplicates |
| `push_subscriptions` | one row per phone/browser that enabled push |
| `daily_reports` | stored Daily Sports Intelligence reports |

Four datasets are never mixed: historical backtests (parquet files), live predictions (`predictions`),
automatic paper trading (`paper_bets`) and users' simulated picks (`slips`).

## Data flow for a live prediction

1. `update`: download current-season files + `fixtures.csv`; unchanged files are skipped (hash check).
2. For each league with upcoming fixtures: fit Dixon-Coles on finished matches **before today**
   (+30 Bayesian-bootstrap refits for uncertainty), fit Elo (second opinion).
3. Take the latest pre-closing odds; compute the sharp anchor (Pinnacle → market average → Exchange)
   and remove its margin. With the default **market** model this fair probability is the estimate
   (uncertainty band = typical pre-close price move); with **blend** it is pooled with Dixon-Coles
   using the out-of-sample weights.
4. For every selection: best real bookmaker price, implied probability, edge, EV, EV at the low end
   of the uncertainty band, confidence → verdict (`value` / `insufficient_evidence` / `no_bet`).
5. Store predictions (append-only), log paper bets for recommended selections, write the daily report.

## Leakage protections (why backtests can be trusted)

* Walk-forward only: a model predicting week *W* is fitted on matches dated strictly before *W*
  (`LeakageError` is raised otherwise). Never random splits.
* Features use `merge_asof(..., allow_exact_matches=False)`: only strictly earlier dates.
* Elo ratings for all matches on one day use ratings from before that day.
* Bets are struck at **pre-closing** prices; closing prices are used only to measure CLV.
* Pooling weights for season *S* are fitted on out-of-sample rows from seasons before *S*.
* A test (`test_walk_forward_has_no_lookahead`) changes future results and asserts that earlier
  predictions do not change.
