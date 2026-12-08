from datetime import date, datetime, timezone
from decimal import Decimal
import pytest

from custom_components.wodnik.cost_history import normalize_costs, closed_months, monthly_cost_rows, component_value
from custom_components.wodnik.models import DataError


def test_known_labels_and_missing_component():
    assert normalize_costs({"Opłata stała (utrz.)": Decimal("2.17")}) == {
        "water": Decimal("0.00"), "sewage": Decimal("0.00"), "fixed": Decimal("2.17")
    }
    assert component_value({"Woda": Decimal("10.00")}, "water") == Decimal("10.00")
    assert component_value({"Inna": Decimal("1.00")}, "water") is None
    with pytest.raises(DataError):
        normalize_costs({})
    with pytest.raises(DataError):
        normalize_costs({"Woda": Decimal("1"), "Inna": Decimal("2")})


def test_months_and_contiguous_data():
    months = closed_months(date(2024, 12, 12), date(2025, 3, 8))
    assert [m[0] for m in months] == ["2024-12", "2025-01", "2025-02"]
    cache = {"2024-12": {"water": "12.30", "sewage": "13.00", "fixed": "2.00"},
             "2025-02": {"water": "15.00", "sewage": "16.00", "fixed": "2.00"}}
    rows = monthly_cost_rows(months, cache)
    assert [r["sum"] for r in rows["water"]] == [0, 12.30]
    assert rows["water"][1]["start"] == datetime(2024, 12, 30, 23, tzinfo=timezone.utc)
    cache["2025-01"] = {"water": "1.20", "sewage": "2.00", "fixed": "2.00"}
    rows = monthly_cost_rows(months, cache)
    assert [r["sum"] for r in rows["water"]] == [0, 12.30, 13.50, 28.50]
    assert [r["sum"] for r in rows["fixed"]] == [0, 2, 4, 6]
    assert monthly_cost_rows(months, {}) == {}
