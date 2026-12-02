"""Веб-страницы входа, регистрации и кабинета (этап 7)."""

import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings

from Catalog.auth import totp_now
from Catalog.models import Profile

User = get_user_model()

MAILERS_TEST = {
    "default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"},
}


def code_from_mail() -> str:
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


@override_settings(MAILERS=MAILERS_TEST)
class WebAuthTests(TestCase):
    def setUp(self):
        mail.outbox.clear()

    def register(self, email="owner@example.com", password="StrongPass123!"):
        return self.client.post(
            "/accounts/register/",
            {
                "email": email,
                "display_name": "Владелец",
                "password1": password,
                "password2": password,
            },
        )

    def test_login_and_register_pages_open(self):
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        self.assertEqual(self.client.get("/accounts/register/").status_code, 200)

    def test_register_logs_in_and_sends_code(self):
        response = self.register()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.filter(email="owner@example.com").exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.client.get("/accounts/").status_code, 200)

    def test_verify_marks_email(self):
        self.register()
        email = User.objects.get(email="owner@example.com").email
        code = code_from_mail()
        response = self.client.post(
            "/accounts/verify/",
            {"email": email, "purpose": "verify", "code": code},
        )
        self.assertEqual(response.status_code, 302)
        profile = Profile.objects.get(user__email=email)
        self.assertIsNotNone(profile.email_verified_at)

    def test_login_and_logout(self):
        self.register()
        self.client.post("/accounts/logout/")
        self.assertEqual(self.client.get("/accounts/").status_code, 302)

        response = self.client.post(
            "/accounts/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/u/"))
        self.assertEqual(self.client.get("/accounts/").status_code, 200)

    def test_account_updates_public_id_and_showcase(self):
        self.register()
        response = self.client.post(
            "/accounts/",
            {
                "display_name": "Новое имя",
                "public_id": "MyNick",
                "showcase_enabled": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        profile = Profile.objects.get(user__email="owner@example.com")
        self.assertEqual(profile.public_id, "mynick")
        self.assertTrue(profile.showcase_enabled)
        self.assertEqual(profile.display_name, "Новое имя")

    def test_2fa_page_shows_secret_and_enables(self):
        self.register()
        page = self.client.get("/accounts/2fa/")
        self.assertEqual(page.status_code, 200)
        secret = page.context["secret"]
        self.assertTrue(secret)
        self.assertTrue(page.context["qr"].startswith("data:image/png;base64,"))

        response = self.client.post(
            "/accounts/2fa/", {"code": totp_now(secret)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            Profile.objects.get(user__email="owner@example.com").totp_enabled
        )
        self.assertEqual(len(response.context["recovery_codes"]), 10)

    def test_login_with_2fa_requires_code(self):
        self.register()
        page = self.client.get("/accounts/2fa/")
        secret = page.context["secret"]
        self.client.post("/accounts/2fa/", {"code": totp_now(secret)})
        self.client.post("/accounts/logout/")

        first = self.client.post(
            "/accounts/login/",
            {"email": "owner@example.com", "password": "StrongPass123!"},
        )
        self.assertEqual(first.status_code, 200)
        self.assertIsNotNone(first.context["two_factor_form"])
        challenge = first.context["two_factor_form"]["challenge"].value()

        second = self.client.post(
            "/accounts/login/",
            {"challenge": challenge, "code": totp_now(secret)},
        )
        self.assertEqual(second.status_code, 302)

    def test_public_page_hides_account_nav(self):
        owner = User.objects.create_user(
            username="owner", email="owner@example.com", password="secret"
        )
        owner.profile.showcase_enabled = True
        owner.profile.save(update_fields=["showcase_enabled"])
        response = self.client.get(f"/u/{owner.profile.public_id}/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Аккаунт")
