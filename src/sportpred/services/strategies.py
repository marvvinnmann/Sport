"""BETTING STRATEGIES: explain which approaches the current evidence supports, with today's qualifying picks.

Every strategy states why it is (or is not) recommended, which picks qualify, the combined probability,
odds, expected value, potential return and loss for a stake, its historical record, risks and assumptions.
Probability of winning and expected profitability are always shown separately.
"""

from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from sportpred.config import ModelSettings, load_model_settings
from sportpred.services.evidence import STATUS_LABEL, prospective_status, strategy_evidence

VALUE_CLASSES = ("higher_confidence", "potential_value")


def _pick_brief(r: pd.Series) -> dict:
    return {"prediction_id": int(r["id"]), "event": f"{r['home_team']} v {r['away_team']}", "league": r["league"],
            "market": r["market"], "selection": r["selection"], "odds": float(r["best_odds"]),
            "prob": float(r["prob"]), "ev": float(r["ev"]), "start_utc": r["start_utc"].isoformat(),
            "class": r["class"], "risk": r["risk"]}


def _combo(legs: pd.DataFrame, stake: float) -> dict:
    odds = float(np.prod(legs["best_odds"]))
    prob = float(np.prod(legs["prob"]))
    return {"legs": [_pick_brief(r) for _, r in legs.iterrows()], "combined_odds": round(odds, 3),
            "combined_prob": prob, "expected_value": prob * odds - 1, "stake": stake,
            "potential_return": round(stake * odds, 2), "potential_profit": round(stake * (odds - 1), 2),
            "potential_loss": stake, "prediction_ids": [int(x) for x in legs["id"]]}


def _paper_record(session: Session | None) -> dict:
    """Forward (prospective) record of the system's automatic paper bets."""
    if session is None:
        return {"settled": 0}
    from sportpred.services.paper import paper_bets_frame

    pb = paper_bets_frame(session.bind)
    done = pb[pb["status"].isin(["won", "lost"])] if not pb.empty else pb
    if done.empty:
        return {"settled": 0, "status": "under_evaluation", "status_label": STATUS_LABEL["under_evaluation"]}
    clv = float(done["clv"].mean()) if done["clv"].notna().any() else None
    st = prospective_status(len(done), clv)
    return {"settled": int(len(done)), "profit_units": float(done["pnl"].sum()),
            "yield": float(done["pnl"].sum() / done["stake"].sum()), "avg_clv": clv, "status": st,
            "status_label": STATUS_LABEL[st]}


