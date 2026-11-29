"""Notifications: in-app inbox + Web Push delivery to installed Android apps.

* Every notification is written to the ``notifications`` table first (the in-app inbox works even
  without push). A unique ``(user_id, dedupe_key)`` constraint makes duplicates impossible.
* Push delivery uses the open Web Push standard (VAPID keys), which Chrome on Android delivers through
  Google's push service — no Firebase project or account is required. Each delivery attempt is
  recorded (``push_status``); dead subscriptions (HTTP 404/410) are removed.
* Users can switch each notification category on or off (Settings page).

Not available yet (stated honestly in the app): live match status ("event started" is the
*scheduled* kick-off) and injury/line-up alerts — no provider for them is connected.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from sportpred.config import get_settings
from sportpred.db import Match, Notification, PushSubscription, Slip, SlipLeg, User, utcnow
from sportpred.services.users import NOTIFICATION_KINDS, format_user_time, user_settings

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------------- creation

def create_notification(session: Session, user_id: int, kind: str, dedupe_key: str, title: str, body: str,
                        url: str | None = None, slip_id: int | None = None) -> Notification | None:
    """Insert a notification once. Returns None if it already exists (duplicate prevention)."""
    exists = session.execute(select(Notification.id).where(
        Notification.user_id == user_id, Notification.dedupe_key == dedupe_key)).first()
    if exists:
        return None
    user = session.get(User, user_id)
    pref_key = NOTIFICATION_KINDS.get(kind)
    enabled = True if pref_key is None else bool(user_settings(user)["notifications"].get(pref_key, True))
    n = Notification(user_id=user_id, kind=kind, dedupe_key=dedupe_key[:120], title=title[:200], body=body, url=url,
                     slip_id=slip_id, push_status="pending" if enabled else "disabled")
    session.add(n)
    session.flush()  # the unique (user_id, dedupe_key) constraint is the final guard against duplicates
    if not enabled:
        # category switched off: keep a record but do not show it in the inbox as unread
        n.read_at = utcnow()
    return n


def _slip_title(session: Session, slip: Slip) -> str:
    legs = session.execute(select(SlipLeg).where(SlipLeg.slip_id == slip.id)).scalars().all()
    if len(legs) == 1:
        m = legs[0].snapshot.get("match", {})
        return f"{m.get('home')} v {m.get('away')}"
    return f"{len(legs)}-fold multiple"


def notify_slip_settled(session: Session, slip: Slip, legs: list[SlipLeg]) -> None:
    title = _slip_title(session, slip)
    verb = {"won": "won", "half_won": "half won", "lost": "lost", "half_lost": "half lost", "void": "was void"}[slip.status]
    scores = ", ".join(f"{leg.snapshot.get('match', {}).get('home')} {leg.final_score} "
                       f"{leg.snapshot.get('match', {}).get('away')}" for leg in legs if leg.final_score)
    create_notification(
        session, slip.user_id, "settled", f"settled:{slip.public_id}", f"Pick {verb}: {title}",
        f"Virtual profit/loss {slip.pnl:+.2f} on a stake of {slip.stake:g}." + (f" Result: {scores}." if scores else ""),
        url=f"#/picks/{slip.public_id}", slip_id=slip.id)


def notify_leg_settled(session: Session, slip: Slip, leg: SlipLeg) -> None:
    m = leg.snapshot.get("match", {})
    create_notification(
        session, slip.user_id, "result", f"leg:{leg.id}", f"Result available: {m.get('home')} v {m.get('away')}",
        f"Your selection {leg.selection} is {leg.result.replace('_', ' ')}"
        + (f" (final score {leg.final_score})." if leg.final_score else "."),
        url=f"#/picks/{slip.public_id}", slip_id=slip.id)


def notify_postponed(session: Session, slip: Slip, leg: SlipLeg, match: Match) -> None:
    m = leg.snapshot.get("match", {})
    create_notification(
        session, slip.user_id, "data_change", f"postponed:{leg.id}",
        f"Schedule change: {m.get('home')} v {m.get('away')}",
        "The data provider no longer lists this match at its original time (postponed, rescheduled or "
        "cancelled). Your selection waits for a verified result and is void if none arrives within 72 hours "
        "of the original kick-off.", url=f"#/picks/{slip.public_id}", slip_id=slip.id)


def schedule_notifications(session: Session, now: dt.datetime | None = None) -> dict:
    """Reminders before kick-off and kick-off notices for open slips (based on the scheduled time)."""
    now = now or utcnow()
    counts = {"reminders": 0, "kickoffs": 0}
    rows = session.execute(
        select(SlipLeg, Slip).join(Slip, Slip.id == SlipLeg.slip_id)
        .where(Slip.status == "open", SlipLeg.result == "pending",
               SlipLeg.event_start > now - dt.timedelta(minutes=30),
               SlipLeg.event_start <= now + dt.timedelta(hours=24))
    ).all()
    for leg, slip in rows:
        user = session.get(User, slip.user_id)
        prefs = user_settings(user)["notifications"]
        m = leg.snapshot.get("match", {})
        when = format_user_time(leg.event_start, user.timezone)
        before = dt.timedelta(minutes=int(prefs["reminder_minutes"]))
        if leg.event_start - before <= now < leg.event_start:
            if create_notification(session, user.id, "reminder", f"reminder:{leg.id}",
                                   f"Starting soon: {m.get('home')} v {m.get('away')}",
                                   f"Kick-off {when}. Your pick: {leg.selection} at {leg.odds_taken:.2f}.",
                                   url=f"#/picks/{slip.public_id}", slip_id=slip.id):
                counts["reminders"] += 1
        if leg.event_start <= now < leg.event_start + dt.timedelta(minutes=30):
            if create_notification(session, user.id, "kickoff", f"kickoff:{leg.id}",
                                   f"Scheduled kick-off: {m.get('home')} v {m.get('away')}",
                                   "The match is scheduled to start now (live status is not available from the "
                                   "current data provider). You will be notified when the verified result arrives.",
                                   url=f"#/picks/{slip.public_id}", slip_id=slip.id):
                counts["kickoffs"] += 1
    return counts


def daily_summaries(session: Session, now: dt.datetime | None = None, local_hour: int = 21) -> int:
    """Evening summary for users who enabled it (sent once per local day, after ``local_hour``)."""
    from zoneinfo import ZoneInfo

    now = now or utcnow()
    sent = 0
    for user in session.execute(select(User).where(User.is_active.is_(True))).scalars():
        if not user_settings(user)["notifications"].get("daily_summary"):
            continue
        local = now.replace(tzinfo=dt.UTC).astimezone(ZoneInfo(user.timezone))
        if local.hour < local_hour:
            continue
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(dt.UTC).replace(tzinfo=None)
        settled = session.execute(select(Slip).where(Slip.user_id == user.id, Slip.settled_at >= day_start,
                                                     Slip.status != "cancelled")).scalars().all()
        n_open = len(session.execute(select(Slip.id).where(Slip.user_id == user.id, Slip.status == "open")).all())
        pnl = sum(s.pnl or 0 for s in settled)
        body = (f"{len(settled)} pick(s) settled today, virtual profit/loss {pnl:+.2f}. {n_open} still open."
                if settled else f"No picks settled today. {n_open} still open.")
        if create_notification(session, user.id, "daily_summary", f"daily:{local.date()}", "Your daily summary", body,
                               url="#/picks"):
            sent += 1
    return sent


# ----------------------------------------------------------------------------- web push (VAPID)

def _vapid_paths() -> tuple[Path, Path]:
    s = get_settings()
    priv = s.vapid_private_key_file or (s.resolved_data_dir() / "vapid" / "private_key.pem")
    return priv, priv.with_name("public_key.txt")


def vapid_public_key() -> str:
    """Base64url application server key for the browser. Generates a key pair on first use."""
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid

    priv, pub = _vapid_paths()
    if not priv.exists():
        priv.parent.mkdir(parents=True, exist_ok=True)
        v = Vapid()
        v.generate_keys()
        v.save_key(str(priv))
        priv.chmod(0o600)
    if not pub.exists():
        v = Vapid.from_file(str(priv))
        raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        pub.write_text(base64.urlsafe_b64encode(raw).decode().rstrip("="))
    return pub.read_text().strip()


def save_subscription(session: Session, user: User, sub: dict, user_agent: str | None = None) -> PushSubscription:
    endpoint = sub.get("endpoint")
    keys = sub.get("keys") or {}
    if not endpoint or not str(endpoint).startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("invalid push subscription")
    row = session.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).scalar_one_or_none()
    if row is None:
        row = PushSubscription(user_id=user.id, endpoint=endpoint, p256dh=keys["p256dh"], auth=keys["auth"],
                               user_agent=(user_agent or "")[:300])
        session.add(row)
    else:  # same device re-subscribing (possibly another account on a shared phone)
        row.user_id, row.p256dh, row.auth, row.failures = user.id, keys["p256dh"], keys["auth"], 0
    session.flush()
    return row


def _send_webpush(sub: PushSubscription, payload: dict) -> int:
    """Send one push message; returns the HTTP status code. Isolated so tests can replace it."""
    from pywebpush import WebPushException, webpush

    priv, _ = _vapid_paths()
    vapid_public_key()  # ensure keys exist
    try:
        resp = webpush(subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                       data=json.dumps(payload), vapid_private_key=str(priv),
                       vapid_claims={"sub": get_settings().vapid_subject}, ttl=24 * 3600, timeout=10)
        return getattr(resp, "status_code", 201)
    except WebPushException as exc:
        return getattr(exc.response, "status_code", 500) if exc.response is not None else 500


def deliver_pending(session: Session, sender=None, max_attempts: int = 3) -> dict:
    """Push every pending notification to all of its user's subscribed devices."""
    sender = sender or _send_webpush
    counts = {"sent": 0, "failed": 0, "no_subscription": 0}
    pending = session.execute(select(Notification).where(Notification.push_status.in_(["pending", "failed"]),
                                                         Notification.push_attempts < max_attempts)).scalars().all()
    for n in pending:
        subs = session.execute(select(PushSubscription).where(PushSubscription.user_id == n.user_id)).scalars().all()
        if not subs:
            n.push_status = "no_subscription"
            counts["no_subscription"] += 1
            continue
        n.push_attempts += 1
        payload = {"title": n.title, "body": n.body, "url": n.url or "#/", "tag": n.dedupe_key, "id": n.id}
        ok = False
        for sub in subs:
            try:
                status = sender(sub, payload)
            except Exception as exc:  # network errors etc. — retried on the next tick
                log.warning("push failed: %s", exc)
                status = 500
            if status in (200, 201, 202):
                ok = True
                sub.last_success_at, sub.failures = utcnow(), 0
            elif status in (404, 410):
                session.delete(sub)  # subscription expired or app uninstalled
            else:
                sub.failures += 1
        n.push_status = "sent" if ok else "failed"
        counts["sent" if ok else "failed"] += 1
    return counts


def inbox(session: Session, user: User, limit: int = 50) -> list[dict]:
    rows = session.execute(select(Notification).where(Notification.user_id == user.id,
                                                      Notification.push_status != "disabled")
                           .order_by(Notification.created_at.desc()).limit(limit)).scalars().all()
    return [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "url": n.url,
             "created_at": n.created_at.isoformat(), "read": n.read_at is not None, "push_status": n.push_status}
            for n in rows]


def mark_read(session: Session, user: User, ids: list[int] | None = None) -> int:
    q = select(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    rows = session.execute(q).scalars().all()
    for n in rows:
        n.read_at = utcnow()
    return len(rows)


def tick(session: Session, now: dt.datetime | None = None, sender=None) -> dict:
    """Everything that should run every few minutes: settle, remind, summarise, push."""
    from sportpred.services.settlement import settle_open_slips

    now = now or utcnow()
    out = {"settlement": settle_open_slips(session, now)}
    out["scheduled"] = schedule_notifications(session, now)
    out["daily_summaries"] = daily_summaries(session, now)
    session.flush()
    out["push"] = deliver_pending(session, sender=sender)
    return out
