"""Общий запуск desktop-клиентов с единым окном и режимами.

Витрина и таблица — кадры внутри одного Tk-корня ``TeaShell``. Поэтому
переключение не закрывает окно, не запускает новый процесс и не поднимает
второй сервер; размер окна и его позиция при этом не меняются.
"""

from __future__ import annotations

import logging

from desktop import runtime

LOGGER = logging.getLogger("desktop.runner")

VIEW_SHOWCASE = runtime.VIEW_SHOWCASE
VIEW_TABLE = runtime.VIEW_TABLE


def normalize_view(value: object) -> str | None:
    """Возвращает допустимое имя вида или None для мусора."""
    return value if value in runtime.VIEWS else None


def _reset_tk_globals() -> None:
    """Сбрасывает глобальные кэши CustomTkinter перед новым Tk-корнем.

    CTkImage/ScalingTracker/AppearanceModeTracker хранят ссылки на прошлое
    окно и его Tcl-интерпретатор. После destroy старого корня их нужно
    очистить, иначе иконки нового окна ссылаются на несуществующие
    ``pyimageN`` (ровно та ошибка, из-за которой раньше запускали второй
    процесс).
    """
    try:
        from desktop import showcase

        showcase.clear_ui_image_caches()
    except Exception:  # noqa: BLE001
        LOGGER.exception("Не удалось очистить кэш иконок")
    try:
        from customtkinter.windows.widgets.appearance_mode import (
            AppearanceModeTracker,
        )
        from customtkinter.windows.widgets.scaling import ScalingTracker

        ScalingTracker.window_widgets_dict.clear()
        ScalingTracker.window_dpi_scaling_dict.clear()
        ScalingTracker.update_loop_running = False
        AppearanceModeTracker.app_list.clear()
        AppearanceModeTracker.callback_list.clear()
        AppearanceModeTracker.update_loop_running = False
    except Exception:  # noqa: BLE001
        LOGGER.exception("Не удалось очистить глобальное состояние Tk")


def run_desktop(preferred_view: str | None = None) -> int:
    """Запускает клиент и обслуживает переключения видов без перезапуска."""
    from desktop import showcase
    from desktop.client import run_startup, stop_local_server

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    view = normalize_view(preferred_view) or runtime.client_last_view()
    config, account, token = run_startup()

    if view == VIEW_TABLE:
        from desktop import table

        load_credentials = table.load_credentials
    else:
        load_credentials = showcase.load_credentials
    build_session = showcase.build_session

    try:
        username, password = load_credentials()
    except (ValueError, OSError) as exc:
        print(f"[i] {exc}")
        print("[i] Запуск без учётных данных: доступен только просмотр.")
        session = build_session()
    else:
        session = build_session(username, password)

    if token:
        # Токен аккаунта важнее Basic из .env: так работает облачный вход.
        session.auth = None
        session.headers["Authorization"] = f"Token {token}"

    try:
        runtime.save_view_state(view=view)
        _reset_tk_globals()
        from desktop.view import TeaShell

        shell = TeaShell(
            session,
            config=config,
            account=account,
            initial_view=view,
        )
        shell.update_idletasks()
        runtime.signal_switch_ready()
        shell.mainloop()
    finally:
        # В собранной программе сервер встроенный, в исходниках —
        # отдельный runserver. Останавливаем только то, что запустили сами.
        try:
            runtime.stop_local_server()
        except Exception:  # noqa: BLE001
            LOGGER.exception("Не удалось остановить встроенный сервер")
        try:
            stop_local_server()
        except Exception:  # noqa: BLE001
            LOGGER.exception("Не удалось остановить локальный runserver")
    return 0
