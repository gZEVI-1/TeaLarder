"""Маршруты API аккаунтов (подключаются под /api/)."""

from django.urls import path

from . import auth_api

urlpatterns = [
    path("meta/", auth_api.MetaView.as_view(), name="api-meta"),
    path("auth/register/", auth_api.RegisterView.as_view(), name="api-register"),
    path("auth/login/", auth_api.LoginView.as_view(), name="api-login"),
    path("auth/login/2fa/", auth_api.Login2FAView.as_view(), name="api-login-2fa"),
    path("auth/logout/", auth_api.LogoutView.as_view(), name="api-logout"),
    path("auth/me/", auth_api.MeView.as_view(), name="api-me"),
    path(
        "auth/email-code/",
        auth_api.EmailCodeRequestView.as_view(),
        name="api-email-code",
    ),
    path(
        "auth/email-code/verify/",
        auth_api.EmailCodeVerifyView.as_view(),
        name="api-email-code-verify",
    ),
    path(
        "auth/password-reset/confirm/",
        auth_api.PasswordResetConfirmView.as_view(),
        name="api-password-reset-confirm",
    ),
    path(
        "auth/password/set/",
        auth_api.PasswordSetView.as_view(),
        name="api-password-set",
    ),
    path(
        "auth/2fa/setup/",
        auth_api.TwoFactorSetupView.as_view(),
        name="api-2fa-setup",
    ),
    path(
        "auth/2fa/confirm/",
        auth_api.TwoFactorConfirmView.as_view(),
        name="api-2fa-confirm",
    ),
    path(
        "auth/2fa/disable/",
        auth_api.TwoFactorDisableView.as_view(),
        name="api-2fa-disable",
    ),
    path(
        "auth/2fa/email/",
        auth_api.EmailTwoFactorView.as_view(),
        name="api-2fa-email",
    ),
    path(
        "auth/google/",
        auth_api.GoogleStartView.as_view(),
        name="api-google-start",
    ),
    path(
        "auth/google/callback/",
        auth_api.GoogleCallbackView.as_view(),
        name="api-google-callback",
    ),
    path(
        "auth/google/desktop/",
        auth_api.GoogleDesktopExchangeView.as_view(),
        name="api-google-desktop",
    ),
    path(
        "import/teas/",
        auth_api.ImportTeaView.as_view(),
        name="api-import-tea",
    ),
    path(
        "import/local/teas/",
        auth_api.ImportLocalTeaView.as_view(),
        name="api-import-local-tea",
    ),
    path(
        "import/teas/<int:pk>/images/",
        auth_api.ImportImageView.as_view(),
        name="api-import-image",
    ),
]
