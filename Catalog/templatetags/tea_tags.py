"""Шаблонные теги витрины: стоковые сцены, подписи и форматирование чисел.

Сцена выбирается по типу чая той же функцией, что и в десктоп-клиентах
(``tea_art.motif_for_type``), поэтому карточка на сайте и в приложении
показывают один и тот же рисунок для сорта без своего фото. Цена и оценка
форматируются ``tea_format`` — теми же функциями, что в таблице и витрине.
"""

from django import template
from django.templatetags.static import static

from tea_art import motif_for_type, motif_title
from tea_format import format_mark, format_price

register = template.Library()


@register.filter
def money(value) -> str:
    """Цена с запятой и рублём, как в десктопе: «7,84 ₽»."""
    return format_price(value)


@register.filter
def mark(value) -> str:
    """Оценка со звёздочкой, как в карточном клиенте: «★ 9,9»."""
    return format_mark(value)


@register.simple_tag
def stock_photo(tea_type):
    """Путь к статической «фотографии» для сорта без снимка."""
    return static(f"catalog/stock/{motif_for_type(tea_type)}.jpg")


@register.simple_tag
def stock_alt(tea_type):
    """Подпись к стоковой сцене — для alt и подсказок."""
    return motif_title(tea_type)


@register.filter
def plural(value, forms: str) -> str:
    """Русское склонение по числу: {{ total }} {{ total|plural:"сорт,сорта,сортов" }}."""
    try:
        number = abs(int(value))
    except (TypeError, ValueError):
        return ""
    one, few, many = (forms.split(",") + ["", "", ""])[:3]
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return few
    return many
