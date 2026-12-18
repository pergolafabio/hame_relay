"""Per-device-type / per-firmware broker routing and topic encryption matrix.

Ported 1:1 from tomquist/hame-relay (`src/device_matrix.ts`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from .const import BROKER_2024, BROKER_2025

InversePolicy = Literal["selectable", "auto"]


@dataclass(frozen=True)
class BrokerRoute:
    """One step of a device family's broker routing."""

    since: float
    broker: str


@dataclass(frozen=True)
class VidRoute:
    """One step of a device family's salt-based (`cq`) topic-id encryption."""

    since: float
    supported: bool


@dataclass(frozen=True)
class OffLine:
    """Tables for firmware off a family's release line."""

    shape: re.Pattern[str]
    broker_routes: tuple[BrokerRoute, ...] | None = None
    vid_routes: tuple[VidRoute, ...] | None = None


@dataclass(frozen=True)
class FirstLine:
    """Shape rule for two-line families (e.g. Jupiter 1xx vs 2xx)."""

    shape: re.Pattern[str]
    ends_before: float


@dataclass(frozen=True)
class MainLine:
    """Shape rule for CT meter families."""

    shape: re.Pattern[str]
    starts_at: float


@dataclass(frozen=True)
class DeviceProfile:
    """Routing and encryption profile for a device family."""

    name: str
    matches: Callable[[str], bool]
    inverse: InversePolicy
    broker_routes: tuple[BrokerRoute, ...] | None = None
    vid_support_version: float | None = None
    vid_routes: tuple[VidRoute, ...] | None = None
    first_line: FirstLine | None = None
    main_line: MainLine | None = None
    off_line: OffLine | None = None
    use_remote_topic_id_versions: tuple[float, ...] = ()
    astra_meter: bool = False


DEFAULT_BROKER_ROUTES: tuple[BrokerRoute, ...] = (
    BrokerRoute(since=0, broker=BROKER_2025),
)
ALWAYS_2024: tuple[BrokerRoute, ...] = (BrokerRoute(since=0, broker=BROKER_2024),)


def _migrate_2024_to_2025(migration_version: float) -> tuple[BrokerRoute, ...]:
    return (
        BrokerRoute(since=0, broker=BROKER_2024),
        BrokerRoute(since=migration_version, broker=BROKER_2025),
    )


def _jupiter_broker_routes(second_line_migration: float) -> tuple[BrokerRoute, ...]:
    return (
        BrokerRoute(since=0, broker=BROKER_2024),
        BrokerRoute(since=135, broker=BROKER_2025),
        BrokerRoute(since=200, broker=BROKER_2024),
        BrokerRoute(since=second_line_migration, broker=BROKER_2025),
    )


JUPITER_VID_ROUTES: tuple[VidRoute, ...] = (
    VidRoute(since=136, supported=True),
    VidRoute(since=200, supported=False),
    VidRoute(since=236, supported=True),
)

JUPITER_FIRST_LINE = FirstLine(shape=re.compile(r"^1\d\d$"), ends_before=200)

CT_MAIN_LINE_START = 100
THREE_CHARACTER_VERSION = re.compile(r"^.{3}$")
CT_MAIN_LINE = MainLine(shape=THREE_CHARACTER_VERSION, starts_at=CT_MAIN_LINE_START)
VENUS_RELEASE_LINE = THREE_CHARACTER_VERSION


def _hme_broker_routes(
    second_line_migration: float, main_line_migration: float
) -> tuple[BrokerRoute, ...]:
    return (
        BrokerRoute(since=0, broker=BROKER_2024),
        BrokerRoute(since=second_line_migration, broker=BROKER_2025),
        BrokerRoute(since=CT_MAIN_LINE_START, broker=BROKER_2024),
        BrokerRoute(since=main_line_migration, broker=BROKER_2025),
    )


def _hme_vid_routes(
    second_line_vid: float, main_line_vid: float
) -> tuple[VidRoute, ...]:
    return (
        VidRoute(since=second_line_vid, supported=True),
        VidRoute(since=CT_MAIN_LINE_START, supported=False),
        VidRoute(since=main_line_vid, supported=True),
    )


HMI_MAIN_LINE_START = 100
HMI_LEGACY_BAND_START = 201
HMI_LEGACY_BAND_END = 300


