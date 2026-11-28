"""Генерирует статический плейсхолдер для веб-витрины.

Использует тот же рисунок (чайный лист на бежевом градиенте), что рисует
desktop_showcase.placeholder_photo, чтобы витрина и десктоп выглядели
одинаково для чаёв без фотографии.
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from desktop_showcase import placeholder_photo  # noqa: E402

OUT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "static",
    "catalog",
    "placeholder.png",
)


def main() -> int:
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    image = placeholder_photo(800, 600)
    image.convert("RGB").save(OUT, format="PNG", optimize=True)
    print("saved:", OUT, image.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
