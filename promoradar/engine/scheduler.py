"""Peak-hour BRT scheduler and flash-deal bypass logic."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo

    BRT_TZ = ZoneInfo("America/Sao_Paulo")
except Exception:
    BRT_TZ = timezone(timedelta(hours=-3))

PEAK_SLOTS_BRT: tuple[tuple[int, int], ...] = (
    (8, 30),
    (12, 15),
    (18, 30),
    (21, 0),
)


def next_peak_slot(now_utc: datetime | None = None) -> datetime:
    """Return the next Brazilian peak engagement window converted to UTC."""
    ref_utc = now_utc or datetime.now(timezone.utc)
    if ref_utc.tzinfo is None:
        ref_utc = ref_utc.replace(tzinfo=timezone.utc)
    local = ref_utc.astimezone(BRT_TZ)

    for day_offset in (0, 1):
        base_date = (local + timedelta(days=day_offset)).date()
        for hour, minute in PEAK_SLOTS_BRT:
            candidate = datetime(
                base_date.year,
                base_date.month,
                base_date.day,
                hour,
                minute,
                tzinfo=BRT_TZ,
            )
            if candidate > local + timedelta(minutes=2):
                return candidate.astimezone(timezone.utc)

    return (ref_utc + timedelta(hours=3)).astimezone(timezone.utc)


def should_post_immediately(score: float, is_historical_low: bool, flash_threshold: float) -> bool:
    """Flash deals and historical lows bypass the peak-hour queue."""
    return is_historical_low or score >= flash_threshold
