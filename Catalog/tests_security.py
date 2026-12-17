"""Регрессионные тесты по отчёту о безопасности.

Покрывают не только «счастливые» сценарии, но и настройки, которые легко
потерять при рефакторинге: проверку TLS, безопасный next, proxy-aware IP,
лимиты загрузок и хранение локальных секретов.
"""

import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import skipIf
from unittest.mock import Mock, patch

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from PIL import Image
from rest_framework.test import APITestCase

import Catalog.auth as auth
from Catalog.net import client_ip, is_direct_loopback, is_loopback
from Catalog.redirects import safe_next_url
from Catalog.uploads import upload_allowed, validate_image_upload
from shared.private_files import ensure_private_dir, write_private_text
from shared.tls import verify as tls_verify


def png_upload(name="image.png", size=(4, 4)) -> SimpleUploadedFile:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class SafeNextUrlTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get("/", HTTP_HOST="testserver")

    def test_relative_paths_are_allowed(self):
        self.assertEqual(safe_next_url(self.request, "/catalog/"), "/catalog/")
        self.assertEqual(
            safe_next_url(self.request, "/u/owner/catalog/"),
            "/u/owner/catalog/",
        )

    def test_same_host_absolute_url_is_allowed(self):
        self.assertEqual(
            safe_next_url(self.request, "http://testserver/catalog/"),
            "http://testserver/catalog/",
        )

    def test_external_and_protocol_relative_urls_are_rejected(self):
        for candidate in (
            "https://evil.example/phish",
            "http://evil.example/",
            "//evil.example/phish",
            "javascript:alert(1)",
            "/\\evil.example",
            "https://testserver.evil.example/",
        ):
            with self.subTest(candidate=candidate):
                self.assertEqual(safe_next_url(self.request, candidate), "/")

    def test_empty_next_falls_back(self):
        self.assertEqual(safe_next_url(self.request, ""), "/")
        self.assertEqual(safe_next_url(self.request, None), "/")


class ProxyIpTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    @override_settings(TRUSTED_PROXY_IPS=[])
    def test_forwarded_header_is_ignored_without_trusted_proxy(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="203.0.113.10",
            HTTP_X_FORWARDED_FOR="198.51.100.7",
        )
        self.assertEqual(client_ip(request), "203.0.113.10")

    @override_settings(TRUSTED_PROXY_IPS=["127.0.0.1"])
    def test_forwarded_header_is_used_for_trusted_proxy(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_FORWARDED_FOR="198.51.100.7, 127.0.0.1",
        )
        self.assertEqual(client_ip(request), "198.51.100.7")

    def test_direct_loopback_requires_no_forwarding_headers(self):
        direct = self.factory.get("/", REMOTE_ADDR="127.0.0.1")
        self.assertTrue(is_direct_loopback(direct))

        proxied = self.factory.get(
            "/",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_FORWARDED_FOR="198.51.100.7",
        )
        self.assertFalse(is_direct_loopback(proxied))

        external = self.factory.get("/", REMOTE_ADDR="203.0.113.10")
        self.assertFalse(is_direct_loopback(external))

    def test_ipv6_loopback(self):
        self.assertTrue(is_loopback("::1"))
        self.assertTrue(is_loopback("::ffff:127.0.0.1"))


