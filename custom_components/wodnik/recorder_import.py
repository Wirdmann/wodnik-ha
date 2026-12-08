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
from .cost_history import BATCH_SIZE, NAMES, WARSAW, closed_months, monthly_cost_rows, normalize_costs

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


class AnalysisStatistics(WaterStatistics):
    """Import closed-month IBO analyses in small, resumable batches."""

    def __init__(self, hass, entry, coordinator):
        super().__init__(hass, entry, coordinator)
        self.store = Store(hass, 1, "wodnik_analysis_statistics_" + entry.entry_id)
        self.progress = {"confirmed_months": 0, "expected_months": 0, "blocked": False}

    async def async_start(self):
        if not self.entry.options.get("import_analysis_statistics", False):
            return
        self.unsubscribe = self.coordinator.async_add_listener(self.schedule)
        self.schedule()

    async def _import(self):
        saved = await self.store.async_load()
        if saved is not None and not isinstance(saved, dict):
            raise ValueError("Invalid analysis statistics storage")
        saved = saved or {}
        cached = saved.get("months", {})
        imported = saved.get("imported", {})
        if not isinstance(cached, dict) or not isinstance(imported, dict):
            raise ValueError("Invalid analysis history")
        today = self.coordinator.data["synced"].astimezone(WARSAW).date()
        months = closed_months(self.coordinator.data["invoices"].first_date, today)
        self.progress = {"confirmed_months": sum(month in cached for month, _, _ in months),
                         "expected_months": len(months), "blocked": False}
        # Never move the zero baseline or silently truncate an existing history.
        if not months or (saved.get("first_month") and saved["first_month"] != months[0][0]):
            self.progress["blocked"] = True
            return
        saved["first_month"] = months[0][0]
        saved["months"] = cached
        saved["imported"] = imported
        # The normal refresh already reads the last closed month. If IBO revises
        # this month's archived values, do not mix the revised and frozen series.
        latest_month = months[-1][0]
        if latest_month in cached:
            try:
                current = normalize_costs(self.coordinator.data["cost_previous_month"])
                if cached[latest_month] != {key: str(value) for key, value in current.items()}:
                    self.progress["blocked"] = True
                    _LOGGER.warning("WODNIK_DIAG analysis_cached_month_changed")
                    return
            except Exception as err:
                self.progress["blocked"] = True
                _LOGGER.warning("WODNIK_DIAG analysis_validation_failed type=%s", type(err).__name__)
                return

        # A failed or empty answer is not zero. Stop at the first missing month
        # and retry at the next successful coordinator refresh.
        for month, start, end in [m for m in months if m[0] not in cached][:BATCH_SIZE]:
            if self.stopped:
                return
            try:
                raw = (self.coordinator.data["cost_previous_month"] if month == latest_month
                       else await self.coordinator.async_get_historical_analysis(start, end))
                values = normalize_costs(raw)
            except Exception as err:
                self.progress["blocked"] = True
                _LOGGER.warning("WODNIK_DIAG analysis_month_failed type=%s", type(err).__name__)
                break
            cached[month] = {key: str(value) for key, value in values.items()}
            await self.store.async_save(saved)
            self.progress["confirmed_months"] += 1
            if self.stopped:
                return
            await asyncio.sleep(1)

        for key, rows in monthly_cost_rows(months, cached).items():
            if self.stopped:
                return
            statistic_id = f"wodnik:{self.entry.entry_id.lower()}_analysis_{key}"
            serial = [{"start": row["start"].isoformat(), "state": row["state"], "sum": row["sum"]}
                      for row in rows]
            previous = imported.get(key, [])
            if not compatible_extension(previous, serial):
                self.progress["blocked"] = True
                _LOGGER.warning("WODNIK_DIAG analysis_statistics_history_changed")
                continue
            existing = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics, self.hass, 1, statistic_id, True, {"sum", "state"}
            )
            if existing.get(statistic_id) and not previous:
                self.progress["blocked"] = True
                _LOGGER.warning("WODNIK_DIAG analysis_statistics_existing_without_baseline")
                continue
            async_add_external_statistics(self.hass, {
                "statistic_id": statistic_id, "source": "wodnik",
                "name": NAMES[key], "mean_type": StatisticMeanType.NONE, "has_sum": True,
                "unit_class": None, "unit_of_measurement": "PLN",
            }, rows)
            imported[key] = serial
            await self.store.async_save(saved)
