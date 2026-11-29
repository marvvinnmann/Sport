"""Result verification and settlement of simulated slips.

Verified results only
---------------------
A leg is settled only from a match whose status is ``finished`` — set exclusively by the provider's
*results* files (football-data.co.uk season CSVs), never by fixtures or odds feeds. Anything else
keeps the leg ``pending`` ("awaiting result").

Postponed / abandoned / cancelled events
----------------------------------------
* rescheduled (a new fixture row for the same teams exists): if the new kick-off is within 72 hours of
  the original, the leg follows the rescheduled match; otherwise it is void.
* no result 72 hours after the scheduled kick-off and no replacement fixture: void.
These follow the common bookmaker convention; real bookmakers' rules differ in detail.

Market rules (decimal odds)
---------------------------
1X2 H/D/A · DC 1X/X2/12 · OU OVER/UNDER any line (whole lines can push = void; quarter lines are split
into two half-stakes) · AH HOME/AWAY with the line stated for the selected side (quarter lines split)
· BTTS YES/NO.
"""

from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from sportpred.db import Match, Slip, SlipLeg, utcnow

log = logging.getLogger(__name__)

VOID_AFTER = dt.timedelta(hours=72)
RESULTS = ("won", "lost", "void", "half_won", "half_lost")


class SettlementError(ValueError):
    pass


# ----------------------------------------------------------------------------- pure market rules

def _single_line(value: float) -> str:
    """value > 0 won, < 0 lost, == 0 void (push)."""
    if abs(value) < 1e-9:
        return "void"
    return "won" if value > 0 else "lost"


def _combine_halves(a: str, b: str) -> str:
    pair = sorted([a, b])
    if pair == ["won", "won"]:
        return "won"
    if pair == ["lost", "lost"]:
        return "lost"
    if pair == ["void", "void"]:
        return "void"
    if pair == ["void", "won"]:
        return "half_won"
    if pair == ["lost", "void"]:
        return "half_lost"
    # won + lost cannot happen for adjacent quarter lines
    raise SettlementError(f"impossible split result {pair}")


def _is_quarter(line: float) -> bool:
    return abs((abs(line) * 4) % 2 - 1) < 1e-9  # .25 or .75


def settle_market(market: str, selection: str, line: float, home_goals: int, away_goals: int) -> str:
    """Outcome of one selection given the final score. Raises SettlementError for unknown markets."""
    h, a = int(home_goals), int(away_goals)
    market, selection = market.upper(), selection.upper()
    if market == "1X2":
        res = "H" if h > a else ("D" if h == a else "A")
        if selection not in ("H", "D", "A"):
            raise SettlementError(f"bad 1X2 selection {selection}")
        return "won" if selection == res else "lost"
    if market == "DC":
        res = "H" if h > a else ("D" if h == a else "A")
        allowed = {"1X": {"H", "D"}, "X2": {"D", "A"}, "12": {"H", "A"}}.get(selection)
        if allowed is None:
            raise SettlementError(f"bad double-chance selection {selection}")
        return "won" if res in allowed else "lost"
    if market == "BTTS":
        both = h > 0 and a > 0
        if selection not in ("YES", "NO"):
            raise SettlementError(f"bad BTTS selection {selection}")
        return "won" if both == (selection == "YES") else "lost"
    if market in ("OU", "OU25"):
        total = h + a
        sign = 1 if selection == "OVER" else -1 if selection == "UNDER" else None
        if sign is None:
            raise SettlementError(f"bad over/under selection {selection}")
        if _is_quarter(line):
            return _combine_halves(_single_line(sign * (total - (line - 0.25))),
                                   _single_line(sign * (total - (line + 0.25))))
        return _single_line(sign * (total - line))
    if market == "AH":
        if selection == "HOME":
            margin = h - a
        elif selection == "AWAY":
            margin = a - h
        else:
            raise SettlementError(f"bad Asian handicap selection {selection}")
        if _is_quarter(line):
            return _combine_halves(_single_line(margin + line - 0.25), _single_line(margin + line + 0.25))
        return _single_line(margin + line)
    raise SettlementError(f"no settlement rule for market {market}")


def leg_multiplier(result: str, odds: float) -> float:
    """Money returned per unit staked on one leg."""
    return {"won": odds, "half_won": (odds + 1) / 2, "void": 1.0, "half_lost": 0.5, "lost": 0.0}[result]


