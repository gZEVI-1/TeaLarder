# Локальный запуск и быстрый деплой Tea Larder

Практическая инструкция для рабочей копии `E:\FOLDER\ChS` и сервера на Debian VM
за Synology. Проверено на текущем состоянии проекта (декабрь 2026).

**Содержание**

- [1. Локальный запуск](#1-локальный-запуск)
  - [1.1 Подготовка окружения](#11-подготовка-окружения)
  - [1.2 Сервер разработки](#12-сервер-разработки)
  - [1.3 Все интерфейсы и адреса](#13-все-интерфейсы-и-адреса)
  - [1.4 Десктоп-клиенты](#14-десктоп-клиенты)
  - [1.5 Ассеты, тесты, скриншоты](#15-ассеты-тесты-скриншоты)
  - [1.6 Частые проблемы локально](#16-частые-проблемы-локально)
- [2. Быстрый деплой на сервер](#2-быстрый-деплой-на-сервер)
  - [2.1 Сервер в двух словах](#21-сервер-в-двух-словах)
  - [2.2 Что именно обновляется](#22-что-именно-обновляется)
  - [2.3 Шаг 1: сгенерировать ассеты](#23-шаг-1-сгенерировать-ассеты)
  - [2.4 Шаг 2: скопировать файлы](#24-шаг-2-скопировать-файлы)
  - [2.5 Шаг 3: собрать статику и перезапустить](#25-шаг-3-собрать-статику-и-перезапустить)
  - [2.6 Шаг 4: проверить прод](#26-шаг-4-проверить-прод)
  - [2.7 Вариант «одной командой»: rsync](#27-вариант-одной-командой-rsync)
  - [2.8 Вариант с git](#28-вариант-с-git)
  - [2.9 Обновить клиенты на ПК](#29-обновить-клиенты-на-пк)
  - [2.10 Откат](#210-откат)
  - [2.11 Частые проблемы на проде](#211-частые-проблемы-на-проде)
- [3. Ссылки](#3-ссылки)

---

# 1. Локальный запуск

## 1.1 Подготовка окружения

Если `.venv` уже есть (он есть в рабочей копии) — достаточно проверить:

```powershell
cd E:\FOLDER\ChS
.\.venv\Scripts\python.exe -c "import django, PIL, customtkinter, requests; print(django.get_version())"
```

Чистое окружение с нуля:

```powershell
cd E:\FOLDER\ChS
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .
```

> `pip install -e .` ставит и серверные, и клиентские зависимости
> (Django, DRF, Pillow, `customtkinter`, `requests`).
> `requirements.txt` — только серверный набор, для десктопа его мало.

Файл `.env` в корне должен содержать минимум:

```dotenv
SECRET_KEY=...            # без него Django не стартует
DEBUG=True                # локально True: статика и медиа отдаются Django
TEA_API_USER=api          # учётка прода, для локальной записи НЕ подходит (см. 1.4)
TEA_API_PASSWORD=...
TEA_BASE_URL=https://tea-larder.duckdns.org
```

`ALLOWED_HOSTS` локально не задан — действует умолчание
`127.0.0.1,localhost` из `tea_larder/settings.py`.

`.env` содержит пароли SMTP и Basic-auth, поэтому закройте его от других
учётных записей:

```powershell
icacls .env /inheritance:r /grant:r "$env:USERNAME:F"
```

На Linux — `chmod 600 .env`. Локальный Basic-auth-пароль desktop-сборки
хранится в системном keyring; `local_auth.json`, `secret.key` и `config.json`
пишутся с правами только для владельца. За reverse-proxy добавьте адрес
прокси в `TRUSTED_PROXY_IPS`, иначе IP клиента и лимиты будут считаться по
адресу nginx:

```dotenv
TRUSTED_PROXY_IPS=127.0.0.1
USE_X_FORWARDED_PROTO=True
```

База и пользователи:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py createsuperuser   # если пользователей нет
```

В локальной базе уже есть три суперпользователя: `admin`, `gZEVI`, `gzevi`
(пароли — ваши; сменить: `manage.py changepassword admin`).
В ней 101 сорт и 5 изображений галереи.

## 1.2 Сервер разработки

```powershell
cd E:\FOLDER\ChS
.\.venv\Scripts\python.exe manage.py runserver
```

| Что | Как |
|---|---|
| Адрес | <http://127.0.0.1:8000> |
| Остановить | `Ctrl+C` в окне сервера |
| Другой порт | `runserver 8001` (тогда поменяйте порт везде ниже) |
| Без автоперезагрузки | `runserver --noreload` — правки Python **и шаблонов** применятся только после перезапуска |
| С телефона в LAN | `runserver 0.0.0.0:8000` **и** `ALLOWED_HOSTS=127.0.0.1,localhost,192.168.1.X` в `.env` |

Проверка, что API отвечает и данные на месте:

```powershell
curl.exe -s "http://127.0.0.1:8000/api/teas/?page_size=1"
```

В ответе ожидается `"count": 101`.

## 1.3 Все интерфейсы и адреса

| Интерфейс | Адрес | Примечание |
|---|---|---|
| Витрина | <http://127.0.0.1:8000/> | карточки, нарисованные сцены, панель «Сортировка» слева |
| Сортировка | `/?sort=price,mark&dir=asc,desc` | до трёх критериев: `sort` = `updated_at` («Свежесть»), `price`, `mark`; `dir` = `asc` / `desc`. Наличие — отдельный фильтр-тумблер, тип/регион/год — фильтры |
| Сортировка по умолчанию | `/?sort=updated_at&dir=desc` | «Свежесть»; пустые значения всегда внизу |
| Страница сорта | `/tea/1/` | формат `/tea/<id>/` |
| Django Admin | <http://127.0.0.1:8000/admin/> | любой локальный суперпользователь: `admin`, `gZEVI`, `gzevi` |
| Форма сорта в админке | `/admin/Catalog/tea/1/change/` | все поля + inline-галерея `TeaImage` |
| Browsable API | <http://127.0.0.1:8000/api/> | список роутов `teas`, `tea-images` |
| Вход в browsable API | <http://127.0.0.1:8000/api-auth/login/> | сессионный логин для POST/PATCH из браузера |
| JSON списка | `/api/teas/?page_size=500` | максимум 500 записей за запрос |
| JSON сорта | `/api/teas/1/` | |
| JSON галереи сорта | `/api/tea-images/?tea=1` | |
| Медиа | `/media/tea_photos/...` | при `DEBUG=True` раздаёт Django |

## 1.4 Десктоп-клиенты

Адрес сервера клиент берёт из сохранённого режима (`config.json` в папке
данных: `data` рядом с exe у установленной версии, `%APPDATA%\TeaLarder` в
исходниках), а `.env` задаёт учётные данные и TLS. Если клиент уже настроен на
прод, смените режим в настройках на «Свой сервер» с адресом
`http://127.0.0.1:8000` или удалите `config.json` и выберите режим заново.

```powershell
cd E:\FOLDER\ChS
$env:TEA_API_USER     = "admin"           # локальный суперпользователь
$env:TEA_API_PASSWORD = "<его пароль>"    # без пары клиент работает только на чтение
$env:TEA_VERIFY_SSL   = "False"
$env:TEA_CA_BUNDLE    = ""

.\.venv\Scripts\python.exe -m desktop.table
.\.venv\Scripts\python.exe -m desktop.showcase
```

Особенности:

- `python -m desktop` без имени модуля — лаунчер: он предлагает выбрать режим и в
  локальном режиме поднимает собственный сервер с данными в `state/local`, а не
  подключается к `runserver`; для работы с базой из `runserver` запускайте
  `desktop.table` или `desktop.showcase` напрямую;
- `TEA_BASE_URL` из `.env` — значение по умолчанию; сохранённый в `config.json`
  режим важнее;
- локальный `.env` содержит `TEA_API_USER=api`, но пользователя `api` в локальной
  базе нет — с этой парой сервер ответит **401**; для записи нужен локальный логин;
- при переносе «онлайн → локально» приложение само проверит пару и, если
  `TEA_API_USER`/`TEA_API_PASSWORD` не заданы или не подходят, покажет окно
  ввода логина/пароля локального Django. Пароль не сохраняется на диск;
- без логина/пароля (`session.auth is None`) клиенты открываются в режиме
  «только просмотр»: в таблице это статус в футере и погасшие кнопки;
- успешное подключение видно по футеру таблицы: «Сервер доступен · 101 чай»;
- `TEA_CA_BUNDLE` нужен только для self-hosted с самоподписанным сертификатом:
  клиент добавляет его к системным CA, поэтому публичный сертификат сервера
  проверяется и без этой строки.

## 1.5 Ассеты, тесты, скриншоты

```powershell
# перегенерировать стоковые сцены и SVG-спрайт иконок после правок shared/art.py
.\.venv\Scripts\python.exe Catalog\_gen_stock_photos.py

# тесты (временная БД, локальные данные не трогаются)
.\.venv\Scripts\python.exe manage.py test Catalog

# проверки перед коммитом
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

Генератор пишет 9 JPEG в `Catalog/static/catalog/stock/`,
`Catalog/templates/catalog/_icons.html` и три PNG логотипа в
`Catalog/static/catalog/brand/` (шапка, favicon, apple-touch-icon). Локально при
`DEBUG=True` они отдаются сразу, на проде — только после `collectstatic`.

Скриншоты интерфейсов (если нужен headless Edge):

```powershell
.\.venv\Scripts\python.exe state/preview_shots.py site       # витрина, сортировка, деталь
.\.venv\Scripts\python.exe state/preview_shots.py showcase   # карточный клиент
.\.venv\Scripts\python.exe state/preview_shots.py table      # таблица
```

Файлы кладутся в `state/previews/` (каталог `state/` в `.gitignore`).

## 1.6 Частые проблемы локально

| Симптом | Причина и решение |
|---|---|
| `400 DisallowedHost` | открыли не по `127.0.0.1`/`localhost` — добавьте хост в `ALLOWED_HOSTS` в `.env` |
| `401` или «только просмотр» в десктопе | нет валидной пары `TEA_API_USER`/`TEA_API_PASSWORD` для этого сервера |
| Фото сортов нарисованные | так и задумано: у сорта нет своего снимка, подставляется сцена по типу чая |
| Порт 8000 занят | `runserver 8001` + `TEA_BASE_URL=http://127.0.0.1:8001` |
| Правки шаблона не видны | перезапустите `runserver` (при `--noreload` кэш шаблонов живёт до перезапуска) |
| `ModuleNotFoundError: shared.art` | запускаете не из корня проекта или потеряли пакет `shared/` |

---

# 2. Быстрый деплой на сервер

## 2.1 Сервер в двух словах

| Параметр | Значение |
|---|---|
| Вход | `ssh debian` (ProxyJump через NAS) или `ssh gzevi@192.168.1.215` из LAN |
| Проект | `/home/gzevi/tealarder` — **не git-клон**, скопирован `scp` |
| Python | `/home/gzevi/tealarder/.venv` (Python 3.13.5) |
| Приложение | systemd-юнит `tealarder` → gunicorn `127.0.0.1:8000`, 3 воркера |
| Веб | nginx `:80` на VM; TLS и внешний вход — reverse proxy Synology |
| Внешний IP | `80.234.105.59` (DDNS `tea-larder.duckdns.org` указывает на него) |
| Снаружи | <https://tea-larder.duckdns.org/> (сертификат ZeroSSL, до 03.06.2027) |
| В LAN | <http://192.168.1.215/> |
| Данные | SQLite `db.sqlite3`, 101 сорт, 5 картинок галереи |

Разовая настройка сервера (пакеты, venv, `.env`, БД, systemd, nginx, firewall)
здесь не описана: она зависит от площадки. Шаблон production-переменных —
[`.env.example`](../../.env.example), контейнерный вариант — [`Dockerfile`](../../Dockerfile)
и [`docker-compose.yml`](../../docker-compose.yml). Ниже — обновление уже
развёрнутого сервера.

Чек-лист быстрого обновления:

1. сгенерировать ассеты локально;
2. скопировать изменённые файлы (`scp` или `rsync`);
3. на сервере: `check` → `migrate` → `collectstatic` → `restart`;
4. проверить `curl`-ом витрину и статику;
5. обновить десктоп-клиенты на ПК (пакеты `shared/` и `desktop/` вместе).

## 2.2 Что именно обновляется

Файлы текущей поставки (сортировка сбоку, иконки, стоковые сцены):

```text
shared/art.py                               НОВЫЙ — иконки и сцены (Pillow)
shared/brand.py                             НОВЫЙ — логотип и подписи бренда
shared/format.py                            НОВЫЙ — общий формат цены и оценки
desktop/showcase.py                         логотип, сортировка, иконки, сцены
desktop/table.py                            логотип, глифы ★/✓, миниатюры, фильтры
Catalog/views.py                            сортировка витрины
Catalog/tests.py                            тесты сортировки, графики, бренда
Catalog/templatetags/__init__.py            НОВЫЙ пакет
Catalog/templatetags/tea_tags.py            НОВЫЙ: stock_photo, stock_alt, plural, money, mark
Catalog/_gen_stock_photos.py                НОВЫЙ генератор статики (сцены, спрайт, лого)
Catalog/templates/catalog/base.html         дизайн, логотип, favicon, SVG-спрайт, CSS
Catalog/templates/catalog/index.html        боковая сортировка, глиф оценки
Catalog/templates/catalog/tea_detail.html   иконки и плитки фактов
Catalog/templates/catalog/_icons.html       НОВЫЙ (генерируется)
Catalog/static/catalog/stock/*.jpg          НОВЫЕ 9 файлов (генерируются)
Catalog/static/catalog/brand/*.png          НОВЫЕ 3 файла (генерируются)
README.md
```

Миграций нет, зависимости не менялись: `Pillow` уже в `requirements.txt`.

## 2.3 Шаг 1: сгенерировать ассеты

Выполняется на ПК, из корня рабочей копии:

```powershell
cd E:\FOLDER\ChS
.\.venv\Scripts\python.exe Catalog\_gen_stock_photos.py
```

Ожидаемый вывод — 9 строк `stock: Catalog\static\catalog\stock\*.jpg`, строка
`icons: Catalog\templates\catalog\_icons.html` и три строки
`brand: Catalog\static\catalog\brand\*.png` (логотип, favicon, apple-touch-icon).

## 2.4 Шаг 2: скопировать файлы

PowerShell, OpenSSH в Windows уже есть:

```powershell
cd E:\FOLDER\ChS
$dst = "gzevi@debian:/home/gzevi/tealarder"

# новые каталоги на сервере
ssh debian "mkdir -p /home/gzevi/tealarder/Catalog/templatetags /home/gzevi/tealarder/Catalog/static/catalog/stock /home/gzevi/tealarder/Catalog/static/catalog/brand"

# общие модули: shared/ импортируют Django-шаблоны, тесты и генератор
scp -r shared README.md $dst/

# приложение
scp Catalog/views.py Catalog/tests.py Catalog/_gen_stock_photos.py $dst/Catalog/
scp Catalog/templatetags/__init__.py Catalog/templatetags/tea_tags.py $dst/Catalog/templatetags/

# шаблоны
scp Catalog/templates/catalog/base.html Catalog/templates/catalog/index.html `
    Catalog/templates/catalog/tea_detail.html Catalog/templates/catalog/_icons.html `
    $dst/Catalog/templates/catalog/

# стоковые сцены и логотип
scp Catalog/static/catalog/stock/*.jpg $dst/Catalog/static/catalog/stock/
scp Catalog/static/catalog/brand/*.png $dst/Catalog/static/catalog/brand/
```

Команды идемпотентны: повторный запуск просто перезапишет изменённое.
`.env`, `db.sqlite3` и `media/` не копируются — они живут на сервере.

## 2.5 Шаг 3: собрать статику и перезапустить

Одной командой с ПК (`-t` нужен, если `sudo` спрашивает пароль):

```powershell
ssh -t debian "cd /home/gzevi/tealarder && .venv/bin/python manage.py check && .venv/bin/python manage.py migrate && .venv/bin/python manage.py collectstatic --noinput && sudo systemctl restart tealarder && sudo systemctl status tealarder --no-pager | head -12"
```

Почему каждый шаг:

- `check` — быстрая проверка конфигурации; падает — дальше не идём;
- `migrate` — новых миграций нет, но безопасно и дешево;
- `collectstatic` — **обязателен**: nginx отдаёт `/static/` из `staticfiles/`,
  без него новые JPEG и спрайт вернут 404;
- `restart` — при `DEBUG=False` шаблоны кэшируются, без перезапуска правки
  вёрстки не появятся.

То же самое вручную на сервере:

```bash
ssh debian
cd /home/gzevi/tealarder
.venv/bin/python manage.py check
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart tealarder
sudo systemctl status tealarder --no-pager
```

## 2.6 Шаг 4: проверить прод

С сервера:

```bash
curl -sI http://127.0.0.1/ | head -3
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1/static/catalog/stock/green.jpg
curl -s "http://127.0.0.1/?sort=price&dir=desc" | grep -c "sort-item is-active"
```

Ожидается: `200`, `200` и `1`.

С ПК (сертификат публичного УЦ, `-k` больше не нужен):

```powershell
curl.exe -s -o NUL -w "%{http_code}`n" https://tea-larder.duckdns.org/
curl.exe -s -o NUL -w "%{http_code}`n" https://tea-larder.duckdns.org/static/catalog/stock/green.jpg
```

Открыть глазами <https://tea-larder.duckdns.org/>: слева панель «Сортировка»,
у сортов без фото — нарисованные сцены, в футере нет ошибок.

## 2.7 Вариант «одной командой»: rsync

Быстрее, не нужно перечислять файлы. **Обязательно** исключить серверные данные,
иначе затрёте `.env`, базу и медиа:

```bash
cd /e/FOLDER/ChS
rsync -avz --delete \
  --exclude '.git/' --exclude '.venv/' --exclude '__pycache__/' \
  --exclude '.env' --exclude 'db.sqlite3' --exclude '/media/' \
  --exclude '/staticfiles/' --exclude '/state/' \
  ./ debian:/home/gzevi/tealarder/
```

Дальше — [2.5](#25-шаг-3-собрать-статику-и-перезапустить).
Если на сервере нет rsync: `ssh debian "sudo apt install -y rsync"`.

## 2.8 Вариант с git

Сервер сейчас не клон репозитория. Если нужна история версий — один раз
превратить каталог в клон, сохранив данные:

```powershell
# на ПК
git add shared desktop Catalog README.md
git commit -m "Боковая сортировка, иконки и стоковые сцены чая"
git push
```

```bash
# на сервере; .env, db.sqlite3, media/ и .venv/ остаются на месте
cd /home/gzevi/tealarder
git init
git remote add origin https://github.com/gZEVI-1/TeaLarder.git
git fetch origin
git checkout -f -B main origin/main
```

Дальше обновление = `git pull` + [2.5](#25-шаг-3-собрать-статику-и-перезапустить).

## 2.9 Обновить клиенты на ПК

Десктоп-клиенты на ПК работают с прод-сервером (так в `.env`), но сортировку,
иконки, логотип и сцены рисуют локально. Копировать нужно **оба пакета
вместе**:

```text
shared/
desktop/
```

Если обновить только `desktop/`, приложение упадёт с
`ModuleNotFoundError: No module named 'shared'` (или `shared.art`/`shared.format`).

## 2.9.1 Аккаунты, режимы и публичная витрина

Дополнительно к предыдущим шагам копируются:

```text
desktop/client.py                             общий клиент режимов и аккаунта
Catalog/auth.py auth_api.py auth_urls.py       API аутентификации и токены
Catalog/auth_pages.py auth_forms.py            веб-вход, кабинет, 2FA
Catalog/demo_anonymize.py                      обезличивание демо
Catalog/management/commands/                   claim_catalog, make_demo
Catalog/migrations/0013_*.py 0014_*.py         профили, владелец, коды, токены
Catalog/templates/accounts/*.html              вход, регистрация, кабинет, 2FA
Catalog/templates/catalog/landing.html         лендинг облачного режима
Catalog/models.py admin.py serializers.py views.py
tea_larder/settings.py urls.py
desktop/
```

Порядок:

```bash
cd /home/gzevi/tealarder
.venv/bin/python manage.py check
.venv/bin/python manage.py migrate
# один раз: привязать существующие 101 сорт к владельцу
.venv/bin/python manage.py claim_catalog --email sergorbachev27@gmail.com --no-input
# по желанию: демо-аккаунт с обезличенными магазинами
.venv/bin/python manage.py make_demo --from sergorbachev27@gmail.com
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart tealarder
```

В серверном `.env`:

```dotenv
DEPLOYMENT_MODE=cloud          # local / self_hosted / cloud
SITE_URL=https://tea-larder.duckdns.org
REGISTRATION_OPEN=True
DEFAULT_FROM_EMAIL=Tea Larder <no-reply@tea-larder.duckdns.org>
EMAIL_HOST=...                 # без него письма идут в консоль gunicorn
EMAIL_HOST_USER=...
EMAIL_HOST_PASSWORD=...
GOOGLE_CLIENT_ID=...           # без ключей кнопка Google скрыта
GOOGLE_CLIENT_SECRET=...
```

После `DEPLOYMENT_MODE=cloud` главная `/` показывает лендинг, а каталог
открывается только после входа; публичные страницы — `/u/<public_id>/…`.
Проверка:

```bash
curl -I https://tea-larder.duckdns.org/
curl -I https://tea-larder.duckdns.org/u/<public_id>/
```

## 2.10 Откат

Бэкап перед выкладкой (30 секунд):

```bash
ssh debian "cp -a /home/gzevi/tealarder /home/gzevi/tealarder.bak.$(date +%F-%H%M)"
```

Откат:

```bash
cd /home/gzevi/tealarder
mv . ../tealarder.broken
mv ../tealarder.bak.YYYY-MM-DD-HHMM .
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart tealarder
```

## 2.11 Частые проблемы на проде

| Симптом | Причина и решение |
|---|---|
| `502 Bad Gateway` | gunicorn не поднялся: `journalctl -u tealarder -n 50 --no-pager` |
| `403` на `/static/` или `/media/` | права на путь: `chmod o+x /home/gzevi`, каталоги `755` |
| `400 DisallowedHost` | добавьте домен в `ALLOWED_HOSTS` серверного `.env`, перезапустите сервис |
| Старая вёрстка после деплоя | не перезапустили `tealarder` (кэш шаблонов при `DEBUG=False`) |
| `404` на картинки сортов | забыли `collectstatic` |
| `ModuleNotFoundError: shared` | скопировали только `desktop/` без `shared/` |
| Предупреждение сертификата в браузере | проверьте срок сертификата: `curl -sI https://tea-larder.duckdns.org/`; сейчас используется ZeroSSL |
| Клиент пишет «Сервер недоступен», а сайт открывается | смена IP/сертификата: убедитесь, что DDNS `tea-larder.duckdns.org` указывает на `80.234.105.59`, и обновите сборку клиента (`1.0.0v3` и новее доверяет системным CA) |

---

# 3. Ссылки

- [`README.md`](../../README.md) — обзор проекта, быстрый старт, стек, API.
- [`accounts.md`](accounts.md) — режимы, регистрация и вход, 2FA, публичная
  витрина, настройка аккаунтов на сервере.
- [`desktop-clients.md`](desktop-clients.md) — клиенты: возможности, настройки
  подключения, режимы и аккаунты.
- [`development.md`](development.md) — структура проекта, графика, сборка exe.
- [`.env.example`](../../.env.example) — шаблон production-`.env`.
- [`Dockerfile`](../../Dockerfile) и [`docker-compose.yml`](../../docker-compose.yml) —
  серверный контейнер.
- [`Catalog/_gen_stock_photos.py`](../../Catalog/_gen_stock_photos.py) — генератор
  стоковых сцен и SVG-спрайта иконок.
- [`docs/Instructions/comands.txt`](comands.txt) — шпаргалка по командам Django.
