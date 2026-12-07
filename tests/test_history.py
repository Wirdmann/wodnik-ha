from datetime import date
from decimal import Decimal

from custom_components.wodnik.history import billing_history, meter_history, readings_payload
from custom_components.wodnik.models import Invoice, Payment, Reading


def test_billing_history_months_and_year_boundary():
    rows = [
        Invoice.from_row(["FIK-1", "5.11.2024", "20.11.2024", "100", "8", "108"]),
        Invoice.from_row(["FIK-2", "5.01.2025", "20.01.2025", "50", "4", "54"]),
    ]
    history = billing_history(rows, date(2025, 1, 25))
    assert history.monthly == (("2024-11", Decimal(108)), ("2024-12", Decimal(0)), ("2025-01", Decimal(54)))
    assert history.year_total == Decimal(54)
    assert history.previous_year_total == Decimal(108)
    assert history.previous_month_total == Decimal(0)
    assert history.latest_date == date(2025, 1, 5)


def test_no_assumption_before_first_payment():
    row = Payment.from_row(["FIK-3", "5.01.2025", "20", "0"])
    history = billing_history([row], date(2025, 1, 25))
    assert history.previous_month_total is None


def test_empty_history():
    history = billing_history([], date(2025, 1, 25))
    assert history.count == 0
    assert history.latest_amount is None
    assert not history.monthly


def test_meter_history_preserves_dates_and_unknown_intervals():
    rows = [
        Reading(date(2024, 1, 1), Decimal(90), "Odczyt"),
        Reading(date(2024, 1, 11), Decimal(95), "Odczyt"),
        Reading(date(2024, 1, 21), Decimal(1), "Montaż"),
        Reading(date(2024, 1, 31), Decimal(4), "Odczyt"),
    ]
    history = meter_history(reversed(rows))
    assert history.known_volume == Decimal(8)
    assert history.unknown_intervals == 1
    assert history.latest == rows[-1]
    result = readings_payload(history, limit=2)
    assert result[0]["volume_m3"] is None
    assert result[1]["volume_m3"] == "3"
    assert result[1]["litres_per_day"] == "300.0"
    assert result[1]["end"] == "2024-01-31"


def test_single_reading_does_not_imply_zero_usage():
    history = meter_history([Reading(date(2024, 1, 1), Decimal(1), "Montaż")])
    assert history.known_volume is None
    assert history.latest_interval is None
