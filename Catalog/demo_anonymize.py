"""Обезличивание демо-каталога (этап 7.6).

Магазины и ссылки на них заменяются нейтральной «чайной лавкой», чтобы
демо-витрину можно было показывать в гифках и примерах. Цены, оценки,
годы, регионы и сами описания сохраняются — иначе витрина теряет смысл.
"""

import re

# Названия магазинов из текущей базы и частые площадки. Список можно
# пополнять: команда make_demo сообщает, сколько замен она сделала.
SHOP_PATTERNS = (
    r"Art of Tea",
    r"Чайная карта",
    r"TeaMur",
    r"mf tea",
    r"Tea875(?: Store)?",
    r"TeaYunMen",
    r"WOW!?\s*чай",
    r"Озон",
    r"Ozon",
    r"Вайлдберриз",
    r"Wildberries",
    r"Яндекс\s*Маркет",
    r"AliExpress",
    r"Алиэкспресс",
    r"Шанхай[^.,;!?]*",
)

_SHOP_RE = re.compile("|".join(f"(?:{part})" for part in SHOP_PATTERNS), re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_PHONE_RE = re.compile(r"\+?\d[\d\s()\-]{7,}\d")

DEMO_SHOP = "Чайная кладовая"


def anonymize_purchase(value: str | None) -> str:
    """Место покупки в демо всегда нейтральное."""
    if not value:
        return DEMO_SHOP
    return DEMO_SHOP


def anonymize_description(value: str | None) -> tuple[str, int]:
    """Убирает магазины, ссылки и телефоны. Возвращает текст и число замен."""
    if not value:
        return "", 0
    text, shop_count = _SHOP_RE.subn(DEMO_SHOP, value)
    text, url_count = _URL_RE.subn("", text)
    text, phone_count = _PHONE_RE.subn("", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text).strip()
    return text, shop_count + url_count + phone_count
