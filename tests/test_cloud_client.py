"""Tests for Hame Cloud API helpers and cloud client routing."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
from pathlib import Path
from typing import Any, Self

import pytest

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


def test_load_brokers_invalid_json_raises(tmp_path: Path):
    bad_json = tmp_path / "brokers.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(cloud_client.BrokerConfigError):
        cloud_client.load_brokers(bad_json)


def test_resolve_routing_invalid_encryption_key_raises():
    broker = cloud_client.BrokerConfig(
        broker_id="hame-2025",
        url="mqtts://broker2025.example.com:8883",
        ca_pem="CA",
        cert_pem="CERT",
        key_pem="KEY",
        topic_prefix="marstek_energy/",
        client_id_prefix="mst_",
        topic_encryption_key="not-valid-hex",
    )
    dev = hame_api.CloudDeviceInfo(
        device_id="0123456789abcdef01234567",
        name="Venus",
        mac="112233445566",
        device_type="HMG-50",
        version=153.0,
        version_text="153",
    )
    with pytest.raises(cloud_client.BrokerConfigError, match="Invalid topic_encryption_key"):
        cloud_client.resolve_device_routing(dev, {"hame-2025": broker})


def test_broker_connection_invalid_pem_cleans_up_temp_dir():
    broker = cloud_client.BrokerConfig(
        broker_id="hame-2024",
        url="mqtts://broker2024.example.com:8883",
        ca_pem="NOT_A_VALID_CA_PEM",
        cert_pem="NOT_A_VALID_CERT",
        key_pem="NOT_A_VALID_KEY",
        topic_prefix="hame_energy/",
        client_id_prefix="hm_",
    )
    loop = asyncio.new_event_loop()
    try:
        conn = cloud_client._BrokerConnection(
            broker=broker,
            devices=[],
            loop=loop,
            on_device_message=lambda d, p: None,
        )
        with pytest.raises(cloud_client.BrokerConfigError, match="Failed to initialize mTLS"):
            conn.start()
        assert conn._temp_dir is None
        assert conn._client is None
    finally:
        loop.close()


class _FakeApiResponse:
    def __init__(self, status: int = 200, json_data: Any = None, reason: str = "OK") -> None:
        self.status = status
        self.reason = reason
        self._json_data = json_data

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def json(self, content_type=None) -> Any:
        return self._json_data


class _FakeApiSession:
    def __init__(self, response: _FakeApiResponse) -> None:
        self._response = response

    def get(self, url: str, **kwargs: Any) -> _FakeApiResponse:
        return self._response


def test_hame_api_auth_error_and_non_dict_response():
    api_bad_pw = hame_api.HameApi(
        _FakeApiSession(_FakeApiResponse(json_data={"code": 4, "msg": "wrong pwd"}))
    )
    with pytest.raises(hame_api.HameAuthError):
        asyncio.run(api_bad_pw.fetch_device_token("user@example.com", "bad"))

    api_non_dict = hame_api.HameApi(
        _FakeApiSession(_FakeApiResponse(json_data=["unexpected", "list"]))
    )
    with pytest.raises(hame_api.HameApiError, match="non-object JSON"):
        asyncio.run(api_non_dict.fetch_device_token("user@example.com", "pw"))


def test_json_metadata_files_are_valid_and_synced():
    root = Path(__file__).resolve().parents[1]
    comp = root / "custom_components" / "hame_relay"
    manifest = json.loads((comp / "manifest.json").read_text(encoding="utf-8"))
    strings = json.loads((comp / "strings.json").read_text(encoding="utf-8"))
    en = json.loads((comp / "translations" / "en.json").read_text(encoding="utf-8"))
    brokers = json.loads((comp / "brokers.json").read_text(encoding="utf-8"))
    hacs = json.loads((root / "hacs.json").read_text(encoding="utf-8"))

    assert manifest["domain"] == "hame_relay"
    assert strings == en
    assert "hame-2024" in brokers and "hame-2025" in brokers
    assert hacs.get("zip_release") is not True
