"""Wodnik HA custom integration."""

# Lazy imports keep the standalone parser testable without HA.
async def async_setup_entry(hass, entry):
    from homeassistant.const import CONF_USERNAME, CONF_PASSWORD, Platform
    from .api import WodnikClient
    from .coordinator import WodnikCoordinator
    from .notifications import WodnikNotifications
    from .notice_coordinator import NoticeCoordinator

    api = await hass.async_add_executor_job(
        WodnikClient, entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
    )
    coordinator = WodnikCoordinator(hass, entry, api)
    notifications = WodnikNotifications(hass, entry, coordinator)
    coordinator.notifications = notifications
    statistics = None
    if entry.options.get('import_statistics', False):
        from .recorder_import import WaterStatistics
        statistics = WaterStatistics(hass, entry, coordinator)
    coordinator.statistics = statistics
    billing_statistics = None
    if entry.options.get('import_billing_statistics', False):
        from .recorder_import import BillingStatistics
        billing_statistics = BillingStatistics(hass, entry, coordinator)
    coordinator.billing_statistics = billing_statistics
    analysis_statistics = None
    if entry.options.get('import_analysis_statistics', False):
        from .recorder_import import AnalysisStatistics
        analysis_statistics = AnalysisStatistics(hass, entry, coordinator)
    coordinator.analysis_statistics = analysis_statistics
    if entry.options.get('notify_notices', False):
        notifications.notice_coordinator = NoticeCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
        entry.runtime_data = coordinator
        await hass.config_entries.async_forward_entry_setups(
            entry, [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]
        )
        if notifications.notice_coordinator is not None:
            await notifications.notice_coordinator.async_refresh()
        await notifications.async_start()
        if statistics is not None:
            await statistics.async_start()
        if billing_statistics is not None:
            await billing_statistics.async_start()
        if analysis_statistics is not None:
            await analysis_statistics.async_start()
    except BaseException:
        if analysis_statistics is not None:
            await analysis_statistics.async_stop()
        if billing_statistics is not None:
            await billing_statistics.async_stop()
        if statistics is not None:
            await statistics.async_stop()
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
        if entry.runtime_data.analysis_statistics is not None:
            await entry.runtime_data.analysis_statistics.async_stop()
        if entry.runtime_data.billing_statistics is not None:
            await entry.runtime_data.billing_statistics.async_stop()
        if entry.runtime_data.statistics is not None:
            await entry.runtime_data.statistics.async_stop()
        await entry.runtime_data.notifications.async_stop()
        await entry.runtime_data.async_close()
    return result