def _hmi_broker_routes(main_line_migration: float) -> tuple[BrokerRoute, ...]:
    return (
        BrokerRoute(since=0, broker=BROKER_2025),
        BrokerRoute(since=HMI_MAIN_LINE_START, broker=BROKER_2024),
        BrokerRoute(since=main_line_migration, broker=BROKER_2025),
        BrokerRoute(since=HMI_LEGACY_BAND_START, broker=BROKER_2024),
        BrokerRoute(since=HMI_LEGACY_BAND_END, broker=BROKER_2025),
    )


def _hmi_vid_routes(main_line_vid: float) -> tuple[VidRoute, ...]:
    return (
        VidRoute(since=0, supported=True),
        VidRoute(since=HMI_MAIN_LINE_START, supported=False),
        VidRoute(since=main_line_vid, supported=True),
        VidRoute(since=HMI_LEGACY_BAND_START, supported=False),
        VidRoute(since=HMI_LEGACY_BAND_END, supported=True),
    )


def normalize_type(device_type: str) -> str:
    """Trim and uppercase a device type string."""
    return device_type.strip().upper()


def _starts_with(*prefixes: str) -> Callable[[str], bool]:
    return lambda t: any(t.startswith(p) for p in prefixes)


def _exact(*ids: str) -> Callable[[str], bool]:
    id_set = frozenset(ids)
    return lambda t: t in id_set


_HMI_ROUTE2_RE = re.compile(r"[1-5]")
_VERSION_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_ASTRA_SYNTHETIC_MAC_RE = re.compile(r"^02b250[0-9a-f]{6}$")


