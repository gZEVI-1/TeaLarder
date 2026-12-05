"""Основные группы сортов чая — общие для сайта и десктоп-клиентов.

Модель ``Tea`` хранит 16 конкретных типов (шу пуэр и шен пуэр, четыре
разновидности улуна и т.д.). Для витрины, фильтров и страницы-обзора удобнее
крупные группы: «Улун», «Пуэр», «Красный». Модуль держит это соответствие в
одном месте, чтобы сайт и оба десктоп-клиента группировали одинаково.
"""

# (ключ группы, подпись, типы модели, которые в неё входят)
MAIN_TYPES = (
    ("white", "Белый", ("white",)),
    ("green", "Зелёный", ("green",)),
    ("matcha", "Матча", ("matcha",)),
    ("yellow", "Жёлтый", ("yellow",)),
    (
        "oolong",
        "Улун",
        ("oolongNF", "oolongSF", "oolongGD", "oolongTW", "oolongGaba"),
    ),
    ("red", "Красный", ("red",)),
    ("black", "Хэй Ча", ("black",)),
    ("puer", "Пуэр", ("puerSHU", "puerSHEN")),
    ("herbal", "Травяной", ("herbal",)),
    ("flavored", "Ароматизированный", ("flavored",)),
    ("other", "Другое", ("other",)),
)

GROUP_TYPES = {key: types for key, _label, types in MAIN_TYPES}
GROUP_LABELS = {key: label for key, label, _types in MAIN_TYPES}
GROUP_ICONS = {
    "white": "leaf",
    "green": "leaf",
    "matcha": "cup",
    "yellow": "sun",
    "oolong": "teapot",
    "red": "cup",
    "black": "cup",
    "puer": "teapot",
    "herbal": "leaf",
    "flavored": "star",
    "other": "grid",
}
GROUP_BY_TYPE = {
    tea_type: key
    for key, _label, types in MAIN_TYPES
    for tea_type in types
}


def group_for_type(tea_type: str | None) -> str:
    """Код конкретного типа → ключ основной группы."""
    if not tea_type:
        return "other"
    return GROUP_BY_TYPE.get(tea_type, "other")


def group_label(key: str) -> str:
    """Подпись группы по её ключу."""
    return GROUP_LABELS.get(key, GROUP_LABELS["other"])


def group_icon(key: str) -> str:
    """Имя иконки SVG-спрайта для группы."""
    return GROUP_ICONS.get(key, GROUP_ICONS["other"])