@override_settings(DEPLOYMENT_MODE="local")
class LocalImportProxyTests(APITestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.user = User.objects.create_user(
            username="local", email="local@example.com", password="secret"
        )
        self.client.force_authenticate(self.user)
        self.payload = {
            "source_key": "3f2504e0-4f89-11d3-9a0c-0305e82c3301",
            "name": "Из облака",
            "tea_type": "green",
        }

    def test_forwarded_local_import_is_rejected(self):
        response = self.client.post(
            "/api/import/local/teas/",
            self.payload,
            format="multipart",
            HTTP_X_FORWARDED_FOR="198.51.100.7",
        )
        self.assertEqual(response.status_code, 403)


class CacheFailureTests(TestCase):
    def setUp(self):
        cache.clear()
        auth._CACHE_ERROR_UNTIL = 0.0

    def tearDown(self):
        auth._CACHE_ERROR_UNTIL = 0.0
        cache.clear()

    def test_login_is_blocked_when_cache_is_unavailable(self):
        with patch("Catalog.auth.cache.get", side_effect=RuntimeError("cache down")):
            self.assertTrue(auth.login_throttled("127.0.0.1:user@example.com"))

    def test_code_verification_is_blocked_when_cache_is_unavailable(self):
        with patch("Catalog.auth.cache.get", side_effect=RuntimeError("cache down")):
            self.assertTrue(
                auth.code_failures_exceeded("user@example.com", "verify")
            )
            self.assertIsNone(
                auth.verify_email_code("user@example.com", "verify", "123456")
            )


class UploadLimitTests(TestCase):
    @override_settings(TEA_MAX_IMAGE_BYTES=10)
    def test_oversized_image_is_rejected(self):
        with self.assertRaises(ValidationError):
            validate_image_upload(png_upload())

    @override_settings(TEA_MAX_IMAGE_PIXELS=1)
    def test_too_many_pixels_are_rejected(self):
        with self.assertRaises(ValidationError):
            validate_image_upload(png_upload(size=(8, 8)))

    def test_normal_image_is_accepted_and_rewound(self):
        upload = png_upload()
        validate_image_upload(upload)
        self.assertEqual(upload.tell(), 0)

    @override_settings(TEA_MAX_UPLOAD_REQUESTS_PER_HOUR=0)
    def test_upload_requests_are_rate_limited(self):
        from django.contrib.auth import get_user_model

        cache.clear()
        user = get_user_model().objects.create_user(
            username="uploader", password="secret"
        )
        self.assertFalse(upload_allowed(user))


class PrivateFileTests(TestCase):
    def test_private_text_is_written_with_owner_only_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "secret.json"
            self.assertTrue(write_private_text(path, '{"password": "x"}'))
            self.assertEqual(path.read_text(encoding="utf-8"), '{"password": "x"}')
            if os.name != "nt":
                mode = stat.S_IMODE(path.stat().st_mode)
                self.assertEqual(mode, 0o600)

    @skipIf(os.name == "nt", "POSIX permissions only")
    def test_private_directory_has_owner_only_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private"
            ensure_private_dir(path)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)


class LocalAuthStorageTests(TestCase):
    def _write_legacy(self, data: Path, username="local", password=None):
        path = data / "local_auth.json"
        payload = '{"username": "%s"' % (username,)
        if password is not None:
            payload += ', "password": "%s"' % (password,)
        path.write_text(payload + "}", encoding="utf-8")
        return path

    def test_password_is_moved_to_keyring_and_removed_from_file(self):
        from desktop import runtime

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            legacy = self._write_legacy(data, password="legacy-pass")

            stored = {}

            def fake_set(username, password):
                stored[username] = password
                return True

            with patch("desktop.runtime._keyring_get", return_value=None), patch(
                "desktop.runtime._keyring_set", side_effect=fake_set
            ):
                username, password = runtime._load_or_create_local_auth(data)

            self.assertEqual(username, "local")
            self.assertEqual(password, "legacy-pass")
            self.assertEqual(stored["local"], "legacy-pass")
            text = legacy.read_text(encoding="utf-8")
            self.assertIn('"username"', text)
            self.assertNotIn("password", text)

    def test_keyring_failure_falls_back_to_private_file(self):
        from desktop import runtime

        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            with patch("desktop.runtime._keyring_get", return_value=None), patch(
                "desktop.runtime._keyring_set", return_value=False
            ):
                username, password = runtime._load_or_create_local_auth(data)

            self.assertEqual(username, "local")
            self.assertTrue(password)
            path = data / "local_auth.json"
            self.assertIn("password", path.read_text(encoding="utf-8"))
            if os.name != "nt":
                self.assertEqual(
                    stat.S_IMODE(path.stat().st_mode),
                    0o600,
                )


class LocalCredentialsValidationTests(TestCase):
    def test_missing_env_credentials_return_none(self):
        from desktop.client import local_credentials

        with patch.dict(
            os.environ, {"TEA_API_USER": "", "TEA_API_PASSWORD": ""}
        ):
            self.assertIsNone(local_credentials())

    def test_rejected_basic_auth_is_reported(self):
        from desktop.client import OnlineToLocalWindow

        response = Mock(status_code=401)
        with patch("desktop.client.requests.get", return_value=response):
            error = OnlineToLocalWindow._check_local_auth(("local", "bad"))
        self.assertIsNotNone(error)
        self.assertIn("отклонил", error)

    def test_accepted_basic_auth_passes(self):
        from desktop.client import OnlineToLocalWindow

        response = Mock(status_code=200)
        with patch("desktop.client.requests.get", return_value=response):
            self.assertIsNone(
                OnlineToLocalWindow._check_local_auth(("local", "ok"))
            )


