"""Единое форматирование чисел для витрины, таблицы и сайта.

Витрина и таблица показывают цену и оценку одинаково: запятая как десятичный
разделитель, « ₽» у цены, звёздочка перед оценкой. Сайт вызывает те же
функции через фильтры ``money`` и ``mark`` из ``Catalog/templatetags``,
поэтому «★ 9,9» на карточке и в десктопе — буквально одна строка кода.

Модуль зависит только от стандартной библиотеки: его импортируют оба
клиента (через customtkinter) и Django-шаблоны (``shared.format``).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

CURRENCY = "₽"
MARK_GLYPH = "★"
EMPTY = "—"


def to_decimal(value) -> Decimal | None:
    """Decimal из числа, строки API или None, если значения нет."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _trim(number: Decimal, places: int) -> str:
    """Фиксированное число знаков без хвостовых нулей и с запятой."""
    text = f"{number:.{places}f}".rstrip("0").rstrip(".")
    return (text or "0").replace(".", ",")


def format_price(value, currency: str = CURRENCY) -> str:
    """Цена для карточки, таблицы и страницы сорта: «7,84 ₽»."""
    number = to_decimal(value)
    if number is None:
        return EMPTY
    return f"{_trim(number, 2)} {currency}".strip()


def format_mark(value) -> str:
    """Оценка со звездой, как в карточном клиенте: «★ 9,9»."""
    number = to_decimal(value)
    if number is None:
        return f"{MARK_GLYPH} {EMPTY}"
    return f"{MARK_GLYPH} {_trim(number, 1)}"
