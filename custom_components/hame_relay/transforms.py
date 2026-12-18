"""Declarative value transforms for Hame/Marstek device telemetry.

Ported from tomquist/hm2mqtt (`src/transforms.ts`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any

TransformFn = Callable[[str], Any]
MultiKeyTransformFn = Callable[[dict[str, str]], Any]

_CT002_ENERGY_RE = re.compile(r"^(\d+)\.(\d{2,3})(?:kwh)?$", re.IGNORECASE)
_HMI_BASE_WRAP = 262144
_HMI_BASE_WRAPPED_BELOW = -100


def _safe_float(value: str | None) -> float:
    if value is None:
        return math.nan
    try:
        return float(value)
    except (ValueError, TypeError):
        return math.nan


def _safe_int(value: str | None) -> int:
    if value is None:
        return 0
    try:
        return int(float(value))
    except (ValueError, TypeError):
        return 0


def number() -> TransformFn:
    """Parse string to float/int with NaN fallback to 0."""

    def _fn(value: str) -> int | float:
        num = _safe_float(value)
        if math.isnan(num):
            return 0
        return int(num) if num.is_integer() else num

    return _fn


def divide(divisor: float, decimals: int | None = None) -> TransformFn:
    """Divide parsed number by divisor."""

    def _fn(value: str) -> float:
        num = _safe_float(value)
        if math.isnan(num):
            return 0.0
        res = num / divisor
        return round(res, decimals) if decimals is not None else res

    return _fn


def multiply(multiplier: float) -> TransformFn:
    """Multiply parsed number by multiplier."""

    def _fn(value: str) -> float:
        num = _safe_float(value)
        if math.isnan(num):
            return 0.0
        return num * multiplier

    return _fn


def boolean() -> TransformFn:
    """Return True if bit 0 is set."""
    return lambda value: bool(_safe_int(value) & 1)


def bit_boolean(bit: int) -> TransformFn:
    """Return True if the specified bit is set."""
    mask = 1 << bit
    return lambda value: bool(_safe_int(value) & mask)


def equals_boolean(compare_value: str) -> TransformFn:
    """Return True if value equals compare_value."""
    return lambda value: value == compare_value


def not_equals_boolean(compare_value: str) -> TransformFn:
    """Return True if value does not equal compare_value."""
    return lambda value: value != compare_value


def temperature() -> TransformFn:
    """Convert uint8 temperature to signed int8."""

    def _fn(value: str) -> int | float:
        num = _safe_float(value)
        if math.isnan(num):
            return 0
        if num < 0 or num > 255:
            return int(num) if num.is_integer() else num
        res = num - 256 if num > 127 else num
        return int(res) if res.is_integer() else res

    return _fn


def time_string() -> TransformFn:
    """Format 'H:M' to 'HH:MM'."""

    def _fn(value: str) -> str:
        parts = value.split(":")
        if len(parts) != 2:
            return "00:00"
        return f"{parts[0].zfill(2)}:{parts[1].zfill(2)}"

    return _fn


def negate() -> TransformFn:
    """Negate integer value."""
    return lambda value: -_safe_int(value)


def negate_if_positive() -> TransformFn:
    """Negate positive values (e.g. RSSI reported as positive magnitude)."""

    def _fn(value: str) -> int:
        num = _safe_int(value)
        return -num if num > 0 else num

    return _fn


def identity() -> TransformFn:
    """Return raw string value unchanged."""
    return lambda value: value


def map_values(
    mappings: dict[str, Any], default: Any = None
) -> TransformFn:
    """Map string values via lookup table."""
    return lambda value: mappings.get(value, default)


def round_value(decimals: int | None = None) -> TransformFn:
    """Round numeric value."""

    def _fn(value: str) -> int | float:
        num = _safe_float(value)
        if math.isnan(num):
            return 0
        return round(num) if decimals is None else round(num, decimals)

    return _fn


def in_range(min_val: float, max_val: float) -> TransformFn:
    """Return numeric value if within [min_val, max_val], else None."""

    def _fn(value: str) -> int | float | None:
        num = _safe_float(value)
        if math.isnan(num) or num < min_val or num > max_val:
            return None
        return int(num) if num.is_integer() else num

    return _fn


def high_byte() -> TransformFn:
    """Extract bits 8-15."""
    return lambda value: (_safe_int(value) >> 8) & 0xFF


def low_byte() -> TransformFn:
    """Extract bits 0-7."""
    return lambda value: _safe_int(value) & 0xFF


def chain(*transforms: TransformFn) -> TransformFn:
    """Compose multiple single-value transforms in sequence."""

    def _fn(value: str) -> Any:
        result: Any = value
        for fn in transforms:
            if result is None:
                return None
            result = fn(str(result))
        return result

    return _fn


def pipe_value(index: int) -> TransformFn:
    """Extract integer component at index from pipe-separated string."""

    def _fn(value: str) -> int:
        parts = value.split("|")
        try:
            return _safe_int(parts[index])
        except IndexError:
            return 0

    return _fn


def venus_pv_field(field: str) -> TransformFn:
    """Extract power or connected flag from Venus PV 'POWER|CONNECTED' string."""

    def _fn(value: str) -> Any:
        parts = value.split("|")
        if field == "power":
            return _safe_int(parts[0]) if parts else 0
        if field == "connected":
            return len(parts) > 1 and parts[1] == "1"
        return None

    return _fn


def ct002_energy() -> TransformFn:
    """Parse CT002 `cd=32` energy string ('12.50kwh' -> 12500 Wh, '2.100kwh' -> 3000 Wh)."""

    def _fn(value: str) -> int:
        match = _CT002_ENERGY_RE.match(value.strip())
        if match:
            return int(match.group(1)) * 1000 + int(match.group(2)) * 10
        kwh = _safe_float(value)
        return 0 if math.isnan(kwh) else round(kwh * 1000)

    return _fn


def sum_values(scale: float | None = None, each: TransformFn | None = None) -> MultiKeyTransformFn:
    """Sum numeric values across multiple keys."""

    def _fn(values: dict[str, str]) -> int | float:
        total = 0.0
        for raw in values.values():
            val = float(each(raw)) if each is not None else _safe_float(raw)
            if not math.isnan(val):
                total += val
        if scale:
            total /= scale
        return int(total) if total.is_integer() else round(total, 3)

    return _fn


def min_values(scale: float | None = None, ignore_zero: bool = False) -> MultiKeyTransformFn:
    """Return minimum value across multiple keys."""

    def _fn(values: dict[str, str]) -> int | float:
        nums = [
            v
            for v in (_safe_float(raw) for raw in values.values())
            if not math.isnan(v) and (not ignore_zero or v != 0)
        ]
        if not nums:
            return 0
        res = min(nums) / scale if scale else min(nums)
        return int(res) if res.is_integer() else round(res, 4)

    return _fn


def max_values(scale: float | None = None, ignore_zero: bool = False) -> MultiKeyTransformFn:
    """Return maximum value across multiple keys."""

    def _fn(values: dict[str, str]) -> int | float:
        nums = [
            v
            for v in (_safe_float(raw) for raw in values.values())
            if not math.isnan(v) and (not ignore_zero or v != 0)
        ]
        if not nums:
            return 0
        res = max(nums) / scale if scale else max(nums)
        return int(res) if res.is_integer() else round(res, 4)

    return _fn


def diff_values(scale: float | None = None, ignore_zero: bool = False) -> MultiKeyTransformFn:
    """Return max - min across multiple keys."""

    def _fn(values: dict[str, str]) -> int | float:
        nums = [
            v
            for v in (_safe_float(raw) for raw in values.values())
            if not math.isnan(v) and (not ignore_zero or v != 0)
        ]
        if not nums:
            return 0
        res = (max(nums) - min(nums)) / scale if scale else (max(nums) - min(nums))
        return int(res) if res.is_integer() else round(res, 4)

    return _fn


def hmi_total_energy(max_buggy_firmware: int) -> MultiKeyTransformFn:
    """Compute corrected HMI lifetime energy in kWh from `ele_s`, `ele_m`, `ver_s`."""

    def _fn(values: dict[str, str]) -> float:
        total = _safe_float(values.get("ele_s"))
        month = _safe_float(values.get("ele_m"))
        firmware = _safe_float(values.get("ver_s"))
        if math.isnan(total):
            return 0.0
        if math.isnan(month) or math.isnan(firmware) or firmware > max_buggy_firmware:
            return round(total / 100.0, 2)
        base = total - month
        if base < _HMI_BASE_WRAPPED_BELOW:
            base += _HMI_BASE_WRAP
        elif base < 0:
            base = 0
        return round((month + 2 * base) / 100.0, 2)

    return _fn


def parse_raw_payload(message: str) -> dict[str, str]:
    """Parse a Hame/Marstek comma-separated key=value payload into a dict.

    Also normalizes colon-delimited network info responses (`cd=26,dev_net_info:...`,
    `dev_net_info:...`, `net_info=...`).
    """
    normalized = message.strip()
    if normalized.startswith(("cd=26,", "dev_net_info:", "net_info=")):
        normalized = normalized.replace("dev_net_info:", "")
        normalized = normalized.removeprefix("net_info=")
        parts = [
            p if "=" in p else p.replace(":", "=", 1)
            for p in normalized.split(",")
        ]
        normalized = ",".join(parts)

    values: dict[str, str] = {}
    for pair in normalized.split(","):
        if "=" not in pair:
            continue
        key, val = pair.split("=", 1)
        values[key.strip()] = val.strip()
    return values