class TransferSourceKeyTests(TestCase):
    def test_existing_source_key_is_used(self):
        from desktop.client import transfer_source_key

        key = "3f2504e0-4f89-11d3-9a0c-0305e82c3301"
        self.assertEqual(
            transfer_source_key({"id": 1, "source_key": key}), key
        )

    def test_fallback_key_is_stable_and_id_based(self):
        from desktop.client import transfer_source_key

        first = transfer_source_key({"id": 42})
        second = transfer_source_key({"id": 42})
        other = transfer_source_key({"id": 43})
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)


class PathLayoutTests(TestCase):
    def test_frozen_data_and_config_live_next_to_exe(self):
        from shared import paths

        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "TeaLarder.exe"
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(exe)
            ), patch.dict(
                os.environ,
                {"TEA_DATA_DIR": "", "TEA_CONFIG_DIR": ""},
                clear=False,
            ):
                self.assertEqual(paths.data_dir(), (Path(tmp) / "data").resolve())
                self.assertEqual(paths.config_dir(), (Path(tmp) / "data").resolve())

    def test_legacy_data_is_migrated_once(self):
        from desktop import runtime

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "legacy"
            (legacy / "media").mkdir(parents=True)
            (legacy / "db.sqlite3").write_text("database", encoding="utf-8")
            (legacy / "secret.key").write_text("s" * 64, encoding="utf-8")
            (legacy / "media" / "photo.jpg").write_text("photo", encoding="utf-8")
            data = root / "install" / "data"
            data.mkdir(parents=True)

            with patch(
                "shared.paths.legacy_data_dir", return_value=legacy
            ), patch(
                "shared.paths.legacy_config_file", return_value=None
            ), patch.dict(os.environ, {"TEA_DATA_DIR": ""}, clear=False):
                runtime._migrate_legacy_data(data)

            self.assertEqual(
                (data / "db.sqlite3").read_text(encoding="utf-8"), "database"
            )
            self.assertEqual(
                (data / "media" / "photo.jpg").read_text(encoding="utf-8"),
                "photo",
            )
            self.assertTrue((data / ".migrated-from-appdata").exists())


class SecuritySettingsTests(TestCase):
    def test_cookie_samesite_and_referrer_are_explicit(self):
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, "Lax")
        self.assertEqual(settings.SESSION_COOKIE_HTTPONLY, True)
        self.assertEqual(settings.SECURE_REFERRER_POLICY, "same-origin")

    def test_hsts_and_https_settings_are_configured(self):
        for name in (
            "SECURE_SSL_REDIRECT",
            "SECURE_HSTS_SECONDS",
            "SECURE_HSTS_INCLUDE_SUBDOMAINS",
            "SECURE_HSTS_PRELOAD",
            "SECURE_PROXY_SSL_HEADER",
        ):
            self.assertTrue(hasattr(settings, name), name)

    def test_global_throttle_rates_are_configured(self):
        rates = settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        for scope in (
            "anon",
            "user",
            "login",
            "login_2fa",
            "register",
            "email_code",
            "email_code_verify",
        ):
            self.assertIn(scope, rates)

    def test_tls_opt_out_is_gone(self):
        import shared.tls as tls

        with patch.dict(os.environ, {"TEA_VERIFY_SSL": "False"}):
            tls._CACHE = None
            try:
                self.assertIsNot(tls_verify(), False)
            finally:
                tls._CACHE = None


class DesktopCatalogSettingsTests(TestCase):
    def test_showcase_page_size_is_18(self):
        from desktop.showcase import PAGE_SIZE

        self.assertEqual(PAGE_SIZE, 18)

    def test_showcase_freshness_uses_created_at(self):
        from desktop.showcase import DEFAULT_SORTS, SORT_OPTIONS

        self.assertEqual(DEFAULT_SORTS, (("created_at", True),))
        self.assertEqual(SORT_OPTIONS[0][0], "created_at")
