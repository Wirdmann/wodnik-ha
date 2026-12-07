import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from custom_components.wodnik.notifications import WodnikNotifications


def make_notifications(options, targets=("mobile_app_one", "mobile_app_two")):
    service_calls = AsyncMock()
    service_registry = SimpleNamespace(
        async_services=lambda: {"notify": {t: object() for t in targets}},
        async_call=service_calls,
    )
    obj = WodnikNotifications.__new__(WodnikNotifications)
    obj.hass = SimpleNamespace(services=service_registry)
    obj.entry = SimpleNamespace(entry_id="fake", options=options)
    obj.state = {"invoices": ["baseline"], "payments": ["baseline"]}
    obj.store = SimpleNamespace(async_save=AsyncMock())
    obj.stopped = False
    obj._last_test = None
    return obj, service_calls


def test_selected_channels_only_and_no_state_change():
    obj, calls = make_notifications({
        "notify_panel": True, "notify_mobile": True,
        "mobile_targets": ["mobile_app_one", "mobile_app_two"],
    })
    asyncio.run(obj.async_test_notification())
    assert calls.await_count == 3
    assert [c.args[:2] for c in calls.await_args_list] == [
        ("persistent_notification", "create"),
        ("notify", "mobile_app_one"), ("notify", "mobile_app_two"),
    ]
    assert all("testowe" in c.args[2]["title"] for c in calls.await_args_list)
    assert obj.state == {"invoices": ["baseline"], "payments": ["baseline"]}
    obj.store.async_save.assert_not_awaited()


def test_no_channels():
    obj, calls = make_notifications({"notify_panel": False, "notify_mobile": False})
    with pytest.raises(HomeAssistantError):
        asyncio.run(obj.async_test_notification())
    calls.assert_not_awaited()


def test_missing_device_is_not_success():
    obj, calls = make_notifications({
        "notify_panel": False, "notify_mobile": True,
        "mobile_targets": ["mobile_app_missing"],
    })
    with pytest.raises(HomeAssistantError, match="niedostępne: 1"):
        asyncio.run(obj.async_test_notification())
    calls.assert_not_awaited()


def test_service_failure_and_other_channels_still_called():
    obj, calls = make_notifications({
        "notify_panel": True, "notify_mobile": True,
        "mobile_targets": ["mobile_app_one"],
    })
    calls.side_effect = [RuntimeError("test"), None]
    with pytest.raises(HomeAssistantError, match="przyjęte: 1"):
        asyncio.run(obj.async_test_notification())
    assert calls.await_count == 2


def test_rate_limit():
    obj, calls = make_notifications({"notify_panel": True})
    asyncio.run(obj.async_test_notification())
    with pytest.raises(HomeAssistantError, match="15 sekund"):
        asyncio.run(obj.async_test_notification())
    assert calls.await_count == 1
