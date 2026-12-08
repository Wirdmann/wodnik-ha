"""Read-only Wodnik entities."""
from __future__ import annotations

import hashlib
from decimal import Decimal

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.const import EntityCategory

from .const import DOMAIN
from .history import readings_payload
from .cost_history import component_value


def device(entry, service_id=None):
    suffix = "account" if service_id is None else hashlib.sha256(service_id.encode()).hexdigest()[:16]
    if service_id is None:
        name = "Wodnik – Rozliczenia"
    else:
        services = entry.runtime_data.data["services"]
        meters = sorted(sid for sid, detail in services.items() if detail.get("meter") is not None)
        if service_id in meters:
            name = "Wodnik – Wodomierz" + (f" {meters.index(service_id) + 1}" if len(meters) > 1 else "")
        else:
            other = sorted(set(services) - set(meters))
            name = "Wodnik – Usługa" + (f" {other.index(service_id) + 1}" if len(other) > 1 else "")
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id + "_" + suffix)},
        name=name,
        manufacturer="PWiK WODNIK",
        configuration_url="https://ibo.wodnik.net.pl/client/Default.aspx",
        **({"via_device": (DOMAIN, entry.entry_id + "_account")} if service_id is not None else {}),
    )


def billing_attributes(history):
    return {"first_document_date": history.first_date.isoformat() if history.first_date else None,
            "document_count": history.count,
            "monthly": [{"month": month, "amount": str(amount)} for month, amount in history.monthly[-72:]]}


def interval(detail):
    history = detail.get("history")
    return history.latest_interval if history else None


def interval_value(detail, attr):
    latest = interval(detail)
    return getattr(latest, attr) if latest is not None else None


def daily_average(detail):
    value = interval_value(detail, "litres_per_day")
    return value.quantize(Decimal("0.1")) if value is not None else None


def tariff_unit(detail, kind):
    value = tariff(detail, kind)
    raw = str(value.get("unit") or "").strip().casefold() if value else ""
    raw = raw.replace(" ", "").replace("³", "3")
    if raw in ("m3", "m^3", "m.b.3"):
        return "PLN/m³"
    if raw in ("d", "doba", "dobę", "dzień", "dzien", "day", "dni"):
        return "PLN/d"
    return None


def settlement_value(data, key):
    settlement = data.get("settlement")
    return settlement.get(key) if settlement is not None else None


def interval_attributes(detail):
    history = detail.get("history")
    return {"intervals": readings_payload(history), "unknown_intervals": history.unknown_intervals} if history else {}


def cost_attributes(costs):
    return {"components": {label: format(value, ".2f") for label, value in costs.items()}} if costs is not None else {}


def cost_total(costs):
    return sum(costs.values(), Decimal(0)) if costs is not None else None


def tariff(detail, kind):
    return detail.get("tariffs", {}).get(kind)


def tariff_value(detail, kind):
    value = tariff(detail, kind)
    return value["price"] if value else None


def tariff_attributes(detail, kind):
    value = tariff(detail, kind)
    return {key: value[key] for key in ("unit", "vat", "tariff")} if value else {}


class WodnikSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key, getter, *, unit=None, device_class=None,
                 service_id=None, attributes=None, diagnostic=False, precision=None):
        super().__init__(coordinator)
        self._service_id = service_id
        self._getter = getter
        self._attributes = attributes
        suffix = "account" if service_id is None else hashlib.sha256(service_id.encode()).hexdigest()[:16]
        self._attr_unique_id = f"{entry.entry_id}_{suffix}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = device(entry, service_id)
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_suggested_display_precision = precision
        if diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _data(self):
        data = self.coordinator.data
        return data if self._service_id is None else data["services"].get(self._service_id)

    @property
    def available(self):
        return super().available and self._data() is not None

    @property
    def native_value(self):
        data = self._data()
        return self._getter(data) if data is not None else None

    @property
    def extra_state_attributes(self):
        data = self._data()
        return self._attributes(data) if data is not None and self._attributes else None


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = []

    def add(key, getter, **kwargs):
        entities.append(WodnikSensor(coordinator, entry, key, getter, **kwargs))

    def currency(key, getter, **kwargs):
        def rounded(data):
            value = getter(data)
            return value.quantize(Decimal("0.01")) if value is not None else None
        add(key, rounded, unit="PLN", device_class=SensorDeviceClass.MONETARY, precision=2, **kwargs)

    currency("balance", lambda d: d["balance"]["amount"],
             attributes=lambda d: {"status": d["balance"]["status"], "date": d["balance"]["date"].isoformat()})
    currency("amount_due", lambda d: d["outstanding"]["amount_due"])
    currency("overpayment", lambda d: d["outstanding"]["overpayment"])
    currency("overdue_amount", lambda d: settlement_value(d, "overdue_amount"))
    add("unpaid_count", lambda d: settlement_value(d, "count"))
    add("next_due", lambda d: settlement_value(d, "next_due"), device_class=SensorDeviceClass.DATE)
    add("days_until_due", lambda d: settlement_value(d, "days_until_due"), unit="d")
    add("last_sync", lambda d: d["synced"], device_class=SensorDeviceClass.TIMESTAMP, diagnostic=True)
    for group in ("invoices", "payments"):
        add(group + "_count", lambda d, g=group: d[g].count)
        add(group + "_latest_date", lambda d, g=group: d[g].latest_date, device_class=SensorDeviceClass.DATE)
        for field in ("latest_amount", "month_total", "previous_month_total", "year_total", "previous_year_total"):
            currency(group + "_" + field, lambda d, g=group, f=field: getattr(d[g], f),
                     attributes=(lambda d, g=group: billing_attributes(d[g])) if field == "year_total" else None)
    for key in ("cost_previous_month", "cost_year"):
        currency(key, lambda d, k=key: cost_total(d.get(k)),
                 attributes=lambda d, k=key: cost_attributes(d.get(k)))

    for period in ("cost_previous_month", "cost_year"):
        for component in ("water", "sewage", "fixed"):
            currency(period + "_" + component,
                     lambda d, p=period, k=component: component_value(d.get(p), k))

    known_services = set()

    def add_service_entities():
        for sid, detail in coordinator.data["services"].items():
            if sid in known_services:
                continue
            known_services.add(sid)
            if detail.get("meter") is not None:
                add("meter_reading", lambda d: (d.get("meter") or {}).get("reading"),
                    service_id=sid, unit="m³", device_class=SensorDeviceClass.WATER)
                add("meter_reading_date", lambda d: (d.get("meter") or {}).get("reading_date"),
                    service_id=sid, device_class=SensorDeviceClass.DATE)
                add("meter_legalization", lambda d: (d.get("meter") or {}).get("legalization_date"),
                    service_id=sid, device_class=SensorDeviceClass.DATE, diagnostic=True)
                add("interval_usage", lambda d: interval_value(d, "volume"), service_id=sid, unit="m³",
                    device_class=SensorDeviceClass.WATER, attributes=interval_attributes)
                add("interval_daily_average", daily_average,
                    service_id=sid, unit="L/d", precision=1)
                add("interval_days", lambda d: interval_value(d, "days"), service_id=sid, unit="d")
            for kind in ("water", "sewage", "fixed"):
                add("tariff_" + kind, lambda d, k=kind: tariff_value(d, k), service_id=sid,
                    unit=tariff_unit(detail, kind), precision=2,
                    attributes=lambda d, k=kind: tariff_attributes(d, k))
            currency("cost_structure", lambda d: cost_total(d.get("cost_structure")),
                     attributes=lambda d: cost_attributes(d.get("cost_structure")), service_id=sid)

    add_service_entities()
    async_add_entities(entities)
    entities.clear()

    def new_services():
        add_service_entities()
        if entities:
            async_add_entities(list(entities))
            entities.clear()

    entry.async_on_unload(coordinator.async_add_listener(new_services))
