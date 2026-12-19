"""Direct mTLS cloud client for Hame/Marstek brokers (no local MQTT broker needed).

Connects directly to the Hame/Marstek cloud MQTTS broker(s) internally using paho-mqtt,
following the exact routing, topic encryption, and subscription quota rules from
tomquist/hame-relay.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import ssl
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import paho.mqtt.client as mqtt

from .const import (
    CLOUD_KEEPALIVE,
    DEFAULT_BROKER_ID,
    MAX_SUBSCRIPTIONS_PER_CONNECTION,
    MAX_TOPICS_PER_SUBSCRIBE,
)
from .device_matrix import (
    broker_for_version,
    is_astra_meter_family,
    is_astra_meter_synthetic_mac,
    supports_vid,
)
from .encryption import calculate_new_version_topic_id
from .hame_api import CloudDeviceInfo
from .topic import CommonHelper

_LOGGER = logging.getLogger(__name__)


class BrokerConfigError(Exception):
    """Raised when cloud broker definitions or mTLS certificates are missing/invalid."""


@dataclass(frozen=True)
class BrokerConfig:
    """Resolved configuration for one Hame/Marstek cloud broker."""

    broker_id: str
    url: str
    ca_pem: str
    cert_pem: str
    key_pem: str
    topic_prefix: str
    client_id_prefix: str
    topic_encryption_key: str | None = None


def _resolve_at_value(raw_value: str, search_dirs: list[Path]) -> str:
    """Resolve a `@path` reference against candidate certificate directories."""
    if not raw_value.startswith("@"):
        return raw_value.strip()

    rel_path = raw_value[1:]
    # Also support bare filename lookup inside certs dir (e.g. `@certs/ca.crt` -> `ca.crt`)
    rel_name = Path(rel_path).name

    for base_dir in search_dirs:
        candidate = base_dir / rel_path
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
        alt_candidate = base_dir / rel_name
        if alt_candidate.is_file():
            return alt_candidate.read_text(encoding="utf-8").strip()

    raise BrokerConfigError(
        f"Missing required cloud certificate/config file '{rel_path}'. "
        f"Searched in: {', '.join(str(d) for d in search_dirs)}"
    )


def load_brokers(
    brokers_json_path: Path,
    extra_certs_dirs: list[Path] | None = None,
    *,
    quiet: bool = False,
) -> dict[str, BrokerConfig]:
    """Load and resolve broker configurations from brokers.json + certs directories."""
    if not brokers_json_path.is_file():
        raise BrokerConfigError(f"brokers.json not found at {brokers_json_path}")

    try:
        raw_data = json.loads(brokers_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise BrokerConfigError(f"Failed to read {brokers_json_path}: {err}") from err
    if not isinstance(raw_data, dict):
        raise BrokerConfigError(f"Invalid brokers.json format at {brokers_json_path}")
    search_dirs: list[Path] = []
    if extra_certs_dirs:
        search_dirs.extend(extra_certs_dirs)
    search_dirs.append(brokers_json_path.parent)
    search_dirs.append(brokers_json_path.parent / "certs")

    brokers: dict[str, BrokerConfig] = {}
    for broker_id, entry in raw_data.items():
        try:
            url = _resolve_at_value(entry["url"], search_dirs)
            ca_pem = _resolve_at_value(entry["ca"], search_dirs)
            cert_pem = _resolve_at_value(entry["cert"], search_dirs)
            key_pem = _resolve_at_value(entry["key"], search_dirs)
            enc_key: str | None = None
            if entry.get("topic_encryption_key"):
                enc_key = _resolve_at_value(entry["topic_encryption_key"], search_dirs)
        except BrokerConfigError as err:
            if quiet:
                _LOGGER.debug("Broker '%s' is not configured yet: %s", broker_id, err)
            else:
                _LOGGER.warning("Broker '%s' is not configured: %s", broker_id, err)
            continue

        if not url or not ca_pem or not cert_pem or not key_pem:
            _LOGGER.warning("Broker '%s' has empty certificate/URL values", broker_id)
            continue

        brokers[broker_id] = BrokerConfig(
            broker_id=broker_id,
            url=url,
            ca_pem=ca_pem,
            cert_pem=cert_pem,
            key_pem=key_pem,
            topic_prefix=entry.get("topic_prefix", "hame_energy/"),
            client_id_prefix=entry.get("client_id_prefix", "hm_"),
            topic_encryption_key=enc_key,
        )

    return brokers


def resolve_device_routing(
    device: CloudDeviceInfo,
    brokers: dict[str, BrokerConfig],
    default_broker_id: str = DEFAULT_BROKER_ID,
) -> tuple[str, str]:
    """Determine `(broker_id, remote_id)` for a device using hame-relay's exact logic."""
    version_arg = device.version_text if device.version_text is not None else device.version
    broker_id = device.broker_id or broker_for_version(device.device_type, version_arg) or default_broker_id

    broker = brokers.get(broker_id)
    if broker is None:
        raise BrokerConfigError(
            f"Broker '{broker_id}' required by {device.device_type} ({device.device_id}) "
            f"is not configured. Please place your Hame cloud certificates in the certs directory."
        )

    if device.remote_id:
        return broker_id, device.remote_id

    # Salt-based (`cq`) topic ID resolution
    salt_topic_id = None
    if device.salt and supports_vid(device.device_type, version_arg):
        salt_topic_id = CommonHelper.resolve_topic_id(
            device.salt, device.mac, device.device_type
        )
        if not salt_topic_id.id:
            _LOGGER.debug(
                "Device %s has no active salt topic ID (%s); falling back to topic encryption",
                device.device_id,
                salt_topic_id.kind,
            )

    if is_astra_meter_family(device.device_type) and is_astra_meter_synthetic_mac(device.mac):
        if not broker.topic_encryption_key:
            raise BrokerConfigError(
                f"Broker '{broker_id}' missing topic_encryption_key for AstraMeter device {device.device_id}"
            )
        remote_id = _encrypt_topic_id(broker_id, broker.topic_encryption_key, device.mac)
    elif salt_topic_id and salt_topic_id.id:
        remote_id = salt_topic_id.id
    elif broker.topic_encryption_key:
        remote_id = _encrypt_topic_id(broker_id, broker.topic_encryption_key, device.mac)
    else:
        remote_id = device.device_id

    return broker_id, remote_id


