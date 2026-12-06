"""HTTP-представления аккаунтов и аутентификации (этап 7.2)."""

import logging
from urllib.parse import urlencode, urlparse

import requests
from django.conf import settings
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login as django_login,
    logout as django_logout,
    update_session_auth_hash,
)
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .auth import (
    CODE_RESEND_SECONDS,
    _recovery_hash,
    check_password_reset_token,
    clear_login_failures,
    code_resend_too_soon,
    consume_recovery_code,
    generate_recovery_codes,
    generate_totp_secret,
    issue_email_code,
    issue_token,
    login_throttled,
    note_login_failure,
    normalize_email,
    password_reset_token,
    profile_for,
    revoke_all_tokens,
    revoke_token,
    sign_payload,
    totp_uri,
    unsign_payload,
    validate_password_or_error,
    verify_email_code,
    verify_totp,
)
from .dedup import find_duplicate
from .models import ApiToken, EmailCode, Tea, TeaImage
from .net import client_ip, is_direct_loopback
from .qr import qr_data_uri
from .redirects import safe_next_url
from .serializers import TeaImportSerializer
from .uploads import ensure_gallery_capacity, validate_image_upload
from tea_larder.version import __version__

LOGGER = logging.getLogger(__name__)
User = get_user_model()


def _ip(request) -> str | None:
    return client_ip(request)


def user_payload(user) -> dict:
    profile = profile_for(user)
    return {
        "id": user.pk,
        "username": user.get_username(),
        "email": user.email,
        "display_name": profile.display_name,
        "public_id": profile.public_id,
        "role": profile.role,
        "showcase_enabled": profile.showcase_enabled,
        "is_demo": profile.is_demo,
        "email_verified": profile.email_verified_at is not None,
        "totp_enabled": profile.totp_enabled,
        "email_2fa_enabled": profile.email_2fa_enabled,
        "has_password": user.has_usable_password(),
    }


def _bad_email(value: str) -> str | None:
    try:
        validate_email(value)
    except ValidationError:
        return "Некорректный e-mail."
    return None


def _verification_payload(user) -> dict:
    return {
        "email_verification_required": True,
        "email": user.email,
        "detail": "Подтвердите e-mail. Код отправлен на почту.",
    }


def _two_factor_payload(user, profile, request) -> dict:
    email_sent = False
    if profile.email_2fa_enabled and not code_resend_too_soon(user.email, "2fa"):
        issue_email_code(user.email, "2fa", user=user, ip=_ip(request))
        email_sent = True
    return {
        "two_factor_required": True,
        "challenge": sign_payload({"uid": user.pk, "purpose": "2fa"}),
        "totp": profile.totp_enabled,
        "email_2fa": profile.email_2fa_enabled,
        "email_sent": email_sent,
    }


