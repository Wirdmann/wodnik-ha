from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from custom_components.wodnik.billing_statistics import billing_statistics, compatible_billing_extension
from custom_components.wodnik.models import DataError, Invoice, Payment

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)


def invoice(day, amount):
    return Invoice("fixture", day, day, Decimal(0), Decimal(0), Decimal(amount))


def payment(day, amount):
    return Payment("fixture", day, Decimal(amount), Decimal(0))


def test_invoice_sum_and_baseline():
    rows = billing_statistics([
        invoice(date(2025, 12, 31), "12.34"),
        invoice(date(2026, 1, 1), "50.00"),
        invoice(date(2026, 1, 1), "1.25"),
        invoice(date(2026, 2, 1), "-5.00"),
    ], NOW, Invoice)
    assert [r["sum"] for r in rows] == [0, 12.34, 63.59, 58.59]
    assert rows[2]["start"] == datetime(2025, 12, 31, 23, tzinfo=timezone.utc)
    assert rows[0]["start"] < rows[1]["start"]


def test_separate_payment_series():
    rows = billing_statistics([payment(date(2025, 7, 1), "60.00")], NOW, Payment)
    assert [r["sum"] for r in rows] == [0, 60]
    assert rows[1]["start"] == datetime(2025, 6, 30, 22, tzinfo=timezone.utc)


def test_empty_future_and_wrong_type():
    assert billing_statistics([], NOW, Invoice) == ()
    with pytest.raises(DataError):
        billing_statistics([invoice(date(2027, 1, 1), "1")], NOW, Invoice)
    with pytest.raises(DataError):
        billing_statistics([payment(date(2025, 1, 1), "1")], NOW, Invoice)
    with pytest.raises(DataError):
        billing_statistics([invoice(date(2025, 1, 1), "1.001")], NOW, Invoice)


def test_extension_and_last_date_adjustment():
    old = [{"start": "a", "sum": 0}, {"start": "b", "sum": 1}, {"start": "c", "sum": 3}]
    assert compatible_billing_extension(old, old + [{"start": "d", "sum": 4}])
    assert compatible_billing_extension(old, old[:-1] + [{"start": "c", "sum": 4}])
    assert not compatible_billing_extension(old, old[:1] + [{"start": "b", "sum": 2}, old[-1]])
    assert not compatible_billing_extension(old, old[:-1])
