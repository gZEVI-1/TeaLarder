"""Тесты API, которые использует десктопная админка.

Проверяем расширения, добавленные для паритета с Django Admin:
запись ``created_at``, очистку фото, CRUD галереи ``TeaImage`` и
вложенную выдачу изображений в сорте.
"""

import io
import tempfile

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
class PhotoThumbTests(TestCase):
    def setUp(self):
        buffer = io.BytesIO()
        Image.new("RGB", (800, 600), "green").save(buffer, format="JPEG")
        self.tea = Tea.objects.create(
            name="Фото сорт",
            place_of_purchase="Дом",
            tea_type="green",
            photo=SimpleUploadedFile(
                "cover.jpg", buffer.getvalue(), content_type="image/jpeg"
            ),
        )

    def test_catalog_card_uses_thumb_and_detail_uses_full_photo(self):
        with tempfile.TemporaryDirectory() as tmp, self.settings(
            MEDIA_ROOT=tmp
        ):
            index = self.client.get(reverse("index"))
            self.assertContains(
                index,
                reverse("tea-photo-thumb", args=[self.tea.pk]),
            )
            self.assertNotContains(index, self.tea.photo.url)

            detail = self.client.get(
                reverse("detail", args=[self.tea.pk])
            )
            self.assertContains(detail, self.tea.photo.url)
            self.assertNotContains(
                detail,
                reverse("tea-photo-thumb", args=[self.tea.pk]),
            )

            thumb = self.client.get(
                reverse("tea-photo-thumb", args=[self.tea.pk])
            )
            self.assertEqual(thumb.status_code, 200)
            self.assertEqual(thumb["Content-Type"], "image/jpeg")
            image = Image.open(io.BytesIO(thumb.content))
            self.assertEqual(image.size, (480, 360))
            self.assertTrue(
                (Path(tmp) / "thumbnails").is_dir()
            )

    def test_thumb_without_photo_is_404(self):
        tea = Tea.objects.create(
            name="Без фото", place_of_purchase="Дом", tea_type="green"
        )
        response = self.client.get(
            reverse("tea-photo-thumb", args=[tea.pk])
        )
        self.assertEqual(response.status_code, 404)

    @override_settings(DEPLOYMENT_MODE="cloud")
    def test_private_cloud_thumb_is_hidden_from_anonymous(self):
        owner = get_user_model().objects.create_user(
            username="thumb-owner", password="secret"
        )
        self.tea.owner = owner
        self.tea.save(update_fields=["owner"])
        response = self.client.get(
            reverse("tea-photo-thumb", args=[self.tea.pk])
        )
        self.assertEqual(response.status_code, 404)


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

    def test_index_uses_single_stock_photo_when_no_photo(self):
        response = self.client.get(reverse("index"))
        # Своей фотографии нет — подставляется единая картинка с листочками.
        self.assertContains(response, "catalog/stock/leaves.jpg")
        self.assertNotContains(response, "placeholder.png")

    def test_unavailable_sort_gets_gray_stock_photo(self):
        Tea.objects.filter(pk=self.tea.pk).update(availability=False)
        response = self.client.get(reverse("index"))
        self.assertContains(response, "tea-card-media is-unavailable")

    def test_footer_has_no_tagline(self):
        response = self.client.get(reverse("index"))
        self.assertNotContains(
            response, "Собираем сорта, регионы и оценки в одном месте"
        )
        self.assertContains(response, "https://github.com/gZEVI-1/TeaLarder")
        self.assertContains(response, "https://boosty.to/gzevi")
        self.assertContains(response, "Загрузка фото")

    def test_unavailable_tea_detail_photos_stay_colorful(self):
        tea = Tea.objects.create(
            name="Нет в наличии",
            place_of_purchase="магазин",
            tea_type="green",
        )
        Tea.objects.filter(pk=tea.pk).update(availability=False)
        tea.refresh_from_db()
        tea.photo = png_upload("cover.png")
        tea.save()
        TeaImage.objects.create(tea=tea, image=png_upload("gallery.png"))
        response = self.client.get(reverse("detail", args=[tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Нет в наличии")
        self.assertNotContains(response, "detail-photo is-unavailable")
        self.assertNotContains(response, "gallery-item is-unavailable")
        self.assertNotContains(response, ".detail-photo.is-unavailable")
        self.assertNotContains(response, ".gallery-item.is-unavailable")
        # На главной серые карточки отсутствующих сортов остаются.
        self.assertContains(response, ".tea-card-media.is-unavailable img")

    def test_detail_lightbox_and_no_new_tab(self):
        TeaImage.objects.create(tea=self.tea, image=png_upload("gallery.png"))
        response = self.client.get(reverse("detail", args=[self.tea.pk]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertContains(response, 'id="tea-lightbox"')
        self.assertContains(response, 'data-lightbox')
        self.assertContains(response, 'role="dialog"')
        self.assertContains(response, 'aria-modal="true"')
        self.assertContains(response, 'class="detail-photo mb-3"')
        self.assertContains(response, 'role="button"')
        self.assertContains(response, "Чайная кладовая")
        self.assertNotContains(response, "gallery-zoom")
        self.assertNotRegex(
            html, r'class="(?:detail-photo|gallery-item)[^"]*"[^>]*target="_blank"'
        )

    def test_index_default_sort_is_freshest_first(self):
        fresh = Tea.objects.create(
            name="Свежий", place_of_purchase="магазин", tea_type="red"
        )
        old = Tea.objects.create(
            name="Старый", place_of_purchase="магазин", tea_type="red"
        )
        # auto_now_add игнорирует переданное значение — дату правим запросом.
        # Свежесть считается по дате создания, а не по дате правки.
        Tea.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=30)
        )
        Tea.objects.filter(pk=self.tea.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        response = self.client.get(reverse("index"))
        teas = list(response.context["teas"])
        self.assertEqual(teas[0], fresh)
        self.assertEqual(teas[-1], old)
        self.assertEqual(response.context["sort_key"], "created_at")
        self.assertTrue(response.context["sort_reverse"])

    def test_available_items_always_come_first(self):
        unavailable = Tea.objects.create(
            name="Нет в наличии",
            place_of_purchase="магазин",
            tea_type="red",
            price="1.00",
        )
        unavailable.availability = False
        unavailable.save(update_fields=["availability"])
        response = self.client.get(
            reverse("index"), {"sort": "price", "dir": "asc"}
        )
        ids = [tea.pk for tea in response.context["teas"]]
        # По цене отсутствующий сорт был бы первым, но базовая сортировка
        # по наличию всегда поднимает доступные сорта наверх.
        self.assertLess(ids.index(self.tea.pk), ids.index(unavailable.pk))

    def test_index_supports_multiple_sort_criteria(self):
        cheap = Tea.objects.create(
            name="Дешёвый", place_of_purchase="магазин",
            tea_type="red", price="5.00", mark="1.0",
        )
        same_price_high = Tea.objects.create(
            name="Дорогой с высокой оценкой", place_of_purchase="магазин",
            tea_type="red", price="10.00", mark="9.0",
        )
        same_price_low = Tea.objects.create(
            name="Дорогой с низкой оценкой", place_of_purchase="магазин",
            tea_type="red", price="10.00", mark="4.0",
        )
        response = self.client.get(
            reverse("index"), {"sort": "price,mark", "dir": "asc,desc"}
        )
        teas = list(response.context["teas"])
        self.assertEqual(
            [tea.pk for tea in teas],
            [cheap.pk, same_price_high.pk, same_price_low.pk, self.tea.pk],
        )
        criteria = response.context["sort_criteria"]
        self.assertEqual([item["key"] for item in criteria], ["price", "mark"])
        self.assertEqual([item["priority"] for item in criteria], [1, 2])
        self.assertEqual(response.context["sort_summary"], "Цена ▲, Оценка ▼")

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

    def test_index_ignores_removed_sort_fields(self):
        for key in (
            "name",
            "availability",
            "updated_at",
            "tea_type",
            "year_of_harvest",
            "place_of_harvest",
        ):
            response = self.client.get(
                reverse("index"), {"sort": key, "dir": "asc"}
            )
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

    def test_sort_panel_marks_active_field_and_adds_criteria(self):
        response = self.client.get(
            reverse("index"), {"sort": "price", "dir": "asc"}
        )
        criteria = response.context["sort_criteria"]
        self.assertEqual(criteria[0]["key"], "price")
        # Повторный клик по активному полю переворачивает направление.
        self.assertIn("dir=desc", criteria[0]["toggle_url"])

        options = {
            item["key"]: item
            for item in response.context["sort_options"]
        }
        self.assertEqual(set(options), {"created_at", "price", "mark"})
        self.assertFalse(options["mark"]["active"])
        # Неактивное поле добавляется вторым критерием, а не заменяет первый.
        self.assertIn("sort=price%2Cmark", options["mark"]["url"])
        self.assertIn("dir=asc%2Cdesc", options["mark"]["url"])

        # Из сортировки по умолчанию первый выбранный критерий заменяет
        # «Свежесть», иначе она оставалась бы главной.
        default_response = self.client.get(reverse("index"))
        default_options = {
            item["key"]: item
            for item in default_response.context["sort_options"]
        }
        self.assertIn("sort=price", default_options["price"]["url"])
        self.assertNotIn("created_at", default_options["price"]["url"])

    def test_availability_toggle_filters_and_preserves_sort(self):
        Tea.objects.create(
            name="Нет в наличии",
            place_of_purchase="магазин",
            availability=False,
        )
        response = self.client.get(
            reverse("index"), {"available": "1", "sort": "price", "dir": "desc"}
        )
        names = [tea.name for tea in response.context["teas"]]
        self.assertIn("Лун Цзин", names)
        self.assertNotIn("Нет в наличии", names)
        self.assertTrue(response.context["filters"]["available"])
        self.assertIn("sort=price", response.context["available_toggle_url"])
        self.assertNotIn("available=1", response.context["available_toggle_url"])

    def test_multiple_filter_values_are_combined(self):
        red = Tea.objects.create(
            name="Красный",
            place_of_purchase="магазин",
            tea_type="red",
            place_of_harvest="Yunnan",
            year_of_harvest=2023,
        )
        response = self.client.get(
            reverse("index") + "?type=green&type=red"
        )
        ids = {tea.pk for tea in response.context["teas"]}
        self.assertEqual(ids, {self.tea.pk, red.pk})
        self.assertEqual(
            response.context["filters"]["types"], {"green", "red"}
        )
        self.assertIn("Зеленый", response.context["filters_summary"])
        self.assertIn("Красный", response.context["filters_summary"])
        self.assertEqual(
            response.context["filter_labels"]["types"],
            ["Зеленый", "Красный"],
        )
        html = response.content.decode("utf-8")
        self.assertIn('name="type" value="green" checked', html)
        self.assertIn('name="type" value="red" checked', html)

        response = self.client.get(
            reverse("index")
            + "?region=Zhejiang&region=Yunnan&year=2024&year=2023"
        )
        ids = {tea.pk for tea in response.context["teas"]}
        self.assertEqual(ids, {self.tea.pk, red.pk})
        self.assertEqual(
            response.context["filters"]["regions"], {"Zhejiang", "Yunnan"}
        )
        self.assertEqual(response.context["filters"]["years"], {2024, 2023})

    def test_type_region_and_year_filters(self):
        oolong = Tea.objects.create(
            name="Габа",
            place_of_purchase="магазин",
            tea_type="oolongGaba",
            place_of_harvest="Taiwan",
            year_of_harvest=2023,
        )
        response = self.client.get(
            reverse("index"), {"type": "oolongGaba"}
        )
        self.assertEqual(
            [tea.pk for tea in response.context["teas"]], [oolong.pk]
        )

        response = self.client.get(
            reverse("index"), {"region": "Zhejiang", "year": "2024"}
        )
        self.assertEqual(
            [tea.pk for tea in response.context["teas"]], [self.tea.pk]
        )

        options = self.client.get(reverse("index")).context["filter_options"]
        self.assertIn(2024, options["years"])
        self.assertIn(
            {"code": "Zhejiang", "label": "Чжэцзян"}, options["regions"]
        )
        self.assertEqual(options["types"][0]["key"], "green")

    def test_type_filter_uses_exact_types_not_groups(self):
        north = Tea.objects.create(
            name="Северный улун",
            place_of_purchase="магазин",
            tea_type="oolongNF",
        )
        south = Tea.objects.create(
            name="Южный улун",
            place_of_purchase="магазин",
            tea_type="oolongSF",
        )
        options = self.client.get(reverse("index")).context["filter_options"]
        labels = [item["label"] for item in options["types"]]
        self.assertIn("Улун северо-фуцзяньский", labels)
        self.assertIn("Улун южно-фуцзяньский", labels)
        self.assertNotIn("Улун", labels)

        response = self.client.get(
            reverse("index"), {"type": "oolongNF"}
        )
        self.assertEqual(
            [tea.pk for tea in response.context["teas"]], [north.pk]
        )
        self.assertNotIn(south.pk, [tea.pk for tea in response.context["teas"]])

    def test_group_filter_keeps_overview_sections_working(self):
        north = Tea.objects.create(
            name="Северный улун",
            place_of_purchase="магазин",
            tea_type="oolongNF",
        )
        south = Tea.objects.create(
            name="Южный улун",
            place_of_purchase="магазин",
            tea_type="oolongSF",
        )
        response = self.client.get(reverse("index"), {"group": "oolong"})
        ids = [tea.pk for tea in response.context["teas"]]
        self.assertIn(north.pk, ids)
        self.assertIn(south.pk, ids)
        self.assertNotIn(self.tea.pk, ids)

    def test_filter_options_have_no_duplicates_or_empty_regions(self):
        # Два сорта в одном регионе не должны давать две одинаковые строки.
        Tea.objects.create(
            name="Ещё чжэцзянский",
            place_of_purchase="магазин",
            tea_type="green",
            place_of_harvest="Zhejiang",
        )
        Tea.objects.create(
            name="Габа",
            place_of_purchase="магазин",
            tea_type="oolongGaba",
            place_of_harvest="Taiwan",
        )
        options = self.client.get(reverse("index")).context["filter_options"]
        zhejiang = [
            item for item in options["regions"] if item["code"] == "Zhejiang"
        ]
        self.assertEqual(len(zhejiang), 1)

        # При выбранном улуне Чжэцзян (только зелёные сорта) недоступен.
        options = self.client.get(
            reverse("index"), {"group": "oolong"}
        ).context["filter_options"]
        codes = {item["code"] for item in options["regions"]}
        self.assertIn("Taiwan", codes)
        self.assertNotIn("Zhejiang", codes)

    def test_types_page_shows_only_main_groups(self):
        Tea.objects.create(
            name="Габа",
            place_of_purchase="магазин",
            tea_type="oolongGaba",
        )
        response = self.client.get(reverse("types"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/types.html")
        self.assertEqual(response.context["total"], 2)
        groups = {group["key"]: group for group in response.context["groups"]}
        self.assertEqual(groups["oolong"]["total"], 1)
        self.assertEqual(groups["green"]["total"], 1)
        self.assertContains(response, "Зелёный")
        self.assertContains(response, "?group=green")
        self.assertContains(response, "catalog/types/green.jpg")
        self.assertContains(response, "В наличии")
        self.assertContains(response, "смотреть")
        self.assertNotContains(response, "type-card-count")
        self.assertNotContains(response, "type-card-bar")
        # На обзоре нет конкретных сортов.
        self.assertNotContains(response, "Лун Цзин")

    def test_types_page_splits_puer_and_hides_flavored_section(self):
        shu = Tea.objects.create(
            name="Шу пуэр",
            place_of_purchase="магазин",
            tea_type="puerSHU",
        )
        shen = Tea.objects.create(
            name="Шен пуэр",
            place_of_purchase="магазин",
            tea_type="puerSHEN",
        )
        Tea.objects.create(
            name="Чай с бергамотом",
            place_of_purchase="магазин",
            tea_type="flavored",
        )
        Tea.objects.create(
            name="Матча",
            place_of_purchase="магазин",
            tea_type="matcha",
        )

        response = self.client.get(reverse("types"))
        groups = {group["key"]: group for group in response.context["groups"]}
        # Пуэр разделён на шу и шен: общей карточки «Пуэр» больше нет.
        self.assertNotIn("puer", groups)
        self.assertEqual(groups["puerSHU"]["label"], "Шу Пуэр")
        self.assertEqual(groups["puerSHEN"]["label"], "Шен Пуэр")
        self.assertEqual(groups["puerSHU"]["total"], 1)
        self.assertEqual(groups["puerSHEN"]["total"], 1)
        # Разделы «Матча» и «Ароматизированный» сняты с витрины, но сорта
        # остаются в счёте коллекции и доступны в «Всех сортах».
        self.assertNotIn("matcha", groups)
        self.assertNotIn("flavored", groups)
        self.assertEqual(response.context["total"], 5)
        self.assertContains(response, "catalog/types/puerSHU.jpg")
        self.assertContains(response, "catalog/types/puerSHEN.jpg")
        self.assertContains(response, 'width="800" height="800"')
        # Ссылки на фото версионированы: иначе браузер неделю показывал бы
        # старый снимок по тому же адресу.
        self.assertRegex(
            response.content.decode(),
            r"catalog/types/puerSHU\.jpg\?v=\d+",
        )
        self.assertRegex(
            response.content.decode(),
            r"catalog/types/all\.jpg\?v=\d+",
        )

        # Восьмой слот — «Все сорта»: ссылка на всю витрину и счёт коллекции.
        self.assertEqual(groups["all"]["label"], "Все сорта")
        self.assertEqual(groups["all"]["url"], reverse("index"))
        self.assertEqual(groups["all"]["total"], 5)
        self.assertContains(response, "catalog/types/all.jpg")
        self.assertContains(response, "5 сортов в коллекции")

        # Ссылка «смотреть» ведёт в свою половину пуэра.
        response = self.client.get(reverse("index"), {"group": "puerSHU"})
        self.assertEqual(
            [tea.pk for tea in response.context["teas"]], [shu.pk]
        )
        self.assertNotIn(shen.pk, [tea.pk for tea in response.context["teas"]])

    def test_catalog_button_leads_to_types_page(self):
        response = self.client.get(reverse("index"))
        self.assertContains(response, f'href="{reverse("types")}"')
        self.assertContains(response, "Каталог")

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


@override_settings(STORAGES=IN_MEMORY_STORAGES)
class UploadPageTests(TestCase):
    """Служебная страница загрузки обложки и галереи."""

    def setUp(self):
        self.tea = Tea.objects.create(
            name="Лун Цзин",
            place_of_purchase="Чайный дом",
            tea_type="green",
        )
        self.staff = get_user_model().objects.create_user(
            username="uploader",
            password="secret",
            is_staff=True,
        )

    def test_anonymous_gets_login_link_instead_of_upload(self):
        response = self.client.get(reverse("index"))
        self.assertNotContains(response, 'href="/upload/"')
        self.assertContains(response, "/accounts/login/?next=/upload/")

    def test_anonymous_is_redirected_to_site_login(self):
        response = self.client.get(reverse("upload"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)
        self.assertIn("next=/upload/", response.url)

    def test_staff_opens_upload_page(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("upload"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalog/upload.html")
        self.assertContains(response, "Загрузка изображений")

    def test_catalog_owner_opens_upload_page_with_preset_tea(self):
        owner = get_user_model().objects.create_user(
            username="owner",
            password="secret",
        )
        self.tea.owner = owner
        self.tea.save(update_fields=["owner"])
        self.client.force_login(owner)
        response = self.client.get(f"{reverse('upload')}?tea={self.tea.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].initial["tea_id"], self.tea.pk)
        self.assertEqual(response.context["tea"], self.tea)
        self.assertContains(response, self.tea.name)

    @override_settings(DEPLOYMENT_MODE="cloud")
    def test_other_user_cannot_upload_to_foreign_tea(self):
        owner = get_user_model().objects.create_user(
            username="owner2",
            password="secret",
        )
        self.tea.owner = owner
        self.tea.save(update_fields=["owner"])
        stranger = get_user_model().objects.create_user(
            username="stranger",
            password="secret",
        )
        self.client.force_login(stranger)
        response = self.client.post(
            reverse("upload"),
            {"tea_id": self.tea.pk, "photo": png_upload("x.png")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "не найден")
        self.tea.refresh_from_db()
        self.assertFalse(self.tea.photo)

    def test_upload_cover_and_multiple_gallery_images(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("upload"),
            {
                "tea_id": self.tea.pk,
                "photo": png_upload("cover.png"),
                "images": [
                    png_upload("one.png"),
                    png_upload("two.png"),
                ],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.tea.refresh_from_db()
        self.assertTrue(self.tea.photo)
        self.assertEqual(self.tea.images.count(), 2)
        self.assertEqual(response.context["result"]["created"], 2)
        self.assertTrue(response.context["result"]["cover"])
        self.assertContains(response, "Обложка обновлена")

    def test_missing_tea_id_reports_error(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("upload"), {"tea_id": 999999}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "не найден")
        self.assertEqual(TeaImage.objects.count(), 0)

    def test_non_image_gallery_file_is_skipped(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse("upload"),
            {
                "tea_id": self.tea.pk,
                "images": [
                    SimpleUploadedFile(
                        "notes.txt",
                        b"not an image",
                        content_type="text/plain",
                    )
                ],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(TeaImage.objects.count(), 0)
        self.assertEqual(response.context["result"]["created"], 0)
        self.assertEqual(response.context["result"]["skipped"], ["notes.txt"])


class TeaArtTests(TestCase):
    """Общая графика: десктоп и сайт должны получать один и тот же рисунок."""

    def test_stock_photo_size_and_motif_mapping(self):
        from shared.art import MOTIF_TITLES, motif_for_type, stock_photo

        image = stock_photo("puerSHU", 320, 240)
        self.assertEqual(image.size, (320, 240))
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(motif_for_type("oolongGaba"), "oolong")
        # Идентификатор сцены можно передать вместо кода типа — без двойного
        # преобразования (иначе «puer» превращался бы в «other»).
        self.assertEqual(motif_for_type("oolong"), "oolong")
        self.assertEqual(motif_for_type(None), "other")
        self.assertEqual(len(MOTIF_TITLES), 9)

    def test_stock_photo_is_single_and_can_be_gray(self):
        from shared.art import stock_photo

        colored = stock_photo("green", 120, 90)
        other_type = stock_photo("puerSHU", 120, 90)
        self.assertEqual(colored.tobytes(), other_type.tobytes())

        gray = stock_photo("green", 120, 90, unavailable=True)
        red, green, blue = gray.getpixel((60, 45))
        self.assertEqual((red, green, blue), (red, red, red))

    def test_icon_is_transparent_where_empty(self):
        from shared.art import icon

        image = icon("leaf", 24, "#2A3122")
        self.assertEqual(image.size, (24, 24))
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.getpixel((0, 0))[3], 0)
        colors = image.getcolors(maxcolors=24 * 24) or []
        self.assertTrue(
            any(alpha > 200 for _count, (_r, _g, _b, alpha) in colors)
        )

    def test_icon_symbols_cover_all_icons(self):
        from shared.art import ICONS, icon_symbols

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
        from shared.format import format_mark, format_price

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
        from shared.brand import logo_image

        image = logo_image(64)
        self.assertIsNotNone(image)
        self.assertEqual(image.size, (64, 64))
        self.assertEqual(image.mode, "RGBA")

    def test_brand_assets_exist_for_site(self):
        from django.conf import settings
        from shared.brand import BRAND_ASSETS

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
        self.assertContains(response, "Чайная кладовая")
        self.assertNotContains(response, "Чайный учёт")
        # Оценка на карточке — глиф «★», как в карточном клиенте.
        self.assertContains(response, "★")

    def test_detail_uses_brand_logo(self):
        from Catalog.models import Tea

        tea = Tea.objects.create(name="Да Хун Пао", tea_type="oolongNF")
        response = self.client.get(reverse("detail", args=[tea.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "catalog/brand/favicon.png")
        self.assertContains(response, "Чайная кладовая")
