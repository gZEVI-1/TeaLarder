"""Карточный десктоп-клиент «Чайного учёта» (наработка для клиентской части).

Административный интерфейс с таблицей живёт в desktop/table.py;
этот модуль остаётся как карточная витрина и источник общего
транспортного слоя (TeaApi, ApiError, PageResult).

Запуск из корня проекта:
    python manage.py runserver
    python -m desktop
"""
import base64
import io
import logging
import math
import mimetypes
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox
from collections import OrderedDict
from dataclasses import dataclass
from functools import cmp_to_key, lru_cache
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import customtkinter as ctk
import requests
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from shared.art import icon as art_icon
from shared.art import stock_photo
from shared.brand import (
    BOOSTY_URL,
    BRAND_NAME,
    BRAND_TAGLINE,
    GITHUB_URL,
    apply_window_icon,
    logo_image,
)
from shared.format import format_mark, format_price
from shared.tls import verify as tls_verify
from desktop.widgets import MultiSelectDropdown

# .env читаем до BASE_URL: адрес API и учётные данные берутся из него,
# а не только из окружения процесса.
ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(ENV_PATH)

APP_TITLE = BRAND_NAME
# Адрес API. Задаётся TEA_BASE_URL в .env или окружении:
# локально — http://127.0.0.1:8000, сервер — https://tea-larder.duckdns.org.
BASE_URL = os.getenv("TEA_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API_TEAS_URL = f"{BASE_URL}/api/teas/"
API_IMAGES_URL = f"{BASE_URL}/api/tea-images/"
REQUEST_TIMEOUT = 10.0


def _resolve_tls_verify():
    """Системные CA + свои CA (TEA_CA_BUNDLE, сертификат поставки).

    См. ``shared.tls``: доверять только самоподписанному сертификату нельзя —
    после перехода сервера на настоящий сертификат клиент ломался.
    """
    return tls_verify()


# Один и тот же режим проверки TLS для API, фото и галереи.
TLS_VERIFY = _resolve_tls_verify()

FONT = "Segoe UI"
COLOR_BG = "#F6F0E3"
COLOR_SURFACE = "#FDFAF2"
COLOR_TEXT = "#2A3122"
COLOR_MUTED = "#847D6B"
COLOR_BORDER = "#E7DDC9"
COLOR_ACCENT = "#5F7534"
COLOR_ACCENT_HOVER = "#4C5F29"
COLOR_SOFT = "#EFF0DF"
COLOR_DANGER = "#A23B2A"
COLOR_WARN = "#B9822E"
COLOR_MARK = "#A7771F"
COLOR_CHIP = "#EDE6D6"
COLOR_CHIP_HOVER = "#E1D7C2"
COLOR_UNAVAILABLE = "#948D7B"
COLOR_ERROR_SOFT = "#F8E7E2"
COLOR_SCROLL = "#D9CDB7"
COLOR_SCROLL_HOVER = "#C7B99F"

LOGO_SIZE = 42

CARD_MIN_WIDTH = 210
CARD_GAP = 14
PAGE_SIZE = 18

# Ширина карточки квантуется шагом: при ресайзе окна кэш картинок
# (ключ = точные пиксели) переиспользуется вместо пересчёта каждого фото.
CARD_SIZE_STEP = 16
CARD_PHOTO_RADIUS = 12
DETAIL_IMAGE_WIDTH = 480
DETAIL_IMAGE_HEIGHT = 480
DETAIL_PHOTO_RADIUS = 16

RESIZE_DEBOUNCE_MS = 150
SEARCH_DEBOUNCE_MS = 250
WHEEL_DEBOUNCE_MS = 120
RENDER_BUDGET_MS = 24
# after_idle не отдаёт управление циклу событий: цепочка порций выполнялась
# целиком внутри одного update() и окно замирало на секунды. after(1) даёт
# Tk обработать перерисовку между порциями.
RENDER_YIELD_MS = 1
UI_DRAIN_MS = 16

RAW_PHOTO_SIZE = (640, 640)
RAW_PHOTO_CACHE_LIMIT = 48
PREPARED_CACHE_LIMIT = 160
IMAGE_CACHE_LIMIT = 120
# PhotoImage для нативных canvas'ов карточек: ~200×130 RGBA на запись.
NATIVE_IMAGE_CACHE_LIMIT = 160

# Карточная витрина грузит каталог прогрессивно. 20 записей на страницу —
# это слишком много round-trip'ов: 2000 сортов = 100 последовательных
# запросов. 100 записей всё ещё быстро отдаются и в 5 раз сокращают сеть.
STREAM_PAGE_SIZE = 100

LOGGER = logging.getLogger("desktop_admin")
_MISSING = object()

# Боковая панель сортировки: поле, подпись, иконка, по убыванию по умолчанию.
# Оставлены только цена, оценка и свежесть (дата создания). Наличие — отдельный
# тумблер, тип/регион/год — фильтры-выпадающие списки. Базовая сортировка
# «в наличии — впереди» не показывается и не подписывается.
# (ключ, подпись, иконка, по убыванию по умолчанию)
SORT_OPTIONS = (
    ("created_at", "Свежесть", "refresh", True),
    ("price", "Цена", "tag", False),
    ("mark", "Оценка", "star", True),
)
SORT_LABELS = {key: label for key, label, _icon, _reverse in SORT_OPTIONS}
SORT_ICONS = {key: icon for key, _label, icon, _reverse in SORT_OPTIONS}
SORT_DEFAULTS = {
    key: reverse for key, _label, _icon, reverse in SORT_OPTIONS
}
DEFAULT_SORTS = (("created_at", True),)
MAX_SORTS = 3
SIDEBAR_WIDTH = 246

_ICON_CACHE: dict[tuple[str, int, str], ctk.CTkImage] = {}


def ctk_icon(
    name: str,
    size: int = 18,
    color: str = COLOR_TEXT,
) -> ctk.CTkImage | None:
    """Иконка shared.art → CTkImage. Ссылки держим здесь: Tk не хранит Python-объект."""
    key = (name, size, color)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    picture = art_icon(name, size, color)
    if picture is None:
        return None
    image = ctk.CTkImage(light_image=picture, size=(size, size))
    _ICON_CACHE[key] = image
    return image

TEA_TYPE_LABELS = {
    "white": "Белый",
    "green": "Зеленый",
    "matcha": "Матча",
    "yellow": "Желтый",
    "oolongNF": "Улун северо-фуцзяньский",
    "oolongSF": "Улун южно-фуцзяньский",
    "oolongGD": "Улун гуаньдунский",
    "oolongTW": "Улун тайваньский",
    "oolongGaba": "Улун габа",
    "red": "Красный",
    "black": "Хэй Ча",
    "puerSHU": "Шу Пуэр",
    "puerSHEN": "Шен Пуэр",
    "herbal": "Травяной",
    "flavored": "Ароматизированный",
    "other": "Другое",
}

REGION_LABELS = {
    "China": "Китай",
    "Anhui": "Аньхой",
    "Fujian": "Фуцзянь",
    "Guangdong": "Гуандун",
    "Guangxi": "Гуанси",
    "Hainan": "Хайнань",
    "Hebei": "Хэбэй",
    "Henan": "Хэнань",
    "Hubei": "Хубэй",
    "Hunan": "Хунань",
    "Jiangsu": "Цзянсу",
    "Jiangxi": "Цзянси",
    "Qinghai": "Цинхай",
    "Shandong": "Шаньдун",
    "Shanxi": "Шаньси",
    "Sichuan": "Сычуань",
    "Taiwan": "Тайвань",
    "Yunnan": "Юньнань",
    "Zhejiang": "Чжэцзян",
    "Sri Lanka": "Шри-Ланка",
    "Nepal": "Непал",
    "Japan": "Япония",
    "India": "Индия",
    "Assam": "Ассам",
    "Kenya": "Кения",
    "Russia": "Россия",
    "Other": "Другое",
}


def load_credentials() -> tuple[str, str]:
    """Читает TEA_API_USER / TEA_API_PASSWORD из .env или окружения."""
    load_dotenv(ENV_PATH)
    username = os.getenv("TEA_API_USER", "").strip()
    password = os.getenv("TEA_API_PASSWORD", "").strip()
    if not username or not password:
        raise ValueError(
            "Не найдены TEA_API_USER / TEA_API_PASSWORD в .env или окружении."
        )
    return username, password


def build_session(username: str = "", password: str = "") -> requests.Session:
    """Сессия с JSON-Accept, Basic-учётными данными и настройкой TLS."""
    session = requests.Session()
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "TeaAdminDesktop/0.1",
    })
    session.verify = TLS_VERIFY
    if username and password:
        session.auth = (username, password)
    return session


class LoadError(RuntimeError):
    """Ошибка загрузки с сообщением, готовым для статус-строки."""


@dataclass(frozen=True)
class PageResult:
    """Одна страница /api/teas/ вместе с метаданными пагинации."""

    items: list[dict]
    count: int
    next_page: int | None = None
    previous_page: int | None = None


