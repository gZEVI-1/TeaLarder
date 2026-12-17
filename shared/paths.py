"""Пути данных для исходников, portable-сборки и установленной программы.

В установленной версии база, медиа, журналы и настройки лежат рядом с
``TeaLarder.exe`` (в подпапке ``data``), а не в ``%APPDATA%``/``%LOCALAPPDATA%``.
Installer создаёт эту папку и выдаёт на неё права; при первом запуске данные
старой portable-версии переносятся из ``%LOCALAPPDATA%\\TeaLarder``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "TeaLarder"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    """Каталог, где лежит TeaLarder.exe."""
    return Path(sys.executable).resolve().parent


def project_root() -> Path:
    """Корень исходников (используется только вне собранного exe)."""
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    explicit = os.getenv("TEA_DATA_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    if is_frozen():
        return install_dir() / "data"
    return project_root() / "state" / "local"


def config_dir() -> Path:
    explicit = os.getenv("TEA_CONFIG_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    if is_frozen():
        return data_dir()
    base = os.getenv("APPDATA") or (Path.home() / ".tealarder")
    return Path(base) / APP_NAME


def legacy_data_dir() -> Path | None:
    """Старое место данных portable-сборки (до установки 1.0.2)."""
    if not is_frozen():
        return None
    base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
    if not base:
        return None
    path = Path(base) / APP_NAME
    return None if path.resolve() == data_dir() else path


def legacy_config_file() -> Path | None:
    """Старый config.json из %APPDATA%\\TeaLarder."""
    if not is_frozen():
        return None
    base = os.getenv("APPDATA")
    if not base:
        return None
    path = Path(base) / APP_NAME / "config.json"
    return None if path.resolve() == (config_dir() / "config.json").resolve() else path
