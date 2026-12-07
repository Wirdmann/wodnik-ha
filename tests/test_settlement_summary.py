from datetime import date
from decimal import Decimal
from custom_components.wodnik.reminders import settlement_summary


def test_upcoming_payment():
    raw = {"amount_due": Decimal("45.25"), "documents_on_page": [
        ["FIK-100", "28.01.2025", "120.50", "45.25"]
    ]}
    result = settlement_summary(raw, date(2025, 1, 7))
    assert result == {"count": 1, "next_due": date(2025, 1, 28),
                      "days_until_due": 21, "overdue_amount": Decimal(0)}
    assert settlement_summary(raw, date(2025, 1, 28))["overdue_amount"] == 0
    assert settlement_summary(raw, date(2025, 1, 29))["overdue_amount"] == Decimal("45.25")


def test_settled_and_incomplete():
    assert settlement_summary({"amount_due": Decimal(0), "documents_on_page": []},
                              date(2025, 1, 1)) == {
        "count": 0, "next_due": None, "days_until_due": None, "overdue_amount": Decimal(0)
    }
    assert settlement_summary({"amount_due": Decimal(1), "documents_on_page": []}, date(2025, 1, 1)) is None
