"""Определение IP клиента с учётом reverse-proxy.

``REMOTE_ADDR`` — единственный заголовок, которому можно доверять без
настройки. Если приложение стоит за nginx/Cloudflare, все запросы приходят
с адреса прокси, и проверки «это localhost» или лимиты по IP начинают
врать. Поэтому:

* ``X-Forwarded-For``/``X-Real-IP`` учитываются только для прокси из
  ``TRUSTED_PROXY_IPS``;
* локальные эндпоинты требуют **прямого** loopback-соединения: любой
  forwarded-заголовок означает, что запрос прошёл через прокси, и такой
  запрос к локальному API отклоняется.
"""

from __future__ import annotations

from django.conf import settings

LOOPBACK_ADDRESSES = frozenset({"127.0.0.1", "::1"})
_FORWARDED_HEADERS = (
    "HTTP_X_FORWARDED_FOR",
    "HTTP_X_REAL_IP",
    "HTTP_FORWARDED",
    "HTTP_X_FORWARDED_HOST",
    "HTTP_X_FORWARDED_PROTO",
)


def trusted_proxies() -> frozenset[str]:
    values = getattr(settings, "TRUSTED_PROXY_IPS", ()) or ()
    return frozenset(str(value).strip() for value in values if str(value).strip())


def _forwarded_ip(request) -> str:
    header = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if header:
        # Первый адрес — исходный клиент, остальные добавлены прокси.
        return header.split(",", 1)[0].strip()
    return request.META.get("HTTP_X_REAL_IP", "").strip()


def client_ip(request) -> str | None:
    """Реальный IP клиента или ``None``."""
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    if remote and remote in trusted_proxies():
        forwarded = _forwarded_ip(request)
        if forwarded:
            return forwarded
    return remote or None


def is_loopback(value: str | None) -> bool:
    if not value:
        return False
    value = value.strip().lower()
    if value in LOOPBACK_ADDRESSES:
        return True
    # IPv4-mapped IPv6 (::ffff:127.0.0.1).
    if value.startswith("::ffff:"):
        return value[7:] in LOOPBACK_ADDRESSES
    return False


def is_direct_loopback(request) -> bool:
    """Запрос пришёл напрямую с этой машины, а не через reverse-proxy.

    Даже если ``REMOTE_ADDR`` равен 127.0.0.1, наличие любого
    forwarded-заголовка означает, что перед Django стоит прокси и запрос
    мог прийти снаружи. Для локальных эндпоинтов это недопустимо.
    """
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    if not is_loopback(remote):
        return False
    return not any(request.META.get(header) for header in _FORWARDED_HEADERS)