class ApiError(RuntimeError):
    """Единая ошибка транспортного слоя.

    status — HTTP-код или None для сетевой ошибки;
    field_errors — ошибки валидации DRF в виде {"поле": ["сообщение"]};
    payload — сырое тело ответа, нужно только для отладки.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        field_errors: dict[str, list[str]] | None = None,
        payload: dict | list | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.field_errors = field_errors or {}
        self.payload = payload


def _page_from_url(url: str | None) -> int | None:
    """Достаёт номер страницы из абсолютного URL вида ...?page=2."""
    if not url:
        return None
    values = parse_qs(urlparse(url).query).get("page")
    if not values:
        return None
    try:
        return int(values[0])
    except (TypeError, ValueError):
        return None


class TeaApi:
    """HTTP-слой над /api/teas/: CRUD, выборки и разбор ошибок DRF.

    Не знает ничего о Tkinter. Любую неудачу приводит к ApiError,
    чтобы вызывающий код обрабатывал ровно один тип исключения.
    """

    def __init__(
        self,
        session: requests.Session,
        base_url: str | None = None,
        timeout: float = REQUEST_TIMEOUT,
    ) -> None:
        self.session = session
        # Нельзя делать API_TEAS_URL значением по умолчанию: он вычисляется
        # при импорте, а в exe адрес сервера становится известен позже
        # (apply_base_url после выбора режима). Иначе облако ходило на
        # http://127.0.0.1:8000 и показывало «Сервер недоступен».
        self.base_url = (base_url or API_TEAS_URL).rstrip("/") + "/"
        self.timeout = timeout

    # ---------- HTTP ----------

    def _url(self, tea_id: int | None = None) -> str:
        if tea_id is None:
            return self.base_url
        return f"{self.base_url}{tea_id}/"

    def _decode(self, response: requests.Response) -> dict | list | None:
        """JSON или None. 204 и HTML-страницы ошибок не должны ронять клиента."""
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            return None

    @staticmethod
    def _field_errors(data: dict) -> dict[str, list[str]]:
        """Нормализует ответ 400 DRF: {"поле": ["текст"]}."""
        errors: dict[str, list[str]] = {}
        for key, value in data.items():
            if key == "detail":
                continue
            errors[key] = (
                [str(item) for item in value]
                if isinstance(value, list)
                else [str(value)]
            )
        return errors

    def _build_error(
        self,
        response: requests.Response,
        data: dict | list | None,
    ) -> ApiError:
        status = response.status_code
        field_errors = self._field_errors(data) if isinstance(data, dict) else {}
        detail = data.get("detail") if isinstance(data, dict) else None

        if status == 400:
            message = "Сервер отклонил данные: проверьте поля."
        elif status == 401:
            message = "Ошибка авторизации (401). Проверьте логин и пароль."
        elif status == 403:
            message = "Доступ запрещён (403). Проверьте логин и пароль."
        elif status == 404:
            message = "Запись не найдена (404)."
        elif status == 405:
            message = "Метод не поддерживается сервером (405)."
        elif status >= 500:
            message = f"Ошибка сервера (HTTP {status})."
        else:
            message = f"Неожиданный ответ сервера (HTTP {status})."

        if detail:
            message = f"{message} Сервер: {detail}"

        return ApiError(
            message,
            status=status,
            field_errors=field_errors,
            payload=data,
        )

    def _request(self, method: str, url: str, **kwargs) -> dict | list | None:
        """Единственное место, где выполняются HTTP-запросы."""
        try:
            response = self.session.request(
                method,
                url,
                timeout=self.timeout,
                **kwargs,
            )
        except requests.exceptions.Timeout as exc:
            raise ApiError(f"Сервер не ответил за {self.timeout:g} с") from exc
        except requests.exceptions.ConnectionError as exc:
            raise ApiError(f"Сервер недоступен: {self.base_url}") from exc
        except requests.exceptions.RequestException as exc:
            raise ApiError(f"Ошибка запроса: {exc}") from exc

        if response.status_code == 204:
            return None

        data = self._decode(response)

        if 200 <= response.status_code < 300:
            if data is None and response.content:
                raise ApiError(
                    "Ответ сервера не является JSON.",
                    status=response.status_code,
                )
            return data

        raise self._build_error(response, data)

    @staticmethod
    def _as_object(data: dict | list | None, what: str) -> dict:
        if not isinstance(data, dict):
            raise ApiError(f"Сервер вернул не объект {what}.", payload=data)
        return data

    # ---------- CRUD ----------

    def list_teas(self, page: int = 1, page_size: int | None = None) -> PageResult:
        params: dict[str, int] = {"page": page}
        if page_size is not None:
            # Catalog.pagination.TeaPagination ограничивает размер 500.
            params["page_size"] = page_size
        data = self._request("GET", self.base_url, params=params)
        if isinstance(data, list):  # пагинацию могут отключить на сервере
            return PageResult(items=data, count=len(data))
        if not isinstance(data, dict):
            raise ApiError("Неожиданный формат ответа списка.", payload=data)
        if "results" not in data and "count" not in data:
            # Похоже, URL указывает не на коллекцию (например, на API-root).
            raise ApiError("Ответ не похож на страницу списка.", payload=data)
        results = data.get("results")
        items = results if isinstance(results, list) else []
        count = data.get("count")
        return PageResult(
            items=items,
            count=count if isinstance(count, int) else len(items),
            next_page=_page_from_url(data.get("next")),
            previous_page=_page_from_url(data.get("previous")),
        )

    def get_tea(self, tea_id: int) -> dict:
        data = self._request("GET", self._url(tea_id))
        return self._as_object(data, "сорта")

    @staticmethod
    def _form_value(value) -> str:
        """Значение для multipart/form-data: bool DRF ждёт как true/false."""
        if value is True:
            return "true"
        if value is False:
            return "false"
        if value is None:
            return ""
        return str(value)

    def create_tea(self, payload: dict, *, files: dict | None = None) -> dict:
        """POST /api/teas/.

        Без ``files`` уходит JSON. С ``files`` — multipart/form-data:
        так загружается ``photo`` вместе с остальными полями.
        """
        if files:
            data = {
                key: self._form_value(value) for key, value in payload.items()
            }
            result = self._request(
                "POST", self.base_url, data=data, files=files
            )
        else:
            result = self._request("POST", self.base_url, json=payload)
        return self._as_object(result, "созданного сорта")

    def update_tea(
        self,
        tea_id: int,
        payload: dict,
        *,
        partial: bool = True,
        files: dict | None = None,
    ) -> dict:
        """PATCH/PUT сорта; файлы уходят multipart/form-data.

        ``photo`` заменяется только multipart-запросом; очистка — JSON
        ``{"photo": null}`` (TeaSerializer объявляет allow_null=True).
        """
        method = "PATCH" if partial else "PUT"
        if files:
            data = {
                key: self._form_value(value) for key, value in payload.items()
            }
            result = self._request(
                method, self._url(tea_id), data=data, files=files
            )
        else:
            result = self._request(method, self._url(tea_id), json=payload)
        return self._as_object(result, "обновлённого сорта")

    def delete_tea(self, tea_id: int) -> None:
        self._request("DELETE", self._url(tea_id))

    # ---------- галерея TeaImage ----------

    def list_images(self, tea_id: int) -> list[dict]:
        """GET /api/tea-images/?tea=<id> — галерея одного сорта."""
        data = self._request(
            "GET", API_IMAGES_URL, params={"tea": int(tea_id)}
        )
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            return data["results"]
        raise ApiError("Неожиданный формат ответа галереи.", payload=data)

    def create_image(self, tea_id: int, path: Path) -> dict:
        """POST /api/tea-images/ (multipart: tea + image)."""
        content_type = (
            mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        )
        with path.open("rb") as handle:
            files = {"image": (path.name, handle, content_type)}
            result = self._request(
                "POST",
                API_IMAGES_URL,
                data={"tea": str(int(tea_id))},
                files=files,
            )
        return self._as_object(result, "изображения")

    def create_image_bytes(
        self,
        tea_id: int,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> dict:
        """Создание изображения из уже скачанных байтов (копирование)."""
        content_type = (
            content_type or mimetypes.guess_type(filename)[0]
            or "application/octet-stream"
        )
        files = {"image": (filename, content, content_type)}
        result = self._request(
            "POST",
            API_IMAGES_URL,
            data={"tea": str(int(tea_id))},
            files=files,
        )
        return self._as_object(result, "изображения")

    def delete_image(self, image_id: int) -> None:
        self._request("DELETE", f"{API_IMAGES_URL}{int(image_id)}/")

    def fetch_media(self, url: str) -> bytes:
        """Скачивает изображение по URL (для копирования/превью)."""
        try:
            response = self.session.get(url, timeout=self.timeout)
        except requests.exceptions.Timeout as exc:
            raise ApiError(f"Изображение не загрузилось за {self.timeout:g} с") from exc
        except requests.exceptions.RequestException as exc:
            raise ApiError(f"Не удалось скачать изображение: {exc}") from exc
        if response.status_code != 200:
            raise ApiError(
                f"Изображение недоступно (HTTP {response.status_code}).",
                status=response.status_code,
            )
        return response.content

    # ---------- выборки (@action) ----------

    def _list_action(self, name: str) -> list[dict]:
        data = self._request("GET", f"{self.base_url}{name}/")
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            return data["results"]
        raise ApiError(
            f"Неожиданный формат ответа выборки «{name}».",
            payload=data,
        )

    def list_available(self) -> list[dict]:
        return self._list_action("available")

    def list_unavailable(self) -> list[dict]:
        return self._list_action("unavailable")

    def list_new(self) -> list[dict]:
        return self._list_action("new")

    def list_available_old(self) -> list[dict]:
        return self._list_action("available_old")


def fetch_teas_stream(
    session: requests.Session,
    timeout: float = REQUEST_TIMEOUT,
):
    """Отдаёт пары (items, total) по мере поступления страниц /api/teas/.

    Карточная версия идёт страницами по ``STREAM_PAGE_SIZE``: прогрессивная
    отрисовка остаётся, но число сетевых round-trip'ов меньше. Админ-таблица
    забирает каталог одним запросом с page_size=500 (см.
    desktop.table.fetch_all).
    """
    api = TeaApi(session, timeout=timeout)
    page_number = 1

    while True:
        try:
            page = api.list_teas(page_number, page_size=STREAM_PAGE_SIZE)
        except ApiError as exc:
            raise LoadError(exc.message) from exc

        if not page.items:
            return

        yield page.items, page.count

        if page.next_page is None:
            return
        if page.next_page == page_number:
            raise LoadError("Сервер вернул ссылку на ту же страницу.")
        page_number = page.next_page


def media_url(value: str | None) -> str | None:
    if not value:
        return None
    if value.startswith(("http://", "https://")):
        return value
    return urljoin(BASE_URL + "/", value)


def plural_tea(count: int) -> str:
    tail = abs(count) % 100
    if 11 <= tail <= 14:
        return "чаёв"
    tail %= 10
    if tail == 1:
        return "чай"
    if 2 <= tail <= 4:
        return "чая"
    return "чаёв"


def shorten(value: str | None, limit: int) -> str:
    text = " ".join((value or "").split())
    if not text:
        return "—"
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def to_number(value) -> float | None:
    """Число из ответа API («12.50») или None, если значения нет."""
    if value is None:
        return None
    text = str(value).replace(",", ".").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_date(value: str | None) -> str:
    parsed = parse_datetime(value)
    return parsed.strftime("%d.%m.%Y") if parsed else "—"


@lru_cache(maxsize=64)
def rounded_mask(width: int, height: int, radius: int) -> Image.Image:
    scale_factor = 4
    mask = Image.new("L", (width * scale_factor, height * scale_factor), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(
        (0, 0, width * scale_factor - 1, height * scale_factor - 1),
        radius=radius * scale_factor,
        fill=255,
    )
    return mask.resize((width, height), Image.Resampling.LANCZOS)


def cover_image(
    image: Image.Image,
    width: int,
    height: int,
    radius: int = 0,
) -> Image.Image:
    image = ImageOps.exif_transpose(image).convert("RGB")
    scale = max(width / image.width, height / image.height)
    resized_width = max(width, int(image.width * scale + 0.5))
    resized_height = max(height, int(image.height * scale + 0.5))
    resized = image.resize((resized_width, resized_height), Image.Resampling.LANCZOS)
    left = (resized_width - width) // 2
    top = (resized_height - height) // 2
    result = resized.crop((left, top, left + width, top + height)).convert("RGBA")

    if radius > 0:
        result.putalpha(rounded_mask(width, height, radius))

    return result


@lru_cache(maxsize=32)
def placeholder_photo(width: int, height: int) -> Image.Image:
    """Серое стоковое изображение для чаёв без фотографии."""
    width = max(1, int(width))
    height = max(1, int(height))
    scale = 2
    canvas_width = width * scale
    canvas_height = height * scale
    image = Image.new("RGB", (canvas_width, canvas_height), "#EAE4D6")
    draw = ImageDraw.Draw(image)

    top = (246, 242, 232)
    bottom = (219, 211, 194)
    # Градиент строим в 1 px шириной и растягиваем: в разы дешевле, чем
    # canvas_height отдельных draw.line в главном потоке.
    gradient = Image.new("RGB", (1, canvas_height))
    gradient_pixels = gradient.load()
    for y in range(canvas_height):
        ratio = y / max(1, canvas_height - 1)
        gradient_pixels[0, y] = tuple(
            int(start + (end - start) * ratio)
            for start, end in zip(top, bottom)
        )
    image.paste(
        gradient.resize((canvas_width, canvas_height), Image.Resampling.BILINEAR),
        (0, 0),
    )

    center_x = canvas_width / 2
    center_y = canvas_height / 2
    glow = min(canvas_width, canvas_height) * 0.42
    draw.ellipse(
        (center_x - glow, center_y - glow, center_x + glow, center_y + glow),
        fill=(239, 235, 224),
    )

    leaf_length = min(canvas_width, canvas_height) * 0.52
    leaf_width = leaf_length * 0.46
    angle = math.radians(-24)
    cos_angle = math.cos(angle)
    sin_angle = math.sin(angle)

    def rotate(x: float, y: float) -> tuple[float, float]:
        return (
            center_x + x * cos_angle - y * sin_angle,
            center_y + x * sin_angle + y * cos_angle,
        )

    upper: list[tuple[float, float]] = []
    lower: list[tuple[float, float]] = []
    steps = 60
    for step in range(steps + 1):
        ratio = step / steps
        x = (ratio - 0.5) * leaf_length
        half = (leaf_width / 2) * math.sin(math.pi * ratio)
        upper.append(rotate(x, -half))
        lower.append(rotate(x, half))
    draw.polygon(upper + lower[::-1], fill=(166, 175, 110))

    vein_width = max(2, scale * 2)
    draw.line(
        (rotate(-leaf_length * 0.46, 0), rotate(leaf_length * 0.46, 0)),
        fill=(137, 147, 82),
        width=vein_width,
    )
    draw.line(
        (rotate(-leaf_length * 0.44, 0), rotate(-leaf_length * 0.62, 0)),
        fill=(137, 147, 82),
        width=vein_width,
    )

    image = image.resize((width, height), Image.Resampling.LANCZOS)
    return image.convert("RGBA")


class TeaAdminApp(ctk.CTk):
    def __init__(
        self,
        session: requests.Session,
        config: dict | None = None,
        account: dict | None = None,
    ) -> None:
        super().__init__()
        from desktop.clipboard import install as install_clipboard

        apply_window_icon(self)
        install_clipboard(self)
        self.session = session
        self.client_config = config or {}
        self.account = account
        self.title(APP_TITLE)
        self.geometry("1060x680")
        self.minsize(900, 560)
        self.resizable(True, True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # Модель коллекции: список для счётчиков + индексы для поиска и порядка.
        self._teas: list[dict] = []
        self._by_id: dict[str, dict] = {}
        self._order: list[str] = []
        self._order_dirty = False
        self._sort_key: dict[str, dict[str, object]] = {}
        self._haystack: dict[str, str] = {}
        self._is_new: dict[str, bool] = {}
        self._fresh_after = datetime.now(timezone.utc) - timedelta(days=30)
        self._active_query = ""

        self._card_widgets: dict[str, ctk.CTkFrame] = {}
        self._card_parts: dict[str, dict] = {}
        self._last_visible: set[str] = set()
        self._state_frame: ctk.CTkFrame | None = None
        # Фильтры: наличие — тумблер, остальное — списки с множественным
        # выбором (issue #33): например, «Шу Пуэр» и «Шен Пуэр» сразу.
        self._only_available = False
        self._only_new = False
        self._type_filter: set[str] = set()
        self._region_filter: set[str] = set()
        self._year_filter: set[int] = set()
        self._busy = False
        self._load_token = 0
        self._last_error: str | None = None
        self._columns = 0
        self._card_width = 0
        self._relayout_job = None
        self._search_job = None
        self._render_job = None
        self._render_token = 0
        self._rendered_once = False
        self._placed_count = 0
        self._placing = False
        self._placing_token = 0
        self._wheel_job = None
        self._loading_more = False
        self._shown = PAGE_SIZE
        self._total_filtered = 0
        self._footer: ctk.CTkFrame | None = None
        self._footer_button: ctk.CTkButton | None = None
        self._details_window: ctk.CTkToplevel | None = None
        self._detail_widgets: dict = {}

        # Сортировка карточек: список критериев по приоритету.
        self._sorts: list[tuple[str, bool]] = list(DEFAULT_SORTS)
        self._criteria_frame: ctk.CTkFrame | None = None
        self._count_label: ctk.CTkLabel | None = None

        self._photos: OrderedDict[str, Image.Image | None] = OrderedDict()
        self._raw_locks: dict[str, threading.Lock] = {}
        self._photo_pending: dict[tuple[str, int, int], list] = {}
        self._prepared: OrderedDict[tuple[str, int, int], Image.Image | None] = OrderedDict()
        self._image_cache: OrderedDict[tuple, ctk.CTkImage] = OrderedDict()
        # То же, но в виде tk.PhotoImage для нативных canvas'ов карточек.
        self._native_images: OrderedDict[tuple, ImageTk.PhotoImage] = OrderedDict()
        # Подложки/заглушки/бейджи: их немного и они не должны вытесняться
        # фотографиями из LRU-кэша.
        self._static_images: dict[tuple, ImageTk.PhotoImage] = {}
        self._photo_queue: queue.Queue[tuple | None] = queue.Queue()
        self._photo_lock = threading.Lock()
        self._photo_epoch = 0
        self._photo_visibility_job = None
        self._photo_scan_retries = 0
        self._ui_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._drain_job = None
        self._closing = False

        for index in range(4):
            threading.Thread(
                target=self._photo_worker,
                daemon=True,
                name=f"tea-photo-{index}",
            ).start()

        self._build_ui()
        self.after(UI_DRAIN_MS, self._drain_ui_queue)
        self.after(150, self.refresh_status)

    def _build_ui(self) -> None:
        self.configure(fg_color=COLOR_BG)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color=COLOR_SURFACE, corner_radius=0, height=64)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_propagate(False)
        header.grid_columnconfigure(1, weight=1)

        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=0, padx=(20, 12), pady=12, sticky="w")

        logo_picture = logo_image(LOGO_SIZE)
        if logo_picture is not None:
            self._logo_asset = logo_picture
            self._logo_ctk = ctk.CTkImage(
                light_image=logo_picture,
                size=(LOGO_SIZE, LOGO_SIZE),
            )
            logo = ctk.CTkLabel(
                brand,
                text="",
                image=self._logo_ctk,
                fg_color="transparent",
            )
        else:
            logo = ctk.CTkLabel(
                brand,
                text="Ч",
                width=38,
                height=38,
                corner_radius=12,
                fg_color=COLOR_ACCENT,
                text_color="#FFFFFF",
                font=(FONT, 18, "bold"),
            )
        logo.grid(row=0, column=0, rowspan=2, padx=(0, 10))
        # Клик по логотипу открывает публичный сайт (issue #30).
        logo.configure(cursor="hand2")
        logo.bind("<Button-1>", lambda _event: self._open_site())

        ctk.CTkLabel(
            brand,
            text=BRAND_NAME,
            font=(FONT, 16, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(
            brand,
            text=BRAND_TAGLINE,
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            anchor="w",
        ).grid(row=1, column=1, sticky="w")

        self.search_entry = ctk.CTkEntry(
            header,
            placeholder_text="Поиск: название, тип, регион",
            height=36,
            corner_radius=18,
            border_width=1,
            border_color=COLOR_BORDER,
            fg_color=COLOR_BG,
            text_color=COLOR_TEXT,
            placeholder_text_color=COLOR_MUTED,
            font=(FONT, 12),
        )
        self.search_entry.grid(row=0, column=1, sticky="ew", padx=(4, 12), pady=14)
        # Без textvariable: CTkEntry показывает placeholder только когда
        # переменная не задана. Ловим и набор, и вставку мышью.
        self.search_entry.bind("<KeyRelease>", self._on_search_changed)
        self.search_entry.bind("<Return>", lambda _event: self._apply_search())
        self.search_entry.bind("<Escape>", self._clear_search)

        self.check_button = ctk.CTkButton(
            header,
            text="Проверить снова",
            command=self.refresh_status,
            image=ctk_icon("refresh", 16, "#FFFFFF"),
            compound="left",
            width=158,
            height=36,
            corner_radius=18,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            text_color="#FFFFFF",
            font=(FONT, 12, "bold"),
        )
        self.check_button.grid(row=0, column=2, padx=(0, 8), pady=14)

        self.nav_button = ctk.CTkButton(
            header,
            text="Таблица",
            command=self._open_table,
            width=100,
            height=36,
            corner_radius=18,
            fg_color=COLOR_CHIP,
            hover_color=COLOR_CHIP_HOVER,
            text_color=COLOR_TEXT,
            font=(FONT, 11, "bold"),
        )
        self.nav_button.grid(row=0, column=3, padx=(0, 8), pady=14)

        # Шестерёнка — между переключением вида и аккаунтом (issue #34).
        self.settings_button = ctk.CTkButton(
            header,
            text="",
            image=ctk_icon("gear", 18, COLOR_TEXT),
            command=self._open_settings_menu,
            width=38,
            height=38,
            corner_radius=19,
            fg_color=COLOR_CHIP,
            hover_color=COLOR_CHIP_HOVER,
            text_color=COLOR_TEXT,
        )
        self.settings_button.grid(row=0, column=4, padx=(0, 8), pady=14)

        # Аватар аккаунта — крайняя правая кнопка (issue #34).
        self.account_button = ctk.CTkButton(
            header,
            text=self._account_label(),
            command=self._open_account_menu,
            width=38,
            height=38,
            corner_radius=19,
            fg_color=COLOR_CHIP,
            hover_color=COLOR_CHIP_HOVER,
            text_color=COLOR_TEXT,
            font=(FONT, 13, "bold"),
        )
        self.account_button.grid(row=0, column=5, padx=(0, 20), pady=14)
        self._refresh_account_button()

        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.grid(
            row=1, column=0, columnspan=2, sticky="ew", padx=20, pady=(12, 8)
        )
        toolbar.grid_columnconfigure(6, weight=1)

        filters_box = ctk.CTkFrame(toolbar, fg_color="transparent")
        filters_box.grid(row=0, column=0, columnspan=6, sticky="w")

        self.available_var = tk.BooleanVar(value=False)
        self.available_switch = ctk.CTkSwitch(
            filters_box,
            text="В наличии",
            variable=self.available_var,
            onvalue=True,
            offvalue=False,
            command=self._on_filters_changed,
            width=106,
            height=24,
            switch_width=36,
            switch_height=18,
            fg_color=COLOR_CHIP_HOVER,
            progress_color=COLOR_ACCENT,
            button_color="#FFFFFF",
            button_hover_color=COLOR_SOFT,
            text_color=COLOR_TEXT,
            font=(FONT, 11),
        )
        self.available_switch.grid(row=0, column=0, padx=(0, 10))

        self.new_var = tk.BooleanVar(value=False)
        self.new_switch = ctk.CTkSwitch(
            filters_box,
            text="Новинки",
            variable=self.new_var,
            onvalue=True,
            offvalue=False,
            command=self._on_filters_changed,
            width=92,
            height=24,
            switch_width=36,
            switch_height=18,
            fg_color=COLOR_CHIP_HOVER,
            progress_color=COLOR_ACCENT,
            button_color="#FFFFFF",
            button_hover_color=COLOR_SOFT,
            text_color=COLOR_TEXT,
            font=(FONT, 11),
        )
        self.new_switch.grid(row=0, column=1, padx=(0, 12))

        self._type_combo = self._make_filter_combo(
            filters_box, 2, "Все типы", 140, self._on_type_filter
        )
        self._region_combo = self._make_filter_combo(
            filters_box, 3, "Все регионы", 142, self._on_region_filter
        )
        self._year_combo = self._make_filter_combo(
            filters_box, 4, "Все годы", 92, self._on_year_filter
        )

        self.reset_filters_button = ctk.CTkButton(
            filters_box,
            text="Сбросить",
            command=self._reset_filters,
            width=74,
            height=30,
            corner_radius=8,
            fg_color=COLOR_CHIP,
            hover_color=COLOR_CHIP_HOVER,
            text_color=COLOR_TEXT,
            font=(FONT, 10, "bold"),
        )
        self.reset_filters_button.grid(row=0, column=5, padx=(4, 0))

        status_box = ctk.CTkFrame(toolbar, fg_color="transparent")
        status_box.grid(row=0, column=6, sticky="e")
        status_box.grid_columnconfigure(1, weight=1)

        self.status_dot = ctk.CTkLabel(
            status_box,
            text="●",
            width=12,
            font=(FONT, 10),
            text_color=COLOR_WARN,
        )
        self.status_dot.grid(row=0, column=0, padx=(0, 5))

        self.status_label = ctk.CTkLabel(
            status_box,
            text="Подключение…",
            font=(FONT, 11),
            text_color=COLOR_MUTED,
            anchor="e",
            justify="right",
            wraplength=160,
        )
        self.status_label.grid(row=0, column=1, sticky="e")

        self.scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=COLOR_BG,
            corner_radius=0,
            scrollbar_button_color=COLOR_SCROLL,
            scrollbar_button_hover_color=COLOR_SCROLL_HOVER,
        )
        self.scroll.grid(
            row=2, column=1, sticky="nsew", padx=(12, 8), pady=(0, 12)
        )
        self.scroll.grid_columnconfigure(0, weight=1)
        viewport = getattr(self.scroll, "_parent_canvas", None)
        if viewport is not None:
            viewport.bind("<Configure>", self._on_viewport_configure, add="+")

        self._build_sort_sidebar()
        self._rebuild_sort_criteria()

        links = ctk.CTkFrame(self, fg_color="transparent")
        links.grid(
            row=3, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 6)
        )
        for index, (text, url) in enumerate(
            (("GitHub", GITHUB_URL), ("Boosty", BOOSTY_URL))
        ):
            label = ctk.CTkLabel(
                links,
                text=text,
                font=(FONT, 9),
                text_color=COLOR_MUTED,
                cursor="hand2",
            )
            label.grid(row=0, column=index, padx=(0, 12))
            label.bind(
                "<Button-1>", lambda _event, link=url: webbrowser.open(link)
            )

        self.bind("<Configure>", self._on_window_configure, add="+")
        self.bind("<ButtonRelease-1>", lambda _event: self._schedule_visible_photos(80), add="+")
        self.bind("<F5>", lambda _event: self.refresh_status(), add="+")
        self.bind("<Control-f>", lambda _event: self.search_entry.focus_set(), add="+")
        self.bind_all("<MouseWheel>", self._on_mouse_wheel, add="+")
        self._show_state(
            "Подключаемся к серверу…",
            "Проверяем API и загружаем коллекцию чая.",
        )

    def _build_sort_sidebar(self) -> None:
        """Боковая панель: несколько критериев сортировки по приоритету."""
        side = ctk.CTkFrame(
            self,
            fg_color=COLOR_SURFACE,
            corner_radius=14,
            border_width=1,
            border_color=COLOR_BORDER,
            width=SIDEBAR_WIDTH,
        )
        side.grid(row=2, column=0, sticky="nsew", padx=(16, 0), pady=(0, 12))
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        # Критерии занимают свободное место; подсказка — внизу.
        side.grid_rowconfigure(2, weight=1)
        self.sort_sidebar = side

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 0))
        head.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            head,
            text="",
            image=ctk_icon("sort", 18, COLOR_ACCENT),
        ).grid(row=0, column=0, padx=(0, 8))
        ctk.CTkLabel(
            head,
            text="Сортировка",
            font=(FONT, 13, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).grid(row=0, column=1, sticky="w")
        ctk.CTkButton(
            head,
            text="сброс",
            command=self._reset_sort,
            width=56,
            height=22,
            corner_radius=11,
            fg_color="transparent",
            hover_color=COLOR_CHIP,
            text_color=COLOR_MUTED,
            font=(FONT, 10),
        ).grid(row=0, column=2, sticky="e")

        self._count_label = ctk.CTkLabel(
            side,
            text="Показано 0 из 0",
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        self._count_label.grid(
            row=1, column=0, sticky="ew", padx=16, pady=(0, 6)
        )

        self._criteria_frame = ctk.CTkFrame(side, fg_color="transparent")
        self._criteria_frame.grid(row=2, column=0, sticky="new", padx=8)
        self._criteria_frame.grid_columnconfigure(0, weight=1)

        self._sort_hint = ctk.CTkLabel(
            side,
            text="Критерии применяются по порядку: 1 — главный.\n"
                 "Пустые значения — внизу.",
            font=(FONT, 9),
            text_color=COLOR_MUTED,
            anchor="w",
            justify="left",
            wraplength=SIDEBAR_WIDTH - 32,
        )
        self._sort_hint.grid(row=3, column=0, sticky="ew", padx=14, pady=(6, 10))
        self._sort_hint_visible = True
        side.bind("<Configure>", self._on_sidebar_configure, add="+")

    def _make_filter_combo(
        self,
        parent,
        column: int,
        initial: str,
        width: int,
        command,
    ) -> MultiSelectDropdown:
        combo = MultiSelectDropdown(
            parent,
            placeholder=initial,
            width=width,
            command=command,
        )
        combo.grid(row=0, column=column, padx=(0, 6))
        return combo

    def _rebuild_sort_criteria(self) -> None:
        """Перерисовывает активные критерии и доступные для добавления поля."""
        frame = self._criteria_frame
        if frame is None:
            return
        for child in frame.winfo_children():
            child.destroy()
        frame.grid_columnconfigure(0, weight=1)

        row = 0
        for index, (key, reverse) in enumerate(self._sorts):
            row_frame = ctk.CTkFrame(
                frame, fg_color=COLOR_SOFT, corner_radius=8
            )
            row_frame.grid(row=row, column=0, sticky="ew", pady=(0, 3))
            row_frame.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                row_frame,
                text=str(index + 1),
                width=18,
                height=18,
                corner_radius=9,
                fg_color=COLOR_ACCENT,
                text_color="#FFFFFF",
                font=(FONT, 9, "bold"),
            ).grid(row=0, column=0, padx=(5, 4), pady=4)

            arrow = "▼" if reverse else "▲"
            button = ctk.CTkButton(
                row_frame,
                text=f"{SORT_LABELS[key]}  {arrow}",
                image=ctk_icon(SORT_ICONS[key], 14, COLOR_ACCENT),
                compound="left",
                anchor="w",
                height=25,
                corner_radius=6,
                fg_color="transparent",
                hover_color=COLOR_CHIP,
                text_color=COLOR_ACCENT_HOVER,
                font=(FONT, 10, "bold"),
                command=lambda value=index: self._toggle_sort_direction(value),
            )
            button.grid(row=0, column=1, sticky="ew")

            ctk.CTkButton(
                row_frame,
                text="×",
                width=24,
                height=24,
                corner_radius=6,
                fg_color="transparent",
                hover_color=COLOR_CHIP,
                text_color=COLOR_MUTED,
                font=(FONT, 13),
                command=lambda value=index: self._remove_sort(value),
            ).grid(row=0, column=2, padx=(2, 4))
            row += 1

        active_keys = {key for key, _reverse in self._sorts}
        if len(self._sorts) < MAX_SORTS:
            ctk.CTkLabel(
                frame,
                text="ДОБАВИТЬ КРИТЕРИЙ",
                font=(FONT, 8, "bold"),
                text_color=COLOR_MUTED,
                anchor="w",
            ).grid(row=row, column=0, sticky="w", padx=4, pady=(7, 3))
            row += 1

            add_frame = ctk.CTkFrame(frame, fg_color="transparent")
            add_frame.grid(row=row, column=0, sticky="ew")
            add_frame.grid_columnconfigure(0, weight=1)
            add_frame.grid_columnconfigure(1, weight=1)

            inactive = [
                spec for spec in SORT_OPTIONS if spec[0] not in active_keys
            ]
            for pos, (key, label, icon_name, _reverse) in enumerate(inactive):
                add_button = ctk.CTkButton(
                    add_frame,
                    text="+ " + label,
                    image=ctk_icon(icon_name, 12, COLOR_MUTED),
                    compound="left",
                    anchor="w",
                    height=25,
                    corner_radius=7,
                    fg_color="transparent",
                    hover_color=COLOR_CHIP,
                    text_color=COLOR_MUTED,
                    font=(FONT, 9),
                    command=lambda value=key: self._add_sort(value),
                )
                add_button.grid(
                    row=pos // 2,
                    column=pos % 2,
                    sticky="ew",
                    padx=(0 if pos % 2 == 0 else 3, 3 if pos % 2 == 0 else 0),
                    pady=1,
                )

        self._update_count()

    def _on_sidebar_configure(self, _event=None) -> None:
        """В низком окне подсказка убирается: важнее сами критерии."""
        try:
            height = self.sort_sidebar.winfo_height()
        except (AttributeError, tk.TclError):
            return
        visible = height >= 470
        if visible == self._sort_hint_visible:
            return
        self._sort_hint_visible = visible
        if visible:
            self._sort_hint.grid()
        else:
            self._sort_hint.grid_remove()

    def refresh_status(self) -> None:
        if self._busy:
            return
        self._load_token += 1
        token = self._load_token
        self._set_busy(True)
        self._set_status("Загрузка коллекции…", COLOR_WARN)
        threading.Thread(
            target=self._load_worker,
            args=(token,),
            daemon=True,
            name="tea-loader",
        ).start()

    def _load_worker(self, token: int) -> None:
        try:
            first = True
            for batch, total in fetch_teas_stream(self.session):
                self._post(
                    lambda items=batch, count=total, is_first=first: self._apply_batch(
                        token, items, count, is_first
                    )
                )
                first = False
            self._post(lambda: self._finish_load(token))
        except LoadError as exc:
            self._post(lambda message=str(exc): self._fail_load(token, message))
        except Exception as exc:  # воркер не должен умирать молча
            self._post(lambda message=f"Неожиданная ошибка: {exc}": self._fail_load(token, message))
        finally:
            self._post(lambda: self._set_busy(False))

    def _apply_batch(
        self,
        token: int,
        batch: list[dict],
        total: int,
        first: bool,
    ) -> None:
        if token != self._load_token or self._closing:
            return

        if first:
            # Атомарная замена: старые данные живут до первой страницы новой
            # загрузки, поэтому неудачный F5 не оставляет пустой экран.
            self._teas.clear()
            self._by_id.clear()
            self._order.clear()
            self._order_dirty = False
            self._haystack.clear()
            self._sort_key.clear()
            self._is_new.clear()
            self._fresh_after = datetime.now(timezone.utc) - timedelta(days=30)
            self._rendered_once = False
            self._last_error = None
            self._discard_cards()

        added = 0
        for tea in batch:
            key = self._tea_key(tea)
            if key in self._by_id:  # защита от повторов между страницами
                continue
            self._index_tea(tea)
            added += 1

        if added:
            # Сортировку не делаем на каждый батч: 20 страниц подряд — это
            # 20 сортировок всего каталога в UI-потоке. Порядок нужен только
            # к отрисовке, поэтому пересобираем его лениво.
            self._order_dirty = True

        if first:
            # Первая страница показывается сразу. Дальше сетку не трогаем до
            # конца загрузки: каждый батч менял сортировку, и каждые 250 мс
            # заново строились те же 18 карточек. На 2000 сортов это давало
            # десятки полных перерисовок и те самые «лагает и полосит».
            self._schedule_render()

        self._set_status(
            f"Загрузка: {len(self._teas)} из {max(total, len(self._teas))}…",
            COLOR_WARN,
        )

    def _finish_load(self, token: int) -> None:
        if token != self._load_token or self._closing:
            return
        self._set_busy(False)
        self._rebuild_filter_options()
        if self._render_job is not None:
            try:
                self.after_cancel(self._render_job)
            except tk.TclError:
                pass
            self._render_job = None
        self._render_cards(reset=not self._rendered_once)
        if not self._teas:
            return
        self._set_status(
            f"Сервер доступен · {len(self._teas)} {plural_tea(len(self._teas))}",
            COLOR_ACCENT,
        )

    def _fail_load(self, token: int, message: str) -> None:
        if token != self._load_token or self._closing:
            return
        self._set_busy(False)
        self._last_error = message
        self._set_status(f"Ошибка загрузки: {message}", COLOR_DANGER)
        if not self._teas:
            self._show_state(
                "Не удалось загрузить коллекцию",
                f"{message}. Проверьте, что сервер запущен, и повторите попытку.",
                error=True,
            )
        else:
            # Часть страниц успела прийти — показываем их, а не старую сетку.
            self._render_cards(reset=not self._rendered_once)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.check_button.configure(
            state="disabled" if busy else "normal",
            text="Проверка..." if busy else "Проверить снова",
        )

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.configure(text=text, text_color=color)
        self.status_dot.configure(text_color=color)

    def _show_state(self, title: str, subtitle: str, error: bool = False) -> None:
        self._hide_cards()
        self._clear_state()
        if self._columns <= 0:
            self._apply_grid(1)
        frame = ctk.CTkFrame(self.scroll, fg_color="transparent")
        frame.grid(
            row=0,
            column=0,
            columnspan=max(1, self._columns),
            sticky="nsew",
            padx=20,
            pady=(60, 40),
        )
        frame.grid_columnconfigure(0, weight=1)

        accent = COLOR_DANGER if error else COLOR_ACCENT
        soft = COLOR_ERROR_SOFT if error else COLOR_SOFT
        icon = ctk.CTkLabel(
            frame,
            text="",
            width=52,
            height=52,
            corner_radius=16,
            fg_color=soft,
            image=ctk_icon("close" if error else "leaf", 26, accent),
        )
        icon.grid(row=0, column=0, pady=(0, 12))

        ctk.CTkLabel(
            frame,
            text=title,
            font=(FONT, 16, "bold"),
            text_color=COLOR_TEXT,
        ).grid(row=1, column=0)

        ctk.CTkLabel(
            frame,
            text=subtitle,
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            justify="center",
            wraplength=460,
        ).grid(row=2, column=0, pady=(6, 0))
        self._state_frame = frame

    def _clear_state(self) -> None:
        if self._state_frame is None:
            return
        try:
            self._state_frame.destroy()
        except tk.TclError:
            pass
        self._state_frame = None

    def _hide_cards(self) -> None:
        for card in self._card_widgets.values():
            try:
                card.grid_remove()
            except tk.TclError:
                pass
        if self._footer is not None:
            try:
                self._footer.grid_remove()
            except tk.TclError:
                pass

    def _hide_stale_cards(self, visible: set[str]) -> None:
        """Убирает карточки, которых нет в новом наборе.

        Иначе при смене сортировки во время загрузки старые карточки остаются
        на тех же строках и новые ложатся поверх них — до финальной чистки
        видно наложение и мигание.
        """
        for key, card in self._card_widgets.items():
            if key in visible:
                continue
            try:
                card.grid_remove()
            except tk.TclError:
                pass

    def _discard_cards(self) -> None:
        self._photo_epoch += 1
        self._clear_state()
        for card in self._card_widgets.values():
            try:
                card.destroy()
            except tk.TclError:
                pass
        self._card_widgets.clear()
        self._card_parts.clear()
        self._last_visible.clear()
        self._placed_count = 0
        self._placing = False
        self._placing_token = self._render_token
        # Колбэки указывают на уничтоженные лейблы — держать их незачем.
        self._photo_pending.clear()
        self._card_width = 0
        if self._footer is not None:
            try:
                self._footer.destroy()
            except tk.TclError:
                pass
        self._footer = None
        self._footer_button = None

    def _apply_grid(self, columns: int) -> None:
        for column in range(8):
            self.scroll.grid_columnconfigure(
                column,
                weight=1 if column < columns else 0,
                uniform="cards" if column < columns else "",
            )
        self._columns = columns

    def _viewport_width(self) -> int:
        """Ширина видимой области прокрутки.

        ``self.scroll`` — это внутренний фрейм CTkScrollableFrame. После
        восстановления окна он может остаться шириной с maximized-состояния,
        поэтому ориентироваться на него нельзя: карточки разложатся в 6
        колонок в узком окне, и будет видно только 1–2. Canvas всегда знает
        реальную ширину вьюпорта.
        """
        canvas = getattr(self.scroll, "_parent_canvas", None)
        if canvas is not None:
            try:
                width = canvas.winfo_width()
                if width > 1:
                    return width
            except tk.TclError:
                pass
        try:
            width = self.scroll.winfo_width()
        except tk.TclError:
            width = 0
        if width <= 1:
            width = max(600, self.winfo_width() - 60 - SIDEBAR_WIDTH)
        return width

    def _grid_metrics(self) -> tuple[int, int]:
        width = self._viewport_width()
        if width < 200:
            width = max(600, self.winfo_width() - 60 - SIDEBAR_WIDTH)
        width = max(300, width - 20)
        columns = max(1, min(6, (width + CARD_GAP) // (CARD_MIN_WIDTH + CARD_GAP)))
        raw_width = max(CARD_MIN_WIDTH, (width - CARD_GAP * (columns - 1)) // columns)
        # Квантование шагом: кэш картинок ключуется точными пикселями, без шага
        # каждый пиксель ресайза обесценивал бы все подготовленные фото.
        card_width = max(CARD_MIN_WIDTH, (raw_width // CARD_SIZE_STEP) * CARD_SIZE_STEP)
        return columns, card_width

    def _restyle_cards(self, card_width: int) -> None:
        """Подгоняет готовые карточки под новую ширину, не пересоздавая виджеты."""
        if not self._card_parts:
            return
        image_width = max(140, card_width - 16)
        # В сетке фото прямоугольное; квадрат остаётся в открытой карточке.
        image_height = max(110, min(180, int(image_width * 0.62)))
        wrap = max(150, card_width - 30)
        name_limit = max(28, (wrap // 8) * 2 + 4)

        for parts in self._card_parts.values():
            tea = parts["tea"]
            try:
                canvas = parts["photo_canvas"]
                canvas.configure(width=image_width, height=image_height)
                canvas.itemconfigure(
                    parts["photo_bg_item"],
                    image=self._photo_background(image_width, image_height, CARD_PHOTO_RADIUS),
                )
                # В сетке недоступный сорт показываем серым (как на сайте),
                # в открытой карточке — обычным.
                if not parts.get("photo_shown"):
                    canvas.itemconfigure(
                        parts["photo_item"],
                        image=self._photo_placeholder(
                            image_width,
                            image_height,
                            CARD_PHOTO_RADIUS,
                            unavailable=not tea.get("availability"),
                        ),
                    )
                parts["name_label"].configure(
                    text=shorten(tea.get("name"), name_limit),
                    wraplength=self._scaled_px(wrap),
                )
                parts["purchase_label"].configure(
                    text="Магазин: " + shorten(tea.get("place_of_purchase"), 30),
                    wraplength=self._scaled_px(wrap),
                )
            except tk.TclError:
                continue

            if (parts.get("photo_width"), parts.get("photo_height")) != (
                image_width,
                image_height,
            ):
                parts["photo_width"] = image_width
                parts["photo_height"] = image_height
                parts["photo_requested"] = not parts.get("photo_url")
                self._sync_photo_layer(canvas)

        self._schedule_visible_photos(50)

    def _on_window_configure(self, event) -> None:
        if event.widget is not self:
            return
        self._schedule_relayout()

    def _on_viewport_configure(self, _event=None) -> None:
        """Canvas меняет ширину раньше/позже окна — ловим и его тоже."""
        if self._closing:
            return
        self._schedule_relayout()
        self._schedule_visible_photos(120)

    def _schedule_relayout(self) -> None:
        if self._relayout_job is not None:
            self.after_cancel(self._relayout_job)
        self._relayout_job = self.after(RESIZE_DEBOUNCE_MS, self._relayout)

    def _relayout(self) -> None:
        self._relayout_job = None
        if not self._teas or self._closing:
            return
        columns, card_width = self._grid_metrics()
        if columns == self._columns and abs(card_width - self._card_width) < CARD_SIZE_STEP:
            return
        self._render_cards(reset=False)

    def _on_search_changed(self, *_args) -> None:
        if self._closing:
            return
        if self._search_job is not None:
            self.after_cancel(self._search_job)
        self._search_job = self.after(SEARCH_DEBOUNCE_MS, self._apply_search)

    def _apply_search(self) -> None:
        self._search_job = None
        if self._closing:
            return
        query = self.search_entry.get().strip().casefold()
        if query == self._active_query:
            return
        self._active_query = query
        self._render_cards(reset=True)

    def _clear_search(self, _event=None) -> None:
        try:
            self.search_entry.delete(0, "end")
        except tk.TclError:
            return
        self._apply_search()

    # ------------------------------------------------------------- фильтры

    def _on_filters_changed(self) -> None:
        self._only_available = bool(self.available_var.get())
        self._only_new = bool(self.new_var.get())
        self._rebuild_filter_options()
        self._render_cards(reset=True)

    def _on_type_filter(self, values: tuple[str, ...]) -> None:
        selected = {str(value) for value in values}
        if selected == self._type_filter:
            return
        self._type_filter = selected
        self._rebuild_filter_options()
        self._render_cards(reset=True)

    def _on_region_filter(self, values: tuple[str, ...]) -> None:
        selected = {str(value) for value in values}
        if selected == self._region_filter:
            return
        self._region_filter = selected
        self._rebuild_filter_options()
        self._render_cards(reset=True)

    def _on_year_filter(self, values: tuple[str, ...]) -> None:
        selected: set[int] = set()
        for value in values:
            try:
                selected.add(int(value))
            except (TypeError, ValueError):
                continue
        if selected == self._year_filter:
            return
        self._year_filter = selected
        self._rebuild_filter_options()
        self._render_cards(reset=True)

    def _reset_filters(self) -> None:
        self._only_available = False
        self._only_new = False
        self._type_filter = set()
        self._region_filter = set()
        self._year_filter = set()
        self.available_var.set(False)
        self.new_var.set(False)
        self._rebuild_filter_options()
        self._render_cards(reset=True)

    def _matches_filters(self, key: str, tea: dict, skip: str) -> bool:
        """Проверка остальных фильтров; skip — фасет, для которого строим список."""
        if (
            skip != "available"
            and self._only_available
            and not tea.get("availability")
        ):
            return False
        if skip != "new" and self._only_new and not self._is_new.get(key):
            return False
        if (
            skip != "type"
            and self._type_filter
            and tea.get("tea_type") not in self._type_filter
        ):
            return False
        if (
            skip != "region"
            and self._region_filter
            and tea.get("place_of_harvest") not in self._region_filter
        ):
            return False
        if (
            skip != "year"
            and self._year_filter
            and tea.get("year_of_harvest") not in self._year_filter
        ):
            return False
        return True

    def _rebuild_filter_options(self) -> None:
        """Строит списки без повторов и без значений, дающих пустой результат.

        Для каждого списка учитываются все фильтры, кроме его собственного.
        Выбранные значения остаются в списке, даже если они дали ноль
        позиций, — иначе фильтр нельзя было бы снять.
        """
        type_counts: dict[str, int] = {}
        region_codes: set[str] = set()
        years: set[int] = set()

        for key, tea in self._by_id.items():
            if self._matches_filters(key, tea, "type"):
                code = tea.get("tea_type")
                if code:
                    type_counts[code] = type_counts.get(code, 0) + 1
            if self._matches_filters(key, tea, "region"):
                code = tea.get("place_of_harvest")
                if code:
                    region_codes.add(code)
            if self._matches_filters(key, tea, "year"):
                year = tea.get("year_of_harvest")
                if isinstance(year, int):
                    years.add(year)

        type_options = [
            (code, f"{label} ({type_counts[code]})")
            for code, label in TEA_TYPE_LABELS.items()
            if type_counts.get(code)
        ]
        known_types = {code for code, _label in type_options}
        for code in sorted(self._type_filter):
            if code not in known_types:
                type_options.append((code, TEA_TYPE_LABELS.get(code, code)))
        self._type_combo.set_options(type_options)
        self._type_combo.set_selected(self._type_filter)

        region_options = [
            (code, REGION_LABELS.get(code, code))
            for code in sorted(
                region_codes | self._region_filter,
                key=lambda value: REGION_LABELS.get(value, value).casefold(),
            )
        ]
        self._region_combo.set_options(region_options)
        self._region_combo.set_selected(self._region_filter)

        year_options = [
            (str(year), str(year))
            for year in sorted(years | self._year_filter, reverse=True)
        ]
        self._year_combo.set_options(year_options)
        self._year_combo.set_selected(
            {str(year) for year in self._year_filter}
        )

    # ------------------------------------------------------------- сортировка

    def _add_sort(self, key: str) -> None:
        if len(self._sorts) >= MAX_SORTS:
            return
        if key in {value for value, _reverse in self._sorts}:
            return
        item = (key, SORT_DEFAULTS[key])
        # Первый выбранный критерий заменяет сортировку по дате обновления:
        # иначе она остаётся главной и новые критерии почти не влияют.
        if self._sorts == list(DEFAULT_SORTS):
            self._sorts = [item]
        else:
            self._sorts.append(item)
        self._apply_sort()

    def _toggle_sort_direction(self, index: int) -> None:
        if not 0 <= index < len(self._sorts):
            return
        key, reverse = self._sorts[index]
        self._sorts[index] = (key, not reverse)
        self._apply_sort()

    def _remove_sort(self, index: int) -> None:
        if not 0 <= index < len(self._sorts):
            return
        del self._sorts[index]
        if not self._sorts:
            self._sorts = list(DEFAULT_SORTS)
        self._apply_sort()

    def _reset_sort(self) -> None:
        if tuple(self._sorts) == DEFAULT_SORTS:
            return
        self._sorts = list(DEFAULT_SORTS)
        self._apply_sort()

    def _apply_sort(self) -> None:
        self._refresh_sort_keys()
        self._rebuild_sort_criteria()
        self._render_cards(reset=True)

    def _refresh_sort_keys(self) -> None:
        for key, tea in self._by_id.items():
            self._sort_key[key] = {
                column: self._sort_value(tea, column)
                for column, _label, _icon, _reverse in SORT_OPTIONS
            }
        self._order_dirty = True

    def _sort_value(self, tea: dict, column: str):
        """Значение поля для сортировки; None — «пусто», такие записи внизу."""
        if column == "created_at":
            return parse_datetime(tea.get("created_at"))
        if column == "price":
            return to_number(tea.get("price"))
        if column == "mark":
            return to_number(tea.get("mark"))
        return None

    def _update_count(self) -> None:
        if self._count_label is None:
            return
        shown = min(self._shown, self._total_filtered)
        self._count_label.configure(
            text=f"Показано {shown} из {self._total_filtered}"
        )

    def _index_tea(self, tea: dict) -> None:
        """Индексирует чай один раз: поиск и порядок перестают быть работой на клик."""
        key = self._tea_key(tea)
        self._by_id[key] = tea
        self._haystack[key] = self._make_haystack(tea)
        self._sort_key[key] = {
            column: self._sort_value(tea, column)
            for column, _label, _icon, _reverse in SORT_OPTIONS
        }
        created = parse_datetime(tea.get("created_at"))
        self._is_new[key] = created is not None and created >= self._fresh_after
        self._teas.append(tea)

    @staticmethod
    def _make_haystack(tea: dict) -> str:
        parts = (
            tea.get("name"),
            tea.get("description"),
            tea.get("place_of_purchase"),
            TEA_TYPE_LABELS.get(tea.get("tea_type"), tea.get("tea_type")),
            REGION_LABELS.get(tea.get("place_of_harvest"), tea.get("place_of_harvest")),
            tea.get("year_of_harvest"),
            tea.get("price"),
        )
        return " ".join(str(part) for part in parts if part).casefold()

    def _compare(self, left: str, right: str) -> int:
        """Сравнение по всем активным критериям; пустые — всегда внизу.

        Перед критериями всегда идёт скрытая базовая сортировка по наличию:
        доступные сорта выше. В панели она не отображается.
        """
        left_available = bool(self._by_id.get(left, {}).get("availability"))
        right_available = bool(self._by_id.get(right, {}).get("availability"))
        if left_available != right_available:
            return -1 if left_available else 1

        left_values = self._sort_key.get(left, {})
        right_values = self._sort_key.get(right, {})
        for column, reverse in self._sorts:
            first = left_values.get(column)
            second = right_values.get(column)
            if first is None and second is None:
                continue
            if first is None:
                return 1
            if second is None:
                return -1
            if first == second:
                continue
            result = -1 if first < second else 1
            return -result if reverse else result
        return self._id_order(left) - self._id_order(right)

    def _rebuild_order(self) -> None:
        self._order = sorted(self._by_id, key=cmp_to_key(self._compare))
        self._order_dirty = False

    @staticmethod
    def _id_order(key: str) -> int:
        try:
            return int(key)
        except (TypeError, ValueError):
            return 0

    def _ensure_order(self) -> None:
        if self._order_dirty:
            self._rebuild_order()

    def _filtered_keys(self) -> list[str]:
        """Отбор по готовому порядку — без сортировки и без пересборки haystack."""
        self._ensure_order()
        query = self._active_query
        result: list[str] = []
        for key in self._order:
            tea = self._by_id.get(key)
            if tea is None:
                continue
            if self._only_available and not tea.get("availability"):
                continue
            if self._only_new and not self._is_new.get(key):
                continue
            if (
                self._type_filter
                and tea.get("tea_type") not in self._type_filter
            ):
                continue
            if (
                self._region_filter
                and tea.get("place_of_harvest") not in self._region_filter
            ):
                continue
            if (
                self._year_filter
                and tea.get("year_of_harvest") not in self._year_filter
            ):
                continue
            if query and query not in self._haystack.get(key, ""):
                continue
            result.append(key)
        return result

    @staticmethod
    def _tea_photo_urls(tea: dict) -> list[str]:
        """Обложка + фотографии галереи в порядке листания."""
        urls: list[str] = []
        main = media_url(tea.get("photo"))
        if main:
            urls.append(main)
        for item in tea.get("images") or []:
            value = item.get("image") if isinstance(item, dict) else item
            url = media_url(value)
            if url and url not in urls:
                urls.append(url)
        return urls

    @staticmethod
    def _tea_key(tea: dict) -> str:
        value = tea.get("id")
        if value is not None:
            return str(value)
        return str(id(tea))

    def _schedule_render(self) -> None:
        if self._closing or self._render_job is not None:
            return
        self._render_job = self.after(0, self._apply_scheduled_render)

    def _apply_scheduled_render(self) -> None:
        self._render_job = None
        if self._closing:
            return
        self._render_cards(reset=not self._rendered_once)

    def _render_cards(self, reset: bool = False) -> None:
        if self._closing:
            return

        # Любой новый проход отменяет незавершённый предыдущий: иначе старый
        # after_idle может доставить карточки уже после смены раскладки.
        self._render_token += 1
        token = self._render_token

        previous_columns = self._columns
        previous_width = self._card_width

        columns, card_width = self._grid_metrics()
        if columns != self._columns:
            self._apply_grid(columns)
        if abs(card_width - self._card_width) >= CARD_SIZE_STEP:
            self._restyle_cards(card_width)
        self._columns = columns
        self._card_width = card_width

        keys = self._filtered_keys()
        self._total_filtered = len(keys)
        if reset:
            self._shown = PAGE_SIZE
        self._shown = min(len(keys), max(PAGE_SIZE, self._shown))
        self._update_count()

        if not keys:
            self._render_empty(reset)
            return

        self._clear_state()
        self._rendered_once = True

        visible = keys[: self._shown]
        # Только «Показать ещё» дорисовывает новые карточки поверх готовых.
        # При смене размера/загрузке раскладываем все заново: пропуск уже
        # посчитанных карточек оставлял часть из них в старой сетке.
        start = 0
        if (
            self._loading_more
            and not reset
            and previous_columns == columns
            and previous_width == card_width
        ):
            start = min(self._placed_count, len(visible))
        self._placed_count = start
        self._place_visible(
            visible,
            token,
            start,
            columns,
            card_width,
            reset,
        )

    def _render_empty(self, reset: bool) -> None:
        self._rendered_once = True
        if self._teas:
            title = "Ничего не найдено"
            subtitle = "Измените запрос или выберите другой фильтр."
        elif self._last_error:
            title = "Нет данных"
            subtitle = self._last_error
        else:
            title = "Коллекция пуста"
            subtitle = "Добавьте чаи через админку Django или API, затем обновите список."
        self._show_state(title, subtitle, error=bool(self._last_error) and not self._teas)
        if self._footer is not None:
            try:
                self._footer.grid_remove()
            except tk.TclError:
                pass
        if reset:
            self._reset_scroll()

    def _place_visible(
        self,
        keys: list[str],
        token: int,
        index: int,
        columns: int,
        card_width: int,
        reset: bool,
    ) -> None:
        """Раскладывает карточки кусками по ~24 мс, чтобы окно не подвисало."""
        if token != self._render_token or self._closing:
            # Старый проход не должен сбрасывать флаг нового.
            if self._placing_token == token:
                self._placing = False
            return

        self._placing = True
        self._placing_token = token
        deadline = time.perf_counter() + RENDER_BUDGET_MS / 1000
        total = len(keys)

        if index == 0:
            self._hide_stale_cards(set(keys))

        while index < total and time.perf_counter() < deadline:
            key = keys[index]
            card = self._card_widgets.get(key)
            if card is None:
                tea = self._by_id.get(key)
                if tea is None:
                    index += 1
                    continue
                card = self._build_card(tea, card_width)
                self._card_widgets[key] = card
            card.grid(
                row=index // columns,
                column=index % columns,
                sticky="nsew",
                padx=CARD_GAP // 2,
                pady=CARD_GAP // 2,
            )
            index += 1
            self._placed_count = index

        if index < total:
            # after(1), а не after_idle: idle-цепочка выполнялась целиком
            # внутри одного update(), и окно не успевало перерисоваться.
            self.after(
                RENDER_YIELD_MS,
                lambda: self._place_visible(keys, token, index, columns, card_width, reset),
            )
            return

        self._placing = False
        self._finish_render_pass(keys, columns, reset)

    def _finish_render_pass(self, keys: list[str], columns: int, reset: bool) -> None:
        visible = set(keys)
        for key, card in self._card_widgets.items():
            if key in visible:
                continue
            try:
                card.grid_remove()
            except tk.TclError:
                pass
        self._prune_cards(visible)
        self._place_footer(max(0, self._total_filtered - len(keys)), columns)
        if reset:
            self._reset_scroll()
        # Фото качаем только после того, как карточки получили координаты.
        self._schedule_visible_photos(50)

    def _prune_cards(self, visible: set[str]) -> None:
        """Держит в памяти карточки только текущего и предыдущего экрана."""
        keep = visible | self._last_visible
        for key in [item for item in self._card_widgets if item not in keep]:
            card = self._card_widgets.pop(key, None)
            self._card_parts.pop(key, None)
            if card is None:
                continue
            try:
                card.destroy()
            except tk.TclError:
                pass
        self._last_visible = set(visible)

    def _place_footer(self, hidden: int, columns: int) -> None:
        if hidden <= 0:
            if self._footer is not None:
                try:
                    self._footer.grid_remove()
                except tk.TclError:
                    pass
            return

        if self._footer is None:
            footer = ctk.CTkFrame(self.scroll, fg_color="transparent")
            footer.grid_columnconfigure(0, weight=1)
            self._footer_button = ctk.CTkButton(
                footer,
                text="",
                command=self._load_more,
                width=210,
                height=38,
                corner_radius=19,
                fg_color=COLOR_SURFACE,
                hover_color=COLOR_CHIP,
                text_color=COLOR_ACCENT,
                border_width=1,
                border_color=COLOR_BORDER,
                font=(FONT, 12, "bold"),
            )
            self._footer_button.grid(row=0, column=0)
            self._footer = footer

        if self._footer_button is not None:
            self._footer_button.configure(text=f"Показать ещё ({hidden})")
        self._footer.grid(
            row=(self._shown + columns - 1) // columns,
            column=0,
            columnspan=columns,
            pady=16,
        )

    def _load_more(self) -> None:
        if self._closing or self._loading_more:
            return
        if self._shown >= self._total_filtered:
            return
        self._loading_more = True
        try:
            self._shown = min(self._total_filtered, self._shown + PAGE_SIZE)
            self._render_cards(reset=False)
        finally:
            self._loading_more = False

    def _on_mouse_wheel(self, event) -> None:
        try:
            if not self.winfo_exists() or self._shown >= self._total_filtered:
                return
        except tk.TclError:
            return
        canvas = getattr(self.scroll, "_parent_canvas", None)
        widget = event.widget
        inside = False
        while widget is not None:
            if widget is self.scroll or widget is canvas:
                inside = True
                break
            try:
                widget = widget.master
            except AttributeError:
                break
        if not inside:
            return
        self._schedule_visible_photos(60)
        # Один жест = одна догрузка: без after_cancel очередь задач колеса
        # превращалась в каскад полных перерисовок.
        if self._wheel_job is not None:
            self.after_cancel(self._wheel_job)
        self._wheel_job = self.after(WHEEL_DEBOUNCE_MS, self._maybe_load_more)

    def _maybe_load_more(self) -> None:
        self._wheel_job = None
        if self._closing or self._placing or self._loading_more:
            return
        if self._shown >= self._total_filtered:
            return
        canvas = getattr(self.scroll, "_parent_canvas", None)
        if canvas is None:
            return
        try:
            if canvas.yview()[1] >= 0.99:
                self._load_more()
        except tk.TclError:
            pass

    def _reset_scroll(self) -> None:
        canvas = getattr(self.scroll, "_parent_canvas", None)
        if canvas is not None:
            canvas.yview_moveto(0.0)

    def _ui_scale(self) -> float:
        """Коэффициент DPI-масштаба CustomTkinter для текущего окна."""
        try:
            return ctk.ScalingTracker.get_widget_scaling(self)
        except Exception:
            return 1.0

    def _scaled_px(self, value: int) -> int:
        """Пиксели Tk не масштабируются сами — приводим к DPI окна."""
        return int(round(value * self._ui_scale()))

    def _text_label(
        self,
        parent,
        text: str,
        *,
        size: int,
        color: str,
        bold: bool = False,
        anchor: str = "w",
        justify: str = "left",
        wraplength: int = 0,
        height: int = 0,
        bg: str = COLOR_SURFACE,
    ) -> tk.Label:
        """Текстовый слой карточки на нативном ``tk.Label``.

        ``CTkLabel`` — это отдельный Tk-canvas на каждый текст, то есть
        шесть лишних canvas на карточку. При сотнях карточек Tk тратит
        основное время на их перерисовку (в замерах ~55 мс на карточку):
        отсюда лаги и чёрные полосы при прокрутке. ``tk.Label`` рисует
        тот же текст без собственного canvas.
        """
        scale = self._ui_scale()
        return tk.Label(
            parent,
            text=text,
            font=(FONT, max(7, int(round(size * scale))), "bold" if bold else "normal"),
            fg=color,
            bg=bg,
            anchor=anchor,
            justify=justify,
            wraplength=int(round(wraplength * scale)) if wraplength else 0,
            padx=0,
            pady=0,
            borderwidth=0,
            highlightthickness=0,
        )

    def _build_card(self, tea: dict, card_width: int) -> ctk.CTkFrame:
        availability = bool(tea.get("availability"))
        tea_key = self._tea_key(tea)
        image_width = max(140, card_width - 16)
        # Сетка карточек остаётся прямоугольной; квадрат — в открытой карточке.
        image_height = max(110, min(180, int(image_width * 0.62)))
        wrap = max(150, card_width - 30)
        name_limit = max(28, (wrap // 8) * 2 + 4)

        card = ctk.CTkFrame(
            self.scroll,
            fg_color=COLOR_SURFACE,
            corner_radius=16,
            border_width=1,
            border_color=COLOR_BORDER,
        )
        card.grid_columnconfigure(0, weight=1)

        photo_canvas, photo_bg_item, photo_item = self._build_photo_layer(
            card,
            image_width,
            image_height,
            availability,
        )
        photo_canvas.grid(
            row=0,
            column=0,
            columnspan=2,
            sticky="ew",
            padx=8,
            pady=(8, 0),
        )

        type_label = self._text_label(
            card,
            TEA_TYPE_LABELS.get(tea.get("tea_type"), tea.get("tea_type") or "Другое").upper(),
            size=10,
            bold=True,
            color=COLOR_ACCENT if availability else COLOR_MUTED,
        )
        type_label.grid(
            row=1, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 0)
        )

        name_label = self._text_label(
            card,
            shorten(tea.get("name"), name_limit),
            size=14,
            bold=True,
            color=COLOR_TEXT if availability else COLOR_MUTED,
            wraplength=wrap,
            height=2,
        )
        name_label.grid(
            row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(3, 2)
        )

        region = REGION_LABELS.get(tea.get("place_of_harvest"), tea.get("place_of_harvest"))
        year = tea.get("year_of_harvest")
        meta_parts = [str(part) for part in (region, year) if part]
        meta_label = self._text_label(
            card,
            " · ".join(meta_parts) or "Регион не указан",
            size=11,
            color=COLOR_MUTED,
        )
        meta_label.grid(row=3, column=0, columnspan=2, sticky="w", padx=12)

        price_label = self._text_label(
            card,
            format_price(tea.get("price")),
            size=16,
            bold=True,
            color=COLOR_ACCENT if availability else COLOR_MUTED,
        )
        price_label.grid(row=4, column=0, sticky="w", padx=(12, 0), pady=(8, 0))

        mark_label = self._text_label(
            card,
            format_mark(tea.get("mark")),
            size=11,
            bold=True,
            color=COLOR_MARK,
            anchor="e",
        )
        mark_label.grid(row=4, column=1, sticky="e", padx=(0, 12), pady=(8, 0))

        purchase_label = self._text_label(
            card,
            "Магазин: " + shorten(tea.get("place_of_purchase"), 30),
            size=10,
            color=COLOR_MUTED,
            wraplength=wrap,
        )
        purchase_label.grid(
            row=5, column=0, columnspan=2, sticky="w", padx=12, pady=(6, 12)
        )

        for widget in (
            card,
            photo_canvas,
            type_label,
            name_label,
            meta_label,
            price_label,
            mark_label,
            purchase_label,
        ):
            widget.bind(
                "<Button-1>",
                lambda _event, item=tea: self._open_details(item),
                add="+",
            )

        # Сетка каталога грузит лёгкое превью; полное фото — только в карточке.
        url = media_url(tea.get("photo_thumb")) or media_url(tea.get("photo"))
        parts = {
            "tea": tea,
            "photo_canvas": photo_canvas,
            "photo_bg_item": photo_bg_item,
            "photo_item": photo_item,
            "photo_shown": False,
            "photo_photo": None,
            "name_label": name_label,
            "purchase_label": purchase_label,
            "photo_url": url,
            "photo_width": image_width,
            "photo_height": image_height,
            "photo_requested": not url,
        }
        self._card_parts[tea_key] = parts
        photo_canvas._tea_parts = parts

        return card

    def _placeholder_image(
        self,
        width: int,
        height: int,
        radius: int,
        unavailable: bool = False,
    ) -> ctk.CTkImage:
        key = ("__placeholder__", unavailable, width, height, radius)
        cached = self._image_cache.get(key)
        if cached is not None:
            self._image_cache.move_to_end(key)
            return cached
        base = stock_photo(
            None, width, height, unavailable=unavailable
        ).convert("RGBA")
        if radius > 0:
            base.putalpha(rounded_mask(width, height, radius))
        return self._image_cache_put(key, base, width, height)

    def _native_image(self, key: tuple, image: Image.Image) -> ImageTk.PhotoImage:
        """PIL → tk.PhotoImage с кэшем: только главный поток, только Tk."""
        cached = self._native_images.get(key)
        if cached is not None:
            self._native_images.move_to_end(key)
            return cached
        photo = ImageTk.PhotoImage(image, master=self)
        self._native_images[key] = photo
        self._native_images.move_to_end(key)
        while len(self._native_images) > NATIVE_IMAGE_CACHE_LIMIT:
            self._native_images.popitem(last=False)
        return photo

    def _static_image(self, key: tuple, image: Image.Image) -> ImageTk.PhotoImage:
        cached = self._static_images.get(key)
        if cached is not None:
            return cached
        photo = ImageTk.PhotoImage(image, master=self)
        self._static_images[key] = photo
        return photo

    def _photo_background(self, width: int, height: int, radius: int) -> ImageTk.PhotoImage:
        """Скруглённая подложка под фото (видна в прозрачных углах кадра)."""
        key = ("__photo_bg__", width, height, radius)
        cached = self._static_images.get(key)
        if cached is not None:
            return cached
        image = Image.new("RGBA", (width, height), COLOR_SOFT)
        if radius > 0:
            image.putalpha(rounded_mask(width, height, radius))
        return self._static_image(key, image)

    def _photo_placeholder(
        self,
        width: int,
        height: int,
        radius: int,
        unavailable: bool = False,
    ) -> ImageTk.PhotoImage:
        key = ("__placeholder__", unavailable, width, height, radius)
        cached = self._static_images.get(key)
        if cached is not None:
            return cached
        image = stock_photo(
            None, width, height, unavailable=unavailable
        ).convert("RGBA")
        if radius > 0:
            image.putalpha(rounded_mask(width, height, radius))
        return self._static_image(key, image)

    def _badge_image(self, text: str, color: str) -> tk.PhotoImage:
        """Плашка «В наличии» — PNG с прозрачными углами.

        Раньше Pillow-картинка отдавалась через ImageTk: на части сборок Tk
        прозрачные пиксели превращались в белые поля вокруг плашки. Теперь
        отдаём настоящий PNG прямо в Tk — углы остаются прозрачными.
        """
        scale = max(0.75, self._ui_scale())
        font_size = max(8, int(round(10 * scale)))
        key = ("__badge__", text, color, font_size, round(scale, 2))
        cached = self._static_images.get(key)
        if cached is not None:
            return cached

        try:
            font = ImageFont.truetype("segoeuib.ttf", font_size)
            big_font = ImageFont.truetype("segoeuib.ttf", font_size * 3)
        except OSError:
            font = ImageFont.load_default(size=font_size)
            big_font = ImageFont.load_default(size=font_size * 3)
        bbox = font.getbbox(text)
        text_width = max(1, bbox[2] - bbox[0])
        pad = max(8, int(round(9 * scale)))
        height = max(22, int(round(22 * scale)))
        width = max(int(round(54 * scale)), text_width + 2 * pad)
        radius = max(6, int(round(8 * scale)))

        # Рисуем в 3× и уменьшаем: PIL не сглаживает края сам.
        ss = 3
        big = Image.new("RGBA", (width * ss, height * ss), (0, 0, 0, 0))
        draw = ImageDraw.Draw(big)
        draw.rounded_rectangle(
            (0, 0, width * ss - 1, height * ss - 1),
            radius=radius * ss,
            fill=color,
        )
        draw.text(
            (width * ss / 2, height * ss / 2),
            text,
            font=big_font,
            fill="#FFFFFF",
            anchor="mm",
        )
        image = big.resize((width, height), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        photo = tk.PhotoImage(
            data=base64.b64encode(buffer.getvalue()).decode("ascii"),
            master=self,
        )
        self._static_images[key] = photo
        return photo

    def _build_photo_layer(
        self,
        parent,
        width: int,
        height: int,
        availability: bool,
    ) -> tuple[tk.Canvas, int, int]:
        """Фото-область карточки: один нативный canvas вместо трёх CTk-виджетов.

        CTkFrame + CTkLabel + CTkLabel — это три отдельных Tk-canvas, каждый
        со своей перерисовкой скруглений. Нативные canvas-элементы рисуются
        заметно дешевле, а визуально слой тот же: подложка, фото, бейдж.
        """
        canvas = tk.Canvas(
            parent,
            width=width,
            height=height,
            bg=COLOR_SURFACE,
            bd=0,
            highlightthickness=0,
            takefocus=0,
        )
        bg_item = canvas.create_image(
            0,
            0,
            anchor="nw",
            image=self._photo_background(width, height, CARD_PHOTO_RADIUS),
        )
        photo_item = canvas.create_image(
            0,
            0,
            anchor="nw",
            image=self._photo_placeholder(
                width,
                height,
                CARD_PHOTO_RADIUS,
                unavailable=not availability,
            ),
        )
        badge_text = "В наличии" if availability else "Нет в наличии"
        badge_color = COLOR_ACCENT if availability else COLOR_UNAVAILABLE
        canvas.create_image(
            8,
            8,
            anchor="nw",
            image=self._badge_image(badge_text, badge_color),
        )
        canvas.bind(
            "<Configure>",
            lambda _event, widget=canvas: self._sync_photo_layer(widget),
            add="+",
        )
        return canvas, bg_item, photo_item

    def _sync_photo_layer(self, canvas: tk.Canvas) -> None:
        """Подгоняет подложку под ширину колонки и центрирует фото.

        Canvas с ``sticky="ew"`` растягивается шире картинки: без этой
        синхронизации справа оставалась полоса фона, а фото прилипало влево.
        """
        parts = getattr(canvas, "_tea_parts", None)
        if not parts:
            return
        try:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
            if width <= 2 or height <= 2:
                return
            if parts.get("canvas_size") != (width, height):
                parts["canvas_size"] = (width, height)
                canvas.itemconfigure(
                    parts["photo_bg_item"],
                    image=self._photo_background(width, height, CARD_PHOTO_RADIUS),
                )
            offset = max(0, (width - parts["photo_width"]) // 2)
            canvas.coords(parts["photo_item"], offset, 0)
        except tk.TclError:
            pass

    def _apply_card_photo(
        self,
        key: tuple[str, int, int],
        image: Image.Image | None,
        canvas: tk.Canvas,
        item: int,
    ) -> ImageTk.PhotoImage | None:
        if image is None:
            return None
        try:
            if not canvas.winfo_exists():
                return None
            photo = self._native_image(key, image)
            canvas.itemconfigure(item, image=photo)
            return photo
        except tk.TclError:
            return None

    def _ctk_image(
        self,
        key: tuple[str, int, int],
        image: Image.Image,
        width: int,
        height: int,
    ) -> ctk.CTkImage:
        cached = self._image_cache.get(key)
        if cached is not None:
            self._image_cache.move_to_end(key)
            return cached
        return self._image_cache_put(key, image, width, height)

    def _image_cache_put(
        self,
        key: tuple,
        image: Image.Image,
        width: int,
        height: int,
    ) -> ctk.CTkImage:
        scaled = ctk.CTkImage(light_image=image, size=(width, height))
        self._image_cache[key] = scaled
        self._image_cache.move_to_end(key)
        while len(self._image_cache) > IMAGE_CACHE_LIMIT:
            self._image_cache.popitem(last=False)
        return scaled

    def _request_photo(
        self,
        url: str,
        width: int,
        height: int,
        radius: int,
        callback,
    ) -> None:
        key = (url, width, height)
        if key in self._prepared:
            callback(self._prepared[key])
            return
        pending = self._photo_pending.get(key)
        if pending is not None:
            pending.append(callback)
            return

        self._photo_pending[key] = [callback]
        self._photo_queue.put((self._photo_epoch, key, url, width, height, radius))

    def _schedule_visible_photos(self, delay: int = 80) -> None:
        """Ставит в очередь фото только для карточек у экрана.

        Раньше ``_build_card`` сразу качал фото для каждой созданной карточки.
        После «Показать ещё» это могло быть 80+ загрузок ради 8 видимых
        карточек: сеть и UI захлёбывались. Теперь фото догружаются по мере
        прокрутки, с запасом в один экран.
        """
        if self._closing or self._photo_visibility_job is not None:
            return
        self._photo_visibility_job = self.after(delay, self._queue_visible_photos)

    def _queue_visible_photos(self) -> None:
        self._photo_visibility_job = None
        if self._closing:
            return
        canvas = getattr(self.scroll, "_parent_canvas", None)
        if canvas is None:
            return
        try:
            viewport_height = canvas.winfo_height()
            if viewport_height <= 1:
                return
            top = canvas.canvasy(0)
        except tk.TclError:
            return

        margin = max(240, viewport_height)
        lower = top - margin
        upper = top + viewport_height + margin

        deferred = False
        for key, parts in list(self._card_parts.items()):
            if parts.get("photo_requested") or not parts.get("photo_url"):
                continue
            card = self._card_widgets.get(key)
            if card is None:
                continue
            try:
                if not card.winfo_ismapped():
                    # Карточка ещё не разложена: её winfo_y() пока 0, и по
                    # такой координате в «видимые» попали бы все подряд.
                    deferred = True
                    continue
                card_top = card.winfo_y()
                card_height = max(card.winfo_height(), card.winfo_reqheight())
            except tk.TclError:
                continue
            if card_top + card_height < lower or card_top > upper:
                continue
            self._request_card_photo(key, parts)

        if deferred and self._photo_scan_retries < 2:
            self._photo_scan_retries += 1
            self._schedule_visible_photos(80)
        else:
            self._photo_scan_retries = 0

    def _request_card_photo(self, key: str, parts: dict) -> None:
        url = parts["photo_url"]
        if not url:
            return
        width = parts["photo_width"]
        height = parts["photo_height"]
        parts["photo_requested"] = True
        self._request_photo(
            url,
            width,
            height,
            CARD_PHOTO_RADIUS,
            lambda picture, item_key=key, item_parts=parts, w=width, h=height, expected=url: (
                self._apply_card_photo_if_current(
                    item_key, item_parts, picture, w, h, expected
                )
            ),
        )

    def _apply_card_photo_if_current(
        self,
        key: str,
        parts: dict,
        picture: Image.Image | None,
        width: int,
        height: int,
        expected_url: str | None = None,
    ) -> None:
        # Пока фото ехало, карточку могли пересобрать, переверстать или
        # перелистнуть на другую фотографию.
        if self._card_parts.get(key) is not parts:
            return
        if expected_url is not None and parts.get("photo_url") != expected_url:
            return
        if (parts.get("photo_width"), parts.get("photo_height")) != (width, height):
            return
        unavailable = not bool(parts.get("tea", {}).get("availability"))
        if unavailable and picture is not None:
            picture = self._gray_photo(picture)
        # Держим ссылку и на карточке: PhotoImage из кэша может быть вытеснен,
        # а canvas хранит только Tcl-имя и без Python-объекта останется пустым.
        photo = self._apply_card_photo(
            (expected_url or parts.get("photo_url"), width, height, unavailable),
            picture,
            parts["photo_canvas"],
            parts["photo_item"],
        )
        if photo is not None:
            parts["photo_photo"] = photo
            parts["photo_shown"] = True

    @staticmethod
    def _gray_photo(image: Image.Image) -> Image.Image:
        """Серый вариант фото с сохранением скруглённой альфы."""
        gray = ImageOps.grayscale(image.convert("RGB")).convert("RGB")
        if "A" in image.getbands():
            return Image.merge("RGBA", (*gray.split(), image.getchannel("A")))
        return gray

    def _photo_session(self) -> requests.Session:
        """Своя сессия на поток: requests.Session не потокобезопасен."""
        session = build_session()
        session.auth = self.session.auth
        session.headers.update(self.session.headers)
        return session

    def _photo_worker(self) -> None:
        session = self._photo_session()
        while True:
            task = self._photo_queue.get()
            if task is None:
                return
            epoch, key, url, width, height, radius = task
            if epoch != self._photo_epoch:
                # Пока задача стояла в очереди, карточки пересобрали — работа
                # всё равно ушла бы в уничтоженные лейблы.
                continue
            image = self._prepare_photo(session, url, width, height, radius)
            if epoch != self._photo_epoch:
                continue
            self._post(lambda size_key=key, picture=image: self._finish_photo(size_key, picture))

    def _finish_photo(
        self,
        key: tuple[str, int, int],
        image: Image.Image | None,
    ) -> None:
        self._prepared[key] = image
        self._prepared.move_to_end(key)
        while len(self._prepared) > PREPARED_CACHE_LIMIT:
            self._prepared.popitem(last=False)
        for callback in self._photo_pending.pop(key, []):
            try:
                callback(image)
            except tk.TclError:
                pass
            except Exception:
                LOGGER.exception("Не удалось применить фото")

    def _prepare_photo(
        self,
        session: requests.Session,
        url: str,
        width: int,
        height: int,
        radius: int,
    ) -> Image.Image | None:
        image = self._get_raw_photo(session, url)
        if image is None:
            return None
        try:
            return cover_image(image, width, height, radius)
        except Exception:
            return None

    def _get_raw_photo(self, session: requests.Session, url: str) -> Image.Image | None:
        with self._photo_lock:
            cached = self._photos.get(url, _MISSING)
            if cached is not _MISSING:
                self._photos.move_to_end(url)
                return cached
            lock = self._raw_locks.setdefault(url, threading.Lock())

        # Один URL качается один раз, даже если его просят карточка и окно деталей.
        with lock:
            with self._photo_lock:
                cached = self._photos.get(url, _MISSING)
                if cached is not _MISSING:
                    return cached
            image = self._fetch_image(session, url)
            with self._photo_lock:
                self._photos[url] = image
                self._photos.move_to_end(url)
                while len(self._photos) > RAW_PHOTO_CACHE_LIMIT:
                    self._photos.popitem(last=False)
                self._raw_locks.pop(url, None)
            return image

    def _fetch_image(self, session: requests.Session, url: str) -> Image.Image | None:
        try:
            response = session.get(url, timeout=8)
            response.raise_for_status()
            image = Image.open(io.BytesIO(response.content))
            # JPEG можно декодировать сразу в уменьшенном масштабе. Для
            # фотографий 4000×3000 это в разы быстрее и не занимает десятки
            # мегабайт под полноразмерный RGB.
            try:
                image.draft("RGB", RAW_PHOTO_SIZE)
            except (OSError, ValueError):
                pass
            image.load()
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail(RAW_PHOTO_SIZE, Image.Resampling.LANCZOS)
            return image
        except Exception:
            return None

    def _post(self, callback) -> None:
        """Из любого потока в UI: только кладём в очередь, Tk не трогаем."""
        self._ui_queue.put(callback)

    def _drain_ui_queue(self) -> None:
        if self._closing:
            return
        for _ in range(128):
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except tk.TclError:
                pass
            except Exception:
                LOGGER.exception("Ошибка UI-колбэка")
        try:
            self._drain_job = self.after(UI_DRAIN_MS, self._drain_ui_queue)
        except tk.TclError:
            self._drain_job = None

    def _open_details(self, tea: dict) -> None:
        if self._closing:
            return
        window = self._details_window
        if window is not None:
            try:
                if not window.winfo_exists():
                    window = None
            except tk.TclError:
                window = None
        if window is None:
            window = self._build_details_window()
        self._fill_details(tea)
        try:
            window.deiconify()
            window.lift()
            window.focus_force()
        except tk.TclError:
            pass

    def _build_details_window(self) -> ctk.CTkToplevel:
        """Строит окно карточки один раз; дальше только перезаполняем поля."""
        window = ctk.CTkToplevel(self)
        apply_window_icon(window)
        self._details_window = window
        window.title("Карточка чая")
        window.geometry("620x800")
        window.minsize(580, 640)
        window.configure(fg_color=COLOR_BG)
        window.transient(self)
        window.grid_columnconfigure(0, weight=1)
        window.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(window, fg_color=COLOR_SURFACE, corner_radius=0, height=56)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_propagate(False)
        top.grid_columnconfigure(1, weight=1)

        detail_logo_picture = logo_image(28)
        if detail_logo_picture is not None:
            self._detail_logo_ctk = ctk.CTkImage(
                light_image=detail_logo_picture,
                size=(28, 28),
            )
            ctk.CTkLabel(
                top,
                text="",
                image=self._detail_logo_ctk,
                fg_color="transparent",
            ).grid(row=0, column=0, padx=(20, 10), pady=14, sticky="w")

        ctk.CTkLabel(
            top,
            text="Карточка чая",
            font=(FONT, 15, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).grid(row=0, column=1, padx=(0, 12), pady=14, sticky="w")

        close_button = ctk.CTkButton(
            top,
            text="Закрыть",
            command=lambda: self._close_details(window),
            width=88,
            height=30,
            corner_radius=15,
            fg_color=COLOR_CHIP,
            hover_color=COLOR_CHIP_HOVER,
            text_color=COLOR_TEXT,
            font=(FONT, 11, "bold"),
        )
        close_button.grid(row=0, column=2, padx=20, pady=12, sticky="e")

        photo_canvas = tk.Canvas(
            window,
            width=DETAIL_IMAGE_WIDTH,
            height=DETAIL_IMAGE_HEIGHT,
            bg=COLOR_SOFT,
            bd=0,
            highlightthickness=0,
        )
        photo_canvas.grid(row=1, column=0, pady=(14, 12))
        photo_bg_item = photo_canvas.create_image(
            0,
            0,
            anchor="nw",
            image=self._photo_background(
                DETAIL_IMAGE_WIDTH,
                DETAIL_IMAGE_HEIGHT,
                DETAIL_PHOTO_RADIUS,
            ),
        )
        photo_item = photo_canvas.create_image(
            0,
            0,
            anchor="nw",
            image=self._photo_placeholder(
                DETAIL_IMAGE_WIDTH,
                DETAIL_IMAGE_HEIGHT,
                DETAIL_PHOTO_RADIUS,
                unavailable=False,
            ),
        )
        badge_item = photo_canvas.create_image(12, 12, anchor="nw")

        scroll = ctk.CTkScrollableFrame(
            window,
            fg_color="transparent",
            corner_radius=0,
            scrollbar_button_color=COLOR_SCROLL,
            scrollbar_button_hover_color=COLOR_SCROLL_HOVER,
        )
        scroll.grid(row=2, column=0, sticky="nsew", padx=(10, 4), pady=(0, 10))
        scroll.grid_columnconfigure(0, weight=1)

        panel = ctk.CTkFrame(
            scroll,
            fg_color=COLOR_SURFACE,
            corner_radius=16,
            border_width=1,
            border_color=COLOR_BORDER,
        )
        panel.grid(row=0, column=0, sticky="ew", padx=10, pady=(0, 10))
        panel.grid_columnconfigure(0, weight=1)

        name_label = ctk.CTkLabel(
            panel,
            text="",
            font=(FONT, 21, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
            justify="left",
            wraplength=500,
        )
        name_label.grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 4))

        subtitle_label = ctk.CTkLabel(
            panel,
            text="",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
            anchor="w",
        )
        subtitle_label.grid(row=1, column=0, sticky="w", padx=20)

        price_row = ctk.CTkFrame(panel, fg_color="transparent")
        price_row.grid(row=2, column=0, sticky="ew", padx=20, pady=(12, 0))
        price_row.grid_columnconfigure(1, weight=1)

        price_label = ctk.CTkLabel(
            price_row,
            text="",
            font=(FONT, 24, "bold"),
            text_color=COLOR_ACCENT,
            anchor="w",
        )
        price_label.grid(row=0, column=0, sticky="w")

        mark_label = ctk.CTkLabel(
            price_row,
            text="",
            font=(FONT, 12, "bold"),
            text_color=COLOR_MARK,
            anchor="e",
        )
        mark_label.grid(row=0, column=1, sticky="e")

        separator = ctk.CTkFrame(panel, height=1, fg_color=COLOR_BORDER)
        separator.grid(row=3, column=0, sticky="ew", padx=20, pady=14)

        info = ctk.CTkFrame(panel, fg_color="transparent")
        info.grid(row=4, column=0, sticky="ew", padx=20)
        info.grid_columnconfigure(2, weight=1)

        value_labels = []
        info_rows = (
            ("Тип", "cup"),
            ("Регион", "pin"),
            ("Год урожая", "calendar"),
            ("Место покупки", "tag"),
            ("Добавлен", "clock"),
            ("Обновлён", "refresh"),
        )
        for row_index, (label, icon_name) in enumerate(info_rows):
            ctk.CTkLabel(
                info,
                text="",
                image=ctk_icon(icon_name, 15, COLOR_MUTED),
            ).grid(
                row=row_index,
                column=0,
                sticky="nw",
                pady=5,
                padx=(0, 8),
            )
            ctk.CTkLabel(
                info,
                text=label,
                font=(FONT, 11),
                text_color=COLOR_MUTED,
                anchor="w",
            ).grid(row=row_index, column=1, sticky="nw", pady=5, padx=(0, 14))
            value_label = ctk.CTkLabel(
                info,
                text="",
                font=(FONT, 12),
                text_color=COLOR_TEXT,
                anchor="w",
                justify="left",
                wraplength=320,
            )
            value_label.grid(row=row_index, column=2, sticky="ew", pady=5)
            value_labels.append(value_label)

        ctk.CTkLabel(
            panel,
            text="Описание",
            font=(FONT, 12, "bold"),
            text_color=COLOR_TEXT,
            anchor="w",
        ).grid(row=5, column=0, sticky="w", padx=20, pady=(16, 4))

        description_label = ctk.CTkLabel(
            panel,
            text="",
            font=(FONT, 12),
            text_color=COLOR_TEXT,
            anchor="w",
            justify="left",
            wraplength=500,
        )
        description_label.grid(row=6, column=0, sticky="ew", padx=20, pady=(0, 20))

        self._detail_widgets = {
            "name": name_label,
            "subtitle": subtitle_label,
            "price": price_label,
            "mark": mark_label,
            "photo_canvas": photo_canvas,
            "photo_bg_item": photo_bg_item,
            "photo_item": photo_item,
            "badge_item": badge_item,
            "values": value_labels,
            "description": description_label,
        }

        window.bind("<Escape>", lambda _event: self._close_details(window))
        window.protocol("WM_DELETE_WINDOW", lambda: self._close_details(window))
        window.withdraw()
        return window

    def _fill_details(self, tea: dict) -> None:
        widgets = self._detail_widgets
        if not widgets:
            return

        availability = bool(tea.get("availability"))
        name = tea.get("name") or "Без названия"
        type_name = TEA_TYPE_LABELS.get(tea.get("tea_type"), tea.get("tea_type") or "Другое")
        region = REGION_LABELS.get(tea.get("place_of_harvest"), tea.get("place_of_harvest"))
        description = tea.get("description")

        subtitle_parts = [type_name]
        if region:
            subtitle_parts.append(region)
        if tea.get("year_of_harvest"):
            subtitle_parts.append(str(tea["year_of_harvest"]))

        badge_text = "В наличии" if availability else "Нет в наличии"
        accent = COLOR_ACCENT if availability else COLOR_MUTED

        try:
            window = self._details_window
            if window is not None:
                window.title(name)
            widgets["name"].configure(
                text=name,
                text_color=COLOR_TEXT if availability else COLOR_MUTED,
            )
            widgets["subtitle"].configure(text=" · ".join(subtitle_parts))
            widgets["price"].configure(text=format_price(tea.get("price")), text_color=accent)
            widgets["mark"].configure(text=format_mark(tea.get("mark")))
            values = (
                type_name,
                region or "—",
                str(tea.get("year_of_harvest") or "—"),
                tea.get("place_of_purchase") or "—",
                format_date(tea.get("created_at")),
                format_date(tea.get("updated_at")),
            )
            for label, value in zip(widgets["values"], values):
                label.configure(text=str(value))
            widgets["description"].configure(
                text=description or "Описание не добавлено.",
                text_color=COLOR_TEXT if description else COLOR_MUTED,
            )
        except tk.TclError:
            return

        self._setup_detail_carousel(widgets, tea, availability, badge_text)

    def _setup_detail_carousel(
        self,
        widgets: dict,
        tea: dict,
        availability: bool,
        badge_text: str,
    ) -> None:
        canvas = widgets["photo_canvas"]
        urls = self._tea_photo_urls(tea)
        state = {
            "urls": urls,
            "index": 0,
            "url": urls[0] if urls else None,
            "photo": None,
        }
        canvas._detail_state = state

        badge = self._badge_image(
            badge_text,
            COLOR_ACCENT if availability else COLOR_UNAVAILABLE,
        )
        state["badge"] = badge
        canvas.itemconfigure(widgets["badge_item"], image=badge)

        canvas.delete("__dcarousel__")
        if urls:
            self._request_detail_photo(canvas)
        else:
            canvas.itemconfigure(
                widgets["photo_item"],
                image=self._photo_placeholder(
                    DETAIL_IMAGE_WIDTH,
                    DETAIL_IMAGE_HEIGHT,
                    DETAIL_PHOTO_RADIUS,
                    unavailable=False,
                ),
            )
            return

        if len(urls) <= 1:
            return

        radius = 18
        center_y = DETAIL_IMAGE_HEIGHT // 2
        for tag, x, text, delta in (
            ("__dprev__", 12, "‹", -1),
            ("__dnext__", DETAIL_IMAGE_WIDTH - 12 - radius * 2, "›", 1),
        ):
            canvas.create_oval(
                x,
                center_y - radius,
                x + radius * 2,
                center_y + radius,
                fill="#2A3122",
                outline="",
                tags=("__dcarousel__", tag),
            )
            canvas.create_text(
                x + radius,
                center_y,
                text=text,
                fill="#FFFFFF",
                font=(FONT, 20, "bold"),
                tags=("__dcarousel__", tag),
            )
            canvas.tag_bind(
                tag,
                "<Button-1>",
                lambda _event, target=canvas, step=delta: self._step_detail_photo(
                    target, step
                ),
            )

        shadow = canvas.create_text(
            DETAIL_IMAGE_WIDTH - 13,
            DETAIL_IMAGE_HEIGHT - 13,
            text=f"1 / {len(urls)}",
            fill="#000000",
            anchor="se",
            font=(FONT, 10, "bold"),
            tags=("__dcarousel__",),
        )
        counter = canvas.create_text(
            DETAIL_IMAGE_WIDTH - 14,
            DETAIL_IMAGE_HEIGHT - 14,
            text=f"1 / {len(urls)}",
            fill="#FFFFFF",
            anchor="se",
            font=(FONT, 10, "bold"),
            tags=("__dcarousel__",),
        )
        state["counter_items"] = (shadow, counter)

    def _request_detail_photo(self, canvas: tk.Canvas) -> None:
        state = getattr(canvas, "_detail_state", None)
        if not state:
            return
        url = state.get("url")
        if not url:
            return
        self._request_photo(
            url,
            DETAIL_IMAGE_WIDTH,
            DETAIL_IMAGE_HEIGHT,
            DETAIL_PHOTO_RADIUS,
            lambda picture, target=canvas, expected=url: (
                self._apply_detail_photo(target, expected, picture)
            ),
        )

    def _apply_detail_photo(
        self,
        canvas: tk.Canvas,
        expected_url: str,
        image: Image.Image | None,
    ) -> None:
        state = getattr(canvas, "_detail_state", None)
        if not state or state.get("url") != expected_url:
            return
        if image is None:
            return
        try:
            if not canvas.winfo_exists():
                return
        except tk.TclError:
            return
        photo = self._native_image(
            (expected_url, DETAIL_IMAGE_WIDTH, DETAIL_IMAGE_HEIGHT),
            image,
        )
        state["photo"] = photo
        widgets = self._detail_widgets
        if widgets:
            canvas.itemconfigure(widgets["photo_item"], image=photo)

    def _step_detail_photo(self, canvas: tk.Canvas, delta: int) -> str:
        state = getattr(canvas, "_detail_state", None)
        if not state:
            return "break"
        urls = state.get("urls") or []
        if len(urls) <= 1:
            return "break"
        index = (int(state.get("index", 0)) + delta) % len(urls)
        state["index"] = index
        state["url"] = urls[index]
        items = state.get("counter_items")
        if items:
            label = f"{index + 1} / {len(urls)}"
            for item in items:
                canvas.itemconfigure(item, text=label)
        self._request_detail_photo(canvas)
        return "break"

    def _close_details(self, window: ctk.CTkToplevel) -> None:
        """Окно не уничтожаем: повторное открытие бесплатно, и глобальный
        перехват колеса от CTkScrollableFrame не плодится на каждый чай."""
        try:
            window.withdraw()
        except tk.TclError:
            pass

    def _account_label(self) -> str:
        from desktop.client import MODE_LOCAL, account_avatar_text

        mode = self.client_config.get("mode") or MODE_LOCAL
        return account_avatar_text(self.account, local=mode == MODE_LOCAL)

    def _refresh_account_button(self) -> None:
        button = getattr(self, "account_button", None)
        if button is None:
            return
        try:
            button.configure(text=self._account_label())
        except tk.TclError:
            pass

    def _open_settings_menu(self) -> None:
        from desktop.client import show_settings_menu

        show_settings_menu(self, self.settings_button, self.client_config)

    def _open_site(self) -> None:
        """Логотип ведёт на публичный сайт (issue #30)."""
        from desktop.client import CLOUD_URL

        webbrowser.open(CLOUD_URL)

    def _open_account_menu(self) -> None:
        from desktop.client import show_account_menu

        show_account_menu(
            self, self.account_button, self.client_config, self.account
        )

    def _open_table(self) -> None:
        if getattr(sys, "frozen", False):
            # Второй клиент — отдельный процесс: два Tk-корня в одном
            # процессе делят image-кэш и роняют приложение. Новый клиент
            # поднимает свой сервер; этот закроется, когда новый будет готов.
            try:
                from desktop.runtime import spawn_client

                proc, ready = spawn_client("--table")
            except OSError as exc:
                messagebox.showerror("Tea Larder", str(exc), parent=self)
                return
            self._switch_proc = proc
            self._switch_ready = ready
            self._switch_job = self.after(200, self._finish_switch)
            return
        root = Path(__file__).resolve().parent.parent
        try:
            subprocess.Popen(
                [sys.executable, "-m", "desktop.table"], cwd=str(root)
            )
        except OSError as exc:
            messagebox.showerror("Tea Larder", str(exc), parent=self)
            return
        self.on_close()

    def _finish_switch(self) -> None:
        """Закрывает старый клиент, когда новый уже создал окно."""
        self._switch_job = None
        ready = getattr(self, "_switch_ready", None)
        proc = getattr(self, "_switch_proc", None)
        if ready is not None and ready.exists():
            try:
                ready.unlink()
            except OSError:
                pass
            self._switch_ready = None
            self._switch_proc = None
            self.on_close()
            return
        if proc is not None and proc.poll() is not None:
            self._switch_ready = None
            self._switch_proc = None
            if ready is not None:
                try:
                    ready.unlink()
                except OSError:
                    pass
            messagebox.showerror(
                "Tea Larder",
                "Не удалось открыть таблицу. Подробности — в журнале приложения.",
                parent=self,
            )
            return
        self._switch_job = self.after(200, self._finish_switch)

    def on_close(self) -> None:
        self._closing = True
        for job in (
            self._relayout_job,
            self._search_job,
            self._render_job,
            self._wheel_job,
            self._drain_job,
            self._photo_visibility_job,
            getattr(self, "_switch_job", None),
        ):
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        proc = getattr(self, "_switch_proc", None)
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        ready = getattr(self, "_switch_ready", None)
        if ready is not None:
            try:
                ready.unlink()
            except OSError:
                pass
        self._switch_proc = None
        self._switch_ready = None
        for _ in range(4):
            self._photo_queue.put(None)
        try:
            self.destroy()
        except tk.TclError:
            pass


def main() -> None:
    from desktop.client import run_startup

    config, account, token = run_startup()

    try:
        username, password = load_credentials()
    except (ValueError, OSError) as exc:
        print(f"[i] {exc}")
        print("[i] Запуск без учётных данных: доступен только просмотр.")
        session = build_session()
    else:
        session = build_session(username, password)

    if token:
        # Токен аккаунта важнее Basic из .env: так работает облачный вход.
        session.auth = None
        session.headers["Authorization"] = f"Token {token}"

    app = TeaAdminApp(session, config=config, account=account)
    app.update_idletasks()
    from desktop.runtime import signal_switch_ready

    signal_switch_ready()
    app.mainloop()


if __name__ == "__main__":
    main()