def recommend_strategies(sugg: pd.DataFrame, session: Session | None = None, ms: ModelSettings | None = None,
                         stake: float = 10.0, bankroll: float = 1000.0) -> list[dict]:
    ms = ms or load_model_settings()
    value = sugg[sugg["class"].isin(VALUE_CLASSES)] if sugg is not None and not sugg.empty else pd.DataFrame()
    paper = _paper_record(session)
    out = []

    # A + D. single value bets
    ev1 = strategy_evidence("value_singles_1x2")
    singles = value.sort_values("score", ascending=False) if not value.empty else value
    out.append({
        "key": "value_singles", "name": "Value singles",
        "recommended": bool(len(singles)),
        "why": ("Back individual selections where a bookmaker pays more than the sharp market consensus. This is "
                "the only approach whose out-of-sample record shows positive closing line value."),
        "qualifying": [_pick_brief(r) for _, r in singles.iterrows()],
        "summary": _singles_summary(singles, stake),
        "historical": ev1, "paper_trading": paper,
        "risks": ["Most single value bets still lose (hit rate around 38% at average odds ~3.0).",
                  "Prices can move or disappear before you act; bookmakers limit accounts that win."],
        "assumptions": ["Odds are the snapshot stored with the prediction.", "Flat stakes; no compounding."],
    })

    # C. low-variance singles
    ev_lv = strategy_evidence("low_variance_singles")
    lv = singles[(singles["best_odds"] <= 2.5) & (singles["risk"] != "high")] if not singles.empty else singles
    out.append({
        "key": "low_variance", "name": "Low-variance singles",
        "recommended": bool(len(lv)),
        "why": "Only value singles at odds up to 2.50: fewer and shorter losing runs, smaller swings in the bankroll.",
        "qualifying": [_pick_brief(r) for _, r in lv.iterrows()], "summary": _singles_summary(lv, stake),
        "historical": ev_lv, "paper_trading": None,
        "risks": ["Fewer opportunities.", "Short odds still lose often (hit rate around 56%)."],
        "assumptions": ["Same selection rule as value singles, restricted to odds ≤ 2.50."],
    })

    # B. multiples (doubles) from different matches
    ev_d = strategy_evidence("value_doubles")
    combos = []
    if len(singles) >= 2:
        top = singles.head(6)
        for a, b in itertools.combinations(range(len(top)), 2):
            legs = top.iloc[[a, b]]
            if legs["match_id"].nunique() < 2:
                continue  # same match: correlated, never combined
            combos.append(_combo(legs, stake))
        combos.sort(key=lambda c: c["expected_value"], reverse=True)
    out.append({
        "key": "value_doubles", "name": "Value doubles (multiples)",
        "recommended": False,
        "why": ("Combining two value singles multiplies both the edge and the variance. Historically about 84% of "
                "such doubles lost, so they suit only very small stakes."),
        "qualifying": [], "combinations": combos[:5],
        "historical": ev_d, "paper_trading": None,
        "risks": ["Probability of winning drops sharply (two 40% picks ≈ 16% together).",
                  "Long losing runs are normal; a few big wins carry the whole result.",
                  "Bookmakers often restrict multiples containing value prices."],
        "assumptions": ["Legs come from different matches and are treated as independent; selections from the same "
                        "match are never combined because their outcomes are correlated.",
                        "Combined probability = product of the legs' probabilities."],
    })

    # model-only (shown as NOT recommended, with evidence)
    out.append({
        "key": "model_only", "name": "Betting the model's own opinion",
        "recommended": False,
        "why": ("Backing Dixon-Coles or Elo probabilities without anchoring to the market lost money out-of-sample "
                "(about −6% yield over ~39,000 bets). Shown so you can see why the app does not do it."),
        "qualifying": [], "historical": strategy_evidence("model_only_value"), "paper_trading": None,
        "risks": ["The models lack injury, line-up and transfer information that the market has."],
        "assumptions": [],
    })

    # F. bankroll management (always shown)
    s = ms.staking
    out.append({
        "key": "bankroll", "name": "Bankroll management", "recommended": True,
        "why": "Stake sizing decides how painful the inevitable losing runs are.",
        "options": [
            {"method": "Flat stakes", "detail": f"{s.flat_stake_pct:g}% of the starting bankroll per pick "
             f"({bankroll * s.flat_stake_pct / 100:.2f} on {bankroll:g})."},
            {"method": "Fractional Kelly", "detail": f"{s.kelly_fraction:g}× Kelly, never more than {s.max_stake_pct:g}% "
             "per pick. Full Kelly is not offered."},
            {"method": "Conservative %", "detail": "0.5% of the current bankroll per pick."},
        ],
        "limits": {"per_pick_pct": s.max_stake_pct, "per_event_pct": s.max_event_exposure_pct,
                   "per_day_pct": s.max_daily_exposure_pct, "per_competition_pct": s.max_competition_exposure_pct},
        "evidence": ("Simulated on 2,382 historical value bets: flat 1% stakes had a median worst drawdown of 37%; "
                     "quarter Kelly with caps 30%; uncapped half Kelly 54%."),
        "risks": ["Positive expected value does not prevent losing streaks (16 losses in a row happened historically)."],
        "assumptions": [],
    })

    # E. sport/league specific
    out.append({
        "key": "by_league", "name": "Where it has worked (by league)", "recommended": True,
        "why": ("Opportunities and historical closing line value differ by competition: second tiers and smaller "
                "leagues show more price differences than the Premier League."),
        "leagues": _league_evidence(), "qualifying": [], "historical": None, "paper_trading": None,
        "risks": ["Per-league figures are small samples and not corrected for testing 20 leagues."],
        "assumptions": ["Football only: other sports are not connected yet."],
    })
    for st in out:
        if st.get("historical"):
            st["status"] = st["historical"]["status"]
            st["status_label"] = st["historical"]["status_label"]
        else:
            st.setdefault("status", "untested" if st["key"] not in ("bankroll", "by_league") else None)
            st.setdefault("status_label", STATUS_LABEL.get(st["status"]) if st["status"] else None)
    return out


def _singles_summary(df: pd.DataFrame, stake: float) -> dict | None:
    if df is None or df.empty:
        return None
    return {"count": int(len(df)), "avg_odds": float(df["best_odds"].mean()), "avg_prob": float(df["prob"].mean()),
            "avg_ev": float(df["ev"].mean()), "total_stake": stake * len(df),
            "expected_profit": float((df["ev"] * stake).sum()),
            "max_loss": stake * len(df), "max_return": float((df["best_odds"] * stake).sum()),
            "chance_all_lose": float(np.prod(1 - df["prob"]))}


def _league_evidence() -> list[dict]:
    from sportpred.config import PROJECT_ROOT

    p = PROJECT_ROOT / "reports" / "market_consensus_by_league.csv"
    if not p.exists():
        return []
    t = pd.read_csv(p).sort_values("1X2_clv", ascending=False)
    return [{"league": r["league"], "name": r["name"], "bets": int(r["1X2_bets"]), "avg_clv": float(r["1X2_clv"]),
             "clv_ci_low": float(r["1X2_clv_lo"]), "margin": float(r["margin_1x2"])} for _, r in t.iterrows()]
