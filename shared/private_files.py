"""Запись файлов с секретами только для текущего пользователя.

На POSIX это режим 0600/0700. На Windows ``os.chmod`` почти ничего не
меняет, поэтому ACL сужается через ``icacls``: снимаем наследование и
оставляем полный доступ только владельцу. Без этого `local_auth.json`
с паролем Basic-auth и `config.json` с резервным токеном читались бы
другими учётными записями на той же машине.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _restrict_windows(path: Path, *, directory: bool) -> None:
    if os.name != "nt":
        return
    user = os.getenv("USERNAME", "").strip()
    if not user:
        return
    # /inheritance:r убирает наследованные разрешения, /grant:r оставляет
    # только владельца. Для каталога дополнительно не даём читать список.
    try:
        subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"{user}:(OI)(CI)F" if directory else f"{user}:F",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError:
        pass


def restrict_file(path: str | Path) -> None:
    path = Path(path)
    if os.name == "nt":
        _restrict_windows(path, directory=False)
        return
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def restrict_directory(path: str | Path) -> None:
    path = Path(path)
    if os.name == "nt":
        _restrict_windows(path, directory=True)
        return
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def ensure_private_dir(path: str | Path) -> Path:
    path = Path(path)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return path
    restrict_directory(path)
    return path


def write_private_text(
    path: str | Path,
    text: str,
    *,
    encoding: str = "utf-8",
) -> bool:
    """Атомарно перезаписывает файл с правами только для владельца."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False

    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        descriptor = os.open(
            str(temp),
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
            0o600,
        )
        with os.fdopen(descriptor, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
        restrict_file(temp)
        os.replace(temp, path)
        restrict_file(path)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True
