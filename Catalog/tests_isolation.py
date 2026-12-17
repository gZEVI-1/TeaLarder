"""Изоляция аккаунтов и публичная витрина (этап 7.3)."""

import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from PIL import Image
from rest_framework.test import APITestCase

from Catalog.admin import TeaAdmin
from Catalog.models import Profile, Tea

User = get_user_model()

IN_MEMORY_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def png_upload(name="image.png") -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "green").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


def make_account(username, email, showcase=False):
    user = User.objects.create_user(username=username, email=email, password="secret")
    user.profile.showcase_enabled = showcase
    user.profile.save(update_fields=["showcase_enabled"])
    return user


@override_settings(DEPLOYMENT_MODE="cloud")
class CloudIsolationTests(APITestCase):
    def setUp(self):
        self.alice = make_account("alice", "alice@example.com")
        self.bob = make_account("bob", "bob@example.com")
        self.alice_tea = Tea.objects.create(
            owner=self.alice, name="Алиса", tea_type="green", place_of_purchase=""
        )
        self.bob_tea = Tea.objects.create(
            owner=self.bob, name="Боб", tea_type="red", place_of_purchase=""
        )

    def auth(self, user):
        self.client.force_authenticate(user)

    def test_list_returns_only_own_teas(self):
        self.auth(self.alice)
        response = self.client.get("/api/teas/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], self.alice_tea.pk)

    def test_foreign_detail_is_404(self):
        self.auth(self.alice)
        response = self.client.get(f"/api/teas/{self.bob_tea.pk}/")
        self.assertEqual(response.status_code, 404)
        image = self.client.get(f"/api/tea-images/?tea={self.bob_tea.pk}")
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.data, [])

    def test_create_assigns_current_owner(self):
        self.auth(self.alice)
        response = self.client.post(
            "/api/teas/",
            {"name": "Новый", "place_of_purchase": "Магазин"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Tea.objects.get(pk=response.data["id"]).owner, self.alice)

    def test_anonymous_gets_empty_list_in_cloud(self):
        response = self.client.get("/api/teas/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)

    def test_image_cannot_be_attached_to_foreign_tea(self):
        self.auth(self.alice)
        response = self.client.post(
            "/api/tea-images/",
            {"tea": self.bob_tea.pk, "image": png_upload()},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400)

    def test_admin_queryset_is_scoped(self):
        request = RequestFactory().get("/admin/Catalog/tea/")
        request.user = self.alice
        model_admin = TeaAdmin(Tea, None)
        ids = set(model_admin.get_queryset(request).values_list("id", flat=True))
        self.assertEqual(ids, {self.alice_tea.pk})


class PublicShowcaseTests(TestCase):
    def setUp(self):
        self.owner = make_account("owner", "owner@example.com", showcase=True)
        self.other = make_account("other", "other@example.com")
        self.tea = Tea.objects.create(
            owner=self.owner,
            name="Публичный",
            tea_type="green",
            place_of_purchase="",
            description="Описание",
        )
        self.hidden_tea = Tea.objects.create(
            owner=self.other, name="Скрытый", tea_type="red", place_of_purchase=""
        )

    def test_public_pages_open_without_login(self):
        base = f"/u/{self.owner.profile.public_id}/"
        self.assertEqual(self.client.get(base).status_code, 200)
        self.assertEqual(self.client.get(base + "catalog/").status_code, 200)
        self.assertEqual(
            self.client.get(base + f"tea/{self.tea.pk}/").status_code, 200
        )
        self.assertEqual(
            self.client.get(base + f"tea/{self.hidden_tea.pk}/").status_code, 404
        )

    def test_public_page_contains_only_owner_cards_and_links(self):
        base = f"/u/{self.owner.profile.public_id}/"
        response = self.client.get(base)
        self.assertContains(response, "Публичный")
        self.assertNotContains(response, "Скрытый")
        self.assertContains(response, f'{base}tea/{self.tea.pk}/')

    def test_disabled_showcase_is_404(self):
        self.owner.profile.showcase_enabled = False
        self.owner.profile.save(update_fields=["showcase_enabled"])
        response = self.client.get(f"/u/{self.owner.profile.public_id}/")
        self.assertEqual(response.status_code, 404)

    def test_owner_can_preview_disabled_showcase(self):
        self.owner.profile.showcase_enabled = False
        self.owner.profile.save(update_fields=["showcase_enabled"])
        self.client.force_login(self.owner)
        response = self.client.get(f"/u/{self.owner.profile.public_id}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Аккаунт")

    def test_catalog_groups_are_scoped_to_owner(self):
        base = f"/u/{self.owner.profile.public_id}/catalog/"
        response = self.client.get(base)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [group["key"] for group in response.context["groups"]],
            ["green", "all"],
        )
        self.assertTrue(response.context["hide_type_stats"])
        # Сводка «N сортов в коллекции» на публичной витрине скрыта; её
        # показывает только собственная страница каталога владельца.
        self.assertNotContains(response, '<p class="types-summary">')
        self.assertNotContains(response, "Красный")

    def test_unknown_public_id_is_404(self):
        self.assertEqual(self.client.get("/u/does-not-exist/").status_code, 404)


@override_settings(DEPLOYMENT_MODE="cloud")
class CloudLandingTests(TestCase):
    def test_root_is_landing_not_catalog(self):
        owner = make_account("owner", "owner@example.com")
        Tea.objects.create(
            owner=owner, name="Секретный сорт", place_of_purchase=""
        )
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/landing.html")
        self.assertNotContains(response, "Секретный сорт")
        self.assertNotContains(response, "Что внутри")
        self.assertNotContains(response, "Войти через Google")
        self.assertNotContains(response, ">Сорта<")
        self.assertNotContains(response, ">Каталог<")

    def test_catalog_and_detail_redirect_anonymous(self):
        response = self.client.get("/catalog/")
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/tea/1/")
        self.assertEqual(response.status_code, 302)

    def test_demo_link_points_to_public_showcase(self):
        demo = make_account("demo", "demo@example.com", showcase=True)
        demo.profile.is_demo = True
        demo.profile.save(update_fields=["is_demo"])
        response = self.client.get("/")
        self.assertContains(response, f"/u/{demo.profile.public_id}/")
