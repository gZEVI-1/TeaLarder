"""Арт-библиотека Tea Larder: линейные иконки и «стоковые» сцены чая.

Зависит только от Pillow, поэтому одним и тем же рисунком пользуются
десктоп-клиенты (``desktop/showcase.py``, ``desktop/table.py``), веб-витрина
(через ``Catalog/_gen_stock_photos.py`` и шаблонные теги) и генератор

Почему рисунок, а не готовые фотографии: у сорта может не быть собственного
снимка, а чужой сток в каталог не поставить из-за лицензии. Поэтому для
каждого типа чая нарисована своя сцена в общей тёплой палитре — витрина
выглядит цельно, даже когда фотографий нет вовсе.

Иконки заданы в сетке 24×24 штриховыми примитивами и рисуются с
четырёхкратным увеличением, чтобы края оставались гладкими.
"""

from __future__ import annotations

import math
import random
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageOps

# ---------------------------------------------------------------------------
# Иконки
# ---------------------------------------------------------------------------

# Примитивы: ("path", d), ("line", x1, y1, x2, y2), ("circle", cx, cy, r),
# ("arc", cx, cy, r, start, end), ("dot", cx, cy, r), ("poly", points),
# ("rect", x0, y0, x1, y1, radius).
ICONS: dict[str, dict] = {
    "leaf": {
        "prims": [
            ("path", "M4 20 C5 11.5 11 5 20 4 C19.6 12.4 13.2 19 4 20 Z"),
            ("path", "M4.2 19.8 C9 15 13 11 19.2 4.8"),
        ],
    },
    "cup": {
        "prims": [
            ("path", "M5.4 10.4 L16.8 10.4 L16.8 14.8 C16.8 18 14.6 20.2 11.1 "
                     "20.2 C7.6 20.2 5.4 18 5.4 14.8 Z"),
            ("path", "M16.8 11.8 C19 11.8 20.4 13 20.4 14.6 C20.4 16.2 19 17.4 "
                     "16.8 17.4"),
            ("path", "M4 21.6 L20 21.6"),
            ("path", "M9.4 7.6 C10.4 6 8.6 4.8 9.6 3.2"),
            ("path", "M13.6 7.6 C14.6 6 12.8 4.8 13.8 3.2"),
        ],
    },
    "teapot": {
        "prims": [
            ("path", "M5 12.4 C5 8.8 8 6.6 11.6 6.6 C15.2 6.6 18.2 8.8 18.2 "
                     "12.4 C18.2 16 15.6 18.2 11.6 18.2 C7.6 18.2 5 16 5 12.4 Z"),
            ("path", "M5 12.8 C2.6 12.4 1.6 10.6 2.2 8.8"),
            ("path", "M18.2 12.8 C20.6 12.4 21.6 10.6 21 8.8"),
            ("path", "M9 6.8 C9 5.4 10.1 4.4 11.6 4.4 C13.1 4.4 14.2 5.4 14.2 6.8"),
            ("dot", 11.6, 3.2, 1.1),
            ("path", "M7.2 18.6 L16 18.6"),
        ],
    },
    "search": {
        "prims": [
            ("circle", 10.6, 10.6, 6.4),
            ("path", "M15.3 15.3 L20.2 20.2"),
        ],
    },
    "plus": {
        "prims": [
            ("path", "M12 5 L12 19"),
            ("path", "M5 12 L19 12"),
        ],
    },
    "pencil": {
        "prims": [
            ("path", "M4 20 L4.6 15.8 L15.6 4.8 L19.2 8.4 L8.2 19.4 Z"),
            ("path", "M13.6 6.8 L17.2 10.4"),
            ("path", "M4.6 15.8 L8.2 19.4"),
        ],
    },
    "check": {
        "prims": [
            ("path", "M4.6 12.8 L9.8 18 L19.4 6.4"),
        ],
    },
    "trash": {
        "prims": [
            ("path", "M4 6.8 L20 6.8"),
            ("path", "M9.6 6.8 L9.6 4.4 L14.4 4.4 L14.4 6.8"),
            ("path", "M6.4 6.8 L7.4 20 L16.6 20 L17.6 6.8"),
            ("path", "M10.4 10.4 L10.8 16.6"),
            ("path", "M13.6 10.4 L13.2 16.6"),
        ],
    },
    "refresh": {
        "prims": [
            ("arc", 12, 12, 7.2, 42, 308),
            ("poly", [(14.4, 2.6), (19.6, 7.0), (13.0, 8.4)]),
        ],
    },
    "filter": {
        "prims": [
            ("path", "M4 6.6 L20 6.6"),
            ("path", "M7 12 L17 12"),
            ("path", "M10 17.4 L14 17.4"),
        ],
    },
    "sort": {
        "prims": [
            ("path", "M8 19.4 L8 4.6"),
            ("path", "M4.8 8 L8 4.6 L11.2 8"),
            ("path", "M16 4.6 L16 19.4"),
            ("path", "M12.8 16 L16 19.4 L19.2 16"),
        ],
    },
    "up": {
        "prims": [
            ("path", "M12 19.4 L12 4.8"),
            ("path", "M5.4 11.4 L12 4.8 L18.6 11.4"),
        ],
    },
    "down": {
        "prims": [
            ("path", "M12 4.6 L12 19.2"),
            ("path", "M5.4 12.6 L12 19.2 L18.6 12.6"),
        ],
    },
    "star": {
        "prims": [
            ("poly", []),  # подставляется ниже: _star_points
        ],
    },
    "pin": {
        "prims": [
            ("path", "M12 20.8 C7.4 15.4 5 12.4 5 9.4 C5 5.7 8.1 2.8 12 2.8 "
                     "C15.9 2.8 19 5.7 19 9.4 C19 12.4 16.6 15.4 12 20.8 Z"),
            ("dot", 12, 9.4, 2.6),
        ],
    },
    "calendar": {
        "prims": [
            ("rect", 4.6, 6.2, 19.4, 20, 2.4),
            ("path", "M4.6 11.2 L19.4 11.2"),
            ("path", "M9 4.2 L9 8"),
            ("path", "M15 4.2 L15 8"),
        ],
    },
    "tag": {
        "prims": [
            ("path", "M4 4 L10.6 4 L20 13.4 L13.4 20 L4 10.6 Z"),
            ("dot", 8.4, 8.4, 1.7),
        ],
    },
    "clock": {
        "prims": [
            ("circle", 12, 12, 8),
            ("path", "M12 6.8 L12 12.4 L16.2 14.6"),
        ],
    },
    "grid": {
        "prims": [
            ("rect", 4.4, 4.4, 10.4, 10.4, 1.8),
            ("rect", 13.6, 4.4, 19.6, 10.4, 1.8),
            ("rect", 4.4, 13.6, 10.4, 19.6, 1.8),
            ("rect", 13.6, 13.6, 19.6, 19.6, 1.8),
        ],
    },
    "close": {
        "prims": [
            ("path", "M6.2 6.2 L17.8 17.8"),
            ("path", "M17.8 6.2 L6.2 17.8"),
        ],
    },
    "sun": {
        "prims": [
            ("circle", 12, 12, 4.2),
            ("path", "M12 2.6 L12 5"),
            ("path", "M12 19 L12 21.4"),
            ("path", "M2.6 12 L5 12"),
            ("path", "M19 12 L21.4 12"),
            ("path", "M5.4 5.4 L7.1 7.1"),
            ("path", "M16.9 16.9 L18.6 18.6"),
            ("path", "M18.6 5.4 L16.9 7.1"),
            ("path", "M7.1 16.9 L5.4 18.6"),
        ],
    },
    # Шестерёнка и силуэт человека: настройки и аккаунт в верхней панели
    # десктопных клиентов (issue #34). Осевые «зубцы» рисуем линиями, чтобы
    # иконка одинаково читалась в 16 и 32 px.
    "gear": {
        "prims": [
            ("circle", 12, 12, 7.2),
            ("circle", 12, 12, 2.7),
            ("line", 19.2, 12, 21.2, 12),
            ("line", 4.8, 12, 2.8, 12),
            ("line", 12, 19.2, 12, 21.2),
            ("line", 12, 4.8, 12, 2.8),
            ("line", 17.1, 17.1, 18.5, 18.5),
            ("line", 6.9, 17.1, 5.5, 18.5),
            ("line", 17.1, 6.9, 18.5, 5.5),
            ("line", 6.9, 6.9, 5.5, 5.5),
        ],
    },
    "person": {
        "prims": [
            ("circle", 12, 8.1, 3.6),
            ("path", "M5.1 20.6 C5.1 16.3 8.3 13.7 12 13.7 "
                     "C15.7 13.7 18.9 16.3 18.9 20.6"),
        ],
    },
}


