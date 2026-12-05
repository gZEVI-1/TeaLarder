"""Готовит статические материалы витрины из арт-библиотеки shared.art.

Что создаётся:
  * ``Catalog/static/catalog/stock/leaves.jpg`` — единая «стоковая»
    фотография для всех сортов без своего снимка (два листочка);
  * ``Catalog/static/catalog/types/<группа>.jpg`` — картинки для карточек
    страницы «Каталог» (обзор по основным сортам);
  * ``Catalog/templates/catalog/_icons.html`` — SVG-спрайт иконок, чтобы
    значки на сайте были ровно теми же, что в десктопных клиентах;
  * ``Catalog/static/catalog/brand/*.png`` — логотип из ``logos-design``
    (шапка, подвал, favicon и apple-touch-icon).

Запуск (из корня проекта):
    .venv\\Scripts\\python.exe Catalog/_gen_stock_photos.py

Скрипт идемпотентен: перезаписывает файлы только своим содержимым.
"""

import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageOps  # noqa: E402

from shared.art import (  # noqa: E402
    icon_symbols,
    simple_stock_master,
    stock_master,
)
from shared.brand import BRAND_ASSETS, logo_image  # noqa: E402
from shared.groups import MAIN_TYPES  # noqa: E402

STOCK_DIR = os.path.join(
    ROOT, "Catalog", "static", "catalog", "stock"
)
TYPE_DIR = os.path.join(
    ROOT, "Catalog", "static", "catalog", "types"
)
BRAND_DIR = os.path.join(
    ROOT, "Catalog", "static", "catalog", "brand"
)
ICONS_PARTIAL = os.path.join(
    ROOT, "Catalog", "templates", "catalog", "_icons.html"
)
STOCK_SIZE = (800, 600)
TYPE_SIZE = (800, 450)
JPEG_QUALITY = 86

# Какая сцена shared.art идёт карточке группы. Белый сорт показываем тем же
# двухлистовым рисунком, что и карточки без фото; жёлтого в коллекции нет,
# но для полноты он получает сцену улуна.
TYPE_MOTIFS = {
    "white": None,
    "green": "green",
    "matcha": "matcha",
    "yellow": "oolong",
    "oolong": "oolong",
    "red": "red",
    "black": "black",
    "puer": "puer",
    "herbal": "herbal",
    "flavored": "flavored",
    "other": "other",
}


def write_stock_images() -> int:
    os.makedirs(STOCK_DIR, exist_ok=True)
    image = simple_stock_master().resize(
        STOCK_SIZE, resample=3  # 3 = LANCZOS
    )
    path = os.path.join(STOCK_DIR, "leaves.jpg")
    image.convert("RGB").save(
        path,
        format="JPEG",
        quality=JPEG_QUALITY,
        optimize=True,
        progressive=True,
    )
    print(f"stock: {os.path.relpath(path, ROOT)} {os.path.getsize(path)} b")
    return 0


def write_type_images() -> int:
    os.makedirs(TYPE_DIR, exist_ok=True)
    for key, _label, _types in MAIN_TYPES:
        motif = TYPE_MOTIFS.get(key)
        source = (
            simple_stock_master()
            if motif is None
            else stock_master(motif)
        )
        image = ImageOps.fit(
            source.convert("RGB"),
            TYPE_SIZE,
            method=Image.Resampling.LANCZOS,
        )
        path = os.path.join(TYPE_DIR, f"{key}.jpg")
        image.save(
            path,
            format="JPEG",
            quality=84,
            optimize=True,
            progressive=True,
        )
        print(f"type: {os.path.relpath(path, ROOT)} {os.path.getsize(path)} b")
    return 0


def write_brand_assets() -> int:
    """Логотип для сайта: шапка/подвал, favicon и apple-touch-icon."""
    os.makedirs(BRAND_DIR, exist_ok=True)
    for name, size in BRAND_ASSETS:
        image = logo_image(size)
        if image is None:
            print(f"brand: {name} — нет исходника logos-design/logo-light.png")
            return 1
        path = os.path.join(BRAND_DIR, f"{name}.png")
        image.save(path, format="PNG", optimize=True)
        print(f"brand: {os.path.relpath(path, ROOT)} {os.path.getsize(path)} b")
    return 0


def write_icons_partial() -> int:
    os.makedirs(os.path.dirname(ICONS_PARTIAL), exist_ok=True)
    markup = icon_symbols()
    with open(ICONS_PARTIAL, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "{% comment %}\n"
            "  Сгенерировано: .venv\\Scripts\\python.exe "
            "Catalog/_gen_stock_photos.py\n"
            "  Источник: shared.art.ICONS — те же иконки, что в десктоп-клиентах.\n"
            "  Руками не править: изменения перезапишет генератор.\n"
            "{% endcomment %}\n"
        )
        handle.write(markup)
        handle.write("\n")
    print(f"icons: {os.path.relpath(ICONS_PARTIAL, ROOT)} ({len(markup)} b)")
    return 0


def main() -> int:
    write_stock_images()
    write_type_images()
    write_icons_partial()
    return write_brand_assets()


if __name__ == "__main__":
    sys.exit(main())
