from datetime import date

import pytest

from custom_components.wodnik.outages import NoticeError, matching_notices, parse_notices


def test_sections_and_dates():
    rows = parse_notices("<h3>Prace planowane</h3><h4>ul. Testowa – 3.02.2025</h4>"
                         "<h3>Awarie</h3><h4>Awaria ul. Testowa 4.02.2025</h4>"
                         "<h4>Awaria ul. Testowawska</h4><h3>Inne</h3><h4>Nie komunikat</h4>")
    assert [row.kind for row in rows] == ["planned", "failure", "failure"]
    assert rows[0].published_date == date(2025, 2, 3)
    assert rows[2].published_date is None
    assert len(matching_notices(rows, ["TESTOWA"])) == 2
    assert matching_notices(rows, []) == ()


def test_confirmed_empty_sections():
    assert parse_notices("<h3>Prace planowane</h3><h3>Awarie</h3>") == ()


def test_unrecognized_page_is_not_no_notices():
    with pytest.raises(NoticeError):
        parse_notices("<h1>Blad serwera</h1>")
