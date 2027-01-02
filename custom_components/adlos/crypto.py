"""Cryptographic and room derivation helpers for Adlos."""

from __future__ import annotations

import os
import base64
import hashlib
import logging
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.backends import default_backend

_LOGGER = logging.getLogger(__name__)

V2_TEXT_PREFIX = "v2:"
V2_BINARY_MAGIC = b"ADG2"
GCM_NONCE_SIZE = 12


def derive_room_id(id1: str, id2: str) -> str:
    """Derives a deterministic 15-character Room ID from two IDs (lexicographically sorted, sha256 with '__')."""
    ids = sorted([str(id1).strip(), str(id2).strip()])
    return hashlib.sha256("__".join(ids).encode("utf-8")).hexdigest()[:15]


def derive_room_id_single(id1: str, id2: str) -> str:
    """Derives the primary Adlos Flutter Room ID using a single underscore ('_')."""
    ids = sorted([str(id1).strip(), str(id2).strip()])
    return hashlib.sha256("_".join(ids).encode("utf-8")).hexdigest()[:15]


def derive_all_room_ids(id1: str, id2: str) -> set[str]:
    """Returns both canonical ('_') and legacy/HA ('__') derived Room IDs for reliable matching."""
    return {derive_room_id(id1, id2), derive_room_id_single(id1, id2)}


def decode_key_bytes(key_input: str | bytes | None) -> bytes:
    """Decodes a base64 string or bytes into a 32-byte AES key."""
    if not key_input:
        return b""
    if isinstance(key_input, bytes):
        if len(key_input) == 32:
            return key_input
        return hashlib.sha256(key_input).digest()

    raw_str = str(key_input).strip()
    if not raw_str:
        return b""

    # Try URL-safe base64 (padded or unpadded)
    try:
        b64_url = raw_str
        while len(b64_url) % 4 != 0:
            b64_url += "="
        decoded = base64.urlsafe_b64decode(b64_url)
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass

    # Try standard base64 with padding
    try:
        b64 = raw_str.replace("-", "+").replace("_", "/")
        while len(b64) % 4 != 0:
            b64 += "="
        decoded = base64.b64decode(b64)
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass

    # Fallback: hash the string
    return hashlib.sha256(raw_str.encode("utf-8")).digest()


def _decode_b64_flexible(value: str) -> bytes:
    s = value.strip().replace("-", "+").replace("_", "/")
    while len(s) % 4 != 0:
        s += "="
    return base64.b64decode(s)


def encrypt_text(plain_text: str, key: str | bytes | None) -> str:
    """Encrypts plain text with authenticated AES-256-GCM (v2). Returns v2:<nonce_b64>:<ct_tag_b64>."""
    if not plain_text:
        return ""

    key_bytes = decode_key_bytes(key)
    if not key_bytes or len(key_bytes) != 32:
        return plain_text

    try:
        nonce = os.urandom(GCM_NONCE_SIZE)
        ct_with_tag = AESGCM(key_bytes).encrypt(nonce, plain_text.encode("utf-8"), None)
        nonce_b64 = base64.b64encode(nonce).decode("utf-8")
        ct_b64 = base64.b64encode(ct_with_tag).decode("utf-8")
        return f"{V2_TEXT_PREFIX}{nonce_b64}:{ct_b64}"
    except Exception as err:
        _LOGGER.error("ADLOS_CRYPTO: Text encryption failed: %s", err)
        return plain_text


