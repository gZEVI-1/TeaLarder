"""Троттлинг DRF: точечные лимиты поверх глобальных.

Глобальные ``DEFAULT_THROTTLE_RATES`` (anon/user) слишком мягкие, чтобы
мешать работе, но защищают от грубого флуда. Для входа, регистрации,
e-mail-кодов и импорта лимиты задаются через ``throttle_scope``.
"""

from rest_framework.permissions import SAFE_METHODS
from rest_framework.throttling import SimpleRateThrottle


class WriteRateThrottle(SimpleRateThrottle):
    """Лимит только на изменяющие запросы (GET/HEAD/OPTIONS не считаются).

    Применяется к ModelViewSet каталога: чтение может быть частым, а
    создание/загрузка файлов — нет.
    """

    scope = "upload"

    def allow_request(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return super().allow_request(request, view)

    def get_cache_key(self, request, view):
        if request.user and request.user.is_authenticated:
            ident = f"user:{request.user.pk}"
        else:
            ident = f"ip:{self.get_ident(request)}"
        return self.cache_format % {"scope": self.scope, "ident": ident}
