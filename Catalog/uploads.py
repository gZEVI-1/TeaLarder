"""Ограничения на загружаемые изображения.

Проверка нужна на всех путях приёма файлов: страница загрузки, REST API и
локальный импорт. Без неё анонимный (или взломанный) клиент может забить
диск гигабайтами картинок и «картинок-бомб» с огромным числом пикселей.
"""

from __future__ import annotations

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError


def max_image_bytes() -> int:
    return int(getattr(settings, "TEA_MAX_IMAGE_BYTES", 10 * 1024 * 1024))


def max_image_pixels() -> int:
    return int(getattr(settings, "TEA_MAX_IMAGE_PIXELS", 40_000_000))


def max_gallery_images() -> int:
    return int(getattr(settings, "TEA_MAX_GALLERY_IMAGES", 30))


def format_size(value: int) -> str:
    megabytes = value / (1024 * 1024)
    return f"{megabytes:.1f} МБ"


def validate_image_upload(upload):
    """Проверяет размер, формат и число пикселей. Возвращает файл.

    ``forms.ImageField`` уже умеет открывать картинку через Pillow; он же
    кладёт разобранное изображение в ``upload.image``. После проверки файл
    перематывается в начало: иначе Django сохранит пустой файл.
    """
    if upload is None:
        return upload

    size = int(getattr(upload, "size", 0) or 0)
    limit = max_image_bytes()
    if size > limit:
        raise ValidationError(
            f"Файл больше {format_size(limit)}. Уменьшите изображение."
        )

    try:
        forms.ImageField().clean(upload)
    except forms.ValidationError as exc:
        raise ValidationError("Это не изображение или файл повреждён.") from exc

    image = getattr(upload, "image", None)
    if image is not None:
        width, height = image.size
        if width * height > max_image_pixels():
            raise ValidationError(
                "Слишком большое изображение: "
                f"{width}×{height} пикселей."
            )

    try:
        upload.seek(0)
    except (AttributeError, OSError):
        pass
    return upload


def ensure_gallery_capacity(tea, extra: int = 1) -> None:
    """Не даёт превысить лимит изображений у одного сорта."""
    limit = max_gallery_images()
    current = tea.images.count()
    if current + extra > limit:
        raise ValidationError(
            f"У сорта уже {current} изображений, максимум — {limit}."
        )
