"""Общие виджеты desktop-клиентов Tea Larder.

Здесь живёт выпадающий список с множественным выбором: CustomTkinter
умеет только одиночный CTkComboBox, а фильтрам каталога нужен выбор
нескольких значений сразу (issue #33, например «Шу Пуэр» и «Шен Пуэр»).
Виджет используют и карточная витрина, и таблица.
"""

from __future__ import annotations

import os
import time
import tkinter as tk
from collections.abc import Callable, Iterable

import customtkinter as ctk

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    MONITOR_DEFAULTTONEAREST = 2
    GA_ROOT = 2
    _USER32 = ctypes.windll.user32
    _USER32.MonitorFromPoint.argtypes = [_POINT, wintypes.DWORD]
    _USER32.MonitorFromPoint.restype = wintypes.HANDLE
    _USER32.GetMonitorInfoW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_MONITORINFO),
    ]
    _USER32.GetMonitorInfoW.restype = wintypes.BOOL
    _USER32.GetForegroundWindow.restype = wintypes.HWND
    _USER32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _USER32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _USER32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetAncestor.restype = wintypes.HWND
else:  # pragma: no cover — desktop-клиенты рассчитаны на Windows
    ctypes = None  # type: ignore[assignment]
    _RECT = _MONITORINFO = _POINT = None  # type: ignore[assignment,misc]
    MONITOR_DEFAULTTONEAREST = 2
    GA_ROOT = 2
    _USER32 = None  # type: ignore[assignment]

FONT = "Segoe UI"

COLOR_BG = "#F6F0E3"
COLOR_SURFACE = "#FDFAF2"
COLOR_TEXT = "#2A3122"
COLOR_MUTED = "#847D6B"
COLOR_BORDER = "#E7DDC9"
COLOR_ACCENT = "#5F7534"
COLOR_ACCENT_HOVER = "#4C5F29"
COLOR_CHIP = "#EDE6D6"
COLOR_CHIP_HOVER = "#E1D7C2"

POPUP_MAX_HEIGHT = 360


