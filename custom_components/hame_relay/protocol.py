"""Device protocol definitions, field parsers, entity specs, and command builders.

Consolidates device definitions ported from tomquist/hm2mqtt for all supported
Marstek/Hame families:
- B2500 V1 (HMB)
- B2500 V2/V3 (HMA, HMF, HMJ, HMK)
- Venus C/E/E3/A/D (HMG, VNSE3, VNSA, VNSD)
- Venus E Mini (VNSEMINI)
- Jupiter C/E/Plus (HMM, HMN, JPLS)
- CT002 Smart Meter (HME-2, HME-4, TPM-CN, TPM2)
- CT003 Smart Meter Reader (HME-3, HME-5, SMR)
- HMI Micro Inverter (HMI)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from .const import (
    CT002_ENERGY_HOLD_DROPS_UP_TO_WH,
    HMI_TOTAL_ENERGY_HALVING_MAX_FIRMWARE,
    HMI_TOTAL_ENERGY_HOLD_DROPS_UP_TO_KWH,
    MIN_PHASE_ENERGY_POLL_INTERVAL,
)
from .transforms import (
    MultiKeyTransformFn,
    TransformFn,
    bit_boolean,
    boolean,
    chain,
    ct002_energy,
    diff_values,
    divide,
    equals_boolean,
    hmi_total_energy,
    identity,
    in_range,
    map_values,
    max_values,
    min_values,
    multiply,
    negate,
    negate_if_positive,
    not_equals_boolean,
    number,
    pipe_value,
    round_value,
    sum_values,
    temperature,
    venus_pv_field,
)

EntityKind = Literal["sensor", "binary_sensor", "switch", "number", "select", "button"]


@dataclass(frozen=True)
class FieldSpec:
    """Mapping from raw payload key(s) to a canonical state key."""

    state_key: str
    raw_keys: str | tuple[str, ...]
    transform: TransformFn | MultiKeyTransformFn = field(default_factory=number)
    monotonic: bool = False
    monotonic_hold_drops_up_to: float | None = None
    allow_partial: bool = False
    skip_if: Callable[[dict[str, str]], bool] | None = None


@dataclass(frozen=True)
class EntitySpec:
    """Metadata describing a native Home Assistant entity."""

    kind: EntityKind
    key: str  # unique entity key & state_key (for buttons, command identifier)
    name: str
    device_class: str | None = None
    unit: str | None = None
    state_class: str | None = None
    icon: str | None = None
    entity_category: Literal["config", "diagnostic"] | None = None
    enabled_by_default: bool = True
    # Number-specific
    min_value: float | None = None
    max_value: float | None = None
    step: float = 1.0
    # Select-specific
    options: tuple[str, ...] = ()
    # Command builder: (value, device_state, device_type) -> list[str] of payloads (or None)
    command_builder: Callable[[Any, dict[str, Any], str], str | None] | None = None
    # Optional optimistic state updater: (value, device_state) -> dict[str, Any]
    optimistic_update: Callable[[Any, dict[str, Any]], dict[str, Any]] | None = None


@dataclass(frozen=True)
class MessageSpec:
    """Definition of one pollable/parseable message type for a device family."""

    name: str
    poll_payload: str
    is_message: Callable[[dict[str, str]], bool]
    fields: tuple[FieldSpec, ...]
    controls_availability: bool = False
    is_cell_data: bool = False
    min_poll_interval: int = 0
    should_poll: Callable[[dict[str, Any], str], bool] | None = None


@dataclass(frozen=True)
class DeviceFamily:
    """Complete protocol specification for a Hame/Marstek device family."""

    family_id: str
    model_name: str
    device_types: tuple[str, ...]
    messages: tuple[MessageSpec, ...]
    entities: tuple[EntitySpec, ...]
    beta: bool = False


def extract_base_type(device_type: str) -> str:
    """Extract base prefix before '-' (e.g. 'HMA-1' -> 'HMA')."""
    return device_type.strip().upper().split("-", 1)[0]


def parse_message_fields(
    values: dict[str, str], fields: tuple[FieldSpec, ...]
) -> dict[str, Any]:
    """Apply FieldSpecs to a parsed raw payload dictionary."""
    parsed: dict[str, Any] = {}
    for spec in fields:
        if spec.skip_if is not None and spec.skip_if(values):
            continue
        if isinstance(spec.raw_keys, str):
            raw = values.get(spec.raw_keys)
            if raw is None:
                continue
            val = spec.transform(raw)
            if val is not None:
                parsed[spec.state_key] = val
        else:
            present = {k: values[k] for k in spec.raw_keys if k in values}
            if spec.allow_partial:
                if not present:
                    continue
                val = spec.transform(present)
            else:
                if len(present) != len(spec.raw_keys):
                    continue
                val = spec.transform(present)
            if val is not None:
                parsed[spec.state_key] = val
    return parsed


# =============================================================================
# Shared helpers & command builders
# =============================================================================

_B2500_CELL_KEYS = tuple(f"c{i}" for i in range(1, 15))
_VENUS_CELL_KEYS = tuple(f"b_vo{i}" for i in range(1, 17))
_JUPITER_CELL_KEYS = tuple(f"vol{i}" for i in range(16))

_B2500_REQUIRED_KEYS = ("pe", "kn", "do", "p1", "p2", "w1", "w2", "vv", "o1", "o2", "g1", "g2")
_VENUS_REQUIRED_KEYS = ("tot_i", "tot_o", "grd_o", "cel_c", "wor_m")
_VENUS_MINI_REQUIRED_KEYS = ("gp", "lp", "soc", "be", "pmu", "wif_s", "mq_s", "m1", "time")
_JUPITER_REQUIRED_KEYS = (
    "ele_d", "ele_m", "ele_y", "pv1_p", "pv2_p", "grd_o", "cel_c", "wor_m", "dev_n",
)
_CT002_REQUIRED_KEYS = ("pwr_a", "pwr_b", "pwr_c", "pwr_t")
_SMR_REQUIRED_KEYS = ("pwr_t", "ver_v")
_HMI_REQUIRED_KEYS = ("ele_d", "pv1_v", "pv1_i", "pv1_p", "grd_f", "grd_v", "chp_t")


def _all_keys_present(required: tuple[str, ...]) -> Callable[[dict[str, str]], bool]:
    return lambda values: all(k in values for k in required)


# Non-flash B2500 command overrides (matches hm2mqtt b2500Base.ts `noFlashCommands`)
_B2500_NO_FLASH_CD: dict[int, int] = {
    3: 17,  # CHARGING_MODE
    4: 18,  # DISCHARGE_MODE
    5: 19,  # DISCHARGE_DEPTH
    7: 20,  # TIMED_DISCHARGE
}


def _b2500_cmd(cd: int, params: dict[str, Any], use_flash: bool = False) -> str:
    actual_cd = cd if use_flash else _B2500_NO_FLASH_CD.get(cd, cd)
    prefix = f"cd={actual_cd}"
    if not params:
        return prefix
    body = ",".join(f"{k}={v}" for k, v in params.items())
    return f"{prefix},{body}"


def _sync_time_payload(_val: Any, _state: dict[str, Any], _dtype: str) -> str:
    now = datetime.now(UTC)
    return (
        f"cd=8,yy={now.year},mm={now.month},rr={now.day},"
        f"hh={now.hour},mn={now.minute},ss={now.second},wy=0"
    )


# =============================================================================
# B2500 Shared Base (V1 & V2/V3)
# =============================================================================

_B2500_BASE_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("battery_percentage", "pe", in_range(0, 100)),
    FieldSpec("battery_capacity", "kn", number()),
    FieldSpec("discharge_depth", "do", number()),
    FieldSpec("input1_charging", "p1", bit_boolean(0)),
    FieldSpec("input1_pass_through", "p1", bit_boolean(1)),
    FieldSpec("input2_charging", "p2", bit_boolean(0)),
    FieldSpec("input2_pass_through", "p2", bit_boolean(1)),
    FieldSpec("input1_power", "w1", number()),
    FieldSpec("input2_power", "w2", number()),
    FieldSpec("total_input_power", ("w1", "w2"), sum_values()),
    FieldSpec("output1_active", "o1", boolean()),
    FieldSpec("output2_active", "o2", boolean()),
    FieldSpec("output1_power", "g1", number()),
    FieldSpec("output2_power", "g2", number()),
    FieldSpec("total_output_power", ("g1", "g2"), sum_values()),
    FieldSpec("temperature_low", "tl", temperature()),
    FieldSpec("temperature_high", "th", temperature()),
    FieldSpec("daily_charging_capacity", "tc", number(), monotonic=True),
    FieldSpec("daily_discharging_capacity", "tf", number(), monotonic=True),
    FieldSpec("firmware_version", "vv", identity()),
    FieldSpec("wifi_rssi", "wb", negate_if_positive()),
    FieldSpec("wifi_ssid", "wi", identity()),
    FieldSpec("extra_battery1_connected", "b1", boolean()),
    FieldSpec("extra_battery2_connected", "b2", boolean()),
    FieldSpec("extra_battery1_capacity", "k1", number()),
    FieldSpec("extra_battery2_capacity", "k2", number()),
    FieldSpec("scene", "cj", map_values({"0": "day", "1": "night", "2": "dusk_dawn"}, "unknown")),
    FieldSpec("region", "rg", map_values({"0": "eu", "1": "cn", "2": "non_eu"}, "unknown")),
)

_B2500_CELL_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("cell_voltage_min", _B2500_CELL_KEYS, min_values(scale=1000, ignore_zero=True)),
    FieldSpec("cell_voltage_max", _B2500_CELL_KEYS, max_values(scale=1000, ignore_zero=True)),
    FieldSpec("cell_voltage_diff", _B2500_CELL_KEYS, diff_values(scale=1000, ignore_zero=True)),
)

_B2500_BASE_ENTITIES: tuple[EntitySpec, ...] = (
    EntitySpec("sensor", "battery_percentage", "Battery Percentage", "battery", "%", "measurement"),
    EntitySpec("sensor", "battery_capacity", "Battery Capacity", "energy_storage", "Wh", "measurement"),
    EntitySpec("sensor", "input1_power", "Input 1 Power", "power", "W", "measurement"),
    EntitySpec("sensor", "input2_power", "Input 2 Power", "power", "W", "measurement"),
    EntitySpec("sensor", "total_input_power", "Total Input Power", "power", "W", "measurement"),
    EntitySpec("sensor", "output1_power", "Output 1 Power", "power", "W", "measurement"),
    EntitySpec("sensor", "output2_power", "Output 2 Power", "power", "W", "measurement"),
    EntitySpec("sensor", "total_output_power", "Total Output Power", "power", "W", "measurement"),
    EntitySpec("sensor", "temperature_low", "Temperature Low", "temperature", "°C", "measurement"),
    EntitySpec("sensor", "temperature_high", "Temperature High", "temperature", "°C", "measurement"),
    EntitySpec("sensor", "daily_charging_capacity", "Daily Charging Energy", "energy", "Wh", "total_increasing"),
    EntitySpec("sensor", "daily_discharging_capacity", "Daily Discharging Energy", "energy", "Wh", "total_increasing"),
    EntitySpec("sensor", "wifi_rssi", "WiFi RSSI", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
    EntitySpec("sensor", "wifi_ssid", "WiFi SSID", icon="mdi:wifi", entity_category="diagnostic", enabled_by_default=False),
    EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
    EntitySpec("sensor", "scene", "Scene", icon="mdi:weather-sunset", entity_category="diagnostic"),
    EntitySpec("sensor", "cell_voltage_min", "Min Cell Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
    EntitySpec("sensor", "cell_voltage_max", "Max Cell Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
    EntitySpec("sensor", "cell_voltage_diff", "Cell Voltage Difference", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
    EntitySpec("binary_sensor", "input1_charging", "Input 1 Charging", "power"),
    EntitySpec("binary_sensor", "input1_pass_through", "Input 1 Pass Through", "power"),
    EntitySpec("binary_sensor", "input2_charging", "Input 2 Charging", "power"),
    EntitySpec("binary_sensor", "input2_pass_through", "Input 2 Pass Through", "power"),
    EntitySpec("binary_sensor", "output1_active", "Output 1 Active", "power"),
    EntitySpec("binary_sensor", "output2_active", "Output 2 Active", "power"),
    EntitySpec("binary_sensor", "extra_battery1_connected", "Extra Battery 1 Connected", "connectivity", entity_category="diagnostic"),
    EntitySpec("binary_sensor", "extra_battery2_connected", "Extra Battery 2 Connected", "connectivity", entity_category="diagnostic"),
    EntitySpec(
        "number",
        "discharge_depth",
        "Discharge Depth",
        unit="%",
        icon="mdi:battery-arrow-down",
        entity_category="config",
        min_value=0,
        max_value=100,
        step=1,
        command_builder=lambda val, state, _t: _b2500_cmd(
            5, {"md": int(val)}, bool(state.get("use_flash_commands", False))
        ),
        optimistic_update=lambda val, _s: {"discharge_depth": int(val)},
    ),
    EntitySpec(
        "button",
        "refresh",
        "Refresh",
        icon="mdi:refresh",
        entity_category="diagnostic",
        command_builder=lambda _v, _s, _t: "cd=1",
    ),
    EntitySpec(
        "button",
        "restart",
        "Restart",
        device_class="restart",
        entity_category="config",
        enabled_by_default=False,
        command_builder=lambda _v, _s, _t: "cd=10",
    ),
    EntitySpec(
        "button",
        "factory_reset",
        "Factory Reset",
        icon="mdi:delete-forever",
        entity_category="config",
        enabled_by_default=False,
        command_builder=lambda _v, _s, _t: "cd=11",
    ),
)

# --- B2500 V1 (HMB) ---
B2500_V1_FAMILY = DeviceFamily(
    family_id="b2500_v1",
    model_name="Marstek B2500 V1",
    device_types=("HMB",),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_B2500_REQUIRED_KEYS),
            controls_availability=True,
            fields=_B2500_BASE_FIELDS
            + (
                FieldSpec("charging_mode", "cs", map_values({"0": "pv2PassThrough", "1": "chargeThenDischarge"})),
                FieldSpec("battery_output_threshold", "lv", number()),
                FieldSpec("output1_enabled", "cd", bit_boolean(0)),
                FieldSpec("output2_enabled", "cd", bit_boolean(1)),
            ),
        ),
        MessageSpec(
            name="cell_data",
            poll_payload="cd=13",
            is_message=lambda v: "c1" in v and "c2" in v,
            is_cell_data=True,
            fields=_B2500_CELL_FIELDS,
        ),
    ),
    entities=_B2500_BASE_ENTITIES
    + (
        EntitySpec(
            "select",
            "charging_mode",
            "Charging Mode",
            entity_category="config",
            options=("pv2PassThrough", "chargeThenDischarge"),
            command_builder=lambda val, state, _t: _b2500_cmd(
                3,
                {"md": 1 if val == "chargeThenDischarge" else 0},
                bool(state.get("use_flash_commands", False)),
            ),
            optimistic_update=lambda val, _s: {"charging_mode": str(val)},
        ),
        EntitySpec(
            "number",
            "battery_output_threshold",
            "Battery Output Threshold",
            device_class="power",
            unit="W",
            entity_category="config",
            min_value=0,
            max_value=800,
            step=10,
            command_builder=lambda val, state, _t: _b2500_cmd(
                6, {"md": int(val)}, bool(state.get("use_flash_commands", False))
            ),
            optimistic_update=lambda val, _s: {"battery_output_threshold": int(val)},
        ),
        EntitySpec(
            "switch",
            "output1_enabled",
            "Output 1 Enabled",
            icon="mdi:power-socket",
            command_builder=lambda on, state, _t: _b2500_cmd(
                4,
                {"md": (1 if on else 0) | (2 if state.get("output2_enabled") else 0)},
                True,
            ),
            optimistic_update=lambda on, _s: {"output1_enabled": bool(on)},
        ),
        EntitySpec(
            "switch",
            "output2_enabled",
            "Output 2 Enabled",
            icon="mdi:power-socket",
            command_builder=lambda on, state, _t: _b2500_cmd(
                4,
                {"md": (1 if state.get("output1_enabled") else 0) | (2 if on else 0)},
                True,
            ),
            optimistic_update=lambda on, _s: {"output2_enabled": bool(on)},
        ),
    ),
)

# --- B2500 V2/V3 (HMA, HMF, HMJ, HMK) ---
_B2500_CT_POWER = in_range(-59999, 59999)

B2500_V2_FAMILY = DeviceFamily(
    family_id="b2500_v2",
    model_name="Marstek B2500 V2/V3",
    device_types=("HMA", "HMF", "HMJ", "HMK"),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_B2500_REQUIRED_KEYS),
            controls_availability=True,
            fields=_B2500_BASE_FIELDS
            + (
                FieldSpec(
                    "charging_mode",
                    "md",
                    map_values({"0": "chargeDischargeSimultaneously", "1": "chargeThenDischarge"}),
                ),
                FieldSpec("adaptive_mode", "am", boolean()),
                FieldSpec("surplus_feed_in", "fc", boolean()),
                FieldSpec("smart_meter_power", "st", _B2500_CT_POWER),
                FieldSpec("smart_meter_phase1_power", "m1", _B2500_CT_POWER),
                FieldSpec("smart_meter_phase2_power", "m2", _B2500_CT_POWER),
                FieldSpec("smart_meter_phase3_power", "m3", _B2500_CT_POWER),
            ),
        ),
        MessageSpec(
            name="cell_data",
            poll_payload="cd=13",
            is_message=lambda v: "c1" in v and "c2" in v,
            is_cell_data=True,
            fields=_B2500_CELL_FIELDS,
        ),
    ),
    entities=_B2500_BASE_ENTITIES
    + (
        EntitySpec("sensor", "smart_meter_power", "Smart Meter Total Power", "power", "W", "measurement"),
        EntitySpec("sensor", "smart_meter_phase1_power", "Smart Meter Phase 1 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "smart_meter_phase2_power", "Smart Meter Phase 2 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "smart_meter_phase3_power", "Smart Meter Phase 3 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec(
            "select",
            "charging_mode",
            "Charging Mode",
            entity_category="config",
            options=("chargeDischargeSimultaneously", "chargeThenDischarge"),
            command_builder=lambda val, state, _t: _b2500_cmd(
                3,
                {"md": 1 if val == "chargeThenDischarge" else 0},
                bool(state.get("use_flash_commands", False)),
            ),
            optimistic_update=lambda val, _s: {"charging_mode": str(val)},
        ),
        EntitySpec(
            "switch",
            "adaptive_mode",
            "Adaptive Mode",
            icon="mdi:auto-mode",
            command_builder=lambda on, state, _t: _b2500_cmd(
                4, {"md": 1 if on else 0}, bool(state.get("use_flash_commands", False))
            ),
            optimistic_update=lambda on, _s: {"adaptive_mode": bool(on)},
        ),
        EntitySpec(
            "switch",
            "surplus_feed_in",
            "Surplus Feed-in",
            icon="mdi:transmission-tower-export",
            command_builder=lambda on, _s, _t: f"cd=31,touchuan_disa={0 if on else 1}",
            optimistic_update=lambda on, _s: {"surplus_feed_in": bool(on)},
        ),
        EntitySpec(
            "button",
            "sync_time",
            "Sync Time",
            icon="mdi:clock-sync",
            entity_category="config",
            command_builder=_sync_time_payload,
        ),
    ),
)

# =============================================================================
# Venus C/E/E3/A/D (HMG, VNSE3, VNSA, VNSD)
# =============================================================================

_VENUS_WORKING_MODE_MAP = {
    "0": "automatic",
    "1": "manual",
    "2": "trading",
    "3": "passive",
    "4": "modbus",
    "5": "ai",
}

_VENUS_WORKING_MODE_CMD = {
    "automatic": "cd=2,md=0",
    "manual": "cd=2,md=1",
    "trading": "cd=2,md=2",
    "ai": "cd=2,md=5,nl=1",
}

_VENUS_WORKING_STATUS_MAP = {
    "0": "sleep",
    "1": "standby",
    "2": "charging",
    "3": "discharging",
    "4": "backup",
    "5": "upgrading",
    "6": "bypass",
}

_VENUS_CT_STATUS_MAP = {
    "0": "disconnected",
    "1": "connected",
    "2": "connecting",
}

_VENUS_BATTERY_STATUS_MAP = {
    "1": "notWorking",
    "2": "charging",
    "3": "discharging",
}

_JUPITER_BATTERY_STATUS_MAP = {
    "0": "keep",
    "1": "charging",
    "2": "discharging",
}

VENUS_FAMILY = DeviceFamily(
    family_id="venus",
    model_name="Marstek Venus",
    device_types=("HMG", "VNSE3", "VNSA", "VNSD"),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_VENUS_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("total_charging_capacity", "tot_i", divide(100, 2), monotonic=True),
                FieldSpec("total_discharge_capacity", "tot_o", divide(100, 2), monotonic=True),
                FieldSpec("daily_charging_capacity", "ele_d", divide(100, 2), monotonic=True),
                FieldSpec("monthly_charging_capacity", "ele_m", divide(100, 2), monotonic=True),
                FieldSpec("daily_discharge_capacity", "grd_d", divide(100, 2), monotonic=True),
                FieldSpec("monthly_discharge_capacity", "grd_m", divide(100, 2), monotonic=True),
                FieldSpec("off_grid_power", "grd_f", number()),
                FieldSpec("combined_power", "grd_o", number()),
                FieldSpec("working_status", "grd_t", map_values(_VENUS_WORKING_STATUS_MAP, "unknown")),
                FieldSpec("ct_status", "gct_s", map_values(_VENUS_CT_STATUS_MAP, "unknown")),
                FieldSpec("battery_capacity", "cel_p", multiply(10)),
                FieldSpec("battery_soc", "cel_c", in_range(0, 100)),
                FieldSpec("battery_working_status", "cel_s", map_values(_VENUS_BATTERY_STATUS_MAP, "unknown")),
                FieldSpec("battery_power", "bp", number()),
                FieldSpec("grid_power", "gp", number()),
                FieldSpec("working_mode", "wor_m", map_values(_VENUS_WORKING_MODE_MAP, "unknown")),
                FieldSpec("auto_switch_working_mode", "cts_m", equals_boolean("1")),
                FieldSpec("backup_enabled", "bac_u", equals_boolean("1")),
                FieldSpec("led_enabled", "led", equals_boolean("1")),
                FieldSpec("surplus_feed_in", "fu", chain(pipe_value(0), equals_boolean("1"))),
                FieldSpec("local_api_enabled", "api", equals_boolean("1")),
                FieldSpec("bluetooth_advertising", "bl", equals_boolean("1")),
                FieldSpec("peak_shaving", "peak_status", equals_boolean("1")),
                FieldSpec("max_charging_power", "mcp_w", number()),
                FieldSpec("max_discharge_power", "mdp_w", number()),
                FieldSpec("depth_of_discharge", "dod", in_range(30, 90)),
                FieldSpec("recharge_mode", "dchrg_t", map_values({"0": "singlePhase", "1": "threePhase"})),
                FieldSpec("wifi_signal_strength", "wif_s", negate_if_positive()),
                FieldSpec("wifi_name", "wifi_n", identity()),
                FieldSpec("device_version", "dev_n", identity()),
                FieldSpec("firmware_version", "dev_n", identity()),
                FieldSpec("bms_version", "bms_v", identity()),
                FieldSpec("pv1_power", "pv1", venus_pv_field("power")),
                FieldSpec("pv2_power", "pv2", venus_pv_field("power")),
                FieldSpec("pv3_power", "pv3", venus_pv_field("power")),
                FieldSpec("pv4_power", "pv4", venus_pv_field("power")),
            ),
        ),
        MessageSpec(
            name="bms_info",
            poll_payload="cd=14",
            is_message=lambda v: "b_soc" in v and "b_vol" in v,
            is_cell_data=True,
            fields=(
                FieldSpec("bms_soc", "b_soc", in_range(0, 100)),
                FieldSpec("bms_soh", "b_soh", in_range(0, 100)),
                FieldSpec("bms_capacity", "b_cap", number()),
                FieldSpec("bms_voltage", "b_vol", divide(100, 2)),
                FieldSpec("bms_current", "b_cur", divide(10, 1)),
                FieldSpec("bms_temperature", "b_tem", number()),
                FieldSpec("min_cell_voltage", _VENUS_CELL_KEYS, min_values(ignore_zero=True)),
                FieldSpec("max_cell_voltage", _VENUS_CELL_KEYS, max_values(ignore_zero=True)),
                FieldSpec("cell_voltage_diff", _VENUS_CELL_KEYS, diff_values(ignore_zero=True)),
            ),
        ),
        MessageSpec(
            name="network_info",
            poll_payload="cd=26",
            is_message=lambda v: "ip" in v,
            min_poll_interval=MIN_PHASE_ENERGY_POLL_INTERVAL,
            fields=(
                FieldSpec("ip_address", "ip", identity()),
                FieldSpec("gateway", "gate", identity()),
                FieldSpec("subnet_mask", "mask", identity()),
                FieldSpec("dns_server", "dns", identity()),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "battery_soc", "Battery State of Charge", "battery", "%", "measurement"),
        EntitySpec("sensor", "battery_capacity", "Battery Capacity", "energy_storage", "Wh", "measurement"),
        EntitySpec("sensor", "battery_working_status", "Battery Working Status", icon="mdi:battery-sync"),
        EntitySpec("sensor", "working_status", "Working Status", icon="mdi:state-machine"),
        EntitySpec("sensor", "combined_power", "Combined Power", "power", "W", "measurement"),
        EntitySpec("sensor", "off_grid_power", "Off Grid Power", unit="VA", state_class="measurement"),
        EntitySpec("sensor", "battery_power", "Battery Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "grid_power", "Grid Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "ct_status", "CT Status", icon="mdi:meter-electric"),
        EntitySpec("sensor", "daily_charging_capacity", "Daily Charging Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "monthly_charging_capacity", "Monthly Charging Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "daily_discharge_capacity", "Daily Discharge Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "monthly_discharge_capacity", "Monthly Discharge Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "total_charging_capacity", "Total Charging Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "total_discharge_capacity", "Total Discharge Capacity", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "pv1_power", "PV1 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv2_power", "PV2 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv3_power", "PV3 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv4_power", "PV4 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "bms_soc", "BMS State of Charge", "battery", "%", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_soh", "BMS State of Health", unit="%", state_class="measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_voltage", "BMS Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_current", "BMS Current", "current", "A", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_temperature", "BMS Temperature", "temperature", "°C", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "min_cell_voltage", "Min Cell Voltage", "voltage", "mV", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "max_cell_voltage", "Max Cell Voltage", "voltage", "mV", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "cell_voltage_diff", "Cell Voltage Difference", "voltage", "mV", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "wifi_signal_strength", "WiFi Signal Strength", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_name", "WiFi Name", icon="mdi:wifi", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "ip_address", "IP Address", icon="mdi:ip-network", entity_category="diagnostic"),
        EntitySpec("sensor", "device_version", "Device Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec("sensor", "bms_version", "BMS Version", icon="mdi:information", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec(
            "select",
            "working_mode",
            "Working Mode",
            entity_category="config",
            options=("automatic", "manual", "ai"),
            command_builder=lambda val, _s, _t: _VENUS_WORKING_MODE_CMD.get(str(val)),
            optimistic_update=lambda val, _s: {"working_mode": str(val)},
        ),
        EntitySpec(
            "select",
            "recharge_mode",
            "Recharge Mode",
            entity_category="config",
            options=("singlePhase", "threePhase"),
            command_builder=lambda val, _s, _t: f"cd=18,dchrg={1 if val == 'threePhase' else 0}",
            optimistic_update=lambda val, _s: {"recharge_mode": str(val)},
        ),
        EntitySpec(
            "number",
            "depth_of_discharge",
            "Depth of Discharge",
            unit="%",
            icon="mdi:battery-arrow-down",
            entity_category="config",
            min_value=30,
            max_value=90,
            step=1,
            command_builder=lambda val, _s, _t: f"cd=56,dod={0 if int(val) == 88 else int(val)}",
            optimistic_update=lambda val, _s: {"depth_of_discharge": int(val)},
        ),
        EntitySpec(
            "number",
            "max_charging_power",
            "Max Charging Power",
            device_class="power",
            unit="W",
            entity_category="config",
            min_value=0,
            max_value=2500,
            step=10,
            command_builder=lambda val, _s, _t: f"cd=16,cp={int(val)}",
            optimistic_update=lambda val, _s: {"max_charging_power": int(val)},
        ),
        EntitySpec(
            "number",
            "max_discharge_power",
            "Max Discharge Power",
            device_class="power",
            unit="W",
            entity_category="config",
            min_value=1,
            max_value=2500,
            step=10,
            command_builder=lambda val, _s, _t: f"cd=17,dp={int(val)}",
            optimistic_update=lambda val, _s: {"max_discharge_power": int(val)},
        ),
        EntitySpec(
            "switch",
            "backup_enabled",
            "Backup Power",
            icon="mdi:power-plug",
            command_builder=lambda on, _s, _t: f"cd=11,bc={1 if on else 0}",
            optimistic_update=lambda on, _s: {"backup_enabled": bool(on)},
        ),
        EntitySpec(
            "switch",
            "auto_switch_working_mode",
            "Auto Switch Working Mode",
            icon="mdi:auto-mode",
            command_builder=lambda on, _s, _t: f"cd=8,dt={1 if on else 0}",
            optimistic_update=lambda on, _s: {"auto_switch_working_mode": bool(on)},
        ),
        EntitySpec(
            "switch",
            "led_enabled",
            "Status LED",
            icon="mdi:led-on",
            entity_category="config",
            command_builder=lambda on, _s, _t: f"cd=59,led={1 if on else 0}",
            optimistic_update=lambda on, _s: {"led_enabled": bool(on)},
        ),
        EntitySpec(
            "switch",
            "surplus_feed_in",
            "Surplus Feed-in",
            icon="mdi:transmission-tower-export",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, _s, _t: f"cd=43,full_d={1 if on else 0}",
            optimistic_update=lambda on, _s: {"surplus_feed_in": bool(on)},
        ),
        EntitySpec(
            "switch",
            "local_api_enabled",
            "Local API Enabled",
            icon="mdi:api",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, _s, _t: f"cd=30,api={1 if on else 0}",
            optimistic_update=lambda on, _s: {"local_api_enabled": bool(on)},
        ),
        EntitySpec(
            "switch",
            "bluetooth_advertising",
            "Bluetooth Advertising",
            icon="mdi:bluetooth",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, _s, _t: f"cd=55,adv={1 if on else 0}",
            optimistic_update=lambda on, _s: {"bluetooth_advertising": bool(on)},
        ),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            command_builder=lambda _v, _s, _t: "cd=1",
        ),
        EntitySpec(
            "button",
            "get_ct_power",
            "Get CT Power",
            icon="mdi:meter-electric",
            entity_category="diagnostic",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=19",
        ),
        EntitySpec(
            "button",
            "restart",
            "Restart",
            device_class="restart",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=28",
        ),
        EntitySpec(
            "button",
            "factory_reset",
            "Factory Reset",
            icon="mdi:delete-forever",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=5,rs=2",
        ),
    ),
)

# =============================================================================
# Venus E Mini (VNSEMINI) - Beta
# =============================================================================

_VENUS_MINI_WORKING_MODES = {
    "0": "automatic",
    "1": "ups",
    "2": "manual",
    "3": "ai",
}

_VENUS_MINI_WORKING_MODE_CMD = {
    "automatic": "cd=02,md=0",
    "ups": "cd=02,md=1",
    "manual": "cd=02,md=2",
    "ai": "cd=02,md=3",
}

VENUS_MINI_FAMILY = DeviceFamily(
    family_id="venus_e_mini",
    model_name="Marstek Venus E Mini",
    device_types=("VNSEMINI",),
    beta=True,
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=01",
            is_message=_all_keys_present(_VENUS_MINI_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("grid_power", "gp", number()),
                FieldSpec("load_power", "lp", number()),
                FieldSpec("battery_percentage", "soc", in_range(0, 100)),
                FieldSpec("battery_energy", "be", number()),
                FieldSpec("firmware_version", "pmu", identity()),
                FieldSpec("wifi_rssi", "wif_s", negate_if_positive()),
                FieldSpec("working_mode", "md", map_values(_VENUS_MINI_WORKING_MODES, "unknown")),
                FieldSpec("discharge_depth", "dod", in_range(30, 90)),
                FieldSpec("led_enabled", "led", equals_boolean("1")),
                FieldSpec("bluetooth_advertising", "ble", equals_boolean("1")),
                FieldSpec("local_api_enabled", "api", equals_boolean("1")),
            ),
        ),
        MessageSpec(
            name="network_info",
            poll_payload="cd=03",
            is_message=lambda v: "ip" in v,
            min_poll_interval=MIN_PHASE_ENERGY_POLL_INTERVAL,
            fields=(
                FieldSpec("ip_address", "ip", identity()),
                FieldSpec("gateway", "gate", identity()),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "battery_percentage", "Battery Percentage", "battery", "%", "measurement"),
        EntitySpec("sensor", "battery_energy", "Battery Energy", "energy_storage", "Wh", "measurement"),
        EntitySpec("sensor", "grid_power", "Grid Power", "power", "W", "measurement"),
        EntitySpec("sensor", "load_power", "Load Power", "power", "W", "measurement"),
        EntitySpec("sensor", "wifi_rssi", "WiFi RSSI", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
        EntitySpec("sensor", "ip_address", "IP Address", icon="mdi:ip-network", entity_category="diagnostic"),
        EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec(
            "select",
            "working_mode",
            "Working Mode",
            entity_category="config",
            options=("automatic", "ups", "manual", "ai"),
            command_builder=lambda val, _s, _t: _VENUS_MINI_WORKING_MODE_CMD.get(str(val)),
            optimistic_update=lambda val, _s: {"working_mode": str(val)},
        ),
        EntitySpec(
            "number",
            "discharge_depth",
            "Depth of Discharge",
            unit="%",
            icon="mdi:battery-arrow-down",
            entity_category="config",
            min_value=30,
            max_value=90,
            step=1,
            command_builder=lambda val, _s, _t: f"cd=44,do={int(val)}",
            optimistic_update=lambda val, _s: {"discharge_depth": int(val)},
        ),
        EntitySpec(
            "switch",
            "led_enabled",
            "Status LED",
            icon="mdi:led-on",
            entity_category="config",
            command_builder=lambda on, _s, _t: f"cd=56,led={0 if on else 1}",
            optimistic_update=lambda on, _s: {"led_enabled": bool(on)},
        ),
        EntitySpec(
            "switch",
            "bluetooth_advertising",
            "Bluetooth Advertising",
            icon="mdi:bluetooth",
            entity_category="config",
            command_builder=lambda on, _s, _t: f"cd=55,adv={2 if on else 1}",
            optimistic_update=lambda on, _s: {"bluetooth_advertising": bool(on)},
        ),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            command_builder=lambda _v, _s, _t: "cd=01",
        ),
    ),
)

# =============================================================================
# Jupiter C/E/Plus (HMM, HMN, JPLS)
# =============================================================================

_JUPITER_WORKING_MODE_MAP = {
    "0": "automatic",
    "1": "manual",
    "2": "ai",
}

_JUPITER_WORKING_MODE_CMD = {
    "automatic": "cd=2,md=1",
    "manual": "cd=2,md=2",
    "ai": "cd=2,md=5,nl=1",
}

JUPITER_FAMILY = DeviceFamily(
    family_id="jupiter",
    model_name="Marstek Jupiter",
    device_types=("HMM", "HMN", "JPLS"),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_JUPITER_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("daily_solar_energy", "ele_d", divide(100, 2), monotonic=True),
                FieldSpec("monthly_solar_energy", "ele_m", divide(100, 2), monotonic=True),
                FieldSpec("yearly_solar_energy", "ele_y", divide(100, 2), monotonic=True),
                FieldSpec("daily_grid_output_energy", "grd_d", divide(100, 2), monotonic=True),
                FieldSpec("monthly_grid_output_energy", "grd_m", divide(100, 2), monotonic=True),
                FieldSpec("pv1_power", "pv1_p", number()),
                FieldSpec("pv2_power", "pv2_p", number()),
                FieldSpec("pv3_power", "pv3_p", number()),
                FieldSpec("pv4_power", "pv4_p", number()),
                FieldSpec("total_pv_power", ("pv1_p", "pv2_p", "pv3_p", "pv4_p"), sum_values(), allow_partial=True),
                FieldSpec("pv1_active", "pv1_s", equals_boolean("1")),
                FieldSpec("pv2_active", "pv2_s", equals_boolean("1")),
                FieldSpec("pv3_active", "pv3_s", equals_boolean("1")),
                FieldSpec("pv4_active", "pv4_s", equals_boolean("1")),
                FieldSpec("grid_output_power", "grd_o", number()),
                FieldSpec("battery_power", "cel_p", number()),
                FieldSpec("battery_percentage", "cel_c", in_range(0, 100)),
                FieldSpec("battery_status", "cel_s", map_values(_JUPITER_BATTERY_STATUS_MAP, "unknown")),
                FieldSpec("working_mode", "wor_m", map_values(_JUPITER_WORKING_MODE_MAP, "unknown")),
                FieldSpec("discharge_depth", "dod", in_range(30, 90)),
                FieldSpec("surplus_feed_in", "ful_d", equals_boolean("1")),
                FieldSpec("bluetooth_advertising", "b_lck", equals_boolean("0")),
                FieldSpec("wifi_rssi", "wif_s", negate()),
                FieldSpec("wifi_ssid", "ssid", identity()),
                FieldSpec("firmware_version", "dev_n", identity()),
            ),
        ),
        MessageSpec(
            name="bms_info",
            poll_payload="cd=14",
            is_message=lambda v: "soc" in v and "b_vol" in v and "vol0" in v,
            is_cell_data=True,
            fields=(
                FieldSpec("bms_soh", "soh", in_range(0, 100)),
                FieldSpec("bms_voltage", "b_vol", divide(100, 2)),
                FieldSpec("bms_current", "b_cur", divide(10, 1)),
                FieldSpec("bms_temperature", "b_temp", divide(10, 1)),
                FieldSpec("cell_voltage_min", _JUPITER_CELL_KEYS, min_values(scale=1000, ignore_zero=True)),
                FieldSpec("cell_voltage_max", _JUPITER_CELL_KEYS, max_values(scale=1000, ignore_zero=True)),
                FieldSpec("cell_voltage_diff", _JUPITER_CELL_KEYS, diff_values(scale=1000, ignore_zero=True)),
            ),
        ),
        MessageSpec(
            name="network_info",
            poll_payload="cd=26",
            is_message=lambda v: "ip" in v,
            min_poll_interval=MIN_PHASE_ENERGY_POLL_INTERVAL,
            fields=(
                FieldSpec("ip_address", "ip", identity()),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "battery_percentage", "Battery Percentage", "battery", "%", "measurement"),
        EntitySpec("sensor", "battery_power", "Battery Power", "power", "W", "measurement"),
        EntitySpec("sensor", "battery_status", "Battery Status", icon="mdi:battery-sync"),
        EntitySpec("sensor", "grid_output_power", "Grid Output Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv1_power", "PV 1 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv2_power", "PV 2 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv3_power", "PV 3 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv4_power", "PV 4 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "total_pv_power", "Total PV Power", "power", "W", "measurement"),
        EntitySpec("sensor", "daily_solar_energy", "Daily Solar Energy", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "monthly_solar_energy", "Monthly Solar Energy", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "yearly_solar_energy", "Yearly Solar Energy", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "daily_grid_output_energy", "Daily Grid Output Energy", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "monthly_grid_output_energy", "Monthly Grid Output Energy", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "bms_soh", "Battery Health", "battery", "%", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_voltage", "Battery Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_current", "Battery Current", "current", "A", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "bms_temperature", "Battery Temperature", "temperature", "°C", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "cell_voltage_min", "Min Cell Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "cell_voltage_max", "Max Cell Voltage", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "cell_voltage_diff", "Cell Voltage Difference", "voltage", "V", "measurement", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "wifi_rssi", "WiFi RSSI", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_ssid", "WiFi SSID", icon="mdi:wifi", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "ip_address", "IP Address", icon="mdi:ip-network", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec("binary_sensor", "pv1_active", "PV 1 Active", "power"),
        EntitySpec("binary_sensor", "pv2_active", "PV 2 Active", "power"),
        EntitySpec("binary_sensor", "pv3_active", "PV 3 Active", "power"),
        EntitySpec("binary_sensor", "pv4_active", "PV 4 Active", "power"),
        EntitySpec(
            "select",
            "working_mode",
            "Working Mode",
            entity_category="config",
            options=("automatic", "manual", "ai"),
            command_builder=lambda val, _s, _t: _JUPITER_WORKING_MODE_CMD.get(str(val)),
            optimistic_update=lambda val, _s: {"working_mode": str(val)},
        ),
        EntitySpec(
            "number",
            "discharge_depth",
            "Depth of Discharge",
            unit="%",
            icon="mdi:battery-arrow-down",
            entity_category="config",
            min_value=30,
            max_value=90,
            step=1,
            command_builder=lambda val, _s, _t: f"cd=56,dod={int(val)}",
            optimistic_update=lambda val, _s: {"discharge_depth": int(val)},
        ),
        EntitySpec(
            "switch",
            "surplus_feed_in",
            "Surplus Feed-in",
            icon="mdi:transmission-tower-export",
            entity_category="config",
            command_builder=lambda on, _s, _t: f"cd=13,full_d={1 if on else 0}",
            optimistic_update=lambda on, _s: {"surplus_feed_in": bool(on)},
        ),
        EntitySpec(
            "switch",
            "bluetooth_advertising",
            "Bluetooth Advertising",
            icon="mdi:bluetooth",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, _s, _t: f"cd=57,adv={1 if on else 0}",
            optimistic_update=lambda on, _s: {"bluetooth_advertising": bool(on)},
        ),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            command_builder=lambda _v, _s, _t: "cd=1",
        ),
        EntitySpec(
            "button",
            "factory_reset",
            "Factory Reset",
            icon="mdi:delete-forever",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=5,rs=2",
        ),
    ),
)

# =============================================================================
# CT002 Smart Meter (HME-2, HME-4, TPM-CN, TPM2)
# =============================================================================


def _ct002_dir_cmd(phase_idx: int, reversed_val: bool, state: dict[str, Any], device_type: str) -> str:
    p1 = reversed_val if phase_idx == 0 else bool(state.get("phase1_measurement_reversed", False))
    p2 = reversed_val if phase_idx == 1 else bool(state.get("phase2_measurement_reversed", False))
    p3 = reversed_val if phase_idx == 2 else bool(state.get("phase3_measurement_reversed", False))
    mask = (1 if p1 else 0) | (2 if p2 else 0) | (4 if p3 else 0)
    param = "dir" if extract_base_type(device_type) == "TPM2" else "p1"
    return f"cd=5,{param}={mask}"


def _ct002_supports_measurements(state: dict[str, Any], device_type: str) -> bool:
    if device_type.upper() != "HME-4":
        return False
    try:
        return float(state.get("firmware_version", 0)) >= 124
    except (ValueError, TypeError):
        return False


CT002_FAMILY = DeviceFamily(
    family_id="ct002",
    model_name="Marstek CT002 Smart Meter",
    device_types=("HME", "TPM", "TPM2"),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_CT002_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("phase1_power", "pwr_a", number()),
                FieldSpec("phase2_power", "pwr_b", number()),
                FieldSpec("phase3_power", "pwr_c", number()),
                FieldSpec("total_power", "pwr_t", number()),
                FieldSpec("phase1_measurement_reversed", "cur_d", bit_boolean(0)),
                FieldSpec("phase2_measurement_reversed", "cur_d", bit_boolean(1)),
                FieldSpec("phase3_measurement_reversed", "cur_d", bit_boolean(2)),
                FieldSpec("slave_count", "slv_n", number()),
                FieldSpec("wifi_rssi", "wif_s", negate_if_positive()),
                FieldSpec("wifi_ssid", "ssid", identity()),
                FieldSpec("firmware_version", "ver_v", identity()),
            ),
        ),
        MessageSpec(
            name="phase_measurements",
            poll_payload="cd=31",
            is_message=lambda v: v.get("cd") == "31" and "va" in v,
            should_poll=_ct002_supports_measurements,
            fields=(
                FieldSpec("phase1_voltage", "va", number()),
                FieldSpec("phase2_voltage", "vb", number()),
                FieldSpec("phase3_voltage", "vc", number()),
                FieldSpec("phase1_current", "ia", number()),
                FieldSpec("phase2_current", "ib", number()),
                FieldSpec("phase3_current", "ic", number()),
            ),
        ),
        MessageSpec(
            name="phase_energy",
            poll_payload="cd=32",
            is_message=lambda v: v.get("cd") == "32" and "kwh_a" in v,
            min_poll_interval=MIN_PHASE_ENERGY_POLL_INTERVAL,
            should_poll=_ct002_supports_measurements,
            fields=(
                FieldSpec(
                    "total_positive_energy",
                    ("kwh_a", "kwh_b", "kwh_c"),
                    sum_values(each=ct002_energy()),
                    monotonic=True,
                    monotonic_hold_drops_up_to=CT002_ENERGY_HOLD_DROPS_UP_TO_WH,
                ),
                FieldSpec(
                    "total_negative_energy",
                    ("n_kwh_a", "n_kwh_b", "n_kwh_c"),
                    sum_values(each=ct002_energy()),
                    monotonic=True,
                    monotonic_hold_drops_up_to=CT002_ENERGY_HOLD_DROPS_UP_TO_WH,
                ),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "phase1_power", "Phase 1 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "phase2_power", "Phase 2 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "phase3_power", "Phase 3 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "total_power", "Total Power", "power", "W", "measurement"),
        EntitySpec("sensor", "phase1_voltage", "Phase 1 Voltage", "voltage", "V", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "phase2_voltage", "Phase 2 Voltage", "voltage", "V", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "phase3_voltage", "Phase 3 Voltage", "voltage", "V", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "phase1_current", "Phase 1 Current", "current", "A", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "phase2_current", "Phase 2 Current", "current", "A", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "phase3_current", "Phase 3 Current", "current", "A", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "total_positive_energy", "Total Positive Energy", "energy", "Wh", "total_increasing", enabled_by_default=False),
        EntitySpec("sensor", "total_negative_energy", "Total Negative Energy", "energy", "Wh", "total_increasing", enabled_by_default=False),
        EntitySpec("sensor", "slave_count", "Slave Count", icon="mdi:counter", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_rssi", "WiFi RSSI", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_ssid", "WiFi SSID", icon="mdi:wifi", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec(
            "switch",
            "phase1_measurement_reversed",
            "Phase 1 Measurement Reversed",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, s, t: _ct002_dir_cmd(0, bool(on), s, t),
            optimistic_update=lambda on, _s: {"phase1_measurement_reversed": bool(on)},
        ),
        EntitySpec(
            "switch",
            "phase2_measurement_reversed",
            "Phase 2 Measurement Reversed",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, s, t: _ct002_dir_cmd(1, bool(on), s, t),
            optimistic_update=lambda on, _s: {"phase2_measurement_reversed": bool(on)},
        ),
        EntitySpec(
            "switch",
            "phase3_measurement_reversed",
            "Phase 3 Measurement Reversed",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, s, t: _ct002_dir_cmd(2, bool(on), s, t),
            optimistic_update=lambda on, _s: {"phase3_measurement_reversed": bool(on)},
        ),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=1",
        ),
        EntitySpec(
            "button",
            "hardware_reset",
            "Hardware Reset",
            device_class="restart",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=8",
        ),
        EntitySpec(
            "button",
            "factory_reset",
            "Factory Reset",
            icon="mdi:delete-forever",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=11",
        ),
    ),
)

# =============================================================================
# CT003 Smart Meter Reader (SMR, HME-3, HME-5)
# =============================================================================

SMR_FAMILY = DeviceFamily(
    family_id="smr",
    model_name="Marstek CT003 Smart Meter Reader",
    device_types=("SMR", "HME-3", "HME-5"),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_SMR_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("phase1_power", "pwr_a", number()),
                FieldSpec("phase2_power", "pwr_b", number()),
                FieldSpec("phase3_power", "pwr_c", number()),
                FieldSpec("total_power", "pwr_t", number()),
                FieldSpec(
                    "total_energy",
                    "eng_t",
                    chain(divide(10), round_value(1)),
                    skip_if=lambda v: v.get("eng_t") == "0",
                ),
                FieldSpec("p1_device_connected", "har_f", not_equals_boolean("0")),
                FieldSpec("slave_count", "slv_n", number()),
                FieldSpec("wifi_rssi", "wif_s", negate_if_positive()),
                FieldSpec("wifi_ssid", "ssid", identity()),
                FieldSpec("firmware_version", "ver_v", identity()),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "phase1_power", "Phase 1 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "phase2_power", "Phase 2 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "phase3_power", "Phase 3 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "total_power", "Total Power", "power", "W", "measurement"),
        EntitySpec("sensor", "total_energy", "Total Energy", "energy", "Wh", "total"),
        EntitySpec("sensor", "slave_count", "Slave Count", icon="mdi:counter", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_rssi", "WiFi RSSI", "signal_strength", "dBm", "measurement", entity_category="diagnostic"),
        EntitySpec("sensor", "wifi_ssid", "WiFi SSID", icon="mdi:wifi", entity_category="diagnostic", enabled_by_default=False),
        EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec("binary_sensor", "p1_device_connected", "P1 Device Connected", "connectivity"),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=1",
        ),
        EntitySpec(
            "button",
            "hardware_reset",
            "Hardware Reset",
            device_class="restart",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda _v, _s, _t: "cd=8",
        ),
    ),
)

# =============================================================================
# HMI Micro Inverter (HMI)
# =============================================================================

_HMI_MODE_MAP = {
    "0": "normal",
    "1": "mppt_scan",
}

HMI_FAMILY = DeviceFamily(
    family_id="hmi",
    model_name="Marstek HMI Micro Inverter",
    device_types=("HMI",),
    messages=(
        MessageSpec(
            name="runtime",
            poll_payload="cd=1",
            is_message=_all_keys_present(_HMI_REQUIRED_KEYS),
            controls_availability=True,
            fields=(
                FieldSpec("daily_energy_generated", "ele_d", divide(100, 2), monotonic=True),
                FieldSpec("weekly_energy_generated", "ele_w", divide(100, 2), monotonic=True),
                FieldSpec("monthly_energy_generated", "ele_m", divide(100, 2), monotonic=True),
                FieldSpec(
                    "total_energy_generated",
                    ("ele_s", "ele_m", "ver_s"),
                    hmi_total_energy(HMI_TOTAL_ENERGY_HALVING_MAX_FIRMWARE),
                    monotonic=True,
                    monotonic_hold_drops_up_to=HMI_TOTAL_ENERGY_HOLD_DROPS_UP_TO_KWH,
                ),
                FieldSpec("pv1_voltage", "pv1_v", divide(10, 1)),
                FieldSpec("pv1_current", "pv1_i", divide(10, 1)),
                FieldSpec("pv1_power", "pv1_p", number()),
                FieldSpec("pv1_active", "pv1_s", equals_boolean("1")),
                FieldSpec("pv2_voltage", "pv2_v", divide(10, 1)),
                FieldSpec("pv2_current", "pv2_i", divide(10, 1)),
                FieldSpec("pv2_power", "pv2_p", number()),
                FieldSpec("pv2_active", "pv2_s", equals_boolean("1")),
                FieldSpec("pv3_voltage", "pv3_v", divide(10, 1)),
                FieldSpec("pv3_current", "pv3_i", divide(10, 1)),
                FieldSpec("pv3_power", "pv3_p", number()),
                FieldSpec("pv3_active", "pv3_s", equals_boolean("1")),
                FieldSpec("pv4_voltage", "pv4_v", divide(10, 1)),
                FieldSpec("pv4_current", "pv4_i", divide(10, 1)),
                FieldSpec("pv4_power", "pv4_p", number()),
                FieldSpec("pv4_active", "pv4_s", equals_boolean("1")),
                FieldSpec("grid_frequency", "grd_f", divide(100, 2)),
                FieldSpec("grid_voltage", "grd_v", divide(10, 1)),
                FieldSpec("grid_output_power", "grd_o", number()),
                FieldSpec("grid_connected", "grd_s", equals_boolean("1")),
                FieldSpec("chip_temperature", "chp_t", number()),
                FieldSpec("firmware_version", "ver_s", identity()),
                FieldSpec("max_output_power", "max_p", number()),
                FieldSpec("inverter_mode", "mpt_m", map_values(_HMI_MODE_MAP, "normal")),
                FieldSpec("grid_connection_ban", "rel_s", equals_boolean("0")),
            ),
        ),
    ),
    entities=(
        EntitySpec("sensor", "daily_energy_generated", "Daily Energy Generated", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "weekly_energy_generated", "Weekly Energy Generated", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "monthly_energy_generated", "Monthly Energy Generated", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "total_energy_generated", "Total Energy Generated", "energy", "kWh", "total_increasing"),
        EntitySpec("sensor", "grid_output_power", "Grid Output Power", "power", "W", "measurement"),
        EntitySpec("sensor", "grid_voltage", "Grid Voltage", "voltage", "V", "measurement"),
        EntitySpec("sensor", "grid_frequency", "Grid Frequency", "frequency", "Hz", "measurement"),
        EntitySpec("sensor", "chip_temperature", "Chip Temperature", "temperature", "°C", "measurement"),
        EntitySpec("sensor", "pv1_voltage", "PV1 Voltage", "voltage", "V", "measurement"),
        EntitySpec("sensor", "pv1_current", "PV1 Current", "current", "A", "measurement"),
        EntitySpec("sensor", "pv1_power", "PV1 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv2_voltage", "PV2 Voltage", "voltage", "V", "measurement"),
        EntitySpec("sensor", "pv2_current", "PV2 Current", "current", "A", "measurement"),
        EntitySpec("sensor", "pv2_power", "PV2 Power", "power", "W", "measurement"),
        EntitySpec("sensor", "pv3_voltage", "PV3 Voltage", "voltage", "V", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv3_current", "PV3 Current", "current", "A", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv3_power", "PV3 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv4_voltage", "PV4 Voltage", "voltage", "V", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv4_current", "PV4 Current", "current", "A", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "pv4_power", "PV4 Power", "power", "W", "measurement", enabled_by_default=False),
        EntitySpec("sensor", "firmware_version", "Firmware Version", icon="mdi:chip", entity_category="diagnostic"),
        EntitySpec("binary_sensor", "grid_connected", "Grid Connected", "connectivity"),
        EntitySpec("binary_sensor", "pv1_active", "PV1 Active", "power"),
        EntitySpec("binary_sensor", "pv2_active", "PV2 Active", "power"),
        EntitySpec(
            "number",
            "max_output_power",
            "Max Output Power",
            device_class="power",
            unit="W",
            entity_category="config",
            min_value=100,
            max_value=2000,
            step=10,
            command_builder=lambda val, _s, _t: f"cd=8,p1={int(val)}",
            optimistic_update=lambda val, _s: {"max_output_power": int(val)},
        ),
        EntitySpec(
            "switch",
            "grid_connection_ban",
            "Grid Connection Ban",
            icon="mdi:transmission-tower-off",
            entity_category="config",
            enabled_by_default=False,
            command_builder=lambda on, _s, _t: f"cd=22,p1={1 if on else 0}",
            optimistic_update=lambda on, _s: {"grid_connection_ban": bool(on)},
        ),
        EntitySpec(
            "button",
            "refresh",
            "Refresh",
            icon="mdi:refresh",
            entity_category="diagnostic",
            command_builder=lambda _v, _s, _t: "cd=1",
        ),
    ),
)


# =============================================================================
# Registry Lookup (exact type first, then base type)
# =============================================================================

ALL_FAMILIES: tuple[DeviceFamily, ...] = (
    SMR_FAMILY,  # HME-3, HME-5 must precede HME in CT002_FAMILY
    CT002_FAMILY,
    B2500_V1_FAMILY,
    B2500_V2_FAMILY,
    VENUS_MINI_FAMILY,
    VENUS_FAMILY,
    JUPITER_FAMILY,
    HMI_FAMILY,
)

_EXACT_REGISTRY: dict[str, DeviceFamily] = {}
_BASE_REGISTRY: dict[str, DeviceFamily] = {}

for _fam in ALL_FAMILIES:
    for _dt in _fam.device_types:
        upper = _dt.upper()
        if "-" in upper:
            _EXACT_REGISTRY[upper] = _fam
        else:
            _BASE_REGISTRY[upper] = _fam


def get_device_family(device_type: str) -> DeviceFamily | None:
    """Resolve the DeviceFamily for a device type (exact match before base type)."""
    normalized = device_type.strip().upper()
    if normalized in _EXACT_REGISTRY:
        return _EXACT_REGISTRY[normalized]
    base = extract_base_type(normalized)
    return _BASE_REGISTRY.get(base)
