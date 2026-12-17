"""Общий клиентский слой этапа 7: режимы, вход и меню аккаунта.

Модуль не зависит от конкретного окна: им пользуются и desktop/showcase.py,
и desktop/table.py. Конфигурация лежит в папке данных приложения
(`data/config.json` рядом с TeaLarder.exe у установленной версии).
"""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import customtkinter as ctk
import requests
import tkinter as tk
from dotenv import load_dotenv
from PIL import Image
from tkinter import messagebox, simpledialog

from shared.brand import (
    BOOSTY_URL,
    BRAND_NAME,
    GITHUB_URL,
    apply_window_icon,
    logo_image,
)
from shared import paths
from shared.private_files import ensure_private_dir, write_private_text
from shared.tls import verify as tls_verify

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODE_LOCAL = "local"
MODE_SELF_HOSTED = "self_hosted"
MODE_CLOUD = "cloud"

LOCAL_URL = "http://127.0.0.1:8000"
CLOUD_URL = os.getenv("TEA_CLOUD_URL", "https://tea-larder.duckdns.org").rstrip("/")

MODES = (
    (
        MODE_LOCAL,
        "Локально",
        "База на этом компьютере. Без веб-витрины и синхронизации. "
        "Без аккаунта.",
    ),
    (
        MODE_SELF_HOSTED,
        "На своём сервере",
        "Django развёрнут на вашем сервере. Доступны все функции.",
    ),
    (
        MODE_CLOUD,
        "Онлайн",
        "Данные об аккаунте и базе хранятся на сервере. Нужен вход. "
        "Данные будут недоступны без интернета.",
    ),
)
MODE_TITLES = {key: title for key, title, _description in MODES}
MODE_DESCRIPTIONS = {key: description for key, _title, description in MODES}

COLOR_BG = "#F6F0E3"
COLOR_SURFACE = "#FDFAF2"
COLOR_TEXT = "#2A3122"
COLOR_MUTED = "#847D6B"
COLOR_BORDER = "#E7DDC9"
COLOR_ACCENT = "#5F7534"
COLOR_ACCENT_HOVER = "#4C5F29"
COLOR_SOFT = "#EFF0DF"
COLOR_DANGER = "#A23B2A"
COLOR_WARN = "#B9822E"
FONT = "Segoe UI"

CONFIG_DIR = paths.config_dir()
CONFIG_PATH = CONFIG_DIR / "config.json"
LEGACY_CONFIG_PATH = paths.legacy_config_file()
KEYRING_SERVICE = "TeaLarder"


# ---------------------------------------------------------------------------
# Конфигурация и токен
# ---------------------------------------------------------------------------


