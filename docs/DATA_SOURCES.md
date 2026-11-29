# Data sources

Status legend: **connected** = implemented and used; **optional** = implemented, needs your key;
**not connected** = documented only. Nothing in this project pretends a source is connected when it is not.

## 1. football-data.co.uk — connected (primary source)

| | |
|---|---|
| Provider | football-data.co.uk (independent site, free CSV downloads) |
| URL pattern | `https://football-data.co.uk/mmz4281/{season}/{league}.csv` (e.g. `2324/E0.csv`); upcoming fixtures `https://football-data.co.uk/fixtures.csv` |
| Coverage | 22 "main" European leagues (England 5 tiers, Scotland 4, Germany 2, Italy 2, Spain 2, France 2, Netherlands, Belgium, Portugal, Turkey, Greece). 20 of them are used in the research screen; 12 are enabled by default |
| Content | full-time/half-time results; shots, shots on target, corners, fouls, cards (most leagues); **expected goals (xG) from 2026/27**; 1X2, over/under 2.5 and Asian handicap odds from ~10 bookmakers + market maximum and average; **pre-closing and closing** odds |
| Historical depth | results since 1993/94 for top leagues; odds since ~2000; Pinnacle closing 1X2 since 2012/13; full closing odds since 2019/20. We load 2012/13 onwards |
| Update frequency | current-season files a few times per week; `fixtures.csv` around Tuesday and Friday |
| Odds timing | pre-closing odds collected **Friday afternoon** (weekend games) and **Tuesday afternoon** (midweek). Closing = just before kick-off |
| Cost | free |
| API limits | none published; we pause 1 s between requests and cache past seasons forever |
| Licensing | free to download for personal/research use; the site acknowledges its own sources (BBC, Flashscore, Oddsportal, bookmakers). **We do not redistribute raw files** (the `data/` folder is git-ignored). Check the site's terms before any commercial use |
| Known weaknesses | **Pinnacle columns stop after 2025/26** (Pinnacle closed its public API on 23 July 2025); some seasons curtailed (COVID 2019/20); occasional shot-count inconsistencies; one odds snapshot per match (no full price history); fixtures file lists only the next few days; cup/European matches are not included |
| Bookmakers by era | 2012–19: Bet365, Bwin, Interwetten, Ladbrokes, Pinnacle, William Hill, VC Bet (+BetBrain max/avg). 2019–25: + closing prices, 1xBet, Betfair sportsbook & Exchange. 2025/26: + Betfred, BetMGM, Coral, Ladbrokes. 2026/27: Bet365, Betfred, BetVictor, Bwin, Paddy Power, Sky Bet, Betfair Exchange (no Pinnacle) |

Provenance in the app: every file import writes a `data_updates` row with the file's SHA-256 hash,
row counts and warnings; every match row stores `source`, `source_file` and `data_label`.

## 2. The Odds API — optional (implemented, needs key)

| | |
|---|---|
| Provider | the-odds-api.com, REST API v4 |
| Coverage | 70+ sports; for football the major European leagues (mapping in `src/sportpred/data/odds_api.py`); h2h (1X2), totals, spreads from UK/EU/US/AU bookmakers |
| Historical depth | live and upcoming odds; historical snapshots are a paid feature (10× credit cost per call) |
| Update frequency | near real-time |
| Cost (third-party summaries, Nov 2026 — verify on the official pricing page) | free: 500 credits/month; paid tiers reported at about $30/month (20k credits), $59 (100k), up to $249 |
| Credit usage here | 1 credit per market per region per league per refresh → `h2h,totals` × 2 regions = 4 credits per league |
| Licensing | per provider terms; personal use |
| Known weaknesses | Pinnacle prices, where offered, are reported to come from Pinnacle's public website and may lag; team names need mapping (unmatched names are reported in the update log, never silently dropped) |
| How to enable | put `SPORTPRED_ODDS_API_KEY=...` in `.env` (see README). Status shows on the Data Management page |

## 3. Player availability (injuries, suspensions, line-ups) — not connected

No free, reliable, licensable source was found. Candidates if you decide to pay:

| Provider | What | Price (third-party summaries, Nov 2026 — verify) | Notes |
|---|---|---|---|
| API-Football (api-sports.io) | fixtures, injuries, line-ups, odds, stats | free 100 requests/day; Pro ~$19/mo (7,500/day); Ultra ~$29/mo | best value; injuries endpoint exists; data quality varies by league |
| Sportmonks | fixtures, line-ups, injuries, xG, odds | from ~€29–€99/mo depending on leagues | broad coverage, more expensive |
| football-data.org | fixtures/results for 12 competitions | free tier 10 calls/min; paid from ~€12–€49/mo | no injuries on free tier; no odds |

Every prediction lists *"Injuries, suspensions and line-ups are NOT included"* under missing information.

## 4. Other sports investigated (not built)

