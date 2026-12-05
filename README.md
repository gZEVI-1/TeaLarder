<p align="center">
  <img src="logos-design/logo-dark.png" alt="Чайная кладовая" width="180">
</p>

<h1 align="center">Чайная кладовая</h1>

<p align="center">
  Личный каталог чая с REST API и десктопными клиентами
</p>

<p align="center">
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+"></a>
  <a href="https://www.djangoproject.com/"><img src="https://img.shields.io/badge/Django-6.1-092E20?style=flat-square&logo=django&logoColor=white" alt="Django 6.1"></a>
  <a href="https://www.django-rest-framework.org/"><img src="https://img.shields.io/badge/DRF-3.18-A30000?style=flat-square" alt="Django REST Framework"></a>
  <a href="docs/LICENSE"><img src="https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square" alt="MIT"></a>
</p>

---

<p align="center">
  <a href="https://github.com/gZEVI-1/TeaLarder">GitHub</a> ·
  <a href="https://boosty.to/gzevi">Boosty</a> ·
  версия <b>1.0.0v2</b>
</p>

## О проекте

**Чайная кладовая** (Tea Larder) — небольшой пет-проект для учёта чайной коллекции. Django-сервер хранит сорта чая и отдаёт их через REST API, Django Admin используется для редактирования, а десктопная таблица повторяет админку: фильтры, сортировку, массовые действия, форму с фото и inline-галереей; карточный клиент — для просмотра каталога.

- [Правила участия](CONTRIBUTING.md)
- [Кодекс поведения](CODE_OF_CONDUCT.md)
- [Политика безопасности](SECURITY.md)

В каталоге есть название, тип, регион и год сбора, место покупки, цена, оценка, описание, основное фото и галерея изображений.

## Возможности

- CRUD через REST API и Django Admin.
- 16 типов чая и 27 регионов произрастания.
- Основное фото и галерея `TeaImage`.
- Пагинация списков, поиск и фильтры в админке.
- Выборки `available`, `unavailable`, `new`, `available_old`.
- Массовые действия в Django Admin и десктопной таблице.
- Импорт каталога из Excel в JSON/fixture.
- Десктопная таблица `desktop/table.py` повторяет админку: все колонки `list_display`, сортировка по заголовкам, фильтры `list_filter` с количеством записей, поиск по `search_fields`, 12 массовых действий, создание/редактирование/удаление, быстрое переключение наличия, замена и очистка фото, inline-галерея. Массовое удаление подтверждается контрольным словом; файлы фото и галереи удаляются вместе с записью.
- Карточный клиент `desktop/showcase.py`: витрина каталога с боковой панелью сортировки (поле, направление, счётчик, сброс) — тот же набор ключей, что в таблице: новые, название, тип, цена, оценка, год, регион, наличие. Пустые значения всегда внизу.
- Веб-витрина (Django Templates + Bootstrap): адаптивный каталог с карточками, боковой панелью сортировки (`?sort=…&dir=…`) и детальной страницей с фото и галереей.
- Нарисованные иконки и «стоковые» сцены чая из `shared/art.py`: одни и те же в таблице, карточном клиенте и на сайте. Сортам без своего фото подставляется сцена по типу чая (чашка, матча, гайвань, блин пуэра, стекло с настоем и т. д.), поэтому витрина не выглядит пустой.
- Общий бренд: логотип из `logos-design` (`shared/brand.py`) в шапке витрины, таблицы и на сайте, эмодзи-глифы `★` / `✓` / `▼` и единый формат цены и оценки (`shared/format.py`): «7,84 ₽» и «★ 9,9» везде одинаковые.

## Аккаунты и режимы 

Проект переходит от одного пользователя к трём режимам: **только локально**, **свой сервер** и **облако**. При первом запуске клиент предлагает выбрать режим, позже выбор меняется в настройках. Появляются аккаунты: вход по e-mail и паролю, Google OAuth, код на почту, TOTP-приложение и резервные коды. В облачном режиме данные разделены по аккаунтам, а веб-витрина открывается по публичной ссылке `/u/<public_id>/` без входа.

Демо-витрина: <https://tea-larder.duckdns.org/u/41b441875f80/>. Вход и кабинет: `/accounts/login/` и `/accounts/`.

Подробности, модель данных и порядок работ — в [docs/new/Accounts.md](docs/new/Accounts.md).

## Релиз 1.0.0v2

Собран в [`Releases/1.0.0v2`](Releases/1.0.0v2):

- `TeaLarder-1.0.0v2.exe` — готовая Windows-программа одним файлом: оба
  desktop-клиента и встроенный Django-сервер, без установки Python.
- `TeaLarder-1.0.0v2-win64.zip` — та же программа portable-папкой
  (`TeaLarder.exe` + `_internal`).
- `RELEASE_NOTES.md` — описание релиза для GitHub.
- `SHA256SUMS.txt` — контрольные суммы Windows-сборок.

Серверная часть ставится из этого репозитория через `Dockerfile` /
`docker-compose.yml` или `requirements.txt`.

Сборка Windows-программы:

