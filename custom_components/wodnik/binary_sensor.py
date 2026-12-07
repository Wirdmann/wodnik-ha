"""Read-only account status."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .sensor import device


class WodnikOutstanding(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, overdue=False):
        super().__init__(coordinator)
        self.overdue = overdue
        self._attr_translation_key = "payment_overdue" if overdue else "payment_due"
        self._attr_unique_id = entry.entry_id + "_" + self._attr_translation_key
        self._attr_device_class = BinarySensorDeviceClass.PROBLEM if overdue else None
        self._attr_device_info = device(entry)

    @property
    def is_on(self):
        if not self.overdue:
            return self.coordinator.data["outstanding"]["amount_due"] > 0
        settlement = self.coordinator.data.get("settlement")
        return settlement["overdue_amount"] > 0 if settlement is not None else None


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([
        WodnikOutstanding(entry.runtime_data, entry),
        WodnikOutstanding(entry.runtime_data, entry, overdue=True),
    ])
