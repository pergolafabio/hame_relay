"""Tests for device routing matrix (broker selection & vid encryption)."""

from __future__ import annotations

import importlib
import math
import sys
import types
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "hame_relay"


def _setup_stub_package():
    if "hame_relay_unit" not in sys.modules:
        pkg = types.ModuleType("hame_relay_unit")
        pkg.__path__ = [str(_PKG_DIR)]
        sys.modules["hame_relay_unit"] = pkg
    return importlib.import_module("hame_relay_unit.device_matrix")


dm = _setup_stub_package()


def test_b2500_families():
    assert dm.broker_for_version("HMA-1", 225) == "hame-2024"
    assert dm.broker_for_version("HMA-1", 226) == "hame-2025"
    assert dm.supports_vid("HMA-1", 229) is False
    assert dm.supports_vid("HMA-1", 230) is True
    assert dm.uses_remote_topic_id("HMA-1", 226) is True
    assert dm.uses_remote_topic_id("HMA-1", 226.5) is False

    # HMB always stays on 2024
    assert dm.broker_for_version("HMB-1", 250) == "hame-2024"
    assert dm.inverse_forwarding_policy("HMB-1") == "selectable"


def test_venus_offline_and_release_lines():
    # HMG release line (3-char) vs off-line (fractional)
    assert dm.broker_for_version("HMG-50", "152") == "hame-2024"
    assert dm.broker_for_version("HMG-50", "153") == "hame-2025"
    assert dm.broker_for_version("HMG-50", "153.1") == "hame-2024"
    assert dm.broker_for_version("HMG-50", "153.2") == "hame-2025"

    assert dm.supports_vid("HMG-50", "154") is True
    assert dm.supports_vid("HMG-50", "154.0") is False
    assert dm.supports_vid("HMG-50", "154.5") is True

    # VNS release line vs off-line
    assert dm.broker_for_version("VNSE3-0", "110") == "hame-2025"
    assert dm.supports_vid("VNSE3-0", "122") is False
    assert dm.supports_vid("VNSE3-0", "123") is True
    assert dm.supports_vid("VNSE3-0", "114.8") is True

    # VNSEMINI never encrypts
    assert dm.broker_for_version("VNSEMINI-0", "309") == "hame-2025"
    assert dm.supports_vid("VNSEMINI-0", "309") is False


def test_jupiter_two_lines():
    assert dm.broker_for_version("JPLS-8H", "134") == "hame-2024"
    assert dm.broker_for_version("JPLS-8H", "135") == "hame-2025"
    assert dm.broker_for_version("JPLS-8H", "220") == "hame-2024"
    assert dm.broker_for_version("JPLS-8H", "232") == "hame-2025"
    assert dm.supports_vid("JPLS-8H", "136") is True
    assert dm.supports_vid("JPLS-8H", "235") is False
    assert dm.supports_vid("JPLS-8H", "236") is True
    # Off-shape 1xx version falls to 2xx line
    assert dm.broker_for_version("HMM-1", "150.5") == "hame-2024"


def test_hme_ct_meters_and_astrameter():
    assert dm.broker_for_version("HME-4", "118") == "hame-2024"
    assert dm.broker_for_version("HME-4", "119") == "hame-2025"
    assert dm.broker_for_version("HME-4", "24") == "hame-2025"
    assert dm.supports_vid("HME-4", "122") is True
    assert dm.supports_vid("HME-4", "25") is True

    assert dm.is_astra_meter_family("HME-4") is True
    assert dm.is_astra_meter_synthetic_mac("02b250abcdef") is True
    assert dm.is_astra_meter_synthetic_mac("112233445566") is False

    assert dm.broker_for_version("TPM2-0", "10") == "hame-2025"
    assert dm.supports_vid("TPM2-0", "10") is True
    assert dm.broker_for_version("TPM2-1", "10") == "hame-2024"
    assert dm.supports_vid("TPM2-1", "10") is False


def test_hmi_routes_and_legacy_band():
    # Route 4 (2000 / 02KS)
    assert dm.broker_for_version("HMI-2000", 112) == "hame-2024"
    assert dm.broker_for_version("HMI-2000", 113) == "hame-2025"
    assert dm.broker_for_version("HMI-2000", 202) == "hame-2024"
    assert dm.broker_for_version("HMI-2000", 300) == "hame-2025"
    # Route 1 (350 / 500)
    assert dm.broker_for_version("HMI-500S", 150) == "hame-2024"
    # Route 2 (digits 1-5)
    assert dm.broker_for_version("HMI-1", 128) == "hame-2024"
    assert dm.broker_for_version("HMI-1", 129) == "hame-2025"
    assert dm.broker_for_version("HMI-1", 202) == "hame-2024"


def test_parse_version_strict():
    assert dm.parse_version("1.42") == 1.42
    assert math.isnan(dm.parse_version("116foo"))
    assert dm.broker_for_version("HMD-N-1", "1.42") == "hame-2025"
    assert dm.broker_for_version("HMD-N-1", "1.41") == "hame-2024"
