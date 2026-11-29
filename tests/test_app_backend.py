"""Android-app backend: accounts, slips & snapshots, settlement, notifications, suggestions, strategies.

All data here is SIMULATED (see tests/synthetic.py and the simulated_db fixture)."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
from sqlalchemy import select

from sportpred import auth
from sportpred.config import ModelSettings, get_settings
from sportpred.db import Match, Notification, Prediction, PushSubscription, Slip, SlipLeg, session_scope

LATER = dt.timedelta(days=5)


@pytest.fixture(autouse=True)
def _reset_throttle():
    auth.reset_throttle()
    yield
    auth.reset_throttle()


@pytest.fixture()
def world(simulated_db):
    """Simulated league + predictions for 3 upcoming fixtures + two users."""
    from sportpred.services.predictions import generate_predictions

    generate_predictions(ms=ModelSettings(leagues=["E0"], uncertainty_replicates=3), progress=lambda m: None,
                         log_paper=False)
    with session_scope() as s:
        a = auth.register(s, "alice", "password-alice")
        b = auth.register(s, "bob", "password-bob1")
        preds = s.execute(select(Prediction).order_by(Prediction.id)).scalars().all()
        by_match: dict[int, list[Prediction]] = {}
        for p in preds:
            by_match.setdefault(p.match_id, []).append(p)
        return {"alice": a.id, "bob": b.id, "by_match": {k: [p.id for p in v] for k, v in by_match.items()},
                "first_pred": preds[0].id}


def _user(s, uid):
    from sportpred.db import User

    return s.get(User, uid)


def _pred(s, match_id, market="1X2", selection="H"):
    return s.execute(select(Prediction).where(Prediction.match_id == match_id, Prediction.market == market,
                                              Prediction.selection == selection)).scalars().first()


# ----------------------------------------------------------------------------- accounts & auth

def test_register_login_and_password_hashing(temp_env):
    with session_scope() as s:
        u = auth.register(s, "Marvin_1", "long-password")
        assert u.username == "marvin_1"
        assert "long-password" not in u.password_hash and u.password_hash.startswith("scrypt$")
    with session_scope() as s:
        user, token = auth.login(s, "MARVIN_1", "long-password")
        assert auth.user_for_token(s, token).id == user.id
        auth.revoke_token(s, token)
    with session_scope() as s, pytest.raises(auth.AuthError):
        auth.user_for_token(s, token)


@pytest.mark.parametrize("username,password,status", [("ab", "long-password", 422), ("ok_name", "short", 422)])
def test_register_validation(temp_env, username, password, status):
    with session_scope() as s, pytest.raises(auth.AuthError) as e:
        auth.register(s, username, password)
    assert e.value.status == status


def test_duplicate_username_and_signup_switch(temp_env, monkeypatch):
    with session_scope() as s:
        auth.register(s, "dup_user", "long-password")
    with session_scope() as s, pytest.raises(auth.AuthError) as e:
        auth.register(s, "DUP_USER", "long-password")
    assert e.value.status == 409
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    with session_scope() as s, pytest.raises(auth.AuthError) as e:
        auth.register(s, "another", "long-password")
    assert e.value.status == 403


def test_login_throttling(temp_env):
    with session_scope() as s:
        auth.register(s, "victim", "long-password")
    for _ in range(5):
        with session_scope() as s, pytest.raises(auth.AuthError):
            auth.login(s, "victim", "wrong-guess")
    with session_scope() as s, pytest.raises(auth.AuthError) as e:
        auth.login(s, "victim", "long-password")  # even the right password is refused while throttled
    assert e.value.status == 429


def test_expired_token_rejected(temp_env):
    from sportpred.db import AuthToken

    with session_scope() as s:
        u = auth.register(s, "expiry", "long-password")
        token = auth.issue_token(s, u)
        row = s.execute(select(AuthToken)).scalars().first()
        row.expires_at = dt.datetime(2000, 1, 1)
    with session_scope() as s, pytest.raises(auth.AuthError):
        auth.user_for_token(s, token)


# ----------------------------------------------------------------------------- slips & snapshots

def test_slip_snapshot_is_frozen(world):
    from sportpred.services.slips import create_slip, slip_to_dict

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        p = _pred(s, mid)
        odds_then, prob_then = p.best_odds, p.prob
        slip = create_slip(s, _user(s, world["alice"]), [p.id], 10, "best_suggestions")
        sid = slip.public_id
    with session_scope() as s:  # a later model run / odds change must not alter the saved pick
        p = _pred(s, mid)
        p.best_odds, p.prob = 9.99, 0.01
    with session_scope() as s:
        d = slip_to_dict(s, s.execute(select(Slip).where(Slip.public_id == sid)).scalar_one(), with_history=True)
    leg = d["legs"][0]
    assert leg["odds_taken"] == odds_then and leg["model_prob"] == prob_then
    assert leg["snapshot"]["prediction"]["best_odds"] == odds_then
    assert d["potential_return"] == pytest.approx(10 * odds_then, abs=0.01)
    assert d["group"] == "upcoming"


def test_multiple_combined_values_and_same_match_rejected(world):
    from sportpred.services.slips import SlipError, create_slip

    m1, m2 = list(world["by_match"])[:2]
    with session_scope() as s:
        p1, p2 = _pred(s, m1), _pred(s, m2, "OU25", "OVER")
        slip = create_slip(s, _user(s, world["alice"]), [p1.id, p2.id], 5)
        assert slip.kind == "multiple"
        assert slip.combined_odds == pytest.approx(p1.best_odds * p2.best_odds, rel=1e-6)
        assert slip.combined_prob == pytest.approx(p1.prob * p2.prob)
        same = _pred(s, m1, "OU25", "OVER")
        with pytest.raises(SlipError, match="same match"):
            create_slip(s, _user(s, world["alice"]), [p1.id, same.id], 5)


def test_started_match_and_limits(world):
    from sportpred.services.slips import SlipError, create_slip
    from sportpred.services.users import update_user_settings

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        p = _pred(s, mid)
        with pytest.raises(SlipError, match="already started"):
            create_slip(s, _user(s, world["alice"]), [p.id], 10, now=dt.datetime.now() + LATER)
        update_user_settings(_user(s, world["alice"]), {"limits": {"daily_stake": 15}})
    with session_scope() as s:
        create_slip(s, _user(s, world["alice"]), [p.id], 10)
        with pytest.raises(SlipError, match="daily virtual stake limit") as e:
            create_slip(s, _user(s, world["alice"]), [p.id], 10)
        assert e.value.status == 409


def test_cancel_rules(world):
    from sportpred.services.slips import SlipError, cancel_slip, create_slip

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        slip = create_slip(s, _user(s, world["alice"]), [_pred(s, mid).id], 10)
        sid = slip.public_id
        with pytest.raises(SlipError):
            cancel_slip(s, _user(s, world["alice"]), sid, now=dt.datetime.now() + LATER)  # event started
        with pytest.raises(SlipError) as e:
            cancel_slip(s, _user(s, world["bob"]), sid)  # someone else's slip
        assert e.value.status == 404
        assert cancel_slip(s, _user(s, world["alice"]), sid).status == "cancelled"


# ----------------------------------------------------------------------------- settlement

def _finish(match_id, hg, ag):
    with session_scope() as s:
        m = s.get(Match, match_id)
        m.status, m.fthg, m.ftag = "finished", hg, ag


def test_full_settlement_workflow_with_notifications(world):
    """suggestion -> slip -> event finishes -> verified result -> settled -> notified -> stats updated."""
    from sportpred.services.notifications import tick
    from sportpred.services.slips import create_slip, user_performance

    m1, m2 = list(world["by_match"])[:2]
    with session_scope() as s:
        single = create_slip(s, _user(s, world["alice"]), [_pred(s, m1, "1X2", "H").id], 10).public_id
        multi = create_slip(s, _user(s, world["alice"]), [_pred(s, m1, "OU25", "OVER").id,
                                                          _pred(s, m2, "1X2", "A").id], 5).public_id
        s.add(PushSubscription(user_id=world["alice"], endpoint="https://push.example/sub1", p256dh="k", auth="a"))
    with session_scope() as s:  # 3 hours after kick-off: results may exist, the 72-hour void rule not yet reached
        later = max(s.execute(select(SlipLeg.event_start)).scalars().all()) + dt.timedelta(hours=3)
    sent = []
    with session_scope() as s:  # no results yet: nothing settles, picks are awaiting
        out = tick(s, now=dt.datetime.now(), sender=lambda sub, payload: sent.append(payload) or 201)
        assert out["settlement"]["slips_settled"] == 0
    _finish(m1, 2, 1)  # home win, 3 goals
    with session_scope() as s:
        out = tick(s, now=later, sender=lambda sub, payload: sent.append(payload) or 201)
        assert out["settlement"]["slips_settled"] == 1  # the single; the multiple still waits for match 2
    _finish(m2, 0, 2)  # away win
    with session_scope() as s:
        tick(s, now=later, sender=lambda sub, payload: sent.append(payload) or 201)
        tick(s, now=later, sender=lambda sub, payload: sent.append(payload) or 201)  # no duplicates
    with session_scope() as s:
        one = s.execute(select(Slip).where(Slip.public_id == single)).scalar_one()
        many = s.execute(select(Slip).where(Slip.public_id == multi)).scalar_one()
        assert one.status == "won" and one.pnl == pytest.approx(10 * (one.combined_odds - 1), abs=0.01)
        assert many.status == "won"
        legs = s.execute(select(SlipLeg).where(SlipLeg.slip_id == many.id)).scalars().all()
        assert {leg.result for leg in legs} == {"won"} and all("verified final score" in leg.settlement_note for leg in legs)
        notes = s.execute(select(Notification).where(Notification.user_id == world["alice"])).scalars().all()
        kinds = sorted(n.kind for n in notes)
        assert kinds.count("settled") == 2 and kinds.count("result") == 2
        assert len({n.dedupe_key for n in notes}) == len(notes)
        assert all(n.push_status == "sent" for n in notes if n.kind in ("settled", "result"))
        perf = user_performance(s, _user(s, world["alice"]))
    assert perf["settled"] == 2 and perf["won"] == 2 and perf["net_pnl"] > 0
    assert perf["breakdown"]["market"] and perf["curve"]
    assert len([p for p in sent if p["title"].startswith("Pick won")]) == 2


def test_lost_and_void_settlement(world):
    from sportpred.services.settlement import settle_open_slips
    from sportpred.services.slips import create_slip

    m1, m2, m3 = list(world["by_match"])[:3]
    with session_scope() as s:
        lost = create_slip(s, _user(s, world["bob"]), [_pred(s, m1, "1X2", "D").id], 10).public_id
        postponed = create_slip(s, _user(s, world["bob"]), [_pred(s, m2, "1X2", "H").id], 10).public_id
        waiting = create_slip(s, _user(s, world["bob"]), [_pred(s, m3, "1X2", "H").id], 10).public_id
    _finish(m1, 1, 0)
    with session_scope() as s:
        s.get(Match, m2).status = "stale"  # no result, removed from fixtures
        settle_open_slips(s, now=dt.datetime.now() + LATER)
    with session_scope() as s:
        get = lambda pid: s.execute(select(Slip).where(Slip.public_id == pid)).scalar_one()  # noqa: E731
        assert get(lost).status == "lost" and get(lost).pnl == -10
        assert get(postponed).status == "void" and get(postponed).pnl == 0
        # match 3: scheduled, no result 5 days after kick-off -> void (never settled on unverified data)
        assert get(waiting).status == "void"
        notes = s.execute(select(Notification.kind).where(Notification.user_id == world["bob"])).scalars().all()
        assert "data_change" in notes


def test_pending_until_verified_result(world):
    from sportpred.services.settlement import settle_open_slips
    from sportpred.services.slips import create_slip

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        create_slip(s, _user(s, world["alice"]), [_pred(s, mid).id], 10)
    with session_scope() as s:  # kick-off passed 2 hours ago, but no verified result: stays open
        start = s.execute(select(SlipLeg.event_start)).scalar_one()
        out = settle_open_slips(s, now=start + dt.timedelta(hours=2))
        assert out["slips_settled"] == 0 and out["still_awaiting"] == 1


def test_rescheduled_within_72h_follows_new_date(world):
    from sportpred.services.settlement import settle_open_slips
    from sportpred.services.slips import create_slip

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        pid = create_slip(s, _user(s, world["alice"]), [_pred(s, mid, "1X2", "A").id], 10).public_id
        m = s.get(Match, mid)
        m.status = "superseded"
        s.add(Match(match_key=f"{m.league}|{m.date + dt.timedelta(days=1)}|{m.home_team}|{m.away_team}",
                    league=m.league, season=m.season, date=m.date + dt.timedelta(days=1), kickoff="15:00",
                    home_team=m.home_team, away_team=m.away_team, status="finished", fthg=0, ftag=1,
                    source="simulated", data_label="simulated"))
    with session_scope() as s:
        settle_open_slips(s, now=dt.datetime.now() + LATER)
        slip = s.execute(select(Slip).where(Slip.public_id == pid)).scalar_one()
        leg = s.execute(select(SlipLeg).where(SlipLeg.slip_id == slip.id)).scalar_one()
        assert slip.status == "won" and "rescheduled date" in leg.settlement_note


@pytest.mark.parametrize("market,selection,line,h,a,expected", [
    ("1X2", "A", 0, 0, 1, "won"), ("DC", "1X", 0, 1, 1, "won"), ("DC", "X2", 0, 2, 0, "lost"),
    ("OU", "UNDER", 2.5, 1, 1, "won"), ("OU", "OVER", 3.0, 2, 1, "void"), ("OU", "OVER", 2.25, 2, 0, "half_lost"),
    ("OU", "OVER", 2.75, 2, 1, "half_won"), ("AH", "HOME", -1.5, 2, 1, "lost"), ("AH", "AWAY", 0.25, 1, 1, "half_won"),
    ("AH", "HOME", -0.25, 1, 1, "half_lost"), ("AH", "AWAY", 1.0, 1, 0, "void"), ("BTTS", "YES", 0, 2, 0, "lost"),
])
def test_market_rules(market, selection, line, h, a, expected):
    from sportpred.services.settlement import settle_market

    assert settle_market(market, selection, line, h, a) == expected


def test_slip_outcome_rules():
    from sportpred.services.settlement import SettlementError, settle_market, slip_outcome

    assert slip_outcome(10, [("won", 2.0), ("void", 3.0)]) == ("won", 20.0, 10.0)  # void leg counts as odds 1
    assert slip_outcome(10, [("half_won", 2.0)]) == ("half_won", 15.0, 5.0)
    assert slip_outcome(10, [("half_lost", 2.0)]) == ("half_lost", 5.0, -5.0)
    assert slip_outcome(10, [("void", 2.0), ("void", 1.5)]) == ("void", 10.0, 0.0)
    assert slip_outcome(10, [("won", 2.0), ("lost", 1.5)])[0] == "lost"
    with pytest.raises(SettlementError):
        settle_market("PLAYER_GOALS", "YES", 0, 1, 0)


# ----------------------------------------------------------------------------- notifications

def test_reminders_kickoff_preferences_and_daily_summary(world):
    from sportpred.services.notifications import daily_summaries, inbox, schedule_notifications
    from sportpred.services.slips import create_slip
    from sportpred.services.users import update_user_settings

    mid = next(iter(world["by_match"]))
    with session_scope() as s:
        create_slip(s, _user(s, world["alice"]), [_pred(s, mid).id], 10)
        update_user_settings(_user(s, world["alice"]), {"notifications": {"kickoff": False, "daily_summary": True}})
    with session_scope() as s:
        start = s.execute(select(SlipLeg.event_start)).scalar_one()
        assert schedule_notifications(s, now=start - dt.timedelta(minutes=30))["reminders"] == 1
        assert schedule_notifications(s, now=start - dt.timedelta(minutes=20))["reminders"] == 0  # deduplicated
        schedule_notifications(s, now=start + dt.timedelta(minutes=5))  # kick-off: category switched off
        titles = [n["title"] for n in inbox(s, _user(s, world["alice"]))]
        assert any(t.startswith("Starting soon") for t in titles)
        assert not any(t.startswith("Scheduled kick-off") for t in titles)  # disabled -> not in inbox
        evening = dt.datetime.combine(start.date(), dt.time(22, 30))
        assert daily_summaries(s, now=evening) == 1 and daily_summaries(s, now=evening) == 0


def test_push_delivery_removes_dead_subscriptions(world):
    from sportpred.services.notifications import create_notification, deliver_pending

    with session_scope() as s:
        s.add(PushSubscription(user_id=world["alice"], endpoint="https://push.example/dead", p256dh="k", auth="a"))
        create_notification(s, world["alice"], "test", "t1", "Hello", "World")
        create_notification(s, world["bob"], "test", "t2", "Hello", "Nobody subscribed")
        out = deliver_pending(s, sender=lambda sub, payload: 410)
        assert out == {"sent": 0, "failed": 1, "no_subscription": 1}
        assert s.execute(select(PushSubscription)).first() is None


def test_vapid_keys_generated_once(temp_env):
    from sportpred.services.notifications import vapid_public_key

    k1, k2 = vapid_public_key(), vapid_public_key()
    assert k1 == k2 and len(k1) > 80
    assert (temp_env / "vapid" / "private_key.pem").exists()


# ----------------------------------------------------------------------------- time zones

def test_kickoff_conversion_handles_summer_time():
    from sportpred.services.users import format_user_time, kickoff_utc

    assert kickoff_utc(dt.date(2026, 7, 1), "15:00") == dt.datetime(2026, 7, 1, 14, 0)   # BST = UTC+1
    assert kickoff_utc(dt.date(2026, 12, 1), "15:00") == dt.datetime(2026, 12, 1, 15, 0)  # GMT
    assert kickoff_utc(dt.date(2026, 12, 1), None) == dt.datetime(2026, 12, 1, 15, 0)     # missing time
    assert format_user_time(dt.datetime(2026, 12, 1, 15, 0), "Europe/Zagreb").endswith("16:00")
    assert format_user_time(dt.datetime(2026, 12, 1, 15, 0), "America/New_York").endswith("10:00")


def test_settings_validation(temp_env):
    from sportpred.services.users import update_user_settings, valid_timezone

    with session_scope() as s:
        u = auth.register(s, "settings_u", "long-password")
        with pytest.raises(ValueError):
            update_user_settings(u, {"bankroll": -5})
        with pytest.raises(ValueError):
            update_user_settings(u, {"unknown": 1})
        with pytest.raises(ValueError):
            valid_timezone("Mars/Olympus")
        assert update_user_settings(u, {"notifications": {"reminder_minutes": 30}})["notifications"]["reminder_minutes"] == 30


# ----------------------------------------------------------------------------- suggestions, strategies, reports

def test_suggestion_classification_and_ranking():
    import pandas as pd

    from sportpred.services.suggestions import classify_row, risk_category

    base = dict(verdict="value", confidence="high", ev_low=0.01, ev=0.06, best_odds=2.0, prob_low=0.50, prob_high=0.54)
    assert classify_row(pd.Series(base)) == "higher_confidence"
    assert classify_row(pd.Series({**base, "ev_low": -0.01})) == "potential_value"
    assert classify_row(pd.Series({**base, "verdict": "insufficient_evidence"})) == "higher_risk"
    assert classify_row(pd.Series({**base, "verdict": "no_bet"})) == "no_bet"
    assert risk_category(pd.Series(base)) == "low"
    assert risk_category(pd.Series({**base, "best_odds": 4.0})) == "high"


def test_api_flow_and_authorization(world):
    from fastapi.testclient import TestClient

    from sportpred.api.main import app

    with TestClient(app) as c:
        assert c.get("/api/v1/slips").status_code == 401
        tok_a = c.post("/api/v1/auth/login", json={"username": "alice", "password": "password-alice"}).json()["token"]
        tok_b = c.post("/api/v1/auth/login", json={"username": "bob", "password": "password-bob1"}).json()["token"]
        ha, hb = {"Authorization": f"Bearer {tok_a}"}, {"Authorization": f"Bearer {tok_b}"}
        sugg = c.get("/api/v1/suggestions?classes=no_bet,higher_risk,potential_value,higher_confidence").json()
        assert sugg["items"] and {"model_prob", "implied_prob", "expected_value", "confidence", "risk", "reasons",
                                  "uncertainties", "odds_age_hours"} <= set(sugg["items"][0])
        empty = c.get("/api/v1/suggestions").json()
        if not empty["items"]:
            assert empty["message"] == "No qualifying betting opportunities currently identified."
        pid = sugg["items"][0]["prediction_id"]
        r = c.post("/api/v1/slips", json={"prediction_ids": [pid], "stake": 10, "source": "best_suggestions"}, headers=ha)
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        assert c.get(f"/api/v1/slips/{sid}", headers=hb).status_code == 404  # bob cannot see alice's slip
        assert c.get(f"/api/v1/slips/{sid}", headers=ha).json()["history"]
        assert c.post("/api/v1/slips", json={"prediction_ids": [pid], "stake": -1}, headers=ha).status_code == 422
        assert c.get("/api/v1/slips?group=upcoming", headers=ha).json()[0]["id"] == sid
        assert c.get("/api/v1/performance/me", headers=ha).json()["open"] == 1
        assert {s["key"] for s in c.get("/api/v1/strategies").json()} >= {"value_singles", "value_doubles", "bankroll"}
        rep = c.get("/api/v1/reports/latest").json()
        assert "summary" in rep and "injury_lineup_info" in rep
        assert c.patch("/api/v1/me", json={"timezone": "Mars/Base"}, headers=ha).status_code == 422
        assert c.patch("/api/v1/me", json={"timezone": "Europe/Zagreb"}, headers=ha).json()["timezone"] == "Europe/Zagreb"
        assert c.post("/api/v1/push/subscribe", json={"endpoint": "http://insecure", "keys": {}}, headers=ha).status_code == 422
        assert c.post("/api/v1/auth/logout", headers=ha).status_code == 200
        assert c.get("/api/v1/me", headers=ha).status_code == 401
        assert c.get("/app/").status_code == 200 and c.get("/app/manifest.webmanifest").status_code == 200


def test_data_provider_failure_is_recorded_not_fatal(temp_env):
    from sportpred.data.football_data import FootballDataClient
    from sportpred.data.ingest import ingest_fixtures, ingest_season
    from sportpred.db import DataUpdate

    def handler(request):
        if "fixtures" in str(request.url):
            raise httpx.ConnectError("provider down")
        return httpx.Response(500)

    client = FootballDataClient(get_settings(), client=httpx.Client(transport=httpx.MockTransport(handler)))
    client.settings.request_pause_seconds = 0
    with session_scope() as s:
        assert ingest_season(s, client, "E0", "2627", force=True).status == "failed"
        assert ingest_fixtures(s, client).status == "failed"
    with session_scope() as s:
        rows = s.execute(select(DataUpdate)).scalars().all()
        assert [r.status for r in rows] == ["failed", "failed"] and "network error" in rows[1].message


def test_export_and_delete_account(world):
    from fastapi.testclient import TestClient

    from sportpred.api.main import app
    from sportpred.db import User

    with TestClient(app) as c:
        tok = c.post("/api/v1/auth/login", json={"username": "alice", "password": "password-alice"}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        pid = c.get("/api/v1/suggestions?classes=no_bet").json()["items"][0]["prediction_id"]
        assert c.post("/api/v1/slips", json={"prediction_ids": [pid], "stake": 5}, headers=h).status_code == 200
        exp = c.get("/api/v1/me/export", headers=h).json()
        assert exp["account"]["username"] == "alice" and len(exp["picks"]) == 1
        assert c.request("DELETE", "/api/v1/me", json={"password": "wrong"}, headers=h).status_code == 403
        assert c.request("DELETE", "/api/v1/me", json={"password": "password-alice"}, headers=h).json()["deleted"]
        assert c.get("/api/v1/me", headers=h).status_code == 401
    with session_scope() as s:
        assert s.execute(select(User).where(User.username == "alice")).first() is None
        assert s.execute(select(Slip)).first() is None and s.execute(select(SlipLeg)).first() is None
