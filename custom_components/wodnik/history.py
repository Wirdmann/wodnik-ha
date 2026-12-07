"""History summaries without inventing daily readings or exposing document IDs."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from collections.abc import Iterable

from .models import DataError, Invoice, Payment, Reading, UsageInterval, usage_intervals

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class BillingHistory:
    count: int
    first_date: date | None
    latest_date: date | None
    latest_amount: Decimal | None
    total: Decimal
    year_total: Decimal
    previous_year_total: Decimal
    month_total: Decimal
    previous_month_total: Decimal | None
    monthly: tuple[tuple[str, Decimal], ...]


def billing_history(records: Iterable[Invoice | Payment], today: date) -> BillingHistory:
    """Summarize all returned documents by issue or booking date.

    Months before the first known document are not presumed to be covered.
    These are document totals, not the physical dates of water consumption.
    """
    rows = sorted(
        ((r.issued, r.gross) if isinstance(r, Invoice) else (r.booked, r.amount)
         for r in records),
        key=lambda r: r[0],
    )
    if any(day > today or not amount.is_finite() for day, amount in rows):
        raise DataError("Niepoprawna data lub kwota w historii")
    months = {}
    if rows:
        year, month = rows[0][0].year, rows[0][0].month
        while (year, month) <= (today.year, today.month):
            months[(year, month)] = ZERO
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        for day, amount in rows:
            months[(day.year, day.month)] += amount
    previous = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return BillingHistory(
        count=len(rows),
        first_date=rows[0][0] if rows else None,
        latest_date=rows[-1][0] if rows else None,
        latest_amount=rows[-1][1] if rows else None,
        total=sum((amount for _, amount in rows), ZERO),
        year_total=sum((amount for (y, _), amount in months.items() if y == today.year), ZERO),
        previous_year_total=sum((amount for (y, _), amount in months.items() if y == today.year - 1), ZERO),
        month_total=months.get((today.year, today.month), ZERO),
        previous_month_total=months.get(previous),
        monthly=tuple((f"{y:04d}-{m:02d}", amount) for (y, m), amount in months.items()),
    )


@dataclass(frozen=True, slots=True)
class MeterHistory:
    readings: tuple[Reading, ...]
    intervals: tuple[UsageInterval, ...]
    known_volume: Decimal | None
    unknown_intervals: int

    @property
    def latest(self) -> Reading | None:
        return self.readings[-1] if self.readings else None

    @property
    def latest_interval(self) -> UsageInterval | None:
        return self.intervals[-1] if self.intervals else None


def meter_history(records: Iterable[Reading]) -> MeterHistory:
    """Keep original dates, and represent unknown consumption explicitly."""
    readings = tuple(sorted(records, key=lambda row: row.day))
    intervals = usage_intervals(readings)
    known = [interval.volume for interval in intervals if interval.volume is not None]
    return MeterHistory(
        readings, intervals,
        sum(known, ZERO) if known else None,
        sum(interval.volume is None for interval in intervals),
    )


def readings_payload(history: MeterHistory, limit: int = 36) -> list[dict]:
    """Bounded, JSON-compatible interval preview for entities."""
    if limit <= 0:
        raise ValueError("limit must be positive")
    return [
        {"start": row.start.isoformat(), "end": row.end.isoformat(),
         "days": row.days,
         "volume_m3": str(row.volume) if row.volume is not None else None,
         "litres_per_day": str(row.litres_per_day.quantize(Decimal("0.1")))
         if row.litres_per_day is not None else None,
         "reason": row.reason}
        for row in history.intervals[-limit:]
    ]
