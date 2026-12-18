"""Tests for Hame Cloud API helpers and cloud client routing."""

from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "hame_relay"


def _load_modules():
    if "hame_relay_unit" not in sys.modules:
        pkg = types.ModuleType("hame_relay_unit")
        pkg.__path__ = [str(_PKG_DIR)]
        sys.modules["hame_relay_unit"] = pkg
    hame_api = importlib.import_module("hame_relay_unit.hame_api")
    cloud_client = importlib.import_module("hame_relay_unit.cloud_client")
    return hame_api, cloud_client


hame_api, cloud_client = _load_modules()


def test_redact_secrets():
    url = "https://eu.hamedata.com/app/Solar/v2_get_device.php?mailbox=a@b.com&pwd=deadbeef&token=secret123"
    redacted = hame_api.redact_secrets(url)
    assert "a@b.com" not in redacted
    assert "deadbeef" not in redacted
    assert "secret123" not in redacted
    assert "mailbox=***" in redacted
    assert "pwd=***" in redacted
    assert "token=***" in redacted


def test_read_online_flag():
    assert hame_api.read_online_flag(True) is True
    assert hame_api.read_online_flag(False) is False
    assert hame_api.read_online_flag(1) is True
    assert hame_api.read_online_flag(0) is False
    assert hame_api.read_online_flag("online") is True
    assert hame_api.read_online_flag("offline") is False
    assert hame_api.read_online_flag("mystery") is None


def test_load_brokers_and_resolve_routing(tmp_path: Path):
    certs_dir = tmp_path / "certs"
    certs_dir.mkdir()
    (certs_dir / "ca.crt").write_text("CA_PEM", encoding="utf-8")
    (certs_dir / "hame-2024.crt").write_text("CERT24", encoding="utf-8")
    (certs_dir / "hame-2024.key").write_text("KEY24", encoding="utf-8")
    (certs_dir / "hame-2024-url").write_text("mqtts://broker2024.example.com:8883", encoding="utf-8")
    (certs_dir / "hame-2025.crt").write_text("CERT25", encoding="utf-8")
    (certs_dir / "hame-2025.key").write_text("KEY25", encoding="utf-8")
    (certs_dir / "hame-2025-url").write_text("mqtts://broker2025.example.com:8883", encoding="utf-8")
    (certs_dir / "hame-2025-topic-encryption-key").write_text(
        "00112233445566778899aabbccddeeff", encoding="utf-8"
    )

    brokers_json = tmp_path / "brokers.json"
    brokers_json.write_text(
        json.dumps(
            {
                "hame-2024": {
                    "url": "@certs/hame-2024-url",
                    "ca": "@certs/ca.crt",
                    "cert": "@certs/hame-2024.crt",
                    "key": "@certs/hame-2024.key",
                    "topic_prefix": "hame_energy/",
                    "client_id_prefix": "hm_",
                },
                "hame-2025": {
                    "url": "@certs/hame-2025-url",
                    "ca": "@certs/ca.crt",
                    "cert": "@certs/hame-2025.crt",
                    "key": "@certs/hame-2025.key",
                    "topic_prefix": "marstek_energy/",
                    "client_id_prefix": "mst_",
                    "topic_encryption_key": "@certs/hame-2025-topic-encryption-key",
                },
            }
        ),
        encoding="utf-8",
    )

    brokers = cloud_client.load_brokers(brokers_json)
    assert set(brokers.keys()) == {"hame-2024", "hame-2025"}

    # HMG-50 on fw 154 with confirmed salt uses cq topic ID on hame-2025
    dev_venus = hame_api.CloudDeviceInfo(
        device_id="0123456789abcdef01234567",
        name="Venus",
        mac="112233445566",
        device_type="HMG-50",
        version=154.0,
        version_text="154",
        salt="abc123def456789a,abc123def456789a",
    )
    broker_id, remote_id = cloud_client.resolve_device_routing(dev_venus, brokers)
    assert broker_id == "hame-2025"
    assert remote_id == "LV9VDVC0S03VDVlVTVTVK0q0"

    # HMG-50 on fw 153 (no vid yet) falls back to AES topic encryption on hame-2025
    dev_venus_153 = hame_api.CloudDeviceInfo(
        device_id="0123456789abcdef01234567",
        name="Venus",
        mac="112233445566",
        device_type="HMG-50",
        version=153.0,
        version_text="153",
        salt="abc123def456789a,abc123def456789a",
    )
    broker_id_153, remote_id_153 = cloud_client.resolve_device_routing(dev_venus_153, brokers)
    assert broker_id_153 == "hame-2025"
    assert len(remote_id_153) == 32  # AES-128-CBC hex

    # HMB-1 on fw 210 uses hame-2024 with plain device_id
    dev_hmb = hame_api.CloudDeviceInfo(
        device_id="0123456789abcdef01234567",
        name="B2500",
        mac="112233445566",
        device_type="HMB-1",
        version=210.0,
        version_text="210",
    )
    broker_id_hmb, remote_id_hmb = cloud_client.resolve_device_routing(dev_hmb, brokers)
    assert broker_id_hmb == "hame-2024"
    assert remote_id_hmb == dev_hmb.device_id


def test_limit_to_subscribable():
    items = list(range(60))
    sub, ignored = cloud_client.limit_to_subscribable(items, max_subs=50)
    assert len(sub) == 50
    assert len(ignored) == 10
