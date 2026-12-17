"""Единое окно Tea Larder с режимами «витрина» и «таблица».

Витрина и таблица — это не отдельные Tk-корни и не отдельные процессы, а
два кадра (``CTkFrame``) внутри одного корня. Переключение режима скрывает
один кадр и показывает другой, поэтому окно не закрывается и не создаётся
заново, а размер окна сохраняется сам собой.
"""

from __future__ import annotations

import logging
import tkinter as tk

import customtkinter as ctk

LOGGER = logging.getLogger("desktop.view")

VIEW_NAMES = ("showcase", "table")


class TeaViewFrame(ctk.CTkFrame):
    """Базовый кадр режима с передачей оконных методов корню-оболочке."""

    VIEW_NAME = ""
    WINDOW_TITLE = ""
    MIN_SIZE = (900, 560)
    DEFAULT_SIZE = (1060, 680)

    def __init__(self, master, *, fg_color: str | None = None, **kwargs) -> None:
        if fg_color is None:
            fg_color = "#F6F0E3"
        super().__init__(master, fg_color=fg_color, **kwargs)
        self._shell = master
        self._window = master.winfo_toplevel()
        self._active = True
        self._window_bindings: list[tuple[str, str]] = []
        self._global_bindings: list[tuple[str, str]] = []
        self._window_binding_specs: list[tuple[str, object, object]] = []
        self._global_binding_specs: list[tuple[str, object, object]] = []

    # ------------------------------------------------------------ окно

    def title(self, *args):
        return self._window.title(*args)

    def geometry(self, *args):
        return self._window.geometry(*args)

    def minsize(self, *args):
        return self._window.minsize(*args)

    def maxsize(self, *args):
        return self._window.maxsize(*args)

    def resizable(self, *args):
        return self._window.resizable(*args)

    def protocol(self, *args):
        return self._window.protocol(*args)

    def state(self, *args):
        return self._window.state(*args)

    def attributes(self, *args):
        return self._window.attributes(*args)

    def lift(self, *args):
        return self._window.lift(*args)

    def focus_force(self, *args):
        return self._window.focus_force(*args)

    def deiconify(self, *args):
        return self._window.deiconify(*args)

    def withdraw(self, *args):
        return self._window.withdraw(*args)

    def iconify(self, *args):
        return self._window.iconify(*args)

    # ------------------------------------------- глобальные привязки

    def bind_window(self, sequence, func, add="+"):
        """Привязывает клавишу/событие к корню, а не к скрытому кадру."""
        self._window_binding_specs.append((sequence, func, add))
        if not self._active:
            return None
        try:
            funcid = self._window.bind(sequence, func, add=add)
        except tk.TclError:
            return None
        if funcid:
            self._window_bindings.append((sequence, funcid))
        return funcid

    def bind_all(self, sequence=None, func=None, add=None):
        if sequence is None or func is None:
            return self._window.bind_all(sequence, func, add=add)
        self._global_binding_specs.append((sequence, func, add))
        if not self._active:
            return None
        try:
            funcid = self._window.bind_all(sequence, func, add=add)
        except tk.TclError:
            return None
        if funcid:
            self._global_bindings.append((sequence, funcid))
        return funcid

    def _unbind_active_bindings(self) -> None:
        for sequence, funcid in self._window_bindings:
            try:
                self._window.unbind(sequence, funcid)
            except tk.TclError:
                pass
        self._window_bindings.clear()
        for sequence, _funcid in self._global_bindings:
            try:
                self._window.unbind_all(sequence)
            except tk.TclError:
                pass
        self._global_bindings.clear()

    def _deactivate(self) -> None:
        if not self._active:
            return
        self._unbind_active_bindings()
        self._active = False

    def _activate(self) -> None:
        if self._active:
            return
        self._active = True
        for sequence, func, add in self._window_binding_specs:
            try:
                funcid = self._window.bind(sequence, func, add=add)
            except tk.TclError:
                continue
            if funcid:
                self._window_bindings.append((sequence, funcid))
        for sequence, func, add in self._global_binding_specs:
            try:
                funcid = self._window.bind_all(sequence, func, add=add)
            except tk.TclError:
                continue
            if funcid:
                self._global_bindings.append((sequence, funcid))

    # --------------------------------------------------------- сервис

    def request_view(self, name: str) -> None:
        self._shell.request_view(name)

    def _save_window_state(self) -> None:
        shell = getattr(self, "_shell", None)
        if shell is not None and hasattr(shell, "save_window_state"):
            shell.save_window_state()
            return
        from desktop import runtime

        try:
            width = self._window.winfo_width()
            height = self._window.winfo_height()
        except tk.TclError:
            return
        if width >= 200 and height >= 150:
            runtime.save_view_state(size=(width, height))

    def on_close(self) -> None:
        shell = getattr(self, "_shell", None)
        if shell is not None and hasattr(shell, "close_window"):
            shell.close_window()
        else:
            self._shutdown(save_state=True)

    def _shutdown(self, *, save_state: bool = False) -> None:
        if save_state:
            self._save_window_state()
        self._unbind_active_bindings()
        try:
            self.destroy()
        except tk.TclError:
            pass


