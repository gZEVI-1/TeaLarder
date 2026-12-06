"""Безопасные редиректы после входа.

Параметр ``next`` приходит из браузера и раньше передавался в
``HttpResponseRedirect`` без проверки: ссылка вида
``/accounts/google/?next=https://evil.example`` уводила пользователя на
фишинговый сайт уже после успешного входа. Разрешаем только относительные
пути и абсолютные URL на тот же хост.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from django.utils.http import url_has_allowed_host_and_scheme

# Управляющие символы и обратный слэш ломают разбор URL в разных браузерах.
_FORBIDDEN = frozenset("\r\n\t\\")


def safe_next_url(request, candidate: str | None, default: str = "/") -> str:
    """Возвращает безопасный ``next`` или ``default``."""
    value = (candidate or "").strip()
    if not value:
        return default
    if any(char in value for char in _FORBIDDEN):
        return default
    # Protocol-relative //evil.example и абсолютные URL проверяем по хосту.
    if value.startswith("//"):
        return default
    parsed = urlsplit(value)
    if parsed.scheme and parsed.scheme not in {"http", "https"}:
        return default
    allowed_hosts = {request.get_host()}
    if not url_has_allowed_host_and_scheme(
        value,
        allowed_hosts=allowed_hosts,
        require_https=request.is_secure(),
    ):
        return default
    return value
