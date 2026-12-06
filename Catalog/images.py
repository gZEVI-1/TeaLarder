"""Лёгкие превью фотографий для выкладки каталога.

Полноразмерное фото нужно только в карточке сорта. В сетке каталога
достаточно 480×360: это заметно уменьшает трафик и время первой отрисовки,
особенно на телефоне. Превью генерируется один раз и кешируется в
``MEDIA_ROOT/thumbnails``; при замене фото имя кеша меняется.
"""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

from PIL import Image, ImageOps

THUMB_SIZE = (480, 360)
THUMB_QUALITY = 82
THUMB_DIR_NAME = "thumbnails"


def _source_stamp(tea) -> str:
    """Версия исходника: имя + mtime + размер, если файл локальный."""
    name = tea.photo.name or ""
    try:
        stat = os.stat(tea.photo.path)
        return f"{name}:{stat.st_mtime_ns}:{stat.st_size}"
    except (AttributeError, NotImplementedError, OSError, ValueError):
        # Удалённое хранилище: имени достаточно, Django добавляет суффикс
        # при загрузке нового файла с тем же именем.
        return name


def thumb_cache_path(tea, media_root: str | Path) -> Path:
    stamp = _source_stamp(tea)
    digest = hashlib.sha256(stamp.encode("utf-8")).hexdigest()[:16]
    return Path(media_root) / THUMB_DIR_NAME / f"tea-{tea.pk}-{digest}.jpg"


def render_thumb(tea) -> bytes:
    """Возвращает JPEG-превью 480×360 (обрезает по центру)."""
    with tea.photo.open("rb") as handle:
        image = Image.open(handle)
        image = ImageOps.exif_transpose(image)
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        elif image.mode == "L":
            image = image.convert("RGB")
        image = ImageOps.fit(
            image,
            THUMB_SIZE,
            method=Image.Resampling.LANCZOS,
        )
        buffer = io.BytesIO()
        image.save(
            buffer,
            format="JPEG",
            quality=THUMB_QUALITY,
            optimize=True,
        )
        return buffer.getvalue()


def thumb_bytes(tea, media_root: str | Path) -> bytes:
    """Читает превью из кеша или создаёт его."""
    target = thumb_cache_path(tea, media_root)
    try:
        return target.read_bytes()
    except OSError:
        pass
    data = render_thumb(tea)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    except OSError:
        # Каталог медиа может быть только для чтения — отдаём без кеша.
        pass
    return data