class TeaShell(ctk.CTk):
    """Одно окно приложения; внутри переключаются кадры-режимы."""

    def __init__(
        self,
        session,
        config: dict | None = None,
        account: dict | None = None,
        initial_view: str = "showcase",
    ) -> None:
        super().__init__()
        from desktop import runtime
        from shared.brand import apply_window_icon

        apply_window_icon(self)
        self.session = session
        self.client_config = config or {}
        self.account = account
        self._views: dict[str, TeaViewFrame] = {}
        self._current_name = ""
        self._current_view: TeaViewFrame | None = None
        self._pending_name: str | None = None
        self._switch_job = None
        self._closing = False

        self.configure(fg_color="#F6F0E3")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.protocol("WM_DELETE_WINDOW", self.close_window)

        name = initial_view if initial_view in VIEW_NAMES else "showcase"
        self._apply_initial_geometry(name)
        self.show_view(name)

    # ------------------------------------------------------------ виды

    @staticmethod
    def _view_class(name: str):
        if name == "table":
            from desktop import table

            return table.TeaTableApp
        from desktop import showcase

        return showcase.TeaAdminApp

    def _default_size(self, name: str) -> tuple[int, int]:
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        if name == "table":
            return (
                min(1540, max(1100, screen_width - 80)),
                min(880, max(640, screen_height - 80)),
            )
        return (1060, 680)

    def _min_size(self, name: str) -> tuple[int, int]:
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        cls = self._view_class(name)
        width, height = cls.MIN_SIZE
        return min(width, screen_width), min(height, screen_height)

    def _apply_initial_geometry(self, name: str) -> None:
        from desktop import runtime

        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        saved = runtime.client_window_size()
        width, height = saved if saved else self._default_size(name)
        min_width, min_height = self._min_size(name)
        width = max(min_width, min(width, screen_width))
        height = max(min_height, min(height, screen_height))
        self.geometry(f"{width}x{height}")
        self.minsize(min_width, min_height)
        self.resizable(True, True)

    def show_view(self, name: str, *, initial: bool = False) -> None:
        if self._closing:
            return
        if name not in VIEW_NAMES:
            name = "showcase"
        cls = self._view_class(name)
        old = self._views.get(self._current_name)
        if old is not None and name != self._current_name:
            try:
                old._deactivate()
                old.grid_remove()
            except tk.TclError:
                pass
        view = self._views.get(name)
        if view is not None:
            try:
                exists = bool(view.winfo_exists())
            except tk.TclError:
                exists = False
            if not exists:
                view = None
                self._views.pop(name, None)
        if view is None:
            try:
                view = cls(
                    self._new_session(),
                    config=self.client_config,
                    account=self.account,
                    master=self,
                )
            except Exception:  # noqa: BLE001 — старый вид не должен пропадать
                LOGGER.exception("Не удалось открыть режим %s", name)
                if old is not None and self._current_name:
                    try:
                        old.grid()
                        old._activate()
                    except tk.TclError:
                        pass
                return
            view.grid(row=0, column=0, sticky="nsew")
            self._views[name] = view
        else:
            try:
                view.grid()
                view._activate()
            except tk.TclError:
                pass

        try:
            min_width, min_height = self._min_size(name)
            self.minsize(min_width, min_height)
            self.title(cls.WINDOW_TITLE)
        except tk.TclError:
            pass
        try:
            view.tkraise()
        except tk.TclError:
            pass
        self._current_name = name
        self._current_view = view
        from desktop import runtime

        runtime.save_view_state(view=name)

    def _new_session(self):
        """Отдельная сессия на вид: requests.Session не потокобезопасна."""
        try:
            from desktop.showcase import build_session

            session = build_session()
            session.auth = self.session.auth
            session.headers.update(self.session.headers)
            return session
        except Exception:  # noqa: BLE001
            LOGGER.exception("Не удалось подготовить сессию вида")
            return self.session

    def request_view(self, name: str) -> None:
        if self._closing or name not in VIEW_NAMES:
            return
        if name == self._current_name:
            return
        self._pending_name = name
        if self._switch_job is None:
            self._switch_job = self.after_idle(self._perform_switch)

    def _perform_switch(self) -> None:
        self._switch_job = None
        name = self._pending_name
        self._pending_name = None
        if self._closing or name is None or name == self._current_name:
            return
        self.save_window_state()
        self.show_view(name)

    # ---------------------------------------------------------- окно

    def save_window_state(self) -> None:
        from desktop import runtime

        try:
            if self.state() != "normal":
                return
            self.update_idletasks()
            width = self.winfo_width()
            height = self.winfo_height()
        except tk.TclError:
            return
        if width < 200 or height < 150:
            return
        runtime.save_view_state(size=(width, height))

    def close_window(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.save_window_state()
        if self._switch_job is not None:
            try:
                self.after_cancel(self._switch_job)
            except tk.TclError:
                pass
            self._switch_job = None
        for view in list(self._views.values()):
            try:
                view._shutdown(save_state=False)
            except Exception:  # noqa: BLE001
                LOGGER.exception("Ошибка закрытия режима")
        self._views.clear()
        self._current_view = None
        self._current_name = ""
        try:
            self.destroy()
        except tk.TclError:
            pass