def _star_points(
    cx: float,
    cy: float,
    outer: float,
    inner: float,
    tips: int = 5,
    rotation: float = -90.0,
) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for index in range(tips * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.radians(rotation + index * 180.0 / tips)
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


# Звезда описывается аналитически: вписывать координаты вручную неудобно.
ICONS["star"]["prims"] = [("poly", _star_points(12, 12.4, 8.4, 3.7))]

_TOKEN = re.compile(r"[MLCZmlcz]|-?\d+(?:\.\d+)?")


def _cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 16,
) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for step in range(1, steps + 1):
        t = step / steps
        mt = 1.0 - t
        x = (
            mt**3 * p0[0]
            + 3 * mt * mt * t * p1[0]
            + 3 * mt * t * t * p2[0]
            + t**3 * p3[0]
        )
        y = (
            mt**3 * p0[1]
            + 3 * mt * mt * t * p1[1]
            + 3 * mt * t * t * p2[1]
            + t**3 * p3[1]
        )
        points.append((x, y))
    return points


def _parse_path(d: str) -> list[tuple[float, float]]:
    """Разбирает абсолютные M/L/C/Z — большего набора иконкам не нужно."""
    tokens = _TOKEN.findall(d)
    points: list[tuple[float, float]] = []
    current = (0.0, 0.0)
    start = (0.0, 0.0)
    command = "M"
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.isalpha():
            command = token.upper()
            index += 1
            if command == "Z":
                points.append(start)
            continue
        if command == "M":
            current = (float(tokens[index]), float(tokens[index + 1]))
            index += 2
            start = current
            points.append(current)
            command = "L"
        elif command == "L":
            current = (float(tokens[index]), float(tokens[index + 1]))
            index += 2
            points.append(current)
        elif command == "C":
            x1, y1, x2, y2, x3, y3 = (
                float(value) for value in tokens[index:index + 6]
            )
            index += 6
            points.extend(_cubic(current, (x1, y1), (x2, y2), (x3, y3)))
            current = (x3, y3)
        else:  # неизвестная команда — пропускаем токен
            index += 1
    return points


def _rgba(color) -> tuple[int, int, int, int]:
    if isinstance(color, tuple):
        return color if len(color) == 4 else (*color[:3], 255)
    value = color.lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    return (
        int(value[0:2], 16),
        int(value[2:4], 16),
        int(value[4:6], 16),
        255,
    )


def _round_caps(draw, points, width: int, color) -> None:
    radius = max(1, width / 2)
    for x, y in (points[0], points[-1]):
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=color,
        )


def _draw_primitive(draw, prim, scale: float, width: int, color) -> None:
    kind = prim[0]
    if kind == "path":
        points = [(x * scale, y * scale) for x, y in _parse_path(prim[1])]
        if len(points) < 2:
            return
        draw.line(points, fill=color, width=width, joint="curve")
        _round_caps(draw, points, width, color)
    elif kind == "line":
        _, x1, y1, x2, y2 = prim
        points = [(x1 * scale, y1 * scale), (x2 * scale, y2 * scale)]
        draw.line(points, fill=color, width=width)
        _round_caps(draw, points, width, color)
    elif kind == "circle":
        _, cx, cy, radius = prim
        draw.ellipse(
            (
                (cx - radius) * scale,
                (cy - radius) * scale,
                (cx + radius) * scale,
                (cy + radius) * scale,
            ),
            outline=color,
            width=width,
        )
    elif kind == "arc":
        _, cx, cy, radius, start, end = prim
        draw.arc(
            (
                (cx - radius) * scale,
                (cy - radius) * scale,
                (cx + radius) * scale,
                (cy + radius) * scale,
            ),
            start=start,
            end=end,
            fill=color,
            width=width,
        )
    elif kind == "dot":
        _, cx, cy, radius = prim
        draw.ellipse(
            (
                (cx - radius) * scale,
                (cy - radius) * scale,
                (cx + radius) * scale,
                (cy + radius) * scale,
            ),
            fill=color,
        )
    elif kind == "poly":
        draw.polygon(
            [(x * scale, y * scale) for x, y in prim[1]],
            fill=color,
        )
    elif kind == "rect":
        _, x0, y0, x1, y1, radius = prim
        draw.rounded_rectangle(
            (x0 * scale, y0 * scale, x1 * scale, y1 * scale),
            radius=radius * scale,
            outline=color,
            width=width,
        )