| Sport | Best free/cheap data with odds | Assessment |
|---|---|---|
| Tennis (ATP/WTA) | tennis-data.co.uk — results + bookmaker odds (ATP since ~2001, WTA since 2007), free CSV/XLS; Jeff Sackmann's ATP/WTA match databases (stats, no odds; non-commercial licence) | **Best second candidate.** Elo-style player ratings are well studied; one odds snapshot per match. Planned as Phase 6 |
| NBA / NFL / MLB / NHL | closing lines exist in scattered archives (SportsOddsHistory, university databases, Kaggle) with unclear licences; reliable feeds are paid (SportsDataIO, The Odds API historical) | Markets are very efficient; free historical **closing** odds with clear licensing are hard to find. Not recommended without a paid data budget |
| Betfair Exchange historical | Basic tier free (1-minute last-traded prices, no volume); Advanced/Pro paid | Useful later for exchange-based backtests; Betfair starting prices don't exist for football |

## 5. Sources deliberately avoided

* Tipster sites, "sure bet" services, unverified predictions.
* Scraping sites whose terms forbid it (e.g. odds-comparison sites); paid "Pinnacle replacement"
  feeds that scrape Pinnacle's website (unclear legality and reliability).
* Any dataset without clear provenance, and any generated/simulated data presented as real.
  Simulated data exists **only** inside `tests/` and is labelled `simulated` in the database.

## 6. Multi-sport expansion — provider evaluation (session 2)

The Android app is built for many sports, but **a sport is only switched on when a real, licensed data
source is connected**. Until then the app lists it as "not connected". Prices below come from
providers' public pages or third-party summaries (Nov 2026) — verify before subscribing.

### Sports, by how ready they are

| Sport | Historical results | Historical odds incl. closing | Player / advanced stats | Injuries / line-ups | Verdict |
|---|---|---|---|---|---|
| Football | ✅ free (football-data.co.uk) | ✅ free | shots, xG (from 2026/27) free; deeper stats paid | paid (API-Football, Sportmonks) | **connected** |
| Tennis | ✅ free (tennis-data.co.uk) | ✅ free (one snapshot per match) | serve/return stats: Jeff Sackmann datasets (non-commercial licence) | — (withdrawals appear in results) | **next — free** |
| Basketball (NBA/EuroLeague) | paid APIs (API-Sports basketball ~$10–30/mo); unofficial NBA stats endpoints have restrictive terms | paid (The Odds API historical, SportsDataIO) | paid | paid | needs budget |
| NFL / NCAA | open community datasets (e.g. nflverse) — check licence and whether betting lines are included | scattered / paid | play-by-play open data | paid | needs licence review |
| MLB / NHL | official stats APIs exist but terms restrict use; paid alternatives | paid | paid | paid | needs budget |
| Rugby, volleyball, cricket, MMA, boxing, handball, motorsport | patchy free data | mostly paid / unavailable | varies | rarely | not planned |

### Providers worth integrating (in order)

| Provider | Covers | Free tier | Paid (indicative) | Notes |
|---|---|---|---|---|
| football-data.co.uk | football results, stats, odds incl. closing | ✅ all | — | connected |
| tennis-data.co.uk | ATP/WTA results + bookmaker odds | ✅ all | — | next integration; host must be allowed in the cloud environment |
| The Odds API | live odds, 70+ sports | 500 credits/month | ~$30/mo (20k credits), $59, $249 | client already implemented (needs key); best route to fresher odds and to other sports' odds |
| API-Football / API-Sports | football + basketball, hockey, baseball, NFL… fixtures, line-ups, injuries, odds | 100 requests/day | ~$19–39/mo per sport | best value for injuries/line-ups |
| Sportmonks | football (+ cricket, F1) with xG, line-ups, injuries, odds | trial | ~€29–€99+/mo | broad football coverage |
| football-data.org | football fixtures/results for 12 competitions | 10 calls/min | €12–49/mo | no odds, no injuries on free tier |
| Sportradar / Stats Perform (Opta) | everything, official | — | enterprise contracts (thousands per month) | not realistic for a personal project |

### Estimated ongoing costs

| Setup | Monthly cost |
|---|---|
| Today: football from football-data.co.uk, app on your PC via Tailscale, Web Push | **€0** |
| + small cloud server (always on, reachable anywhere) | ~€4–6 |
| + The Odds API (fresher odds, other sports' odds) | ~$30 |
| + API-Football Pro (injuries, line-ups) | ~$19 per sport |
| Full multi-sport build with paid feeds for 3–4 sports | roughly $100–200 |

Push notifications cost nothing (Web Push via the browser vendor's push service; no Firebase plan needed).

### How a new provider plugs in

New providers go in `src/sportpred/data/` and must (1) write matches/odds through
`data/ingest.upsert_matches_and_odds` (or new sport-specific tables), (2) record a `DataUpdate` row with
status, row counts and a message, (3) never mark a match `finished` from anything but verified results,
and (4) be listed in `/api/v1/sports` with an honest status. The suggestion, strategy, slip and settlement
layers work on the shared `matches` / `predictions` / `odds` tables, so they need no rewrite.
