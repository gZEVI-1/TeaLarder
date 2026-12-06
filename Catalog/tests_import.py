"""Импорт локальной базы на сервер (этап 7.5)."""

import io
import uuid

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework.test import APITestCase

from Catalog.models import Tea

User = get_user_model()

IN_MEMORY_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def png_upload(name="image.png") -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class ImportApiTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="owner", email="owner@example.com", password="secret"
        )
        self.other = User.objects.create_user(
            username="other", email="other@example.com", password="secret"
        )
        self.source_key = str(uuid.uuid4())
        self.payload = {
            "source_key": self.source_key,
            "name": "Импортированный",
            "place_of_purchase": "Магазин",
            "description": "Описание",
            "tea_type": "green",
            "availability": True,
            "price": "12.50",
            "mark": "9.0",
            "year_of_harvest": 2024,
            "place_of_harvest": "Fujian",
        }

    def test_import_is_idempotent(self):
        self.client.force_authenticate(self.owner)
        first = self.client.post("/api/import/teas/", self.payload, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertTrue(first.data["created"])

        second = self.client.post("/api/import/teas/", self.payload, format="json")
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.data["created"])
        self.assertEqual(Tea.objects.filter(owner=self.owner).count(), 1)
        tea = Tea.objects.get(pk=first.data["id"])
        self.assertEqual(tea.source_key, uuid.UUID(self.source_key))

    def test_import_matches_existing_by_content_with_new_key(self):
        self.client.force_authenticate(self.owner)
        old_key = uuid.uuid4()
        existing = Tea.objects.create(
            owner=self.owner,
            source_key=old_key,
            name="Импортированный",
            place_of_purchase="Магазин",
            description="Описание",
            tea_type="green",
            availability=True,
            price="12.50",
            mark="9.0",
            year_of_harvest=2024,
            place_of_harvest="Fujian",
        )
        new_key = str(uuid.uuid4())
        payload = dict(self.payload, source_key=new_key)

        response = self.client.post(
            "/api/import/teas/", payload, format="json"
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["created"])
        self.assertEqual(response.data["id"], existing.pk)
        existing.refresh_from_db()
        self.assertEqual(existing.source_key, uuid.UUID(new_key))
        self.assertEqual(Tea.objects.filter(owner=self.owner).count(), 1)

    def test_import_requires_source_key(self):
        self.client.force_authenticate(self.owner)
        payload = dict(self.payload)
        payload.pop("source_key")
        response = self.client.post("/api/import/teas/", payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("source_key", response.data)

    def test_import_requires_authentication(self):
        response = self.client.post("/api/import/teas/", self.payload, format="json")
        self.assertEqual(response.status_code, 401)

    def test_gallery_image_import_is_owner_scoped(self):
        self.client.force_authenticate(self.owner)
        imported = self.client.post("/api/import/teas/", self.payload, format="json")
        tea_id = imported.data["id"]

        response = self.client.post(
            f"/api/import/teas/{tea_id}/images/",
            {"image": png_upload()},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201)

        self.client.force_authenticate(self.other)
        forbidden = self.client.post(
            f"/api/import/teas/{tea_id}/images/",
            {"image": png_upload()},
            format="multipart",
        )
        self.assertEqual(forbidden.status_code, 404)

    def test_demo_cannot_import(self):
        demo = User.objects.create_user(
            username="demo@example.com", email="demo@example.com", password="secret"
        )
        demo.profile.is_demo = True
        demo.profile.save(update_fields=["is_demo"])
        self.client.force_authenticate(demo)
        response = self.client.post("/api/import/teas/", self.payload, format="json")
        self.assertEqual(response.status_code, 403)


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class LocalImportTests(APITestCase):
    payload = {
        "source_key": str(uuid.uuid4()),
        "name": "Из облака",
        "place_of_purchase": "Магазин",
        "description": "Описание",
        "tea_type": "green",
        "availability": "true",
        "price": "10.00",
        "mark": "8.0",
        "year_of_harvest": "2024",
        "place_of_harvest": "Fujian",
    }

    def setUp(self):
        # Локальный импорт больше не анонимный: он создаёт записи и файлы,
        # поэтому требует Basic/Token-аутентификации локального пользователя.
        self.local_user = User.objects.create_user(
            username="local", email="local@example.com", password="secret"
        )
        self.client.force_authenticate(self.local_user)

    @override_settings(DEPLOYMENT_MODE="local")
    def test_local_import_requires_authentication(self):
        self.client.force_authenticate(None)
        response = self.client.post(
            "/api/import/local/teas/", self.payload, format="multipart"
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertEqual(Tea.objects.count(), 0)

    @override_settings(DEPLOYMENT_MODE="local")
    def test_local_import_creates_unowned_tea_with_photo(self):
        data = dict(self.payload)
        data["photo"] = png_upload("cover.png")
        response = self.client.post(
            "/api/import/local/teas/", data, format="multipart"
        )
        self.assertEqual(response.status_code, 201, response.data)
        tea = Tea.objects.get(pk=response.data["id"])
        self.assertIsNone(tea.owner)
        self.assertTrue(tea.photo)

        again = self.client.post(
            "/api/import/local/teas/", self.payload, format="multipart"
        )
        self.assertEqual(again.status_code, 200)
        self.assertFalse(again.data["created"])
        self.assertEqual(Tea.objects.count(), 1)

    @override_settings(DEPLOYMENT_MODE="local")
    def test_local_import_matches_owned_tea_by_source_key(self):
        source_key = uuid.uuid4()
        local_tea = Tea.objects.create(
            owner=self.local_user,
            source_key=source_key,
            name="Мой локальный сорт",
            place_of_purchase="Дом",
            tea_type="red",
        )
        payload = dict(self.payload, source_key=str(source_key))

        response = self.client.post(
            "/api/import/local/teas/", payload, format="multipart"
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["created"])
        self.assertEqual(response.data["id"], local_tea.pk)
        self.assertEqual(Tea.objects.count(), 1)

    @override_settings(DEPLOYMENT_MODE="local")
    def test_local_import_matches_existing_by_content_with_new_key(self):
        old_key = uuid.uuid4()
        existing = Tea.objects.create(
            owner=self.local_user,
            source_key=old_key,
            name="Из облака",
            place_of_purchase="Магазин",
            description="Описание",
            tea_type="green",
            availability=True,
            price="10.00",
            mark="8.0",
            year_of_harvest=2024,
            place_of_harvest="Fujian",
        )
        new_key = str(uuid.uuid4())
        payload = dict(self.payload, source_key=new_key)

        response = self.client.post(
            "/api/import/local/teas/", payload, format="multipart"
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(response.data["created"])
        self.assertEqual(response.data["id"], existing.pk)
        existing.refresh_from_db()
        self.assertEqual(existing.source_key, uuid.UUID(new_key))
        self.assertEqual(Tea.objects.count(), 1)

    @override_settings(DEPLOYMENT_MODE="local")
    def test_new_tea_gets_source_key_for_transfer(self):
        tea = Tea.objects.create(
            name="Новый локальный сорт",
            place_of_purchase="Дом",
            tea_type="green",
        )
        self.assertIsNotNone(tea.source_key)
        tea.refresh_from_db()
        self.assertIsNotNone(tea.source_key)

    @override_settings(DEPLOYMENT_MODE="cloud")
    def test_local_import_is_forbidden_in_cloud(self):
        response = self.client.post(
            "/api/import/local/teas/", self.payload, format="multipart"
        )
        self.assertEqual(response.status_code, 403)
