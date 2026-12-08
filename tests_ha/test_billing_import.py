import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from custom_components.wodnik import recorder_import
from custom_components.wodnik.models import Invoice, Payment


def test_separate_billing_histories(monkeypatch):
    obj = recorder_import.BillingStatistics.__new__(recorder_import.BillingStatistics)
    obj.hass = object()
    obj.entry = SimpleNamespace(entry_id="fake")
    obj.coordinator = SimpleNamespace(data={
        "invoice_documents": [Invoice("fake", date(2025, 1, 2), date(2025, 1, 20),
                                      Decimal("100"), Decimal("8"), Decimal("108"))],
        "payment_documents": [Payment("fake", date(2025, 1, 3), Decimal("50"), Decimal(0))],
    })
    obj.store = SimpleNamespace(async_load=AsyncMock(return_value=None), async_save=AsyncMock())
    obj.stopped = False
    recorder = SimpleNamespace(async_add_executor_job=AsyncMock(return_value={}))
    monkeypatch.setattr(recorder_import, "get_instance", lambda hass: recorder)
    add = Mock()
    monkeypatch.setattr(recorder_import, "async_add_external_statistics", add)
    asyncio.run(obj._import())
    assert add.call_count == 2
    first, second = [call.args for call in add.call_args_list]
    assert first[1]["statistic_id"] == "wodnik:fake_invoice_cost"
    assert second[1]["statistic_id"] == "wodnik:fake_payments"
    assert all(call[1]["unit_of_measurement"] == "PLN" for call in (first, second))
    assert first[2][-1]["sum"] == 108
    assert second[2][-1]["sum"] == 50
    assert first[2][0]["sum"] == second[2][0]["sum"] == 0
