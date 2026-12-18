"""Salt-based (`cq`) topic ID derivation for Hame/Marstek cloud devices.

Ported 1:1 from tomquist/hame-relay (`src/topic.ts`).
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Literal


class StreamUtil:
    """Stream cipher based on a 32-bit LCG seeded from a string key."""

    @staticmethod
    def e(data: str, key: str) -> str:
        """Encrypt/decrypt data using the LCG key stream and return hex."""
        if not isinstance(data, str) or not isinstance(key, str):
            raise TypeError("Data and key must be strings.")
        if len(key) == 0:
            raise ValueError("Key cannot be empty")

        # Key stream length is determined by character count of data, not UTF-8 byte length.
        key_stream = StreamUtil._generate_key_stream(key, len(data))
        data_bytes = data.encode("utf-8")
        result_bytes = bytearray(len(data_bytes))

        ks_len = len(key_stream)
        for i, byte in enumerate(data_bytes):
            result_bytes[i] = byte ^ key_stream[i % ks_len]

        return result_bytes.hex()

    @staticmethod
    def _generate_key_stream(key: str, length: int) -> list[int]:
        key_bytes = key.encode("utf-8")
        seed = 0
        for byte in key_bytes:
            seed = (seed * 31 + byte) % 2_147_483_647

        key_stream: list[int] = []
        state = seed
        for _ in range(length):
            state = (state * 1_664_525 + 1_013_904_223) % 4_294_967_296
            # Match JS signed 32-bit `state >> 16`: if bit 31 is set, treat as signed int32
            signed_state = state - 4_294_967_296 if state >= 2_147_483_648 else state
            byte = (signed_state ^ (signed_state >> 16)) & 0xFF
            key_stream.append(byte)

        return key_stream


class CodeUtil:
    """SHA-256-based custom 48-character Base62-like encoder."""

    _CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

    @staticmethod
    def e(input_str: str) -> str:
        """Encode input_str to a 48-character string."""
        digest = hashlib.sha256(input_str.encode("utf-8")).digest()
        hash_state = struct.unpack(">8I", digest)

        final_bytes = bytearray(24)
        for i in range(24):
            word = hash_state[i % 8]
            byte_index_in_word = i // 8
            shift = byte_index_in_word * 8
            final_bytes[i] = (word >> shift) & 0xFF

        return CodeUtil._bytes_to_custom_encoding(final_bytes)

    @classmethod
    def _bytes_to_custom_encoding(cls, data: bytes | bytearray) -> str:
        charset = cls._CHARSET
        chars: list[str] = []
        for byte in data:
            chars.append(charset[byte % 62])
            chars.append(charset[(byte * 31) % 62])
        return "".join(chars)


class HexUtil:
    """Hexadecimal conversions and RC4-KSA-like permutation scrambling."""

    @classmethod
    def text_for_rand(cls, content: str, mac: str) -> str:
        """Scramble content based on a MAC-derived key and return hex."""
        if not content or not mac:
            return ""

        hex_content = cls.str_to_hex(content)
        if len(hex_content) < 2:
            return ""

        parsed = int(hex_content[-2:], 16)
        rounds = (parsed % 5) or 1

        processed_bytes = bytes.fromhex(hex_content)
        mac_bytes = bytes.fromhex(cls.str_to_hex(mac))

        for _ in range(rounds):
            processed_bytes = cls.scramble(processed_bytes, mac_bytes)

        return processed_bytes.hex()

    @staticmethod
    def str_to_hex(text: str) -> str:
        """Convert UTF-8 string to hex."""
        return text.encode("utf-8").hex()

    @classmethod
    def scramble(cls, data: bytes, key: bytes) -> bytes:
        """Scramble bytes using key-derived permutation table."""
        if len(data) == 0:
            return b""
        perm = cls._build_permutation(key, len(data))
        return bytes(data[idx] for idx in perm)

    @classmethod
    def unscramble(cls, data: bytes, key: bytes) -> bytes:
        """Reverse the scramble permutation."""
        if len(data) == 0:
            return b""
        perm = cls._build_permutation(key, len(data))
        result = bytearray(len(data))
        for i, target_idx in enumerate(perm):
            result[target_idx] = data[i]
        return bytes(result)

    @staticmethod
    def _build_permutation(key: bytes, size: int) -> list[int]:
        perm = list(range(size))
        if size <= 1:
            return perm

        j = 0
        key_len = len(key)
        for i in range(size):
            j = (j + perm[i] + key[i % key_len]) % size
            perm[i], perm[j] = perm[j], perm[i]
        return perm


@dataclass(frozen=True)
class SaltTopicId:
    """Status of a device's salt-derived topic ID."""

    kind: Literal["confirmed", "rotating", "pending", "unusable"]
    id: str | None = None


def _with_id(kind: Literal["confirmed", "rotating"], topic_id: str) -> SaltTopicId:
    if topic_id:
        return SaltTopicId(kind=kind, id=topic_id)
    return SaltTopicId(kind="unusable")


class CommonHelper:
    """Topic ID calculation helper matching Marstek/Hame mobile app."""

    @staticmethod
    def cq(salt: str, mac: str, vid: str) -> str:
        """Compute the 24-character salt-derived topic ID."""
        if len(mac) < 4:
            return ""

        var1 = f"{vid}_{mac[:-4]}"
        sub2 = mac[1 : len(mac) - 2]
        var2 = f"{sub2}_{vid}"

        h1 = HexUtil.text_for_rand(salt, var1)
        h2 = StreamUtil.e(f"{vid}{mac}", var2)
        return CodeUtil.e(f"{h1}{h2}")[:24]

    @staticmethod
    def resolve_topic_id(salt_pair: str | None, mac: str, vid: str) -> SaltTopicId:
        """Resolve the active topic ID from a `<current>,<issued>` salt pair."""
        if not salt_pair or not isinstance(salt_pair, str):
            return SaltTopicId(kind="unusable")

        parts = salt_pair.split(",")
        if len(parts) < 2:
            return SaltTopicId(kind="unusable")

        current, issued = parts[0], parts[1]

        if current == "0":
            return SaltTopicId(kind="pending")
        if current == "" or issued == "" or issued == "0":
            return SaltTopicId(kind="unusable")
        if issued == current:
            return _with_id("confirmed", CommonHelper.cq(issued, mac, vid))
        return _with_id("rotating", CommonHelper.cq(current, mac, vid))
