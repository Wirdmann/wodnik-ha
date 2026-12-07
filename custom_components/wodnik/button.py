"""Manual read-only refresh."""
from homeassistant.components.button import ButtonEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .sensor import device


class WodnikRefresh(CoordinatorEntity, ButtonEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "refresh"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = entry.entry_id + "_refresh"
        self._attr_device_info = device(entry)

    @property
    def available(self):
        return True

    async def async_press(self):
        await self.coordinator.async_request_refresh()


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([WodnikRefresh(entry.runtime_data, entry)])