def decrypt_text(cipher_text: str, key: str | bytes | None) -> str:
    """Decrypts v2 AES-256-GCM (v2:<nonce>:<ct_tag>) or legacy v1 AES-256-CBC (<iv>:<ct>)."""
    if not cipher_text:
        return ""

    if ":" not in cipher_text:
        return cipher_text

    key_bytes = decode_key_bytes(key)
    if not key_bytes or len(key_bytes) != 32:
        return cipher_text

    trimmed = cipher_text.strip()

    # 1. v2: AES-256-GCM (AEAD)
    if trimmed.startswith(V2_TEXT_PREFIX):
        try:
            parts = trimmed.split(":")
            if len(parts) != 3:
                return cipher_text
            nonce = _decode_b64_flexible(parts[1])
            ct_with_tag = _decode_b64_flexible(parts[2])
            if len(nonce) != GCM_NONCE_SIZE or len(ct_with_tag) < 16:
                return cipher_text
            plain_bytes = AESGCM(key_bytes).decrypt(nonce, ct_with_tag, None)
            return plain_bytes.decode("utf-8")
        except Exception as err:
            _LOGGER.debug("ADLOS_CRYPTO: v2 GCM text decryption failed: %s", err)
            return cipher_text

    # 2. Legacy v1: AES-256-CBC
    try:
        parts = trimmed.split(":", 1)
        iv = _decode_b64_flexible(parts[0])
        ct = _decode_b64_flexible(parts[1])

        cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv), backend=default_backend())
        decryptor = cipher.decryptor()
        padded_plain = decryptor.update(ct) + decryptor.finalize()

        unpadder = padding.PKCS7(128).unpadder()
        plain_bytes = unpadder.update(padded_plain) + unpadder.finalize()
        return plain_bytes.decode("utf-8")
    except Exception as err:
        _LOGGER.debug("ADLOS_CRYPTO: Text decryption failed (might be plaintext or other key): %s", err)
        return cipher_text


def encrypt_bytes(data_bytes: bytes, key: str | bytes | None) -> bytes:
    """Encrypts raw file bytes using authenticated AES-256-GCM (v2): ADG2 + 12-byte nonce + ct + 16-byte tag."""
    if not data_bytes:
        return data_bytes

    key_bytes = decode_key_bytes(key)
    if not key_bytes or len(key_bytes) != 32:
        return data_bytes

    try:
        nonce = os.urandom(GCM_NONCE_SIZE)
        ct_with_tag = AESGCM(key_bytes).encrypt(nonce, data_bytes, None)
        return V2_BINARY_MAGIC + nonce + ct_with_tag
    except Exception as err:
        _LOGGER.error("ADLOS_CRYPTO: File byte encryption failed: %s", err)
        return data_bytes


def decrypt_bytes(encrypted_bytes: bytes, key: str | bytes | None) -> bytes:
    """Decrypts raw file bytes in v2 AES-256-GCM (ADG2 header) or legacy v1 AES-256-CBC format."""
    if not encrypted_bytes or len(encrypted_bytes) < 17:
        return encrypted_bytes

    key_bytes = decode_key_bytes(key)
    if not key_bytes or len(key_bytes) != 32:
        return encrypted_bytes

    # 1. v2: ADG2 + 12-byte nonce + ciphertext + 16-byte tag
    if (
        len(encrypted_bytes) >= len(V2_BINARY_MAGIC) + GCM_NONCE_SIZE + 16
        and encrypted_bytes[:4] == V2_BINARY_MAGIC
    ):
        try:
            nonce = encrypted_bytes[4 : 4 + GCM_NONCE_SIZE]
            ct_with_tag = encrypted_bytes[4 + GCM_NONCE_SIZE :]
            return AESGCM(key_bytes).decrypt(nonce, ct_with_tag, None)
        except Exception as err:
            _LOGGER.debug("ADLOS_CRYPTO: v2 GCM file byte decryption failed: %s", err)
            return encrypted_bytes

    # 2. Legacy v1: 16-byte IV + AES-256-CBC ciphertext
    try:
        iv = encrypted_bytes[:16]
        ct = encrypted_bytes[16:]

        cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv), backend=default_backend())
        decryptor = cipher.decryptor()
        padded_plain = decryptor.update(ct) + decryptor.finalize()

        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(padded_plain) + unpadder.finalize()
    except Exception as err:
        _LOGGER.debug("ADLOS_CRYPTO: File byte decryption failed: %s", err)
        return encrypted_bytes
