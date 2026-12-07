import base64
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

if sys.platform == "win32":
    import win32crypt
    from pywintypes import error as WindowsError
elif sys.platform == "darwin":
    from cryptography.fernet import Fernet, InvalidToken
    from keyring.backends.macOS import Keyring
    from keyring.errors import KeyringError

from .errors import GeoError


SETTINGS_VERSION = 2
DEFAULT_FEISHU_ENTROPY = hashlib.sha256(b"GEOQuery/feishu-defaults/v1").digest()
KEYCHAIN_SERVICE = "GEOQuery"


class Settings:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve(strict=True)
        if not self.workspace.is_dir():
            raise GeoError("invalid_workspace", "请选择一个工作区目录。")
        scope = os.path.normcase(str(self.workspace)).encode("utf-8")
        self.workspace_key = hashlib.sha256(scope).hexdigest()
        if sys.platform == "win32":
            self.root = Path(os.environ["LOCALAPPDATA"]) / "GEOQuery"
        elif sys.platform == "darwin":
            self.root = Path.home() / "Library" / "Application Support" / "GEOQuery"
        else:
            raise GeoError("unsupported_platform", "GEO 问数台支持 Windows 和 macOS。")
        self.directory = self.root / self.workspace_key
        self.file = self.directory / "settings.json"
        self.feishu_projects_file = self.directory / "feishu-projects.json"
        self.defaults_file = self.root / "feishu-defaults.json"
        self._entropy = bytes.fromhex(self.workspace_key)

    def read(self) -> dict[str, Any]:
        data = self._load_settings()
        if data["version"] == 1:
            return self.update(lambda _: None)
        return data

    def _load_settings(self) -> dict[str, Any]:
        data = read_json(self.file)
        if data is None:
            return {
                "version": SETTINGS_VERSION, "winndoo": None, "feishu": None,
                "projects": {}, "favorites": {},
            }
        if data.get("version") not in (1, SETTINGS_VERSION):
            raise GeoError("invalid_settings", "本机配置版本与当前问数台不兼容。")
        if not isinstance(data.get("projects"), dict):
            raise GeoError("invalid_settings", "本机配置的项目对应关系无法读取。")
        favorites = data.setdefault("favorites", {})
        if not isinstance(favorites, dict) or any(not isinstance(name, str) for name in favorites.values()):
            raise GeoError("invalid_settings", "本机配置的常用项目无法读取。")
        return data

    def update(self, change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        self.directory.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self.file.with_suffix(".lock")), timeout=5)
        try:
            with lock:
                data = self._load_settings()
                if data["version"] == 1:
                    feishu = data.get("feishu")
                    if feishu:
                        feishu["app_id"] = self.protect(feishu["app_id"])
                        data["mapping_target"] = feishu_target_key(feishu)
                    data["version"] = SETTINGS_VERSION
                change(data)
                write_json(self.file, data)
                return data
        except Timeout as exc:
            raise GeoError("settings_busy", "当前工作区正在保存配置，请稍后重试。") from exc

    def read_feishu_defaults(self) -> dict[str, Any] | None:
        data = read_json(self.defaults_file)
        if data is None:
            return None
        if data.get("version") != 1 or not isinstance(data.get("feishu"), dict):
            raise GeoError("invalid_settings", "本机飞书默认设置无法读取。")
        return data["feishu"]

    def save_feishu_defaults(self, connection: dict[str, Any]) -> None:
        defaults = {
            **connection,
            "app_id": self.protect(self.unprotect(connection["app_id"]), user_default=True),
            "app_secret": self.protect(self.unprotect(connection["app_secret"]), user_default=True),
        }
        self.root.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(self.defaults_file.with_suffix(".lock")), timeout=5)
        try:
            with lock:
                write_json(self.defaults_file, {"version": 1, "feishu": defaults})
        except Timeout as exc:
            raise GeoError("settings_busy", "飞书默认设置正在保存，请稍后重试。") from exc

    def protect(self, value: str, *, user_default: bool = False) -> str:
        entropy = DEFAULT_FEISHU_ENTROPY if user_default else self._entropy
        if sys.platform == "darwin":
            cipher = self._keychain_cipher(entropy, create=True)
            return cipher.encrypt(value.encode("utf-8")).decode("ascii")
        try:
            encrypted = win32crypt.CryptProtectData(
                value.encode("utf-8"), "GEO Query", entropy, None, None, 1
            )
        except WindowsError as exc:
            raise GeoError("credential_error", "Windows 无法保存这项凭据。") from exc
        return base64.b64encode(encrypted).decode("ascii")

    def unprotect(self, value: str, *, user_default: bool = False) -> str:
        entropy = DEFAULT_FEISHU_ENTROPY if user_default else self._entropy
        if sys.platform == "darwin":
            cipher = self._keychain_cipher(entropy, create=False)
            try:
                return cipher.decrypt(value.encode("ascii")).decode("utf-8")
            except (InvalidToken, UnicodeError) as exc:
                raise GeoError("credential_error", "macOS 无法读取这项凭据。请在配置页重新保存。") from exc
        try:
            blob = base64.b64decode(value, validate=True)
            _, clear = win32crypt.CryptUnprotectData(blob, entropy, None, None, 1)
            return clear.decode("utf-8")
        except (ValueError, WindowsError) as exc:
            raise GeoError("credential_error", "Windows 无法读取这项凭据。请在配置页重新保存。") from exc

    def _keychain_cipher(self, entropy: bytes, *, create: bool):
        account = entropy.hex()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(self.root / "keychain.lock"), timeout=5):
                keychain = Keyring()
                key = keychain.get_password(KEYCHAIN_SERVICE, account)
                if key is None:
                    if not create:
                        raise GeoError("credential_error", "钥匙串中缺少加密密钥。请在配置页重新保存连接。")
                    key = Fernet.generate_key().decode("ascii")
                    keychain.set_password(KEYCHAIN_SERVICE, account, key)
                return Fernet(key)
        except Timeout as exc:
            raise GeoError("settings_busy", "本机正在保存应用凭据，请稍后重试。") from exc
        except (KeyringError, ValueError) as exc:
            raise GeoError("credential_error", "无法读取或保存 macOS 钥匙串中的密钥。") from exc


def feishu_target_key(connection: dict) -> list:
    if not connection:
        return []
    return [connection["base"], connection["table_id"], connection["fields"]["project"]]


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        raise GeoError("invalid_settings", "本机配置文件无法读取。") from exc
    if not isinstance(value, dict):
        raise GeoError("invalid_settings", "本机配置文件的格式有误。")
    return value


def write_json(path: Path, value: dict[str, Any]) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as file:
            temporary = Path(file.name)
            json.dump(value, file, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
