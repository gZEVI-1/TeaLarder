"""Встроенный локальный сервер для desktop-сборки Tea Larder.

В исходниках клиенты запускают ``manage.py runserver`` отдельным процессом.
В собранной программе отдельного процесса нет: Django поднимается внутри
того же exe на loopback-порту, а GUI общается с ним по тому же REST API.
Так локальный режим работает без установленного Python и без консоли.

Модуль намеренно не импортирует Django на уровне модуля: переменные
окружения (SECRET_KEY, TEA_DB_PATH, TEA_MEDIA_ROOT) должны быть выставлены
до первого импорта настроек.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from shared import paths
from shared.private_files import (
    ensure_private_dir,
    restrict_directory,
    restrict_file,
    write_private_text,
)

LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = 0  # 0 — свободный порт выбирает ОС при каждом запуске
LOCAL_URL = ""
LOCAL_KEYRING_SERVICE = "TeaLarder-local"

LOGGER = logging.getLogger("desktop.runtime")

_server = None
_server_thread: threading.Thread | None = None
_start_lock = threading.Lock()
_django_ready = False


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Каталог с ресурсами: _MEIPASS у PyInstaller, корень проекта в исходниках."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_data_dir() -> Path:
    """Записываемые данные: ``<папка установки>\\data`` у собранной программы.

    Installer создаёт папку рядом с TeaLarder.exe; в исходниках данные
    по-прежнему лежат в ``state/local``. ``TEA_DATA_DIR`` остаётся аварийным
    переопределением для тестов и переноса.
    """
    return paths.data_dir()


def config_dir() -> Path:
    """Каталог config.json — тот же, что использует desktop.client."""
    return paths.config_dir()


def client_mode() -> str | None:
    """Режим из config.json без импорта Tk/Django (нужен до запуска сервера)."""
    try:
        with (config_dir() / "config.json").open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    mode = data.get("mode") if isinstance(data, dict) else None
    return mode if isinstance(mode, str) else None


# Последний открытый вид десктоп-клиента (issue #44) и общий размер окна
# для витрины и таблицы (issue #43). Храним в том же config.json, что
# mode/base_url/email, но читаем без импорта Tk: решение о стартовом окне
# принимается до создания первого окна.
VIEW_SHOWCASE = "showcase"
VIEW_TABLE = "table"
VIEWS = (VIEW_SHOWCASE, VIEW_TABLE)
MIN_WINDOW_SIZE = (300, 240)
MAX_WINDOW_SIZE = (10000, 10000)


def _load_config_file() -> dict:
    """config.json как словарь; битый/отсутствующий файл — пустой словарь."""
    try:
        with (config_dir() / "config.json").open(encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_config_file(config: dict) -> None:
    directory = config_dir()
    ensure_private_dir(directory)
    write_private_text(
        directory / "config.json",
        json.dumps(config, ensure_ascii=False, indent=2),
    )


def save_view_state(
    *,
    view: str | None = None,
    size: tuple[int, int] | None = None,
) -> None:
    """Аккуратно обновляет last_view и/или window_size в config.json.

    Остальные ключи (режим, адрес сервера, e-mail) сохраняются как есть.
    Битые значения игнорируются, а не перезаписываются мусором.
    """
    if view not in VIEWS and size is None:
        return
    config = _load_config_file()
    changed = False
    if view in VIEWS:
        if config.get("last_view") != view:
            config["last_view"] = view
            changed = True
    if isinstance(size, (tuple, list)) and len(size) == 2:
        width, height = size
        if (
            isinstance(width, int)
            and not isinstance(width, bool)
            and isinstance(height, int)
            and not isinstance(height, bool)
            and MIN_WINDOW_SIZE[0] <= width <= MAX_WINDOW_SIZE[0]
            and MIN_WINDOW_SIZE[1] <= height <= MAX_WINDOW_SIZE[1]
        ):
            value = {"width": int(width), "height": int(height)}
            if config.get("window_size") != value:
                config["window_size"] = value
                changed = True
    if not changed:
        return
    try:
        _save_config_file(config)
    except OSError:
        LOGGER.exception("Не удалось сохранить состояние окна в config.json")


def client_last_view() -> str:
    """Последний вид (showcase/table) или showcase для первого запуска."""
    view = _load_config_file().get("last_view")
    return view if view in VIEWS else VIEW_SHOWCASE


def client_window_size() -> tuple[int, int] | None:
    """Сохранённый размер окна (width, height) или None для дефолта."""
    value = _load_config_file().get("window_size")
    if not isinstance(value, dict):
        return None
    width = value.get("width")
    height = value.get("height")
    if (
        isinstance(width, int)
        and not isinstance(width, bool)
        and isinstance(height, int)
        and not isinstance(height, bool)
        and MIN_WINDOW_SIZE[0] <= width <= MAX_WINDOW_SIZE[0]
        and MIN_WINDOW_SIZE[1] <= height <= MAX_WINDOW_SIZE[1]
    ):
        return width, height
    return None


def _ensure_dirs() -> Path:
    data = app_data_dir()
    for name in ("", "media", "logs"):
        ensure_private_dir(data / name)
    restrict_directory(data)
    return data


def _copy_missing(source: Path, target: Path) -> bool:
    if not source.is_file() or target.exists():
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        restrict_file(target)
        return True
    except OSError:
        LOGGER.exception("Не удалось перенести %s", source)
        return False


def _copy_tree_missing(source: Path, target: Path) -> bool:
    if not source.is_dir():
        return False
    copied = False
    for item in source.rglob("*"):
        if not item.is_file():
            continue
        destination = target / item.relative_to(source)
        if _copy_missing(item, destination):
            copied = True
    return copied


def _migrate_legacy_data(data: Path) -> None:
    """Один раз переносит данные старой portable-версии в папку установки."""
    if os.getenv("TEA_DATA_DIR", "").strip():
        # Selftest/перенос: каталог задан явно, чужие данные не трогаем.
        return
    legacy = paths.legacy_data_dir()
    if legacy is None or not legacy.is_dir():
        return
    marker = data / ".migrated-from-appdata"
    if marker.exists():
        return

    copied = False
    for name in ("db.sqlite3", "secret.key", "local_auth.json", "config.json"):
        if _copy_missing(legacy / name, data / name):
            copied = True
    for name in ("media", "logs"):
        if _copy_tree_missing(legacy / name, data / name):
            copied = True

    legacy_config = paths.legacy_config_file()
    if legacy_config is not None:
        if _copy_missing(legacy_config, data / "config.json"):
            copied = True

    write_private_text(marker, "1")
    if copied:
        LOGGER.info("Данные перенесены из %s в %s", legacy, data)


def _read_or_create_secret(data: Path) -> str:
    path = data / "secret.key"
    try:
        value = path.read_text(encoding="utf-8").strip()
        if len(value) >= 32:
            return value
    except OSError:
        pass
    value = secrets.token_urlsafe(64)
    write_private_text(path, value)
    return value


def _local_auth_path(data: Path) -> Path:
    return data / "local_auth.json"


def _keyring_account(username: str) -> str:
    return f"basic:{username}"


def _keyring_get(username: str) -> str | None:
    try:
        import keyring

        return keyring.get_password(LOCAL_KEYRING_SERVICE, _keyring_account(username))
    except Exception:  # noqa: BLE001 — keyring может отсутствовать
        return None


def _keyring_set(username: str, password: str) -> bool:
    try:
        import keyring

        keyring.set_password(
            LOCAL_KEYRING_SERVICE, _keyring_account(username), password
        )
        return True
    except Exception:  # noqa: BLE001
        return False


def _write_local_auth(
    data: Path, username: str, password: str | None = None
) -> None:
    payload = {"username": username}
    if password is not None:
        # Резервный путь, если системный keyring недоступен. Файл пишется
        # с правами 0600/ACL «только владелец».
        payload["password"] = password
    write_private_text(
        _local_auth_path(data),
        json.dumps(payload, ensure_ascii=False, indent=2),
    )


def _load_or_create_local_auth(data: Path) -> tuple[str, str]:
    """Логин/пароль локального API-пользователя (только этот компьютер).

    Пароль хранится в системном keyring. В `local_auth.json` остаётся
    только имя пользователя; старые файлы с открытым паролем мигрируют
    при первом запуске. Если keyring недоступен, используется файл с
    правами только для владельца.
    """
    ensure_private_dir(data)
    path = _local_auth_path(data)
    payload: dict = {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            payload = {}
    except (OSError, ValueError):
        payload = {}

    username = str(payload.get("username") or "").strip() or "local"
    password = _keyring_get(username)

    legacy_password = str(payload.get("password") or "")
    if password is None and legacy_password:
        # Миграция старого открытого файла: переносим пароль в keyring и
        # перезаписываем файл без него.
        password = legacy_password
        if _keyring_set(username, password):
            _write_local_auth(data, username)
        else:
            _write_local_auth(data, username, password)
        return username, password

    if password:
        if "password" in payload:
            _write_local_auth(data, username)
        return username, password

    password = secrets.token_urlsafe(32)
    if _keyring_set(username, password):
        _write_local_auth(data, username)
    else:
        _write_local_auth(data, username, password)
    return username, password


def _set_local_credentials(username: str, password: str) -> None:
    # Клиенты читают их через load_credentials() при импорте desktop_*.
    os.environ["TEA_API_USER"] = username
    os.environ["TEA_API_PASSWORD"] = password


def prepare_environment() -> Path:
    """Готовит каталог данных и переменные окружения до импорта Django."""
    data = _ensure_dirs()
    if is_frozen():
        _migrate_legacy_data(data)
    os.environ.setdefault("SECRET_KEY", _read_or_create_secret(data))
    os.environ.setdefault("DEBUG", "False")
    os.environ.setdefault("ALLOWED_HOSTS", "127.0.0.1,localhost")
    os.environ.setdefault("DEPLOYMENT_MODE", "local")
    os.environ.setdefault("TEA_DB_PATH", str(data / "db.sqlite3"))
    os.environ.setdefault("TEA_MEDIA_ROOT", str(data / "media"))
    os.environ.setdefault("TEA_SERVE_MEDIA", "1")

    # Сертификат поставки больше не навязывается как единственный доверенный:
    # shared.tls добавляет его к системным CA сам, поэтому облачный режим
    # работает и с настоящим сертификатом сервера (ZeroSSL/Let's Encrypt),
    # и со старым самоподписанным у self-hosted.
    configured_ca = os.getenv("TEA_CA_BUNDLE", "").strip()
    if configured_ca and not Path(configured_ca).expanduser().exists():
        os.environ.pop("TEA_CA_BUNDLE", None)

    username, password = _load_or_create_local_auth(data)
    _set_local_credentials(username, password)

    log_path = data / "logs" / "tealarder.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )
    return data


def _local_alive(timeout: float = 1.0) -> bool:
    if not LOCAL_URL:
        return False
    try:
        import requests

        response = requests.get(f"{LOCAL_URL}/api/meta/", timeout=timeout)
        return response.status_code == 200
    except Exception:  # noqa: BLE001 — сервер ещё не поднялся
        return False


def current_local_url(timeout: float = 0.5) -> str:
    """URL живого встроенного сервера или пустая строка."""
    return LOCAL_URL if _local_alive(timeout) else ""


def spawn_client(flag: str) -> tuple[subprocess.Popen, Path]:
    """Запускает второй клиент отдельным процессом со своим сервером.

    Два Tk-корня в одном процессе делят image-кэш и падают, поэтому
    «карточки ↔ таблица» — это новый процесс. Он поднимает собственный
    встроенный сервер, а старый клиент закрывается, когда новый будет готов
    (файл-маркер TEA_SWITCH_READY_FILE).
    """
    ready = app_data_dir() / f".switch-{os.getpid()}-{uuid.uuid4().hex}.ready"
    env = os.environ.copy()
    env["TEA_SWITCH_READY_FILE"] = str(ready)
    proc = subprocess.Popen(
        [sys.executable, flag],
        cwd=str(Path(sys.executable).parent),
        env=env,
    )
    return proc, ready


def signal_switch_ready() -> None:
    """Сообщает старому клиенту, что новое окно уже создано."""
    path = os.getenv("TEA_SWITCH_READY_FILE", "").strip()
    if not path:
        return
    try:
        Path(path).write_text("ready", encoding="utf-8")
    except OSError:
        pass


def _setup_django() -> None:
    global _django_ready
    if _django_ready:
        return
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tea_larder.settings")
    import django

    django.setup()
    _django_ready = True


def _ensure_schema() -> None:
    from django.core.management import call_command

    call_command("migrate", interactive=False, verbosity=0)


def _ensure_local_user() -> None:
    from django.contrib.auth import get_user_model

    username, password = _load_or_create_local_auth(app_data_dir())
    User = get_user_model()
    user = User.objects.filter(username=username).first()
    needs_save = user is None
    if user is None:
        user = User(username=username, email="local@tealarder.local")
        needs_save = True
    if not user.check_password(password):
        user.set_password(password)
        needs_save = True
    for field, value in (("is_staff", True), ("is_superuser", True), ("is_active", True)):
        if getattr(user, field) != value:
            setattr(user, field, value)
            needs_save = True
    if needs_save:
        user.save()
    _set_local_credentials(username, password)


def _build_wsgi():
    """Django + /static/ одним WSGI-приложением; /media/ — маршрут Django."""
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application

    return StaticFilesHandler(get_wsgi_application())


def start_local_server(timeout: float = 30.0) -> bool:
    """Поднимает встроенный сервер на свободном loopback-порту."""
    global _server, _server_thread, LOCAL_URL

    with _start_lock:
        if LOCAL_URL and _local_alive():
            data = app_data_dir()
            username, password = _load_or_create_local_auth(data)
            _set_local_credentials(username, password)
            return True
        if _server is not None and _local_alive():
            data = app_data_dir()
            username, password = _load_or_create_local_auth(data)
            _set_local_credentials(username, password)
            return True

        data = prepare_environment()
        try:
            _setup_django()
            _ensure_schema()
            _ensure_local_user()
            application = _build_wsgi()
        except Exception:  # noqa: BLE001 — показываем ошибку в GUI/логе
            LOGGER.exception("Не удалось подготовить встроенный Django")
            return False

        try:
            from waitress import create_server
        except ImportError:
            LOGGER.exception("Не найден waitress — сборка неполная")
            return False

        try:
            server = create_server(
                application,
                host=LOCAL_HOST,
                port=LOCAL_PORT,
                threads=12,
                ident=None,
                clear_untrusted_proxy_headers=True,
            )
        except OSError:
            LOGGER.exception("Не удалось открыть loopback-порт")
            return False

        LOCAL_URL = f"http://{LOCAL_HOST}:{server.effective_port}"
        os.environ["TEA_BASE_URL"] = LOCAL_URL
        os.environ["SITE_URL"] = LOCAL_URL

        _server = server
        _server_thread = threading.Thread(
            target=server.run,
            name="tealarder-wsgi",
            daemon=True,
        )
        _server_thread.start()

        deadline = time.time() + timeout
        while time.time() < deadline:
            if _local_alive(0.8):
                LOGGER.info("Локальный сервер запущен на %s", LOCAL_URL)
                return True
            if not _server_thread.is_alive():
                LOGGER.error("Поток локального сервера завершился")
                return False
            time.sleep(0.2)
        LOGGER.error("Локальный сервер не ответил за %.1f с", timeout)
        return False


def stop_local_server() -> None:
    global _server, _server_thread
    server, _server = _server, None
    if server is not None:
        try:
            server.close()
        except Exception:  # noqa: BLE001
            pass
    _server_thread = None
