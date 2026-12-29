"""Optional API key persistence using Windows DPAPI, scoped to the current user.

Only DPAPI-protected blobs are written. The application does not implement its
own cryptography and never returns the plaintext key through settings APIs.
"""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import threading


class DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(value, protect):
    if os.name != 'nt':
        raise ValueError('记住 API Key 功能需要 Windows；也可以取消勾选，仅在本次使用。')
    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.restype = wintypes.BOOL
    function.argtypes = [ctypes.POINTER(DataBlob), wintypes.LPCWSTR if protect else ctypes.c_void_p,
                         ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                         wintypes.DWORD, ctypes.POINTER(DataBlob)]
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(value)
    source = DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = DataBlob()
    description = 'PaperBridge API key' if protect else None
    # CRYPTPROTECT_UI_FORBIDDEN. Deliberately omit CRYPTPROTECT_LOCAL_MACHINE.
    if not function(ctypes.byref(source), description, None, None, None, 1, ctypes.byref(target)):
        raise ValueError('Windows 无法读取或保存此密钥，请重新填写，或取消“记住 API Key”后仅在本次使用。')
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        if target.pbData:
            ctypes.memset(target.pbData, 0, target.cbData)
            kernel32.LocalFree(target.pbData)
        ctypes.memset(buffer, 0, len(value))


class KeyStore:
    def __init__(self, data):
        self.path = Path(data) / 'key-store.json'
        self.lock = threading.RLock()

    @staticmethod
    def identity(model):
        # A key may serve multiple model names, but never crosses API endpoints.
        return model['provider'] + '|' + model['base_url'].rstrip('/')

    def _read(self):
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('version') != 1 or not isinstance(data.get('entries'), dict):
                raise ValueError()
            return data['entries']
        except (ValueError, OSError, AttributeError):
            raise ValueError('无法读取已保存的密钥文件，请检查 data/key-store.json。') from None

    def has(self, model):
        with self.lock:
            return bool(self._read().get(self.identity(model)))

    def get(self, model):
        with self.lock:
            encoded = self._read().get(self.identity(model))
            if not encoded:
                return ''
            try:
                return _dpapi(base64.b64decode(encoded, validate=True), False).decode('utf-8')
            except (ValueError, UnicodeError):
                raise ValueError('无法读取此 Windows 账号保存的 API Key，请重新粘贴密钥并保存。') from None

    def _write(self, entries):
        if not entries:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'version': 1, 'entries': entries}, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.path)

    def set(self, model, key):
        if not key or len(key) > 8192:
            raise ValueError('请填写有效的 API Key。')
        protected = base64.b64encode(_dpapi(key.encode('utf-8'), True)).decode('ascii')
        with self.lock:
            entries = self._read()
            entries[self.identity(model)] = protected
            self._write(entries)

    def forget(self, model):
        with self.lock:
            entries = self._read()
            entries.pop(self.identity(model), None)
            self._write(entries)
