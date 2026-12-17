"""Точка входа desktop-сборки Tea Larder 1.0.3alpha.

Один exe содержит оба клиента и встроенный Django-сервер:

    TeaLarder.exe            — последний использованный вид (витрина/таблица)
    TeaLarder.exe --table    — таблица каталога
    TeaLarder.exe --showcase — карточная витрина
    TeaLarder.exe --selftest — проверка сборки без открытия окна
    TeaLarder.exe --version  — версия приложения

В исходниках то же самое запускается через ``python -m desktop`` и
``python -m desktop.table``.

В собранном виде локальный сервер поднимается в этом же процессе на
127.0.0.1:8000, база и медиа лежат в data рядом с TeaLarder.exe.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
import uuid

APP_TITLE = "Чайная кладовая"


def _version() -> str:
    if getattr(sys, "frozen", False):
        # В exe точка входа лежит в корне _MEIPASS, а не в desktop/.
        root = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return "1.0.3alpha"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="TeaLarder",
        description="Чайная кладовая — локальный каталог чая.",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help="открыть таблицу каталога вместо карточек",
    )
    parser.add_argument(
        "--showcase",
        action="store_true",
        help="открыть карточную витрину (по умолчанию — последний вид)",
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="проверить сервер, API и статику и выйти",
    )
    parser.add_argument("--version", action="store_true", help="показать версию")
    return parser.parse_args(argv)


def _show_error(message: str, data_dir: str | None = None) -> None:
    """Ошибка до/вместо GUI: сообщение + путь к логу."""
    log_path = None
    if data_dir:
        candidate = os.path.join(data_dir, "logs", "tealarder.log")
        if os.path.exists(candidate):
            log_path = candidate
    details = message if not log_path else f"{message}\n\nПодробности: {log_path}"
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(APP_TITLE, details)
        root.destroy()
    except Exception:  # noqa: BLE001 — окна может не быть вовсе
        try:
            print(details, file=sys.stderr)
        except Exception:
            pass


def _selftest(data_dir: str) -> int:
    """Проверка собранного приложения без интерактивного окна."""
    import requests

    from desktop import runtime

    local_url = runtime.LOCAL_URL
    result: dict[str, object] = {"url": local_url, "checks": {}, "ok": False}
    checks: dict[str, object] = result["checks"]  # type: ignore[assignment]
    session = requests.Session()
    username = os.getenv("TEA_API_USER", "")
    password = os.getenv("TEA_API_PASSWORD", "")
    if username and password:
        session.auth = (username, password)
    session.headers["Accept"] = "application/json"

    def check(name: str, path: str, expected: int = 200) -> bool:
        try:
            response = session.get(f"{local_url}{path}", timeout=15)
            checks[name] = {
                "path": path,
                "status": response.status_code,
                "bytes": len(response.content),
            }
            return response.status_code == expected
        except Exception as exc:  # noqa: BLE001
            checks[name] = {"path": path, "error": repr(exc)}
            return False

    ok = True
    ok &= check("meta", "/api/meta/")
    ok &= check("teas", "/api/teas/?page_size=1")
    ok &= check("site", "/")
    ok &= check("static", "/static/admin/css/base.css")

    # Медиа: записываем пробный файл в MEDIA_ROOT и читаем через /media/.
    try:
        from django.conf import settings

        probe = os.path.join(settings.MEDIA_ROOT, "selftest.txt")
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("tealarder selftest")
        ok &= check("media", "/media/selftest.txt")
        try:
            os.remove(probe)
        except OSError:
            pass
    except Exception as exc:  # noqa: BLE001
        checks["media"] = {"error": repr(exc)}
        ok = False

    # Запись через API: создаём и сразу удаляем временный сорт.
    tea_id = None
    try:
        response = session.post(
            f"{local_url}/api/teas/",
            json={
                "name": f"selftest-{uuid.uuid4().hex[:8]}",
                "place_of_purchase": "selftest",
                "tea_type": "other",
            },
            timeout=15,
        )
        checks["write"] = {"status": response.status_code}
        if response.status_code in (200, 201):
            tea_id = response.json().get("id")
        else:
            ok = False
    except Exception as exc:  # noqa: BLE001
        checks["write"] = {"error": repr(exc)}
        ok = False
    finally:
        if tea_id is not None:
            try:
                session.delete(f"{local_url}/api/teas/{tea_id}/", timeout=15)
                checks["cleanup"] = {"status": "ok"}
            except Exception as exc:  # noqa: BLE001
                checks["cleanup"] = {"error": repr(exc)}

    result["ok"] = bool(ok)
    target = os.path.join(data_dir, "logs", "selftest.json")
    try:
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
    except OSError:
        pass
    print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


def _set_app_identity() -> None:
    """Иконка и группировка на панели задач Windows — из нашего exe."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "gZEVI.TeaLarder.1"
        )
    except Exception:  # noqa: BLE001 — не критично для запуска
        pass


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.version:
        print(f"{APP_TITLE} {_version()}")
        return 0

    _set_app_identity()
    from desktop import runtime

    try:
        data_dir = runtime.prepare_environment()
    except Exception as exc:  # noqa: BLE001
        _show_error(f"Не удалось подготовить папку данных:\n{exc}")
        return 1

    mode = runtime.client_mode()
    if args.selftest or mode in (None, "local"):
        if not runtime.start_local_server():
            _show_error(
                "Не удалось запустить локальный сервер «Чайной кладовой».\n"
                "Проверьте свободное место и журнал приложения.",
                str(data_dir),
            )
            return 1

        # Клиенты берут актуальный адрес из desktop.client.LOCAL_URL.
        from desktop import client as client_module

        client_module.LOCAL_URL = runtime.LOCAL_URL

    if args.selftest:
        return _selftest(str(data_dir))

    explicit_view = "table" if args.table else "showcase" if args.showcase else None
    view = explicit_view or runtime.client_last_view()
    try:
        from desktop import runner

        runner.run_desktop(view)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        log_path = os.path.join(str(data_dir), "logs", "tealarder.log")
        try:
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write("\n--- необработанная ошибка ---\n")
                traceback.print_exc(file=handle)
        except OSError:
            pass
        _show_error(f"Программа остановлена из-за ошибки:\n{exc}", str(data_dir))
        return 1
    return 0


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    raise SystemExit(main())
