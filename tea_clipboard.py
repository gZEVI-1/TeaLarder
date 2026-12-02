"""Копирование/вставка в полях desktop-клиентов.

Tk по умолчанию умеет Ctrl+C/Ctrl+V только в части полей, а контекстного
меню нет вовсе. Модуль вешает обработчики на классы Entry/Text, поэтому
работает и в CTkEntry, и в CTkTextbox, и в обычных tk.Entry — во всех окнах
приложения, включая диалоги, созданные позже.
"""

import tkinter as tk


def _state(widget):
    try:
        return str(widget.cget("state"))
    except tk.TclError:
        return "normal"


def _readonly(widget) -> bool:
    return _state(widget) in {"readonly", "disabled"}


def _selection(widget) -> str:
    try:
        if isinstance(widget, tk.Text):
            if widget.tag_ranges("sel"):
                return widget.get("sel.first", "sel.last")
            return ""
        if widget.selection_present():
            return widget.selection_get()
    except tk.TclError:
        pass
    return ""


def _delete_selection(widget) -> None:
    try:
        if isinstance(widget, tk.Text):
            if widget.tag_ranges("sel"):
                widget.delete("sel.first", "sel.last")
        elif widget.selection_present():
            widget.delete("sel.first", "sel.last")
    except tk.TclError:
        pass


def _copy(widget) -> None:
    text = _selection(widget)
    if not text:
        return
    try:
        widget.clipboard_clear()
        widget.clipboard_append(text)
    except tk.TclError:
        pass


def _cut(widget) -> None:
    if _readonly(widget):
        return
    text = _selection(widget)
    if not text:
        return
    _copy(widget)
    _delete_selection(widget)


def _paste(widget) -> None:
    if _readonly(widget):
        return
    try:
        text = widget.clipboard_get()
    except tk.TclError:
        return
    _delete_selection(widget)
    try:
        if isinstance(widget, tk.Text):
            widget.insert("insert", text)
        else:
            widget.insert("insert", text)
    except tk.TclError:
        pass


def _select_all(widget) -> None:
    try:
        if isinstance(widget, tk.Text):
            widget.tag_add("sel", "1.0", "end-1c")
            widget.mark_set("insert", "1.0")
            widget.see("insert")
        else:
            widget.selection_range(0, "end")
            widget.icursor("end")
    except tk.TclError:
        pass


def _popup(event):
    widget = event.widget
    readonly = _readonly(widget)
    has_selection = bool(_selection(widget))

    menu = tk.Menu(widget, tearoff=0)
    menu.add_command(
        label="Вырезать",
        state="normal" if has_selection and not readonly else "disabled",
        command=lambda: _cut(widget),
    )
    menu.add_command(
        label="Копировать",
        state="normal" if has_selection else "disabled",
        command=lambda: _copy(widget),
    )
    menu.add_command(
        label="Вставить",
        state="disabled" if readonly else "normal",
        command=lambda: _paste(widget),
    )
    menu.add_separator()
    menu.add_command(label="Выделить всё", command=lambda: _select_all(widget))
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()
    return "break"


def _key(action):
    def handler(event):
        action(event.widget)
        return "break"

    return handler


def install(root) -> None:
    """Включить меню и горячие клавиши для всех Entry/Text в приложении."""
    for cls in ("Entry", "TEntry", "Text"):
        root.bind_class(cls, "<Button-3>", _popup)
        root.bind_class(cls, "<Button-2>", _popup)  # macOS
        root.bind_class(cls, "<Control-a>", _key(_select_all))
        root.bind_class(cls, "<Control-A>", _key(_select_all))
        root.bind_class(cls, "<Control-c>", _key(_copy))
        root.bind_class(cls, "<Control-C>", _key(_copy))
        root.bind_class(cls, "<Control-v>", _key(_paste))
        root.bind_class(cls, "<Control-V>", _key(_paste))
        root.bind_class(cls, "<Control-x>", _key(_cut))
        root.bind_class(cls, "<Control-X>", _key(_cut))
        root.bind_class(cls, "<Control-Insert>", _key(_copy))
        root.bind_class(cls, "<Shift-Insert>", _key(_paste))
