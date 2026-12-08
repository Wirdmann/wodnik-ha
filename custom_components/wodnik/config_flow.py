"""UI configuration and reauthentication."""
from __future__ import annotations

import hashlib
import logging
import probatio as vol
import re

from homeassistant.config_entries import ConfigFlow, OptionsFlowWithReload
from homeassistant.const import CONF_USERNAME, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .api import WodnikClient, AuthenticationError
from .const import (
    DOMAIN, DEFAULT_SCAN_HOURS, CONF_SCAN_HOURS, CONF_READING_REMINDER,
    CONF_READING_DAY, CONF_READING_TIME, CONF_READING_REPEAT,
    CONF_READING_STOP, CONF_MOBILE_TARGETS,
)

_LOGGER = logging.getLogger(__name__)
PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
SCHEMA = vol.Schema({
    vol.Required(CONF_USERNAME): str,
    vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
})


def probe(username, password):
    client = WodnikClient(username, password)
    try:
        client.get_balance()
        return client.discover_services()
    finally:
        client.close()


class WodnikConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return WodnikOptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]
            try:
                services = await self.hass.async_add_executor_job(probe, username, password)
            except AuthenticationError:
                errors["base"] = "invalid_auth"
            except Exception as err:
                _LOGGER.warning("WODNIK_DIAG config_failed type=%s", type(err).__name__)
                errors["base"] = "cannot_connect"
            else:
                if not services:
                    errors["base"] = "no_services"
                else:
                    await self.async_set_unique_id(hashlib.sha256(username.encode()).hexdigest())
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="Wodnik HA",
                        data={CONF_USERNAME: username, CONF_PASSWORD: password},
                    )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            password = user_input[CONF_PASSWORD]
            try:
                services = await self.hass.async_add_executor_job(
                    probe, entry.data[CONF_USERNAME], password
                )
            except AuthenticationError:
                errors["base"] = "invalid_auth"
            except Exception as err:
                _LOGGER.warning("WODNIK_DIAG reauth_failed type=%s", type(err).__name__)
                errors["base"] = "cannot_connect"
            else:
                if services:
                    return self.async_update_reload_and_abort(entry, data_updates={CONF_PASSWORD: password})
                errors["base"] = "no_services"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            errors=errors,
        )


# Options remain flat in storage so existing configurations need no migration.
OPTION_GROUPS = {
    "general": (CONF_SCAN_HOURS,),
    "channels": ("notify_panel", "notify_mobile", CONF_MOBILE_TARGETS),
    "billing": ("notify_new_invoice", "remind_7", "remind_3", "remind_1", "remind_overdue"),
    "reading": (CONF_READING_REMINDER, CONF_READING_DAY, CONF_READING_TIME,
                CONF_READING_REPEAT, CONF_READING_STOP),
    "notices": ("notify_notices", "notice_failure", "notice_planned", "notice_terms"),
    "statistics": ("import_statistics", "import_billing_statistics", "import_analysis_statistics"),
}


def choices_selector(values, translation_key):
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=[str(v) for v in values], translation_key=translation_key,
        mode=selector.SelectSelectorMode.DROPDOWN,
    ))


def flatten_options(user_input):
    result = {}
    for group, keys in OPTION_GROUPS.items():
        values = user_input.get(group, {})
        for key in keys:
            if key in values:
                result[key] = values[key]
    for key in (CONF_SCAN_HOURS, CONF_READING_DAY, CONF_READING_REPEAT):
        if key in result:
            result[key] = int(result[key])
    if CONF_READING_TIME in result and len(result[CONF_READING_TIME]) == 5:
        result[CONF_READING_TIME] += ":00"
    return result


class WodnikOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        options = dict(self.config_entry.options)
        services = self.hass.services.async_services().get("notify", {})
        targets = sorted(name for name in services if name.startswith("mobile_app_"))
        previous = [name for name in options.get(CONF_MOBILE_TARGETS, [])
                    if isinstance(name, str) and name.startswith("mobile_app_")]
        choices = sorted(set(targets) | set(previous))
        errors = {}
        defaults = options
        if user_input is not None:
            incoming = flatten_options(user_input)
            defaults = {**options, **incoming}
            chosen = defaults.get(CONF_MOBILE_TARGETS, [])
            if not isinstance(chosen, list) or len(chosen) > 20 or any(t not in choices for t in chosen):
                errors["base"] = "invalid_mobile_targets"
            elif defaults.get("notify_mobile") and not set(chosen).intersection(targets):
                errors["base"] = "no_mobile_targets"
            elif not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]", defaults.get(CONF_READING_TIME, "08:00:00")):
                errors["base"] = "invalid_reading_time"
            elif len(defaults.get("notice_terms", "")) > 500:
                errors["base"] = "notice_terms_too_long"
            elif defaults.get("notify_notices") and not any(t.strip() for t in defaults.get("notice_terms", "").split(",")):
                errors["base"] = "missing_notice_terms"
            elif defaults.get("notify_notices") and not (defaults.get("notice_failure", True) or defaults.get("notice_planned", True)):
                errors["base"] = "no_notice_type"
            elif any(defaults.get(k) for k in (*OPTION_GROUPS["billing"], CONF_READING_REMINDER, "notify_notices")) and not (defaults.get("notify_panel", True) or defaults.get("notify_mobile")):
                errors["base"] = "no_notification_channel"
            else:
                return self.async_create_entry(data={
                    **defaults, CONF_MOBILE_TARGETS: sorted(set(chosen)),
                })

        def toggle(key, default=False):
            return vol.Required(key, default=defaults.get(key, default))

        fields = {
            "general": {
                vol.Required(CONF_SCAN_HOURS, default=str(defaults.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS))):
                    choices_selector([3, 6, 12, 24], "scan_hours"),
            },
            "channels": {
                toggle("notify_panel", True): bool,
                toggle("notify_mobile"): bool,
                vol.Optional(CONF_MOBILE_TARGETS, default=defaults.get(CONF_MOBILE_TARGETS, previous)):
                    selector.SelectSelector(selector.SelectSelectorConfig(
                        options=[{"value": t, "label": t.removeprefix("mobile_app_").replace("_", " ")
                                  + (" (offline)" if t not in targets else "")} for t in choices],
                        multiple=True, mode=selector.SelectSelectorMode.DROPDOWN,
                    )),
            },
            "billing": {toggle(key): bool for key in OPTION_GROUPS["billing"]},
            "reading": {
                toggle(CONF_READING_REMINDER): bool,
                vol.Required(CONF_READING_DAY, default=defaults.get(CONF_READING_DAY, 1)):
                    selector.NumberSelector(selector.NumberSelectorConfig(
                        min=1, max=31, step=1, mode=selector.NumberSelectorMode.BOX)),
                vol.Required(CONF_READING_TIME, default=defaults.get(CONF_READING_TIME, "08:00:00")[:5]):
                    selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TIME)),
                vol.Required(CONF_READING_REPEAT, default=str(defaults.get(CONF_READING_REPEAT, 3))):
                    choices_selector([0, 1, 2, 3, 7], "reading_repeat"),
                toggle(CONF_READING_STOP, True): bool,
            },
            "notices": {
                toggle("notify_notices"): bool,
                toggle("notice_failure", True): bool,
                toggle("notice_planned", True): bool,
                vol.Optional("notice_terms", default=defaults.get("notice_terms", "")):
                    selector.TextSelector(selector.TextSelectorConfig()),
            },
            "statistics": {toggle(key): bool for key in OPTION_GROUPS["statistics"]},
        }
        schema = vol.Schema({
            vol.Required(group): section(vol.Schema(items), {"collapsed": group != "general"})
            for group, items in fields.items()
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
