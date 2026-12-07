"""UI configuration and reauthentication."""
from __future__ import annotations

import hashlib
import logging
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, OptionsFlowWithReload
from homeassistant.const import CONF_USERNAME, CONF_PASSWORD
from homeassistant.core import callback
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


class WodnikOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        options = self.config_entry.options
        services = self.hass.services.async_services().get("notify", {})
        targets = sorted(name for name in services if name.startswith("mobile_app_"))
        previous = [name for name in options.get(CONF_MOBILE_TARGETS, [])
                    if isinstance(name, str) and name.startswith("mobile_app_")]
        choices = sorted(set(targets) | set(previous))
        errors = {}
        if user_input is not None:
            chosen = user_input.get(CONF_MOBILE_TARGETS, [])
            if not isinstance(chosen, list) or len(chosen) > 20 or any(t not in choices for t in chosen):
                errors["base"] = "invalid_mobile_targets"
            elif user_input.get("notify_mobile") and not set(chosen).intersection(targets):
                errors["base"] = "no_mobile_targets"
            elif user_input.get("notify_notices") and not any(t.strip() for t in user_input.get("notice_terms", "").split(",")):
                errors["base"] = "missing_notice_terms"
            elif any(user_input.get(k) for k in ("notify_new_invoice", "remind_7", "remind_3", "remind_1", "remind_overdue", CONF_READING_REMINDER, "notify_notices")) and not (user_input.get("notify_panel") or user_input.get("notify_mobile")):
                errors["base"] = "no_notification_channel"
            else:
                return self.async_create_entry(data={
                    **options, **user_input, CONF_MOBILE_TARGETS: sorted(set(chosen)),
                })
        defaults = user_input if user_input is not None else options
        fields = {
            vol.Required("import_statistics", default=defaults.get("import_statistics", False)): bool,
            vol.Required("notify_notices", default=defaults.get("notify_notices", False)): bool,
            vol.Required("notice_failure", default=defaults.get("notice_failure", True)): bool,
            vol.Required("notice_planned", default=defaults.get("notice_planned", True)): bool,
            vol.Optional("notice_terms", default=defaults.get("notice_terms", "")): vol.All(str, vol.Length(max=500)),
            vol.Required("notify_panel", default=defaults.get("notify_panel", True)): bool,
            vol.Required("notify_mobile", default=defaults.get("notify_mobile", False)): bool,
            **{vol.Required(key, default=defaults.get(key, False)): bool for key in (
                "notify_new_invoice", "remind_7", "remind_3", "remind_1", "remind_overdue"
            )},
            vol.Required(CONF_SCAN_HOURS, default=defaults.get(CONF_SCAN_HOURS, DEFAULT_SCAN_HOURS)):
                vol.In([3, 6, 12, 24]),
            vol.Required(CONF_READING_REMINDER, default=defaults.get(CONF_READING_REMINDER, False)): bool,
            vol.Required(CONF_READING_DAY, default=defaults.get(CONF_READING_DAY, 1)):
                vol.All(vol.Coerce(int), vol.Range(min=1, max=31)),
            vol.Required(CONF_READING_TIME, default=defaults.get(CONF_READING_TIME, "08:00:00")):
                selector.TimeSelector(),
            vol.Required(CONF_READING_REPEAT, default=defaults.get(CONF_READING_REPEAT, 3)):
                vol.In([0, 1, 2, 3, 7]),
            vol.Required(CONF_READING_STOP, default=defaults.get(CONF_READING_STOP, True)): bool,
            vol.Optional(CONF_MOBILE_TARGETS, default=defaults.get(CONF_MOBILE_TARGETS, previous)):
                selector.SelectSelector(selector.SelectSelectorConfig(
                    options=[{"value": t, "label": t.removeprefix("mobile_app_").replace("_", " ")
                              + (" (offline)" if t not in targets else "")} for t in choices],
                    multiple=True, mode=selector.SelectSelectorMode.DROPDOWN,
                )),
        }
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields), errors=errors)
