"""Wodnik HA custom integration."""

# Lazy imports keep the standalone parser testable without HA.
async def async_setup_entry(hass, entry):
    from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, Platform
    from .api import WodnikClient
    from .coordinator import WodnikCoordinator

    api = await hass.async_add_executor_job(
        WodnikClient, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    )
    coordinator = WodnikCoordinator(hass, entry, api)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(
            entry, [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
        )
    except BaseException:
        await coordinator.async_close()
        raise
    return True


async def async_unload_entry(hass, entry):
    from homeassistant.const import Platform
    result = await hass.config_entries.async_unload_platforms(
        entry, [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
    )
    if result:
        await entry.runtime_data.async_close()
    return result