@lru_cache(maxsize=512)
def icon(name: str, size: int = 20, color: str = "#2A3122") -> Image.Image:
    """Линейная иконка в RGBA, ровно size×size пикселей."""
    size = max(1, int(size))
    spec = ICONS.get(name)
    if spec is None:
        return Image.new("RGBA", (size, size), (0, 0, 0, 0))

    supersample = 4
    canvas = max(8, size) * supersample
    scale = canvas / 24.0
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    color_rgba = _rgba(color)
    width = max(1, int(round(spec.get("stroke", 1.9) * scale)))
    for prim in spec["prims"]:
        _draw_primitive(draw, prim, scale, width, color_rgba)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def _arc_svg(
    cx: float,
    cy: float,
    radius: float,
    start: float,
    end: float,
) -> str:
    """Дуга PIL (углы по часовой, y вниз) → команда A в SVG."""
    start_angle = math.radians(start)
    end_angle = math.radians(end)
    x1 = cx + radius * math.cos(start_angle)
    y1 = cy + radius * math.sin(start_angle)
    x2 = cx + radius * math.cos(end_angle)
    y2 = cy + radius * math.sin(end_angle)
    large_arc = 1 if (end - start) % 360 > 180 else 0
    return (
        f"M {x1:.2f} {y1:.2f} "
        f"A {radius:.2f} {radius:.2f} 0 {large_arc} 1 {x2:.2f} {y2:.2f}"
    )


def icon_symbols(names=None) -> str:
    """SVG-спрайт из тех же примитивов: иконки сайта совпадают с десктопом.

    Возвращает набор <symbol id="i-имя" viewBox="0 0 24 24"> — вставляется
    в HTML один раз, дальше используется через <use href="#i-имя">.
    """
    selected = tuple(names) if names else tuple(ICONS)
    symbols: list[str] = []
    for name in selected:
        spec = ICONS.get(name)
        if spec is None:
            continue
        stroke_width = spec.get("stroke", 1.9)
        stroked: list[str] = []
        filled: list[str] = []
        for prim in spec["prims"]:
            kind = prim[0]
            if kind == "path":
                stroked.append(f'<path d="{prim[1]}"/>')
            elif kind == "line":
                _, x1, y1, x2, y2 = prim
                stroked.append(
                    f'<path d="M {x1:.2f} {y1:.2f} L {x2:.2f} {y2:.2f}"/>'
                )
            elif kind == "circle":
                _, cx, cy, radius = prim
                stroked.append(
                    f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}"/>'
                )
            elif kind == "arc":
                _, cx, cy, radius, start, end = prim
                stroked.append(
                    f'<path d="{_arc_svg(cx, cy, radius, start, end)}"/>'
                )
            elif kind == "dot":
                _, cx, cy, radius = prim
                filled.append(
                    f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}"/>'
                )
            elif kind == "poly":
                points = " ".join(f"{x:.2f},{y:.2f}" for x, y in prim[1])
                filled.append(f'<polygon points="{points}"/>')
            elif kind == "rect":
                _, x0, y0, x1, y1, radius = prim
                stroked.append(
                    f'<rect x="{x0:.2f}" y="{y0:.2f}" '
                    f'width="{x1 - x0:.2f}" height="{y1 - y0:.2f}" '
                    f'rx="{radius:.2f}"/>'
                )
        body = ""
        if stroked:
            body += (
                f'<g fill="none" stroke="currentColor" '
                f'stroke-width="{stroke_width}" stroke-linecap="round" '
                f'stroke-linejoin="round">{"".join(stroked)}</g>'
            )
        if filled:
            body += (
                f'<g fill="currentColor" stroke="none">{"".join(filled)}</g>'
            )
        symbols.append(
            f'<symbol id="i-{name}" viewBox="0 0 24 24">{body}</symbol>'
        )
    return "\n".join(symbols)


# ---------------------------------------------------------------------------
# «Стоковые» сцены
# ---------------------------------------------------------------------------

MASTER_SIZE = (900, 675)

MOTIF_BY_TYPE = {
    "white": "green",
    "green": "green",
    "yellow": "green",
    "matcha": "matcha",
    "oolongNF": "oolong",
    "oolongSF": "oolong",
    "oolongGD": "oolong",
    "oolongTW": "oolong",
    "oolongGaba": "oolong",
    "red": "red",
    "black": "black",
    "puerSHU": "puer",
    "puerSHEN": "puer",
    "herbal": "herbal",
    "flavored": "flavored",
    "other": "other",
}

MOTIF_TITLES = {
    "green": "Чашка зелёного чая",
    "matcha": "Матча в чаше с венчиком",
    "oolong": "Чайник улуна и пиалы",
    "red": "Красный чай в фарфоре",
    "black": "Хэй ча в глиняной пиале",
    "puer": "Блин пуэра на столе",
    "herbal": "Травяной настой в стекле",
    "flavored": "Ароматизированный чай с лепестками",
    "other": "Чайные листья на льне",
}

MOTIFS = tuple(dict.fromkeys(MOTIF_BY_TYPE.values()))


def motif_for_type(tea_type: str | None) -> str:
    """Код типа чая → сцена. Идентификатор сцены возвращается как есть."""
    if not tea_type:
        return "other"
    if tea_type in MOTIF_TITLES:
        return tea_type
    return MOTIF_BY_TYPE.get(tea_type, "other")


def motif_title(tea_type: str | None) -> str:
    return MOTIF_TITLES.get(motif_for_type(tea_type), MOTIF_TITLES["other"])


def _box(cx: float, cy: float, rx: float, ry: float) -> tuple[float, ...]:
    return (cx - rx, cy - ry, cx + rx, cy + ry)


def _mix(a, b, ratio: float) -> tuple[int, int, int]:
    return tuple(
        int(round(start + (end - start) * ratio))
        for start, end in zip(a, b)
    )


def _gradient(
    size: tuple[int, int],
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
) -> Image.Image:
    width, height = size
    strip = Image.new("RGB", (1, height))
    pixels = strip.load()
    for y in range(height):
        pixels[0, y] = _mix(top, bottom, y / max(1, height - 1))
    return strip.resize(size, Image.Resampling.BILINEAR)


def _rgba_layer(image: Image.Image) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    return layer, ImageDraw.Draw(layer)


def _flatten(base: Image.Image, layer: Image.Image, blur: float = 0.0) -> Image.Image:
    if blur > 0:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def _soft_shadow(
    image: Image.Image,
    box: tuple[float, float, float, float],
    *,
    alpha: int = 70,
    blur: float = 18,
    color: tuple[int, int, int] = (58, 44, 30),
) -> Image.Image:
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).ellipse(box, fill=alpha)
    mask = mask.filter(ImageFilter.GaussianBlur(blur))
    return Image.composite(Image.new("RGB", image.size, color), image, mask)


def _poly_shadow(
    image: Image.Image,
    polygons: list[list[tuple[float, float]]],
    *,
    alpha: int = 80,
    blur: float = 8,
    offset: tuple[float, float] = (4, 7),
    color: tuple[int, int, int] = (58, 44, 30),
) -> Image.Image:
    mask = Image.new("L", image.size, 0)
    draw = ImageDraw.Draw(mask)
    for polygon in polygons:
        draw.polygon(
            [(x + offset[0], y + offset[1]) for x, y in polygon],
            fill=alpha,
        )
    mask = mask.filter(ImageFilter.GaussianBlur(blur))
    return Image.composite(Image.new("RGB", image.size, color), image, mask)


