"""Основные группы сортов чая — общие для сайта и десктоп-клиентов.

Модель ``Tea`` хранит 16 конкретных типов (шу пуэр и шен пуэр, четыре
разновидности улуна и т.д.). Для витрины, фильтров и страницы-обзора удобнее
крупные группы: «Улун», «Красный», отдельно «Шу Пуэр» и «Шен Пуэр». Модуль
держит это соответствие в одном месте, чтобы сайт и оба десктоп-клиента
группировали одинаково.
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
    ("puerSHU", "Шу Пуэр", ("puerSHU",)),
    ("puerSHEN", "Шен Пуэр", ("puerSHEN",)),
    ("herbal", "Травяной", ("herbal",)),
    ("flavored", "Ароматизированный", ("flavored",)),
    ("other", "Другое", ("other",)),
)

# Разделы «Матча» и «Ароматизированный» сняты с витрины: их карточки не
# выводятся на странице «Каталог», но сорта остаются в коллекции, в «Всех
# сортах» и в фильтрах. Так данные не теряются, а обзор не разрастается
# лишними разделами.
HIDDEN_GROUPS = frozenset({"matcha", "flavored"})

# Группы, которые показываем на странице-обзоре «Каталог».
CATALOG_GROUPS = tuple(
    item for item in MAIN_TYPES if item[0] not in HIDDEN_GROUPS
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
    "puerSHU": "teapot",
    "puerSHEN": "teapot",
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
