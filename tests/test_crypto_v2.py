"""Tests for v2 AES-256-GCM encryption and v1 CBC backwards compatibility in adloshacs."""

import base64
import os
import sys
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.backends import default_backend

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.adlos import crypto  # noqa: E402


def _legacy_cbc_encrypt_text(plain: str, key_bytes: bytes) -> str:
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv), backend=default_backend())
    enc = cipher.encryptor()
    ct = enc.update(padded) + enc.finalize()
    return f"{base64.b64encode(iv).decode()}:{base64.b64encode(ct).decode()}"


def _legacy_cbc_encrypt_bytes(data: bytes, key_bytes: bytes) -> bytes:
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data) + padder.finalize()
    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv), backend=default_backend())
    enc = cipher.encryptor()
    return iv + enc.update(padded) + enc.finalize()


def test_v2_gcm_text_roundtrip_and_tamper():
    key = base64.urlsafe_b64encode(os.urandom(32)).decode()
    msg = "Bewegung an der Haustür! 🔔"
    enc = crypto.encrypt_text(msg, key)
    assert enc.startswith("v2:")
    assert crypto.decrypt_text(enc, key) == msg

    # Tamper detection
    parts = enc.split(":")
    raw = bytearray(base64.b64decode(parts[2]))
    raw[0] ^= 0x01
    tampered = f"{parts[0]}:{parts[1]}:{base64.b64encode(bytes(raw)).decode()}"
    assert crypto.decrypt_text(tampered, key) == tampered


def test_v1_legacy_cbc_text_compatibility():
    key_bytes = os.urandom(32)
    key_b64 = base64.urlsafe_b64encode(key_bytes).decode()
    legacy = _legacy_cbc_encrypt_text("Legacy Home Assistant Nachricht", key_bytes)
    assert crypto.decrypt_text(legacy, key_b64) == "Legacy Home Assistant Nachricht"


def test_v2_gcm_and_v1_cbc_bytes_roundtrip():
    key_bytes = os.urandom(32)
    key_b64 = base64.urlsafe_b64encode(key_bytes).decode()
    payload = b"\xff\xd8\xff\xe0fake-jpeg-snapshot-bytes"

    v2_enc = crypto.encrypt_bytes(payload, key_b64)
    assert v2_enc.startswith(b"ADG2")
    assert crypto.decrypt_bytes(v2_enc, key_b64) == payload

    # Tamper detection
    tampered = bytearray(v2_enc)
    tampered[-1] ^= 0xFF
    assert crypto.decrypt_bytes(bytes(tampered), key_b64) == bytes(tampered)

    # Legacy v1 CBC compatibility
    v1_enc = _legacy_cbc_encrypt_bytes(payload, key_bytes)
    assert crypto.decrypt_bytes(v1_enc, key_b64) == payload
