"""REST API for the Android app (installable web app). Mounted at /api/v1.

Public: health-style data (sports, fixtures, suggestions, strategies, model performance, reports).
Login required: everything personal (slips, my picks, performance, notifications, settings, push).
All personal queries are filtered by the logged-in user — one user can never read another user's data.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterator

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from sportpred import auth
from sportpred.config import get_settings, load_model_settings
from sportpred.db import DataUpdate, Match, Notification, Slip, User, init_db, utcnow
from sportpred.leagues import LEAGUES, league_label

router = APIRouter(prefix="/api/v1", tags=["android app"])


# ----------------------------------------------------------------------------- plumbing

def db() -> Iterator[Session]:
    engine = init_db()
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def current_user(authorization: str | None = Header(None), session: Session = Depends(db)) -> User:
    try:
        return auth.user_for_token(session, _bearer(authorization))
    except auth.AuthError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def optional_user(authorization: str | None = Header(None), session: Session = Depends(db)) -> User | None:
    token = _bearer(authorization)
    if not token:
        return None
    try:
        return auth.user_for_token(session, token)
    except auth.AuthError:
        return None


def clean(obj):
    if isinstance(obj, dict):
        return {k: clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return None if not math.isfinite(float(obj)) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, dt.datetime, dt.date)):
        return obj.isoformat()
    if obj is pd.NaT:
        return None
    return obj


def _user_tz(user: User | None) -> str:
    return user.timezone if user else "Europe/London"


def _suggestions_frame(session: Session, user: User | None):
    from sportpred.services.predictions import latest_predictions
    from sportpred.services.suggestions import build_suggestions
    from sportpred.services.users import user_settings

    bankroll = float(user_settings(user)["bankroll"]) if user else 1000.0
    return build_suggestions(latest_predictions(session.bind), bankroll=bankroll)


# ----------------------------------------------------------------------------- auth & account

class Credentials(BaseModel):
    username: str
    password: str
    device: str | None = None
    timezone: str | None = None


@router.post("/auth/register")
def register(body: Credentials, session: Session = Depends(db)) -> dict:
    from sportpred.services.users import valid_timezone

    try:
        tz = valid_timezone(body.timezone) if body.timezone else "Europe/London"
        user = auth.register(session, body.username, body.password, timezone=tz)
        token = auth.issue_token(session, user, body.device)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"token": token, "username": user.username}


@router.post("/auth/login")
def login(body: Credentials, session: Session = Depends(db)) -> dict:
    try:
        user, token = auth.login(session, body.username, body.password, body.device)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return {"token": token, "username": user.username}


@router.post("/auth/logout")
def logout(authorization: str | None = Header(None), session: Session = Depends(db)) -> dict:
    token = _bearer(authorization)
    if token:
        auth.revoke_token(session, token)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    from sportpred.services.users import user_settings

    return {"username": user.username, "timezone": user.timezone, "settings": user_settings(user),
            "created_at": user.created_at.isoformat()}


class SettingsIn(BaseModel):
    timezone: str | None = None
    settings: dict | None = None


@router.patch("/me")
def update_me(body: SettingsIn, user: User = Depends(current_user)) -> dict:
    from sportpred.services.users import update_user_settings, user_settings, valid_timezone

    try:
        if body.timezone:
            user.timezone = valid_timezone(body.timezone)
        if body.settings:
            update_user_settings(user, body.settings)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"username": user.username, "timezone": user.timezone, "settings": user_settings(user)}


@router.get("/me/export")
def export_my_data(user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    """Everything stored about the user (data portability)."""
    from sportpred.db import PushSubscription
    from sportpred.services.notifications import inbox
    from sportpred.services.slips import list_slips
    from sportpred.services.users import user_settings

    devices = session.execute(select(PushSubscription).where(PushSubscription.user_id == user.id)).scalars().all()
    return clean({"account": {"username": user.username, "created_at": user.created_at, "timezone": user.timezone,
                              "settings": user_settings(user)},
                  "picks": list_slips(session, user), "notifications": inbox(session, user, limit=10000),
                  "push_devices": [{"user_agent": d.user_agent, "created_at": d.created_at} for d in devices]})


class DeleteIn(BaseModel):
    password: str


@router.delete("/me")
def delete_me(body: DeleteIn, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    """Permanently delete the account and all personal data (picks, notifications, devices, tokens)."""
    from sqlalchemy import delete

    from sportpred.db import AuthToken, PushSubscription, SlipLeg

    if not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(403, "Password is not correct.")
    slip_ids = [s for (s,) in session.execute(select(Slip.id).where(Slip.user_id == user.id)).all()]
    if slip_ids:
        session.execute(delete(SlipLeg).where(SlipLeg.slip_id.in_(slip_ids)))
    session.execute(delete(Notification).where(Notification.user_id == user.id))
    session.execute(delete(Slip).where(Slip.user_id == user.id))
    session.execute(delete(PushSubscription).where(PushSubscription.user_id == user.id))
    session.execute(delete(AuthToken).where(AuthToken.user_id == user.id))
    session.delete(user)
    return {"deleted": True}


# ----------------------------------------------------------------------------- home, sports, fixtures

SPORTS = [
    {"key": "football", "name": "Football", "status": "connected",
     "detail": "Results, statistics, xG (2026/27 onward), bookmaker odds incl. closing prices — football-data.co.uk"},
    {"key": "tennis", "name": "Tennis", "status": "not_connected",
     "detail": "Planned next: tennis-data.co.uk (free results + odds, ATP/WTA). Needs the host allowed and a parser."},
    {"key": "basketball", "name": "Basketball", "status": "not_connected",
     "detail": "Needs a data provider (e.g. API-Sports basketball, The Odds API for odds). Not connected."},
    {"key": "american_football", "name": "American football", "status": "not_connected",
     "detail": "Free historical closing odds with clear licences are scarce; needs a paid provider."},
    {"key": "baseball", "name": "Baseball", "status": "not_connected", "detail": "Needs a data provider."},
    {"key": "ice_hockey", "name": "Ice hockey", "status": "not_connected", "detail": "Needs a data provider."},
]


@router.get("/home")
def home(user: User | None = Depends(optional_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.evaluation import load_evaluation_summary
    from sportpred.services.suggestions import NO_OPPORTUNITY_MESSAGE, query_suggestions, to_payload

    sugg = _suggestions_frame(session, user)
    top = query_suggestions(sugg, classes=["higher_confidence", "potential_value"], limit=3) if not sugg.empty else sugg
    last = session.execute(select(func.max(DataUpdate.finished_at)).where(
        DataUpdate.status.in_(["success", "unchanged"]))).scalar_one()
    today = dt.date.today()
    upcoming = session.execute(select(func.count()).select_from(Match).where(
        Match.status == "scheduled", Match.date >= today)).scalar_one()
    ev = load_evaluation_summary() or {}
    model_status = None
    if ev.get("overall"):
        mk = ev["overall"].get("market", {}).get("1X2")
        if mk:
            model_status = {"test_matches": mk["model"]["n"], "test_from": ev.get("test_from"),
                            "log_loss": mk["model"]["log_loss"], "closing_log_loss": mk["market_closing"]["log_loss"]}
    out = {
        "data_last_updated": last, "upcoming_fixtures": upcoming,
        "predictions": int(sugg["match_id"].nunique()) if not sugg.empty else 0,
        "counts": sugg["class"].value_counts().to_dict() if not sugg.empty else {},
        "top_suggestions": [to_payload(r, _user_tz(user)) for _, r in top.iterrows()],
        "message": None if len(top) else NO_OPPORTUNITY_MESSAGE, "model_status": model_status,
        "active_model": load_model_settings().active_model,
        "disclaimer": "Estimates, not guarantees. Simulated picks only — no real bets are placed.",
    }
    if user:
        out["open_picks"] = session.execute(select(func.count()).select_from(Slip).where(
            Slip.user_id == user.id, Slip.status == "open")).scalar_one()
        out["unread_notifications"] = session.execute(select(func.count()).select_from(Notification).where(
            Notification.user_id == user.id, Notification.read_at.is_(None),
            Notification.push_status != "disabled")).scalar_one()
    return clean(out)


@router.get("/sports")
def sports() -> list[dict]:
    return SPORTS


@router.get("/competitions")
def competitions(sport: str = "football", session: Session = Depends(db)) -> list[dict]:
    if sport != "football":
        return []
    ms = load_model_settings()
    today = dt.date.today()
    rows = dict(session.execute(select(Match.league, func.count()).where(
        Match.status == "scheduled", Match.date >= today).group_by(Match.league)).all())
    return [{"code": c, "name": lg.name, "country": lg.country, "label": lg.label, "tier": lg.tier,
             "enabled": c in ms.leagues, "upcoming": int(rows.get(c, 0))} for c, lg in LEAGUES.items()]


@router.get("/fixtures")
def fixtures(league: str | None = None, days: int = Query(14, ge=1, le=60),
             user: User | None = Depends(optional_user), session: Session = Depends(db)) -> list[dict]:
    from sportpred.services.users import format_user_time, kickoff_utc

    sugg = _suggestions_frame(session, user)
    today = dt.date.today()
    q = select(Match).where(Match.status == "scheduled", Match.date >= today,
                            Match.date <= today + dt.timedelta(days=days))
    if league:
        q = q.where(Match.league == league)
    out = []
    for m in session.execute(q.order_by(Match.date, Match.kickoff)).scalars():
        start = kickoff_utc(m.date, m.kickoff)
        p = sugg[sugg["match_id"] == m.id] if not sugg.empty else sugg
        p1 = {r["selection"]: r["prob"] for _, r in p[p["market"] == "1X2"].iterrows()} if len(p) else {}
        best = p.sort_values("score", ascending=False).iloc[0]["class"] if len(p) else None
        out.append({"match_id": m.id, "league": m.league, "competition": league_label(m.league),
                    "home_team": m.home_team, "away_team": m.away_team, "start_utc": start,
                    "start_local": format_user_time(start, _user_tz(user)), "probs_1x2": p1,
                    "best_class": best, "has_prediction": bool(len(p))})
    return clean(out)


@router.get("/events/{match_id}")
def event_detail(match_id: int, user: User | None = Depends(optional_user), session: Session = Depends(db)) -> dict:
    from sportpred.data.repository import load_matches
    from sportpred.services.analysis import league_table, team_matches
    from sportpred.services.suggestions import to_payload
    from sportpred.services.users import format_user_time, kickoff_utc

    m = session.get(Match, match_id)
    if m is None:
        raise HTTPException(404, "Event not found")
    sugg = _suggestions_frame(session, user)
    p = sugg[sugg["match_id"] == match_id] if not sugg.empty else sugg
    fin = load_matches(session.bind, leagues=[m.league], statuses=["finished"])
    start = kickoff_utc(m.date, m.kickoff)
    details = p.iloc[0]["details"] if len(p) else {}
    out = {
        "match_id": m.id, "league": m.league, "competition": league_label(m.league), "home_team": m.home_team,
        "away_team": m.away_team, "status": m.status, "start_utc": start,
        "start_local": format_user_time(start, _user_tz(user)),
        "score": f"{m.fthg}-{m.ftag}" if m.fthg is not None else None,
        "selections": [to_payload(r, _user_tz(user)) for _, r in p.assign(
            _o=p["selection"].map({"H": 0, "D": 1, "A": 2, "OVER": 3, "UNDER": 4}) if len(p) else None)
            .sort_values(["market", "_o"]).iterrows()] if len(p) else [],
        "explanation": (details or {}).get("explanation"), "missing_info": (details or {}).get("missing_info", []),
        "bookmaker_prices": {r["selection"]: (r["details"] or {}).get("bookmaker_prices", {}) for _, r in p.iterrows()},
        "form": {side: team_matches(fin, team, before=pd.Timestamp(m.date), n=6).astype(str).to_dict("records")
                 for side, team in (("home", m.home_team), ("away", m.away_team))},
        "table": league_table(fin, m.league, m.season, before=pd.Timestamp(m.date)).to_dict("records")
        if m.season else [],
        "data_source": m.source,
    }
    return clean(out)


# ----------------------------------------------------------------------------- suggestions & strategies

@router.get("/suggestions")
def suggestions(
    classes: str | None = Query(None, description="comma list: higher_confidence,potential_value,higher_risk,no_bet"),
    league: str | None = None, market: str | None = None, date_from: str | None = None, date_to: str | None = None,
    min_odds: float | None = None, min_ev: float | None = None, confidence: str | None = None,
    risk: str | None = None, sort: str = "score", limit: int = Query(100, ge=1, le=500),
    user: User | None = Depends(optional_user), session: Session = Depends(db),
) -> dict:
    from sportpred.services.suggestions import NO_OPPORTUNITY_MESSAGE, query_suggestions, to_payload

    sugg = _suggestions_frame(session, user)
    cls = [c.strip() for c in classes.split(",")] if classes else None
    rows = query_suggestions(sugg, classes=cls, league=league, market=market, date_from=date_from, date_to=date_to,
                             min_odds=min_odds, min_ev=min_ev, confidence=confidence, risk=risk, sort=sort, limit=limit)
    items = [to_payload(r, _user_tz(user)) for _, r in rows.iterrows()]
    value_count = int(sugg["class"].isin(["higher_confidence", "potential_value"]).sum()) if not sugg.empty else 0
    return clean({"items": items, "counts": sugg["class"].value_counts().to_dict() if not sugg.empty else {},
                  "message": NO_OPPORTUNITY_MESSAGE if value_count == 0 else None,
                  "generated_from_run": sugg["run_id"].iloc[0] if not sugg.empty else None})


@router.get("/strategies")
def strategies(user: User | None = Depends(optional_user), session: Session = Depends(db)) -> list[dict]:
    from sportpred.services.strategies import recommend_strategies
    from sportpred.services.users import user_settings

    s = user_settings(user) if user else {"default_stake": 10.0, "bankroll": 1000.0}
    return clean(recommend_strategies(_suggestions_frame(session, user), session, stake=float(s["default_stake"]),
                                      bankroll=float(s["bankroll"])))


# ----------------------------------------------------------------------------- slips (Test My Picks / My Picks)

class SlipIn(BaseModel):
    prediction_ids: list[int] = Field(..., min_length=1, max_length=6)
    stake: float
    source: str = "custom"


@router.post("/slips")
def create_slip(body: SlipIn, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.slips import SlipError, slip_to_dict
    from sportpred.services.slips import create_slip as _create

    try:
        slip = _create(session, user, body.prediction_ids, body.stake, body.source)
    except SlipError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return clean(slip_to_dict(session, slip))


@router.post("/slips/preview")
def preview_slip(body: SlipIn, session: Session = Depends(db)) -> dict:
    """Combined odds / probability / return for a slip before saving (nothing stored)."""
    from sportpred.db import Prediction

    preds = [session.get(Prediction, int(i)) for i in body.prediction_ids]
    if any(p is None for p in preds):
        raise HTTPException(404, "Prediction not found")
    match_ids = [p.match_id for p in preds]
    odds = float(np.prod([p.best_odds or np.nan for p in preds]))
    prob = float(np.prod([p.prob for p in preds]))
    return clean({"combined_odds": odds, "combined_prob": prob, "expected_value": prob * odds - 1,
                  "potential_return": body.stake * odds, "potential_profit": body.stake * (odds - 1),
                  "same_match_conflict": len(set(match_ids)) != len(match_ids),
                  "independence_note": "Combined probability assumes the selections are independent."
                  if len(preds) > 1 else None})


@router.get("/slips")
def my_slips(group: str | None = None, user: User = Depends(current_user), session: Session = Depends(db)) -> list[dict]:
    from sportpred.services.slips import list_slips

    return clean(list_slips(session, user, group))


@router.get("/slips/{public_id}")
def slip_detail(public_id: str, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.slips import SlipError, get_owned_slip, slip_to_dict

    try:
        slip = get_owned_slip(session, user, public_id)
    except SlipError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return clean(slip_to_dict(session, slip, with_history=True))


@router.post("/slips/{public_id}/cancel")
def slip_cancel(public_id: str, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.slips import SlipError, cancel_slip, slip_to_dict

    try:
        slip = cancel_slip(session, user, public_id)
    except SlipError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return clean(slip_to_dict(session, slip))


# ----------------------------------------------------------------------------- performance (4 separate datasets)

@router.get("/performance/me")
def my_performance(user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.slips import user_performance

    return clean(user_performance(session, user))


@router.get("/performance/model")
def model_performance(session: Session = Depends(db)) -> dict:
    from sportpred.services.evaluation import load_evaluation_summary
    from sportpred.services.evidence import strategy_table
    from sportpred.services.paper import paper_bets_frame

    ev = load_evaluation_summary() or {}
    pb = paper_bets_frame(session.bind)
    done = pb[pb["status"].isin(["won", "lost"])] if not pb.empty else pb
    st = strategy_table()
    return clean({
        "backtest": {"description": "Historical walk-forward test (out-of-sample, never mixed with live data)",
                     "test_from": ev.get("test_from"), "leagues": ev.get("leagues"), "overall": ev.get("overall"),
                     "strategies": st.to_dict("records") if not st.empty else []},
        "paper_trading": {"description": "Automatic paper bets on every live value recommendation (forward test)",
                          "settled": int(len(done)), "open": int((pb["status"] == "open").sum()) if not pb.empty else 0,
                          "profit_units": float(done["pnl"].sum()) if len(done) else 0.0,
                          "avg_clv": float(done["clv"].mean()) if len(done) and done["clv"].notna().any() else None},
        "live_predictions": {"description": "Predictions currently published by the model (append-only history)"},
        "my_picks": {"description": "Your own simulated picks — see /performance/me"},
    })


# ----------------------------------------------------------------------------- notifications & push

@router.get("/notifications")
def notifications(user: User = Depends(current_user), session: Session = Depends(db)) -> list[dict]:
    from sportpred.services.notifications import inbox

    return inbox(session, user)


class ReadIn(BaseModel):
    ids: list[int] | None = None


@router.post("/notifications/read")
def notifications_read(body: ReadIn, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.notifications import mark_read

    return {"marked": mark_read(session, user, body.ids)}


@router.get("/push/public-key")
def push_public_key() -> dict:
    from sportpred.services.notifications import vapid_public_key

    return {"public_key": vapid_public_key()}


class PushSubIn(BaseModel):
    endpoint: str
    keys: dict


@router.post("/push/subscribe")
def push_subscribe(body: PushSubIn, request: Request, user: User = Depends(current_user),
                   session: Session = Depends(db)) -> dict:
    from sportpred.services.notifications import save_subscription

    try:
        save_subscription(session, user, body.model_dump(), request.headers.get("user-agent"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"ok": True}


@router.post("/push/unsubscribe")
def push_unsubscribe(body: PushSubIn, user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.db import PushSubscription

    row = session.execute(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint,
                                                         PushSubscription.user_id == user.id)).scalar_one_or_none()
    if row:
        session.delete(row)
    return {"ok": True}


@router.post("/push/test")
def push_test(user: User = Depends(current_user), session: Session = Depends(db)) -> dict:
    from sportpred.services.notifications import create_notification, deliver_pending

    create_notification(session, user.id, "test", f"test:{utcnow().isoformat()}", "Test notification",
                        "Notifications are working on this device.", url="#/")
    session.flush()
    return deliver_pending(session)


# ----------------------------------------------------------------------------- reports & responsible use

@router.get("/reports/latest")
def report_latest(kind: str | None = None, session: Session = Depends(db)) -> dict:
    from sportpred.services.reports import build_report, latest_report

    rep = latest_report(session, kind)
    if rep is None:  # nothing stored yet: build one on the fly (not stored)
        rep = build_report(session, kind or "morning")
    return clean(rep)


@router.get("/responsible-gambling")
def responsible_gambling() -> dict:
    return {
        "message": ("sportpred is an analytics and simulation tool. Predictions are estimates, outcomes are uncertain "
                    "and past performance does not guarantee future results. No real-money bets are placed."),
        "tips": ["Only bet money you can afford to lose.", "Set limits before you start and keep to them.",
                 "Never chase losses.", "Take breaks; gambling is not a way to make money."],
        "help": [{"name": "BeGambleAware (UK)", "url": "https://www.begambleaware.org"},
                 {"name": "GamCare (UK)", "url": "https://www.gamcare.org.uk"},
                 {"name": "Gamblers Anonymous", "url": "https://www.gamblersanonymous.org"},
                 {"name": "National Council on Problem Gambling (US)", "url": "https://www.ncpgambling.org"}],
        "limits_supported": ["daily virtual stake", "monthly virtual stake", "maximum open slips"],
        "signup_enabled": get_settings().allow_signup,
    }
