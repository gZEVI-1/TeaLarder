"""Бренд «Чайной лавки»: логотип и подписи для всех трёх интерфейсов.

Источник картинки один — ``logos-design/logo-light.png`` (квадратная плитка с
веером листьев). Десктоп-клиенты открывают PNG напрямую, а сайт получает
готовые размеры от генератора ``Catalog/_gen_stock_photos.py``
(``Catalog/static/catalog/brand/*.png``), поэтому логотип в шапке таблицы,
карточной витрины и на сайте — буквально один и тот же файл.

Модуль зависит только от Pillow: его импортируют оба клиента и генератор
статики, поэтому здесь нет ни Tk, ни Django.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from PIL import Image

LOGGER = logging.getLogger("shared.brand")

# Подписи, которые видят пользователи. Один источник для клиентов и сайта.
BRAND_NAME = "Чайная кладовая"
BRAND_TAGLINE = "каталог чаев"
BRAND_SITE_TAGLINE = "каталог чаев"
BRAND_FOOTER = "Чайная кладовая · личный каталог чая"
GITHUB_URL = "https://github.com/gZEVI-1/TeaLarder"
BOOSTY_URL = "https://boosty.to/gzevi"

ROOT = Path(__file__).resolve().parent.parent
LOGO_SOURCE = ROOT / "logos-design" / "logo-light.png"

# Размеры, которые реально нужны интерфейсам: шапка/подвал сайта, favicon и
# apple-touch-icon. Хранятся здесь, чтобы генератор и шаблоны не разъезжались.
BRAND_ASSETS = (
    ("logo", 128),
    ("favicon", 64),
    ("apple-touch-icon", 180),
)


@lru_cache(maxsize=8)
def logo_image(size: int) -> Image.Image | None:
    """Логотип, сжатый до квадрата ``size``×``size``; None, если файла нет."""
    try:
        with Image.open(LOGO_SOURCE) as source:
            image = source.convert("RGBA")
    except (OSError, ValueError):
        LOGGER.warning("Лого не найдено: %s", LOGO_SOURCE)
        return None

    bbox = image.getchannel("A").getbbox()
    if bbox:
        image = image.crop(bbox)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def apply_window_icon(window) -> None:
    """Логотип в заголовке окна и на панели задач (Tk, после создания окна)."""
    try:
        ico = ROOT / "packaging" / "pyinstaller" / "tealarder.ico"
        if ico.exists():
            # Windows берёт из .ico и большой, и малый значок для панели задач.
            window.iconbitmap(default=str(ico))
    except Exception as exc:  # noqa: BLE001
        LOGGER.debug("iconbitmap не применился: %s", exc)
    try:
        from PIL import ImageTk

        photos = []
        for size in (16, 32, 64, 128):
            image = logo_image(size)
            if image is not None:
                photos.append(ImageTk.PhotoImage(image))
        if not photos:
            return
        # Явно для текущего окна (WM_SETICON — заголовок и панель задач),
        # затем default для будущих диалогов.
        current = photos[min(2, len(photos) - 1)]
        window.iconphoto(False, current)
        window.iconphoto(True, *photos)
        window._brand_icons = photos
        window._brand_icon = current
    except Exception as exc:  # noqa: BLE001 — иконка не должна ронять запуск
        LOGGER.debug("Не удалось поставить иконку окна: %s", exc)