class MetaView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(
            {
                "mode": settings.DEPLOYMENT_MODE,
                "registration_open": settings.REGISTRATION_OPEN,
                "google_enabled": bool(
                    settings.GOOGLE_WEB_CLIENT_ID
                    and settings.GOOGLE_WEB_CLIENT_SECRET
                ),
                "google_desktop_enabled": bool(
                    settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET
                ),
                "google_client_id": settings.GOOGLE_CLIENT_ID,
                "public_base": settings.SITE_URL,
                "version": __version__,
            }
        )


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    def post(self, request):
        if not settings.REGISTRATION_OPEN:
            return Response(
                {"detail": "Регистрация на этом сервере закрыта."},
                status=status.HTTP_403_FORBIDDEN,
            )

        email = normalize_email(request.data.get("email"))
        password = request.data.get("password") or ""
        display_name = (request.data.get("display_name") or "").strip()[:80]
        if not display_name:
            display_name = email.split("@", 1)[0][:80]

        error = _bad_email(email)
        if error:
            return Response({"email": [error]}, status=400)
        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {"email": ["Аккаунт с таким e-mail уже существует."]},
                status=400,
            )

        password_error = validate_password_or_error(password)
        if password_error:
            return Response({"password": [password_error]}, status=400)

        user = User.objects.create_user(
            username=email, email=email, password=password
        )
        profile = profile_for(user)
        profile.display_name = display_name
        profile.save(update_fields=["display_name", "updated_at"])

        issue_email_code(email, "verify", user=user, ip=_ip(request))
        return Response(
            {
                "user": user_payload(user),
                "verification_sent": True,
                "email": email,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        email = normalize_email(request.data.get("email"))
        password = request.data.get("password") or ""
        throttle_key = f"{_ip(request)}:{email}"
        if login_throttled(throttle_key):
            return Response(
                {"detail": "Слишком много попыток. Подождите минуту."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        user = authenticate(request, username=email, password=password)
        if user is None:
            note_login_failure(throttle_key)
            return Response(
                {"detail": "Неверный e-mail или пароль."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        clear_login_failures(throttle_key)

        profile = profile_for(user)
        if profile.email_verified_at is None and not user.is_superuser:
            if not code_resend_too_soon(user.email, "verify"):
                issue_email_code(user.email, "verify", user=user, ip=_ip(request))
            return Response(_verification_payload(user))

        if profile.totp_enabled or profile.email_2fa_enabled:
            return Response(_two_factor_payload(user, profile, request))

        return Response({"token": issue_token(user), "user": user_payload(user)})


class Login2FAView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login_2fa"

    def post(self, request):
        payload = unsign_payload(request.data.get("challenge") or "", max_age=300)
        if not payload or payload.get("purpose") != "2fa":
            return Response(
                {"detail": "Челлендж устарел. Войдите заново."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            user = User.objects.get(pk=payload["uid"])
        except (User.DoesNotExist, KeyError, TypeError):
            return Response({"detail": "Аккаунт не найден."}, status=400)

        code = str(request.data.get("code") or "")
        profile = profile_for(user)
        if profile.email_verified_at is None and not user.is_superuser:
            return Response(_verification_payload(user))

        throttle_key = f"2fa:{user.pk}:{_ip(request)}"
        if login_throttled(throttle_key):
            return Response(
                {"detail": "Слишком много попыток. Подождите минуту."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        matched = verify_totp(profile.totp_secret, code) or consume_recovery_code(
            profile, code
        )
        email_record = None
        if not matched and profile.email_2fa_enabled:
            email_record = verify_email_code(user.email, "2fa", code)
            matched = email_record is not None
        if not matched:
            note_login_failure(throttle_key)
            return Response(
                {"detail": "Неверный код."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        clear_login_failures(throttle_key)
        if email_record is not None:
            email_record.delete()
        return Response({"token": issue_token(user), "user": user_payload(user)})


class EmailCodeRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "email_code"

    def post(self, request):
        email = normalize_email(request.data.get("email"))
        purpose = (request.data.get("purpose") or "").strip()
        if purpose not in dict(EmailCode.PURPOSE_CHOICES):
            return Response({"purpose": ["Неизвестное назначение кода."]}, status=400)
        error = _bad_email(email)
        if error:
            return Response({"email": [error]}, status=400)

        if code_resend_too_soon(email, purpose):
            return Response(
                {
                    "detail": (
                        "Код уже отправлен. Повторно — через "
                        f"{CODE_RESEND_SECONDS} секунд."
                    )
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        user = User.objects.filter(email__iexact=email).first()
        # Не раскрываем, существует ли аккаунт: письмо уходит только ему.
        if user is not None:
            issue_email_code(email, purpose, user=user, ip=_ip(request))
        return Response({"sent": True})


class EmailCodeVerifyView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "email_code_verify"

    def post(self, request):
        email = normalize_email(request.data.get("email"))
        purpose = (request.data.get("purpose") or "").strip()
        code = str(request.data.get("code") or "")
        record = verify_email_code(email, purpose, code)
        if record is None:
            return Response(
                {"detail": "Код неверен или истёк."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = record.user or User.objects.filter(email__iexact=email).first()
        if user is None:
            return Response({"detail": "Аккаунт не найден."}, status=400)

        profile = profile_for(user)
        if purpose == "verify":
            profile.email_verified_at = timezone.now()
            profile.save(update_fields=["email_verified_at", "updated_at"])
            record.delete()
            return Response(
                {
                    "verified": True,
                    "token": issue_token(user),
                    "user": user_payload(user),
                }
            )

        if purpose == "reset":
            record.delete()
            return Response(
                {"reset_token": password_reset_token(user)},
            )

        if purpose == "login":
            if profile.email_verified_at is None:
                profile.email_verified_at = timezone.now()
                profile.save(
                    update_fields=["email_verified_at", "updated_at"]
                )
            record.delete()
            if profile.totp_enabled or profile.email_2fa_enabled:
                return Response(_two_factor_payload(user, profile, request))
            return Response({"token": issue_token(user), "user": user_payload(user)})

        return Response({"verified": True})


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    def post(self, request):
        user = check_password_reset_token(request.data.get("reset_token") or "")
        if user is None:
            return Response(
                {"detail": "Ссылка на сброс устарела."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        password = request.data.get("password") or ""
        error = validate_password_or_error(password)
        if error:
            return Response({"password": [error]}, status=400)
        user.set_password(password)
        user.save(update_fields=["password"])
        revoke_all_tokens(user)
        return Response({"detail": "Пароль изменён."})


class PasswordSetView(APIView):
    """Задать пароль после входа через Google или сменить текущий."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_set"

    def post(self, request):
        new_password = request.data.get("new_password") or ""
        if request.user.has_usable_password():
            current = request.data.get("current_password") or ""
            if not request.user.check_password(current):
                return Response(
                    {"current_password": ["Неверный текущий пароль."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        error = validate_password_or_error(new_password)
        if error:
            return Response({"new_password": [error]}, status=400)

        request.user.set_password(new_password)
        request.user.save(update_fields=["password"])
        update_session_auth_hash(request, request.user)
        return Response({"detail": "Пароль сохранён."})


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"user": user_payload(request.user)})

    def patch(self, request):
        profile = profile_for(request.user)
        data = request.data

        if "display_name" in data:
            profile.display_name = (data.get("display_name") or "").strip()[:80]

        if "public_id" in data:
            value = (data.get("public_id") or "").strip().lower()
            if not value:
                return Response(
                    {"public_id": ["Публичный ID не может быть пустым."]},
                    status=400,
                )
            profile.public_id = value
            try:
                profile.full_clean()
            except ValidationError as exc:
                messages = exc.message_dict.get("public_id") or exc.messages
                return Response({"public_id": list(messages)}, status=400)

        if "showcase_enabled" in data:
            profile.showcase_enabled = bool(data.get("showcase_enabled"))

        profile.save()
        return Response({"user": user_payload(request.user)})


class LogoutView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        if isinstance(request.auth, ApiToken):
            revoke_token(request.auth)
        django_logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TwoFactorSetupView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "two_factor"

    def post(self, request):
        profile = profile_for(request.user)
        if profile.totp_enabled:
            return Response(
                {"detail": "Двойная аутентификация уже включена."}, status=400
            )
        secret = generate_totp_secret()
        profile.totp_secret = secret
        profile.save(update_fields=["totp_secret", "updated_at"])
        uri = totp_uri(secret, request.user.email or request.user.username)
        return Response(
            {
                "secret": secret,
                "uri": uri,
                "qr": qr_data_uri(uri),
            }
        )


class TwoFactorConfirmView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "two_factor"

    def post(self, request):
        profile = profile_for(request.user)
        if not profile.totp_secret:
            return Response(
                {"detail": "Сначала запросите настройку 2FA."}, status=400
            )
        if not verify_totp(profile.totp_secret, str(request.data.get("code") or "")):
            return Response({"detail": "Неверный код."}, status=400)

        codes = generate_recovery_codes()
        profile.recovery_hashes = [_recovery_hash(code) for code in codes]
        profile.totp_enabled = True
        profile.save(
            update_fields=["totp_enabled", "recovery_hashes", "updated_at"]
        )
        return Response({"recovery_codes": codes})


class TwoFactorDisableView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "two_factor"
    def post(self, request):
        profile = profile_for(request.user)
        if not profile.totp_enabled:
            return Response({"detail": "2FA не включена."}, status=400)
        if not request.user.check_password(request.data.get("password") or ""):
            return Response({"detail": "Неверный пароль."}, status=400)

        code = str(request.data.get("code") or "")
        allowed = verify_totp(profile.totp_secret, code) or consume_recovery_code(
            profile, code
        )
        if not allowed:
            return Response({"detail": "Неверный код."}, status=400)

        profile.totp_enabled = False
        profile.totp_secret = ""
        profile.recovery_hashes = []
        profile.save(
            update_fields=[
                "totp_enabled",
                "totp_secret",
                "recovery_hashes",
                "updated_at",
            ]
        )
        return Response({"detail": "2FA отключена."})


class EmailTwoFactorView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "two_factor"

    def post(self, request):
        profile = profile_for(request.user)
        action = (request.data.get("action") or "").strip()
        if action == "enable":
            if profile.email_verified_at is None:
                return Response(
                    {"detail": "Сначала подтвердите e-mail."}, status=400
                )
            profile.email_2fa_enabled = True
            profile.save(update_fields=["email_2fa_enabled", "updated_at"])
            return Response({"email_2fa_enabled": True})
        if action == "disable":
            if not request.user.check_password(
                request.data.get("password") or ""
            ):
                return Response({"detail": "Неверный пароль."}, status=400)
            profile.email_2fa_enabled = False
            profile.save(update_fields=["email_2fa_enabled", "updated_at"])
            return Response({"email_2fa_enabled": False})
        return Response({"detail": "Неизвестное действие."}, status=400)


class GoogleStartView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def get(self, request):
        if not (
            settings.GOOGLE_WEB_CLIENT_ID and settings.GOOGLE_WEB_CLIENT_SECRET
        ):
            return Response(
                {"detail": "Вход через Google для сайта не настроен."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        state = sign_payload(
            {
                # next проверяем до подписи, чтобы в state не попал внешний
                # URL; на callback проверяем ещё раз (старые/подменённые state).
                "next": safe_next_url(request, request.GET.get("next"), default=""),
                "format": request.GET.get("format") or "",
            }
        )
        params = {
            "client_id": settings.GOOGLE_WEB_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "access_type": "online",
            "prompt": "select_account",
        }
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)
        if request.GET.get("format") == "json":
            return Response({"url": url})
        return HttpResponseRedirect(url)


class GoogleCallbackView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def get(self, request):
        if not (
            settings.GOOGLE_WEB_CLIENT_ID and settings.GOOGLE_WEB_CLIENT_SECRET
        ):
            return Response(
                {"detail": "Вход через Google для сайта не настроен."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        if request.GET.get("error"):
            return Response(
                {"detail": "Google вернул ошибку авторизации."}, status=400
            )
        state = unsign_payload(request.GET.get("state") or "", max_age=600)
        code = request.GET.get("code")
        if not state or not code:
            return Response({"detail": "Некорректный ответ Google."}, status=400)

        try:
            token_response = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.GOOGLE_WEB_CLIENT_ID,
                    "client_secret": settings.GOOGLE_WEB_CLIENT_SECRET,
                    "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                    "grant_type": "authorization_code",
                },
                timeout=10,
            )
            token_response.raise_for_status()
            access_token = token_response.json()["access_token"]
            info_response = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            info_response.raise_for_status()
            info = info_response.json()
        except Exception:  # noqa: BLE001 — внешний провайдер
            LOGGER.exception("Ошибка обмена кода Google")
            return Response(
                {"detail": "Не удалось проверить аккаунт Google."}, status=400
            )

        email = normalize_email(info.get("email"))
        if not email or not info.get("email_verified"):
            return Response(
                {"detail": "Google не подтвердил e-mail."}, status=400
            )

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User.objects.create_user(username=email, email=email)
            user.set_unusable_password()
            user.save(update_fields=["password"])
        profile = profile_for(user)
        if profile.email_verified_at is None:
            profile.email_verified_at = timezone.now()
            profile.save(update_fields=["email_verified_at", "updated_at"])

        django_login(request, user, backend="Catalog.auth.EmailBackend")
        if state.get("format") == "json":
            return Response(
                {"token": issue_token(user), "user": user_payload(user)}
            )
        destination = safe_next_url(request, state.get("next"), default="")
        if not destination or destination == "/":
            destination = reverse(
                "public_index", args=[profile.public_id]
            )
        return HttpResponseRedirect(destination)


class GoogleDesktopExchangeView(APIView):
    """Обмен loopback-кода Desktop-клиента на токен Tea Larder.

    Секрет Google остаётся на сервере; десктоп присылает только код и
    redirect_uri, который был использован в браузере.
    """

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET):
            return Response(
                {"detail": "Google для десктопа не настроен."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        code = (request.data.get("code") or "").strip()
        redirect_uri = (request.data.get("redirect_uri") or "").strip()
        parsed = urlparse(redirect_uri)
        if (
            not code
            or parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or not parsed.port
            or not (1024 <= parsed.port <= 65535)
        ):
            return Response(
                {"detail": "Некорректный код или redirect_uri."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            token_response = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
                timeout=10,
            )
            token_response.raise_for_status()
            access_token = token_response.json()["access_token"]
            info_response = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            info_response.raise_for_status()
            info = info_response.json()
        except Exception:  # noqa: BLE001 — внешний провайдер
            LOGGER.exception("Ошибка обмена loopback-кода Google")
            return Response(
                {"detail": "Не удалось проверить аккаунт Google."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = normalize_email(info.get("email"))
        if not email or not info.get("email_verified"):
            return Response(
                {"detail": "Google не подтвердил e-mail."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User.objects.create_user(username=email, email=email)
            user.set_unusable_password()
            user.save(update_fields=["password"])
        profile = profile_for(user)
        if profile.email_verified_at is None:
            profile.email_verified_at = timezone.now()
            profile.save(update_fields=["email_verified_at", "updated_at"])

        return Response(
            {"token": issue_token(user, name="desktop-google"), "user": user_payload(user)}
        )


class ImportLocalTeaView(APIView):
    """Приём сорта из онлайн-аккаунта в локальную базу.

    Доступен только в локальном режиме, только с loopback и только
    аутентифицированному пользователю: это перенос на машину пользователя,
    а не публичный импорт. Без IsAuthenticated анонимный запрос к локальному
    порту (в том числе через reverse-proxy) мог создавать записи и файлы.
    """

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "import_local"

    def post(self, request):
        if settings.DEPLOYMENT_MODE != "local" or not is_direct_loopback(request):
            return Response(
                {"detail": "Локальный импорт доступен только на этой машине."},
                status=status.HTTP_403_FORBIDDEN,
            )
        data = request.data.copy()
        data.pop("photo", None)
        serializer = TeaImportSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        values = dict(serializer.validated_data)
        source_key = values.pop("source_key")
        # Ключ — общий идентификатор записи в локальной базе и на сервере.
        # Не ограничиваем поиск owner__isnull: в локальном режиме сорта часто
        # принадлежат локальному пользователю, и старая проверка создавала
        # второй экземпляр при переносе с сервера (issue #40).
        tea = Tea.objects.filter(source_key=source_key).order_by("id").first()
        created = tea is None
        if tea is None:
            # Копия могла появиться до стабильных ключей: узнаём её по
            # содержимому и закрепляем за ней текущий source_key.
            tea = find_duplicate(Tea.objects.all(), values)
            if tea is not None:
                if tea.source_key != source_key:
                    tea.source_key = source_key
                    tea.save(update_fields=["source_key"])
                created = False
            else:
                tea = Tea.objects.create(
                    owner=None, source_key=source_key, **values
                )
        created_images = 0
        if created:
            photo = request.FILES.get("photo")
            if photo:
                try:
                    validate_image_upload(photo)
                except ValidationError:
                    pass
                else:
                    tea.photo = photo
                    tea.save(update_fields=["photo"])
            for upload in request.FILES.getlist("images"):
                try:
                    validate_image_upload(upload)
                    ensure_gallery_capacity(tea)
                except ValidationError:
                    continue
                TeaImage.objects.create(tea=tea, image=upload)
                created_images += 1
        return Response(
            {
                "id": tea.pk,
                "created": created,
                "images": created_images,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ImportTeaView(APIView):
    """Импорт одного сорта из локальной базы. Идемпотентен по source_key."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "import"

    def post(self, request):
        from .views import _reject_demo_write

        _reject_demo_write(request.user)
        serializer = TeaImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        source_key = data.pop("source_key")
        tea = Tea.objects.filter(
            owner=request.user, source_key=source_key
        ).first()
        created = tea is None
        if tea is None:
            # Старые переносы могли создать копию с другим ключом. Не
            # добавляем ещё одну: узнаём её по содержимому и закрепляем
            # за ней актуальный source_key.
            tea = find_duplicate(Tea.objects.filter(owner=request.user), data)
            if tea is not None:
                if tea.source_key != source_key:
                    tea.source_key = source_key
                    tea.save(update_fields=["source_key"])
                created = False
            else:
                tea = Tea.objects.create(
                    owner=request.user,
                    source_key=source_key,
                    **data,
                )
        return Response(
            {"id": tea.pk, "created": created},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ImportImageView(APIView):
    """Добавить изображение галереи к уже импортированному сорту."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "import"

    def post(self, request, pk):
        from .views import _reject_demo_write

        _reject_demo_write(request.user)
        tea = get_object_or_404(Tea, pk=pk, owner=request.user)
        upload = request.FILES.get("image")
        if upload is None:
            return Response(
                {"image": ["Файл не передан."]}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            validate_image_upload(upload)
            ensure_gallery_capacity(tea)
        except ValidationError as exc:
            return Response(
                {"image": exc.messages},
                status=status.HTTP_400_BAD_REQUEST,
            )
        image = TeaImage.objects.create(tea=tea, image=upload)
        return Response(
            {"id": image.pk}, status=status.HTTP_201_CREATED
        )