def _light_pool(
    image: Image.Image,
    box: tuple[float, float, float, float],
    color: tuple[int, int, int] = (255, 244, 224),
    alpha: int = 70,
    blur: float = 60,
) -> Image.Image:
    layer, draw = _rgba_layer(image)
    draw.ellipse(box, fill=(*color, alpha))
    return _flatten(image, layer, blur)


def _leaf_poly(
    cx: float,
    cy: float,
    length: float,
    width: float,
    angle: float,
) -> list[tuple[float, float]]:
    """Контур чайного листа: две симметричные дуги через синус."""
    radians = math.radians(angle)
    cos_a, sin_a = math.cos(radians), math.sin(radians)
    upper: list[tuple[float, float]] = []
    lower: list[tuple[float, float]] = []
    steps = 26
    for step in range(steps + 1):
        ratio = step / steps
        x = (ratio - 0.5) * length
        half = (width / 2) * math.sin(math.pi * ratio)
        for target, offset in ((upper, -half), (lower, half)):
            target.append(
                (
                    cx + x * cos_a - offset * sin_a,
                    cy + x * sin_a + offset * cos_a,
                )
            )
    return upper + lower[::-1]


def _draw_leaf(
    draw,
    polygon: list[tuple[float, float]],
    fill: tuple[int, int, int],
    vein: tuple[int, int, int] | None = None,
    width: int = 2,
) -> None:
    draw.polygon(polygon, fill=fill)
    if vein is None:
        return
    start = polygon[0]
    end = polygon[len(polygon) // 2 - 1]
    draw.line([start, end], fill=vein, width=width, joint="curve")


def _steam_curve(
    draw,
    cx: float,
    base_y: float,
    height: float,
    *,
    color,
    width: int,
    phase: float = 0.0,
    spread: float = 0.10,
) -> None:
    points: list[tuple[float, float]] = []
    steps = 26
    for step in range(steps + 1):
        ratio = step / steps
        x = cx + math.sin(ratio * math.pi * 2.1 + phase) * height * spread * (
            1 - ratio * 0.35
        )
        points.append((x, base_y - height * ratio))
    draw.line(points, fill=color, width=width, joint="curve")


def _wood_grain(
    image: Image.Image,
    *,
    color: tuple[int, int, int] = (30, 20, 12),
    alpha: int = 26,
    seed: int = 11,
) -> Image.Image:
    width, height = image.size
    layer, draw = _rgba_layer(image)
    rng = random.Random(seed)
    for _ in range(14):
        base_y = rng.uniform(0, height)
        amplitude = rng.uniform(4, 14)
        points = []
        for step in range(0, 25):
            x = width * step / 24
            y = base_y + math.sin(step * 0.7 + rng.random()) * amplitude
            points.append((x, y))
        draw.line(points, fill=(*color, alpha), width=max(1, int(height * 0.003)))
    return _flatten(image, layer, blur=3)


def _linen(image: Image.Image) -> Image.Image:
    width, height = image.size
    layer, draw = _rgba_layer(image)
    step = max(6, int(min(width, height) * 0.016))
    for offset in range(-height, width, step):
        draw.line(
            [(offset, 0), (offset + height, height)],
            fill=(255, 255, 255, 26),
            width=1,
        )
        draw.line(
            [(offset + height, 0), (offset, height)],
            fill=(120, 100, 70, 14),
            width=1,
        )
    return _flatten(image, layer)


def _finish(master: Image.Image, vignette: float = 0.24) -> Image.Image:
    """Общая «фотографическая» доводка: виньетка, зерно, тёплый свет."""
    width, height = master.size
    master = _light_pool(
        master,
        (width * 0.06, height * 0.02, width * 0.72, height * 0.55),
        alpha=46,
        blur=width * 0.09,
    )

    small = Image.new("L", (max(2, width // 6), max(2, height // 6)), 0)
    pixels = small.load()
    for y in range(small.height):
        for x in range(small.width):
            nx = (x + 0.5) / small.width * 2 - 1
            ny = (y + 0.5) / small.height * 2 - 1
            radius = min(1.0, math.hypot(nx * 0.94, ny * 0.94))
            pixels[x, y] = int(255 * vignette * (radius ** 1.8))
    mask = small.resize((width, height), Image.Resampling.BICUBIC)
    master = Image.composite(
        Image.new("RGB", master.size, (34, 26, 18)), master, mask
    )

    noise = Image.effect_noise((width, height), 18).convert("RGB")
    return Image.blend(master, noise, 0.045)


# --- Общие элементы сцен ---------------------------------------------------


def _paint_cup_top(
    paint,
    cx: float,
    cy: float,
    radius: float,
    *,
    cup,
    cup_edge,
    tea,
    tea_edge,
    saucer=None,
    saucer_edge=None,
    wall: float = 0.86,
) -> None:
    """Чашка сверху: блюдце, венчик, стенка, поверхность чая и блик."""
    if saucer is not None:
        paint.ellipse(
            _box(cx, cy, radius * 1.34, radius * 1.32),
            fill=saucer,
            outline=saucer_edge or saucer,
            width=max(2, int(radius * 0.05)),
        )
    paint.ellipse(
        _box(cx, cy, radius, radius * 0.985),
        fill=cup,
        outline=cup_edge,
        width=max(2, int(radius * 0.055)),
    )
    paint.ellipse(
        _box(cx, cy, radius * wall, radius * wall * 0.985),
        outline=cup_edge,
        width=max(1, int(radius * 0.028)),
    )
    tea_radius = radius * wall * 0.92
    paint.ellipse(
        _box(cx, cy, tea_radius, tea_radius * 0.985),
        fill=tea,
        outline=tea_edge,
        width=max(1, int(radius * 0.025)),
    )
    # Блик — светлая дуга по внутренней стенке, а не белое пятно: так
    # поверхность остаётся чаем, а не наклейкой.
    paint.arc(
        _box(cx, cy, tea_radius * 0.92, tea_radius * 0.905),
        start=198,
        end=284,
        fill=(*_mix(tea, (255, 248, 232), 0.58), 156),
        width=max(2, int(tea_radius * 0.09)),
    )


def _paint_leaves(
    image: Image.Image,
    placements: tuple[tuple[float, float, float, float], ...],
    *,
    leaf: tuple[int, int, int],
    vein: tuple[int, int, int],
    shadow: tuple[int, int, int],
) -> Image.Image:
    width, height = image.size
    polygons = [
        _leaf_poly(
            width * fx,
            height * fy,
            height * length,
            height * length * 0.42,
            angle,
        )
        for fx, fy, length, angle in placements
    ]
    image = _poly_shadow(
        image,
        polygons,
        alpha=64,
        blur=height * 0.014,
        color=shadow,
    )
    layer, paint = _rgba_layer(image)
    for polygon in polygons:
        _draw_leaf(
            paint,
            polygon,
            leaf,
            vein,
            max(2, int(height * 0.006)),
        )
    return _flatten(image, layer, blur=1)


# --- Сцена 1-3-4-5: чай в чашке сверху -------------------------------------


def _scene_cup_top(
    *,
    bg_top: tuple[int, int, int],
    bg_bottom: tuple[int, int, int],
    saucer: tuple[int, int, int],
    saucer_edge: tuple[int, int, int],
    cup: tuple[int, int, int],
    cup_edge: tuple[int, int, int],
    tea: tuple[int, int, int],
    tea_edge: tuple[int, int, int],
    leaf: tuple[int, int, int],
    leaf_vein: tuple[int, int, int],
    shadow: tuple[int, int, int] = (58, 44, 30),
    glow: int = 0,
    wood: int = 0,
    seed: int = 3,
    cup_scale: float = 1.0,
) -> Image.Image:
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), bg_top, bg_bottom)
    if wood:
        image = _wood_grain(image, color=(20, 13, 8), alpha=wood, seed=seed)
    if glow:
        image = _light_pool(
            image,
            (width * 0.08, -height * 0.12, width * 0.82, height * 0.66),
            alpha=glow,
            blur=width * 0.12,
        )

    cx, cy = width * 0.5, height * 0.545
    outer = height * 0.405
    image = _soft_shadow(
        image,
        (
            cx - outer * 1.06,
            cy - outer * 0.46,
            cx + outer * 1.06,
            cy + outer * 0.94,
        ),
        alpha=96 if glow else 64,
        blur=height * 0.055,
        color=shadow,
    )

    cup_radius = height * 0.287 * cup_scale
    layer, paint = _rgba_layer(image)
    _paint_cup_top(
        paint,
        cx,
        cy,
        cup_radius,
        cup=cup,
        cup_edge=cup_edge,
        tea=tea,
        tea_edge=tea_edge,
        saucer=saucer,
        saucer_edge=saucer_edge,
    )
    # Мягкий свет по верхней левой кромке чашки.
    paint.arc(
        (
            cx - cup_radius * 0.99,
            cy - cup_radius * 0.99,
            cx + cup_radius * 0.99,
            cy + cup_radius * 0.99,
        ),
        start=188,
        end=268,
        fill=(255, 255, 255, 96),
        width=max(2, int(cup_radius * 0.05)),
    )
    image = _flatten(image, layer, blur=height * 0.002)

    return _paint_leaves(
        image,
        (
            (0.155, 0.235, 0.30, -32),
            (0.845, 0.205, 0.27, 28),
            (0.145, 0.815, 0.26, 16),
            (0.855, 0.835, 0.31, -14),
        ),
        leaf=leaf,
        vein=leaf_vein,
        shadow=shadow,
    )


def _scene_green() -> Image.Image:
    return _scene_cup_top(
        bg_top=(247, 241, 228),
        bg_bottom=(208, 196, 173),
        saucer=(248, 243, 232),
        saucer_edge=(219, 207, 186),
        cup=(253, 250, 243),
        cup_edge=(222, 209, 188),
        tea=(206, 183, 124),
        tea_edge=(179, 155, 99),
        leaf=(150, 164, 96),
        leaf_vein=(116, 130, 70),
        wood=16,
    )


def _scene_red() -> Image.Image:
    return _scene_cup_top(
        bg_top=(76, 55, 39),
        bg_bottom=(26, 18, 12),
        saucer=(239, 230, 213),
        saucer_edge=(203, 189, 165),
        cup=(250, 244, 233),
        cup_edge=(212, 198, 176),
        tea=(147, 58, 31),
        tea_edge=(103, 38, 20),
        leaf=(124, 86, 53),
        leaf_vein=(86, 57, 33),
        shadow=(8, 5, 3),
        glow=76,
        wood=28,
        seed=6,
        cup_scale=1.04,
    )


def _scene_black() -> Image.Image:
    return _scene_cup_top(
        bg_top=(54, 40, 31),
        bg_bottom=(16, 11, 7),
        saucer=(80, 54, 39),
        saucer_edge=(108, 76, 53),
        cup=(92, 62, 45),
        cup_edge=(126, 88, 61),
        tea=(99, 29, 18),
        tea_edge=(62, 17, 9),
        leaf=(74, 49, 32),
        leaf_vein=(46, 30, 18),
        shadow=(6, 4, 2),
        glow=38,
        wood=24,
        seed=8,
        cup_scale=1.04,
    )


# --- Сцена 2: матча в чаше с венчиком --------------------------------------


def _scene_matcha() -> Image.Image:
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (112, 88, 63), (48, 35, 25))
    image = _wood_grain(image, color=(20, 13, 8), alpha=34, seed=5)

    cx, cy = width * 0.44, height * 0.52
    bowl = height * 0.33
    image = _soft_shadow(
        image,
        (
            cx - bowl * 1.1,
            cy - bowl * 0.6,
            cx + bowl * 1.1,
            cy + bowl * 1.0,
        ),
        alpha=130,
        blur=height * 0.06,
        color=(12, 8, 5),
    )
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        _box(cx, cy, bowl, bowl * 0.99),
        fill=(56, 65, 46),
        outline=(90, 101, 72),
        width=int(height * 0.010),
    )
    draw.ellipse(_box(cx, cy, bowl * 0.90, bowl * 0.89), fill=(69, 79, 55))
    draw.ellipse(_box(cx, cy, bowl * 0.80, bowl * 0.79), fill=(39, 46, 32))
    matcha = bowl * 0.70
    draw.ellipse(_box(cx, cy, matcha, matcha * 0.99), fill=(124, 152, 68))

    layer, paint = _rgba_layer(image)
    rng = random.Random(21)
    for _ in range(280):
        angle = rng.uniform(0, math.tau)
        radius = matcha * math.sqrt(rng.random()) * 0.94
        spot = max(1.0, height * rng.uniform(0.002, 0.006))
        x = cx + math.cos(angle) * radius
        y = cy + math.sin(angle) * radius * 0.98
        shade = rng.choice([(158, 182, 96), (104, 130, 56), (188, 204, 128)])
        paint.ellipse(_box(x, y, spot, spot), fill=(*shade, rng.randint(90, 170)))
    paint.ellipse(
        _box(
            cx - matcha * 0.30,
            cy - matcha * 0.36,
            matcha * 0.32,
            matcha * 0.15,
        ),
        fill=(255, 255, 240, 44),
    )
    image = _flatten(image, layer, blur=2)

    # Венчик (часэн) сверху-сбоку: бамбуковый круг с зубцами и ручкой.
    layer, paint = _rgba_layer(image)
    wx, wy = width * 0.815, height * 0.640
    head = height * 0.105
    bamboo = (208, 178, 120)
    bamboo_dark = (168, 138, 88)
    for index in range(22):
        angle = math.tau * index / 22
        paint.line(
            [
                (
                    wx + math.cos(angle) * head * 0.18,
                    wy + math.sin(angle) * head * 0.18,
                ),
                (wx + math.cos(angle) * head, wy + math.sin(angle) * head),
            ],
            fill=(*bamboo, 235),
            width=max(2, int(height * 0.005)),
        )
    paint.ellipse(
        _box(wx, wy, head, head),
        outline=(*bamboo_dark, 255),
        width=max(3, int(height * 0.008)),
    )
    paint.ellipse(
        _box(wx, wy, head * 0.18, head * 0.18),
        fill=(*bamboo_dark, 255),
    )
    paint.line(
        [
            (wx + head * 0.55, wy + head * 0.55),
            (wx + head * 2.10, wy + head * 2.20),
        ],
        fill=(*bamboo_dark, 235),
        width=int(height * 0.030),
    )
    image = _flatten(image, layer, blur=1)

    # Горка порошка слева.
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        _box(width * 0.175, height * 0.790, height * 0.090, height * 0.042),
        fill=(133, 159, 74),
        outline=(104, 128, 56),
        width=2,
    )
    layer, paint = _rgba_layer(image)
    for _ in range(44):
        x = width * 0.175 + rng.uniform(-1, 1) * height * 0.075
        y = height * 0.790 + rng.uniform(-1, 1) * height * 0.032
        paint.ellipse(
            _box(x, y, height * 0.004, height * 0.004),
            fill=(172, 194, 108, 150),
        )
    image = _flatten(image, layer, blur=1)
    return image


