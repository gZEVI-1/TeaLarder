"""TLS-проверка для desktop-клиента.

Сервер может отдавать обычный сертификат публичного УЦ (ZeroSSL, Let's
Encrypt) или самоподписанный из ``deploy/tealarder-selfsigned.crt``. Раньше
клиент доверял только второму: как только на сервере появился настоящий
сертификат (12.2026), все запросы падали с
``CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate``, и
программа показывала «Сервер недоступен».

Поэтому проверка идёт по общему набору: системные CA из ``certifi`` плюс
необязательные свои CA (``TEA_CA_BUNDLE`` и сертификат поставки). Набор
складывается в один PEM во временном каталоге — requests принимает только
путь к файлу.

Проверка TLS не отключается: для самоподписанного сервера добавьте его
сертификат через ``TEA_CA_BUNDLE``. Раньше существовал аварийный
``TEA_VERIFY_SSL=False``, но он позволял незаметно подменить сервер и
перехватить токены авторизации, поэтому удалён.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from shared.private_files import write_private_text

_CACHE: str | bool | None = None


def bundle_root() -> Path:
    """Каталог ресурсов: ``_MEIPASS`` у PyInstaller, корень проекта в исходниках."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def bundled_ca() -> Path:
    """Самоподписанный сертификат demo-сервера из поставки."""
    return bundle_root() / "deploy" / "tealarder-selfsigned.crt"


def _extra_cas() -> list[Path]:
    """Свои CA: явный ``TEA_CA_BUNDLE`` и сертификат поставки."""
    found: list[Path] = []
    explicit = os.getenv("TEA_CA_BUNDLE", "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            found.append(path)
    extra = bundled_ca()
    if extra.is_file() and extra not in found:
        found.append(extra)
    return found


def _base_ca_file() -> Path | None:
    """Системный набор CA, которым requests пользуется по умолчанию."""
    try:
        import certifi

        path = Path(certifi.where())
        if path.is_file():
            return path
    except Exception:  # noqa: BLE001 — certifi может отсутствовать в сборке
        pass
    return None


def _combined_bundle(parts: list[Path]) -> str | None:
    chunks: list[str] = []
    base = _base_ca_file()
    if base is not None:
        chunks.append(base.read_text(encoding="utf-8", errors="ignore"))
    for path in parts:
        chunks.append(path.read_text(encoding="utf-8", errors="ignore"))
    payload = "\n".join(chunk.strip() for chunk in chunks if chunk.strip())
    if not payload:
        return None
    target = Path(tempfile.gettempdir()) / "tealarder-ca-bundle.pem"
    if not write_private_text(target, payload + "\n"):
        return None
    return str(target)


def verify() -> str | bool:
    """Значение ``verify`` для requests: путь к PEM или ``True``.

    ``False`` намеренно не возвращается: отключение проверки сертификата
    делает вход и токены уязвимыми к MITM.
    """
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    extras = _extra_cas()
    if extras:
        combined = _combined_bundle(extras)
        if combined:
            _CACHE = combined
            return _CACHE
        # Не удалось собрать общий набор — доверяем хотя бы своим CA.
        _CACHE = str(extras[0])
        return _CACHE

    _CACHE = True
    return _CACHE