def load_config() -> dict:
    candidates = [CONFIG_PATH]
    if LEGACY_CONFIG_PATH is not None:
        candidates.append(LEGACY_CONFIG_PATH)
    for path in candidates:
        try:
            with path.open(encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if path != CONFIG_PATH:
            # Старый config.json из %APPDATA%: переносим в папку данных.
            save_config(data)
        return data
    return {}


def save_config(config: dict) -> None:
    ensure_private_dir(CONFIG_DIR)
    write_private_text(
        CONFIG_PATH,
        json.dumps(config, ensure_ascii=False, indent=2),
    )


def base_url_for(config: dict) -> str:
    mode = config.get("mode")
    if mode == MODE_LOCAL:
        # В собранной программе порт выбирается при запуске (desktop.runtime),
        # поэтому сохранённый base_url для локального режима не используем.
        return LOCAL_URL
    if mode == MODE_SELF_HOSTED:
        return (config.get("base_url") or LOCAL_URL).rstrip("/")
    return CLOUD_URL


def app_version() -> str:
    """Версия из VERSION рядом с проектом (в exe она упакована в _MEIPASS)."""
    try:
        root = (
            Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        )
        return (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "1.0.3alpha"


def account_display_name(user: dict | None) -> str:
    if not user:
        return "Без аккаунта"
    return (
        user.get("display_name")
        or user.get("email")
        or "Аккаунт"
    )


def account_avatar_text(user: dict | None, *, local: bool = False) -> str:
    """Одна буква для кнопки-аватара в верхней панели."""
    if not user:
        return "Л" if local else "Г"
    name = (user.get("display_name") or user.get("email") or "").strip()
    return name[:1].upper() if name else "А"


def mode_title(config: dict) -> str:
    mode = config.get("mode") or MODE_LOCAL
    return MODE_TITLES.get(mode, mode)


# ---------------------------------------------------------------------------
# Локальный сервер: в локальном режиме поднимаем manage.py runserver сами
# ---------------------------------------------------------------------------

_LOCAL_PROCESS: subprocess.Popen | None = None


def _local_alive(timeout: float = 1.0) -> bool:
    try:
        # Локальный сервер слушает http://127.0.0.1, поэтому проверять
        # сертификат нечего. Для всех внешних запросов (AuthClient) проверка
        # TLS обязательна; отключать её нельзя ни флагом, ни переменной.
        response = requests.get(f"{LOCAL_URL}/api/meta/", timeout=timeout)
        return response.status_code == 200
    except requests.RequestException:
        return False


def ensure_local_server(timeout: float = 25.0) -> bool:
    """Запускает встроенный сервер, если он ещё не отвечает."""
    global _LOCAL_PROCESS, LOCAL_URL
    if getattr(sys, "frozen", False):
        # В собранной программе отдельного Python нет: Django поднимается
        # в этом же процессе (desktop.runtime), а не через manage.py.
        try:
            from desktop import runtime

            if not runtime.start_local_server(timeout=timeout):
                return False
            # Порт выбирается при запуске, поэтому обновляем адрес и для
            # переноса в локальный режим, и для последующих запросов.
            LOCAL_URL = runtime.LOCAL_URL.rstrip("/")
            return True
        except Exception:  # noqa: BLE001 — сообщение покажет run_startup
            return False
    if _local_alive():
        return True
    root = Path(__file__).resolve().parent.parent
    manage = root / "manage.py"
    if not manage.exists():
        return False
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        _LOCAL_PROCESS = subprocess.Popen(
            [
                sys.executable,
                str(manage),
                "runserver",
                "127.0.0.1:8000",
                "--noreload",
            ],
            cwd=str(root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except OSError:
        return False
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _local_alive(0.8):
            return True
        if _LOCAL_PROCESS.poll() is not None:
            return False
        time.sleep(0.25)
    return False


def stop_local_server() -> None:
    global _LOCAL_PROCESS
    if _LOCAL_PROCESS is not None and _LOCAL_PROCESS.poll() is None:
        try:
            _LOCAL_PROCESS.terminate()
            _LOCAL_PROCESS.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                _LOCAL_PROCESS.kill()
            except OSError:
                pass
    _LOCAL_PROCESS = None



def _keyring_account(base_url: str) -> str:
    return f"token:{base_url.rstrip('/')}"


def local_credentials() -> tuple[str, str] | None:
    """Basic-пара локального API-пользователя (из .env или desktop.runtime)."""
    username = os.getenv("TEA_API_USER", "").strip()
    password = os.getenv("TEA_API_PASSWORD", "")
    if username and password:
        return username, password
    return None


def transfer_source_key(tea: dict) -> str:
    """Стабильный ключ сорта для переноса.

    Сервер и локальная база хранят его в ``source_key``. Если старая
    инсталляция ещё не отдала ключ, fallback считается от id, а не от URL:
    порт встроенного сервера меняется при каждом запуске, и прежний ключ
    создавал дубль при каждом переносе (issue #40).
    """
    existing = tea.get("source_key")
    if existing:
        return str(existing)
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"tealarder:local:{tea['id']}"))


def save_token(base_url: str, token: str) -> None:
    try:
        import keyring

        keyring.set_password(KEYRING_SERVICE, _keyring_account(base_url), token)
        return
    except Exception:  # noqa: BLE001 — без keyring остаётся файл
        pass
    config = load_config()
    config["token_fallback"] = token
    save_config(config)


def load_token(base_url: str) -> str | None:
    try:
        import keyring

        token = keyring.get_password(KEYRING_SERVICE, _keyring_account(base_url))
        if token:
            return token
    except Exception:  # noqa: BLE001
        pass
    return load_config().get("token_fallback")


def clear_token(base_url: str) -> None:
    try:
        import keyring

        keyring.delete_password(KEYRING_SERVICE, _keyring_account(base_url))
    except Exception:  # noqa: BLE001
        pass
    config = load_config()
    if config.pop("token_fallback", None) is not None:
        save_config(config)


def apply_base_url(base_url: str) -> None:
    """Обновляет адрес до загрузки desktop.showcase/desktop.table."""
    base_url = base_url.rstrip("/")
    try:
        from desktop import showcase

        showcase.BASE_URL = base_url
        showcase.API_TEAS_URL = f"{base_url}/api/teas/"
        showcase.API_IMAGES_URL = f"{base_url}/api/tea-images/"
    except Exception:  # noqa: BLE001
        pass
    try:
        from desktop import table

        table.BASE_URL = base_url
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# HTTP-клиент аккаунта
# ---------------------------------------------------------------------------


class AuthError(RuntimeError):
    def __init__(self, message: str, payload: dict | None = None):
        super().__init__(message)
        self.payload = payload or {}


def _tls_verify():
    """Системные CA + свои CA (TEA_CA_BUNDLE, сертификат поставки)."""
    return tls_verify()


class AuthClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def _request(self, method: str, path: str, *, token=None, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Token {token}"
        try:
            response = requests.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=15,
                verify=_tls_verify(),
                **kwargs,
            )
        except requests.RequestException as exc:
            raise AuthError(f"Сервер недоступен: {self.base_url}") from exc
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            message = data.get("detail") if isinstance(data, dict) else None
            if not message and isinstance(data, dict):
                for value in data.values():
                    if isinstance(value, list) and value:
                        message = str(value[0])
                        break
            raise AuthError(message or f"Ошибка сервера ({response.status_code})", data)
        return data

    def meta(self) -> dict:
        return self._request("GET", "/api/meta/")

    def exchange_google_desktop(self, code: str, redirect_uri: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/google/desktop/",
            json={"code": code, "redirect_uri": redirect_uri},
        )

    def login(self, email: str, password: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/login/",
            json={"email": email, "password": password},
        )

    def login_2fa(self, challenge: str, code: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/login/2fa/",
            json={"challenge": challenge, "code": code},
        )

    def register(self, email: str, password: str, display_name: str = "") -> dict:
        return self._request(
            "POST",
            "/api/auth/register/",
            json={
                "email": email,
                "password": password,
                "display_name": display_name,
            },
        )

    def me(self, token: str) -> dict:
        return self._request("GET", "/api/auth/me/", token=token)["user"]

    def patch_me(self, token: str, payload: dict) -> dict:
        return self._request(
            "PATCH", "/api/auth/me/", token=token, json=payload
        )["user"]

    def setup_2fa(self, token: str) -> dict:
        return self._request("POST", "/api/auth/2fa/setup/", token=token)

    def set_password(
        self, token: str, new_password: str, current_password: str = ""
    ) -> dict:
        return self._request(
            "POST",
            "/api/auth/password/set/",
            token=token,
            json={
                "new_password": new_password,
                "current_password": current_password,
            },
        )

    def send_email_code(self, email: str, purpose: str = "verify") -> dict:
        return self._request(
            "POST",
            "/api/auth/email-code/",
            json={"email": email, "purpose": purpose},
        )

    def verify_email_code(self, email: str, code: str, purpose: str = "verify") -> dict:
        return self._request(
            "POST",
            "/api/auth/email-code/verify/",
            json={"email": email, "purpose": purpose, "code": code},
        )

    def confirm_2fa(self, token: str, code: str) -> dict:
        return self._request(
            "POST", "/api/auth/2fa/confirm/", token=token, json={"code": code}
        )

    def disable_2fa(self, token: str, password: str, code: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/2fa/disable/",
            token=token,
            json={"password": password, "code": code},
        )

    def enable_email_2fa(self, token: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/2fa/email/",
            token=token,
            json={"action": "enable"},
        )

    def disable_email_2fa(self, token: str, password: str) -> dict:
        return self._request(
            "POST",
            "/api/auth/2fa/email/",
            token=token,
            json={"action": "disable", "password": password},
        )

    def logout(self, token: str) -> None:
        try:
            self._request("POST", "/api/auth/logout/", token=token)
        except AuthError:
            pass


# ---------------------------------------------------------------------------
# Окна первого запуска и входа
# ---------------------------------------------------------------------------


class FirstRunWindow(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        apply_window_icon(self)
        self.title(f"{BRAND_NAME} — первый запуск")
        self.geometry("760x640")
        self.minsize(760, 620)
        self.resizable(False, True)
        self.configure(fg_color=COLOR_BG)
        self.result: dict | None = None
        self.mode_var = tk.StringVar(value=MODE_LOCAL)

        header = ctk.CTkFrame(self, fg_color=COLOR_SURFACE, corner_radius=0)
        header.pack(fill="x")
        logo = logo_image(48)
        if logo is not None:
            self._logo_image = ctk.CTkImage(light_image=logo, size=(48, 48))
            ctk.CTkLabel(
                header,
                image=self._logo_image,
                text=BRAND_NAME,
                compound="left",
                font=(FONT, 15, "bold"),
                text_color=COLOR_TEXT,
            ).pack(anchor="w", padx=28, pady=(18, 0))
        ctk.CTkLabel(
            header,
            text="Как вы хотите использовать приложение?",
            font=(FONT, 20, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=28, pady=(10, 4))
        ctk.CTkLabel(
            header,
            text="Выбор можно поменять позже: шестерёнка → «Режим хранения…».",
            font=(FONT, 12),
            text_color=COLOR_MUTED,
        ).pack(anchor="w", padx=28, pady=(0, 22))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=28, pady=18)

        for mode, title, description in MODES:
            card = ctk.CTkFrame(
                body,
                fg_color=COLOR_SURFACE,
                corner_radius=12,
                border_width=1,
                border_color=COLOR_BORDER,
            )
            card.pack(fill="x", pady=(0, 10))
            radio = ctk.CTkRadioButton(
                card,
                text=title,
                variable=self.mode_var,
                value=mode,
                command=self._on_mode_change,
                font=(FONT, 14, "bold"),
                text_color=COLOR_TEXT,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
            )
            radio.pack(anchor="w", padx=16, pady=(12, 2))
            ctk.CTkLabel(
                card,
                text=description,
                font=(FONT, 11),
                text_color=COLOR_MUTED,
                justify="left",
                anchor="w",
                wraplength=620,
            ).pack(anchor="w", padx=42, pady=(0, 12))

        self.url_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.url_frame.pack(fill="x", pady=(4, 0))
        ctk.CTkLabel(
            self.url_frame,
            text="Адрес сервера",
            font=(FONT, 11, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        self.url_entry = ctk.CTkEntry(
            self.url_frame,
            height=36,
            corner_radius=8,
            border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE,
            placeholder_text="https://tea.example.com",
            font=(FONT, 12),
        )
        self.url_entry.pack(fill="x", pady=(4, 0))
        self.url_hint = ctk.CTkLabel(
            self.url_frame,
            text="",
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            justify="left",
            wraplength=680,
        )
        self.url_hint.pack(anchor="w", pady=(4, 0))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=28, pady=(0, 22))
        self.error_label = ctk.CTkLabel(
            footer, text="", text_color=COLOR_DANGER, font=(FONT, 11)
        )
        self.error_label.pack(side="left")
        ctk.CTkButton(
            footer,
            text="Продолжить",
            command=self._continue,
            width=150,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 12, "bold"),
        ).pack(side="right")

        self.transient(master)
        self.grab_set()
        self.after(100, self._focus)
        self._on_mode_change()

    def _focus(self):
        try:
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _on_mode_change(self):
        mode = self.mode_var.get()
        if mode == MODE_SELF_HOSTED:
            self.url_frame.pack(fill="x", pady=(4, 0))
            self.url_hint.configure(
                text="Укажите адрес своего Django-сервера, например "
                "https://tea.example.com. Инструкция — deploy/README.md."
            )
        elif mode == MODE_LOCAL:
            self.url_frame.pack_forget()
        else:
            self.url_frame.pack_forget()

    def _continue(self):
        mode = self.mode_var.get()
        base_url = LOCAL_URL if mode == MODE_LOCAL else CLOUD_URL
        if mode == MODE_SELF_HOSTED:
            base_url = self.url_entry.get().strip().rstrip("/")
            if not base_url.startswith(("http://", "https://")):
                self.error_label.configure(
                    text="Адрес должен начинаться с http:// или https://"
                )
                return
        self.result = {"mode": mode, "base_url": base_url}
        self.destroy()

    def show(self) -> dict | None:
        self.wait_window(self)
        return self.result


class AuthWindow(ctk.CTkToplevel):
    def __init__(self, master, client: AuthClient, *, allow_skip: bool, mode: str):
        super().__init__(master)
        apply_window_icon(self)
        self.client = client
        self.allow_skip = allow_skip
        self.mode = mode
        self.result: dict | None = None
        self.register_mode = False
        self.challenge: str | None = None
        self.verification_email: str | None = None
        self.email_2fa = False
        self.google_enabled = False
        try:
            self.google_enabled = bool(
                client.meta().get("google_desktop_enabled")
            )
        except AuthError:
            pass

        self.title(f"{BRAND_NAME} — вход")
        self.geometry("440x690")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        header = ctk.CTkFrame(self, fg_color=COLOR_SURFACE, corner_radius=0)
        header.pack(fill="x")
        logo = logo_image(32)
        if logo is not None:
            self._auth_logo = ctk.CTkImage(light_image=logo, size=(32, 32))
            ctk.CTkLabel(header, image=self._auth_logo, text="").pack(
                anchor="w", padx=24, pady=(14, 0)
            )
        self.header_title = ctk.CTkLabel(
            header,
            text=f"Вход · {BRAND_NAME}",
            font=(FONT, 19, "bold"),
            text_color=COLOR_TEXT,
        )
        self.header_title.pack(anchor="w", padx=24, pady=(8, 2))
        self.subtitle = ctk.CTkLabel(
            header,
            text=self.client.base_url,
            font=(FONT, 10),
            text_color=COLOR_MUTED,
        )
        self.subtitle.pack(anchor="w", padx=24, pady=(0, 14))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=18)

        ctk.CTkLabel(
            body, text="E-mail", font=(FONT, 11, "bold"), text_color=COLOR_TEXT
        ).pack(anchor="w")
        self.email_entry = ctk.CTkEntry(
            body, height=38, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 12),
        )
        self.email_entry.pack(fill="x", pady=(4, 10))

        ctk.CTkLabel(
            body, text="Пароль", font=(FONT, 11, "bold"), text_color=COLOR_TEXT
        ).pack(anchor="w")
        self.password_entry = ctk.CTkEntry(
            body, height=38, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, show="•", font=(FONT, 12),
        )
        self.password_entry.pack(fill="x", pady=(4, 10))

        self.confirm_label = ctk.CTkLabel(
            body, text="Повторите пароль", font=(FONT, 11, "bold"),
            text_color=COLOR_TEXT,
        )
        self.confirm_entry = ctk.CTkEntry(
            body, height=38, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, show="•", font=(FONT, 12),
        )

        self.name_label = ctk.CTkLabel(
            body, text="Имя (необязательно)", font=(FONT, 11, "bold"),
            text_color=COLOR_TEXT,
        )
        self.name_entry = ctk.CTkEntry(
            body, height=38, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 12),
            placeholder_text="Если пусто — часть e-mail до @",
        )
        self.name_label.pack(anchor="w")
        self.name_entry.pack(fill="x", pady=(4, 10))

        self.code_label = ctk.CTkLabel(
            body, text="Код из приложения или из письма", font=(FONT, 11, "bold"),
            text_color=COLOR_TEXT,
        )
        self.code_entry = ctk.CTkEntry(
            body, height=38, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 12),
        )

        self.error_label = ctk.CTkLabel(
            body, text="", text_color=COLOR_DANGER, font=(FONT, 11),
            wraplength=390, justify="left",
        )
        self.error_label.pack(anchor="w", pady=(2, 8))

        self.primary = ctk.CTkButton(
            body,
            text="Войти",
            command=self._submit,
            height=40,
            corner_radius=20,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 12, "bold"),
        )
        self.primary.pack(fill="x", pady=(2, 8))

        self.resend_button = ctk.CTkButton(
            body,
            text="Отправить код ещё раз",
            command=self._resend_code,
            height=30,
            fg_color="transparent",
            hover_color=COLOR_SOFT,
            text_color=COLOR_ACCENT,
            font=(FONT, 10),
        )

        self.switch_button = ctk.CTkButton(
            body,
            text="Создать аккаунт",
            command=self._toggle_mode,
            height=32,
            fg_color="transparent",
            hover_color=COLOR_SOFT,
            text_color=COLOR_ACCENT,
            font=(FONT, 11),
        )
        self.switch_button.pack(fill="x")

        if self.google_enabled:
            ctk.CTkButton(
                body,
                text="Войти через Google",
                command=self._google,
                height=34,
                fg_color="transparent",
                hover_color=COLOR_SOFT,
                border_width=1,
                border_color=COLOR_BORDER,
                text_color=COLOR_TEXT,
                font=(FONT, 10),
            ).pack(fill="x", pady=(8, 0))

        if allow_skip:
            ctk.CTkButton(
                self,
                text="Продолжить без аккаунта",
                command=self._skip,
                height=34,
                fg_color="transparent",
                hover_color=COLOR_SOFT,
                text_color=COLOR_MUTED,
                font=(FONT, 10),
            ).pack(pady=(0, 12))

        self._set_register(False)
        self.transient(master)
        self.grab_set()
        self.after(100, self._focus)

    def _focus(self):
        try:
            self.lift()
            self.email_entry.focus_force()
        except tk.TclError:
            pass

    def _set_register(self, value: bool):
        self.register_mode = value
        self.challenge = None
        self.verification_email = None
        self.email_2fa = False
        self.code_label.pack_forget()
        self.code_entry.pack_forget()
        self.resend_button.pack_forget()
        if value:
            self.confirm_label.pack(anchor="w", before=self.error_label)
            self.confirm_entry.pack(
                fill="x", pady=(4, 10), before=self.error_label
            )
            self.name_label.pack(anchor="w", before=self.error_label)
            self.name_entry.pack(
                fill="x", pady=(4, 10), before=self.error_label
            )
            self.primary.configure(text="Создать аккаунт")
            self.switch_button.configure(text="У меня уже есть аккаунт")
            self.header_title.configure(text=f"Регистрация · {BRAND_NAME}")
            self.title(f"{BRAND_NAME} — регистрация")
        else:
            self.confirm_label.pack_forget()
            self.confirm_entry.pack_forget()
            self.name_label.pack_forget()
            self.name_entry.pack_forget()
            self.primary.configure(text="Войти")
            self.switch_button.configure(text="Создать аккаунт")
            self.header_title.configure(text=f"Вход · {BRAND_NAME}")
            self.title(f"{BRAND_NAME} — вход")

    def _toggle_mode(self):
        self.error_label.configure(text="")
        self._set_register(not self.register_mode)

    def _google(self):
        dialog = GoogleLoginWindow(self, self.client)
        result = dialog.show()
        if result and result.get("token"):
            self.result = result
            self.destroy()

    def _show_code(self, label="Код из приложения или из письма", hint=""):
        self.code_label.configure(text=label)
        self.code_label.pack(anchor="w", before=self.error_label)
        self.code_entry.pack(
            fill="x", pady=(4, 10), before=self.error_label
        )
        if self.verification_email or (self.challenge and self.email_2fa):
            self.resend_button.pack(fill="x", pady=(0, 8), before=self.error_label)
        else:
            self.resend_button.pack_forget()
        self.primary.configure(text="Подтвердить код")
        self.error_label.configure(
            text=hint or "Введите код из приложения-аутентификатора."
        )

    def _resend_code(self):
        purpose = "verify" if self.verification_email else "2fa"
        email = self.verification_email or self.email_entry.get().strip()
        if not email:
            return
        try:
            self.client.send_email_code(email, purpose)
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.error_label.configure(text="Код отправлен ещё раз.")

    def _submit(self):
        self.error_label.configure(text="")
        email = self.email_entry.get().strip()
        password = self.password_entry.get()
        if not email or not password:
            self.error_label.configure(text="Заполните e-mail и пароль.")
            return
        self.primary.configure(state="disabled", text="Подождите…")
        self.update_idletasks()
        try:
            if self.verification_email:
                code = self.code_entry.get().strip()
                if not code:
                    self.primary.configure(state="normal", text="Подтвердить код")
                    self.error_label.configure(text="Введите код из письма.")
                    return
                data = self.client.verify_email_code(
                    self.verification_email, code
                )
            elif self.challenge:
                data = self.client.login_2fa(
                    self.challenge, self.code_entry.get().strip()
                )
            elif self.register_mode:
                confirm = self.confirm_entry.get()
                if not confirm:
                    self.primary.configure(state="normal", text="Создать аккаунт")
                    self.error_label.configure(text="Повторите пароль.")
                    return
                if password != confirm:
                    self.primary.configure(state="normal", text="Создать аккаунт")
                    self.error_label.configure(text="Пароли не совпадают.")
                    return
                display_name = (
                    self.name_entry.get().strip()
                    or email.split("@", 1)[0]
                )
                data = self.client.register(email, password, display_name)
            else:
                data = self.client.login(email, password)
        except AuthError as exc:
            self.primary.configure(state="normal", text="Войти")
            self.error_label.configure(text=str(exc))
            return

        if data.get("email_verification_required"):
            self.challenge = None
            self.verification_email = data.get("email") or email
            self.primary.configure(state="normal")
            self._show_code(
                "Код из письма",
                "Подтвердите e-mail: введите код из письма.",
            )
            return

        if data.get("verification_sent") and not data.get("token"):
            self.verification_email = email
            self.primary.configure(state="normal")
            self._show_code(
                "Код из письма",
                "Аккаунт создан. Введите код из письма.",
            )
            return

        if data.get("two_factor_required"):
            self.challenge = data.get("challenge")
            self.verification_email = None
            self.email_2fa = bool(data.get("email_2fa"))
            self.primary.configure(state="normal")
            hint = "Введите код из приложения."
            if data.get("email_sent"):
                hint = "Код отправлен на почту и в приложение."
            elif data.get("email_2fa"):
                hint = "Введите код из письма или приложения."
            self._show_code("Код подтверждения", hint)
            return

        token = data.get("token")
        if not token:
            self.primary.configure(state="normal", text="Войти")
            self.error_label.configure(text="Сервер не выдал токен.")
            return
        self.result = {"token": token, "user": data.get("user")}
        self.destroy()

    def _skip(self):
        self.result = None
        self.destroy()

    def show(self) -> dict | None:
        self.wait_window(self)
        return self.result