```bash
python scripts/build_exe.py
```

`build_exe.py` собирает onefile и onedir через PyInstaller, прогоняет
`--selftest` и обновляет контрольные суммы. В собранном виде данные лежат в
`%LOCALAPPDATA%\TeaLarder`, настройки — в `%APPDATA%\TeaLarder\config.json`.
В exe включён сертификат demo-сервера (`deploy/tealarder-selfsigned.crt`), и
клиент добавляет его к системным CA. Поэтому режим «Онлайн» работает без
`.env` и с настоящим сертификатом сервера (ZeroSSL/Let's Encrypt), и со старым
самоподписанным; кнопка «Войти через Google» появляется в окне входа
онлайн-режима (в локальном режиме аккаунтов нет).

Локальный режим сам запускает `manage.py runserver`; серверный ставится
через Docker или `requirements.txt`. Подробности — в
[docs/new/Releases.md](docs/new/Releases.md).

## Поставки

1. **Локальная** — сервер и база на компьютере, desktop-клиент сам запускает
   `manage.py runserver`; без аккаунта, сайта и синхронизации.
2. **Серверная** — Django + API + БД + медиа, аккаунты и публичная витрина;
   установка через Docker (`docker-compose.yml`) или `requirements.txt`.
3. **Desktop** — `desktop/showcase.py` (карточки) и `desktop/table.py`
   (админ-таблица) с общими модулями и переходом между окнами.

## Стек

`Python` · `Django` · `Django REST Framework` · `SQLite` · `Pillow` · `CustomTkinter` · `requests` · `python-dotenv`

## Запуск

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

# Почта: Gmail SMTP (app password, не обычный пароль)
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_HOST_USER=your-account@gmail.com
EMAIL_HOST_PASSWORD=xxxxxxxxxxxxxxxx
EMAIL_USE_TLS=True
EMAIL_USE_SSL=False
DEFAULT_FROM_EMAIL=Tea Larder <your-account@gmail.com>
```

`EMAIL_HOST_PASSWORD` — 16-символьный пароль приложения Google; без
двухэтапной аутентификации он недоступен. Подробности —
[`docs/Instructions/mail-setup.md`](docs/Instructions/mail-setup.md).

Подготовьте базу и загрузите примеры:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py loaddata Catalog/fixtures/teas.json

# привязать существующие сорта к аккаунту владельца
python manage.py claim_catalog --email you@example.com
```

Демо-аккаунт для примеров и публичной витрины:

```bash
python manage.py make_demo --from you@example.com
```

Запустите сервер:

```bash
python manage.py runserver
```

Тесты API:

```bash
python manage.py test Catalog
```

- Витрина: <http://127.0.0.1:8000/>
- Приложение: <http://127.0.0.1:8000/api/>
- Админка: <http://127.0.0.1:8000/admin/>

Десктопные клиенты:

```bash
python -m desktop.table
python -m desktop
```

> Подробно — в [`docs/Instructions/local-and-deploy.md`](docs/Instructions/local-and-deploy.md):
> локальный запуск всех интерфейсов (витрина, сортировки, админка, API, оба клиента)
> и быстрое обновление развёрнутого сервера.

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

В ответе сорта есть вложенный список `images` (галерея `TeaImage`).
`created_at` доступен для `PATCH` — это используют массовые действия
десктопной админки; `photo` можно заменить через `multipart/form-data`
или очистить, передав `{"photo": null}`.

Чтение доступно без авторизации, запись — через HTTP Basic:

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

## Структура

```text
TeaLarder/
├── Catalog/              # модели, API, админка, миграции, fixture
├── Parser/               # импорт Excel → JSON
├── shared/               # общие модули сайта и клиентов
│   ├── art.py            # иконки и «стоковые» сцены чая (Pillow)
│   ├── brand.py          # логотип и подписи бренда
│   ├── format.py         # формат цены и оценки
│   └── groups.py         # основные группы сортов
├── desktop/              # desktop-клиенты и встроенный сервер
│   ├── app.py            # точка входа TeaLarder.exe
│   ├── showcase.py       # карточный клиент и общий транспорт TeaApi
│   ├── table.py          # таблица каталога: паритет с Django Admin
│   ├── client.py         # режимы, вход и настройки аккаунта
│   ├── clipboard.py      # копирование/вставка в полях
│   ├── runtime.py        # встроенный Django для exe
│   ├── requirements.txt  # зависимости клиентов
│   └── start-desktop.bat # запуск из исходников
├── scripts/              # сборка exe/релизов, ручной тест API
├── docs/                 # инструкции (docs/Instructions), команды Django, лицензия
├── logos-design/         # логотипы
├── media/                # изображения (не в Git)
├── tea_larder/           # настройки и маршруты Django
├── deploy/               # gunicorn.service, nginx-конфиг, env.example, инструкция
├── requirements.txt      # серверные зависимости (pinned)
├── manage.py
└── pyproject.toml
```

### Иконки, логотип и «стоковые» фотографии

`shared/art.py` — единственный источник графики: линейные иконки в сетке 24×24 и
девять сцен чая, нарисованных Pillow. Десктоп-клиенты берут их напрямую, а для
сайта статика выгружается генератором:

```powershell
.venv\Scripts\python.exe Catalog\_gen_stock_photos.py
```

Скрипт обновляет `Catalog/static/catalog/stock/*.jpg`, SVG-спрайт
`Catalog/templates/catalog/_icons.html` и логотип для сайта —
`Catalog/static/catalog/brand/*.png` (шапка/подвал, favicon, apple-touch-icon).
Источник логотипа — `logos-design/logo-light.png`, размеры заданы в
`shared.brand.BRAND_ASSETS`. Править сгенерированные файлы руками не нужно:
после изменений в `shared/art.py` или замены логотипа достаточно повторить
команду.

## Деплой (этап 6)

Серверная конфигурация подготовлена: `ALLOWED_HOSTS`, `STATIC_ROOT`,
CORS/CSRF и security-флаги читаются из `.env`. Готовые файлы — в [deploy/](deploy/README.md):

- [`deploy/gunicorn.service`](deploy/gunicorn.service) — systemd-юнит;
- [`deploy/nginx-tea-larder.conf`](deploy/nginx-tea-larder.conf) — reverse proxy + статика/медиа;
- [`deploy/env.example`](deploy/env.example) — production-переменные;
- [`deploy/README.md`](deploy/README.md) — пошаговая инструкция;
- [`docs/Instructions/local-and-deploy.md`](docs/Instructions/local-and-deploy.md) — обновление уже развёрнутого сервера: `scp`/`rsync`, `collectstatic`, рестарт и проверка.

```bash
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py collectstatic --noinput
```

### Клиенты работают с серверной БД

`desktop/table.py` и `desktop/showcase.py` берут адрес API и учётные данные
из `.env` (или окружения):

```dotenv
TEA_BASE_URL=https://tea-larder.duckdns.org
TEA_API_USER=api
TEA_API_PASSWORD=<пароль из .env сервера>
```

- `TEA_BASE_URL` — адрес сервера (`http://127.0.0.1:8000` для локального);
- проверка TLS идёт по системным CA (certifi) плюс сертификат поставки
  `deploy/tealarder-selfsigned.crt`, поэтому и публичный, и самоподписанный
  сертификат сервера проходят;
- `TEA_CA_BUNDLE` — доп. CA для self-hosted с самоподписанным сертификатом
  (не заменяет системные, а добавляется к ним);
- проверку TLS отключить нельзя: `TEA_VERIFY_SSL` больше не поддерживается,
  для самоподписанного сервера добавьте его CA через `TEA_CA_BUNDLE`.

Запускать клиентов из корня проекта, чтобы относительный путь к сертификату
разрешался корректно:

```bash
python -m desktop.table
python -m desktop
```

## Безопасность (декабрь 2026)

Закрыты замечания из отчёта по безопасности:

- зависимости: Django 6.1.1, DRF 3.18.2, Pillow 13.0.0 (в `requirements.txt`
  зафиксированы точные версии);
- клиент всегда проверяет TLS; `TEA_VERIFY_SSL` удалён, для самоподписанного
  сервера используйте `TEA_CA_BUNDLE`;
- локальный импорт (`/api/import/local/teas/`) требует аутентификации и
  принимается только при прямом loopback-соединении; запросы с
  `X-Forwarded-For` к локальным эндпоинтам отклоняются; при переносе
  «онлайн → локально» клиент сам запросит логин/пароль локального Django,
  если `TEA_API_USER`/`TEA_API_PASSWORD` не заданы;
- вход, 2FA, регистрация и e-mail-коды ограничены DRF-троттлингом и
  счётчиками в кеше; при недоступности кеша защита блокирует вход, а не
  отключается;
- `next` в Google OAuth проверяется по хосту, внешние URL отбрасываются;
- пароль локального Basic-auth хранится в системном keyring, а файлы с
  секретами (`local_auth.json`, `secret.key`, `config.json`) пишутся с
  правами только для владельца; `.env` на сервере держите с `chmod 600`;
- для production включены `SECURE_SSL_REDIRECT`, HSTS, `Secure`-куки и
  явный `SameSite=Lax`; за reverse-proxy задайте `TRUSTED_PROXY_IPS`;
- загрузки ограничены по размеру файла, числу пикселей и числу изображений
  у сорта (`TEA_MAX_IMAGE_BYTES`, `TEA_MAX_IMAGE_PIXELS`,
  `TEA_MAX_GALLERY_IMAGES`);
- TOTP считается по SHA-256. Если 2FA была настроена до обновления,
  добавьте секрет в приложение-аутентификатор заново (резервные коды
  продолжают работать).

Ложные срабатывания сканера: `random` в `shared/art.py` используется для
детерминированной генерации картинок, а `subprocess` — для запуска
локального сервера и сужения ACL; к криптографии и обработке недоверенного
ввода они отношения не имеют.

## Лицензия

MIT — подробности в [docs/LICENSE](docs/LICENSE).
