from datetime import date
from decimal import Decimal
import pytest

from custom_components.wodnik.models import (
    DataError, Invoice, Outstanding, Payment, Reading,
    invoice_total, next_due, parse_amount, payment_total, usage_intervals,
)


def test_invoice_and_payment_periods():
    invoices = [
        Invoice.from_row(["FIK-1", "1.01.2024", "20.01.2024", "100,00", "8,00", "108,00"]),
        Invoice.from_row(["FIK-2", "1.02.2024", "20.02.2024", "200,00", "16,00", "216,00"]),
    ]
    payments = [Payment.from_row(["TEST-1", "31.01.2024", "100,00", "0,00"])]
    assert invoice_total(invoices, date(2024, 1, 1), date(2024, 1, 31)) == Decimal("108")
    assert payment_total(payments, date(2024, 1, 1), date(2024, 1, 31)) == Decimal("100")


def test_outstanding_due_date_is_not_overdue_until_next_day():
    item = Outstanding.from_row(["FIK-3", "1.01.2024", "20.01.2024", "50,00", "20,00"])
    settled = Outstanding.from_row(["FIK-4", "1.01.2024", "10.01.2024", "50,00", "0,00"])
    assert not item.is_overdue(date(2024, 1, 20))
    assert item.is_overdue(date(2024, 1, 21))
    assert next_due([item, settled]) == item


def reading(day, value, status="podane w IBO"):
    return Reading(date(2024, 1, day), Decimal(value), status)


def test_interval_and_daily_average():
    intervals = usage_intervals([reading(11, "15"), reading(1, "10")])
    assert intervals[0].volume == Decimal("5")
    assert intervals[0].days == 10
    assert intervals[0].litres_per_day == Decimal("500")


def test_meter_change_never_bridges_old_and_new_counter():
    intervals = usage_intervals([
        reading(1, "400"),
        reading(10, "2", "Montaż wodomierza"),
        reading(20, "7"),
    ])
    assert intervals[0].volume is None
    assert intervals[0].reason == "meter_change"
    assert intervals[1].volume == Decimal("5")


def test_mount_even_when_new_meter_has_higher_value():
    result = usage_intervals([reading(1, "1"), reading(2, "50", "Montaż wodomierza")])
    assert result[0].volume is None


def test_unexplained_decrease_is_not_counted_as_consumption():
    result = usage_intervals([reading(1, "90"), reading(2, "2")])
    assert result[0].volume is None
    assert result[0].reason == "counter_decrease"


def test_same_day_is_ambiguous():
    result = usage_intervals([reading(1, "1"), reading(2, "2"), reading(2, "3"), reading(3, "4")])
    assert all(interval.volume is None for interval in result)


def test_zero_consumption_is_valid():
    result = usage_intervals([reading(1, "5"), reading(2, "5")])
    assert result[0].volume == Decimal("0")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "", "abc"])
def test_invalid_amount(value):
    with pytest.raises(DataError):
        parse_amount(value)


def test_empty_history():
    assert usage_intervals([]) == ()
