"""Opt-in import of sparse, measured water history into Recorder."""
from datetime import datetime, timezone
from hashlib import sha256
import asyncio
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics, get_last_statistics
from homeassistant.helpers.storage import Store
from homeassistant.util.unit_conversion import VolumeConverter

from .statistics_plan import water_statistics, compatible_extension, water_statistic_names
from .billing_statistics import billing_statistics, compatible_billing_extension
from .models import Invoice, Payment

_LOGGER = logging.getLogger(__name__)


class WaterStatistics:
    def __init__(self, hass, entry, coordinator):
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self.store = Store(hass, 1, "wodnik_statistics_" + entry.entry_id)
        self.lock = asyncio.Lock()
        self.stopped = False
        self.unsubscribe = None

    async def async_start(self):
        if not self.entry.options.get("import_statistics", False):
            return
        self.unsubscribe = self.coordinator.async_add_listener(self.schedule)
        self.schedule()

    def schedule(self):
        if not self.stopped and not self.lock.locked():
            self.hass.async_create_task(self.async_import())

    async def async_stop(self):
        self.stopped = True
        if self.unsubscribe:
            self.unsubscribe()
        async with self.lock:
            pass

    async def async_import(self):
        async with self.lock:
            if self.stopped or not self.coordinator.last_update_success:
                return
            try:
                await self._import()
            except Exception as err:
                _LOGGER.warning("WODNIK_DIAG statistics_failed type=%s", type(err).__name__)

    async def _import(self):
        saved = await self.store.async_load()
        if saved is not None and not isinstance(saved, dict):
            raise ValueError("Invalid statistics storage")
        saved = saved or {}
        services = self.coordinator.data["services"]
        names = water_statistic_names(services)
        for sid, detail in services.items():
            if self.stopped:
                return
            history = detail.get("history")
            if history is None or sid not in names:
                continue
            rows = water_statistics(history, datetime.now(timezone.utc))
            if not rows:
                continue
            key = sha256(sid.encode()).hexdigest()[:16]
            statistic_id = f"wodnik:{self.entry.entry_id.lower()}_{key}_water"
            serial = [{"start": row["start"].isoformat(), "state": row["state"], "sum": row["sum"]}
                      for row in rows]
            previous = saved.get(key, [])
            if not compatible_extension(previous, serial):
                _LOGGER.warning("WODNIK_DIAG statistics_history_changed")
                continue
            existing = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics, self.hass, 1, statistic_id, True, {"sum", "state"}
            )
            if existing.get(statistic_id) and not previous:
                _LOGGER.warning("WODNIK_DIAG statistics_existing_without_baseline")
                continue
            # Requeue identical samples as well: the recorder accepts idempotent
            # updates by statistic ID and hour. This covers interrupted writes.
            async_add_external_statistics(self.hass, {
                "statistic_id": statistic_id, "source": "wodnik",
                "name": names[sid],
                "mean_type": StatisticMeanType.NONE, "has_sum": True,
                "unit_class": VolumeConverter.UNIT_CLASS, "unit_of_measurement": "m³",
            }, rows)
            saved[key] = serial
            await self.store.async_save(saved)


class BillingStatistics(WaterStatistics):
    """Separate, opt-in account-level invoice and payment histories."""

    def __init__(self, hass, entry, coordinator):
        super().__init__(hass, entry, coordinator)
        self.store = Store(hass, 1, "wodnik_billing_statistics_" + entry.entry_id)

    async def async_start(self):
        if not self.entry.options.get("import_billing_statistics", False):
            return
        self.unsubscribe = self.coordinator.async_add_listener(self.schedule)
        self.schedule()

    async def _import(self):
        saved = await self.store.async_load()
        if saved is not None and not isinstance(saved, dict):
            raise ValueError("Invalid billing statistics storage")
        saved = saved or {}
        now = datetime.now(timezone.utc)
        for key, name, model in (
            ("invoice_cost", "Wodnik – koszty według faktur", Invoice),
            ("payments", "Wodnik – wpłaty", Payment),
        ):
            if self.stopped:
                return
            documents = self.coordinator.data["invoice_documents" if model is Invoice else "payment_documents"]
            rows = billing_statistics(documents, now, model)
            if not rows:
                continue
            statistic_id = f"wodnik:{self.entry.entry_id.lower()}_{key}"
            serial = [{"start": row["start"].isoformat(), "state": row["state"], "sum": row["sum"]}
                      for row in rows]
            previous = saved.get(key, [])
            if not compatible_billing_extension(previous, serial):
                _LOGGER.warning("WODNIK_DIAG billing_statistics_history_changed")
                continue
            existing = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics, self.hass, 1, statistic_id, True, {"sum", "state"}
            )
            if existing.get(statistic_id) and not previous:
                _LOGGER.warning("WODNIK_DIAG billing_statistics_existing_without_baseline")
                continue
            async_add_external_statistics(self.hass, {
                "statistic_id": statistic_id, "source": "wodnik",
                "name": name, "mean_type": StatisticMeanType.NONE, "has_sum": True,
                "unit_class": None, "unit_of_measurement": "PLN",
            }, rows)
            saved[key] = serial
            await self.store.async_save(saved)
