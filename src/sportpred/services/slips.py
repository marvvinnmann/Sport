"""Test My Picks: simulated slips with frozen snapshots, and My Picks statistics.

The server — not the app — copies odds, probability, EV and the full prediction details from the
``predictions`` table into the slip at the moment it is saved. Later model runs or odds changes never
alter a saved slip.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sportpred.db import Match, Prediction, Slip, SlipLeg, User, utcnow
from sportpred.leagues import league_label
from sportpred.services.users import kickoff_utc, user_settings

MARKET_OF_PREDICTION = {"1X2": "1X2", "OU25": "OU"}
LINE_OF_PREDICTION = {"1X2": 0.0, "OU25": 2.5}
SELECTION_LABELS = {"H": "Home win", "D": "Draw", "A": "Away win", "OVER": "Over", "UNDER": "Under",
                    "HOME": "Home", "AWAY": "Away", "1X": "Home or draw", "X2": "Draw or away", "12": "Home or away",
                    "YES": "Yes", "NO": "No"}
LIVE_WINDOW = dt.timedelta(hours=2)
MAX_LEGS = 6


class SlipError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def selection_label(market: str, selection: str, line: float) -> str:
    base = SELECTION_LABELS.get(selection, selection)
    if market in ("OU", "OU25"):
        return f"{base} {line:g} goals"
    if market == "AH":
        return f"{base} {line:+g}"
    return base


def _stake_today(session: Session, user_id: int, since: dt.datetime) -> float:
    return float(session.execute(
        select(func.coalesce(func.sum(Slip.stake), 0.0)).where(
            Slip.user_id == user_id, Slip.created_at >= since, Slip.status != "cancelled")
    ).scalar_one())


def create_slip(session: Session, user: User, prediction_ids: list[int], stake: float, source: str = "custom",
                now: dt.datetime | None = None) -> Slip:
    now = now or utcnow()
    if not prediction_ids:
        raise SlipError("Add at least one selection.")
    if len(prediction_ids) > MAX_LEGS:
        raise SlipError(f"A multiple can have at most {MAX_LEGS} selections.")
    if len(set(prediction_ids)) != len(prediction_ids):
        raise SlipError("The same selection is on the slip twice.")
    try:
        stake = float(stake)
    except (TypeError, ValueError) as exc:
        raise SlipError("Stake must be a number.") from exc
    if not (0 < stake <= 1e7):
        raise SlipError("Stake must be positive.")
    _check_limits(session, user, stake, now)

    preds, matches = [], []
    for pid in prediction_ids:
        p = session.get(Prediction, int(pid))
        if p is None:
            raise SlipError(f"Prediction {pid} not found.", 404)
        m = session.get(Match, p.match_id)
        if p.best_odds is None or p.best_odds <= 1:
            raise SlipError(f"No bookmaker odds for {m.home_team} v {m.away_team} ({p.market} {p.selection}).")
        start = kickoff_utc(m.date, m.kickoff)
        if m.status != "scheduled" or start <= now:
            raise SlipError(f"{m.home_team} v {m.away_team} has already started or is not scheduled.")
        preds.append(p)
        matches.append(m)
    if len({m.id for m in matches}) != len(matches):
        raise SlipError("Two selections from the same match are correlated (bookmakers do not allow combining "
                        "them as if independent). Put them on separate slips.")

    odds = [p.best_odds for p in preds]
    probs = [p.prob for p in preds]
    combined_odds = float(np.prod(odds))
    combined_prob = float(np.prod(probs)) if all(x is not None for x in probs) else None
    starts = [kickoff_utc(m.date, m.kickoff) for m in matches]
    slip = Slip(
        public_id=str(uuid.uuid4()), user_id=user.id, created_at=now,
        kind="single" if len(preds) == 1 else "multiple", source=(source or "custom")[:60], stake=round(stake, 2),
        combined_odds=round(combined_odds, 4), combined_prob=combined_prob,
        expected_value=(combined_prob * combined_odds - 1) if combined_prob is not None else None,
        potential_return=round(stake * combined_odds, 2), first_event_start=min(starts), last_event_start=max(starts),
        status="open",
        note=("Combined probability assumes the selections are independent (different matches)."
              if len(preds) > 1 else None),
    )
    session.add(slip)
    session.flush()
    for p, m, start in zip(preds, matches, starts, strict=True):
        details = p.details if isinstance(p.details, dict) else {}
        session.add(SlipLeg(
            slip_id=slip.id, match_id=m.id, prediction_id=p.id, market=MARKET_OF_PREDICTION.get(p.market, p.market),
            selection=p.selection, line=LINE_OF_PREDICTION.get(p.market, 0.0), odds_taken=p.best_odds,
            bookmaker=p.best_bookmaker, model_prob=p.prob, implied_prob=p.implied_prob, fair_prob=p.fair_prob,
            expected_value=p.ev, confidence=p.confidence, verdict=p.verdict, model_name=details.get("model"),
            prediction_run_id=p.run_id, odds_collected_at=p.odds_collected_at, event_start=start,
            snapshot={
                "saved_at": now.isoformat(), "prediction_created_at": p.created_at.isoformat() if p.created_at else None,
                "match": {"league": m.league, "league_name": league_label(m.league), "home": m.home_team,
                          "away": m.away_team, "date": str(m.date), "kickoff_uk": m.kickoff},
                "prediction": {"prob": p.prob, "prob_low": p.prob_low, "prob_high": p.prob_high, "ev": p.ev,
                               "ev_low": p.ev_low, "edge": p.edge, "margin": p.margin, "verdict": p.verdict,
                               "confidence": p.confidence, "best_odds": p.best_odds, "bookmaker": p.best_bookmaker},
                "reasons": details.get("reasons", []), "confidence_notes": details.get("confidence_notes", []),
                "missing_info": details.get("missing_info", []), "bookmaker_prices": details.get("bookmaker_prices", {}),
            },
        ))
    session.flush()
    return slip


def _check_limits(session: Session, user: User, stake: float, now: dt.datetime) -> None:
    from zoneinfo import ZoneInfo

    lim = user_settings(user)["limits"]
    local_now = now.replace(tzinfo=dt.UTC).astimezone(ZoneInfo(user.timezone or "Europe/London"))

    def utc(local: dt.datetime) -> dt.datetime:
        return local.astimezone(dt.UTC).replace(tzinfo=None)

    if lim.get("daily_stake"):
        day_start = utc(local_now.replace(hour=0, minute=0, second=0, microsecond=0))
        if _stake_today(session, user.id, day_start) + stake > float(lim["daily_stake"]):
            raise SlipError(f"Your daily virtual stake limit ({lim['daily_stake']:g}) would be exceeded.", 409)
    if lim.get("monthly_stake"):
        month_start = utc(local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
        if _stake_today(session, user.id, month_start) + stake > float(lim["monthly_stake"]):
            raise SlipError(f"Your monthly virtual stake limit ({lim['monthly_stake']:g}) would be exceeded.", 409)
    if lim.get("max_open_slips"):
        n_open = session.execute(select(func.count()).select_from(Slip).where(
            Slip.user_id == user.id, Slip.status == "open")).scalar_one()
        if n_open >= int(lim["max_open_slips"]):
            raise SlipError(f"You reached your limit of {lim['max_open_slips']} open slips.", 409)


def cancel_slip(session: Session, user: User, public_id: str, now: dt.datetime | None = None) -> Slip:
    now = now or utcnow()
    slip = get_owned_slip(session, user, public_id)
    if slip.status != "open":
        raise SlipError("Only open slips can be cancelled.", 409)
    if slip.first_event_start <= now:
        raise SlipError("An event on this slip has already started; it can no longer be cancelled.", 409)
    slip.status, slip.settled_at, slip.pnl, slip.returns = "cancelled", now, 0.0, slip.stake
    return slip


def get_owned_slip(session: Session, user: User, public_id: str) -> Slip:
    slip = session.execute(select(Slip).where(Slip.public_id == public_id)).scalar_one_or_none()
    if slip is None or slip.user_id != user.id:  # same message: do not reveal other users' slips
        raise SlipError("Slip not found.", 404)
    return slip


def display_group(slip: Slip, legs: list[SlipLeg], now: dt.datetime) -> str:
    """upcoming | live | awaiting | won | lost | void | cancelled (for the My Picks tabs)."""
    if slip.status in ("won", "half_won"):
        return "won"
    if slip.status in ("lost", "half_lost"):
        return "lost"
    if slip.status in ("void", "cancelled"):
        return slip.status
    pending = [leg for leg in legs if leg.result == "pending"]
    if any(leg.event_start <= now < leg.event_start + LIVE_WINDOW for leg in pending):
        return "live"
    if all(leg.event_start > now for leg in pending):
        return "upcoming"
    return "awaiting"


def slip_to_dict(session: Session, slip: Slip, now: dt.datetime | None = None, with_history: bool = False) -> dict:
    now = now or utcnow()
    legs = session.execute(select(SlipLeg).where(SlipLeg.slip_id == slip.id).order_by(SlipLeg.event_start)).scalars().all()
    out = {
        "id": slip.public_id, "kind": slip.kind, "source": slip.source, "created_at": slip.created_at.isoformat(),
        "stake": slip.stake, "combined_odds": slip.combined_odds, "combined_prob": slip.combined_prob,
        "expected_value": slip.expected_value, "potential_return": slip.potential_return,
        "potential_profit": round(slip.potential_return - slip.stake, 2), "status": slip.status,
        "group": display_group(slip, legs, now), "returns": slip.returns, "pnl": slip.pnl,
        "settled_at": slip.settled_at.isoformat() if slip.settled_at else None,
        "first_event_start": slip.first_event_start.isoformat(), "note": slip.note,
        "legs": [{
            "id": leg.id, "match_id": leg.match_id, "sport": "football",
            "league": leg.snapshot.get("match", {}).get("league"),
            "competition": leg.snapshot.get("match", {}).get("league_name"),
            "event": f"{leg.snapshot.get('match', {}).get('home')} v {leg.snapshot.get('match', {}).get('away')}",
            "event_start": leg.event_start.isoformat(), "market": leg.market, "selection": leg.selection,
            "selection_label": selection_label(leg.market, leg.selection, leg.line), "line": leg.line,
            "odds_taken": leg.odds_taken, "bookmaker": leg.bookmaker, "model_prob": leg.model_prob,
            "implied_prob": leg.implied_prob, "fair_prob": leg.fair_prob, "expected_value": leg.expected_value,
            "confidence": leg.confidence, "verdict": leg.verdict, "model": leg.model_name, "result": leg.result,
            "final_score": leg.final_score, "settlement_note": leg.settlement_note,
            "settled_at": leg.settled_at.isoformat() if leg.settled_at else None,
            "odds_collected_at": leg.odds_collected_at.isoformat() if leg.odds_collected_at else None,
            **({"snapshot": leg.snapshot} if with_history else {}),
        } for leg in legs],
    }
    if with_history:
        events = [{"at": slip.created_at.isoformat(), "event": "Saved to My Picks",
                   "detail": f"stake {slip.stake:g} at combined odds {slip.combined_odds:.2f}"}]
        for leg in legs:
            events.append({"at": leg.event_start.isoformat(), "event": "Scheduled kick-off",
                           "detail": out["legs"][legs.index(leg)]["event"]})
            if leg.settled_at:
                events.append({"at": leg.settled_at.isoformat(), "event": f"Selection {leg.result.replace('_', ' ')}",
                               "detail": leg.settlement_note or ""})
        if slip.settled_at:
            events.append({"at": slip.settled_at.isoformat(), "event": f"Slip {slip.status.replace('_', ' ')}",
                           "detail": f"returns {slip.returns:g}, profit {slip.pnl:+g}"})
        out["history"] = sorted(events, key=lambda e: e["at"])
    return out


def list_slips(session: Session, user: User, group: str | None = None, now: dt.datetime | None = None) -> list[dict]:
    now = now or utcnow()
    slips = session.execute(select(Slip).where(Slip.user_id == user.id).order_by(Slip.first_event_start.desc())).scalars().all()
    rows = [slip_to_dict(session, s, now) for s in slips]
    return [r for r in rows if group is None or r["group"] == group]


def user_performance(session: Session, user: User) -> dict:
    """Statistics over the user's SETTLED simulated slips (cancelled excluded)."""
    slips = session.execute(select(Slip).where(
        Slip.user_id == user.id, Slip.status.in_(["won", "lost", "void", "half_won", "half_lost"]))
        .order_by(Slip.settled_at)).scalars().all()
    n_open = session.execute(select(func.count()).select_from(Slip).where(
        Slip.user_id == user.id, Slip.status == "open")).scalar_one()
    if not slips:
        return {"settled": 0, "open": n_open, "message": "No settled picks yet."}
    stakes = sum(s.stake for s in slips)
    returns = sum(s.returns or 0 for s in slips)
    pnl = returns - stakes
    wins = sum(1 for s in slips if s.status in ("won", "half_won"))
    losses = sum(1 for s in slips if s.status in ("lost", "half_lost"))
    groups: dict[str, dict] = {k: defaultdict(lambda: {"n": 0, "stake": 0.0, "pnl": 0.0, "wins": 0})
                               for k in ("sport", "league", "market", "strategy", "month")}
    curve, running = [], 0.0
    for s in slips:
        legs = session.execute(select(SlipLeg).where(SlipLeg.slip_id == s.id)).scalars().all()
        keys = {
            "sport": "football",
            "league": legs[0].snapshot.get("match", {}).get("league_name", "?") if s.kind == "single" else "Multiples",
            "market": legs[0].market if s.kind == "single" else "Multiple",
            "strategy": s.source, "month": s.settled_at.strftime("%Y-%m"),
        }
        for dim, key in keys.items():
            g = groups[dim][key]
            g["n"] += 1
            g["stake"] += s.stake
            g["pnl"] += s.pnl or 0
            g["wins"] += s.status in ("won", "half_won")
        running += s.pnl or 0
        curve.append({"at": s.settled_at.isoformat(), "cumulative_pnl": round(running, 2)})
    breakdown = {dim: [{"key": k, "bets": v["n"], "stake": round(v["stake"], 2), "pnl": round(v["pnl"], 2),
                        "yield": v["pnl"] / v["stake"] if v["stake"] else None,
                        "win_rate": v["wins"] / v["n"] if v["n"] else None}
                       for k, v in sorted(g.items())] for dim, g in groups.items()}
    bankroll = float(user_settings(user)["bankroll"])
    return {
        "settled": len(slips), "open": n_open, "won": wins, "lost": losses,
        "void": sum(1 for s in slips if s.status == "void"),
        "win_rate": wins / max(wins + losses, 1), "total_stake": round(stakes, 2), "total_returns": round(returns, 2),
        "net_pnl": round(pnl, 2), "yield": pnl / stakes if stakes else None, "roi_on_bankroll": pnl / bankroll,
        "average_odds": float(np.mean([s.combined_odds for s in slips])),
        "breakdown": breakdown, "curve": curve,
        "note": "Yield = profit ÷ total virtual stakes. ROI = profit ÷ your virtual bankroll setting.",
    }
