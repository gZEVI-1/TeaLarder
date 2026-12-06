"""Тесты аутентификации, токенов и 2FA (этап 7.2)."""

import re
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from Catalog.auth import (
    _hotp,
    generate_recovery_codes,
    sign_payload,
    totp_now,
    totp_uri,
    unsign_payload,
)

User = get_user_model()

MAILERS_TEST = {
    "default": {
        "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
    },
}


def code_from_last_mail() -> str:
    body = mail.outbox[-1].body
    match = re.search(r"\b(\d{6})\b", body)
    assert match, body
    return match.group(1)


@override_settings(MAILERS=MAILERS_TEST)
class AuthApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def register(
        self, email="owner@example.com", password="StrongPass123!", verify=True
    ):
        response = self.client.post(
            "/api/auth/register/",
            {"email": email, "password": password, "display_name": "Владелец"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        data = response.data
        if not verify:
            return data
        code = code_from_last_mail()
        verified = self.client.post(
            "/api/auth/email-code/verify/",
            {"email": email, "purpose": "verify", "code": code},
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.data)
        return {**data, **verified.data}

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")

    def test_meta_reports_mode_and_registration(self):
        response = self.client.get("/api/meta/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("mode", response.data)
        self.assertTrue(response.data["registration_open"])

    def test_register_login_and_me(self):
        data = self.register(verify=False)
        self.assertNotIn("token", data)
        self.assertTrue(data["verification_sent"])
        self.assertEqual(data["user"]["email"], "owner@example.com")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("код", mail.outbox[0].body.lower())

        verified = self.client.post(
            "/api/auth/email-code/verify/",
            {
                "email": "owner@example.com",
                "purpose": "verify",
                "code": code_from_last_mail(),
            },
            format="json",
        )
        self.assertEqual(verified.status_code, 200, verified.data)
        self.assertIn("token", verified.data)

        self.auth(verified.data["token"])
        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.data["user"]["display_name"], "Владелец")
        self.assertTrue(me.data["user"]["email_verified"])

        logout = self.client.post("/api/auth/logout/")
        self.assertEqual(logout.status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_register_rejects_duplicate_email_case_insensitive(self):
        self.register()
        response = self.client.post(
            "/api/auth/register/",
            {"email": "OWNER@example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.data)

    def test_register_rejects_weak_password(self):
        response = self.client.post(
            "/api/auth/register/",
            {"email": "weak@example.com", "password": "123"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_login_with_wrong_password_is_throttled(self):
        self.register()
        for _ in range(5):
            response = self.client.post(
                "/api/auth/login/",
                {"email": "owner@example.com", "password": "wrong-password"},
                format="json",
            )
            self.assertEqual(response.status_code, 400)
        blocked = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "wrong-password"},
            format="json",
        )
        self.assertEqual(blocked.status_code, 429)

    def test_login_by_email_is_case_insensitive(self):
        self.register()
        response = self.client.post(
            "/api/auth/login/",
            {"email": "Owner@Example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.data)

    def test_email_verification_marks_profile(self):
        data = self.register(verify=False)
        self.assertNotIn("token", data)
        code = code_from_last_mail()
        response = self.client.post(
            "/api/auth/email-code/verify/",
            {
                "email": "owner@example.com",
                "purpose": "verify",
                "code": code,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["verified"])
        self.assertIsNotNone(User.objects.get(email="owner@example.com").profile.email_verified_at)
        self.assertIn("token", response.data)

    def test_unverified_login_requires_email_verification(self):
        self.register(verify=False)
        response = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["email_verification_required"])
        self.assertNotIn("token", response.data)

    def test_email_code_wrong_value_and_attempts(self):
        self.register(verify=False)
        for _ in range(5):
            response = self.client.post(
                "/api/auth/email-code/verify/",
                {
                    "email": "owner@example.com",
                    "purpose": "verify",
                    "code": "000000",
                },
                format="json",
            )
            self.assertEqual(response.status_code, 400)
        # Даже верный код после исчерпания попыток не принимается.
        response = self.client.post(
            "/api/auth/email-code/verify/",
            {
                "email": "owner@example.com",
                "purpose": "verify",
                "code": code_from_last_mail(),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_email_code_resend_is_throttled(self):
        self.register(verify=False)
        response = self.client.post(
            "/api/auth/email-code/",
            {"email": "owner@example.com", "purpose": "verify"},
            format="json",
        )
        self.assertEqual(response.status_code, 429)

    def test_password_reset_flow(self):
        self.register()
        reset_request = self.client.post(
            "/api/auth/email-code/",
            {"email": "owner@example.com", "purpose": "reset"},
            format="json",
        )
        self.assertEqual(reset_request.status_code, 200)
        code = code_from_last_mail()
        verified = self.client.post(
            "/api/auth/email-code/verify/",
            {
                "email": "owner@example.com",
                "purpose": "reset",
                "code": code,
            },
            format="json",
        )
        self.assertEqual(verified.status_code, 200)
        self.assertIn("reset_token", verified.data)

        confirmed = self.client.post(
            "/api/auth/password-reset/confirm/",
            {
                "reset_token": verified.data["reset_token"],
                "password": "AnotherPass456!",
            },
            format="json",
        )
        self.assertEqual(confirmed.status_code, 200)

        login = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "AnotherPass456!"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)

    def test_profile_public_id_can_be_changed_and_conflicts_are_rejected(self):
        first = self.register("first@example.com")
        second = self.register("second@example.com")

        self.auth(first["token"])
        response = self.client.patch(
            "/api/auth/me/", {"public_id": "MyNick"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["public_id"], "mynick")

        response = self.client.patch(
            "/api/auth/me/", {"public_id": "admin"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

        self.auth(second["token"])
        response = self.client.patch(
            "/api/auth/me/", {"public_id": "mynick"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_2fa_setup_confirm_and_login(self):
        data = self.register()
        token = data["token"]
        self.auth(token)

        setup = self.client.post("/api/auth/2fa/setup/")
        self.assertEqual(setup.status_code, 200)
        secret = setup.data["secret"]
        self.assertTrue(setup.data["uri"].startswith("otpauth://totp/"))
        self.assertTrue(setup.data["qr"].startswith("data:image/png;base64,"))

        confirm = self.client.post(
            "/api/auth/2fa/confirm/",
            {"code": totp_now(secret)},
            format="json",
        )
        self.assertEqual(confirm.status_code, 200)
        recovery = confirm.data["recovery_codes"]
        self.assertEqual(len(recovery), 10)

        login = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.data["two_factor_required"])
        self.assertNotIn("token", login.data)

        second = self.client.post(
            "/api/auth/login/2fa/",
            {
                "challenge": login.data["challenge"],
                "code": totp_now(secret),
            },
            format="json",
        )
        self.assertEqual(second.status_code, 200)
        self.assertIn("token", second.data)

    def test_2fa_recovery_code_and_disable(self):
        data = self.register()
        self.auth(data["token"])
        setup = self.client.post("/api/auth/2fa/setup/")
        secret = setup.data["secret"]
        confirm = self.client.post(
            "/api/auth/2fa/confirm/", {"code": totp_now(secret)}, format="json"
        )
        recovery_code = confirm.data["recovery_codes"][0]

        self.client.credentials()
        login = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
            format="json",
        )
        second = self.client.post(
            "/api/auth/login/2fa/",
            {"challenge": login.data["challenge"], "code": recovery_code},
            format="json",
        )
        self.assertEqual(second.status_code, 200)

        self.auth(second.data["token"])
        disable = self.client.post(
            "/api/auth/2fa/disable/",
            {"password": "StrongPass123!", "code": totp_now(secret)},
            format="json",
        )
        self.assertEqual(disable.status_code, 200)
        self.assertFalse(User.objects.get(email="owner@example.com").profile.totp_enabled)

    def test_email_2fa_enable_and_login(self):
        data = self.register()
        self.auth(data["token"])
        enabled = self.client.post(
            "/api/auth/2fa/email/",
            {"action": "enable"},
            format="json",
        )
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue(enabled.data["email_2fa_enabled"])
        self.client.credentials()

        login = self.client.post(
            "/api/auth/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        self.assertTrue(login.data["two_factor_required"])
        self.assertTrue(login.data["email_2fa"])
        self.assertNotIn("token", login.data)

        verified = self.client.post(
            "/api/auth/login/2fa/",
            {"challenge": login.data["challenge"], "code": code_from_last_mail()},
            format="json",
        )
        self.assertEqual(verified.status_code, 200)
        self.assertIn("token", verified.data)

        self.auth(verified.data["token"])
        disabled = self.client.post(
            "/api/auth/2fa/email/",
            {"action": "disable", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse(
            User.objects.get(email="owner@example.com").profile.email_2fa_enabled
        )

    def test_google_login_is_disabled_without_credentials(self):
        response = self.client.get("/api/auth/google/")
        self.assertEqual(response.status_code, 503)

    @override_settings(
        GOOGLE_WEB_CLIENT_ID="test-web-client",
        GOOGLE_WEB_CLIENT_SECRET="test-web-secret",
        GOOGLE_REDIRECT_URI="http://testserver/accounts/google/callback/",
    )
    def test_google_callback_creates_and_logs_in_user(self):
        start = self.client.get("/api/auth/google/?format=json")
        self.assertEqual(start.status_code, 200)
        state = parse_qs(urlparse(start.data["url"]).query)["state"][0]

        token_response = Mock()
        token_response.raise_for_status = Mock()
        token_response.json = Mock(return_value={"access_token": "access"})
        info_response = Mock()
        info_response.raise_for_status = Mock()
        info_response.json = Mock(
            return_value={
                "email": "google@example.com",
                "email_verified": True,
                "name": "Google User",
            }
        )

        with patch(
            "Catalog.auth_api.requests.post", return_value=token_response
        ), patch("Catalog.auth_api.requests.get", return_value=info_response):
            callback = self.client.get(
                "/api/auth/google/callback/",
                {"code": "abc", "state": state},
            )

        self.assertEqual(callback.status_code, 200)
        self.assertIn("token", callback.data)
        user = User.objects.get(email="google@example.com")
        self.assertIsNotNone(user.profile.email_verified_at)
        self.assertFalse(user.has_usable_password())

    @override_settings(
        GOOGLE_WEB_CLIENT_ID="test-web-client",
        GOOGLE_WEB_CLIENT_SECRET="test-web-secret",
        GOOGLE_REDIRECT_URI="http://testserver/accounts/google/callback/",
    )
    def test_google_start_sanitizes_external_next(self):
        start = self.client.get(
            "/api/auth/google/",
            {"format": "json", "next": "https://evil.example/phish"},
        )
        self.assertEqual(start.status_code, 200)
        state = parse_qs(urlparse(start.data["url"]).query)["state"][0]
        payload = unsign_payload(state)
        self.assertEqual(payload["next"], "")

    @override_settings(
        GOOGLE_WEB_CLIENT_ID="test-web-client",
        GOOGLE_WEB_CLIENT_SECRET="test-web-secret",
        GOOGLE_REDIRECT_URI="http://testserver/accounts/google/callback/",
    )
    def test_google_callback_rejects_external_next(self):
        token_response = Mock()
        token_response.raise_for_status = Mock()
        token_response.json = Mock(return_value={"access_token": "access"})
        info_response = Mock()
        info_response.raise_for_status = Mock()
        info_response.json = Mock(
            return_value={
                "email": "redirect@example.com",
                "email_verified": True,
            }
        )
        # Подписанный state со старым/вредоносным next: callback обязан
        # повторно проверить адрес и увести на витрину, а не на evil.example.
        state = sign_payload({"next": "https://evil.example/phish", "format": ""})

        with patch(
            "Catalog.auth_api.requests.post", return_value=token_response
        ), patch("Catalog.auth_api.requests.get", return_value=info_response):
            response = self.client.get(
                "/api/auth/google/callback/",
                {"code": "abc", "state": state},
            )

        self.assertEqual(response.status_code, 302)
        self.assertNotIn("evil.example", response["Location"])
        self.assertTrue(response["Location"].startswith("/u/"))

    def test_totp_uses_sha256(self):
        # RFC 6238, SHA-256, T=59 (counter=1), secret «12345678901234567890».
        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(_hotp(secret, 1), "247374")
        uri = totp_uri(secret, "owner@example.com")
        self.assertIn("algorithm=SHA256", uri)
        self.assertNotIn("algorithm=SHA1", uri)

    def test_google_callback_rejects_unverified_email(self):
        token_response = Mock()
        token_response.raise_for_status = Mock()
        token_response.json = Mock(return_value={"access_token": "access"})
        info_response = Mock()
        info_response.raise_for_status = Mock()
        info_response.json = Mock(
            return_value={"email": "bad@example.com", "email_verified": False}
        )
        state = sign_payload({"next": "/", "format": "json"})

        with override_settings(
            GOOGLE_WEB_CLIENT_ID="test-web-client",
            GOOGLE_WEB_CLIENT_SECRET="test-web-secret",
            GOOGLE_REDIRECT_URI="http://testserver/accounts/google/callback/",
        ), patch(
            "Catalog.auth_api.requests.post", return_value=token_response
        ), patch("Catalog.auth_api.requests.get", return_value=info_response):
            response = self.client.get(
                "/api/auth/google/callback/",
                {"code": "abc", "state": state},
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.data)

    @override_settings(
        GOOGLE_CLIENT_ID="desktop-client",
        GOOGLE_CLIENT_SECRET="desktop-secret",
    )
    def test_google_desktop_exchange_returns_token(self):
        token_response = Mock()
        token_response.raise_for_status = Mock()
        token_response.json = Mock(return_value={"access_token": "access"})
        info_response = Mock()
        info_response.raise_for_status = Mock()
        info_response.json = Mock(
            return_value={
                "email": "desktop-google@example.com",
                "email_verified": True,
            }
        )

        with patch(
            "Catalog.auth_api.requests.post", return_value=token_response
        ), patch("Catalog.auth_api.requests.get", return_value=info_response):
            response = self.client.post(
                "/api/auth/google/desktop/",
                {
                    "code": "abc",
                    "redirect_uri": "http://127.0.0.1:49152/",
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.data)
        user = User.objects.get(email="desktop-google@example.com")
        self.assertIsNotNone(user.profile.email_verified_at)

    @override_settings(
        GOOGLE_CLIENT_ID="desktop-client",
        GOOGLE_CLIENT_SECRET="desktop-secret",
    )
    def test_google_desktop_exchange_rejects_bad_redirect(self):
        response = self.client.post(
            "/api/auth/google/desktop/",
            {"code": "abc", "redirect_uri": "https://evil.example/"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_invalid_token_is_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Token tl_invalid")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_google_user_can_set_password_and_login(self):
        user = User.objects.create_user(
            username="google-only@example.com",
            email="google-only@example.com",
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
        user.profile.email_verified_at = timezone.now()
        user.profile.save(update_fields=["email_verified_at"])
        self.client.force_authenticate(user)

        response = self.client.post(
            "/api/auth/password/set/",
            {"new_password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)

        self.client.force_authenticate(None)
        login = self.client.post(
            "/api/auth/login/",
            {"email": "google-only@example.com", "password": "StrongPass123!"},
            format="json",
        )
        self.assertEqual(login.status_code, 200)
        self.assertIn("token", login.data)
