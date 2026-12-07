"""Wodnik HA custom integration."""

# Lazy imports keep the standalone parser testable without HA.
async def async_setup_entry(hass, entry):
    from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, Platform
    from .api import WodnikClient
    from .coordinator import WodnikCoordinator
    from .notifications import WodnikNotifications

    api = await hass.async_add_executor_job(
        WodnikClient, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    )
    coordinator = WodnikCoordinator(hass, entry, api)
    notifications = WodnikNotifications(hass, entry, coordinator)
    coordinator.notifications = notifications
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(
            entry, [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
        )
        await notifications.async_start()
    except BaseException:
        await notifications.async_stop()
        await coordinator.async_close()
        raise
    return True


async def async_unload_entry(hass, entry):
    from homeassistant.const import Platform
    result = await hass.config_entries.async_unload_platforms(
        entry, [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
    )
    if result:
        await entry.runtime_data.notifications.async_stop()
        await entry.runtime_data.async_close()
    return result
