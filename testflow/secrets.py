"""使用 Windows DPAPI 在本机当前用户上下文中保护测试凭据。"""

from __future__ import annotations

import base64
import ctypes
import os
from ctypes import POINTER, Structure, byref, c_char_p, c_ubyte, c_uint32, c_void_p


class _DataBlob(Structure):
    _fields_ = [("cbData", c_uint32), ("pbData", POINTER(c_ubyte))]


def _blob(data: bytes) -> tuple[_DataBlob, object]:
    buffer = (c_ubyte * len(data)).from_buffer_copy(data)
    return _DataBlob(len(data), ctypes.cast(buffer, POINTER(c_ubyte))), buffer


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("保存 ERP 密码需要 Windows DPAPI")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        POINTER(_DataBlob), ctypes.c_wchar_p, POINTER(_DataBlob), c_void_p,
        c_void_p, c_uint32, POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = ctypes.c_int
    crypt32.CryptUnprotectData.argtypes = [
        POINTER(_DataBlob), POINTER(ctypes.c_wchar_p), POINTER(_DataBlob),
        c_void_p, c_void_p, c_uint32, POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [c_void_p]
    kernel32.LocalFree.restype = c_void_p
    source, source_buffer = _blob(data)
    destination = _DataBlob()
    if protect:
        success = crypt32.CryptProtectData(
            byref(source), "TestFlow ERP credential", None, None, None, 1, byref(destination)
        )
    else:
        success = crypt32.CryptUnprotectData(
            byref(source), None, None, None, None, 1, byref(destination)
        )
    if not success:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        kernel32.LocalFree(destination.pbData)
        del source_buffer


def protect_password(password: str) -> str:
    encrypted = _dpapi(password.encode("utf-8"), protect=True)
    return base64.b64encode(encrypted).decode("ascii")


def reveal_password(encrypted: str) -> str:
    protected = base64.b64decode(encrypted, validate=True)
    return _dpapi(protected, protect=False).decode("utf-8")
