"""Constants for the Hame Relay integration."""

from __future__ import annotations

DOMAIN = "hame_relay"
NAME = "Hame Relay (Direct Cloud)"
VERSION = "0.1.0-beta.3"

PLATFORMS = [
    "sensor",
    "binary_sensor",
    "switch",
    "number",
    "select",
    "button",
]

# Configuration keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_POLLING_INTERVAL = "polling_interval"
CONF_RESPONSE_TIMEOUT = "response_timeout"
CONF_ALLOWED_TIMEOUTS = "allowed_consecutive_timeouts"
CONF_POLL_CELL_DATA = "poll_cell_data"
CONF_CERTS_DIR = "certs_dir"
CONF_DEFAULT_BROKER_ID = "default_broker_id"

# Defaults
DEFAULT_BASE_URL = "https://eu.hamedata.com"
DEFAULT_POLLING_INTERVAL = 60  # seconds
DEFAULT_RESPONSE_TIMEOUT = 15  # seconds
DEFAULT_ALLOWED_TIMEOUTS = 3
DEFAULT_POLL_CELL_DATA = False
DEFAULT_BROKER_ID = "hame-2024"
DEFAULT_CERTS_SUBDIR = "hame_relay/certs"

# Certificate delivery mode:
#   Option 3 (default, ENABLE_GHCR_CERT_FETCH = True):
#     - On first setup (when no local/bundled certs exist), the integration
#       fetches /app/certs/* from GHCR_CERT_IMAGE_REPO into
#       <ha_config>/hame_relay/certs/ via the OCI HTTP API (no Docker needed).
#     - By default this points to our own tiny `FROM scratch` GHCR package
#       built from GitHub Actions Secrets (.github/workflows/release.yml).
#   Option 2:
#     - Point GHCR_CERT_IMAGE_REPO to "tomquist/hame-relay" instead.
#   Option 1 (ENABLE_GHCR_CERT_FETCH = False):
#     - Disable auto-fetch and supply certs locally in <ha_config>/hame_relay/certs/
#       or bundle them directly into custom_components/hame_relay/certs/.
#   Note: Local/bundled certs always take priority and skip the network fetch.
ENABLE_GHCR_CERT_FETCH = True
GHCR_CERT_IMAGE_REPO = "pergolafabio/hame-relay-certs"
GHCR_CERT_IMAGE_TAG = "latest"

# Cloud broker quotas (measured against Hame/Marstek live endpoints in hame-relay)
MAX_TOPICS_PER_SUBSCRIBE = 8
MAX_SUBSCRIPTIONS_PER_CONNECTION = 50
CLOUD_KEEPALIVE = 30

# Broker identifiers
BROKER_2024 = "hame-2024"
BROKER_2025 = "hame-2025"

# Monotonic counter thresholds (from hm2mqtt)
CT002_ENERGY_HOLD_DROPS_UP_TO_WH = 1050
HMI_TOTAL_ENERGY_HALVING_MAX_FIRMWARE = 202
HMI_TOTAL_ENERGY_HOLD_DROPS_UP_TO_KWH = 0.02
MONOTONIC_RESET_CONFIRMATIONS = 1

# Minimum poll interval for slow cumulative phase energy counters (5 minutes)
MIN_PHASE_ENERGY_POLL_INTERVAL = 300