# --- Сцена 6: чайник улуна и пиалы сверху ----------------------------------


def _scene_oolong() -> Image.Image:
    """Гайвань улуна: открытая чаша с чаем, крышка рядом и пиала."""
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (247, 238, 222), (206, 190, 162))
    image = _wood_grain(image, color=(120, 96, 66), alpha=12, seed=4)
    image = _light_pool(
        image,
        (width * 0.04, -height * 0.10, width * 0.82, height * 0.62),
        alpha=92,
        blur=width * 0.10,
    )

    cx, cy = width * 0.455, height * 0.495
    radius = height * 0.300
    image = _soft_shadow(
        image,
        (
            cx - radius * 1.10,
            cy - radius * 0.42,
            cx + radius * 1.42,
            cy + radius * 1.02,
        ),
        alpha=86,
        blur=height * 0.05,
    )

    layer, paint = _rgba_layer(image)
    porcelain = (252, 247, 238)
    porcelain_edge = (210, 196, 173)
    _paint_cup_top(
        paint,
        cx,
        cy,
        radius,
        cup=porcelain,
        cup_edge=porcelain_edge,
        tea=(196, 152, 88),
        tea_edge=(158, 116, 62),
        saucer=(245, 237, 222),
        saucer_edge=(208, 194, 170),
        wall=0.80,
    )
    paint.arc(
        (
            cx - radius * 0.98,
            cy - radius * 0.98,
            cx + radius * 0.98,
            cy + radius * 0.98,
        ),
        start=194,
        end=266,
        fill=(255, 255, 255, 110),
        width=max(2, int(radius * 0.045)),
    )

    # Крышка гайвани, сдвинутая в сторону: круг с кольцом и кнопкой.
    lid_x, lid_y = width * 0.795, height * 0.755
    lid = height * 0.145
    paint.ellipse(
        _box(lid_x, lid_y, lid * 1.10, lid * 1.08),
        fill=(240, 231, 214),
        outline=(206, 192, 168),
        width=max(2, int(lid * 0.06)),
    )
    paint.ellipse(
        _box(lid_x, lid_y, lid, lid * 0.985),
        fill=porcelain,
        outline=porcelain_edge,
        width=max(2, int(lid * 0.06)),
    )
    paint.ellipse(
        _box(lid_x, lid_y, lid * 0.78, lid * 0.77),
        outline=(224, 212, 190),
        width=max(1, int(lid * 0.035)),
    )
    paint.arc(
        (
            lid_x - lid * 0.86,
            lid_y - lid * 0.86,
            lid_x + lid * 0.86,
            lid_y + lid * 0.86,
        ),
        start=196,
        end=272,
        fill=(255, 255, 255, 120),
        width=max(2, int(lid * 0.05)),
    )
    paint.ellipse(
        _box(lid_x, lid_y, lid * 0.16, lid * 0.158),
        fill=(204, 168, 116),
    )

    # Пиала слева внизу.
    _paint_cup_top(
        paint,
        width * 0.175,
        height * 0.815,
        height * 0.098,
        cup=porcelain,
        cup_edge=porcelain_edge,
        tea=(196, 152, 88),
        tea_edge=(158, 116, 62),
        saucer=(245, 237, 222),
        saucer_edge=(208, 194, 170),
    )
    image = _flatten(image, layer, blur=height * 0.002)

    return _paint_leaves(
        image,
        (
            (0.075, 0.075, 0.19, 24),
            (0.940, 0.120, 0.17, -20),
            (0.545, 0.945, 0.16, 8),
        ),
        leaf=(150, 160, 98),
        vein=(112, 124, 70),
        shadow=(58, 44, 30),
    )


