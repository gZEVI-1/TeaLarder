"""Демо-аккаунт и обезличивание (этап 7.6)."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from Catalog.demo_anonymize import anonymize_description, anonymize_purchase
from Catalog.models import Profile, Tea

User = get_user_model()


class AnonymizeTests(TestCase):
    def test_shop_url_and_phone_are_removed(self):
        text, count = anonymize_description(
            "Куплен в Art of Tea за 500 ₽, сайт https://artoftea.ru, "
            "телефон +7 (999) 123-45-67. Аромат с нотами сливы."
        )
        self.assertNotIn("Art of Tea", text)
        self.assertNotIn("artoftea.ru", text)
        self.assertNotIn("123-45-67", text)
        self.assertIn("чайная кладовая", text.lower())
        self.assertIn("Аромат с нотами сливы", text)
        self.assertGreaterEqual(count, 3)

    def test_purchase_is_always_neutral(self):
        self.assertEqual(anonymize_purchase("Озон"), "Чайная кладовая")
        self.assertEqual(anonymize_purchase(""), "Чайная кладовая")


class MakeDemoTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner", email="owner@example.com", password="secret"
        )
        for index in range(3):
            Tea.objects.create(
                owner=self.owner,
                name=f"Сорт {index}",
                place_of_purchase="Art of Tea",
                description="Куплен в Art of Tea. Сладкий.",
            )

    def _run(self, **options):
        out = StringIO()
        call_command(
            "make_demo",
            source="owner@example.com",
            stdout=out,
            **options,
        )
        return out.getvalue()

    def test_dry_run_creates_nothing(self):
        output = self._run(dry_run=True)
        self.assertIn("dry-run", output)
        self.assertFalse(User.objects.filter(username="demo@tea-larder.local").exists())

    def test_demo_is_cloned_and_anonymized(self):
        self._run(limit=2)
        demo = User.objects.get(username="demo@tea-larder.local")
        self.assertTrue(demo.profile.is_demo)
        self.assertTrue(demo.profile.showcase_enabled)
        self.assertEqual(demo.profile.plan, "demo")
        clones = Tea.objects.filter(owner=demo)
        self.assertEqual(clones.count(), 2)
        for tea in clones:
            self.assertEqual(tea.place_of_purchase, "Чайная кладовая")
            self.assertNotIn("Art of Tea", tea.description)
            self.assertIsNotNone(tea.source_key)

    def test_reset_replaces_previous_clones(self):
        self._run(limit=2)
        demo = User.objects.get(username="demo@tea-larder.local")
        self.assertEqual(Tea.objects.filter(owner=demo).count(), 2)
        self._run(limit=1, reset=True)
        self.assertEqual(Tea.objects.filter(owner=demo).count(), 1)

    def test_demo_cannot_write_through_api(self):
        self._run(limit=1)
        demo = User.objects.get(username="demo@tea-larder.local")
        client = APIClient()
        client.force_authenticate(demo)
        response = client.post(
            "/api/teas/",
            {"name": "Новый", "place_of_purchase": "Магазин"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
