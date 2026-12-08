import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from copy import deepcopy

from custom_components.wodnik import recorder_import

COSTS = {"Woda": Decimal("10.50"), "Ścieki": Decimal("11.00"),
         "Opłata stała (utrz.)": Decimal("2.00")}


def make_importer(monkeypatch, response=None):
    state = {}

    async def load():
        return deepcopy(state)

    async def save(value):
        state.clear()
        state.update(deepcopy(value))

    obj = recorder_import.AnalysisStatistics.__new__(recorder_import.AnalysisStatistics)
    obj.hass = object()
    obj.entry = SimpleNamespace(entry_id="fake")
    obj.coordinator = SimpleNamespace(data={
        "invoices": SimpleNamespace(first_date=date(2025, 1, 12)),
        "synced": datetime(2025, 9, 8, 12, tzinfo=timezone.utc),
        "cost_previous_month": COSTS,
    }, async_get_historical_analysis=AsyncMock(return_value=COSTS))
    if response is not None:
        obj.coordinator.async_get_historical_analysis.side_effect = response
    obj.store = SimpleNamespace(async_load=load, async_save=save)
    obj.stopped = False
    recorder = SimpleNamespace(async_add_executor_job=AsyncMock(return_value={}))
    monkeypatch.setattr(recorder_import, "get_instance", lambda hass: recorder)
    monkeypatch.setattr(recorder_import.asyncio, "sleep", AsyncMock())
    add = Mock()
    monkeypatch.setattr(recorder_import, "async_add_external_statistics", add)
    return obj, state, add


def test_batches_resume_without_duplicate_months(monkeypatch):
    obj, state, add = make_importer(monkeypatch)
    asyncio.run(obj._import())
    assert len(state["months"]) == 6
    assert obj.progress == {"confirmed_months": 6, "expected_months": 8, "blocked": False}
    assert obj.coordinator.async_get_historical_analysis.await_count == 6
    assert add.call_count == 3
    assert add.call_args_list[0].args[2][-1]["sum"] == 63
    asyncio.run(obj._import())
    assert len(state["months"]) == 8
    assert obj.coordinator.async_get_historical_analysis.await_count == 7
    assert add.call_args_list[3].args[2][-1]["sum"] == 84
    assert all(c.args[1]["unit_of_measurement"] == "PLN" for c in add.call_args_list)
    assert obj.progress["confirmed_months"] == 8
    asyncio.run(obj._import())
    assert obj.coordinator.async_get_historical_analysis.await_count == 7
    obj.coordinator.data["cost_previous_month"] = {**COSTS, "Woda": Decimal("11")}
    before = add.call_count
    asyncio.run(obj._import())
    assert obj.progress["blocked"]
    assert add.call_count == before


def test_empty_analysis_is_not_zero(monkeypatch):
    obj, state, add = make_importer(monkeypatch, [COSTS, {}])
    asyncio.run(obj._import())
    assert set(state["months"]) == {"2025-01"}
    assert obj.progress["blocked"]
    assert add.call_count == 3
    assert add.call_args_list[0].args[2][-1]["sum"] == 10.5
