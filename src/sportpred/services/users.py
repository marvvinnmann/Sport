"""User preferences, responsible-gambling limits and time-zone helpers for the Android app."""

from __future__ import annotations

import copy
import datetime as dt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sportpred.db import User

PROVIDER_TZ = ZoneInfo("Europe/London")  # football-data.co.uk kick-off times are UK local time

DEFAULT_USER_SETTINGS: dict = {
    "notifications": {
        "reminders": True,         # before a tracked event
        "reminder_minutes": 60,
        "kickoff": True,           # at the scheduled kick-off (no live status provider yet)
        "results": True,           # a leg of a multiple is settled
        "settled": True,           # a slip is settled
        "daily_summary": False,    # evening overview
        "data_changes": True,      # postponed / rescheduled / cancelled tracked event
    },
    "bankroll": 1000.0,            # virtual units used for stake suggestions
    "default_stake": 10.0,
    "limits": {                    # optional self-limits on VIRTUAL stakes (responsible use)
        "daily_stake": None,
        "monthly_stake": None,
        "max_open_slips": None,
    },
}

NOTIFICATION_KINDS = {"reminder": "reminders", "kickoff": "kickoff", "result": "results", "settled": "settled",
                      "daily_summary": "daily_summary", "data_change": "data_changes", "test": None}


def user_settings(user: User) -> dict:
    """Defaults merged with the user's stored settings (stored values win)."""
    merged = copy.deepcopy(DEFAULT_USER_SETTINGS)
    stored = user.settings or {}
    for key, value in stored.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def update_user_settings(user: User, changes: dict) -> dict:
    current = user_settings(user)
    for key, value in (changes or {}).items():
        if key not in DEFAULT_USER_SETTINGS:
            raise ValueError(f"unknown setting {key!r}")
        if isinstance(DEFAULT_USER_SETTINGS[key], dict):
            if not isinstance(value, dict):
                raise ValueError(f"{key} must be an object")
            unknown = set(value) - set(DEFAULT_USER_SETTINGS[key])
            if unknown:
                raise ValueError(f"unknown {key} setting(s): {sorted(unknown)}")
            current[key].update(value)
        else:
            current[key] = value
    _validate(current)
    user.settings = current  # assign a new object so SQLAlchemy notices the change
    return current


def _validate(s: dict) -> None:
    if not (0 < float(s["bankroll"]) <= 1e9):
        raise ValueError("bankroll must be positive")
    if not (0 < float(s["default_stake"]) <= float(s["bankroll"])):
        raise ValueError("default stake must be positive and not above the bankroll")
    mins = int(s["notifications"]["reminder_minutes"])
    if not (5 <= mins <= 24 * 60):
        raise ValueError("reminder_minutes must be between 5 and 1440")
    for k, v in s["limits"].items():
        if v is not None and float(v) <= 0:
            raise ValueError(f"limit {k} must be positive or empty")


def valid_timezone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown time zone {name!r}") from exc
    return name


def kickoff_utc(date: dt.date | dt.datetime, kickoff: str | None) -> dt.datetime:
    """Provider date + 'HH:MM' (UK local time) -> naive UTC datetime. Missing time -> 15:00 UK."""
    if isinstance(date, dt.datetime):
        date = date.date()
    try:
        hh, mm = (int(x) for x in str(kickoff).split(":")[:2])
    except (ValueError, AttributeError):
        hh, mm = 15, 0
    local = dt.datetime.combine(date, dt.time(hh, mm), tzinfo=PROVIDER_TZ)
    return local.astimezone(dt.UTC).replace(tzinfo=None)


def to_user_time(utc_naive: dt.datetime, tz_name: str) -> dt.datetime:
    return utc_naive.replace(tzinfo=dt.UTC).astimezone(ZoneInfo(tz_name))


def format_user_time(utc_naive: dt.datetime, tz_name: str) -> str:
    return to_user_time(utc_naive, tz_name).strftime("%a %d %b %H:%M")