# --- Сцена 7: блин пуэра ---------------------------------------------------


def _scene_puer() -> Image.Image:
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (104, 78, 54), (44, 31, 21))
    image = _wood_grain(image, color=(18, 11, 6), alpha=36, seed=9)

    cx, cy = width * 0.545, height * 0.54
    radius = height * 0.345
    image = _soft_shadow(
        image,
        (
            cx - radius * 1.12,
            cy - radius * 0.45,
            cx + radius * 1.12,
            cy + radius * 1.05,
        ),
        alpha=130,
        blur=height * 0.05,
        color=(14, 9, 5),
    )

    layer, paint = _rgba_layer(image)
    paint.ellipse(
        _box(cx, cy, radius, radius * 0.985),
        fill=(108, 74, 48),
        outline=(140, 100, 66),
        width=int(height * 0.008),
    )
    paint.ellipse(
        _box(cx, cy, radius * 0.90, radius * 0.885),
        outline=(84, 56, 36),
        width=int(height * 0.005),
    )
    paint.ellipse(
        _box(cx, cy, radius * 0.62, radius * 0.61),
        fill=(120, 84, 55),
        outline=(92, 62, 40),
        width=int(height * 0.005),
    )
    paint.ellipse(
        _box(cx, cy, radius * 0.30, radius * 0.295),
        fill=(132, 94, 62),
        outline=(96, 66, 42),
        width=int(height * 0.004),
    )
    for index in range(36):
        angle = math.tau * index / 36
        paint.line(
            [
                (
                    cx + math.cos(angle) * radius * 0.92,
                    cy + math.sin(angle) * radius * 0.92 * 0.985,
                ),
                (
                    cx + math.cos(angle) * radius * 0.975,
                    cy + math.sin(angle) * radius * 0.975 * 0.985,
                ),
            ],
            fill=(78, 52, 33, 220),
            width=max(2, int(height * 0.005)),
        )
    for index in range(8):
        angle = math.tau * index / 8 + 0.30
        paint.ellipse(
            _box(
                cx + math.cos(angle) * radius * 0.46,
                cy + math.sin(angle) * radius * 0.455,
                height * 0.010,
                height * 0.010,
            ),
            fill=(64, 43, 27, 255),
        )

    # Вырезанный сектор: видна более светлая «мякоть».
    wedge = [
        (cx, cy),
        (
            cx + math.cos(math.radians(-18)) * radius,
            cy + math.sin(math.radians(-18)) * radius * 0.985,
        ),
        (
            cx + math.cos(math.radians(28)) * radius,
            cy + math.sin(math.radians(28)) * radius * 0.985,
        ),
    ]
    paint.polygon(wedge, fill=(154, 114, 76))
    paint.line(wedge[1:], fill=(96, 66, 42, 255), width=int(height * 0.005))
    rng = random.Random(33)
    for _ in range(70):
        ratio = rng.uniform(0.15, 0.98)
        angle = rng.uniform(-0.30, 0.48)
        paint.ellipse(
            _box(
                cx + math.cos(angle) * radius * ratio,
                cy + math.sin(angle) * radius * ratio,
                height * rng.uniform(0.0015, 0.004),
                height * rng.uniform(0.0015, 0.004),
            ),
            fill=(120, 84, 52, rng.randint(110, 200)),
        )
    image = _flatten(image, layer, blur=1)

    # Обёрточная бумага в углу.
    layer, paint = _rgba_layer(image)
    paint.polygon(
        [
            (0, 0),
            (width * 0.26, 0),
            (width * 0.19, height * 0.15),
            (0, height * 0.24),
        ],
        fill=(236, 224, 199, 240),
    )
    paint.line(
        [(width * 0.26, 0), (width * 0.055, height * 0.235)],
        fill=(206, 188, 156, 220),
        width=max(2, int(height * 0.004)),
    )
    image = _flatten(image, layer, blur=1)

    polygons = []
    rng = random.Random(15)
    for _ in range(9):
        bx = width * rng.uniform(0.03, 0.28)
        by = height * rng.uniform(0.64, 0.97)
        polygons.append(
            _leaf_poly(
                bx,
                by,
                height * rng.uniform(0.09, 0.16),
                height * rng.uniform(0.035, 0.060),
                rng.uniform(0, 180),
            )
        )
    image = _poly_shadow(
        image,
        polygons,
        alpha=90,
        blur=height * 0.01,
        color=(20, 12, 7),
    )
    layer, paint = _rgba_layer(image)
    for polygon in polygons:
        _draw_leaf(
            paint,
            polygon,
            (96, 68, 42),
            (68, 46, 28),
            max(2, int(height * 0.004)),
        )
    image = _flatten(image, layer, blur=1)
    return image


