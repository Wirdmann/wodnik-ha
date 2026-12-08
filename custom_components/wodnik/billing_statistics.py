"""Signed, cumulative PLN totals. Dates refer to documents, not consumption."""
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from .models import DataError, Invoice, Payment

WARSAW = ZoneInfo("Europe/Warsaw")
CENT = Decimal("0.01")


def billing_statistics(records, now, model):
    """Aggregate same-day documents, retaining corrections and an explicit zero baseline."""
    if model not in (Invoice, Payment) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Invalid billing statistics input")
    today = now.astimezone(WARSAW).date()
    totals = {}
    for row in records:
        if not isinstance(row, model):
            raise DataError("Niepoprawny typ dokumentu")
        day, amount = (row.issued, row.gross) if model is Invoice else (row.booked, row.amount)
        if day > today or not amount.is_finite() or amount != amount.quantize(CENT):
            raise DataError("Niepoprawna data lub kwota dokumentu")
        totals[day] = totals.get(day, Decimal(0)) + amount
    if not totals:
        return ()
    # The first document must contribute its full amount to the change in sum.
    # The zero sample immediately before the first document is only a series baseline.
    first = min(totals)
    baseline = datetime.combine(first, time.min, tzinfo=WARSAW).astimezone(timezone.utc) - timedelta(hours=1)
    rows = [{"start": baseline, "state": 0.0, "sum": 0.0}]
    running = Decimal(0)
    for day, amount in sorted(totals.items()):
        start = datetime.combine(day, time.min, tzinfo=WARSAW).astimezone(timezone.utc)
        if start >= now:
            return ()
        running += amount
        rows.append({"start": start, "state": float(running), "sum": float(running)})
    return tuple(rows)


def compatible_billing_extension(previous, proposed):
    """Allow append and additions/corrections on the last recorded document day only.

    Earlier changed or missing dates require review, rather than silently rewriting
    the existing historical cumulative series.
    """
    if not previous:
        return True
    if len(proposed) < len(previous) or not proposed:
        return False
    if tuple(previous) == tuple(proposed[:len(previous)]):
        return True
    return (len(previous) >= 2
            and tuple(previous[:-1]) == tuple(proposed[:len(previous)-1])
            and previous[-1]["start"] == proposed[len(previous)-1]["start"])
