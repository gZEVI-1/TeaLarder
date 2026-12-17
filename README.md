<p align="center">
  <img src="logos-design/logo-dark.png" alt="Чайная кладовая" width="180">
</p>

<h1 align="center">Чайная кладовая</h1>

<p align="center">
  Личный каталог чая с REST API, веб-витриной и десктопными клиентами
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://www.djangoproject.com/"><img src="https://img.shields.io/badge/Django-6.1.1-092E20?style=flat-square&logo=django&logoColor=white" alt="Django 6.1.1"></a>
  <a href="https://www.django-rest-framework.org/"><img src="https://img.shields.io/badge/DRF-3.18-A30000?style=flat-square" alt="Django REST Framework"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square" alt="MIT"></a>
</p>

<p align="center">
  <a href="https://github.com/gZEVI-1/TeaLarder">GitHub</a> ·
  <a href="https://boosty.to/gzevi">Boosty</a>
</p>

---

## О проекте

**Чайная кладовая** (Tea Larder) — небольшой проект для учёта чайной коллекции.
Django-сервер хранит сорта чая и отдаёт их через REST API; для работы с каталогом
есть Django Admin, веб-витрина и два десктопных клиента — карточки и таблица.

Коллекцию можно вести только на своём компьютере, развернуть на своём сервере или
держать в облаке с аккаунтами и публичной витриной.

Демо-витрина: <https://tea-larder.duckdns.org/u/41b441875f80/>

## Возможности

- Создание, редактирование и удаление сортов через REST API, Django Admin и
  десктопную таблицу.
- Основное фото и галерея изображений: фото можно заменить или очистить, файлы
  удаляются вместе с записью.
- Поиск, фильтры и сортировка на сайте, в админке и в клиентах; пагинация API.
- Готовые выборки: `available`, `unavailable`, `new`, `available_old`.
- Импорт каталога из Excel в JSON/fixture (`Parser/`).
- Веб-витрина: адаптивные карточки, фильтры, сортировка в боковой панели,
  детальная страница сорта.
- Два десктоп-клиента: карточная витрина (`desktop/showcase.py`) и админ-таблица
  (`desktop/table.py`) с общими модулями и переходом между окнами.
- Windows-сборка: установщик с деинсталлятором и portable-zip; внутри оба
  клиента и локальный сервер.
- Аккаунты: вход по e-mail и паролю, Google, код на почту, TOTP-приложение и
  резервные коды; публичная витрина по ссылке `/u/<public_id>/`.

## Режимы работы

| Режим | Где данные | Аккаунт | Витрина |
|---|---|---|---|
| **Локально** | SQLite на этом компьютере | не нужен | нет |
| **Свой сервер** | ваша база на вашем сервере | по желанию | по желанию |
| **Онлайн** | общая база, записи разделены по владельцу | обязателен | публичная ссылка |

При первом запуске клиент предлагает выбрать режим, позже его можно сменить в
настройках. В локальном режиме программа сама поднимает Django на свободном порту
`127.0.0.1`, и данные не покидают компьютер. Аккаунты, вход и публичная витрина —
в [документации](docs/Instructions/accounts.md).

## Быстрый старт

### Из исходников

```bash
git clone https://github.com/gZEVI-1/TeaLarder.git
cd TeaLarder
python -m venv .venv
```

```powershell
# Windows
.venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
source .venv/bin/activate
```

```bash
pip install -e .
```

Создайте `.env` в корне проекта:

```dotenv
SECRET_KEY=django-insecure-change-me
DEBUG=True

DEPLOYMENT_MODE=local
SITE_URL=http://127.0.0.1:8000

TEA_API_USER=admin
TEA_API_PASSWORD=your-password
```

