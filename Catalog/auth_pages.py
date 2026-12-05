"""Веб-страницы входа, регистрации и кабинета (этап 7)."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login as django_login,
    logout as django_logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .auth import (
    check_password_reset_token,
    clear_login_failures,
    code_resend_too_soon,
    consume_recovery_code,
    generate_recovery_codes,
    generate_totp_secret,
    issue_email_code,
    login_throttled,
    normalize_email,
    note_login_failure,
    password_reset_token,
    profile_for,
    sign_payload,
    totp_uri,
    unsign_payload,
    verify_email_code,
    verify_totp,
)
from .auth_forms import (
    AccountForm,
    EmailTwoFactorForm,
    LoginForm,
    PasswordForm,
    RegisterForm,
    TwoFactorConfirmForm,
    TwoFactorDisableForm,
    TwoFactorLoginForm,
    VerifyForm,
)
from .models import Profile
from .net import client_ip
from .qr import qr_data_uri

User = get_user_model()


def _safe_next(request, default: str = "/") -> str:
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return default


def _profile_page_url() -> str:
    return reverse("account")


def _showcase_url(user) -> str:
    return reverse("public_index", args=[profile_for(user).public_id])


def _after_login_url(user, next_url: str) -> str:
    if next_url in ("", "/"):
        return _showcase_url(user)
    return next_url


def login_view(request):
    if request.user.is_authenticated:
        return redirect(_showcase_url(request.user))

    form = LoginForm(request.POST or None)
    two_factor_form = None
    email_code_sent = False
    next_url = _safe_next(request)

    if request.method == "POST" and request.POST.get("challenge"):
        two_factor_form = TwoFactorLoginForm(request.POST)
        if two_factor_form.is_valid():
            payload = unsign_payload(
                two_factor_form.cleaned_data["challenge"], max_age=300
            )
            user = None
            if payload and payload.get("purpose") == "2fa":
                user = User.objects.filter(pk=payload.get("uid")).first()
            if user is None:
                two_factor_form.add_error(None, "Сессия входа устарела.")
            else:
                profile = profile_for(user)
                code = two_factor_form.cleaned_data["code"]
                throttle_key = f"web-2fa:{user.pk}:{client_ip(request)}"
                if login_throttled(throttle_key):
                    two_factor_form.add_error(
                        None, "Слишком много попыток. Подождите минуту."
                    )
                else:
                    matched = verify_totp(
                        profile.totp_secret, code
                    ) or consume_recovery_code(profile, code)
                    email_record = None
                    if not matched and profile.email_2fa_enabled:
                        email_record = verify_email_code(user.email, "2fa", code)
                        matched = email_record is not None
                    if matched:
                        clear_login_failures(throttle_key)
                        if email_record is not None:
                            email_record.delete()
                        django_login(
                            request, user, backend="Catalog.auth.EmailBackend"
                        )
                        return redirect(_after_login_url(user, next_url))
                    note_login_failure(throttle_key)
                    two_factor_form.add_error(None, "Неверный код.")
    elif request.method == "POST":
        if form.is_valid():
            email = normalize_email(form.cleaned_data["email"])
            throttle_key = f"web:{client_ip(request)}:{email}"
            if login_throttled(throttle_key):
                form.add_error(
                    None, "Слишком много попыток. Подождите минуту."
                )
            else:
                user = authenticate(
                    request, username=email, password=form.cleaned_data["password"]
                )
                if user is None:
                    note_login_failure(throttle_key)
                    form.add_error(None, "Неверный e-mail или пароль.")
                else:
                    clear_login_failures(throttle_key)
                    profile = profile_for(user)
                    if (
                        profile.email_verified_at is None
                        and not user.is_superuser
                    ):
                        if not code_resend_too_soon(user.email, "verify"):
                            issue_email_code(user.email, "verify", user=user)
                        messages.info(
                            request,
                            "Сначала подтвердите e-mail. Мы отправили код на почту.",
                        )
                        return redirect(
                            f"{reverse('account-verify')}?email={user.email}"
                        )
                    if profile.totp_enabled or profile.email_2fa_enabled:
                        if profile.email_2fa_enabled and not code_resend_too_soon(
                            user.email, "2fa"
                        ):
                            issue_email_code(user.email, "2fa", user=user)
                            email_code_sent = True
                        two_factor_form = TwoFactorLoginForm(
                            initial={
                                "challenge": sign_payload(
                                    {"uid": user.pk, "purpose": "2fa"}
                                )
                            }
                        )
                    else:
                        django_login(
                            request, user, backend="Catalog.auth.EmailBackend"
                        )
                        return redirect(_after_login_url(user, next_url))

    return render(
        request,
        "accounts/login.html",
        {
            "form": form,
            "two_factor_form": two_factor_form,
            "email_code_sent": email_code_sent,
            "next": next_url,
            "google_enabled": bool(
                settings.GOOGLE_WEB_CLIENT_ID
                and settings.GOOGLE_WEB_CLIENT_SECRET
            ),
        },
    )


def register_view(request):
    if request.user.is_authenticated:
        return redirect(_profile_page_url())

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        user = User.objects.create_user(
            username=email,
            email=email,
            password=form.cleaned_data["password1"],
        )
        profile = profile_for(user)
        display_name = form.cleaned_data["display_name"].strip()
        if not display_name:
            display_name = email.split("@", 1)[0][:80]
        profile.display_name = display_name
        profile.save(update_fields=["display_name", "updated_at"])
        issue_email_code(email, "verify", user=user)
        messages.info(
            request,
            "Аккаунт создан. Подтвердите почту кодом из письма.",
        )
        return redirect(f"{reverse('account-verify')}?email={email}")

    return render(
        request,
        "accounts/register.html",
        {
            "form": form,
            "google_enabled": bool(
                settings.GOOGLE_WEB_CLIENT_ID
                and settings.GOOGLE_WEB_CLIENT_SECRET
            ),
        },
    )


@require_POST
def logout_view(request):
    django_logout(request)
    messages.info(request, "Вы вышли из аккаунта.")
    return redirect(reverse("index"))


def verify_view(request):
    initial_email = normalize_email(request.GET.get("email"))
    form = VerifyForm(
        request.POST or None,
        initial={"email": initial_email, "purpose": "verify"},
    )
    if request.method == "POST" and request.POST.get("resend"):
        email = normalize_email(request.POST.get("email"))
        user = User.objects.filter(email__iexact=email).first()
        if user is not None and not code_resend_too_soon(email, "verify"):
            issue_email_code(email, "verify", user=user)
            messages.success(request, "Код отправлен повторно.")
        elif user is not None:
            messages.warning(request, "Код уже отправлен. Подождите минуту.")
    elif request.method == "POST" and form.is_valid():
        email = normalize_email(form.cleaned_data["email"])
        record = verify_email_code(
            email, "verify", form.cleaned_data["code"]
        )
        if record is None:
            form.add_error("code", "Код неверен или истёк.")
        else:
            user = record.user or User.objects.filter(email__iexact=email).first()
            if user is not None:
                profile = profile_for(user)
                profile.email_verified_at = timezone.now()
                profile.save(
                    update_fields=["email_verified_at", "updated_at"]
                )
            record.delete()
            messages.success(request, "Почта подтверждена.")
            django_login(
                request, user, backend="Catalog.auth.EmailBackend"
            )
            return redirect(_after_login_url(user, ""))

    return render(
        request,
        "accounts/verify.html",
        {"form": form, "email": initial_email},
    )


@login_required
def account_view(request):
    profile = profile_for(request.user)
    form = AccountForm(
        request.POST or None,
        initial={
            "display_name": profile.display_name,
            "public_id": profile.public_id,
            "showcase_enabled": profile.showcase_enabled,
        },
    )
    if request.method == "POST" and form.is_valid():
        profile.display_name = form.cleaned_data["display_name"]
        profile.public_id = form.cleaned_data["public_id"].strip().lower()
        profile.showcase_enabled = form.cleaned_data["showcase_enabled"]
        try:
            profile.full_clean()
        except Exception as exc:  # ValidationError
            messages.error(request, "Проверьте публичный ID: он занят или недопустим.")
        else:
            profile.save()
            messages.success(request, "Настройки сохранены.")
            return redirect(_profile_page_url())

    link = f"{settings.SITE_URL}/u/{profile.public_id}/"
    return render(
        request,
        "accounts/account.html",
        {
            "profile": profile,
            "form": form,
            "public_link": link,
        },
    )


@login_required
def password_view(request):
    form = PasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        current = form.cleaned_data.get("current_password") or ""
        if request.user.has_usable_password() and not request.user.check_password(current):
            form.add_error("current_password", "Неверный текущий пароль.")
        else:
            request.user.set_password(form.cleaned_data["new_password1"])
            request.user.save(update_fields=["password"])
            update_session_auth_hash(request, request.user)
            messages.success(request, "Пароль сохранён.")
            return redirect("account")
    return render(
        request,
        "accounts/password.html",
        {
            "form": form,
            "has_password": request.user.has_usable_password(),
        },
    )


@login_required
def two_factor_view(request):
    profile = profile_for(request.user)
    confirm_form = TwoFactorConfirmForm(request.POST or None)
    disable_form = TwoFactorDisableForm(request.POST or None)
    email_form = EmailTwoFactorForm(request.POST or None)
    recovery_codes = None

    if request.method == "POST" and "email_2fa_enable" in request.POST:
        if profile.email_verified_at is None:
            messages.error(request, "Сначала подтвердите e-mail.")
        else:
            profile.email_2fa_enabled = True
            profile.save(update_fields=["email_2fa_enabled", "updated_at"])
            messages.success(request, "2FA по почте включена.")
            return redirect(reverse("account-2fa"))
    elif request.method == "POST" and "email_2fa_disable" in request.POST:
        if email_form.is_valid():
            if not request.user.check_password(email_form.cleaned_data["password"]):
                email_form.add_error("password", "Неверный пароль.")
            else:
                profile.email_2fa_enabled = False
                profile.save(
                    update_fields=["email_2fa_enabled", "updated_at"]
                )
                messages.success(request, "2FA по почте отключена.")
                return redirect(reverse("account-2fa"))

    if not profile.totp_enabled:
        if not profile.totp_secret:
            profile.totp_secret = generate_totp_secret()
            profile.save(update_fields=["totp_secret", "updated_at"])
        if request.method == "POST" and confirm_form.is_valid():
            if verify_totp(
                profile.totp_secret, confirm_form.cleaned_data["code"]
            ):
                codes = generate_recovery_codes()
                from .auth import _recovery_hash

                profile.recovery_hashes = [_recovery_hash(code) for code in codes]
                profile.totp_enabled = True
                profile.save(
                    update_fields=[
                        "totp_enabled",
                        "recovery_hashes",
                        "updated_at",
                    ]
                )
                recovery_codes = codes
                messages.success(request, "Двойная аутентификация включена.")
            else:
                confirm_form.add_error(None, "Неверный код.")
    else:
        if request.method == "POST" and "disable" in request.POST and disable_form.is_valid():
            if not request.user.check_password(disable_form.cleaned_data["password"]):
                disable_form.add_error("password", "Неверный пароль.")
            else:
                code = disable_form.cleaned_data["code"]
                if verify_totp(profile.totp_secret, code) or consume_recovery_code(
                    profile, code
                ):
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
                    messages.success(request, "Двойная аутентификация отключена.")
                    return redirect(reverse("account"))
                disable_form.add_error("code", "Неверный код.")

    uri = (
        totp_uri(profile.totp_secret, request.user.email or request.user.username)
        if not profile.totp_enabled
        else ""
    )
    return render(
        request,
        "accounts/two_factor.html",
        {
            "profile": profile,
            "confirm_form": confirm_form,
            "disable_form": disable_form,
            "email_form": email_form,
            "secret": profile.totp_secret if not profile.totp_enabled else "",
            "uri": uri,
            "qr": qr_data_uri(uri) if uri else "",
            "recovery_codes": recovery_codes,
        },
    )


@login_required
def password_reset_request_view(request):
    """Запрос кода сброса из кабинета (без отдельной страницы)."""
    if request.method == "POST":
        email = normalize_email(request.user.email)
        if not code_resend_too_soon(email, "reset"):
            issue_email_code(email, "reset", user=request.user)
            messages.success(request, "Код для сброса пароля отправлен.")
        else:
            messages.warning(request, "Код уже отправлен. Подождите минуту.")
    return redirect(reverse("account"))
