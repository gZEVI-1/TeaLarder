"""Аккаунты, коды на почту, токены и TOTP (этап 7).

Модуль намеренно не тянет django-allauth: на Django 6.1 проще и надёжнее
держать небольшой слой на стандартном ``django.contrib.auth``. Здесь только
служебные функции — HTTP-представления живут в ``Catalog.auth_api``.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import struct
import time
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db.models import Q
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import ApiToken, EmailCode, Profile, generate_public_id

LOGGER = logging.getLogger(__name__)
User = get_user_model()

CODE_TTL = timedelta(minutes=10)
TOKEN_TTL = timedelta(days=180)
MAX_CODE_ATTEMPTS = 5
MAX_CODE_FAILURES = 5
CODE_FAILURE_WINDOW_SECONDS = 60 * 60
MAX_CODE_REQUESTS = 10
CODE_REQUEST_WINDOW_SECONDS = 60 * 60
CODE_RESEND_SECONDS = 60
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60

# Если кеш недоступен, защита от брутфорса не должна «отключаться».
# Держим флаг отказа и на минуту блокируем вход/проверку кодов: лучше
# временно не пустить, чем разрешить неограниченный перебор.
_CACHE_ERROR_UNTIL = 0.0
_CACHE_ERROR_COOLDOWN = 60.0

_signer = TimestampSigner(salt="tea-larder.auth")


def _cache_degraded() -> bool:
    return time.monotonic() < _CACHE_ERROR_UNTIL


def _mark_cache_failure() -> None:
    global _CACHE_ERROR_UNTIL
    _CACHE_ERROR_UNTIL = time.monotonic() + _CACHE_ERROR_COOLDOWN


# ---------------------------------------------------------------------------
# E-mail, коды и лимиты
# ---------------------------------------------------------------------------


def normalize_email(value: str | None) -> str:
    return (value or "").strip().lower()


def profile_for(user) -> Profile:
    profile, _created = Profile.objects.get_or_create(
        user=user,
        defaults={"display_name": (user.get_username() or "")[:80]},
    )
    return profile


def _code_hash(email: str, purpose: str, code: str) -> str:
    message = f"{normalize_email(email)}:{purpose}:{code}".encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _code_request_key(email: str, purpose: str) -> str:
    return f"tea-code-requests:{normalize_email(email)}:{purpose}"


def _code_failure_key(email: str, purpose: str) -> str:
    return f"tea-code-failures:{normalize_email(email)}:{purpose}"


def note_code_request(email: str, purpose: str) -> None:
    """Считает выдачи кодов за окно, чтобы новые коды не сбрасывали лимит."""
    if _cache_degraded():
        return
    key = _code_request_key(email, purpose)
    try:
        cache.set(
            key,
            int(cache.get(key, 0) or 0) + 1,
            CODE_REQUEST_WINDOW_SECONDS,
        )
    except Exception:  # noqa: BLE001 — кеш не должен ронять отправку
        LOGGER.exception("Кеш недоступен: не удалось учесть запрос кода")
        _mark_cache_failure()


def code_request_throttled(email: str, purpose: str) -> bool:
    if _cache_degraded():
        return True
    try:
        count = int(cache.get(_code_request_key(email, purpose), 0) or 0)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: лимит запросов кодов отключён")
        _mark_cache_failure()
        return True
    return count >= MAX_CODE_REQUESTS


def note_code_failure(email: str, purpose: str) -> None:
    if _cache_degraded():
        return
    key = _code_failure_key(email, purpose)
    try:
        cache.set(
            key,
            int(cache.get(key, 0) or 0) + 1,
            CODE_FAILURE_WINDOW_SECONDS,
        )
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: не удалось учесть неверный код")
        _mark_cache_failure()


def clear_code_failures(email: str, purpose: str) -> None:
    try:
        cache.delete(_code_failure_key(email, purpose))
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: не удалось сбросить ошибки кода")


def code_failures_exceeded(email: str, purpose: str) -> bool:
    if _cache_degraded():
        return True
    try:
        count = int(cache.get(_code_failure_key(email, purpose), 0) or 0)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: счётчик ошибок кода отключён")
        _mark_cache_failure()
        return True
    return count >= MAX_CODE_FAILURES


def code_resend_too_soon(email: str, purpose: str) -> bool:
    since = timezone.now() - timedelta(seconds=CODE_RESEND_SECONDS)
    recent = EmailCode.objects.filter(
        email__iexact=normalize_email(email),
        purpose=purpose,
        created_at__gte=since,
    ).exists()
    if recent:
        return True
    # Даже после минутной паузы нельзя запрашивать коды бесконечно:
    # новый код не должен сбрасывать счётчик неудачных попыток входа.
    return code_request_throttled(email, purpose)


def issue_email_code(email: str, purpose: str, user=None, ip=None) -> None:
    """Создаёт код и отправляет письмо. В базе хранится только хеш."""
    email = normalize_email(email)
    code = _new_code()
    EmailCode.objects.create(
        email=email,
        user=user,
        purpose=purpose,
        code_hash=_code_hash(email, purpose, code),
        expires_at=timezone.now() + CODE_TTL,
        ip=ip,
    )
    note_code_request(email, purpose)

    labels = dict(EmailCode.PURPOSE_CHOICES)
    subject = "Tea Larder: код подтверждения"
    body = (
        f"Код для действия «{labels.get(purpose, purpose)}»: {code}\n\n"
        f"Код действует {int(CODE_TTL.total_seconds() // 60)} минут. "
        "Если вы не запрашивали код, просто проигнорируйте письмо."
    )
    try:
        send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [email],
            fail_silently=False,
        )
    except Exception:  # noqa: BLE001 — письмо не должно ронять запрос
        LOGGER.exception("Не удалось отправить код на %s", email)


def verify_email_code(email: str, purpose: str, code: str):
    """Возвращает запись кода при успехе или None. Считает попытки.

    Счётчик ошибок живёт в кеше дольше одного кода: запрос нового кода не
    обнуляет защиту от перебора.
    """
    email = normalize_email(email)
    if code_failures_exceeded(email, purpose):
        return None
    record = (
        EmailCode.objects.filter(
            email__iexact=email,
            purpose=purpose,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )
    if record is None:
        return None
    if record.attempts >= MAX_CODE_ATTEMPTS:
        return None
    expected = _code_hash(email, purpose, (code or "").strip())
    if not hmac.compare_digest(record.code_hash, expected):
        record.attempts += 1
        record.save(update_fields=["attempts"])
        note_code_failure(email, purpose)
        return None
    clear_code_failures(email, purpose)
    return record


def login_throttled(key: str) -> bool:
    """Простой счётчик попыток входа в кеше (LocMem в разработке).

    При недоступности кеша возвращает True: молча пропускать запросы
    нельзя, иначе защита от брутфорса просто исчезает.
    """
    if _cache_degraded():
        return True
    cache_key = f"tea-login:{key}"
    try:
        attempts = cache.get(cache_key, 0)
    except Exception:  # noqa: BLE001 — защита не должна отключаться
        LOGGER.exception("Кеш недоступен: вход временно блокируется")
        _mark_cache_failure()
        return True
    return attempts >= MAX_LOGIN_ATTEMPTS


def note_login_failure(key: str) -> None:
    cache_key = f"tea-login:{key}"
    try:
        cache.set(cache_key, cache.get(cache_key, 0) + 1, LOGIN_WINDOW_SECONDS)
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: не удалось учесть попытку входа")
        _mark_cache_failure()


def clear_login_failures(key: str) -> None:
    try:
        cache.delete(f"tea-login:{key}")
    except Exception:  # noqa: BLE001
        LOGGER.exception("Кеш недоступен: не удалось сбросить попытки входа")
        _mark_cache_failure()


# ---------------------------------------------------------------------------
# Токены десктопа
# ---------------------------------------------------------------------------


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_token(user, name: str = "desktop") -> str:
    raw = "tl_" + secrets.token_urlsafe(32)
    ApiToken.objects.create(
        user=user,
        name=name[:60],
        prefix=raw[:10],
        token_hash=_token_hash(raw),
        expires_at=timezone.now() + TOKEN_TTL,
    )
    return raw


def revoke_token(token: ApiToken) -> None:
    if token.revoked_at is None:
        token.revoked_at = timezone.now()
        token.save(update_fields=["revoked_at"])


def revoke_all_tokens(user) -> int:
    return user.api_tokens.filter(revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


class ApiTokenAuthentication(BaseAuthentication):
    """``Authorization: Token tl_...`` — токен ищется по SHA-256."""

    keyword = "Token"

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header:
            return None
        if header[0].lower() != self.keyword.lower().encode():
            return None
        if len(header) != 2:
            raise AuthenticationFailed("Некорректный заголовок токена.")
        try:
            raw = header[1].decode("ascii")
        except UnicodeDecodeError as exc:
            raise AuthenticationFailed("Некорректный токен.") from exc

        try:
            token = ApiToken.objects.select_related("user").get(
                token_hash=_token_hash(raw)
            )
        except ApiToken.DoesNotExist as exc:
            raise AuthenticationFailed("Токен не найден.") from exc

        if token.revoked_at is not None:
            raise AuthenticationFailed("Токен отозван.")
        if token.expires_at is not None and token.expires_at <= timezone.now():
            raise AuthenticationFailed("Срок действия токена истёк.")
        if not token.user.is_active:
            raise AuthenticationFailed("Аккаунт отключён.")

        try:
            seen = cache.get(f"tea-token-used:{token.pk}")
            if not seen:
                cache.set(f"tea-token-used:{token.pk}", 1, 60)
                ApiToken.objects.filter(pk=token.pk).update(
                    last_used_at=timezone.now()
                )
        except Exception:  # noqa: BLE001
            pass

        return (token.user, token)

    def authenticate_header(self, request):
        return self.keyword


# ---------------------------------------------------------------------------
# Вход по e-mail
# ---------------------------------------------------------------------------


class EmailBackend(ModelBackend):
    """Вход по e-mail (регистр не важен) или по username."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        login = normalize_email(username or kwargs.get("email"))
        if not login or password is None:
            return None

        candidates = User.objects.filter(
            Q(email__iexact=login) | Q(username__iexact=login)
        ).distinct()
        for user in candidates:
            if user.check_password(password) and self.user_can_authenticate(user):
                return user
        return None


