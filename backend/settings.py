"""本机全局设置：存放在运行目录 JSON 中，严格校验并原子写入。"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from tempfile import mkstemp
from threading import Lock

from pydantic import BaseModel, ConfigDict, StrictBool

SETTINGS_FILENAME = "settings.json"
DEFAULT_CLOUD_ENHANCEMENT = False
_CORRUPT_WARNING = "本机设置文件损坏或格式不正确，已按安全默认值（关闭云端增强）运行。"
_UNREADABLE_WARNING = "无法读取本机设置文件，已按安全默认值（关闭云端增强）运行。"
_MAX_SETTINGS_BYTES = 4096


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cloud_enhancement_default: StrictBool


@dataclass(frozen=True)
class SettingsSnapshot:
    settings: Settings
    source: str
    warning: str | None = None

    def as_response(self) -> dict:
        return {
            "cloud_enhancement_default": self.settings.cloud_enhancement_default,
            "source": self.source,
            "warning": self.warning,
        }


def settings_path(database: Path) -> Path:
    return Path(database).parent / SETTINGS_FILENAME


def _safe_default(source: str, warning: str) -> SettingsSnapshot:
    return SettingsSnapshot(
        Settings(cloud_enhancement_default=DEFAULT_CLOUD_ENHANCEMENT), source, warning,
    )


class SettingsStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = Lock()

    def load(self) -> SettingsSnapshot:
        try:
            if self.path.stat().st_size > _MAX_SETTINGS_BYTES:
                return _safe_default("safe_default", _CORRUPT_WARNING)
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return SettingsSnapshot(
                Settings(cloud_enhancement_default=DEFAULT_CLOUD_ENHANCEMENT), "default",
            )
        except OSError:
            return _safe_default("safe_default", _UNREADABLE_WARNING)
        try:
            settings = Settings.model_validate_json(raw)
        except ValueError:
            return _safe_default("safe_default", _CORRUPT_WARNING)
        return SettingsSnapshot(settings, "stored")

    def save(self, settings: Settings) -> SettingsSnapshot:
        data = (json.dumps(settings.model_dump(), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = mkstemp(
                prefix=".settings-", suffix=".tmp", dir=self.path.parent,
            )
            temporary = Path(temporary_name)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        return SettingsSnapshot(settings, "stored")


def load_settings(database: Path) -> SettingsSnapshot:
    return SettingsStore(settings_path(database)).load()


def cloud_enhancement_default(database: Path) -> bool:
    """供新建审查读取默认增强开关；历史任务继续使用各自快照。"""
    return load_settings(database).settings.cloud_enhancement_default