# ---------------------------------------------------------------------------
# Google OAuth для десктопа: браузер возвращает токен на loopback
# ---------------------------------------------------------------------------


class _GoogleCallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 — API BaseHTTPRequestHandler
        params = parse_qs(urlparse(self.path).query)
        code = params.get("code", [None])[0]
        error = params.get("error", [None])[0]
        self.server.result_queue.put((code, error))
        body = (
            "<!doctype html><meta charset='utf-8'>"
            "<h2>Tea Larder</h2><p>Вход через Google завершён. "
            "Вернитесь в приложение.</p>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A002
        return


class GoogleLoginWindow(ctk.CTkToplevel):
    def __init__(self, master, client: AuthClient):
        super().__init__(master)
        apply_window_icon(self)
        self.client = client
        self.result: dict | None = None
        self._server = None
        self._queue: queue.Queue = queue.Queue()
        self._redirect_uri = ""
        self.title(f"{BRAND_NAME} — Google")
        self.geometry("440x240")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self,
            text="Вход через Google",
            font=(FONT, 17, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(22, 4))
        self.status = ctk.CTkLabel(
            self,
            text="Открываем браузер… Завершите вход и вернитесь сюда.",
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            wraplength=390,
            justify="left",
        )
        self.status.pack(anchor="w", padx=24, pady=(0, 12))

        try:
            meta = client.meta()
        except AuthError as exc:
            self.status.configure(text=str(exc), text_color=COLOR_DANGER)
            return
        if not meta.get("google_desktop_enabled"):
            self.status.configure(
                text="Google для десктопа не настроен на сервере.",
                text_color=COLOR_DANGER,
            )
            return
        client_id = meta.get("google_client_id")
        if not client_id:
            self.status.configure(
                text="Сервер не вернул client_id Google.",
                text_color=COLOR_DANGER,
            )
            return

        server = ThreadingHTTPServer(("127.0.0.1", 0), _GoogleCallbackHandler)
        server.daemon_threads = True
        server.result_queue = self._queue
        self._server = server
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.server_address[1]
        self._redirect_uri = f"http://127.0.0.1:{port}/"
        params = {
            "client_id": client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "access_type": "online",
            "prompt": "select_account",
        }
        webbrowser.open(
            "https://accounts.google.com/o/oauth2/v2/auth?"
            + urlencode(params)
        )
        self.after(250, self._poll)

        self.transient(master)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._close)

    def _poll(self):
        try:
            code, error = self._queue.get_nowait()
        except queue.Empty:
            self.after(250, self._poll)
            return
        if error or not code:
            self.status.configure(
                text="Google не вернул код. Попробуйте ещё раз.",
                text_color=COLOR_DANGER,
            )
            return
        try:
            data = self.client.exchange_google_desktop(
                code, self._redirect_uri
            )
        except AuthError as exc:
            self.status.configure(text=str(exc), text_color=COLOR_DANGER)
            return
        self.result = {"token": data.get("token"), "user": data.get("user")}
        self._close()

    def _close(self):
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except OSError:
                pass
            self._server = None
        self.destroy()

    def show(self) -> dict | None:
        self.wait_window(self)
        return self.result


