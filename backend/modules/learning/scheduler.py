"""Versioned product rules. These intervals are not a memory probability model."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

VERSION = "review_rule_v1"
INTERVALS = (1, 3, 7, 14, 30)


def next_interval(streak: int, grade: str, used_hint: bool | None) -> tuple[int, int]:
    if grade not in ("not_recalled", "partial", "independent") or not 0 <= streak <= 5:
        raise ValueError("Invalid review input")
    following = min(streak + 1, 5) if grade == "independent" and used_hint is False else 0
    return following, INTERVALS[max(following - 1, 0)]


def local_morning(day: date, timezone_name: str) -> datetime:
    zone = ZoneInfo(timezone_name)
    local = datetime.combine(day, time(9), zone)
    # Resolve a rare nonexistent local time forward, never silently backward.
    for _ in range(1441):
        restored = local.astimezone(timezone.utc).astimezone(zone)
        if restored.replace(tzinfo=None) == local.replace(tzinfo=None):
            return local.astimezone(timezone.utc)
        local += timedelta(minutes=1)
    raise ValueError("No valid local time")


def schedule(now: datetime, timezone_name: str, requested: date | None = None,
             interval: int | None = None) -> datetime:
    if now.tzinfo is None:
        raise ValueError("Timezone-aware server time required")
    today = now.astimezone(ZoneInfo(timezone_name)).date()
    if interval is not None:
        if interval not in INTERVALS:
            raise ValueError("Invalid interval")
        return local_morning(today + timedelta(days=interval), timezone_name)
    if requested is None:
        return now
    if not today < requested <= today + timedelta(days=365):
        raise ValueError("Choose tomorrow through the next 365 days")
    return local_morning(requested, timezone_name)
