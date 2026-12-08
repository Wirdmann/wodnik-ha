import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from custom_components.wodnik import recorder_import
from custom_components.wodnik.history import meter_history
from custom_components.wodnik.models import Reading
from custom_components.wodnik.statistics_plan import water_statistics


def test_existing_statistic_renamed_without_new_identifier(monkeypatch):
    history = meter_history([
        Reading(date(2025, 1, 1), Decimal("4"), "Odczyt"),
        Reading(date(2025, 2, 1), Decimal("12"), "Odczyt"),
    ])
    sid = "test-service"
    key = sha256(sid.encode()).hexdigest()[:16]
    statistic_id = f"wodnik:fake_{key}_water"
    rows = water_statistics(history, datetime.now(timezone.utc))
    serial = [{"start": r["start"].isoformat(), "state": r["state"], "sum": r["sum"]} for r in rows]

    obj = recorder_import.WaterStatistics.__new__(recorder_import.WaterStatistics)
    obj.hass = object()
    obj.entry = SimpleNamespace(entry_id="fake")
    obj.coordinator = SimpleNamespace(data={"services": {
        sid: {"meter": {"reading": 12}, "history": history}
    }})
    obj.store = SimpleNamespace(async_load=AsyncMock(return_value={key: serial}),
                                async_save=AsyncMock())
    obj.stopped = False
    recorder = SimpleNamespace(async_add_executor_job=AsyncMock(
        return_value={statistic_id: [{"sum": 8, "state": 8}]}
    ))
    monkeypatch.setattr(recorder_import, "get_instance", lambda hass: recorder)
    add = Mock()
    monkeypatch.setattr(recorder_import, "async_add_external_statistics", add)

    asyncio.run(obj._import())

    add.assert_called_once()
    hass, metadata, imported_rows = add.call_args.args
    assert metadata["statistic_id"] == statistic_id
    assert metadata["name"] == "Wodnik – zużycie wody"
    assert metadata["unit_of_measurement"] == "m³"
    assert imported_rows == rows
    obj.store.async_save.assert_awaited_once_with({key: serial})
