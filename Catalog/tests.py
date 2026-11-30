"""Тесты API, которые использует десктопная админка.

Проверяем расширения, добавленные для паритета с Django Admin:
запись ``created_at``, очистку фото, CRUD галереи ``TeaImage`` и
вложенную выдачу изображений в сорте.
"""

import io

from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient, APITestCase

from Catalog.models import Tea, TeaImage

# Общий набор стораджей для тестов с изображениями: файлы живут в памяти,
# чтобы не засорять media/ и не зависеть от реальной файловой системы.
IN_MEMORY_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}


def png_upload(name: str, color: str = "red") -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class TeaAdminApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(
            username="api-tester", password="secret"
        )
        self.client.force_authenticate(self.user)
        self.tea = Tea.objects.create(
            name="Тестовый сорт",
            place_of_purchase="Тестовый магазин",
        )

    def test_created_at_can_be_changed(self):
        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"created_at": "2020-05-06T07:08:00Z"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.tea.refresh_from_db()
        self.assertEqual(self.tea.created_at.year, 2020)
        self.assertEqual(self.tea.created_at.month, 5)

    def test_photo_can_be_uploaded_and_cleared(self):
        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"photo": png_upload("photo.png")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["photo"])
        self.tea.refresh_from_db()
        self.assertTrue(self.tea.photo)

        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"photo": None},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["photo"])
        self.tea.refresh_from_db()
        self.assertFalse(self.tea.photo)

    def test_gallery_crud_and_nested_images(self):
        response = self.client.post(
            "/api/tea-images/",
            {"tea": self.tea.pk, "image": png_upload("gallery.png")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201)
        image_id = response.data["id"]
        self.assertEqual(TeaImage.objects.filter(tea=self.tea).count(), 1)

        response = self.client.get(
            "/api/tea-images/", {"tea": self.tea.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], image_id)

        response = self.client.get(f"/api/teas/{self.tea.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["images"]), 1)

        response = self.client.delete(f"/api/tea-images/{image_id}/")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(TeaImage.objects.filter(tea=self.tea).count(), 0)

    def test_anonymous_cannot_write(self):
        client = APIClient()
        response = client.post(
            "/api/teas/",
            {
                "name": "Аноним",
                "place_of_purchase": "Ниоткуда",
            },
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(Tea.objects.filter(name="Аноним").exists())

    def test_delete_twice_returns_404(self):
        response = self.client.delete(f"/api/teas/{self.tea.pk}/")
        self.assertEqual(response.status_code, 204)

        response = self.client.delete(f"/api/teas/{self.tea.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_delete_cascades_gallery_rows_and_files(self):
        image = TeaImage.objects.create(
            tea=self.tea, image=png_upload("gallery.png")
        )
        storage = image.image.storage
        image_name = image.image.name
        self.assertTrue(storage.exists(image_name))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(f"/api/teas/{self.tea.pk}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(Tea.objects.filter(pk=self.tea.pk).exists())
        self.assertFalse(TeaImage.objects.filter(pk=image.pk).exists())
        self.assertFalse(storage.exists(image_name))

    def test_delete_removes_main_photo_file(self):
        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"photo": png_upload("photo.png")},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200)
        self.tea.refresh_from_db()
        storage = self.tea.photo.storage
        photo_name = self.tea.photo.name
        self.assertTrue(storage.exists(photo_name))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(f"/api/teas/{self.tea.pk}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(storage.exists(photo_name))

    def test_availability_can_be_toggled(self):
        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"availability": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["availability"])
        self.tea.refresh_from_db()
        self.assertFalse(self.tea.availability)

        response = self.client.patch(
            f"/api/teas/{self.tea.pk}/",
            {"availability": True},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.tea.refresh_from_db()
        self.assertTrue(self.tea.availability)

    def test_anonymous_cannot_delete(self):
        client = APIClient()
        response = client.delete(f"/api/teas/{self.tea.pk}/")
        self.assertIn(response.status_code, (401, 403))
        self.assertTrue(Tea.objects.filter(pk=self.tea.pk).exists())


# ---------------------------------------------------------------------------
# Модель: значения по умолчанию, строковое представление, сортировка,
# валидаторы (этап 5).
# ---------------------------------------------------------------------------


class TeaModelTests(TestCase):
    def test_defaults(self):
        tea = Tea.objects.create(name="Сорт", place_of_purchase="Магазин")
        self.assertTrue(tea.availability)
        self.assertEqual(tea.tea_type, "other")
        self.assertIsNone(tea.price)
        self.assertIsNone(tea.mark)
        self.assertIsNone(tea.year_of_harvest)

    def test_str_contains_id_and_name(self):
        tea = Tea.objects.create(name="Да Хун Пао", place_of_purchase="Чайный дом")
        text = str(tea)
        self.assertIn(str(tea.id), text)
        self.assertIn("Да Хун Пао", text)

    def test_ordering_by_id(self):
        first = Tea.objects.create(name="первый", place_of_purchase="x")
        second = Tea.objects.create(name="второй", place_of_purchase="x")
        self.assertEqual(list(Tea.objects.all()), [first, second])

    def test_price_cannot_be_negative(self):
        tea = Tea(name="x", place_of_purchase="y", price="-1")
        with self.assertRaises(ValidationError):
            tea.full_clean()

    def test_mark_must_be_between_0_and_10(self):
        tea = Tea(name="x", place_of_purchase="y", mark="11")
        with self.assertRaises(ValidationError):
            tea.full_clean()

    def test_year_of_harvest_range(self):
        tea = Tea(name="x", place_of_purchase="y", year_of_harvest=1800)
        with self.assertRaises(ValidationError):
            tea.full_clean()

    def test_year_of_harvest_valid(self):
        tea = Tea(name="x", place_of_purchase="y", year_of_harvest=2024)
        tea.full_clean()  # не должно бросать исключение
        self.assertEqual(tea.year_of_harvest, 2024)


# ---------------------------------------------------------------------------
# API: пагинация, сортировка, права на чтение (этап 5).
# ---------------------------------------------------------------------------


class TeaApiPaginationTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="pager", password="secret"
        )
        for index in range(1, 26):
            Tea.objects.create(
                name=f"Сорт {index}", place_of_purchase="магазин"
            )

    def setUp(self):
        self.client.force_authenticate(self.user)

    def test_default_page_size_is_20(self):
        response = self.client.get(reverse("tea-list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 25)
        self.assertEqual(len(response.data["results"]), 20)

    def test_page_size_up_to_max(self):
        response = self.client.get(reverse("tea-list"), {"page_size": 500})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 25)
        self.assertEqual(len(response.data["results"]), 25)

    def test_invalid_page_size_is_ignored(self):
        for bad in ("0", "abc"):
            with self.subTest(page_size=bad):
                response = self.client.get(
                    reverse("tea-list"), {"page_size": bad}
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.data["results"]), 20)

    def test_out_of_range_page_returns_404(self):
        response = self.client.get(reverse("tea-list"), {"page": 999})
        self.assertEqual(response.status_code, 404)

    def test_results_are_ordered_by_id(self):
        response = self.client.get(reverse("tea-list"), {"page_size": 500})
        ids = [item["id"] for item in response.data["results"]]
        self.assertEqual(ids, sorted(ids))


class TeaApiPermissionTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tea = Tea.objects.create(
            name="Доступ", place_of_purchase="магазин"
        )

    def test_anonymous_can_read(self):
        client = APIClient()
        response = client.get(reverse("tea-list"))
        self.assertEqual(response.status_code, 200)
        response = client.get(reverse("tea-detail", args=[self.tea.pk]))
        self.assertEqual(response.status_code, 200)

    def test_authenticated_can_write(self):
        user = get_user_model().objects.create_user(
            username="writer", password="secret"
        )
        client = APIClient()
        client.force_authenticate(user)
        response = client.post(
            reverse("tea-list"),
            {"name": "Новый", "place_of_purchase": "магазин"},
            format="json",
        )
        self.assertEqual(response.status_code, 201)


# ---------------------------------------------------------------------------
# Веб-витрина (этап 4 → тесты этапа 5).
# ---------------------------------------------------------------------------


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class VitrineViewTests(TestCase):
    def setUp(self):
        self.tea = Tea.objects.create(
            name="Лун Цзин",
            place_of_purchase="Чайный дом",
            tea_type="green",
            price="12.50",
            mark="9.0",
            year_of_harvest=2024,
            place_of_harvest="Zhejiang",
        )

    def test_index_status_template_and_context(self):
        response = self.client.get(reverse("index"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/index.html")
        self.assertIn("teas", response.context)
        self.assertContains(response, "Лун Цзин")

    def test_index_uses_stock_photo_when_no_photo(self):
        response = self.client.get(reverse("index"))
        # Своей фотографии нет — подставляется стоковая сцена по типу чая.
        self.assertContains(response, "catalog/stock/green.jpg")
        self.assertNotContains(response, "placeholder.png")

    def test_index_default_sort_is_newest_first(self):
        fresh = Tea.objects.create(
            name="Свежий", place_of_purchase="магазин", tea_type="red"
        )
        old = Tea.objects.create(
            name="Старый", place_of_purchase="магазин", tea_type="red"
        )
        # auto_now_add игнорирует переданное значение — дату правим запросом.
        Tea.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        response = self.client.get(reverse("index"))
        teas = list(response.context["teas"])
        self.assertEqual(teas[0], fresh)
        self.assertEqual(teas[-1], old)
        self.assertEqual(response.context["sort_key"], "created_at")
        self.assertTrue(response.context["sort_reverse"])

    def test_index_sorts_by_name_ascending(self):
        Tea.objects.create(name="Ассам", place_of_purchase="магазин")
        response = self.client.get(reverse("index"), {"sort": "name", "dir": "asc"})
        names = [tea.name for tea in response.context["teas"]]
        self.assertEqual(names, sorted(names, key=str.casefold))

    def test_index_sorts_by_price_descending_with_empty_last(self):
        Tea.objects.create(
            name="Дорогой", place_of_purchase="магазин", price="99.00"
        )
        Tea.objects.create(
            name="Без цены", place_of_purchase="магазин", price=None
        )
        response = self.client.get(
            reverse("index"), {"sort": "price", "dir": "desc"}
        )
        prices = [tea.price for tea in response.context["teas"]]
        self.assertEqual(prices[0], 99)
        self.assertIsNone(prices[-1])

    def test_index_ignores_unknown_sort_parameters(self):
        response = self.client.get(
            reverse("index"), {"sort": ";;", "dir": "sideways"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sort_key"], "created_at")
        self.assertTrue(response.context["sort_reverse"])

    def test_index_mark_sort_puts_unrated_last(self):
        Tea.objects.create(
            name="Без оценки", place_of_purchase="магазин", mark=None
        )
        response = self.client.get(
            reverse("index"), {"sort": "mark", "dir": "desc"}
        )
        marks = [tea.mark for tea in response.context["teas"]]
        self.assertEqual(marks[0], 9)
        self.assertIsNone(marks[-1])

    def test_sort_panel_marks_active_field_and_toggles_direction(self):
        response = self.client.get(
            reverse("index"), {"sort": "price", "dir": "asc"}
        )
        options = {item["key"]: item for item in response.context["sort_options"]}
        self.assertTrue(options["price"]["active"])
        # Повторный клик по активному полю переворачивает направление.
        self.assertIn("dir=desc", options["price"]["url"])
        self.assertFalse(options["name"]["active"])
        self.assertIn("dir=asc", options["name"]["url"])

    def test_detail_status_template_and_context(self):
        response = self.client.get(reverse("detail", args=[self.tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/tea_detail.html")
        self.assertEqual(response.context["tea"], self.tea)
        self.assertContains(response, "Лун Цзин")

    def test_detail_missing_returns_404(self):
        response = self.client.get(reverse("detail", args=[999999]))
        self.assertEqual(response.status_code, 404)

    def test_detail_shows_photo_instead_of_placeholder(self):
        self.tea.photo = SimpleUploadedFile(
            "photo.png", b"fake-image", content_type="image/png"
        )
        self.tea.save()
        response = self.client.get(reverse("detail", args=[self.tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "placeholder.png")
        self.assertTrue(response.context["tea"].photo.name.endswith("photo.png"))

    def test_detail_renders_gallery(self):
        TeaImage.objects.create(
            tea=self.tea,
            image=SimpleUploadedFile(
                "gallery.png", b"fake-image", content_type="image/png"
            ),
        )
        response = self.client.get(reverse("detail", args=[self.tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Галерея")
        self.assertEqual(response.context["tea"].images.count(), 1)


class TeaArtTests(TestCase):
    """Общая графика: десктоп и сайт должны получать один и тот же рисунок."""

    def test_stock_photo_size_and_motif_mapping(self):
        from tea_art import MOTIF_TITLES, motif_for_type, stock_photo

        image = stock_photo("puerSHU", 320, 240)
        self.assertEqual(image.size, (320, 240))
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(motif_for_type("oolongGaba"), "oolong")
        # Идентификатор сцены можно передать вместо кода типа — без двойного
        # преобразования (иначе «puer» превращался бы в «other»).
        self.assertEqual(motif_for_type("oolong"), "oolong")
        self.assertEqual(motif_for_type(None), "other")
        self.assertEqual(len(MOTIF_TITLES), 9)

    def test_icon_is_transparent_where_empty(self):
        from tea_art import icon

        image = icon("leaf", 24, "#2A3122")
        self.assertEqual(image.size, (24, 24))
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.getpixel((0, 0))[3], 0)
        colors = image.getcolors(maxcolors=24 * 24) or []
        self.assertTrue(
            any(alpha > 200 for _count, (_r, _g, _b, alpha) in colors)
        )

    def test_icon_symbols_cover_all_icons(self):
        from tea_art import ICONS, icon_symbols

        markup = icon_symbols()
        for name in ICONS:
            self.assertIn(f'id="i-{name}"', markup)
        self.assertIn("currentColor", markup)

    def test_plural_filter(self):
        from Catalog.templatetags.tea_tags import plural

        self.assertEqual(plural(1, "сорт,сорта,сортов"), "сорт")
        self.assertEqual(plural(3, "сорт,сорта,сортов"), "сорта")
        self.assertEqual(plural(11, "сорт,сорта,сортов"), "сортов")
        self.assertEqual(plural(21, "сорт,сорта,сортов"), "сорт")
        self.assertEqual(plural(104, "сорт,сорта,сортов"), "сорта")


class TeaFormatTests(TestCase):
    """Цена и оценка форматируются одинаково в десктопе и на сайте."""

    def test_desktop_formatting(self):
        from tea_format import format_mark, format_price

        self.assertEqual(format_price("7.84"), "7,84 ₽")
        self.assertEqual(format_price(31), "31 ₽")
        self.assertEqual(format_price(None), "—")
        self.assertEqual(format_mark("9.0"), "★ 9")
        self.assertEqual(format_mark("9.9"), "★ 9,9")
        self.assertEqual(format_mark(None), "★ —")

    def test_site_uses_same_formatting(self):
        from Catalog.models import Tea

        Tea.objects.create(
            name="Тестовый сорт",
            tea_type="green",
            price="7.84",
            mark="9.9",
        )
        response = self.client.get(reverse("index"))
        self.assertContains(response, "7,84 ₽")
        self.assertContains(response, "★ 9,9")


class TeaBrandTests(TestCase):
    """Логотип и подписи: один источник для витрины, таблицы и сайта."""

    def test_logo_image_is_square_rgba(self):
        from tea_brand import logo_image

        image = logo_image(64)
        self.assertIsNotNone(image)
        self.assertEqual(image.size, (64, 64))
        self.assertEqual(image.mode, "RGBA")

    def test_brand_assets_exist_for_site(self):
        from django.conf import settings
        from tea_brand import BRAND_ASSETS

        brand_dir = Path(settings.BASE_DIR) / "Catalog" / "static" / "catalog" / "brand"
        for name, _size in BRAND_ASSETS:
            path = brand_dir / f"{name}.png"
            self.assertTrue(path.is_file(), f"нет ассета {path}")
            with path.open("rb") as handle:
                self.assertEqual(handle.read(8), b"\x89PNG\r\n\x1a\n")

    def test_index_uses_brand_logo_and_glyph(self):
        from Catalog.models import Tea

        Tea.objects.create(name="Лун Цзин", tea_type="green", mark="9.0")
        response = self.client.get(reverse("index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "catalog/brand/logo.png")
        self.assertContains(response, "Чайная лавка")
        self.assertNotContains(response, "Чайный учёт")
        # Оценка на карточке — глиф «★», как в карточном клиенте.
        self.assertContains(response, "★")

    def test_detail_uses_brand_logo(self):
        from Catalog.models import Tea

        tea = Tea.objects.create(name="Да Хун Пао", tea_type="oolongNF")
        response = self.client.get(reverse("detail", args=[tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "catalog/brand/favicon.png")
        self.assertContains(response, "Чайная лавка")