# --- Сцена 8-9: стекло с настоем (травяной / ароматизированный) ------------


def _scene_glass(
    liquid: tuple[int, int, int],
    petal: tuple[int, int, int],
    *,
    seed: int,
) -> Image.Image:
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (248, 242, 230), (222, 209, 186))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, height * 0.78, width, height), fill=(226, 212, 188))
    draw.line(
        [(0, height * 0.782), (width, height * 0.782)],
        fill=(202, 186, 158),
        width=max(2, int(height * 0.004)),
    )
    image = _light_pool(
        image,
        (width * 0.14, 0.0, width * 0.86, height * 0.62),
        alpha=80,
        blur=width * 0.10,
    )

    cx = width * 0.5
    top_y = height * 0.235
    bottom_y = height * 0.705
    top_rx = width * 0.105
    bottom_rx = width * 0.083
    bottom_ry = height * 0.021

    image = _soft_shadow(
        image,
        (
            cx - top_rx * 1.5,
            bottom_y - height * 0.01,
            cx + top_rx * 1.5,
            bottom_y + height * 0.075,
        ),
        alpha=90,
        blur=height * 0.030,
    )
    draw = ImageDraw.Draw(image)
    draw.ellipse(
        _box(cx, bottom_y + height * 0.014, top_rx * 1.42, height * 0.024),
        fill=(232, 219, 197),
        outline=(208, 192, 164),
        width=max(2, int(height * 0.004)),
    )

    glass: list[tuple[float, float]] = []
    for step in range(17):
        ratio = step / 16
        glass.append(
            (
                cx - (top_rx + (bottom_rx - top_rx) * ratio),
                top_y + (bottom_y - top_y) * ratio,
            )
        )
    for step in range(1, 13):
        angle = math.pi - math.pi * step / 12
        glass.append(
            (
                cx + bottom_rx * math.cos(angle),
                bottom_y + bottom_ry * math.sin(angle),
            )
        )
    for step in range(17):
        ratio = step / 16
        glass.append(
            (
                cx + (top_rx + (bottom_rx - top_rx) * (1 - ratio)),
                top_y + (bottom_y - top_y) * (1 - ratio),
            )
        )

    liquid_top = top_y + height * 0.085
    liquid_poly: list[tuple[float, float]] = []
    for step in range(17):
        ratio = step / 16
        liquid_poly.append(
            (
                cx
                - (top_rx * 0.88 + (bottom_rx * 0.86 - top_rx * 0.88) * ratio),
                liquid_top + (bottom_y - liquid_top) * ratio,
            )
        )
    for step in range(1, 13):
        angle = math.pi - math.pi * step / 12
        liquid_poly.append(
            (
                cx + bottom_rx * 0.86 * math.cos(angle),
                bottom_y + bottom_ry * 0.85 * math.sin(angle),
            )
        )
    for step in range(17):
        ratio = step / 16
        liquid_poly.append(
            (
                cx
                + (
                    top_rx * 0.88
                    + (bottom_rx * 0.86 - top_rx * 0.88) * (1 - ratio)
                ),
                liquid_top + (bottom_y - liquid_top) * (1 - ratio),
            )
        )

    layer, paint = _rgba_layer(image)
    paint.polygon(glass, fill=(250, 250, 246, 78))
    paint.polygon(liquid_poly, fill=(*liquid, 238))
    paint.ellipse(
        _box(cx, liquid_top, top_rx * 0.88, height * 0.013),
        fill=(*_mix(liquid, (255, 255, 255), 0.20), 255),
    )
    paint.ellipse(
        _box(cx, liquid_top, top_rx * 0.88, height * 0.013),
        outline=(*_mix(liquid, (0, 0, 0), 0.18), 160),
        width=max(1, int(height * 0.003)),
    )

    # Лепестки и кусочки фруктов внутри настоя.
    rng = random.Random(seed)
    for _ in range(7):
        px = cx + rng.uniform(-0.72, 0.72) * top_rx
        py = rng.uniform(liquid_top + height * 0.03, bottom_y - height * 0.03)
        radius = height * rng.uniform(0.008, 0.016)
        paint.ellipse(
            _box(px, py, radius * 1.4, radius),
            fill=(*petal, rng.randint(150, 225)),
        )

    # Дно стекла и блик по левой стенке.
    paint.ellipse(
        _box(cx, bottom_y, bottom_rx * 0.86, bottom_ry * 0.82),
        fill=(*_mix(liquid, (60, 40, 20), 0.25), 255),
        outline=(196, 206, 196, 200),
        width=max(2, int(height * 0.004)),
    )
    paint.line(
        [
            (cx - top_rx * 0.62, liquid_top + height * 0.02),
            (cx - bottom_rx * 0.58, bottom_y - height * 0.02),
        ],
        fill=(255, 255, 255, 120),
        width=max(2, int(height * 0.007)),
    )
    paint.line(
        glass,
        fill=(196, 206, 196, 225),
        width=max(2, int(height * 0.005)),
    )
    paint.ellipse(
        _box(cx, top_y, top_rx, height * 0.015),
        outline=(196, 206, 196, 235),
        width=max(2, int(height * 0.005)),
    )
    paint.ellipse(
        _box(cx, top_y, top_rx * 0.94, height * 0.013),
        outline=(214, 220, 212, 150),
        width=max(1, int(height * 0.003)),
    )

    for index, pct in enumerate((0.46, 0.54)):
        _steam_curve(
            paint,
            width * pct,
            top_y - height * 0.012,
            height * (0.15 + index * 0.03),
            color=(255, 252, 244, 84),
            width=max(2, int(height * 0.010)),
            phase=index * 2.1,
            spread=0.13,
        )
    image = _flatten(image, layer, blur=height * 0.003)
    return image


