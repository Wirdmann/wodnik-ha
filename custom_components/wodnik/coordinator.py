"""Serialized cloud polling with atomic snapshots."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import logging

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import AuthenticationError
from .const import CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS
from .history import billing_history, meter_history
from .models import Invoice, Payment, Reading
from .reminders import settlement_summary

_LOGGER = logging.getLogger(__name__)


def collect_snapshot(api):
    """Build a complete snapshot before publishing any updated entity values."""
    now = datetime.now(ZoneInfo("Europe/Warsaw"))
    today = now.date()
    balance = api.get_balance()
    outstanding = api.get_outstanding()
    invoices = tuple(Invoice.from_row(row) for row in api.get_invoices())
    payments = tuple(Payment.from_row(row) for row in api.get_payments())
    services = {}
    for service_id in api.discover_services():
        detail = api.get_service(service_id)
        if detail["meter"] is not None:
            detail["history"] = meter_history(
                Reading.from_row(row) for row in api.get_readings(service_id)
            )
        else:
            detail["history"] = None
        detail["cost_structure"] = api.get_cost_structure(service_id)
        services[service_id] = detail
    previous_end = today.replace(day=1) - timedelta(days=1)
    previous_start = previous_end.replace(day=1)
    cost_previous_month = api.get_analysis(previous_start, previous_end)
    cost_year = api.get_analysis(today.replace(month=1, day=1), today)
    return {
        "cost_previous_month": cost_previous_month,
        "cost_year": cost_year,
        "synced": now,
        "balance": balance,
        "outstanding": outstanding,
        "settlement": settlement_summary(outstanding, today),
        "invoice_documents": invoices,
        "payment_documents": payments,
        "invoices": billing_history(invoices, today),
        "payments": billing_history(payments, today),
        "services": services,
    }


class WodnikCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, api):
        super().__init__(
            hass, _LOGGER, name="Wodnik HA", config_entry=entry,
            update_interval=timedelta(hours=entry.options.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS)),
        )
        self.api = api
        self._lock = asyncio.Lock()

    async def _async_update_data(self):
        async with self._lock:
            try:
                return await self.hass.async_add_executor_job(collect_snapshot, self.api)
            except AuthenticationError:
                raise ConfigEntryAuthFailed("Logowanie IBO nie powiodło się") from None
            except Exception as err:
                _LOGGER.warning("WODNIK_DIAG refresh_failed type=%s", type(err).__name__)
                raise UpdateFailed("Nie udało się pobrać kompletu danych IBO") from None

    async def async_get_historical_analysis(self, start, end):
        """Share the same session and lock with normal refreshes."""
        async with self._lock:
            return await self.hass.async_add_executor_job(self.api.get_analysis, start, end)

    async def async_close(self):
        async with self._lock:
            await self.hass.async_add_executor_job(self.api.close)
