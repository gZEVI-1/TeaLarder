"""Шаблонные теги витрины: стоковая картинка, подписи и форматирование чисел.

Для сортов без своего фото теперь используется один и тот же простой рисунок
(два листочка), а не сцена по типу чая. Цена и оценка форматируются
``shared.format`` — теми же функциями, что в таблице и витрине.
"""

from django import template
from django.templatetags.static import static

from shared.format import format_mark, format_price

register = template.Library()

STOCK_IMAGE = "catalog/stock/leaves.jpg"
STOCK_TITLE = "Два чайных листочка"


@register.filter
def money(value) -> str:
    """Цена с запятой и рублём, как в десктопе: «7,84 ₽»."""
    return format_price(value)


@register.filter
def mark(value) -> str:
    """Оценка со звёздочкой, как в карточном клиенте: «★ 9,9»."""
    return format_mark(value)


@register.simple_tag
def stock_photo(*_args, **_kwargs):
    """Путь к единой статической «фотографии» для сорта без снимка."""
    return static(STOCK_IMAGE)


@register.simple_tag
def stock_alt(*_args, **_kwargs):
    """Подпись к стоковой картинке — для alt и подсказок."""
    return STOCK_TITLE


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