# ---------------------------------------------------------------------------
# Настройки аккаунта и 2FA
# ---------------------------------------------------------------------------


class TwoFactorSetupWindow(ctk.CTkToplevel):
    def __init__(self, master, client: AuthClient, token: str):
        super().__init__(master)
        apply_window_icon(self)
        self.client = client
        self.token = token
        self.title(f"{BRAND_NAME} — 2FA")
        self.geometry("520x720")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self,
            text="Двойная аутентификация",
            font=(FONT, 18, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(20, 4))
        ctk.CTkLabel(
            self,
            text="Добавьте секрет в приложение (Google Authenticator, "
            "Aegis, 1Password) и введите шестизначный код.",
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            wraplength=470,
            justify="left",
        ).pack(anchor="w", padx=24)

        try:
            data = client.setup_2fa(token)
        except AuthError as exc:
            self._failed = True
            ctk.CTkLabel(
                self, text=str(exc), text_color=COLOR_DANGER,
                font=(FONT, 11), wraplength=470,
            ).pack(anchor="w", padx=24, pady=24)
            return
        self._failed = False
        self.secret = data.get("secret", "")

        qr_uri = data.get("qr") or ""
        if qr_uri.startswith("data:image/png;base64,"):
            try:
                raw = base64.b64decode(qr_uri.split(",", 1)[1])
                self._qr_pil = Image.open(io.BytesIO(raw)).convert("RGBA")
                self._qr_pil = self._qr_pil.resize((220, 220), Image.LANCZOS)
                self._qr_ctk = ctk.CTkImage(
                    light_image=self._qr_pil, size=(220, 220)
                )
                ctk.CTkLabel(
                    self, text="", image=self._qr_ctk
                ).pack(pady=(14, 0))
            except (ValueError, OSError):
                pass

        box = ctk.CTkFrame(
            self, fg_color=COLOR_SURFACE, corner_radius=10,
            border_width=1, border_color=COLOR_BORDER,
        )
        box.pack(fill="x", padx=24, pady=18)
        ctk.CTkLabel(
            box, text="Секрет", font=(FONT, 9, "bold"), text_color=COLOR_MUTED
        ).pack(anchor="w", padx=14, pady=(12, 0))
        ctk.CTkLabel(
            box, text=self.secret, font=("Consolas", 13, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=14, pady=(2, 8))
        ctk.CTkButton(
            box,
            text="Скопировать секрет",
            command=lambda: (
                self.clipboard_clear(),
                self.clipboard_append(self.secret),
            ),
            height=28,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 10),
        ).pack(anchor="w", padx=14, pady=(0, 12))

        ctk.CTkLabel(
            self, text="Код из приложения", font=(FONT, 10, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24)
        self.code_entry = ctk.CTkEntry(
            self, height=36, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 13),
        )
        self.code_entry.pack(fill="x", padx=24, pady=(4, 10))

        self.error_label = ctk.CTkLabel(
            self, text="", text_color=COLOR_DANGER, font=(FONT, 10),
            wraplength=470, justify="left",
        )
        self.error_label.pack(anchor="w", padx=24)

        ctk.CTkButton(
            self,
            text="Включить",
            command=self._confirm,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 12, "bold"),
        ).pack(fill="x", padx=24, pady=(8, 18))

        self.codes_box = None
        self.transient(master)
        self.grab_set()

    def _confirm(self):
        try:
            data = self.client.confirm_2fa(
                self.token, self.code_entry.get().strip()
            )
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        codes = data.get("recovery_codes") or []
        self.error_label.configure(text="")
        if self.codes_box is not None:
            self.codes_box.destroy()
        self.codes_box = ctk.CTkTextbox(
            self, height=150, fg_color=COLOR_SURFACE,
            border_color=COLOR_BORDER, border_width=1,
            font=("Consolas", 12),
        )
        self.codes_box.pack(fill="x", padx=24, pady=(0, 10))
        self.codes_box.insert("1.0", "\n".join(codes))
        self.codes_box.configure(state="disabled")
        ctk.CTkLabel(
            self, text="Сохраните резервные коды: каждый одноразовый.",
            font=(FONT, 9), text_color=COLOR_MUTED,
        ).pack(anchor="w", padx=24, pady=(0, 12))


class PasswordSetWindow(ctk.CTkToplevel):
    def __init__(self, master, client: AuthClient, token: str, has_password: bool):
        super().__init__(master)
        apply_window_icon(self)
        self.client = client
        self.token = token
        self.has_password = has_password
        self.title(f"{BRAND_NAME} — пароль")
        self.geometry("420x400")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self, text="Пароль для входа", font=(FONT, 17, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(22, 4))
        ctk.CTkLabel(
            self,
            text=(
                "Смена пароля для входа по e-mail."
                if has_password
                else "Вы вошли через Google. Задайте пароль, чтобы входить "
                "по e-mail."
            ),
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            wraplength=370,
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 12))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24)

        def entry(label, show="•"):
            ctk.CTkLabel(
                body, text=label, font=(FONT, 10, "bold"),
                text_color=COLOR_TEXT,
            ).pack(anchor="w")
            widget = ctk.CTkEntry(
                body, height=34, corner_radius=8, border_color=COLOR_BORDER,
                fg_color=COLOR_SURFACE, show=show, font=(FONT, 11),
            )
            widget.pack(fill="x", pady=(3, 8))
            return widget

        self.current_entry = entry("Текущий пароль") if has_password else None
        self.new_entry = entry("Новый пароль")
        self.repeat_entry = entry("Повторите пароль")
        self.error_label = ctk.CTkLabel(
            body, text="", text_color=COLOR_DANGER, font=(FONT, 10),
            wraplength=370, justify="left",
        )
        self.error_label.pack(anchor="w")
        ctk.CTkButton(
            body,
            text="Сохранить",
            command=self._save,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 11, "bold"),
        ).pack(fill="x", pady=(8, 12))

        self.transient(master)
        self.grab_set()

    def _save(self):
        new = self.new_entry.get()
        if not new or new != self.repeat_entry.get():
            self.error_label.configure(text="Пароли не совпадают.")
            return
        current = self.current_entry.get() if self.current_entry else ""
        try:
            self.client.set_password(self.token, new, current)
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.destroy()


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, master, config: dict, user: dict):
        super().__init__(master)
        apply_window_icon(self)
        self.config = config
        self.user = user
        self.base_url = base_url_for(config)
        self.client = AuthClient(self.base_url)
        self.token = load_token(self.base_url)
        self.title(f"{BRAND_NAME} — настройки аккаунта")
        self.geometry("560x640")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self, text="Настройки аккаунта", font=(FONT, 18, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(20, 4))
        ctk.CTkLabel(
            self, text=user.get("email", ""), font=(FONT, 10),
            text_color=COLOR_MUTED,
        ).pack(anchor="w", padx=24, pady=(0, 16))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24)

        if not user.get("email_verified"):
            ctk.CTkLabel(
                body, text="Почта не подтверждена", font=(FONT, 9, "bold"),
                text_color=COLOR_WARN, anchor="w",
            ).pack(fill="x")
            verify_row = ctk.CTkFrame(body, fg_color="transparent")
            verify_row.pack(fill="x", pady=(2, 8))
            self.verify_entry = ctk.CTkEntry(
                verify_row, height=30, corner_radius=8,
                border_color=COLOR_BORDER, fg_color=COLOR_SURFACE,
                placeholder_text="Код из письма", font=(FONT, 10),
            )
            self.verify_entry.pack(side="left", fill="x", expand=True)
            ctk.CTkButton(
                verify_row,
                text="Код",
                command=self._send_verify,
                width=62,
                height=30,
                fg_color=COLOR_SOFT,
                hover_color=COLOR_BORDER,
                text_color=COLOR_TEXT,
                font=(FONT, 9),
            ).pack(side="left", padx=(4, 4))
            ctk.CTkButton(
                verify_row,
                text="OK",
                command=self._confirm_verify,
                width=44,
                height=30,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
                font=(FONT, 9, "bold"),
            ).pack(side="left")

        ctk.CTkLabel(
            body, text="Имя", font=(FONT, 10, "bold"), text_color=COLOR_TEXT
        ).pack(anchor="w")
        self.name_entry = ctk.CTkEntry(
            body, height=34, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 11),
        )
        self.name_entry.insert(0, user.get("display_name") or "")
        self.name_entry.pack(fill="x", pady=(3, 10))

        ctk.CTkLabel(
            body, text="Публичный ID (ссылка /u/<id>/)",
            font=(FONT, 10, "bold"), text_color=COLOR_TEXT,
        ).pack(anchor="w")
        self.public_entry = ctk.CTkEntry(
            body, height=34, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 11),
        )
        self.public_entry.insert(0, user.get("public_id") or "")
        self.public_entry.pack(fill="x", pady=(3, 6))

        link = f"{self.base_url}/u/{user.get('public_id')}/"
        self.link_label = ctk.CTkLabel(
            body, text=link, font=(FONT, 9), text_color=COLOR_MUTED,
        )
        self.link_label.pack(anchor="w")
        ctk.CTkButton(
            body,
            text="Скопировать ссылку",
            command=lambda: (
                self.clipboard_clear(),
                self.clipboard_append(self.link_label.cget("text")),
            ),
            height=28,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 9),
        ).pack(anchor="w", pady=(2, 10))

        self.showcase_var = tk.BooleanVar(
            value=bool(user.get("showcase_enabled"))
        )
        ctk.CTkSwitch(
            body,
            text="Публичная витрина",
            variable=self.showcase_var,
            onvalue=True,
            offvalue=False,
            font=(FONT, 11),
            text_color=COLOR_TEXT,
            progress_color=COLOR_ACCENT,
        ).pack(anchor="w", pady=(0, 12))

        self.error_label = ctk.CTkLabel(
            body, text="", text_color=COLOR_DANGER, font=(FONT, 10),
            wraplength=500, justify="left",
        )

        ctk.CTkButton(
            body,
            text=(
                "Сменить пароль"
                if user.get("has_password", True)
                else "Задать пароль для входа"
            ),
            command=lambda: PasswordSetWindow(
                self, self.client, self.token, bool(user.get("has_password", True))
            ),
            height=32,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 10),
        ).pack(anchor="w", pady=(0, 12))

        two_factor_label = (
            "2FA включена" if user.get("totp_enabled")
            else "2FA не включена"
        )
        ctk.CTkLabel(
            body, text=two_factor_label, font=(FONT, 10, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        if not user.get("totp_enabled"):
            ctk.CTkButton(
                body,
                text="Включить 2FA",
                command=lambda: TwoFactorSetupWindow(self, self.client, self.token),
                height=32,
                fg_color=COLOR_SOFT,
                hover_color=COLOR_BORDER,
                text_color=COLOR_TEXT,
                font=(FONT, 10),
            ).pack(anchor="w", pady=(4, 12))

        self.email_2fa_label = ctk.CTkLabel(
            body,
            text=(
                "2FA по почте включена"
                if user.get("email_2fa_enabled")
                else "2FA по почте не включена"
            ),
            font=(FONT, 10, "bold"),
            text_color=COLOR_TEXT,
        )
        self.email_2fa_label.pack(anchor="w", pady=(0, 2))
        self.email_2fa_button = ctk.CTkButton(
            body,
            text=(
                "Отключить 2FA по почте"
                if user.get("email_2fa_enabled")
                else "Включить 2FA по почте"
            ),
            command=self._toggle_email_2fa,
            height=32,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 10),
        )
        self.email_2fa_button.pack(anchor="w", pady=(4, 12))

        self.error_label.pack(anchor="w")

        # Кнопка сохранения — внизу формы (issue #31), после всех настроек.
        ctk.CTkButton(
            body,
            text="Сохранить",
            command=self._save,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 11, "bold"),
        ).pack(fill="x", pady=(8, 14))

        self.transient(master)
        self.grab_set()

    def _toggle_email_2fa(self):
        if not self.token:
            self.error_label.configure(text="Нужен вход в аккаунт.")
            return
        enabled = bool(self.user.get("email_2fa_enabled"))
        try:
            if enabled:
                password = simpledialog.askstring(
                    "Отключение 2FA по почте",
                    "Пароль:",
                    show="•",
                    parent=self,
                )
                if not password:
                    return
                data = self.client.disable_email_2fa(self.token, password)
            else:
                data = self.client.enable_email_2fa(self.token)
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.user["email_2fa_enabled"] = bool(
            data.get("email_2fa_enabled")
        )
        self.email_2fa_label.configure(
            text=(
                "2FA по почте включена"
                if self.user["email_2fa_enabled"]
                else "2FA по почте не включена"
            )
        )
        self.email_2fa_button.configure(
            text=(
                "Отключить 2FA по почте"
                if self.user["email_2fa_enabled"]
                else "Включить 2FA по почте"
            )
        )
        self.error_label.configure(text="Настройка 2FA по почте обновлена.")

    def _send_verify(self):
        if not self.token:
            self.error_label.configure(text="Нужен вход в аккаунт.")
            return
        try:
            self.client.send_email_code(self.user.get("email", ""))
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.error_label.configure(text="Код отправлен на почту.")

    def _confirm_verify(self):
        if not self.token:
            self.error_label.configure(text="Нужен вход в аккаунт.")
            return
        try:
            self.client.verify_email_code(
                self.user.get("email", ""), self.verify_entry.get().strip()
            )
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.user["email_verified"] = True
        self.error_label.configure(text="Почта подтверждена.")
        self.verify_entry.master.destroy()

    def _save(self):
        if not self.token:
            self.error_label.configure(text="Нужен вход в аккаунт.")
            return
        payload = {
            "display_name": self.name_entry.get().strip(),
            "public_id": self.public_entry.get().strip(),
            "showcase_enabled": bool(self.showcase_var.get()),
        }
        try:
            updated = self.client.patch_me(self.token, payload)
        except AuthError as exc:
            self.error_label.configure(text=str(exc))
            return
        self.user.update(updated)
        link = f"{self.base_url}/u/{updated.get('public_id')}/"
        self.link_label.configure(text=link)
        self.error_label.configure(text="")
        messagebox.showinfo("Tea Larder", "Настройки сохранены.", parent=self)


