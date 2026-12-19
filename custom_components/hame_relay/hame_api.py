"""Hame Cloud HTTP API client.

Ported from tomquist/hame-relay (`src/hame_api.ts`) using aiohttp for Home Assistant.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
from dataclasses import dataclass
from typing import Any

import aiohttp

from .const import DEFAULT_BASE_URL
from .device_matrix import parse_version

_LOGGER = logging.getLogger(__name__)

_SECRET_RE = re.compile(r"\b(?P<key>token|pwd|mailbox)=[^&\s]*", re.IGNORECASE)
_FLOAT_PREFIX_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?")
_STATUS_TIMEOUT_SECONDS = 5.0
_DEFAULT_HEADERS = {"User-Agent": "Dart/2.19 (dart:io)"}


class HameApiError(Exception):
    """Base error for Hame Cloud API failures."""


class HameAuthError(HameApiError):
    """Raised when Hame Cloud credentials are rejected."""


class _HttpStatusError(HameApiError):
    """HTTP error carrying status code for retry decisions."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def redact_secrets(text: str) -> str:
    """Mask token, pwd, and mailbox query parameters in log/error strings."""
    return _SECRET_RE.sub(r"\g<key>=***", text)


def read_online_flag(value: Any) -> bool | None:
    """Interpret unambiguous online/offline values; return None when unknown."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "online", "connected"):
            return True
        if v in ("0", "false", "offline", "disconnected"):
            return False
    return None


@dataclass
class DeviceMqttStatus:
    """Cloud-reported MQTT session status for a device."""

    mqtt: Any = None
    ms: Any = None
    datetime: Any = None
    salt: str | None = None


@dataclass
class CloudDeviceInfo:
    """Device discovered from the Hame Cloud API."""

    device_id: str
    name: str
    mac: str
    device_type: str
    version: float
    version_text: str | None
    salt: str | None = None
    cloud_mqtt: DeviceMqttStatus | None = None
    broker_id: str | None = None
    remote_id: str | None = None

    @property
    def device_key(self) -> str:
        """Unique key matching hm2mqtt convention (`type:mac`)."""
        return f"{self.device_type}:{self.mac}"


def _should_retry(error: Exception) -> bool:
    if isinstance(error, _HttpStatusError):
        return error.status_code >= 500
    return isinstance(error, (TimeoutError, aiohttp.ClientError, OSError))


async def _with_retry(
    operation,
    operation_name: str,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 10.0,
):
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 2):
        try:
            result = await operation()
            if attempt > 1:
                _LOGGER.info("%s succeeded on attempt %d", operation_name, attempt)
            return result
        except (HameApiError, aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
            last_error = err
            if attempt <= max_retries and _should_retry(err):
                delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                _LOGGER.warning(
                    "%s failed on attempt %d/%d: %s. Retrying in %.1fs...",
                    operation_name,
                    attempt,
                    max_retries + 1,
                    redact_secrets(str(err)),
                    delay,
                )
                await asyncio.sleep(delay)
            else:
                if attempt <= max_retries:
                    _LOGGER.debug(
                        "%s failed with non-retryable error: %s",
                        operation_name,
                        redact_secrets(str(err)),
                    )
                else:
                    _LOGGER.error(
                        "%s failed after %d attempts: %s",
                        operation_name,
                        max_retries + 1,
                        redact_secrets(str(err)),
                    )
                break
    assert last_error is not None
    raise last_error


class HameApi:
    """Async client for the Hame/Marstek Cloud HTTP API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")

    async def fetch_device_token(self, mailbox: str, password: str) -> str:
        """Authenticate with Hame Cloud and return the session token."""
        hashed_password = hashlib.md5(password.encode("utf-8")).hexdigest()
        url = f"{self._base_url}/app/Solar/v2_get_device.php"
        params = {"mailbox": mailbox, "pwd": hashed_password}

        async def _request() -> str:
            async with self._session.get(
                url,
                params=params,
                headers=_DEFAULT_HEADERS,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status >= 400:
                    raise _HttpStatusError(
                        f"HTTP {resp.status}: {resp.reason}", resp.status
                    )
                data = await resp.json(content_type=None)

            if not isinstance(data, dict):
                raise HameApiError(
                    f"Unexpected non-object JSON response from token endpoint: {type(data).__name__}"
                )

            code = str(data.get("code", ""))
            msg = str(data.get("msg", ""))
            if code == "4":
                raise HameAuthError(
                    f"Incorrect password for {mailbox} ({code} - {msg})"
                )
            token = data.get("token")
            if code != "2" or not token:
                raise HameApiError(f"Unexpected API response code: {code} - {msg}")
            return str(token)

        return await _with_retry(_request, f"Fetch device token for {mailbox}")

    async def fetch_device_list(
        self, mailbox: str, token: str
    ) -> list[dict[str, Any]]:
        """Fetch registered devices from Hame Cloud."""
        url = f"{self._base_url}/ems/api/v1/getDeviceList"
        params = {"mailbox": mailbox, "token": token}

        async def _request() -> list[dict[str, Any]]:
            async with self._session.get(
                url,
                params=params,
                headers=_DEFAULT_HEADERS,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status >= 400:
                    raise _HttpStatusError(
                        f"HTTP {resp.status}: {resp.reason}", resp.status
                    )
                data = await resp.json(content_type=None)

            if not isinstance(data, dict):
                raise HameApiError(
                    f"Unexpected non-object JSON response from device list: {type(data).__name__}"
                )

            if data.get("code") != 1:
                raise HameApiError(
                    f"Unexpected API response from device list: "
                    f"{data.get('code')} - {data.get('msg')}"
                )
            devices = data.get("data")
            if not isinstance(devices, list):
                return []
            return devices

        return await _with_retry(_request, "Fetch device list")

    async def fetch_device_mqtt_status(
        self, devid: str, token: str
    ) -> DeviceMqttStatus | None:
        """Best-effort diagnostic lookup of a device's cloud MQTT session."""
        url = f"{self._base_url}/ems/api/v1/getDeviceMqttStatus"
        params = {"devid": devid, "token": token}

        try:
            async with self._session.get(
                url,
                params=params,
                headers=_DEFAULT_HEADERS,
                timeout=aiohttp.ClientTimeout(total=_STATUS_TIMEOUT_SECONDS),
            ) as resp:
                if resp.status >= 400:
                    _LOGGER.debug(
                        "Cloud MQTT status for %s: HTTP %s", devid, resp.status
                    )
                    return None
                body = await resp.json(content_type=None)

            if not isinstance(body, dict) or body.get("code") != 1 or not isinstance(
                body.get("data"), dict
            ):
                return None

            raw = body["data"]
            return DeviceMqttStatus(
                mqtt=raw.get("mqtt"),
                ms=raw.get("ms"),
                datetime=raw.get("datetime"),
                salt=raw.get("salt"),
            )
        except (HameApiError, aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug(
                "Cloud MQTT status for %s unavailable: %s",
                devid,
                redact_secrets(str(err)),
            )
            return None

    async def fetch_devices(
        self, mailbox: str, password: str
    ) -> list[CloudDeviceInfo]:
        """Authenticate and fetch all devices with parsed metadata."""
        token = await self.fetch_device_token(mailbox, password)
        raw_devices = await self.fetch_device_list(mailbox, token)

        devices: list[CloudDeviceInfo] = []
        for raw in raw_devices:
            devid = str(raw.get("devid", "")).strip()
            mac = str(raw.get("mac", "")).strip().replace(":", "").lower()
            device_type = str(raw.get("type", "")).strip().upper()
            name = str(raw.get("name", "") or device_type or devid).strip()
            raw_version = str(raw.get("version", "")).strip()
            salt = raw.get("salt")

            if not devid or not mac or not device_type:
                _LOGGER.warning("Skipping incomplete device record: %s", devid)
                continue

            exact = parse_version(raw_version)
            if math.isnan(exact):
                prefix_match = _FLOAT_PREFIX_RE.match(raw_version)
                parsed_v = float(prefix_match.group(0)) if prefix_match else 1.0
                version_text: str | None = None
                _LOGGER.warning(
                    "Could not read firmware version '%s' for %s exactly; assuming %s",
                    raw_version,
                    devid,
                    parsed_v,
                )
            else:
                parsed_v = exact
                version_text = raw_version

            cloud_mqtt = await self.fetch_device_mqtt_status(devid, token)
            cloud_online = read_online_flag(cloud_mqtt.mqtt if cloud_mqtt else None)
            if cloud_online is False:
                _LOGGER.warning(
                    "Device %s (%s) is currently offline in Marstek cloud",
                    devid,
                    device_type,
                )

            devices.append(
                CloudDeviceInfo(
                    device_id=devid,
                    name=name,
                    mac=mac,
                    device_type=device_type,
                    version=parsed_v,
                    version_text=version_text,
                    salt=str(salt) if salt is not None else None,
                    cloud_mqtt=cloud_mqtt,
                )
            )

        _LOGGER.info("Fetched %d device(s) from Hame Cloud API", len(devices))
        return devices
