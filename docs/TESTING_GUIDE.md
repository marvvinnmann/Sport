# Testing guide

```bash
pytest                        # everything (~4 min); simulated data only, no network needed
pytest tests/test_app_backend.py          # Android-app backend
pytest tests/test_e2e_app.py              # end-to-end in an Android phone emulation (needs Node + Playwright)
ruff check src app tests scripts          # lint
```

All tests create their own temporary database. Test data is **simulated** and labelled `simulated`;
it never touches your real database.

## What is covered (93 tests)

| Area | File | Examples |
|---|---|---|
| Odds maths | `test_odds.py` | implied probability, margin, de-vig (3 methods), EV, Kelly, CLV; "likely winner is not value" |
| Data parsing | `test_parser.py` | every football-data.co.uk column layout, malformed rows, duplicates, fixture snapshots |
| Ingestion & data quality | `test_ingest_quality.py` | idempotent imports, finished results never downgraded, stale fixtures, quality checks |
| Models & leakage | `test_models.py` | Dixon-Coles recovers simulated strengths; **future-poisoning test proves no look-ahead**; Elo same-day rule; form features pre-match |
| Backtest & staking | `test_backtest_staking.py` | bet selection, settlement maths, exposure caps, drawdown, calibration |
| Predictions, research API, Streamlit dashboard | `test_predictions_api_app.py` | value rules, blend / market models, all 7 dashboard pages render |
| **Android-app backend** | `test_app_backend.py` | accounts (hashing, throttling, expiry, sign-up switch); user isolation; **odds/prediction snapshot frozen**; same-match multiples rejected; limits; cancel rules; **settlement of every market incl. quarter-line Asian handicaps and multiples**; verified-result-only settlement; postponed / rescheduled / void handling; reminders; disabled categories; **duplicate-notification prevention**; push delivery and dead-subscription cleanup; VAPID keys; **time zones incl. summer time**; provider failure handling; data export / account deletion |
| **End-to-end (Android UI)** | `test_e2e_app.py` + `e2e/app_flow.e2e.js` | Pixel 7 emulation: register → Best Suggestions → add to test slip → save → provider publishes the verified result → settlement → notification → tap notification (deep link) → pick shows the final score → Performance shows the settled pick |

## Continuous integration

GitHub Actions (`.github/workflows/ci.yml`) runs lint and the full suite, including the end-to-end
Android test (installs Node 22 + Playwright Chromium), on every push and pull request.

## Not covered automatically (check by hand)

| What | Why | How to check |
|---|---|---|
| Push delivery to a real phone | needs Google's push service and a real device | Settings → Enable push → *Send test notification* |
| "Install app" prompt | browser UI outside the page | Chrome menu ⋮ → Install app |
| Docker image build | the development sandbox has no internet inside containers | `docker compose build && docker compose up` |
| Load / performance testing | not yet automated | API calls take 0.1–0.5 s on the 20-league research database (measured manually) |

## Manual acceptance checklist (on a phone)

1. Install the app; log in; Home shows data freshness and either suggestions or "No qualifying betting opportunities currently identified."
2. Suggestions: change filters and sorting; open *Why · uncertainties · track record* on a card.
3. Add two selections from different matches → Test picks → *Multiple*: combined odds = product, win chance shown separately from EV → Save.
4. My picks → *Upcoming* shows the slip; open it: odds and probabilities match what you saw when saving.
5. After the match and the next data update: the pick moves to Won/Lost/Void, a notification arrives, and Performance updates.