# ---------------------------------------------------------------------------
# Перенос локальной базы на сервер
# ---------------------------------------------------------------------------


class TransferWindow(ctk.CTkToplevel):
    def __init__(self, master, config: dict):
        super().__init__(master)
        apply_window_icon(self)
        self.config = config
        self.local_url = base_url_for(config)
        self.title(f"{BRAND_NAME} — перенос данных")
        self.geometry("560x600")
        self.minsize(560, 560)
        self.resizable(False, True)
        self.configure(fg_color=COLOR_BG)

        header = ctk.CTkFrame(self, fg_color=COLOR_SURFACE, corner_radius=0)
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="Перенести каталог на сервер",
            font=(FONT, 18, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(20, 2))
        ctk.CTkLabel(
            header,
            text="Локальные данные останутся на месте. Повторный перенос "
            "не создаст дубли.",
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            wraplength=500,
            justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 16))

        # Кнопку пакуем до body и внизу: при крупном системном шрифте
        # четыре поля больше не выдавливают её за пределы окна.
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=24, pady=(0, 20))
        self.start_button = ctk.CTkButton(
            footer,
            text="Начать перенос",
            command=self._start,
            width=170,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 12, "bold"),
        )
        self.start_button.pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=16)

        def field(label, show=None, initial=""):
            ctk.CTkLabel(
                body, text=label, font=(FONT, 10, "bold"),
                text_color=COLOR_TEXT,
            ).pack(anchor="w")
            entry = ctk.CTkEntry(
                body, height=34, corner_radius=8, border_color=COLOR_BORDER,
                fg_color=COLOR_SURFACE, font=(FONT, 11), show=show,
            )
            if initial:
                entry.insert(0, initial)
            entry.pack(fill="x", pady=(3, 8))
            return entry

        self.target_entry = field("Адрес сервера", initial=CLOUD_URL)
        self.email_entry = field("E-mail на сервере")
        self.password_entry = field("Пароль", show="•")
        self.code_entry = field("Код 2FA (если включена)")

        self.progress = ctk.CTkProgressBar(
            body, height=10, corner_radius=5,
            progress_color=COLOR_ACCENT, fg_color=COLOR_SOFT,
        )
        self.progress.set(0)
        self.progress.pack(fill="x", pady=(4, 6))
        self.status = ctk.CTkLabel(
            body, text="Готово к переносу.", font=(FONT, 10),
            text_color=COLOR_MUTED, wraplength=500, justify="left",
        )
        self.status.pack(anchor="w")

        self.transient(master)
        self.grab_set()
        self.after(100, self._focus)

    def _focus(self):
        try:
            self.lift()
            self.target_entry.focus_force()
        except tk.TclError:
            pass

    def _start(self):
        target = self.target_entry.get().strip().rstrip("/")
        if not target.startswith(("http://", "https://")):
            self._set_status("Адрес должен начинаться с http:// или https://")
            return
        email = self.email_entry.get().strip()
        password = self.password_entry.get()
        if not email or not password:
            self._set_status("Заполните e-mail и пароль сервера.")
            return
        self.start_button.configure(state="disabled", text="Переносим…")
        threading.Thread(
            target=self._worker,
            args=(target, email, password, self.code_entry.get().strip()),
            daemon=True,
        ).start()

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _worker(self, target: str, email: str, password: str, code: str) -> None:
        try:
            client = AuthClient(target)
            data = client.login(email, password)
            if data.get("two_factor_required"):
                if not code:
                    raise AuthError("Сервер требует код 2FA. Введите его и повторите.")
                data = client.login_2fa(data["challenge"], code)
            token = data["token"]
            headers = {"Authorization": f"Token {token}"}
            verify = _tls_verify()

            teas = self._fetch_local()
            total = len(teas)
            created = 0
            images = 0
            for index, tea in enumerate(teas, start=1):
                source_key = transfer_source_key(tea)
                payload = {
                    "source_key": source_key,
                    "name": tea.get("name") or "",
                    "place_of_purchase": tea.get("place_of_purchase") or "",
                    "description": tea.get("description") or "",
                    "tea_type": tea.get("tea_type") or "other",
                    "availability": bool(tea.get("availability")),
                    "price": tea.get("price"),
                    "mark": tea.get("mark"),
                    "year_of_harvest": tea.get("year_of_harvest"),
                    "place_of_harvest": tea.get("place_of_harvest") or "China",
                }
                response = requests.post(
                    f"{target}/api/import/teas/",
                    json=payload,
                    headers=headers,
                    timeout=30,
                    verify=verify,
                )
                if response.status_code >= 400:
                    raise AuthError(
                        f"Сорт «{payload['name']}»: {self._error_text(response)}"
                    )
                result = response.json()
                tea_id = result["id"]
                if result.get("created"):
                    created += 1
                    images += self._copy_photo(tea, target, tea_id, headers, verify)
                    for image in tea.get("images") or []:
                        if self._copy_gallery_image(
                            image, target, tea_id, headers, verify
                        ):
                            images += 1
                self.after(
                    0,
                    lambda done=index, all_count=total: self._progress(done, all_count),
                )

            self.after(
                0,
                lambda: self._done(total, created, images),
            )
        except Exception as exc:  # noqa: BLE001 — показываем пользователю
            self.after(0, lambda message=str(exc): self._fail(message))

    def _fetch_local(self) -> list[dict]:
        url = f"{self.local_url}/api/teas/?page_size=500"
        teas: list[dict] = []
        while url:
            response = requests.get(url, timeout=30, verify=_tls_verify())
            response.raise_for_status()
            data = response.json()
            teas.extend(data.get("results") or [])
            url = data.get("next")
        return teas

    def _copy_photo(self, tea, target, tea_id, headers, verify) -> int:
        photo = tea.get("photo")
        if not photo:
            return 0
        content = self._download(photo)
        if content is None:
            return 0
        response = requests.patch(
            f"{target}/api/teas/{tea_id}/",
            headers=headers,
            files={"photo": ("photo.jpg", content)},
            timeout=60,
            verify=verify,
        )
        return 1 if response.status_code < 400 else 0

    def _copy_gallery_image(self, image, target, tea_id, headers, verify) -> bool:
        url = image.get("image") if isinstance(image, dict) else None
        if not url:
            return False
        content = self._download(url)
        if content is None:
            return False
        response = requests.post(
            f"{target}/api/tea-images/",
            headers=headers,
            data={"tea": tea_id},
            files={"image": ("gallery.jpg", content)},
            timeout=60,
            verify=verify,
        )
        return response.status_code < 400

    def _download(self, url: str) -> bytes | None:
        absolute = url if url.startswith("http") else urljoin(self.local_url + "/", url)
        try:
            response = requests.get(absolute, timeout=30, verify=_tls_verify())
            response.raise_for_status()
            return response.content
        except requests.RequestException:
            return None

    @staticmethod
    def _error_text(response) -> str:
        try:
            data = response.json()
        except ValueError:
            return f"HTTP {response.status_code}"
        if isinstance(data, dict):
            if data.get("detail"):
                return str(data["detail"])
            for value in data.values():
                if isinstance(value, list) and value:
                    return str(value[0])
        return f"HTTP {response.status_code}"

    def _progress(self, done: int, total: int) -> None:
        self.progress.set(done / max(total, 1))
        self._set_status(f"Перенесено сортов: {done} из {total}…")

    def _done(self, total: int, created: int, images: int) -> None:
        self.progress.set(1)
        self._set_status(
            f"Готово: обработано {total}, создано {created}, "
            f"изображений {images}."
        )
        self.start_button.configure(state="normal", text="Повторить")
        messagebox.showinfo(
            "Tea Larder",
            f"Перенос завершён.\nСортов: {total}\nСоздано: {created}\n"
            f"Изображений: {images}",
            parent=self,
        )

    def _fail(self, message: str) -> None:
        self._set_status(message)
        self.start_button.configure(state="normal", text="Повторить")
        messagebox.showerror("Tea Larder", message, parent=self)


