"""Opt-in notifications. No automatic actions on the WODNIK portal."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from hashlib import sha256
import logging
import re
from time import monotonic
from zoneinfo import ZoneInfo

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS
from .outages import matching_notices, NOTICES_URL
from .reminders import document_key, new_invoices, payment_events, payment_positions, reading_slot

_LOGGER = logging.getLogger(__name__)
PORTAL = "https://ibo.wodnik.net.pl/client/Default.aspx"


class WodnikNotifications:
    def __init__(self, hass, entry, coordinator):
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self.store = Store(hass, 1, "wodnik_notifications_" + entry.entry_id)
        self.state = {}
        self.task = None
        self.stopped = False
        self.unsubscribers = []
        self.notice_coordinator = None
        self._last_test = None

    async def async_start(self):
        saved = await self.store.async_load()
        if saved is not None and not isinstance(saved, dict):
            raise ValueError("Invalid notification storage")
        self.state = saved or {}
        self.unsubscribers = [
            self.coordinator.async_add_listener(self.schedule),
            async_track_time_interval(self.hass, self.schedule, timedelta(minutes=5)),
        ]
        if self.notice_coordinator is not None:
            self.unsubscribers.append(self.notice_coordinator.async_add_listener(self.schedule))
        self.schedule()

    @callback
    def schedule(self, *_):
        if not self.stopped and (self.task is None or self.task.done()):
            self.task = self.hass.async_create_task(self.async_check())

    async def async_stop(self):
        self.stopped = True
        for unsubscribe in self.unsubscribers:
            unsubscribe()
        self.unsubscribers.clear()
        if self.task and not self.task.done():
            await self.task

    async def async_check(self):
        try:
            await self._check_notices()
            await self._check()
        except Exception as err:
            _LOGGER.warning("WODNIK_DIAG notifications_failed type=%s", type(err).__name__)

    async def _check(self):
        if not self.coordinator.last_update_success or not self.coordinator.data:
            return
        data = self.coordinator.data
        now = datetime.now(ZoneInfo("Europe/Warsaw"))
        options = self.entry.options
        max_age = timedelta(hours=options.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS) + 1)
        if not timedelta(0) <= now - data["synced"] <= max_age:
            return
        events = []
        next_state = dict(self.state)
        invoices, new = new_invoices(self.state.get("invoices"), data["invoice_documents"])
        next_state["invoices"] = invoices
        if options.get("notify_new_invoice", False):
            for row in new:
                events.append(("invoice_" + document_key(row.number), "Nowa faktura Wodnik",
                               f"Kwota: {row.gross:.2f} zł. Termin: {row.due:%d.%m.%Y}."))
        rows = payment_positions(data["outstanding"])
        due_events, payment_seen = payment_events(rows, now.date(), options, self.state.get("payments", []))
        next_state["payments"] = sorted(payment_seen)
        for key, row, stage in due_events:
            title = "Należność Wodnik po terminie" if stage == "overdue" else "Zbliża się termin płatności Wodnik"
            events.append(("payment_" + key, title,
                           f"Pozostało: {row.remaining:.2f} zł. Termin: {row.due:%d.%m.%Y}."))
        slots = dict(self.state.get("reading_slots", {}))
        for service_id, detail in data["services"].items():
            meter = detail.get("meter")
            if not meter:
                continue
            slot = reading_slot(now, meter.get("reading_date"), options)
            key = sha256(service_id.encode()).hexdigest()
            if slot is None or slots.get(key) == slot:
                continue
            slots[key] = slot
            events.append(("reading_" + key + "_" + slot, "Przypomnienie o odczycie wodomierza",
                           f"Ostatni odczyt: {meter['reading']} m³ ({meter['reading_date']:%d.%m.%Y}). "
                           "Podaj aktualny stan w portalu IBO."))
        next_state["reading_slots"] = slots
        if len(slots) > 1000:
            raise ValueError("Reading tracking limit")

        # Save before sending: after a crash, prefer missing an alert to
        # replaying an alert already accepted by a notification service.
        if next_state != self.state:
            await self.store.async_save(next_state)
            self.state = next_state

        for key, title, message in events:
            if self.stopped:
                return
            await self._deliver(key, title, message, options)

    async def _check_notices(self):
        source = self.notice_coordinator
        options = self.entry.options
        if source is None or not source.last_update_success or source.data is None:
            return
        if not options.get("notify_notices", False):
            return
        previous = self.state.get("notices")
        seen = set(previous or [])
        notices = source.data
        new = [notice for notice in notices if notice.key not in seen] if previous is not None else []
        seen.update(notice.key for notice in notices)
        if len(seen) > 10000:
            raise ValueError("Notice tracking limit")
        updated = {**self.state, "notices": sorted(seen)}
        if updated != self.state:
            await self.store.async_save(updated)
            self.state = updated
        terms = options.get("notice_terms", "").split(",")
        for notice in matching_notices(new, terms):
            if self.stopped:
                return
            if not options.get("notice_" + notice.kind, True):
                continue
            title = "Wodnik – nowy komunikat o awarii" if notice.kind == "failure" else "Wodnik – nowe prace planowane"
            message = re.sub(r"[<>\[\]`]", "", notice.title) + "\nSprawdź szczegóły i aktualność komunikatu na stronie Wodnika."
            await self._deliver("notice_" + notice.key, title, message, options, url=NOTICES_URL)

    async def async_test_notification(self):
        """Use the configured delivery channels without consuming real events."""
        if self.stopped:
            raise HomeAssistantError("Integracja Wodnik jest zatrzymywana.")
        options = dict(self.entry.options)
        if not (options.get("notify_panel", True) or options.get("notify_mobile", False)):
            raise HomeAssistantError("Włącz przynajmniej jeden kanał powiadomień Wodnik.")
        if self._last_test is not None and monotonic() - self._last_test < 15:
            raise HomeAssistantError("Powiadomienie testowe można wysłać co 15 sekund.")
        self._last_test = monotonic()
        sent, failed = await self._deliver(
            "test", "Wodnik HA – powiadomienie testowe",
            "To jest wiadomość testowa. Nie dotyczy faktury, płatności ani awarii. "
            "Sprawdź, czy dotarła na wszystkie wybrane urządzenia.",
            options,
        )
        if failed or not sent:
            raise HomeAssistantError(
                f"Test powiadomień: wywołania przyjęte: {sent}, nieudane lub niedostępne: {failed}. "
                "Sprawdź ustawienia kanałów i urządzeń."
            )

    async def _deliver(self, key, title, message, options, *, url=PORTAL):
        """Return accepted and failed service-call counts, not push delivery receipts."""
        sent = failed = 0
        tag = "wodnik_" + self.entry.entry_id + "_" + sha256(key.encode()).hexdigest()[:24]
        if options.get("notify_panel", True):
            try:
                await asyncio.wait_for(self.hass.services.async_call(
                    "persistent_notification", "create",
                    {"title": title, "message": message + "\n\n[Strona Wodnika](" + url + ")",
                     "notification_id": tag}, blocking=True,
                ), timeout=10)
                sent += 1
            except Exception:
                failed += 1
                _LOGGER.warning("WODNIK_DIAG panel_notification_failed")

        if not options.get("notify_mobile", False):
            return sent, failed
        available = self.hass.services.async_services().get("notify", {})
        targets = options.get("mobile_targets", [])
        if not isinstance(targets, list) or not targets:
            return sent, failed + 1
        valid = sorted(set(t for t in targets if isinstance(t, str)
                           and re.fullmatch(r"mobile_app_[a-z0-9_]+", t)))
        if len(valid) != len(targets) or len(valid) > 20:
            return sent, failed + 1
        for target in valid:
            if target not in available:
                failed += 1
                continue
            try:
                await asyncio.wait_for(self.hass.services.async_call(
                    "notify", target,
                    {"title": title, "message": message, "data": {"tag": tag, "url": url, "clickAction": url}},
                    blocking=True,
                ), timeout=10)
                sent += 1
            except Exception:
                failed += 1
                _LOGGER.warning("WODNIK_DIAG mobile_notification_failed")
        return sent, failed
