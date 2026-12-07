"""Pure, offline notification planning. No writes to IBO."""
from calendar import monthrange
from datetime import date, datetime, time
from hashlib import sha256
from decimal import Decimal

from .models import Outstanding, DataError


def document_key(number):
    if not isinstance(number, str) or not number.strip():
        raise DataError("Brak identyfikatora dokumentu")
    return sha256(number.strip().encode()).hexdigest()


def new_invoices(previous, documents):
    current = {document_key(row.number): row for row in documents}
    if len(current) != len(documents):
        raise DataError("Powtorzony identyfikator faktury")
    seen = set(previous or ())
    new = [] if previous is None else [row for key, row in current.items() if key not in seen]
    combined = sorted(seen | current.keys())
    if len(combined) > 10000:
        raise DataError("Limit historii powiadomien")
    return combined, new


def reading_slot(now, last_reading, options):
    """Return one current monthly reminder slot or None.

    Missed slots are not sent in a burst; a reading from the current
    calendar month satisfies the optional stop rule.
    """
    if not options.get("reading_reminder", False) or last_reading is None:
        return None
    today = now.date()
    if last_reading > today:
        return None
    if options.get("reading_stop", True) and last_reading >= today.replace(day=1):
        return None
    day = min(int(options.get("reading_day", 1)), monthrange(today.year, today.month)[1])
    start = today.replace(day=day)
    if today < start:
        return None
    reminder_time = time.fromisoformat(options.get("reading_time", "08:00:00"))
    repeat = int(options.get("reading_repeat", 3))
    elapsed = (today - start).days
    if repeat == 0:
        slot = 0
    else:
        slot = elapsed // repeat
    if now.time() < reminder_time:
        if repeat == 0 or elapsed % repeat == 0:
            return None
    return f"{start:%Y-%m}:{slot}"


def payment_positions(outstanding):
    """Only trust a first-page list if its positive amounts reconcile."""
    try:
        rows = [Outstanding.from_row(row) for row in outstanding["documents_on_page"]]
        if any(row.remaining < 0 or row.original < row.remaining for row in rows):
            return None
        rows = [row for row in rows if row.remaining > 0]
        if sum((row.remaining for row in rows), 0) != outstanding["amount_due"]:
            return None
        keys = [(document_key(row.number), row.due) for row in rows]
        if len(set(keys)) != len(keys):
            return None
        return rows
    except (DataError, KeyError, TypeError):
        return None


def payment_events(rows, today, options, seen):
    """One most urgent enabled threshold per position; no old-threshold replay."""
    if rows is None:
        return [], set(seen)
    seen = set(seen)
    events = []
    for row in rows:
        days = (row.due - today).days
        stages = ["overdue"] if days < 0 and options.get("remind_overdue") else []
        if days >= 0:
            stages = [str(n) for n in (1, 3, 7) if days <= n and options.get(f"remind_{n}")]
        if not stages:
            continue
        stage = stages[0]
        prefix = f"{document_key(row.number)}:{row.due.isoformat()}:"
        key = prefix + stage
        if key in seen:
            continue
        events.append((key, row, stage))
        consumed = ("overdue", "1", "3", "7") if stage == "overdue" else (
            str(n) for n in (1, 3, 7) if n >= int(stage)
        )
        seen.update(prefix + s for s in consumed)
    if len(seen) > 40000:
        raise DataError("Limit przypomnien o platnosciach")
    return events, seen


def settlement_summary(outstanding, today):
    """Do not present an incomplete list as a settled account."""
    rows = payment_positions(outstanding)
    if rows is None:
        return None
    earliest = min((row.due for row in rows), default=None)
    return {
        "count": len(rows),
        "next_due": earliest,
        "days_until_due": (earliest - today).days if earliest else None,
        "overdue_amount": sum((row.remaining for row in rows if row.due < today), Decimal(0)),
    }