def _encrypt_topic_id(broker_id: str, key_hex: str, mac: str) -> str:
    """Validate hex encryption key and derive AES-128-CBC topic ID."""
    try:
        key_bytes = bytes.fromhex(key_hex)
        return calculate_new_version_topic_id(key_bytes, mac)
    except ValueError as err:
        raise BrokerConfigError(
            f"Invalid topic_encryption_key for broker '{broker_id}': {err}"
        ) from err


def limit_to_subscribable(
    devices: list[CloudDeviceInfo],
    max_subs: int = MAX_SUBSCRIPTIONS_PER_CONNECTION,
) -> tuple[list[CloudDeviceInfo], list[CloudDeviceInfo]]:
    """Split devices into those within broker quota and those exceeding it."""
    return devices[:max_subs], devices[max_subs:]


class _BrokerConnection:
    """Single mTLS connection to one Hame/Marstek cloud broker."""

    def __init__(
        self,
        broker: BrokerConfig,
        devices: list[CloudDeviceInfo],
        loop: asyncio.AbstractEventLoop,
        on_device_message: Callable[[CloudDeviceInfo, str], None],
        on_connection_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        self._broker = broker
        self._devices = devices
        self._loop = loop
        self._on_device_message = on_device_message
        self._on_connection_change = on_connection_change
        self._connected = False
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._client: mqtt.Client | None = None
        self._topic_to_device: dict[str, CloudDeviceInfo] = {}

        for dev in devices:
            sub_topic = f"{broker.topic_prefix}{dev.device_type}/device/{dev.remote_id}/ctrl"
            self._topic_to_device[sub_topic] = dev

    @property
    def is_connected(self) -> bool:
        """Return whether this cloud broker connection is currently established."""
        return self._connected

    def start(self) -> None:
        """Start the paho-mqtt background network loop with mTLS."""
        client_id = f"{self._broker.client_id_prefix}{secrets.token_hex(12)}"
        parsed = urlparse(self._broker.url)
        host = parsed.hostname
        if not host:
            raise BrokerConfigError(f"Invalid broker URL for {self._broker.broker_id}")
        # Hame/Marstek cloud URLs may use `mqtt://` without an explicit port,
        # matching hame-relay which always overrides protocol to `mqtts` (port 8883).
        port = parsed.port or 8883

        self._temp_dir = tempfile.TemporaryDirectory(prefix="hame_relay_tls_")
        try:
            temp_path = Path(self._temp_dir.name)
            ca_file = temp_path / "ca.crt"
            cert_file = temp_path / "client.crt"
            key_file = temp_path / "client.key"
            ca_file.write_text(self._broker.ca_pem, encoding="utf-8")
            cert_file.write_text(self._broker.cert_pem, encoding="utf-8")
            key_file.write_text(self._broker.key_pem, encoding="utf-8")

            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
                protocol=mqtt.MQTTv311,
            )
            client.tls_set(
                ca_certs=str(ca_file),
                certfile=str(cert_file),
                keyfile=str(key_file),
                tls_version=ssl.PROTOCOL_TLS_CLIENT,
            )
            client.reconnect_delay_set(min_delay=2, max_delay=60)
            client.on_connect = self._handle_connect
            client.on_disconnect = self._handle_disconnect
            client.on_message = self._handle_message
            client.on_log = self._handle_paho_log

            self._client = client
            _LOGGER.info(
                "[%s] Connecting to Hame cloud broker (%s:%s) for %d device(s)",
                self._broker.broker_id,
                host,
                port,
                len(self._devices),
            )
            client.connect_async(host, port, keepalive=CLOUD_KEEPALIVE)
            client.loop_start()
        except (ssl.SSLError, OSError, ValueError) as err:
            self._temp_dir.cleanup()
            self._temp_dir = None
            self._client = None
            raise BrokerConfigError(
                f"[{self._broker.broker_id}] Failed to initialize mTLS client: {err}"
            ) from err

    def _handle_paho_log(self, client, userdata, level: int, buf: str) -> None:
        if level == mqtt.MQTT_LOG_ERR:
            _LOGGER.error("[%s] MQTT client error: %s", self._broker.broker_id, buf)
        elif level == mqtt.MQTT_LOG_WARNING:
            _LOGGER.warning("[%s] MQTT client warning: %s", self._broker.broker_id, buf)
        else:
            _LOGGER.debug("[%s] MQTT: %s", self._broker.broker_id, buf)

    def _notify_connection_change(self, connected: bool) -> None:
        if self._on_connection_change is not None:
            self._loop.call_soon_threadsafe(
                self._on_connection_change, self._broker.broker_id, connected
            )

    def _handle_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if reason_code == 0:
            self._connected = True
            _LOGGER.info("[%s] Connected to Hame cloud broker", self._broker.broker_id)
            topics = list(self._topic_to_device.keys())
            # Respect broker's 8-topic-per-SUBSCRIBE-packet limit!
            for i in range(0, len(topics), MAX_TOPICS_PER_SUBSCRIBE):
                batch = [(t, 0) for t in topics[i : i + MAX_TOPICS_PER_SUBSCRIBE]]
                rc, _ = client.subscribe(batch)
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    _LOGGER.warning(
                        "[%s] Subscribe batch failed with rc=%s",
                        self._broker.broker_id,
                        rc,
                    )
            _LOGGER.debug(
                "[%s] Subscribed to %d device topic(s) in batches of %d",
                self._broker.broker_id,
                len(topics),
                MAX_TOPICS_PER_SUBSCRIBE,
            )
            self._notify_connection_change(True)
        else:
            self._connected = False
            _LOGGER.error(
                "[%s] Cloud broker rejected connection: %s",
                self._broker.broker_id,
                reason_code,
            )
            self._notify_connection_change(False)

    def _handle_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None) -> None:
        was_connected = self._connected
        self._connected = False
        if reason_code != 0:
            _LOGGER.warning(
                "[%s] Disconnected from Hame cloud broker (%s); will auto-reconnect",
                self._broker.broker_id,
                reason_code,
            )
        if was_connected:
            self._notify_connection_change(False)

    def _handle_message(self, client, userdata, msg: mqtt.MQTTMessage) -> None:
        device = self._topic_to_device.get(msg.topic)
        if device is None:
            return
        try:
            payload = msg.payload.decode("utf-8", errors="replace").strip()
        except (AttributeError, UnicodeDecodeError):
            return
        self._loop.call_soon_threadsafe(self._on_device_message, device, payload)

    def publish_command(self, device: CloudDeviceInfo, payload: str) -> bool:
        """Publish an App->Device command payload directly to the cloud broker."""
        if self._client is None or not self._connected:
            _LOGGER.debug(
                "[%s] Cannot publish to %s: cloud broker not connected",
                self._broker.broker_id,
                device.device_key,
            )
            return False
        topic = f"{self._broker.topic_prefix}{device.device_type}/App/{device.remote_id}/ctrl"
        try:
            info = self._client.publish(topic, payload.encode("utf-8"), qos=0)
        except (ValueError, OSError) as err:
            _LOGGER.warning(
                "[%s] Failed to publish command to %s: %s",
                self._broker.broker_id,
                device.device_key,
                err,
            )
            return False
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            _LOGGER.warning(
                "[%s] Publish to %s returned MQTT error code %s",
                self._broker.broker_id,
                device.device_key,
                info.rc,
            )
            return False
        return True

    def stop(self) -> None:
        """Disconnect and clean up temporary certificate files."""
        self._connected = False
        if self._client is not None:
            try:
                self._client.disconnect()
                self._client.loop_stop()
            except Exception:
                _LOGGER.debug("Error stopping cloud client", exc_info=True)
            self._client = None
        if self._temp_dir is not None:
            self._temp_dir.cleanup()
            self._temp_dir = None


