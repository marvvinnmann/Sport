"""DAILY SPORTS INTELLIGENCE: morning report, update report when predictions change, evening summary.

Built only from stored data: the latest prediction run, the previous run (to detect changes and price
movements), data-update timestamps and paper/simulated results. Injury and line-up information is not
available from the connected providers and the report says so instead of guessing.
"""

from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sportpred.db import DailyReport, DataUpdate, Prediction, utcnow
from sportpred.leagues import LEAGUES, league_label
from sportpred.services.suggestions import CLASS_LABEL, build_suggestions, to_payload

MOVE_THRESHOLD = 0.02  # fair probability change (percentage points) worth reporting


def _previous_run(session: Session, latest_run: str) -> pd.DataFrame:
    runs = session.execute(select(Prediction.run_id, func.max(Prediction.created_at))
                           .group_by(Prediction.run_id).order_by(func.max(Prediction.created_at).desc()).limit(2)).all()
    prev = [r for r, _ in runs if r != latest_run]
    if not prev:
        return pd.DataFrame()
    return pd.read_sql(select(Prediction).where(Prediction.run_id == prev[0]), session.bind)


def build_report(session: Session, kind: str = "morning", now: dt.datetime | None = None) -> dict:
    from sportpred.services.predictions import latest_predictions

    now = now or utcnow()
    preds = latest_predictions(session.bind)
    last_update = session.execute(select(func.max(DataUpdate.finished_at)).where(
        DataUpdate.status.in_(["success", "unchanged"]))).scalar_one()
    report: dict = {"kind": kind, "generated_at": now.isoformat(), "sport_coverage": ["football"],
                    "data_last_updated": last_update.isoformat() if last_update else None,
                    "injury_lineup_info": "Not available — no injury/line-up data provider is connected. "
                                          "Check team news yourself before acting on any selection."}
    if preds.empty:
        report.update(summary="No current predictions. Run a data update and generate predictions.", sections=[])
        return report
    sugg = build_suggestions(preds, now=now)
    run_id = preds["run_id"].iloc[0]
    report["prediction_run_id"] = run_id
    if sugg.empty:
        report.update(summary="No upcoming fixtures in the current prediction run.", sections=[])
        return report
    counts = sugg["class"].value_counts().to_dict()
    n_matches = int(sugg["match_id"].nunique())
    value = sugg[sugg["class"].isin(["higher_confidence", "potential_value"])].sort_values("score", ascending=False)
    risky = sugg[sugg["class"] == "higher_risk"].sort_values("score", ascending=False)
    no_bet_matches = sorted(set(sugg["match_id"]) - set(value["match_id"]) - set(risky["match_id"]))
    report["counts"] = {"matches": n_matches, **{CLASS_LABEL[k]: int(v) for k, v in counts.items()}}
    report["summary"] = (f"{n_matches} upcoming matches analysed. {len(value)} selection(s) meet every value rule"
                         + (f", {len(risky)} look positive but carry higher risk" if len(risky) else "")
                         + f". {len(no_bet_matches)} match(es) have no qualifying selection."
                         if len(value) else
                         f"{n_matches} upcoming matches analysed. No qualifying betting opportunities currently "
                         f"identified — the app does not force a pick.")
    report["best"] = [to_payload(r) for _, r in value.head(5).iterrows()]
    report["higher_risk"] = [to_payload(r) for _, r in risky.head(5).iterrows()]

    # combinations only when at least two value picks from different matches exist
    combos = []
    if value["match_id"].nunique() >= 2:
        top = value.drop_duplicates("match_id").head(2)
        odds, prob = float(np.prod(top["best_odds"])), float(np.prod(top["prob"]))
        combos.append({"events": [f"{r.home_team} v {r.away_team}" for r in top.itertuples()],
                       "combined_odds": odds, "combined_prob": prob, "expected_value": prob * odds - 1,
                       "warning": "Treated as independent (different matches). Most doubles lose."})
    report["combinations"] = combos

    # by league
    by_league = []
    for lg, g in sugg.groupby("league"):
        by_league.append({"league": lg, "name": league_label(lg), "matches": int(g["match_id"].nunique()),
                          "value_selections": int(g["class"].isin(["higher_confidence", "potential_value"]).sum()),
                          "best_ev": float(g["ev"].max()) if g["ev"].notna().any() else None})
    report["by_league"] = sorted(by_league, key=lambda x: (-x["value_selections"], x["name"]))

    # important fixtures: top-tier leagues, strongest pairs by Elo
    imp = []
    for _, r in sugg.drop_duplicates("match_id").iterrows():
        tier = LEAGUES[r["league"]].tier if r["league"] in LEAGUES else 9
        elo = (r["details"] or {}).get("explanation", {}).get("elo", {})
        imp.append((tier, -(elo.get("home", 1500) + elo.get("away", 1500)), r))
    imp.sort(key=lambda x: (x[0], x[1]))
    report["important_fixtures"] = [{"event": f"{r['home_team']} v {r['away_team']}", "league": league_label(r["league"]),
                                     "start_utc": r["start_utc"].isoformat()} for _, _, r in imp[:6]]

    # changes vs the previous prediction run: verdict changes and price (fair probability) moves
    prev = _previous_run(session, run_id)
    changes, moves = [], []
    if not prev.empty:
        key = ["match_id", "market", "selection"]
        merged = sugg.merge(prev[key + ["verdict", "fair_prob", "best_odds"]], on=key, how="inner",
                            suffixes=("", "_prev"))
        for _, r in merged.iterrows():
            ev_name = f"{r['home_team']} v {r['away_team']} — {r['selection']} ({r['market']})"
            if r["verdict"] != r["verdict_prev"]:
                changes.append({"event": ev_name, "from": r["verdict_prev"], "to": r["verdict"]})
            if pd.notna(r["fair_prob"]) and pd.notna(r["fair_prob_prev"]) and abs(r["fair_prob"] - r["fair_prob_prev"]) >= MOVE_THRESHOLD:
                moves.append({"event": ev_name, "fair_prob_before": float(r["fair_prob_prev"]),
                              "fair_prob_now": float(r["fair_prob"]),
                              "best_odds_before": float(r["best_odds_prev"]) if pd.notna(r["best_odds_prev"]) else None,
                              "best_odds_now": float(r["best_odds"]) if pd.notna(r["best_odds"]) else None})
    report["changed_predictions"] = changes
    report["market_movements"] = sorted(moves, key=lambda m: -abs(m["fair_prob_now"] - m["fair_prob_before"]))[:10]
    warnings = ["Probabilities are estimates; positive expected value is not a guarantee of profit.",
                "Odds come from a provider snapshot (around Tuesday/Friday) and may have moved."]
    stale = sugg[sugg["odds_age_h"].fillna(0) > 96]
    if len(stale):
        warnings.append(f"{stale['match_id'].nunique()} match(es) have odds older than 4 days.")
    lowconf = sugg[(sugg["confidence"] == "low")]["match_id"].nunique()
    if lowconf:
        warnings.append(f"{lowconf} match(es) involve teams with little recent data (e.g. newly promoted).")
    report["warnings"] = warnings
    report["no_bet"] = {"matches": len(no_bet_matches),
                        "message": "No selection in these matches offers enough expected value after margins and "
                                   "uncertainty. Not betting is the right call most of the time."}
    return report