def slip_outcome(stake: float, legs: list[tuple[str, float]]) -> tuple[str, float, float]:
    """(status, returns, pnl) for a fully settled slip. ``legs`` = [(result, odds_taken)]."""
    mult = 1.0
    for result, odds in legs:
        mult *= leg_multiplier(result, odds)
    returns = round(stake * mult, 2)
    pnl = round(returns - stake, 2)
    results = [r for r, _ in legs]
    if all(r == "void" for r in results):
        status = "void"
    elif "lost" in results:
        status = "lost"
    elif len(legs) == 1 and results[0] in ("half_won", "half_lost"):
        status = results[0]
    elif pnl > 0:
        status = "won"
    elif pnl < 0:
        status = "half_lost" if "half_lost" in results else "lost"
    else:
        status = "void"
    return status, returns, pnl


# ----------------------------------------------------------------------------- database settlement

def _replacement(session: Session, m: Match) -> Match | None:
    """A later row for the same fixture (rescheduled), if the provider has one."""
    rows = session.execute(
        select(Match).where(Match.league == m.league, Match.home_team == m.home_team,
                            Match.away_team == m.away_team, Match.id != m.id,
                            Match.date >= m.date, Match.date <= m.date + dt.timedelta(days=60))
        .order_by(Match.date)
    ).scalars().all()
    return rows[0] if rows else None


def resolve_leg(session: Session, leg: SlipLeg, now: dt.datetime | None = None) -> tuple[str, str | None, str | None]:
    """Return (result, note, final_score) for a leg; result 'pending' when not yet verifiable."""
    from sportpred.services.users import kickoff_utc

    now = now or utcnow()
    m = session.get(Match, leg.match_id)
    if m is None:
        return "void", "event no longer exists in the data provider", None
    target = m
    if m.status in ("superseded", "stale"):
        rep = _replacement(session, m)
        if rep is not None:
            new_start = kickoff_utc(rep.date, rep.kickoff)
            if new_start - leg.event_start <= VOID_AFTER:
                target = rep
            else:
                return "void", (f"event rescheduled to {rep.date} — more than 72 h after the original kick-off, "
                                "so the selection is void"), None
        elif now - leg.event_start > VOID_AFTER:
            return "void", "event postponed, abandoned or cancelled — no result within 72 h, so the selection is void", None
    if target.status == "finished" and target.fthg is not None and target.ftag is not None:
        result = settle_market(leg.market, leg.selection, leg.line, target.fthg, target.ftag)
        score = f"{target.fthg}-{target.ftag}"
        note = f"verified final score {score} ({target.source})"
        if target.id != m.id:
            note += f"; played on rescheduled date {target.date}"
        return result, note, score
    if now - leg.event_start > VOID_AFTER and target.status not in ("finished",):
        return "void", "no verified result within 72 h of kick-off — selection void", None
    return "pending", None, None


def settle_open_slips(session: Session, now: dt.datetime | None = None) -> dict:
    """Settle every leg that can be verified; finish slips whose legs are all settled.

    Creates notifications (results / settled / data changes). Returns counts."""
    from sportpred.services.notifications import notify_leg_settled, notify_postponed, notify_slip_settled

    now = now or utcnow()
    counts = {"legs_settled": 0, "slips_settled": 0, "still_awaiting": 0}
    slips = session.execute(select(Slip).where(Slip.status == "open")).scalars().all()
    for slip in slips:
        legs = session.execute(select(SlipLeg).where(SlipLeg.slip_id == slip.id)).scalars().all()
        for leg in legs:
            if leg.result != "pending":
                continue
            m = session.get(Match, leg.match_id)
            if m is not None and m.status in ("superseded", "stale"):
                notify_postponed(session, slip, leg, m)
            result, note, score = resolve_leg(session, leg, now)
            if result == "pending":
                if now > leg.event_start:
                    counts["still_awaiting"] += 1
                continue
            leg.result, leg.settlement_note, leg.final_score, leg.settled_at = result, note, score, now
            counts["legs_settled"] += 1
            if slip.kind == "multiple":
                notify_leg_settled(session, slip, leg)
        if all(leg.result != "pending" for leg in legs):
            status, returns, pnl = slip_outcome(slip.stake, [(leg.result, leg.odds_taken) for leg in legs])
            slip.status, slip.returns, slip.pnl, slip.settled_at = status, returns, pnl, now
            counts["slips_settled"] += 1
            notify_slip_settled(session, slip, legs)
    return counts
