"""The Hame Relay (Direct Cloud) integration for Home Assistant."""

from __future__ import annotations

import logging
from pathlib import Path

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .cert_fetcher import CertFetchError, async_fetch_certs_from_ghcr
from .cloud_client import BrokerConfigError, load_brokers
from .const import (
    CONF_CERTS_DIR,
    CONF_PASSWORD,
    CONF_USERNAME,
    DEFAULT_CERTS_SUBDIR,
    DOMAIN,
    ENABLE_GHCR_CERT_FETCH,
    PLATFORMS,
)
from .coordinator import HameRelayCoordinator
from .hame_api import HameApi, HameApiError, HameAuthError, redact_secrets

_LOGGER = logging.getLogger(__name__)


def _resolve_certs_dirs(hass: HomeAssistant, entry: ConfigEntry) -> list[Path]:
    """Return candidate directories for Hame cloud certificates."""
    dirs: list[Path] = []
    custom_dir = entry.options.get(CONF_CERTS_DIR) or entry.data.get(CONF_CERTS_DIR)
    if custom_dir:
        dirs.append(Path(custom_dir))
    dirs.append(Path(hass.config.path(DEFAULT_CERTS_SUBDIR)))
    dirs.append(Path(__file__).parent / "certs")
    return dirs


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Hame Relay from a config entry."""
    username: str = entry.data[CONF_USERNAME]
    password: str = entry.data[CONF_PASSWORD]

    brokers_json = Path(__file__).parent / "brokers.json"
    certs_dirs = _resolve_certs_dirs(hass, entry)
    try:
        brokers = await hass.async_add_executor_job(
            lambda: load_brokers(
                brokers_json, certs_dirs, quiet=ENABLE_GHCR_CERT_FETCH
            )
        )
    except BrokerConfigError as err:
        raise ConfigEntryNotReady(str(err)) from err

    session = async_get_clientsession(hass)

    if not brokers and ENABLE_GHCR_CERT_FETCH:
        target_certs_dir = Path(hass.config.path(DEFAULT_CERTS_SUBDIR))
        try:
            await async_fetch_certs_from_ghcr(
                session,
                target_certs_dir,
                run_in_executor=hass.async_add_executor_job,
            )
            brokers = await hass.async_add_executor_job(
                load_brokers, brokers_json, certs_dirs
            )
        except (CertFetchError, BrokerConfigError) as err:
            raise ConfigEntryNotReady(
                f"Failed to auto-fetch Hame cloud certificates: {err}"
            ) from err

    if not brokers:
        raise ConfigEntryNotReady(
            "No Hame cloud broker certificates found. Place your Hame cloud certs in "
            f"'{hass.config.path(DEFAULT_CERTS_SUBDIR)}' (see README)."
        )

    api = HameApi(session)
    try:
        devices = await api.fetch_devices(username, password)
    except HameAuthError as err:
        raise ConfigEntryAuthFailed(redact_secrets(str(err))) from err
    except (HameApiError, aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
        raise ConfigEntryNotReady(f"Hame API error: {redact_secrets(str(err))}") from err

    if not devices:
        raise ConfigEntryNotReady("No devices found in your Hame account")

    try:
        coordinator = HameRelayCoordinator(hass, entry, brokers, devices)
    except BrokerConfigError as err:
        raise ConfigEntryNotReady(str(err)) from err

    if not coordinator.devices:
        raise ConfigEntryNotReady(
            "No supported Hame/Marstek devices found in your account"
        )

    try:
        await coordinator.async_start()
        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
        entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BrokerConfigError as err:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        await coordinator.async_stop()
        raise ConfigEntryNotReady(str(err)) from err
    except Exception:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        await coordinator.async_stop()
        raise

    _LOGGER.info(
        "Hame Relay initialized with %d active device(s) (%d ignored)",
        len(coordinator.devices),
        len(coordinator.cloud_client.ignored_devices),
    )
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: HameRelayCoordinator | None = hass.data.get(DOMAIN, {}).pop(
            entry.entry_id, None
        )
        if coordinator is not None:
            await coordinator.async_stop()
    return unload_ok
