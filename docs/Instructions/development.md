# Разработка и сборка

Заметки для тех, кто меняет код «Чайной кладовой»: структура проекта, генерация
графики, сборка Windows-программы и проверки. Пользовательские инструкции —
в [README](../../README.md) и [руководстве по установке](local-and-deploy.md).

**Содержание**

- [1. Структура проекта](#1-структура-проекта)
- [2. Окружение](#2-окружение)
- [3. Графика и статика](#3-графика-и-статика)
- [4. Сборка Windows-программы](#4-сборка-windows-программы)
- [5. Релизные архивы](#5-релизные-архивы)
- [6. Тесты и проверки](#6-тесты-и-проверки)

---

## 1. Структура проекта

```text
TeaLarder/
├── Catalog/                  # приложение каталога
│   ├── models.py             # Tea, TeaImage, Profile, EmailCode, ApiToken
│   ├── views.py              # витрина, фильтры и сортировка, REST API
│   ├── auth.py               # токены и Basic для API
│   ├── auth_api.py           # регистрация, вход, 2FA, Google
│   ├── auth_pages.py         # веб-вход, кабинет, публичные страницы
│   ├── admin.py              # Django Admin и массовые действия
│   ├── serializers.py
│   ├── tests*.py             # тесты API, аккаунтов, изоляции, витрины
│   ├── management/commands/  # claim_catalog, make_demo
│   ├── migrations/
│   ├── fixtures/teas.json    # пример каталога
│   ├── templates/catalog/    # шаблоны витрины (Bootstrap)
│   ├── templates/accounts/   # вход, регистрация, кабинет, 2FA
│   ├── static/catalog/       # сгенерированные stock/, types/, brand/
│   └── _gen_stock_photos.py  # генератор статики
├── Parser/                   # импорт Excel → JSON/fixture
├── shared/                   # общий код сайта и клиентов
│   ├── art.py                # иконки и сцены чая (Pillow)
│   ├── brand.py              # логотип и подписи бренда
│   ├── format.py             # формат цены и оценки
│   ├── groups.py             # основные группы сортов
│   └── tls.py                # проверка TLS в клиентах
├── desktop/                  # десктопные клиенты
│   ├── app.py                # лаунчер и точка входа TeaLarder.exe
│   ├── runner.py             # запуск видов и переключение витрина ↔ таблица
│   ├── showcase.py           # карточки и транспорт TeaApi
│   ├── table.py              # админ-таблица
│   ├── client.py             # режимы, вход, меню аккаунта
│   ├── clipboard.py          # копирование и вставка в полях
│   ├── runtime.py            # встроенный Django для локального режима
│   ├── __main__.py           # python -m desktop
│   └── start-desktop.bat
├── scripts/                  # build_exe.py, build_release.py
├── docs/Instructions/        # пользовательские инструкции
├── logos-design/             # исходные логотипы
├── media/                    # загруженные изображения (не в Git)
├── tea_larder/               # настройки и маршруты Django
├── deploy/                   # сертификат поставки и локальные файлы деплоя
├── Dockerfile
├── docker-compose.yml
├── requirements.txt          # серверные зависимости (pinned)
├── pyproject.toml            # пакет, версия, зависимости
├── VERSION                   # метка сборки
└── manage.py
```

## 2. Окружение

```powershell
# Windows
python -m venv .venv
.venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
python -m venv .venv
source .venv/bin/activate
```

```bash
pip install -e .
```

`pip install -e .` ставит и серверные, и клиентские зависимости (Django, DRF,
Pillow, `customtkinter`, `requests`). `requirements.txt` — только серверный
набор, для десктопа его мало.

Для сборки exe дополнительно нужны `pyinstaller` и `waitress`; скрипт сборки сам
добавляет `.tools/site` в `PYTHONPATH`, если PyInstaller установлен туда.

## 3. Графика и статика

`shared/art.py` — единственный источник графики: линейные иконки в сетке 24×24 и
девять сцен чая, нарисованных Pillow. Десктоп-клиенты берут их напрямую, а для
сайта статика выгружается генератором:

```powershell
.venv\Scripts\python.exe Catalog\_gen_stock_photos.py
```

Генератор обновляет:

- `Catalog/static/catalog/stock/*.jpg` — сцены для сортов без своего фото;
- `Catalog/static/catalog/types/*.jpg` — квадратные фото групп на странице
  «Каталог»: снимки из `logos-design/сорта`, а для групп без снимка — сцена
  из `shared/art.py`; `all.jpg` — мозаика 2×2 для карточки «Все сорта»;
- `Catalog/templates/catalog/_icons.html` — SVG-спрайт иконок;
- `Catalog/static/catalog/brand/*.png` — логотип для шапки, favicon и
  apple-touch-icon.

Источник логотипа — `logos-design/logo-light.png`; нужные размеры заданы в
`shared.brand.BRAND_ASSETS`. Фотографии групп берутся из `logos-design/сорта`
(белый, зелёный, матча, улун, красный, хэй ча, шу пуэр, шен пуэр) и вписываются
в квадрат 800×800; если снимка нет, рисуется сцена из `shared/art.py`.
Скрипт идемпотентен: править сгенерированные файлы
руками не нужно — после изменений в `shared/art.py` или замены логотипа
достаточно повторить команду. Локально при `DEBUG=True` статика отдаётся сразу,
на сервере — только после `collectstatic`.

Отдельный плейсхолдер для витрины (`Catalog/static/catalog/placeholder.png`)
пересобирается так:

```powershell
.venv\Scripts\python.exe Catalog\_gen_placeholder.py
```

## 4. Сборка Windows-программы

```powershell
.venv\Scripts\python.exe scripts\build_exe.py --skip-onefile
.venv\Scripts\python.exe scripts\build_installer.py
```

Скрипт читает версию из `VERSION`, собирает иконку и `version_info.txt`, выполняет
`collectstatic`, запускает PyInstaller в режиме onedir, прогоняет `--selftest`
и обновляет контрольные суммы. Установщик собирается Inno Setup (скрипт
`packaging/inno/tealarder.iss`).

Результат — в `Releases/<VERSION>/`:

| Файл | Что это |
|---|---|
| `TeaLarder-<VERSION>-win64.zip` | Portable-папка `TeaLarder` с `TeaLarder.exe` и `_internal` |
| `TeaLarder-<VERSION>-setup.exe` | Установщик с деинсталлятором; данные в `data` рядом с exe |
| `RELEASE_NOTES.md` | Описание релиза для GitHub |
| `SHA256SUMS.txt` | Контрольные суммы артефактов |

Ключи `build_exe.py`: `--skip-onefile` — только onedir, `--skip-tests` — без
`--selftest`. `build_installer.py` требует Inno Setup (`ISCC.exe`; путь можно
задать переменной `INNO_SETUP_ISCC`).

В собранном виде:

- база, медиа, логи и `config.json` — папка `data` рядом с `TeaLarder.exe`
  (у установщика — в папке установки, не в `%LOCALAPPDATA%`/`%APPDATA%`);
- у лаунчера `python -m desktop` в исходниках — `state/local/`;
- в сборку включается сертификат demo-сервера
  `deploy/tealarder-selfsigned.crt`; клиенты доверяют системным CA плюс этому
  сертификату, поэтому работают и с публичным, и с самоподписанным.

## 5. Релизные архивы

```powershell
.venv\Scripts\python.exe scripts\build_release.py
```

Скрипт собирает в `releases/<VERSION>/` архивы исходников, серверной части и
десктопа, копирует `Dockerfile` и `docker-compose.yml`, считает контрольные
суммы. Исключаются `.env`, `db.sqlite3`, `media/`, `staticfiles/`, `state/`,
`docs/new`, `docs/old` и собранные релизы.

## 6. Тесты и проверки

```powershell
# тесты (временная БД, локальные данные не трогаются)
.venv\Scripts\python.exe manage.py test Catalog

# проверки перед коммитом
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Проверка живого API без браузера:

```powershell
curl.exe -s "http://127.0.0.1:8000/api/teas/?page_size=1"
```

Скриншоты интерфейсов (headless Edge):

```powershell
.venv\Scripts\python.exe state\preview_shots.py site       # витрина
.venv\Scripts\python.exe state\preview_shots.py showcase   # карточки
.venv\Scripts\python.exe state\preview_shots.py table      # таблица
```

Файлы кладутся в `state/previews/`; каталог `state/` в `.gitignore`.