# ---------------------------------------------------------------------------
# Онлайн-аккаунт → локальный режим
# ---------------------------------------------------------------------------


class LocalCredentialsWindow(ctk.CTkToplevel):
    """Запрос логина/пароля локального Django, если их нет в окружении.

    Это учётная запись локального сервера (например, `admin` или `local`),
    а не аккаунт онлайн-сервиса. Пароль не сохраняется на диск: он живёт
    только в памяти окна переноса.
    """

    def __init__(self, master, *, error: str = ""):
        super().__init__(master)
        apply_window_icon(self)
        self.result: tuple[str, str] | None = None
        self.title(f"{BRAND_NAME} — доступ к локальному серверу")
        self.geometry("480x410")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self,
            text="Доступ к локальному серверу",
            font=(FONT, 17, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(22, 4))
        ctk.CTkLabel(
            self,
            text=(
                "Для переноса нужен пользователь локального Django. "
                "Это не аккаунт онлайн-сервиса. Если пара не задана в "
                "TEA_API_USER/TEA_API_PASSWORD, введите её здесь."
            ),
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            justify="left",
            wraplength=430,
        ).pack(anchor="w", padx=24, pady=(0, 12))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24)

        ctk.CTkLabel(
            body, text="Логин", font=(FONT, 10, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        self.username_entry = ctk.CTkEntry(
            body, height=34, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, font=(FONT, 11),
        )
        self.username_entry.pack(fill="x", pady=(3, 8))

        ctk.CTkLabel(
            body, text="Пароль", font=(FONT, 10, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        self.password_entry = ctk.CTkEntry(
            body, height=34, corner_radius=8, border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE, show="•", font=(FONT, 11),
        )
        self.password_entry.pack(fill="x", pady=(3, 8))
        self.password_entry.bind("<Return>", lambda _event: self._submit())

        self.error_label = ctk.CTkLabel(
            body, text=error, text_color=COLOR_DANGER, font=(FONT, 10),
            wraplength=420, justify="left",
        )
        self.error_label.pack(anchor="w", pady=(0, 6))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(fill="x", padx=24, pady=(4, 18))
        ctk.CTkButton(
            buttons,
            text="Отмена",
            command=self._cancel,
            width=110,
            height=36,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 11),
        ).pack(side="left")
        ctk.CTkButton(
            buttons,
            text="Продолжить",
            command=self._submit,
            width=150,
            height=36,
            corner_radius=18,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 11, "bold"),
        ).pack(side="right")

        self.transient(master)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.after(100, self._focus)

    def _focus(self):
        try:
            self.lift()
            self.username_entry.focus_force()
        except tk.TclError:
            pass

    def _submit(self):
        username = self.username_entry.get().strip()
        password = self.password_entry.get()
        if not username or not password:
            self.error_label.configure(text="Заполните логин и пароль.")
            return
        self.result = (username, password)
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def show(self) -> tuple[str, str] | None:
        self.wait_window(self)
        return self.result


class OnlineToLocalWindow(ctk.CTkToplevel):
    def __init__(self, master, config: dict):
        super().__init__(master)
        apply_window_icon(self)
        self.config = config
        self.source_url = base_url_for(config)
        self.token = load_token(self.source_url)
        self._local_auth: tuple[str, str] | None = None
        self.title(f"{BRAND_NAME} — перенос в локальный режим")
        self.geometry("540x330")
        self.resizable(False, False)
        self.configure(fg_color=COLOR_BG)

        ctk.CTkLabel(
            self,
            text="Перенести аккаунт на этот компьютер",
            font=(FONT, 17, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=24, pady=(22, 4))
        ctk.CTkLabel(
            self,
            text=(
                f"Источник: {self.source_url}\n"
                "Локальный сервер будет запущен автоматически. "
                "Повторный перенос не создаёт дубли."
            ),
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            justify="left",
            wraplength=480,
        ).pack(anchor="w", padx=24, pady=(0, 14))

        self.progress = ctk.CTkProgressBar(
            self, height=10, corner_radius=5,
            progress_color=COLOR_ACCENT, fg_color=COLOR_SOFT,
        )
        self.progress.set(0)
        self.progress.pack(fill="x", padx=24, pady=(8, 6))
        self.status = ctk.CTkLabel(
            self, text="Готово к переносу.", font=(FONT, 10),
            text_color=COLOR_MUTED, wraplength=480, justify="left",
        )
        self.status.pack(anchor="w", padx=24)
        self.start_button = ctk.CTkButton(
            self,
            text="Начать перенос",
            command=self._start,
            height=38,
            corner_radius=19,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 11, "bold"),
        )
        self.start_button.pack(fill="x", padx=24, pady=(16, 20))

        self.transient(master)
        self.grab_set()

    def _start(self):
        if not self.token:
            self.status.configure(
                text="Нужен вход в онлайн-аккаунт.", text_color=COLOR_DANGER
            )
            return
        if not ensure_local_server():
            self.status.configure(
                text="Не удалось запустить локальный сервер.",
                text_color=COLOR_DANGER,
            )
            return

        local_auth = self._local_auth or local_credentials()
        while True:
            if local_auth is None:
                local_auth = LocalCredentialsWindow(self).show()
                if local_auth is None:
                    self.status.configure(
                        text="Перенос отменён: нужны локальные учётные данные.",
                        text_color=COLOR_DANGER,
                    )
                    return
            error = self._check_local_auth(local_auth)
            if error is None:
                break
            local_auth = LocalCredentialsWindow(self, error=error).show()
            if local_auth is None:
                self.status.configure(
                    text="Перенос отменён: локальный доступ не подтверждён.",
                    text_color=COLOR_DANGER,
                )
                return

        self._local_auth = local_auth
        self.status.configure(
            text="Доступ к локальному серверу подтверждён. Переносим…",
            text_color=COLOR_MUTED,
        )
        self.start_button.configure(state="disabled", text="Переносим…")
        threading.Thread(
            target=self._worker, args=(local_auth,), daemon=True
        ).start()

    @staticmethod
    def _check_local_auth(auth: tuple[str, str]) -> str | None:
        """Проверяет Basic-пару до переноса, чтобы не терять время на 401."""
        try:
            response = requests.get(
                f"{LOCAL_URL}/api/auth/me/", auth=auth, timeout=5
            )
        except requests.RequestException as exc:
            return f"Локальный сервер недоступен: {exc}"
        if response.status_code in (401, 403):
            return "Локальный сервер отклонил логин или пароль."
        if response.status_code >= 500:
            return f"Локальный сервер ответил ошибкой {response.status_code}."
        return None

    def _worker(self, local_auth: tuple[str, str]):
        try:
            headers = {"Authorization": f"Token {self.token}"}
            verify = _tls_verify()
            teas = self._fetch_source(headers, verify)
            total = len(teas)
            created = 0
            images = 0
            for index, tea in enumerate(teas, start=1):
                source_key = transfer_source_key(tea)
                data = {
                    "source_key": source_key,
                    "name": tea.get("name") or "",
                    "place_of_purchase": tea.get("place_of_purchase") or "",
                    "description": tea.get("description") or "",
                    "tea_type": tea.get("tea_type") or "other",
                    "availability": str(bool(tea.get("availability"))).lower(),
                    "place_of_harvest": tea.get("place_of_harvest") or "China",
                }
                for key in ("price", "mark", "year_of_harvest"):
                    value = tea.get(key)
                    if value not in (None, ""):
                        data[key] = value
                files = []
                photo = self._download(tea.get("photo"), verify)
                if photo is not None:
                    files.append(("photo", ("photo.jpg", photo)))
                # Галерею передаём всегда: локальный импорт сохраняет файлы
                # только при создании записи, поэтому дублей не будет, а у
                # сорта, созданного на сервере, появятся изображения.
                for image in tea.get("images") or []:
                    content = self._download(
                        image.get("image") if isinstance(image, dict) else None,
                        verify,
                    )
                    if content is not None:
                        files.append(("images", ("gallery.jpg", content)))
                response = requests.post(
                    f"{LOCAL_URL}/api/import/local/teas/",
                    data=data,
                    files=files or None,
                    auth=local_auth,
                    timeout=60,
                )
                if response.status_code >= 400:
                    raise AuthError(self._error_text(response))
                result = response.json()
                if result.get("created"):
                    created += 1
                    images += int(result.get("images") or 0)
                self.after(
                    0,
                    lambda done=index, count=total: self._progress(done, count),
                )
            self.after(0, lambda: self._done(total, created, images))
        except Exception as exc:  # noqa: BLE001
            self.after(0, lambda message=str(exc): self._fail(message))

    def _fetch_source(self, headers, verify) -> list[dict]:
        url = f"{self.source_url}/api/teas/?page_size=500"
        teas = []
        while url:
            response = requests.get(
                url, headers=headers, timeout=30, verify=verify
            )
            response.raise_for_status()
            data = response.json()
            teas.extend(data.get("results") or [])
            url = data.get("next")
        return teas

    def _download(self, url: str | None, verify) -> bytes | None:
        if not url:
            return None
        absolute = url if url.startswith("http") else urljoin(self.source_url + "/", url)
        try:
            response = requests.get(absolute, timeout=30, verify=verify)
            response.raise_for_status()
            return response.content
        except requests.RequestException:
            return None

    @staticmethod
    def _error_text(response) -> str:
        try:
            data = response.json()
        except ValueError:
            return f"HTTP {response.status_code}"
        if isinstance(data, dict):
            for value in data.values():
                if isinstance(value, list) and value:
                    return str(value[0])
        return f"HTTP {response.status_code}"

    def _progress(self, done: int, total: int) -> None:
        self.progress.set(done / max(total, 1))
        self.status.configure(text=f"Перенесено сортов: {done} из {total}…")

    def _done(self, total: int, created: int, images: int) -> None:
        self.progress.set(1)
        self.status.configure(
            text=f"Готово: обработано {total}, создано {created}, "
            f"изображений {images}."
        )
        self.start_button.configure(
            state="normal",
            text="Перейти в локальный режим",
            command=self._switch_to_local,
        )
        messagebox.showinfo(
            "Tea Larder",
            f"Перенос завершён.\nСортов: {total}\nСоздано: {created}\n"
            f"Изображений: {images}\n\n"
            "Можно перейти в локальный режим — данные уже на этом компьютере.",
            parent=self,
        )

    def _switch_to_local(self) -> None:
        save_config({**self.config, "mode": MODE_LOCAL, "base_url": LOCAL_URL})
        self.destroy()
        _restart(self.master)

    def _fail(self, message: str) -> None:
        self.status.configure(text=message, text_color=COLOR_DANGER)
        self.start_button.configure(state="normal", text="Повторить")
        messagebox.showerror("Tea Larder", message, parent=self)


# ---------------------------------------------------------------------------
# Меню аккаунта
# ---------------------------------------------------------------------------


def _restart(app) -> None:
    shell = getattr(app, "_shell", None)
    if shell is not None and hasattr(shell, "close_window"):
        try:
            shell.close_window()
        except Exception:  # noqa: BLE001 — перезапуск важнее закрытия
            pass
    else:
        save_state = getattr(app, "_save_window_state", None)
        if callable(save_state):
            try:
                save_state()
            except Exception:  # noqa: BLE001 — перезапуск важнее сохранения размера
                pass
        try:
            app.destroy()
        except Exception:  # noqa: BLE001
            pass
    # Новый процесс не должен делить сервер со старым: иначе старый,
    # завершаясь, погасит runserver/встроенный сервер под уже открытым
    # новым окном. Останавливаем свой сервер до запуска преемника —
    # новый запустит собственный.
    try:
        from desktop import runtime

        runtime.stop_local_server()
    except Exception:  # noqa: BLE001
        pass
    try:
        stop_local_server()
    except Exception:  # noqa: BLE001
        pass
    if getattr(sys, "frozen", False):
        command = [sys.executable, *sys.argv[1:]]
        cwd = Path(sys.executable).parent
    else:
        # В исходниках клиент запускается как ``python -m desktop`` или
        # ``python -m desktop.table``. Повторяем именно модуль: прямой путь
        # к desktop/__main__.py сломал бы пакетные импорты.
        spec = getattr(sys.modules.get("__main__"), "__spec__", None)
        module = getattr(spec, "name", "") or ""
        if module.endswith(".__main__"):
            module = module[: -len(".__main__")]
        if not module.startswith("desktop"):
            module = "desktop"
        command = [sys.executable, "-m", module, *sys.argv[1:]]
        cwd = Path(__file__).resolve().parent.parent
    try:
        subprocess.Popen(command, cwd=str(cwd))
    except OSError:
        pass


def _login_from_menu(app, config: dict) -> None:
    base_url = base_url_for(config)
    client = AuthClient(base_url)
    dialog = AuthWindow(app, client, allow_skip=True, mode=config.get("mode", MODE_LOCAL))
    result = dialog.show()
    if not result or not result.get("token"):
        return
    save_token(base_url, result["token"])
    config["email"] = result["user"].get("email")
    save_config(config)
    _restart(app)


def _login_online(app, config: dict) -> None:
    """Войти в облако/свой сервер из локального режима и переключиться туда."""
    target = simpledialog.askstring(
        "Онлайн-аккаунт",
        "Адрес сервера (облако или свой сервер):",
        initialvalue=CLOUD_URL,
        parent=app,
    )
    if not target:
        return
    target = target.strip().rstrip("/")
    if not target.startswith(("http://", "https://")):
        messagebox.showerror(
            "Tea Larder",
            "Адрес должен начинаться с http:// или https://",
            parent=app,
        )
        return

    client = AuthClient(target)
    dialog = AuthWindow(app, client, allow_skip=False, mode=MODE_CLOUD)
    result = dialog.show()
    if not result or not result.get("token"):
        return

    save_token(target, result["token"])
    mode = MODE_CLOUD if target == CLOUD_URL else MODE_SELF_HOSTED
    config.update(
        {
            "mode": mode,
            "base_url": target,
            "email": (result.get("user") or {}).get("email"),
        }
    )
    save_config(config)
    _restart(app)


def _toggle_showcase(app, config: dict, user: dict) -> None:
    base_url = base_url_for(config)
    token = load_token(base_url)
    if not token:
        return
    client = AuthClient(base_url)
    try:
        updated = client.patch_me(
            token, {"showcase_enabled": not user.get("showcase_enabled")}
        )
    except AuthError as exc:
        messagebox.showerror("Tea Larder", str(exc), parent=app)
        return
    user.update(updated)
    messagebox.showinfo(
        "Tea Larder",
        "Публичная витрина включена." if updated.get("showcase_enabled")
        else "Публичная витрина выключена.",
        parent=app,
    )


class StorageModeWindow(ctk.CTkToplevel):
    """Один диалог вместо «Сменить режим» и «Перейти в … режим».

    Пользователь выбирает, что сделать с режимом хранения: оставить как есть,
    перейти в локальный режим, на свой сервер или в облако. Данные текущего
    режима не удаляются — перенос каталога остаётся отдельным действием.
    """

    def __init__(self, master, config: dict):
        super().__init__(master)
        apply_window_icon(self)
        self.config = config
        self.current_mode = config.get("mode") or MODE_LOCAL
        self.mode_var = tk.StringVar(value="keep")
        self.result: dict | None = None
        self.title(f"{BRAND_NAME} — режим хранения")
        self.geometry("660x660")
        self.minsize(620, 620)
        self.resizable(False, True)
        self.configure(fg_color=COLOR_BG)

        header = ctk.CTkFrame(self, fg_color=COLOR_SURFACE, corner_radius=0)
        header.pack(fill="x")
        ctk.CTkLabel(
            header,
            text="Режим хранения",
            font=(FONT, 19, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w", padx=26, pady=(20, 4))
        ctk.CTkLabel(
            header,
            text=(
                f"Сейчас: {mode_title(config)}. Выберите, что сделать с режимом "
                "хранения. Данные старого режима не удаляются."
            ),
            font=(FONT, 10),
            text_color=COLOR_MUTED,
            justify="left",
            wraplength=590,
        ).pack(anchor="w", padx=26, pady=(0, 16))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=26, pady=16)

        options = (
            (
                "keep",
                "Оставить как есть",
                f"Текущий режим: {mode_title(config)}. Ничего не менять.",
            ),
            (MODE_LOCAL, "Локально", MODE_DESCRIPTIONS[MODE_LOCAL]),
            (
                MODE_SELF_HOSTED,
                "На своём сервере",
                MODE_DESCRIPTIONS[MODE_SELF_HOSTED],
            ),
            (MODE_CLOUD, "Онлайн", MODE_DESCRIPTIONS[MODE_CLOUD]),
        )
        for value, title, description in options:
            card = ctk.CTkFrame(
                body,
                fg_color=COLOR_SURFACE,
                corner_radius=12,
                border_width=1,
                border_color=COLOR_BORDER,
            )
            card.pack(fill="x", pady=(0, 9))
            ctk.CTkRadioButton(
                card,
                text=title,
                variable=self.mode_var,
                value=value,
                command=self._on_mode_change,
                font=(FONT, 13, "bold"),
                text_color=COLOR_TEXT,
                fg_color=COLOR_ACCENT,
                hover_color=COLOR_ACCENT_HOVER,
            ).pack(anchor="w", padx=16, pady=(10, 1))
            ctk.CTkLabel(
                card,
                text=description,
                font=(FONT, 10),
                text_color=COLOR_MUTED,
                justify="left",
                anchor="w",
                wraplength=560,
            ).pack(anchor="w", padx=42, pady=(0, 10))

        self.url_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.url_frame.pack(fill="x", pady=(2, 0))
        ctk.CTkLabel(
            self.url_frame,
            text="Адрес сервера",
            font=(FONT, 11, "bold"),
            text_color=COLOR_TEXT,
        ).pack(anchor="w")
        self.url_entry = ctk.CTkEntry(
            self.url_frame,
            height=36,
            corner_radius=8,
            border_color=COLOR_BORDER,
            fg_color=COLOR_SURFACE,
            placeholder_text="https://tea.example.com",
            font=(FONT, 12),
        )
        self.url_entry.pack(fill="x", pady=(4, 0))
        if self.current_mode == MODE_SELF_HOSTED:
            self.url_entry.insert(0, base_url_for(config))
        self.url_frame.pack_forget()

        self.error_label = ctk.CTkLabel(
            self,
            text="",
            text_color=COLOR_DANGER,
            font=(FONT, 10),
            justify="left",
            wraplength=590,
        )
        self.error_label.pack(anchor="w", padx=26)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=26, pady=(0, 20))
        ctk.CTkLabel(
            footer,
            text=(
                "Перенести каталог можно отдельным пунктом меню настроек — "
                "до или после смены режима."
            ),
            font=(FONT, 9),
            text_color=COLOR_MUTED,
            justify="left",
            wraplength=390,
        ).pack(side="left")
        ctk.CTkButton(
            footer,
            text="Отмена",
            command=self.destroy,
            width=96,
            height=36,
            corner_radius=18,
            fg_color=COLOR_SOFT,
            hover_color=COLOR_BORDER,
            text_color=COLOR_TEXT,
            font=(FONT, 11),
        ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(
            footer,
            text="Применить",
            command=self._apply,
            width=132,
            height=36,
            corner_radius=18,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            font=(FONT, 11, "bold"),
        ).pack(side="right")

        self.transient(master)
        self.grab_set()
        self.after(100, self._focus)

    def _focus(self) -> None:
        try:
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass

    def _on_mode_change(self) -> None:
        if self.mode_var.get() == MODE_SELF_HOSTED:
            self.url_frame.pack(fill="x", pady=(2, 0))
        else:
            self.url_frame.pack_forget()
        self.error_label.configure(text="")

    def _apply(self) -> None:
        choice = self.mode_var.get()
        if choice == "keep":
            self.destroy()
            return

        if choice == self.current_mode:
            if choice == MODE_SELF_HOSTED:
                target = self.url_entry.get().strip().rstrip("/")
                if target != base_url_for(self.config):
                    if not target.startswith(("http://", "https://")):
                        self.error_label.configure(
                            text="Адрес должен начинаться с http:// или https://"
                        )
                        return
                    self._login_and_switch(target, MODE_SELF_HOSTED)
                    return
            self.destroy()
            return

        if choice == MODE_LOCAL:
            if not messagebox.askyesno(
                "Tea Larder",
                "Переключиться в локальный режим?\n\n"
                "Данные на сервере останутся, приложение перезапустится.",
                parent=self,
            ):
                return
            save_config(
                {**self.config, "mode": MODE_LOCAL, "base_url": LOCAL_URL}
            )
            self.destroy()
            _restart(self.master)
            return

        if choice == MODE_SELF_HOSTED:
            target = self.url_entry.get().strip().rstrip("/")
            if not target.startswith(("http://", "https://")):
                self.error_label.configure(
                    text="Адрес должен начинаться с http:// или https://"
                )
                return
            self._login_and_switch(target, MODE_SELF_HOSTED)
            return

        self._login_and_switch(CLOUD_URL, MODE_CLOUD)

    def _login_and_switch(self, target: str, mode: str) -> None:
        if (
            mode == self.current_mode
            and target == base_url_for(self.config)
        ):
            self.destroy()
            return
        dialog = AuthWindow(
            self,
            AuthClient(target),
            allow_skip=False,
            mode=mode,
        )
        result = dialog.show()
        if not result or not result.get("token"):
            return
        save_token(target, result["token"])
        self.config.update(
            {
                "mode": mode,
                "base_url": target,
                "email": (result.get("user") or {}).get("email"),
            }
        )
        save_config(self.config)
        self.destroy()
        _restart(self.master)


def _show_about(app, config: dict) -> None:
    messagebox.showinfo(
        f"{BRAND_NAME} — о программе",
        f"{BRAND_NAME}\n"
        f"Версия {app_version()}\n\n"
        f"Режим хранения: {mode_title(config)}\n"
        f"Адрес: {base_url_for(config)}\n\n"
        f"Данные: {paths.data_dir()}\n"
        f"Настройки: {CONFIG_PATH}\n\n"
        f"GitHub: {GITHUB_URL}\n"
        f"Boosty: {BOOSTY_URL}",
        parent=app,
    )


def _popup_menu(menu: tk.Menu, button) -> None:
    try:
        menu.tk_popup(
            button.winfo_rootx(),
            button.winfo_rooty() + button.winfo_height(),
        )
    finally:
        menu.grab_release()


def show_settings_menu(app, button, config: dict) -> None:
    """Меню шестерёнки: только системные настройки и режим хранения."""
    menu = tk.Menu(app, tearoff=0)
    menu.add_command(
        label=f"Режим: {mode_title(config)}",
        state="disabled",
    )
    menu.add_command(
        label="Режим хранения…",
        command=lambda: StorageModeWindow(app, config),
    )
    menu.add_separator()

    mode = config.get("mode") or MODE_LOCAL
    if mode == MODE_LOCAL:
        menu.add_command(
            label="Перенести данные на сервер…",
            command=lambda: TransferWindow(app, config),
        )
    elif load_token(base_url_for(config)):
        menu.add_command(
            label="Перенести данные на этот компьютер…",
            command=lambda: OnlineToLocalWindow(app, config),
        )
    menu.add_separator()
    menu.add_command(
        label="О программе",
        command=lambda: _show_about(app, config),
    )
    _popup_menu(menu, button)


def show_account_menu(app, button, config: dict, user: dict | None) -> None:
    """Меню аватара: всё, что относится к аккаунту, без смены режима."""
    menu = tk.Menu(app, tearoff=0)
    mode = config.get("mode") or MODE_LOCAL

    if mode == MODE_LOCAL:
        menu.add_command(
            label="Локальный режим — без аккаунта",
            state="disabled",
        )
        menu.add_separator()
        menu.add_command(
            label="Войти в онлайн-аккаунт…",
            command=lambda: _login_online(app, config),
        )
        _popup_menu(menu, button)
        return

    if user:
        menu.add_command(label=account_display_name(user), state="disabled")
        email = user.get("email")
        if email and email != account_display_name(user):
            menu.add_command(label=email, state="disabled")
        public_id = user.get("public_id")
        if public_id:
            link = f"{base_url_for(config)}/u/{public_id}/"
            menu.add_command(
                label="Скопировать публичную ссылку",
                command=lambda: (
                    app.clipboard_clear(),
                    app.clipboard_append(link),
                    messagebox.showinfo("Tea Larder", link, parent=app),
                ),
            )
            menu.add_command(
                label=(
                    "Выключить витрину"
                    if user.get("showcase_enabled")
                    else "Включить витрину"
                ),
                command=lambda: _toggle_showcase(app, config, user),
            )
        menu.add_separator()
        menu.add_command(
            label="Настройки аккаунта…",
            command=lambda: SettingsWindow(app, config, user),
        )
        menu.add_command(
            label="Выйти",
            command=lambda: (
                clear_token(base_url_for(config)),
                _restart(app),
            ),
        )
    else:
        menu.add_command(
            label="Войти или создать аккаунт",
            command=lambda: _login_from_menu(app, config),
        )
    _popup_menu(menu, button)


# ---------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------


def run_startup() -> tuple[dict, dict | None, str | None]:
    """Первый запуск, выбор режима и вход. Возвращает config, user, token."""
    from desktop.clipboard import install as install_clipboard

    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("green")

    config = load_config()
    root = None
    token = None
    user = None
    try:
        if not config.get("mode"):
            root = ctk.CTk()
            install_clipboard(root)
            root.withdraw()
            dialog = FirstRunWindow(root)
            selected = dialog.show()
            if not selected:
                raise SystemExit(0)
            config.update(selected)
            save_config(config)

        base_url = base_url_for(config)
        if config.get("mode") == MODE_LOCAL:
            if not ensure_local_server():
                messagebox.showerror(
                    "Tea Larder",
                    "Не удалось запустить локальный сервер.\n\n"
                    "Проверьте, что установлены зависимости и выполнен "
                    "`python manage.py migrate`.",
                )
                raise SystemExit(1)
        client = AuthClient(base_url)
        token = load_token(base_url) if config.get("mode") != MODE_LOCAL else None
        if token:
            try:
                user = client.me(token)
            except AuthError:
                clear_token(base_url)
                token = None

        allow_anonymous = config.get("mode") == MODE_SELF_HOSTED
        if config.get("mode") == MODE_LOCAL:
            user = None
            token = None
        elif user is None:
            if root is None:
                root = ctk.CTk()
                install_clipboard(root)
                root.withdraw()
            dialog = AuthWindow(
                root,
                client,
                allow_skip=allow_anonymous,
                mode=config.get("mode", MODE_LOCAL),
            )
            result = dialog.show()
            if result and result.get("token"):
                token = result["token"]
                user = result["user"]
                save_token(base_url, token)
                config["email"] = (user or {}).get("email")
                save_config(config)
            elif not allow_anonymous:
                raise SystemExit(0)
    finally:
        if root is not None:
            try:
                root.destroy()
            except tk.TclError:
                pass

    apply_base_url(base_url)
    return config, user, token


def open_google(base_url: str) -> None:
    webbrowser.open(f"{base_url}/accounts/google/")
