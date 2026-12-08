"""Prepare conservative external recorder statistics from original reading dates."""
from datetime import datetime, time, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from .history import MeterHistory

WARSAW = ZoneInfo("Europe/Warsaw")


def water_statistics(history: MeterHistory, now: datetime):
    """Cumulative measured volume, anchored at the first available reading.

    A sample is dated at local midnight of its reading day (actual hour
    unknown). Never spread a delta over days or bridge uncertain intervals.
    Return no series if any interval is unknown or history is incomplete.
    """
    if now.tzinfo is None:
        raise ValueError("timezone-aware time required")
    if len(history.readings) < 2 or history.unknown_intervals:
        return ()
    total = Decimal(0)
    rows = []
    for index, reading in enumerate(history.readings):
        start = datetime.combine(reading.day, time.min, tzinfo=WARSAW).astimezone(timezone.utc)
        if start >= now:
            return ()
        if index:
            volume = history.intervals[index - 1].volume
            if volume is None or volume < 0:
                return ()
            total += volume
        rows.append({"start": start, "state": float(total), "sum": float(total)})
    return tuple(rows)


def compatible_extension(previous, proposed):
    """Block removed or corrected historical points; never silently mix series."""
    return len(proposed) >= len(previous) and tuple(proposed[:len(previous)]) == tuple(previous)


def water_statistic_names(services):
    """Human-readable labels; numbering uses all detected meters, not only imported ones."""
    meters = sorted(sid for sid, detail in services.items() if detail.get("meter") is not None)
    return {
        sid: "Wodnik – zużycie wody" + (f" {index}" if len(meters) > 1 else "")
        for index, sid in enumerate(meters, 1)
    }
