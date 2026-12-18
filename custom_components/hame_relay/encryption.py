"""AES-128-CBC topic ID encryption for Hame/Marstek cloud brokers.

Ported from tomquist/hame-relay (`src/encryption.ts`).
"""

from __future__ import annotations

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_ZERO_IV = bytes(16)


def calculate_new_version_topic_id(key: bytes, mac: str) -> str:
    """Encrypt a device MAC address with AES-128-CBC (zero IV, PKCS7) and return hex."""
    padder = padding.PKCS7(128).padder()
    padded = padder.update(mac.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key), modes.CBC(_ZERO_IV))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return encrypted.hex()