class HameCloudClient:
    """Manages direct mTLS connections to all required Hame/Marstek cloud brokers."""

    def __init__(
        self,
        brokers: dict[str, BrokerConfig],
        devices: list[CloudDeviceInfo],
        loop: asyncio.AbstractEventLoop,
        on_device_message: Callable[[CloudDeviceInfo, str], None],
        default_broker_id: str = DEFAULT_BROKER_ID,
        on_connection_change: Callable[[str, bool], None] | None = None,
    ) -> None:
        self._brokers = brokers
        self._loop = loop
        self._on_device_message = on_device_message
        self._connections: dict[str, _BrokerConnection] = {}
        self._device_to_broker: dict[str, str] = {}
        self.active_devices: list[CloudDeviceInfo] = []
        self.ignored_devices: list[CloudDeviceInfo] = []

        devices_by_broker: dict[str, list[CloudDeviceInfo]] = {}
        for dev in devices:
            broker_id, remote_id = resolve_device_routing(
                dev, brokers, default_broker_id=default_broker_id
            )
            dev.broker_id = broker_id
            dev.remote_id = remote_id
            devices_by_broker.setdefault(broker_id, []).append(dev)

        for broker_id, broker_devices in devices_by_broker.items():
            subscribable, overflow = limit_to_subscribable(broker_devices)
            if overflow:
                _LOGGER.warning(
                    "Broker %s has %d devices, exceeding quota of %d; ignoring: %s",
                    broker_id,
                    len(broker_devices),
                    MAX_SUBSCRIPTIONS_PER_CONNECTION,
                    ", ".join(d.device_id for d in overflow),
                )
                self.ignored_devices.extend(overflow)

            for dev in subscribable:
                self._device_to_broker[dev.device_key] = broker_id
                self.active_devices.append(dev)

            self._connections[broker_id] = _BrokerConnection(
                broker=brokers[broker_id],
                devices=subscribable,
                loop=loop,
                on_device_message=on_device_message,
                on_connection_change=on_connection_change,
            )

    @property
    def is_connected(self) -> bool:
        """Return True if all configured cloud broker connections are active."""
        return bool(self._connections) and all(
            conn.is_connected for conn in self._connections.values()
        )

    def start(self) -> None:
        """Start all cloud broker connections."""
        for conn in self._connections.values():
            conn.start()

    def publish_command(self, device: CloudDeviceInfo, payload: str) -> bool:
        """Send a command payload directly to a device via its cloud broker."""
        broker_id = self._device_to_broker.get(device.device_key)
        if not broker_id or broker_id not in self._connections:
            _LOGGER.warning("No cloud broker connection for %s", device.device_key)
            return False
        return self._connections[broker_id].publish_command(device, payload)

    def stop(self) -> None:
        """Stop all cloud broker connections."""
        for conn in self._connections.values():
            conn.stop()
        self._connections.clear()
