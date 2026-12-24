from __future__ import annotations

import ctypes
import hashlib
import hmac
import os
from ctypes import POINTER, byref, c_char_p, c_int, c_void_p, create_string_buffer
from typing import Any
from urllib.parse import quote_plus


def _load_libcrypto() -> ctypes.CDLL:
    names = ["libcrypto.so.3", "libcrypto.so.1.1", "libcrypto.so"]
    if os.name == "nt":
        names.extend(
            [
                "libcrypto-3-x64.dll",
                "libcrypto-3.dll",
                "libcrypto-1_1-x64.dll",
                "libeay32.dll",
                "libcrypto.dll",
            ]
        )
        git_bin = r"C:\Program Files\Git\mingw64\bin"
        if os.path.isdir(git_bin):
            add_dll = getattr(os, "add_dll_directory", None)
            if callable(add_dll):
                add_dll(git_bin)
            names.append(os.path.join(git_bin, "libcrypto-3-x64.dll"))
    for name in names:
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    raise RuntimeError("找不到 OpenSSL libcrypto，無法進行 AES 運算")


_LIB = _load_libcrypto()
_LIB.EVP_CIPHER_CTX_new.restype = c_void_p
_LIB.EVP_CIPHER_CTX_free.argtypes = [c_void_p]
_LIB.EVP_aes_256_cbc.restype = c_void_p
_LIB.EVP_EncryptInit_ex.argtypes = [c_void_p, c_void_p, c_void_p, c_char_p, c_char_p]
_LIB.EVP_EncryptInit_ex.restype = c_int
_LIB.EVP_EncryptUpdate.argtypes = [c_void_p, c_char_p, POINTER(c_int), c_char_p, c_int]
_LIB.EVP_EncryptUpdate.restype = c_int
_LIB.EVP_EncryptFinal_ex.argtypes = [c_void_p, c_char_p, POINTER(c_int)]
_LIB.EVP_EncryptFinal_ex.restype = c_int
_LIB.EVP_DecryptInit_ex.argtypes = [c_void_p, c_void_p, c_void_p, c_char_p, c_char_p]
_LIB.EVP_DecryptInit_ex.restype = c_int
_LIB.EVP_DecryptUpdate.argtypes = [c_void_p, c_char_p, POINTER(c_int), c_char_p, c_int]
_LIB.EVP_DecryptUpdate.restype = c_int
_LIB.EVP_DecryptFinal_ex.argtypes = [c_void_p, c_char_p, POINTER(c_int)]
_LIB.EVP_DecryptFinal_ex.restype = c_int


def aes_256_cbc_encrypt(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
    if len(key) != 32 or len(iv) != 16:
        raise ValueError("AES-256-CBC 需要 32 bytes 金鑰與 16 bytes IV")
    ctx = _LIB.EVP_CIPHER_CTX_new()
    if not ctx:
        raise RuntimeError("無法建立 AES 加密環境")
    try:
        if _LIB.EVP_EncryptInit_ex(ctx, _LIB.EVP_aes_256_cbc(), None, key, iv) != 1:
            raise RuntimeError("AES 加密初始化失敗")
        out = create_string_buffer(len(plaintext) + 16)
        out_len = c_int(0)
        if _LIB.EVP_EncryptUpdate(ctx, out, byref(out_len), plaintext, len(plaintext)) != 1:
            raise RuntimeError("AES 加密失敗")
        total = out_len.value
        final = create_string_buffer(16)
        final_len = c_int(0)
        if _LIB.EVP_EncryptFinal_ex(ctx, final, byref(final_len)) != 1:
            raise RuntimeError("AES 加密結束失敗")
        return out.raw[:total] + final.raw[: final_len.value]
    finally:
        _LIB.EVP_CIPHER_CTX_free(ctx)


def aes_256_cbc_decrypt(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    if len(key) != 32 or len(iv) != 16:
        raise ValueError("AES-256-CBC 需要 32 bytes 金鑰與 16 bytes IV")
    ctx = _LIB.EVP_CIPHER_CTX_new()
    if not ctx:
        raise RuntimeError("無法建立 AES 解密環境")
    try:
        if _LIB.EVP_DecryptInit_ex(ctx, _LIB.EVP_aes_256_cbc(), None, key, iv) != 1:
            raise RuntimeError("AES 解密初始化失敗")
        out = create_string_buffer(len(ciphertext) + 16)
        out_len = c_int(0)
        if _LIB.EVP_DecryptUpdate(ctx, out, byref(out_len), ciphertext, len(ciphertext)) != 1:
            raise RuntimeError("AES 解密失敗")
        total = out_len.value
        final = create_string_buffer(16)
        final_len = c_int(0)
        if _LIB.EVP_DecryptFinal_ex(ctx, final, byref(final_len)) != 1:
            raise ValueError("AES 解密失敗")
        return out.raw[:total] + final.raw[: final_len.value]
    finally:
        _LIB.EVP_CIPHER_CTX_free(ctx)


def _ecpay_url_encode(raw: str) -> str:
    encoded = quote_plus(raw, safe="").lower()
    replacements = {
        "%2d": "-",
        "%5f": "_",
        "%2e": ".",
        "%21": "!",
        "%2a": "*",
        "%28": "(",
        "%29": ")",
    }
    for src, dest in replacements.items():
        encoded = encoded.replace(src, dest)
    return encoded


def ecpay_check_mac_value(params: dict[str, Any], hash_key: str, hash_iv: str) -> str:
    items = []
    for key, value in params.items():
        if key == "CheckMacValue":
            continue
        items.append((str(key), "" if value is None else str(value)))
    items.sort(key=lambda item: item[0].lower())
    pieces = [f"HashKey={hash_key}"]
    pieces.extend(f"{key}={value}" for key, value in items)
    pieces.append(f"HashIV={hash_iv}")
    raw = "&".join(pieces)
    digest = hashlib.sha256(_ecpay_url_encode(raw).encode("utf-8")).hexdigest()
    return digest.upper()


def ecpay_verify_mac(params: dict[str, Any], hash_key: str, hash_iv: str) -> bool:
    given = str(params.get("CheckMacValue") or "")
    if not given:
        return False
    expected = ecpay_check_mac_value(params, hash_key, hash_iv)
    return hmac.compare_digest(given.upper(), expected)


def newebpay_trade_sha(trade_info_hex: str, hash_key: str, hash_iv: str) -> str:
    raw = f"HashKey={hash_key}&{trade_info_hex}&HashIV={hash_iv}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest().upper()


def newebpay_encrypt_trade_info(plain: str, hash_key: str, hash_iv: str) -> str:
    key = hash_key.encode("utf-8")
    iv = hash_iv.encode("utf-8")
    cipher = aes_256_cbc_encrypt(key, iv, plain.encode("utf-8"))
    return cipher.hex()


def newebpay_decrypt_trade_info(trade_info_hex: str, hash_key: str, hash_iv: str) -> str:
    key = hash_key.encode("utf-8")
    iv = hash_iv.encode("utf-8")
    raw = bytes.fromhex(trade_info_hex)
    return aes_256_cbc_decrypt(key, iv, raw).decode("utf-8")


def newebpay_verify_trade_sha(trade_info_hex: str, trade_sha: str, hash_key: str, hash_iv: str) -> bool:
    expected = newebpay_trade_sha(trade_info_hex, hash_key, hash_iv)
    return hmac.compare_digest((trade_sha or "").upper(), expected)
