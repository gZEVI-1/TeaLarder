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

LOGGER = logging.getLogger("tea_brand")

# Подписи, которые видят пользователи. Раньше строка «Чайная лавка» была
# продублирована в двух клиентах и на сайте, а сайт звался «Чайный учёт».
BRAND_NAME = "Чайная лавка"
BRAND_TAGLINE = "коллекция и учёт"
BRAND_SITE_TAGLINE = "каталог сортов"
BRAND_FOOTER = "Tea Larder · личный каталог чая"
GITHUB_URL = "https://github.com/gZEVI-1/TeaLarder"
BOOSTY_URL = "https://boosty.to/gzevi"

ROOT = Path(__file__).resolve().parent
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
