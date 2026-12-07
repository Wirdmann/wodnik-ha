"""Independent polling of public notices, without IBO authentication."""
from datetime import timedelta
import logging

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .outages import fetch_notices, NoticeError

_LOGGER = logging.getLogger(__name__)


class NoticeCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, config_entry=entry,
                         name="Wodnik – komunikaty", update_interval=timedelta(minutes=30))

    async def _async_update_data(self):
        try:
            return await self.hass.async_add_executor_job(fetch_notices)
        except NoticeError:
            raise UpdateFailed("Nie udało się odczytać komunikatów Wodnika") from None