# ---------------------------------------------------------------------------
# TOTP (RFC 6238) и резервные коды
# ---------------------------------------------------------------------------


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    padded = secret + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded.upper())
    # SHA-256 вместо SHA-1: RFC 6238 допускает SHA-256, а SHA-1 считается
    # устаревшим. Приложение-аутентификатор получает алгоритм из otpauth-URI.
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha256).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def totp_now(secret: str, step: int = 30) -> str:
    return _hotp(secret, int(time.time()) // step)


def verify_totp(secret: str, code: str, window: int = 1, step: int = 30) -> bool:
    if not secret or not code:
        return False
    code = str(code).strip()
    if not code.isdigit() or len(code) != 6:
        return False
    counter = int(time.time()) // step
    return any(
        hmac.compare_digest(_hotp(secret, value), code)
        for value in range(counter - window, counter + window + 1)
    )


def totp_uri(secret: str, email: str) -> str:
    from urllib.parse import quote

    label = quote(f"Tea Larder:{email}")
    return (
        f"otpauth://totp/{label}?secret={secret}"
        "&issuer=Tea%20Larder&algorithm=SHA256&digits=6&period=30"
    )


def _recovery_hash(code: str) -> str:
    message = f"recovery:{code}".encode("utf-8")
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()


def generate_recovery_codes(count: int = 10) -> list[str]:
    return [
        f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(count)
    ]


def consume_recovery_code(profile: Profile, code: str) -> bool:
    target = _recovery_hash((code or "").strip().lower())
    for stored in list(profile.recovery_hashes):
        if hmac.compare_digest(stored, target):
            profile.recovery_hashes.remove(stored)
            profile.save(update_fields=["recovery_hashes", "updated_at"])
            return True
    return False


# ---------------------------------------------------------------------------
# Подписанные краткоживущие данные (2FA-челлендж, сброс пароля)
# ---------------------------------------------------------------------------


def sign_payload(payload: dict) -> str:
    return _signer.sign(json.dumps(payload, separators=(",", ":")))


def unsign_payload(token: str, max_age: int = 300):
    try:
        return json.loads(_signer.unsign(token, max_age=max_age))
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return None


def password_reset_token(user) -> str:
    return sign_payload(
        {"uid": user.pk, "purpose": "reset", "ph": user.password}
    )


def check_password_reset_token(token: str):
    payload = unsign_payload(token, max_age=900)
    if not payload or payload.get("purpose") != "reset":
        return None
    try:
        user = User.objects.get(pk=payload["uid"])
    except (User.DoesNotExist, KeyError, TypeError):
        return None
    if not hmac.compare_digest(user.password, payload.get("ph", "")):
        return None
    return user


def unique_public_id(value: str, user=None) -> bool:
    value = (value or "").strip().lower()
    if not value:
        return False
    query = Profile.objects.filter(public_id=value)
    if user is not None:
        query = query.exclude(user=user)
    return not query.exists()


def ensure_public_id(profile: Profile) -> str:
    if not profile.public_id:
        profile.public_id = generate_public_id()
        profile.save(update_fields=["public_id", "updated_at"])
    return profile.public_id


def validate_password_or_error(password: str) -> str | None:
    from django.contrib.auth.password_validation import validate_password

    try:
        validate_password(password)
    except ValidationError as exc:
        return " ".join(exc.messages)
    return None
