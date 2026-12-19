"""Config flow and options flow for Hame Relay (Direct Cloud)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_ALLOWED_TIMEOUTS,
    CONF_CERTS_DIR,
    CONF_PASSWORD,
    CONF_POLL_CELL_DATA,
    CONF_POLLING_INTERVAL,
    CONF_USERNAME,
    DEFAULT_ALLOWED_TIMEOUTS,
    DEFAULT_POLL_CELL_DATA,
    DEFAULT_POLLING_INTERVAL,
    DOMAIN,
)
from .hame_api import HameApi, HameApiError, HameAuthError, redact_secrets

_LOGGER = logging.getLogger(__name__)


class HameRelayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Hame Relay."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step (Hame account login)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            password = user_input[CONF_PASSWORD]

            await self.async_set_unique_id(username.lower())
            self._abort_if_unique_id_configured()

            session = async_get_clientsession(self.hass)
            api = HameApi(session)
            try:
                devices = await api.fetch_devices(username, password)
            except HameAuthError:
                errors["base"] = "invalid_auth"
            except (HameApiError, aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
                _LOGGER.warning(
                    "Hame Cloud connection failed during setup: %s",
                    redact_secrets(str(err)),
                )
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during Hame Relay setup")
                errors["base"] = "unknown"
            else:
                if not devices:
                    errors["base"] = "no_devices"
                else:
                    return self.async_create_entry(
                        title=f"Hame Relay ({username})",
                        data={
                            CONF_USERNAME: username,
                            CONF_PASSWORD: password,
                            CONF_POLLING_INTERVAL: user_input.get(
                                CONF_POLLING_INTERVAL, DEFAULT_POLLING_INTERVAL
                            ),
                            CONF_POLL_CELL_DATA: user_input.get(
                                CONF_POLL_CELL_DATA, DEFAULT_POLL_CELL_DATA
                            ),
                        },
                    )

        schema = vol.Schema(
            {
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): str,
                vol.Optional(
                    CONF_POLLING_INTERVAL, default=DEFAULT_POLLING_INTERVAL
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                vol.Optional(
                    CONF_POLL_CELL_DATA, default=DEFAULT_POLL_CELL_DATA
                ): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when Hame credentials expire or change."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm new credentials for an existing config entry."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            username = reauth_entry.data[CONF_USERNAME]
            password = user_input[CONF_PASSWORD]

            session = async_get_clientsession(self.hass)
            api = HameApi(session)
            try:
                await api.fetch_device_token(username, password)
            except HameAuthError:
                errors["base"] = "invalid_auth"
            except (HameApiError, aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
                _LOGGER.warning(
                    "Hame Cloud connection failed during reauth: %s",
                    redact_secrets(str(err)),
                )
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error during reauth")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data_updates={CONF_PASSWORD: password},
                )

        schema = vol.Schema({vol.Required(CONF_PASSWORD): str})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"username": reauth_entry.data[CONF_USERNAME]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return HameRelayOptionsFlow()


class HameRelayOptionsFlow(OptionsFlow):
    """Handle Hame Relay integration options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling, cell data, and certificate directory options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = self.config_entry.options.get(
            CONF_POLLING_INTERVAL,
            self.config_entry.data.get(CONF_POLLING_INTERVAL, DEFAULT_POLLING_INTERVAL),
        )
        current_timeouts = self.config_entry.options.get(
            CONF_ALLOWED_TIMEOUTS,
            self.config_entry.data.get(CONF_ALLOWED_TIMEOUTS, DEFAULT_ALLOWED_TIMEOUTS),
        )
        current_cell = self.config_entry.options.get(
            CONF_POLL_CELL_DATA,
            self.config_entry.data.get(CONF_POLL_CELL_DATA, DEFAULT_POLL_CELL_DATA),
        )
        current_certs = self.config_entry.options.get(
            CONF_CERTS_DIR,
            self.config_entry.data.get(CONF_CERTS_DIR, ""),
        )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_POLLING_INTERVAL, default=current_interval
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
                vol.Optional(
                    CONF_ALLOWED_TIMEOUTS, default=current_timeouts
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=20)),
                vol.Optional(CONF_POLL_CELL_DATA, default=current_cell): bool,
                vol.Optional(CONF_CERTS_DIR, default=current_certs): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