DEVICE_PROFILES: tuple[DeviceProfile, ...] = (
    # --- HME exact models (must precede HME base entry) ---
    DeviceProfile(
        name="HME-2/HME-4",
        matches=_exact("HME-2", "HME-4"),
        broker_routes=_hme_broker_routes(24, 119),
        vid_routes=_hme_vid_routes(25, 122),
        main_line=CT_MAIN_LINE,
        inverse="auto",
        astra_meter=True,
    ),
    DeviceProfile(
        name="HME-3/HME-5",
        matches=_exact("HME-3", "HME-5"),
        broker_routes=_hme_broker_routes(33, 116),
        vid_routes=_hme_vid_routes(34, 120),
        main_line=CT_MAIN_LINE,
        inverse="auto",
        astra_meter=True,
    ),
    DeviceProfile(
        name="TPM-CN",
        matches=_exact("TPM-CN"),
        vid_routes=(
            VidRoute(since=0, supported=True),
            VidRoute(since=CT_MAIN_LINE_START, supported=False),
            VidRoute(since=101, supported=True),
        ),
        main_line=CT_MAIN_LINE,
        inverse="auto",
    ),
    DeviceProfile(
        name="TPM2-0",
        matches=_exact("TPM2-0"),
        vid_support_version=0,
        inverse="auto",
    ),
    DeviceProfile(
        name="TPM2 (other)",
        matches=_starts_with("TPM2"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    # --- HMI routes (order: 4 -> 1 -> 2 -> 0) ---
    DeviceProfile(
        name="HMI-2000/HMI-02KS (route 4)",
        matches=lambda t: t.startswith("HMI") and ("2000" in t or "02KS" in t),
        broker_routes=_hmi_broker_routes(113),
        vid_routes=_hmi_vid_routes(105),
        inverse="auto",
    ),
    DeviceProfile(
        name="HMI-350/HMI-500 (route 1)",
        matches=lambda t: t.startswith("HMI") and ("350" in t or "500" in t),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMI (route 2)",
        matches=lambda t: t.startswith("HMI") and bool(_HMI_ROUTE2_RE.search(t)),
        broker_routes=_hmi_broker_routes(129),
        vid_routes=_hmi_vid_routes(120),
        inverse="auto",
    ),
    DeviceProfile(
        name="HMI (route 0)",
        matches=_starts_with("HMI"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    # --- Base-type families ---
    DeviceProfile(
        name="HMA",
        matches=_starts_with("HMA"),
        broker_routes=_migrate_2024_to_2025(226),
        vid_support_version=230,
        use_remote_topic_id_versions=(226,),
        inverse="selectable",
    ),
    DeviceProfile(
        name="HMB",
        matches=_starts_with("HMB"),
        broker_routes=ALWAYS_2024,
        vid_support_version=230,
        inverse="selectable",
    ),
    DeviceProfile(
        name="HMF",
        matches=_starts_with("HMF"),
        broker_routes=_migrate_2024_to_2025(226),
        vid_support_version=230,
        use_remote_topic_id_versions=(226,),
        inverse="selectable",
    ),
    DeviceProfile(
        name="HMK",
        matches=_starts_with("HMK"),
        broker_routes=_migrate_2024_to_2025(226),
        vid_support_version=230,
        use_remote_topic_id_versions=(226,),
        inverse="selectable",
    ),
    DeviceProfile(
        name="HMJ",
        matches=_starts_with("HMJ"),
        broker_routes=_migrate_2024_to_2025(108),
        vid_support_version=116,
        use_remote_topic_id_versions=(108,),
        inverse="selectable",
    ),
    DeviceProfile(
        name="HMG",
        matches=_starts_with("HMG"),
        broker_routes=_migrate_2024_to_2025(153),
        vid_routes=(VidRoute(since=154, supported=True),),
        off_line=OffLine(
            shape=VENUS_RELEASE_LINE,
            broker_routes=_migrate_2024_to_2025(153.2),
            vid_routes=(VidRoute(since=154.5, supported=True),),
        ),
        inverse="auto",
    ),
    DeviceProfile(
        name="HMM",
        matches=_starts_with("HMM"),
        broker_routes=_jupiter_broker_routes(230),
        vid_routes=JUPITER_VID_ROUTES,
        first_line=JUPITER_FIRST_LINE,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMN",
        matches=_starts_with("HMN"),
        broker_routes=_jupiter_broker_routes(230),
        vid_routes=JUPITER_VID_ROUTES,
        first_line=JUPITER_FIRST_LINE,
        inverse="auto",
    ),
    DeviceProfile(
        name="JPLS",
        matches=_starts_with("JPLS"),
        broker_routes=_jupiter_broker_routes(232),
        vid_routes=JUPITER_VID_ROUTES,
        first_line=JUPITER_FIRST_LINE,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMD-V",
        matches=_starts_with("HMD-V"),
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMD-N",
        matches=_starts_with("HMD-N"),
        broker_routes=_migrate_2024_to_2025(1.42),
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMD",
        matches=_starts_with("HMD"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="HME",
        matches=_starts_with("HME"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
        astra_meter=True,
    ),
    DeviceProfile(
        name="HMHL (Mars SE)",
        matches=_starts_with("HMHL"),
        vid_support_version=0,
        inverse="auto",
    ),
    DeviceProfile(
        name="SDH-6K (V6000)",
        matches=_starts_with("SDH-6K"),
        vid_support_version=0,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMH/SDH/VENX",
        matches=_starts_with("HMH", "SDH", "VENX"),
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="SMR (CT003)",
        matches=_exact("SMR-0", "SMR-1", "SMR-2"),
        vid_support_version=0,
        inverse="auto",
    ),
    DeviceProfile(
        name="SMR (other)",
        matches=_starts_with("SMR"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="HMC/SCH/HML/UB",
        matches=_starts_with("HMC", "SCH", "HML", "UB"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="VNSE3US/VNSE3CH",
        matches=_starts_with("VNSE3US", "VNSE3CH"),
        vid_support_version=0,
        inverse="auto",
    ),
    DeviceProfile(
        name="VNSGPV",
        matches=_starts_with("VNSGPV"),
        broker_routes=ALWAYS_2024,
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="VNSG/VNSEMINI/VNSB",
        matches=_starts_with("VNSG", "VNSEMINI", "VNSB"),
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="VAAC2",
        matches=_starts_with("VAAC2"),
        vid_support_version=math.inf,
        inverse="auto",
    ),
    DeviceProfile(
        name="VNS",
        matches=_starts_with("VNS"),
        vid_routes=(VidRoute(since=123, supported=True),),
        off_line=OffLine(
            shape=VENUS_RELEASE_LINE,
            vid_routes=(VidRoute(since=114.8, supported=True),),
        ),
        inverse="auto",
    ),
)

DEFAULT_PROFILE = DeviceProfile(
    name="unknown",
    matches=lambda _: True,
    vid_support_version=0,
    inverse="auto",
)


def resolve_profile(device_type: str) -> DeviceProfile:
    """Resolve the DeviceProfile for a device type."""
    if not device_type:
        return DEFAULT_PROFILE
    normalized = normalize_type(device_type)
    for profile in DEVICE_PROFILES:
        if profile.matches(normalized):
            return profile
    return DEFAULT_PROFILE


def parse_version(version: str | float) -> float:
    """Parse a firmware version strictly; returns NaN for invalid strings."""
    if isinstance(version, (int, float)) and not isinstance(version, bool):
        return float(version)
    trimmed = str(version).strip()
    if not _VERSION_RE.match(trimmed):
        return math.nan
    return float(trimmed)


def _format_raw_version(version: str | float) -> str:
    if isinstance(version, float) and version.is_integer():
        return str(int(version))
    return str(version).strip()


def _off_line_tables(
    profile: DeviceProfile, version: str | float
) -> tuple[tuple[BrokerRoute, ...] | None, tuple[VidRoute, ...] | None]:
    off_line = profile.off_line
    if off_line is None or off_line.shape.match(_format_raw_version(version)):
        return profile.broker_routes, profile.vid_routes
    return (
        off_line.broker_routes
        if off_line.broker_routes is not None
        else profile.broker_routes,
        off_line.vid_routes if off_line.vid_routes is not None else profile.vid_routes,
    )


def _keep_or_fall[RouteT: (BrokerRoute, VidRoute)](
    routes: tuple[RouteT, ...], keep: Callable[[RouteT], bool]
) -> tuple[RouteT, ...]:
    kept = tuple(route for route in routes if keep(route))
    return kept if kept else routes


def _on_line[RouteT: (BrokerRoute, VidRoute)](
    routes: tuple[RouteT, ...], profile: DeviceProfile, version: str | float
) -> tuple[RouteT, ...]:
    raw = _format_raw_version(version)
    if profile.main_line is not None:
        starts_at = profile.main_line.starts_at
        if profile.main_line.shape.match(raw):
            return _keep_or_fall(routes, lambda r: r.since >= starts_at)
        return _keep_or_fall(routes, lambda r: r.since < starts_at)

    if (
        profile.first_line is not None
        and parse_version(version) < profile.first_line.ends_before
        and not profile.first_line.shape.match(raw)
    ):
        ends_before = profile.first_line.ends_before
        return _keep_or_fall(routes, lambda r: r.since >= ends_before)

    return routes


def supports_vid(
    device_type: str, version: str | float | None
) -> bool:
    """Return whether the device supports salt-based (`cq`) topic-id encryption."""
    if not device_type or version is None or version == "":
        return False
    parsed = parse_version(version)
    if math.isnan(parsed):
        return False
    profile = resolve_profile(device_type)
    _, vid_routes = _off_line_tables(profile, version)
    if vid_routes is not None:
        routes = _on_line(vid_routes, profile, version)
        supported = False
        for route in routes:
            if parsed >= route.since:
                supported = route.supported
        return supported
    threshold = (
        profile.vid_support_version
        if profile.vid_support_version is not None
        else math.inf
    )
    return parsed >= threshold


def broker_for_version(device_type: str, version: str | float) -> str:
    """Return the broker ID (`hame-2024` or `hame-2025`) for a device and firmware."""
    profile = resolve_profile(device_type)
    broker_routes, _ = _off_line_tables(profile, version)
    routes = _on_line(broker_routes or DEFAULT_BROKER_ROUTES, profile, version)
    parsed = parse_version(version)
    chosen = routes[0].broker
    for route in routes:
        if parsed >= route.since:
            chosen = route.broker
    return chosen


def uses_remote_topic_id(device_type: str, version: float) -> bool:
    """Return whether the remote topic ID should be used on the local broker."""
    return version in resolve_profile(device_type).use_remote_topic_id_versions


def inverse_forwarding_policy(device_type: str) -> InversePolicy:
    """Return inverse-forwarding policy for a device type."""
    return resolve_profile(device_type).inverse


def is_astra_meter_family(device_type: str) -> bool:
    """Return whether a device type belongs to the HME (AstraMeter) family."""
    return resolve_profile(device_type).astra_meter


def is_astra_meter_synthetic_mac(mac: str) -> bool:
    """Return whether MAC is an AstraMeter synthetic placeholder (`02b250...`)."""
    normalized = mac.strip().replace(":", "").lower()
    return bool(_ASTRA_SYNTHETIC_MAC_RE.match(normalized))
