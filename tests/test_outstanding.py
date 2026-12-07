from datetime import date
from decimal import Decimal
from bs4 import BeautifulSoup
import pytest

from custom_components.wodnik.api import parse_outstanding_rows, ParseError
from custom_components.wodnik.reminders import payment_positions

HTML = """<table><thead><tr id="TEST_DXHeadersRow0">
<th>#</th><th>Nr dokumentu</th><th>Termin płatności</th>
<th>Kwota należności</th><th>Pozostało do zapłaty</th></tr></thead>
<tbody><tr id="TEST_DXDataRow0">
<td><input type="checkbox"></td><td>FIK-100</td><td>21.01.2025</td>
<td>120,50</td><td>45,25</td><td><button>...</button></td>
</tr></tbody></table>"""


def test_real_column_layout_with_checkbox():
    table = BeautifulSoup(HTML, "html.parser").table
    rows = parse_outstanding_rows(table)
    assert rows == [["FIK-100", "21.01.2025", "120,50", "45,25"]]
    result = payment_positions({"documents_on_page": rows, "amount_due": Decimal("45.25")})
    assert result is not None
    assert result[0].due == date(2025, 1, 21)
    assert result[0].remaining == Decimal("45.25")
    assert result[0].original == Decimal("120.50")
    assert payment_positions({"documents_on_page": rows, "amount_due": Decimal("45.24")}) is None


def test_unknown_columns_rejected():
    table = BeautifulSoup(HTML.replace("Termin płatności", "Inne"), "html.parser").table
    with pytest.raises(ParseError):
        parse_outstanding_rows(table)
