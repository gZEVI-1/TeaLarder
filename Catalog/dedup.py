"""Поиск уже существующей копии сорта при переносе (issue #40).

``source_key`` — основной ключ, но старые переносы успели создать копии с
другими ключами. Чтобы такой перенос не добавлял ещё одну копию с новым
id, при отсутствии совпадения по ключу ищем запись с теми же полями.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

# Статус наличия не входит: его могли переключить на одной из сторон.
FINGERPRINT_FIELDS = (
    "name",
    "place_of_purchase",
    "tea_type",
    "price",
    "mark",
    "year_of_harvest",
    "place_of_harvest",
    "description",
)


def _text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _decimal(value) -> str:
    if value in (None, ""):
        return ""
    try:
        normalized = Decimal(str(value)).normalize()
    except (InvalidOperation, ValueError, TypeError):
        return _text(value)
    # format(..., "f") убирает экспоненту у 1E+1.
    return format(normalized, "f")


def fingerprint(values: dict) -> tuple[str, ...]:
    """Канонический набор полей, по которому копии считаются одной записью."""
    result = []
    for field in FINGERPRINT_FIELDS:
        value = values.get(field)
        if field in ("price", "mark"):
            result.append(_decimal(value))
            continue
        text = _text(value)
        if field == "place_of_harvest" and not text:
            text = "China"
        elif field == "tea_type" and not text:
            text = "other"
        result.append(text)
    return tuple(result)


def find_duplicate(queryset, values: dict):
    """Первая запись с тем же содержимым или ``None``.

    Сначала сужаем выборку по названию и месту покупки — этого достаточно,
    чтобы не сканировать весь каталог, — затем сравниваем отпечаток.
    """
    name = _text(values.get("name"))
    if not name:
        return None
    candidates = queryset.filter(name=name)
    place = _text(values.get("place_of_purchase"))
    if place:
        candidates = candidates.filter(place_of_purchase=place)
    target = fingerprint(values)
    for tea in candidates.only(*FINGERPRINT_FIELDS).order_by("id").iterator():
        if fingerprint({field: getattr(tea, field) for field in FINGERPRINT_FIELDS}) == target:
            return tea
    return None
