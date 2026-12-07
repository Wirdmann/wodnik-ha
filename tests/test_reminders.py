from datetime import date, datetime
from decimal import Decimal

from custom_components.wodnik.models import Invoice
from custom_components.wodnik.reminders import (
    new_invoices, reading_slot, payment_positions, payment_events,
)


def test_invoice_baseline_and_no_repeat():
    first = Invoice.from_row(["FIK-1", "1.01.2025", "20.01.2025", "100", "8", "108"])
    second = Invoice.from_row(["FIK-2", "1.02.2025", "20.02.2025", "100", "8", "108"])
    seen, new = new_invoices(None, [first])
    assert not new
    seen, new = new_invoices(seen, [first, second])
    assert new == [second]
    assert new_invoices(seen, [first, second])[1] == []


def test_reminders_disabled_by_default():
    assert reading_slot(datetime(2025, 2, 1, 10), date(2025, 1, 1), {}) is None


def test_short_month_and_time():
    options = {"reading_reminder": True, "reading_day": 31}
    assert reading_slot(datetime(2025, 2, 28, 7), date(2025, 1, 31), options) is None
    assert reading_slot(datetime(2025, 2, 28, 8), date(2025, 1, 31), options) == "2025-02:0"


def test_repeated_slots_and_stop():
    options = {"reading_reminder": True, "reading_repeat": 3}
    assert reading_slot(datetime(2025, 2, 1, 8), date(2025, 1, 1), options) == "2025-02:0"
    assert reading_slot(datetime(2025, 2, 4, 8), date(2025, 1, 1), options) == "2025-02:1"
    assert reading_slot(datetime(2025, 2, 4, 8), date(2025, 2, 2), options) is None


def test_incomplete_payments_rejected():
    raw = {"amount_due": Decimal(20), "documents_on_page": []}
    assert payment_positions(raw) is None


def test_payment_threshold_and_deduplication():
    raw = {"amount_due": Decimal(20), "documents_on_page": [
        ["FIK-3", "1.02.2025", "20.02.2025", "108", "20"],
    ]}
    rows = payment_positions(raw)
    assert rows is not None
    options = {"remind_7": True, "remind_3": True, "remind_1": True, "remind_overdue": True}
    events, seen = payment_events(rows, date(2025, 2, 18), options, [])
    assert [event[2] for event in events] == ["3"]
    assert not payment_events(rows, date(2025, 2, 18), options, seen)[0]
    events, seen = payment_events(rows, date(2025, 2, 19), options, seen)
    assert [event[2] for event in events] == ["1"]
    events, seen = payment_events(rows, date(2025, 2, 21), options, seen)
    assert [event[2] for event in events] == ["overdue"]