def _scene_herbal() -> Image.Image:
    return _scene_glass((210, 168, 92), (206, 158, 78), seed=4)


def _scene_flavored() -> Image.Image:
    return _scene_glass((224, 168, 150), (230, 132, 152), seed=8)


# --- Сцена 10: чайные листья на льне ---------------------------------------


def _scene_leaves() -> Image.Image:
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (243, 235, 218), (216, 204, 180))
    image = _linen(image)

    rng = random.Random(12)
    polygons = []
    shades: list[tuple[int, int, int]] = []
    for _ in range(12):
        length = height * rng.uniform(0.16, 0.30)
        polygons.append(
            _leaf_poly(
                width * rng.uniform(0.08, 0.92),
                height * rng.uniform(0.10, 0.90),
                length,
                length * rng.uniform(0.36, 0.50),
                rng.uniform(0, 180),
            )
        )
        shades.append(
            rng.choice(
                [
                    (150, 164, 96),
                    (168, 174, 112),
                    (128, 142, 82),
                    (186, 178, 118),
                ]
            )
        )
    image = _poly_shadow(image, polygons, alpha=70, blur=height * 0.012)
    layer, paint = _rgba_layer(image)
    for polygon, shade in zip(polygons, shades):
        _draw_leaf(
            paint,
            polygon,
            shade,
            _mix(shade, (70, 74, 40), 0.35),
            max(2, int(height * 0.005)),
        )
    for _ in range(5):
        bx = width * rng.uniform(0.10, 0.90)
        by = height * rng.uniform(0.12, 0.88)
        radius = height * rng.uniform(0.012, 0.020)
        paint.ellipse(_box(bx, by, radius * 1.3, radius), fill=(178, 124, 72, 235))
        paint.ellipse(
            _box(bx, by, radius * 0.5, radius * 0.4),
            fill=(206, 158, 96, 220),
        )
    image = _flatten(image, layer, blur=1)
    return image


_BUILDERS = {
    "green": _scene_green,
    "matcha": _scene_matcha,
    "oolong": _scene_oolong,
    "red": _scene_red,
    "black": _scene_black,
    "puer": _scene_puer,
    "herbal": _scene_herbal,
    "flavored": _scene_flavored,
    "other": _scene_leaves,
}


# --- Единая стоковая картинка: два листочка ---------------------------------
#
# Витрина показывает один и тот же простой рисунок для всех сортов без своего
# фото: так карточки не различаются «случайными» сценами, а отсутствие снимка
# читается сразу. Для отсутствующих в наличии картинка обесцвечивается.


@lru_cache(maxsize=2)
def simple_stock_master() -> Image.Image:
    """Два чайных листочка на светлом льне (900×675), кэшируется."""
    width, height = MASTER_SIZE[0] * 2, MASTER_SIZE[1] * 2
    image = _gradient((width, height), (246, 240, 227), (226, 214, 191))
    image = _linen(image)

    leaves = (
        (
            _leaf_poly(
                width * 0.425,
                height * 0.47,
                height * 0.44,
                height * 0.18,
                -64,
            ),
            (126, 146, 82),
            (74, 90, 44),
        ),
        (
            _leaf_poly(
                width * 0.575,
                height * 0.47,
                height * 0.44,
                height * 0.18,
                64,
            ),
            (150, 166, 96),
            (84, 98, 50),
        ),
    )
    image = _poly_shadow(
        image,
        [polygon for polygon, _fill, _vein in leaves],
        alpha=74,
        blur=height * 0.014,
    )

    layer, paint = _rgba_layer(image)
    for polygon, fill, vein in leaves:
        _draw_leaf(paint, polygon, fill, vein, max(2, int(height * 0.004)))
    image = _flatten(image, layer, blur=1)
    return _finish(image, vignette=0.14).convert("RGB").rotate(180)


@lru_cache(maxsize=16)
def stock_master(motif: str) -> Image.Image:
    """Сцена типа чая в полном размере (900×675), кэшируется."""
    builder = _BUILDERS.get(motif, _scene_leaves)
    # Сцены рисуются в 2× и уменьшаются: так сглаживаются края эллипсов.
    master = builder().resize(MASTER_SIZE, Image.Resampling.LANCZOS)
    return _finish(master).convert("RGB")


def _cover(
    image: Image.Image,
    width: int,
    height: int,
) -> Image.Image:
    width = max(1, int(width))
    height = max(1, int(height))
    scale = max(width / image.width, height / image.height)
    resized = image.resize(
        (
            max(width, int(image.width * scale + 0.5)),
            max(height, int(image.height * scale + 0.5)),
        ),
        Image.Resampling.LANCZOS,
    )
    left = (resized.width - width) // 2
    top = (resized.height - height) // 2
    return resized.crop((left, top, left + width, top + height))


@lru_cache(maxsize=64)
def stock_photo(
    tea_type: str | None = None,
    width: int = 640,
    height: int = 480,
    *,
    unavailable: bool = False,
) -> Image.Image:
    """Единая «фотография» для сортов без снимка.

    ``tea_type`` оставлен для совместимости с прежними вызовами: тип больше
    не влияет на рисунок. ``unavailable=True`` отдаёт серый вариант — так
    отсутствующий в наличии сорт визуально отличается и на сайте, и в
    десктоп-клиентах.
    """
    image = _cover(simple_stock_master(), width, height)
    if unavailable:
        image = ImageOps.grayscale(image).convert("RGB")
    return image