class MultiSelectDropdown(ctk.CTkButton):
    """Кнопка-фильтр, открывающая список флажков.

    Параметры:
        placeholder: подпись, когда ничего не выбрано («Все типы»).
        command: ``callable(selected_keys: tuple[str, ...])`` — вызывается
            после нажатия «Готово», если набор изменился.

    Значения задаются ``set_options([(key, label), ...])``; родитель хранит
    выбранные ключи у себя и возвращает их через ``set_selected``.
    """

    def __init__(
        self,
        master,
        *,
        placeholder: str,
        width: int = 140,
        command: Callable[[tuple[str, ...]], None] | None = None,
        **kwargs,
    ) -> None:
        kwargs.setdefault("height", 30)
        kwargs.setdefault("corner_radius", 8)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", COLOR_BORDER)
        kwargs.setdefault("fg_color", COLOR_BG)
        kwargs.setdefault("hover_color", COLOR_CHIP)
        kwargs.setdefault("text_color", COLOR_TEXT)
        kwargs.setdefault("font", (FONT, 11))
        super().__init__(
            master,
            text=f"{placeholder}  ▾",
            width=width,
            anchor="w",
            command=self._open,
            **kwargs,
        )
        self._placeholder = placeholder
        self._items: list[tuple[str, str]] = []
        self._selected: set[str] = set()
        self._on_change = command
        self._popup: ctk.CTkToplevel | None = None
        self._pending: set[str] = set()
        self._pending_vars: dict[str, tk.BooleanVar] = {}
        # Обработчики закрытия по клику вне списка. Список не модальный:
        # grab_set блокировал приложение, если пользователь ничего не выбрал.
        self._outside_bind: str | None = None
        self._escape_bind: str | None = None
        self._watch_job: str | None = None
        self._popup_opened_at = 0.0
        self._foreground_at_open = 0
        self._suppress_open_until = 0.0

    # ------------------------------------------------------------------ API

    def set_options(self, options: Iterable[tuple[str, str]]) -> None:
        """Обновляет список значений, сохраняя выбранные ключи."""
        incoming = list(options)
        keys = {key for key, _label in incoming}
        # Уже выбранное значение не должно исчезать из списка, даже если
        # сейчас оно даёт ноль записей: иначе фильтр нельзя снять.
        for key in sorted(self._selected, key=str.casefold):
            if key not in keys:
                incoming.append((key, key))
        self._items = incoming
        self._refresh_text()

    def set_selected(self, keys: Iterable[str]) -> None:
        """Задаёт выбранные ключи без вызова command."""
        self._selected = {str(key) for key in keys}
        self._refresh_text()

    def selected_keys(self) -> tuple[str, ...]:
        return self._ordered(self._selected)

    def set_placeholder(self, placeholder: str) -> None:
        self._placeholder = placeholder
        self._refresh_text()

    # -------------------------------------------------------------- отрисовка

    def _ordered(self, keys: set[str]) -> tuple[str, ...]:
        order = {key: index for index, (key, _label) in enumerate(self._items)}
        return tuple(
            sorted(
                keys,
                key=lambda key: (order.get(key, len(order)), str(key).casefold()),
            )
        )

    def _labels(self) -> dict[str, str]:
        return {key: label for key, label in self._items}

    def _refresh_text(self) -> None:
        try:
            if not self._selected:
                text = self._placeholder
            elif len(self._selected) == 1:
                key = next(iter(self._selected))
                text = self._labels().get(key, key)
            else:
                text = f"Выбрано: {len(self._selected)}"
            self.configure(text=f"{text}  ▾")
        except tk.TclError:
            pass

    # ------------------------------------------------------------ выпадашка

    @staticmethod
    def _contains(parent, child) -> bool:
        while child is not None:
            if child is parent:
                return True
            child = getattr(child, "master", None)
        return False

    def _work_area(self) -> tuple[int, int, int, int]:
        """Рабочая область монитора, на котором стоит кнопка-фильтр.

        ``winfo_screenwidth`` всегда описывает основной монитор, поэтому на
        втором экране список уезжал не туда. На Windows берём монитор через
        WinAPI, на остальных платформах — размеры экрана.
        """
        if os.name == "nt":
            try:
                user32 = ctypes.windll.user32
                point = _POINT(int(self.winfo_rootx()), int(self.winfo_rooty()))
                monitor = user32.MonitorFromPoint(
                    point, MONITOR_DEFAULTTONEAREST
                )
                if monitor:
                    info = _MONITORINFO()
                    info.cbSize = ctypes.sizeof(_MONITORINFO)
                    if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                        work = info.rcWork
                        return (
                            int(work.left),
                            int(work.top),
                            int(work.right),
                            int(work.bottom),
                        )
            except Exception:  # noqa: BLE001 — позиционирование не критично
                pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _bind_outside(self) -> None:
        try:
            root = self.winfo_toplevel()
        except tk.TclError:
            return
        self._outside_bind = root.bind(
            "<ButtonPress-1>", self._on_root_press, add="+"
        )
        self._escape_bind = root.bind("<Escape>", self._on_escape, add="+")

    def _unbind_outside(self) -> None:
        try:
            root = self.winfo_toplevel()
        except tk.TclError:
            return
        for attr, sequence in (
            ("_outside_bind", "<ButtonPress-1>"),
            ("_escape_bind", "<Escape>"),
        ):
            funcid = getattr(self, attr, None)
            if not funcid:
                continue
            try:
                root.unbind(sequence, funcid)
            except tk.TclError:
                pass
            setattr(self, attr, None)

    def _on_root_press(self, event):
        popup = self._popup
        if popup is None:
            return None
        widget = getattr(event, "widget", None)
        if self._contains(popup, widget):
            return None
        # Клик по самой кнопке закрывает список; не открываем его снова
        # на отпускании кнопки.
        if self._contains(self, widget):
            self._suppress_open_until = time.monotonic() + 0.4
        self._close(apply=True)
        return None

    def _on_escape(self, _event):
        if self._popup is None:
            return None
        self._close(apply=False)
        return "break"

    def _foreground_handle(self) -> int:
        if os.name != "nt" or _USER32 is None:
            return 0
        try:
            return int(_USER32.GetForegroundWindow() or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _foreground_is_ours(self) -> bool:
        """Принадлежит ли активное окно нашему процессу."""
        if os.name != "nt" or _USER32 is None:
            return True
        foreground = self._foreground_handle()
        if not foreground:
            return True
        try:
            process_id = wintypes.DWORD()
            _USER32.GetWindowThreadProcessId(
                foreground, ctypes.byref(process_id)
            )
            return int(process_id.value) == os.getpid()
        except Exception:  # noqa: BLE001
            return True

    def _watch_focus(self) -> None:
        self._watch_job = None
        if self._popup is None:
            return
        foreground = self._foreground_handle()
        if (
            foreground
            and foreground != self._foreground_at_open
            and not self._foreground_is_ours()
        ):
            self._close(apply=True)
            return
        self._watch_job = self.after(300, self._watch_focus)

    def _open(self) -> None:
        if time.monotonic() < self._suppress_open_until:
            return
        if self._popup is not None and self._popup.winfo_exists():
            self._close(apply=False)
            return
        self._pending = set(self._selected)
        self._pending_vars = {}

        popup = ctk.CTkToplevel(self)
        self._popup = popup
        popup.overrideredirect(True)
        popup.configure(fg_color=COLOR_BORDER)
        try:
            popup.transient(self.winfo_toplevel())
        except tk.TclError:
            pass

        width = max(self.winfo_width(), 270)
        body = ctk.CTkFrame(
            popup,
            fg_color=COLOR_SURFACE,
            corner_radius=10,
            border_width=0,
        )
        body.pack(fill="both", expand=True, padx=1, pady=1)
        body.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(body, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 2))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head,
            text="Можно выбрать несколько",
            font=(FONT, 9, "bold"),
            text_color=COLOR_MUTED,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            head,
            text="Сбросить",
            command=self._clear_pending,
            width=70,
            height=22,
            corner_radius=6,
            fg_color="transparent",
            hover_color=COLOR_CHIP,
            text_color=COLOR_MUTED,
            font=(FONT, 9),
        ).grid(row=0, column=1, sticky="e")

        rows = max(1, min(len(self._items), 12))
        scroll = ctk.CTkScrollableFrame(
            body,
            width=width - 24,
            height=min(POPUP_MAX_HEIGHT, rows * 30 + 8),
            fg_color=COLOR_SURFACE,
            scrollbar_button_color=COLOR_CHIP_HOVER,
            scrollbar_button_hover_color=COLOR_BORDER,
        )
        scroll.grid(row=1, column=0, sticky="nsew", padx=8, pady=(0, 4))
        scroll.grid_columnconfigure(0, weight=1)

        if not self._items:
            ctk.CTkLabel(
                scroll,
                text="Нет доступных значений",
                font=(FONT, 10),
                text_color=COLOR_MUTED,
            ).grid(row=0, column=0, sticky="w", padx=4, pady=6)
        for index, (key, label) in enumerate(self._items):
            variable = tk.BooleanVar(value=key in self._pending)
            self._pending_vars[key] = variable
            ctk.CTkCheckBox(
                scroll,
                text=label,
                variable=variable,
                onvalue=True,
                offvalue=False,
                command=lambda value=key: self._toggle_pending(value),
                height=26,
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
                border_width=2,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
                border_color=COLOR_BORDER,
                text_color=COLOR_TEXT,
                font=(FONT, 10),
            ).grid(row=index, column=0, sticky="w", padx=4, pady=1)

        footer = ctk.CTkFrame(body, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 8))
        footer.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(
            footer,
            text="Отмена",
            command=lambda: self._close(apply=False),
            width=76,
            height=28,
            corner_radius=8,
            fg_color="transparent",
            hover_color=COLOR_CHIP,
            text_color=COLOR_MUTED,
            font=(FONT, 10),
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(
            footer,
            text="Готово",
            command=lambda: self._close(apply=True),
            width=94,
            height=28,
            corner_radius=8,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            text_color="#FFFFFF",
            font=(FONT, 10, "bold"),
        ).grid(row=0, column=1, sticky="e")

        popup.bind("<Escape>", lambda _event: self._close(apply=False))
        popup.bind("<Destroy>", self._on_popup_destroy)

        popup.update_idletasks()
        height = popup.winfo_reqheight()
        left, top, right, bottom = self._work_area()
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 2
        width = max(width, popup.winfo_reqwidth())
        width = min(width, max(200, right - left - 16))
        height = min(height, max(160, bottom - top - 16))
        if x + width > right - 8:
            x = max(left + 8, right - width - 8)
        if x < left + 8:
            x = left + 8
        if y + height > bottom - 8:
            # Не хватает места вниз — раскрываемся вверх, как обычный
            # выпадающий список у кнопки.
            y = self.winfo_rooty() - height - 2
        if y < top + 8:
            y = top + 8
        popup.geometry(f"{width}x{height}+{x}+{y}")
        self._popup_opened_at = time.monotonic()
        try:
            popup.deiconify()
            popup.lift()
            popup.focus_force()
        except tk.TclError:
            pass
        self._bind_outside()
        self._foreground_at_open = self._foreground_handle()
        self._watch_job = self.after(300, self._watch_focus)

    def _toggle_pending(self, key: str) -> None:
        variable = self._pending_vars.get(key)
        if variable is None:
            return
        if variable.get():
            self._pending.add(key)
        else:
            self._pending.discard(key)
        # Визуальная подсказка: счётчик выбранного в заголовке не нужен,
        # но подпись кнопки под списком остаётся стабильной.

    def _clear_pending(self) -> None:
        self._pending.clear()
        for variable in self._pending_vars.values():
            variable.set(False)

    def _close(self, *, apply: bool) -> None:
        popup = self._popup
        self._popup = None
        self._unbind_outside()
        if self._watch_job is not None:
            try:
                self.after_cancel(self._watch_job)
            except tk.TclError:
                pass
            self._watch_job = None
        changed = apply and self._pending != self._selected
        if apply:
            self._selected = set(self._pending)
            self._refresh_text()
        try:
            if popup is not None:
                popup.destroy()
        except tk.TclError:
            pass
        self._pending = set()
        self._pending_vars = {}
        if changed and self._on_change is not None:
            self._on_change(self.selected_keys())

    def _on_popup_destroy(self, event) -> None:
        if event.widget is self._popup:
            self._popup = None
            self._unbind_outside()
