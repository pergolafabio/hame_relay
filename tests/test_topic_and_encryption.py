"""Tests for salt-based (`cq`) topic ID derivation and AES-128-CBC encryption.

Uses exact cross-language test vectors from tomquist/hame-relay (`src/topic.test.ts`).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

# Load submodules directly without importing Home Assistant (`__init__.py`)
_ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "hame_relay"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"hame_relay_test_{name}", _ROOT / f"{name}.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


topic = _load("topic")
encryption = _load("encryption")


def test_common_helper_cq_vectors():
    """Verify exact bit-for-bit parity with tomquist/hame-relay topic.test.ts."""
    assert (
        topic.CommonHelper.cq("abc123def456789a", "112233445566", "HMG-50")
        == "LV9VDVC0S03VDVlVTVTVK0q0"
    )
    assert (
        topic.CommonHelper.cq("fedcba9876543210", "aabbccddeeff", "HMG-50")
        == "HVe0ZVW0Y0jVBVRVC0DVC0pV"
    )
    assert (
        topic.CommonHelper.cq("1234567890abcdef", "001122334455", "HMG-50")
        == "C0q0a0w03VdVZVhVc0lVlVE0"
    )
    assert (
        topic.CommonHelper.cq("sample123456782d", "aabbccdd1234", "HMG-50")
        == "I0a0i03VRVO0w09Vk0BV80g0"
    )


def test_common_helper_cq_edge_cases():
    assert topic.CommonHelper.cq("abc123def456789a", "abc", "HMG-50") == ""
    res_empty_salt = topic.CommonHelper.cq("", "112233445566", "HMG-50")
    assert isinstance(res_empty_salt, str)
    assert len(res_empty_salt) == 24
    res_empty_vid = topic.CommonHelper.cq("abc123def456789a", "112233445566", "")
    assert isinstance(res_empty_vid, str)
    assert len(res_empty_vid) == 24


def test_resolve_topic_id_states():
    confirmed = topic.CommonHelper.resolve_topic_id(
        "abc123def456789a,abc123def456789a", "112233445566", "HMG-50"
    )
    assert confirmed.kind == "confirmed"
    assert confirmed.id == "LV9VDVC0S03VDVlVTVTVK0q0"

    rotating = topic.CommonHelper.resolve_topic_id(
        "abc123def456789a,fedcba9876543210", "112233445566", "HMG-50"
    )
    assert rotating.kind == "rotating"
    assert rotating.id == "LV9VDVC0S03VDVlVTVTVK0q0"

    pending = topic.CommonHelper.resolve_topic_id(
        "0,abc123def456789a", "112233445566", "HMG-50"
    )
    assert pending.kind == "pending"
    assert pending.id is None

    assert topic.CommonHelper.resolve_topic_id("", "112233445566", "HMG-50").kind == "unusable"
    assert topic.CommonHelper.resolve_topic_id("abc,0", "112233445566", "HMG-50").kind == "unusable"
    assert topic.CommonHelper.resolve_topic_id("single", "112233445566", "HMG-50").kind == "unusable"


def test_hex_util_scramble_unscramble_roundtrip():
    data = b"hello marstek"
    key = b"secret-key"
    scrambled = topic.HexUtil.scramble(data, key)
    assert scrambled != data
    assert topic.HexUtil.unscramble(scrambled, key) == data


def test_aes_topic_id_encryption():
    key = bytes.fromhex("00112233445566778899aabbccddeeff")
    encrypted = encryption.calculate_new_version_topic_id(key, "112233445566")
    # 12-byte ASCII MAC padded with PKCS7 -> 16-byte AES block -> 32 hex chars
    assert len(encrypted) == 32
    assert encrypted == encryption.calculate_new_version_topic_id(key, "112233445566")
