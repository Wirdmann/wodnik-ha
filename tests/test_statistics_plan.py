from datetime import date, datetime, timezone
from decimal import Decimal

from custom_components.wodnik.history import meter_history
from custom_components.wodnik.models import Reading
from custom_components.wodnik.statistics_plan import water_statistics, compatible_extension

NOW = datetime(2025, 7, 1, tzinfo=timezone.utc)


def reading(day, value, status="Odczyt"):
    return Reading(day, Decimal(value), status)


def test_real_reading_dates_only():
    rows = [reading(date(2025, 1, 1), 10), reading(date(2025, 4, 1), 17)]
    stats = water_statistics(meter_history(rows), NOW)
    assert len(stats) == 2
    assert stats[0]["start"] == datetime(2024, 12, 31, 23, tzinfo=timezone.utc)
    assert stats[1]["start"] == datetime(2025, 3, 31, 22, tzinfo=timezone.utc)
    assert stats[1]["sum"] == 7


def test_uncertain_meter_change_blocks_import():
    rows = [reading(date(2025, 1, 1), 10), reading(date(2025, 2, 1), 1, "Montaż")]
    assert water_statistics(meter_history(rows), NOW) == ()


def test_corrected_history_requires_review():
    old = [{"sum": 0}, {"sum": 10}]
    assert compatible_extension(old, old + [{"sum": 15}])
    assert not compatible_extension(old, [{"sum": 0}, {"sum": 9}])
    assert not compatible_extension(old, old[:1])


def test_water_statistic_names_without_technical_suffix():
    from custom_components.wodnik.statistics_plan import water_statistic_names
    meter = {"meter": {"reading": 5}}
    other = {"meter": None}
    assert water_statistic_names({"abc": meter, "other": other}) == {
        "abc": "Wodnik – zużycie wody"
    }
    assert water_statistic_names({"xyz": meter, "abc": meter, "other": other}) == {
        "abc": "Wodnik – zużycie wody 1", "xyz": "Wodnik – zużycie wody 2"
    }