Подготовьте базу и запустите сервер:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py loaddata Catalog/fixtures/teas.json
python manage.py runserver
```

- Витрина — <http://127.0.0.1:8000/>
- API — <http://127.0.0.1:8000/api/>
- Админка — <http://127.0.0.1:8000/admin/>
- Вход и кабинет — <http://127.0.0.1:8000/accounts/login/>

Десктопные клиенты запускаются из корня проекта:

```bash
python -m desktop.showcase  # карточки
python -m desktop.table     # таблица
```

> `python -m desktop` без имени модуля — лаунчер с выбором режима и встроенным
> локальным сервером; для работы с базой из `runserver` запускайте модули напрямую
> и при первом вопросе выбирайте «Локально».

### Готовая программа (Windows)

Скачайте сборку со [страницы релизов](https://github.com/gZEVI-1/TeaLarder/releases):
`TeaLarder-<версия>-setup.exe` — установщик с деинсталлятором, или
`TeaLarder-<версия>-win64.zip` — portable-папка. Внутри — карточки, таблица,
локальный сервер и база, Python не нужен.

- Установщик ставит программу и `_internal`; база, фото, журналы и настройки
  лежат в папке `data` внутри папки установки, а не в `%APPDATA%`/`%LOCALAPPDATA%`.
  При первом запуске данные старой portable-версии переносятся из
  `%LOCALAPPDATA%\TeaLarder`.
- Portable-архив: распакуйте и запустите `TeaLarder.exe`, данные будут в `data`
  рядом с exe.

- `TeaLarder.exe` — последний использованный вид (по умолчанию карточки);
- `TeaLarder.exe --table` — таблица;
- `TeaLarder.exe --showcase` — карточки;
- `TeaLarder.exe --selftest` — проверка сборки без открытия окна.

Файл не подписан, поэтому SmartScreen может предупредить: «Подробнее» →
«Выполнить всё равно».

### Сервер в Docker

```bash
cp .env.example .env
# заполните SECRET_KEY, ALLOWED_HOSTS, SITE_URL
# и выберите DEPLOYMENT_MODE: local, self_hosted или cloud
docker compose up -d --build
docker compose exec tealarder python manage.py createsuperuser
```

База и медиа хранятся в томе `tealarder_data`, HTTPS настраивается на reverse proxy.
Почта для кодов подтверждения и сброса пароля настраивается отдельно — см.
[Почта и OAuth](docs/Instructions/mail-setup.md).

## API

| Метод | URL | Описание |
|---|---|---|
| `GET` | `/api/teas/` | Список сортов |
| `POST` | `/api/teas/` | Создать сорт |
| `GET` | `/api/teas/{id}/` | Сорт по ID |
| `PUT` / `PATCH` | `/api/teas/{id}/` | Изменить сорт |
| `DELETE` | `/api/teas/{id}/` | Удалить сорт |
| `GET` / `POST` | `/api/tea-images/` | Галерея: список (`?tea={id}`) и создание |
| `GET` / `PATCH` / `PUT` / `DELETE` | `/api/tea-images/{id}/` | Изображение галереи |
| `GET` | `/api/teas/available/` | В наличии |
| `GET` | `/api/teas/unavailable/` | Не в наличии |
| `GET` | `/api/teas/new/` | Новые сорта |
| `GET` | `/api/teas/available_old/` | Давно в коллекции |

В локальном и серверном режимах чтение доступно без авторизации; в облаке каталог
виден только после входа. Запись — через токен `Authorization: Token <token>`
(аккаунты), HTTP Basic (локальный режим) или сессию в браузере. В ответе сорта есть
вложенный список `images` (галерея `TeaImage`); `photo` можно заменить через
`multipart/form-data` или очистить, передав `{"photo": null}`.

```bash
curl -u admin:your-password \
  -X POST http://127.0.0.1:8000/api/teas/ \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Да Хун Пао",
    "place_of_purchase": "Чайный дом",
    "tea_type": "oolongNF",
    "price": "12.50",
    "mark": "9.0",
    "year_of_harvest": 2025,
    "place_of_harvest": "Fujian"
  }'
```

Пагинация: `?page=2&page_size=50` (по умолчанию 20, максимум 500).

## Документация

| Раздел | Что внутри |
|---|---|
| [Установка, запуск и обновление](docs/Instructions/local-and-deploy.md) | Все интерфейсы и адреса, локальный запуск клиентов, деплой на сервер, обновление, откат, частые ошибки |
| [Аккаунты и режимы](docs/Instructions/accounts.md) | Регистрация и вход, Google, второй фактор, публичная витрина, доступ к данным, настройка сервера |
| [Десктопные клиенты](docs/Instructions/desktop-clients.md) | Возможности таблицы и карточек, поиск и сортировки, настройки подключения, режимы и аккаунты, TLS |
| [Разработка](docs/Instructions/development.md) | Структура проекта, генерация иконок и логотипа, сборка Windows-программы, тесты |
| [Почта и OAuth](docs/Instructions/mail-setup.md) | Gmail SMTP, домен и DNS, SPF/DKIM, Google OAuth |
| [Команды Django](docs/Instructions/comands.txt) | Шпаргалка: миграции, shell, runserver, проверки |

Участие в разработке, кодекс поведения и политика безопасности — в
[CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) и
[SECURITY.md](SECURITY.md).

## Стек

`Python` · `Django` · `Django REST Framework` · `SQLite` · `Pillow` ·
`CustomTkinter` · `requests` · `python-dotenv`

## Лицензия

MIT — подробности в [LICENSE](LICENSE).
