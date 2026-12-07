from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import asyncio

from custom_components.wodnik.config_flow import WodnikOptionsFlow, OPTION_GROUPS
from custom_components.wodnik.sensor import device, daily_average, tariff_unit
from custom_components.wodnik.binary_sensor import WodnikOutstanding


class Flow(WodnikOptionsFlow):
    def __init__(self, options):
        self._entry = SimpleNamespace(options=options)
        self.hass = SimpleNamespace(services=SimpleNamespace(
            async_services=lambda: {"notify": {"mobile_app_test_phone": object()}}
        ))

    @property
    def config_entry(self):
        return self._entry

    def async_show_form(self, **kwargs):
        return kwargs

    def async_create_entry(self, **kwargs):
        return kwargs


def test_option_defaults_and_saved_values():
    flow = Flow({})
    form = asyncio.run(flow.async_step_init())
    schema = form["data_schema"]
    nested = schema({group: {} for group in OPTION_GROUPS})
    assert nested["general"]["scan_hours"] == "6"
    assert nested["reading"]["reading_day"] == 1
    assert nested["reading"]["reading_repeat"] == "3"
    assert nested["reading"]["reading_time"] == "08:00"
    result = asyncio.run(flow.async_step_init(nested))["data"]
    assert result["scan_hours"] == 6
    assert result["reading_repeat"] == 3
    assert result["reading_time"] == "08:00:00"
    assert not result["reading_reminder"]
    assert not result["import_statistics"]


def test_existing_flat_options_are_preserved():
    flow = Flow({"scan_hours": 12, "reading_day": 17, "reading_time": "19:30:00",
                 "notify_mobile": True, "mobile_targets": ["mobile_app_test_phone"],
                 "notify_new_invoice": True})
    schema = asyncio.run(flow.async_step_init())["data_schema"]
    nested = schema({group: {} for group in OPTION_GROUPS})
    result = asyncio.run(flow.async_step_init(nested))["data"]
    assert result["scan_hours"] == 12
    assert result["reading_day"] == 17
    assert result["reading_time"] == "19:30:00"
    assert result["mobile_targets"] == ["mobile_app_test_phone"]
    assert result["notify_new_invoice"]


def test_device_names_and_stable_identifier():
    entry = SimpleNamespace(entry_id="fake", runtime_data=SimpleNamespace(
        data={"services": {"123": {"meter": {"reading": 5}}}}
    ))
    assert device(entry)["name"] == "Wodnik – Rozliczenia"
    d = device(entry, "123")
    assert d["name"] == "Wodnik – Wodomierz"
    import hashlib
    assert d["identifiers"] == {("wodnik", "fake_" + hashlib.sha256(b"123").hexdigest()[:16])}
    entry.runtime_data.data["services"]["456"] = {"meter": {"reading": 10}}
    assert device(entry, "123")["name"] == "Wodnik – Wodomierz 1"
    assert device(entry, "456")["name"] == "Wodnik – Wodomierz 2"


def test_display_values():
    detail = {"history": SimpleNamespace(latest_interval=SimpleNamespace(
        litres_per_day=Decimal(8000) / Decimal(30)
    )), "tariffs": {"water": {"unit": "m³"}, "fixed": {"unit": "doba"}}}
    assert daily_average(detail) == Decimal("266.7")
    assert tariff_unit(detail, "water") == "PLN/m³"
    assert tariff_unit(detail, "fixed") == "PLN/d"
    assert tariff_unit(detail, "sewage") is None
