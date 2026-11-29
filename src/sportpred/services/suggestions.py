"""BEST SUGGESTIONS: rank the current predictions across all supported sports and markets.

Classification (never "safe" — every class carries risk):
    higher_confidence  positive-EV verdict, high confidence, EV still positive at the low end of the range
    potential_value    positive-EV verdict that passes every rule, but with less certainty
    higher_risk        EV looks positive but a rule failed (uncertainty, stale odds, little data...)
    no_bet             not enough expected value — the normal case

Ranking score (higher = stronger), documented so it can be checked:
    score = conservative EV (EV at the low end of the uncertainty range)
            × confidence weight (high 1.0, medium 0.8, low 0.5)
            × freshness weight (odds ≤ 48 h old 1.0, older 0.7)
            × evidence weight (strategy historically validated 1.0, under evaluation 0.8, otherwise 0.5)

Risk category (variance, separate from value): low = odds ≤ 2.0 and narrow range; high = odds ≥ 3.5 or a
wide range or low confidence; medium otherwise. A high probability never makes a selection "safe".
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from sportpred.config import ModelSettings, load_model_settings
from sportpred.services.evidence import evidence_for
from sportpred.services.users import kickoff_utc

CLASS_ORDER = {"higher_confidence": 0, "potential_value": 1, "higher_risk": 2, "no_bet": 3}
CLASS_LABEL = {"higher_confidence": "Higher confidence", "potential_value": "Potential value",
               "higher_risk": "Higher risk", "no_bet": "No bet"}
CONF_WEIGHT = {"high": 1.0, "medium": 0.8, "low": 0.5}
NO_OPPORTUNITY_MESSAGE = "No qualifying betting opportunities currently identified."
SELECTION_TEXT = {"H": "Home win", "D": "Draw", "A": "Away win", "OVER": "Over 2.5 goals", "UNDER": "Under 2.5 goals"}
MARKET_TEXT = {"1X2": "Match result", "OU25": "Total goals 2.5"}


def classify_row(r: pd.Series) -> str:
    if r["verdict"] == "value":
        if r.get("confidence") == "high" and (r.get("ev_low") or -1) > 0:
            return "higher_confidence"
        return "potential_value"
    if r["verdict"] == "insufficient_evidence" and (r.get("ev") or -1) > 0:
        return "higher_risk"
    return "no_bet"


def risk_category(r: pd.Series) -> str:
    width = (r["prob_high"] - r["prob_low"]) if pd.notna(r.get("prob_low")) and pd.notna(r.get("prob_high")) else None
    odds = r.get("best_odds") or 0
    if odds >= 3.5 or r.get("confidence") == "low" or (width is not None and width > 0.12):
        return "high"
    if odds <= 2.0 and (width is None or width <= 0.06):
        return "low"
    return "medium"


def stake_range(r: pd.Series, ms: ModelSettings, bankroll: float) -> dict | None:
    """Suggested virtual stake range: flat stake .. quarter-Kelly at the conservative probability, capped."""
    if r["class"] not in ("higher_confidence", "potential_value") or not r.get("best_odds"):
        return None
    odds = float(r["best_odds"])
    cap = ms.staking.max_stake_pct / 100
    flat = ms.staking.flat_stake_pct / 100
    p_low = r["prob_low"] if pd.notna(r.get("prob_low")) else r["prob"]
    kelly_low = max((p_low * odds - 1) / (odds - 1), 0) * ms.staking.kelly_fraction
    kelly_mid = max((r["prob"] * odds - 1) / (odds - 1), 0) * ms.staking.kelly_fraction
    lo, hi = sorted([min(flat, cap), min(max(kelly_low, kelly_mid), cap)])
    return {"min_pct": round(lo * 100, 2), "max_pct": round(hi * 100, 2),
            "min": round(lo * bankroll, 2), "max": round(hi * bankroll, 2),
            "method": f"flat {ms.staking.flat_stake_pct:g}% to {ms.staking.kelly_fraction:g}×Kelly, capped at "
                      f"{ms.staking.max_stake_pct:g}% of bankroll"}


def _reasons(r: pd.Series) -> list[str]:
    d = r["details"] if isinstance(r["details"], dict) else {}
    exp = d.get("explanation", {})
    out = []
    if r.get("fair_prob") and r.get("best_odds"):
        out.append(f"{r['best_bookmaker']} pays {r['best_odds']:.2f}; the sharp consensus ({d.get('reference_bookmaker') or 'market'}) "
                   f"puts the fair price at {1 / r['fair_prob']:.2f} ({r['fair_prob']:.1%}).")
    out += [x for x in d.get("reasons", []) if x]
    if exp.get("expected_goals"):
        xg = exp["expected_goals"]
        out.append(f"Dixon-Coles expects {xg['home']:.2f}–{xg['away']:.2f} goals (second opinion).")
    if exp.get("elo_probs") and r["market"] == "1X2":
        out.append(f"Elo second opinion for this outcome: {exp['elo_probs'].get(r['selection'], float('nan')):.0%}.")
    for side in ("home", "away"):
        f = exp.get(f"form_{side}") or {}
        if f.get("matches"):
            out.append(f"{r[f'{side}_team']} recent league form {f['form']} ({f['points_per_game']:.1f} pts/game).")
    return out


def _uncertainties(r: pd.Series) -> list[str]:
    d = r["details"] if isinstance(r["details"], dict) else {}
    return [*d.get("confidence_notes", []), *d.get("missing_info", [])]


def build_suggestions(preds: pd.DataFrame, ms: ModelSettings | None = None, bankroll: float = 1000.0,
                      now: dt.datetime | None = None) -> pd.DataFrame:
    """Annotate the latest predictions with class, risk, score, stake range, reasons and evidence."""
    ms = ms or load_model_settings()
    now = now or dt.datetime.now(dt.UTC).replace(tzinfo=None)
    if preds is None or preds.empty:
        return pd.DataFrame()
    from sportpred.leagues import league_label

    df = preds.copy()
    df["league_name"] = df["league"].map(league_label)
    df["start_utc"] = [kickoff_utc(d, k) for d, k in zip(df["date"], df["kickoff"], strict=True)]
    df = df[df["start_utc"] > now]
    if df.empty:
        return df
    df["class"] = df.apply(classify_row, axis=1)
    df["risk"] = df.apply(risk_category, axis=1)
    df["model"] = df["details"].map(lambda d: (d or {}).get("model"))
    df["odds_age_h"] = df["odds_collected_at"].map(
        lambda t: (now - pd.Timestamp(t).to_pydatetime()).total_seconds() / 3600 if pd.notna(t) else None)
    ev_cons = df["ev_low"].where(df["ev_low"].notna(), df["ev"] - 0.05).fillna(-1)
    conf_w = df["confidence"].map(CONF_WEIGHT).fillna(0.5)
    fresh_w = df["odds_age_h"].map(lambda h: 1.0 if h is not None and h <= 48 else 0.7)
    ev_info = [evidence_for(m, mk, o) for m, mk, o in zip(df["model"], df["market"], df["best_odds"], strict=True)]
    df["evidence"] = ev_info
    evid_w = [1.0 if e and e["status"] == "historically_validated" else 0.8 if e and e["status"] == "under_evaluation"
              else 0.5 for e in ev_info]
    df["score"] = ev_cons * conf_w * fresh_w * np.array(evid_w)
    df["stake_range"] = [stake_range(r, ms, bankroll) for _, r in df.iterrows()]
    df["reasons"] = [_reasons(r) for _, r in df.iterrows()]
    df["uncertainties"] = [_uncertainties(r) for _, r in df.iterrows()]
    return df


def to_payload(r: pd.Series, tz: str | None = None) -> dict:
    from sportpred.services.users import format_user_time

    def f(x):
        return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)

    return {
        "prediction_id": int(r["id"]), "match_id": int(r["match_id"]), "sport": "football",
        "competition": r.get("league_name") or r["league"], "league": r["league"],
        "event": f"{r['home_team']} v {r['away_team']}", "home_team": r["home_team"], "away_team": r["away_team"],
        "start_utc": r["start_utc"].isoformat(), "start_local": format_user_time(r["start_utc"], tz) if tz else None,
        "market": r["market"], "market_label": MARKET_TEXT.get(r["market"], r["market"]),
        "selection": r["selection"], "selection_label": SELECTION_TEXT.get(r["selection"], r["selection"]),
        "best_odds": f(r["best_odds"]), "bookmaker": r.get("best_bookmaker"),
        "model_prob": f(r["prob"]), "prob_low": f(r.get("prob_low")), "prob_high": f(r.get("prob_high")),
        "implied_prob": f(r.get("implied_prob")), "fair_prob": f(r.get("fair_prob")), "edge": f(r.get("edge")),
        "expected_value": f(r.get("ev")), "ev_low": f(r.get("ev_low")), "margin": f(r.get("margin")),
        "confidence": r.get("confidence"), "class": r["class"], "class_label": CLASS_LABEL[r["class"]],
        "risk": r["risk"], "score": f(r["score"]), "model": r.get("model"), "verdict": r["verdict"],
        "reasons": r["reasons"], "uncertainties": r["uncertainties"], "stake_range": r["stake_range"],
        "evidence": r["evidence"], "odds_collected_at": str(r["odds_collected_at"]) if pd.notna(r.get("odds_collected_at")) else None,
        "odds_age_hours": f(r.get("odds_age_h")), "prediction_created_at": str(r["created_at"]),
    }


SORTS = {"ev": ("ev", False), "confidence": ("conf_rank", True), "probability": ("prob", False),
         "odds": ("best_odds", False), "uncertainty": ("width", True), "score": ("score", False)}


def query_suggestions(df: pd.DataFrame, *, classes: list[str] | None = None, league: str | None = None,
                      market: str | None = None, date_from: str | None = None, date_to: str | None = None,
                      min_odds: float | None = None, min_ev: float | None = None, confidence: str | None = None,
                      risk: str | None = None, sort: str = "score", limit: int = 100) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    d = df.copy()
    d = d[d["class"].isin(classes or ["higher_confidence", "potential_value", "higher_risk"])]
    if league:
        d = d[d["league"] == league]
    if market:
        d = d[d["market"] == market]
    if date_from:
        d = d[d["start_utc"] >= pd.Timestamp(date_from)]
    if date_to:
        d = d[d["start_utc"] < pd.Timestamp(date_to) + pd.Timedelta(days=1)]
    if min_odds is not None:
        d = d[d["best_odds"] >= min_odds]
    if min_ev is not None:
        d = d[d["ev"] >= min_ev]
    if confidence:
        order = {"low": 0, "medium": 1, "high": 2}
        d = d[d["confidence"].map(order).fillna(-1) >= order[confidence]]
    if risk:
        d = d[d["risk"] == risk]
    d["conf_rank"] = d["confidence"].map({"high": 0, "medium": 1, "low": 2}).fillna(3)
    d["width"] = (d["prob_high"] - d["prob_low"]).fillna(1)
    col, asc = SORTS.get(sort, SORTS["score"])
    d["class_rank"] = d["class"].map(CLASS_ORDER)
    d = d.sort_values(["class_rank", col] if sort == "score" else [col], ascending=[True, asc] if sort == "score" else [asc])
    return d.head(limit)
