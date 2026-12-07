"""Read-only account status."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .sensor import device


class WodnikOutstanding(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "payment_due"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = entry.entry_id + "_payment_due"
        self._attr_device_info = device(entry)

    @property
    def is_on(self):
        return self.coordinator.data["outstanding"]["amount_due"] > 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([WodnikOutstanding(entry.runtime_data, entry)])