def evening_report(session: Session, now: dt.datetime | None = None) -> dict:
    """Prospective performance: system paper bets settled in the last 24 h (no user data)."""
    from sportpred.services.paper import paper_bets_frame

    now = now or utcnow()
    pb = paper_bets_frame(session.bind)
    out = {"kind": "evening", "generated_at": now.isoformat()}
    if pb.empty:
        out["summary"] = "No paper-trading bets yet."
        return out
    pb["settled_at"] = pd.to_datetime(pb["settled_at"])
    today = pb[(pb["settled_at"] >= pd.Timestamp(now - dt.timedelta(hours=24))) & pb["status"].isin(["won", "lost", "void"])]
    done = pb[pb["status"].isin(["won", "lost"])]
    out["settled_last_24h"] = int(len(today))
    out["profit_last_24h_units"] = float(today["pnl"].sum()) if len(today) else 0.0
    out["all_time"] = {"settled": int(len(done)), "profit_units": float(done["pnl"].sum()) if len(done) else 0.0,
                       "avg_clv": float(done["clv"].mean()) if len(done) and done["clv"].notna().any() else None}
    out["summary"] = (f"{len(today)} paper bet(s) settled in the last 24 hours "
                      f"({out['profit_last_24h_units']:+.2f} units). All-time: {len(done)} settled.")
    return out


def store_report(session: Session, kind: str, content: dict) -> DailyReport:
    row = DailyReport(kind=kind, prediction_run_id=content.get("prediction_run_id"),
                      content=json.loads(json.dumps(content, default=str)))
    session.add(row)
    session.flush()
    return row


def latest_report(session: Session, kind: str | None = None) -> dict | None:
    q = select(DailyReport).order_by(DailyReport.created_at.desc(), DailyReport.id.desc()).limit(1)
    if kind:
        q = select(DailyReport).where(DailyReport.kind == kind).order_by(DailyReport.created_at.desc(),
                                                                         DailyReport.id.desc()).limit(1)
    row = session.execute(q).scalar_one_or_none()
    return {"id": row.id, "kind": row.kind, "created_at": row.created_at.isoformat(), **row.content} if row else None
