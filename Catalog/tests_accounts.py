"""Тесты аккаунтов, профилей и переноса существующей базы (этап 7.1)."""

import uuid
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from Catalog.models import Profile, Tea

User = get_user_model()


class ProfileTests(TestCase):
    def test_profile_is_created_for_new_user(self):
        user = User.objects.create_user(username="owner", password="secret")
        profile = Profile.objects.get(user=user)
        self.assertEqual(len(profile.public_id), 12)
        int(profile.public_id, 16)  # только hex-символы
        self.assertEqual(profile.role, "admin")
        self.assertFalse(profile.showcase_enabled)

    def test_public_id_is_normalized_and_validated(self):
        user = User.objects.create_user(username="owner", password="secret")
        profile = user.profile
        profile.public_id = "MyNick"
        profile.full_clean()
        profile.save()
        profile.refresh_from_db()
        self.assertEqual(profile.public_id, "mynick")

    def test_public_id_rejects_reserved_and_short_values(self):
        user = User.objects.create_user(username="owner", password="secret")
        profile = user.profile
        for value in ("admin", "api", "u", "ab", "nick!", "-nick"):
            profile.public_id = value
            with self.assertRaises(ValidationError, msg=value):
                profile.full_clean()

    def test_public_id_is_unique(self):
        first = User.objects.create_user(username="first", password="secret")
        second = User.objects.create_user(username="second", password="secret")
        second.profile.public_id = first.profile.public_id
        with self.assertRaises(ValidationError):
            second.profile.full_clean()

    def test_source_key_is_unique_per_owner(self):
        user = User.objects.create_user(username="owner", password="secret")
        key = uuid.uuid4()
        Tea.objects.create(
            owner=user, source_key=key, name="Первый", place_of_purchase=""
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Tea.objects.create(
                    owner=user, source_key=key, name="Второй", place_of_purchase=""
                )


class ClaimCatalogTests(TestCase):
    def _run(self, **options):
        out = StringIO()
        call_command("claim_catalog", stdout=out, **options)
        return out.getvalue()

    def test_claim_assigns_only_unowned_teas(self):
        other = User.objects.create_user(username="other", password="secret")
        owned = Tea.objects.create(
            owner=other, name="Чужой", place_of_purchase=""
        )
        unowned = Tea.objects.create(name="Свой", place_of_purchase="")

        self._run(email="Owner@Example.com", name="Владелец", no_input=True)

        owner = User.objects.get(email__iexact="owner@example.com")
        self.assertEqual(owner.profile.display_name, "Владелец")
        unowned.refresh_from_db()
        owned.refresh_from_db()
        self.assertEqual(unowned.owner, owner)
        self.assertEqual(owned.owner, other)
        self.assertFalse(owner.has_usable_password())

    def test_claim_is_idempotent(self):
        tea = Tea.objects.create(name="Сорт", place_of_purchase="")
        email = "owner@example.com"

        first = self._run(email=email, no_input=True)
        second = self._run(email=email, no_input=True)

        tea.refresh_from_db()
        self.assertIsNotNone(tea.owner)
        self.assertIn("Привязано сортов: 1", first)
        self.assertIn("Привязано сортов: 0", second)
        self.assertEqual(User.objects.filter(email=email).count(), 1)
        self.assertEqual(Profile.objects.get(user=tea.owner).public_id,
                         User.objects.get(email=email).profile.public_id)

    def test_claim_dry_run_changes_nothing(self):
        Tea.objects.create(name="Сорт", place_of_purchase="")
        output = self._run(email="owner@example.com", dry_run=True, no_input=True)
        self.assertFalse(User.objects.filter(email="owner@example.com").exists())
        self.assertEqual(Tea.objects.filter(owner__isnull=True).count(), 1)
        self.assertIn("dry-run", output)

    def test_claim_force_reassigns_existing_owner(self):
        other = User.objects.create_user(username="other", password="secret")
        tea = Tea.objects.create(owner=other, name="Сорт", place_of_purchase="")

        self._run(email="owner@example.com", force=True, no_input=True)

        tea.refresh_from_db()
        self.assertNotEqual(tea.owner, other)
        self.assertEqual(tea.owner.email, "owner@example.com")

    def test_claim_uses_existing_user_and_password_stdin(self):
        existing = User.objects.create_user(
            username="owner", email="owner@example.com", password="old-password"
        )
        Tea.objects.create(name="Сорт", place_of_purchase="")

        with patch("sys.stdin", StringIO("new-password\n")):
            self._run(email="owner@example.com", password_stdin=True)

        existing.refresh_from_db()
        self.assertTrue(existing.check_password("old-password"))
        self.assertEqual(existing.teas.count(), 1)

    def test_claim_creates_user_with_stdin_password(self):
        Tea.objects.create(name="Сорт", place_of_purchase="")
        with patch("sys.stdin", StringIO("secret-123\n")):
            self._run(email="owner@example.com", password_stdin=True)
        owner = User.objects.get(email="owner@example.com")
        self.assertTrue(owner.check_password("secret-123"))
