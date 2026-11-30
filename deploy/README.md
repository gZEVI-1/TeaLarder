# Деплой Tea Larder на Debian (этап 6)

Подготовлено для сервера:

| Параметр | Значение |
|---|---|
| Хост | `debian` → `192.168.1.215` (доступ через `ssh debian`, ProxyJump `nas`) |
| ОС | Debian GNU/Linux 13 (trixie), x86_64 |
| Python | 3.13.5 (`/usr/bin/python3`) |
| Пользователь | `gzevi` (в группе `sudo`) |
| Каталог проекта | `/home/gzevi/tealarder` |
| Gunicorn | `127.0.0.1:8000` |
| Nginx | `:80` (catch-all; TLS терминирует Synology) |

> Сервер находится в локальной сети за NAS (`178.45.44.17:8443` — это SSH-прыжок,
> не веб-порт). Для доступа из интернета понадобится проброс порта 80/443
> на `192.168.1.215` на роутере/NAS. Пока достаточно LAN-адреса.

> Если Debian работает виртуальной машиной в Synology VMM — сначала
> прочитайте [synology.md](synology.md): сеть VM, reverse proxy, DDNS,
> сертификат и firewall.

---

## 0. Что установить (сейчас не установлено)

> На текущей VM пакеты уже установлены (nginx, Docker, ufw, `python3-venv`,
> `pip3`, `sqlite3`) — этот раздел нужен для чистого сервера.

На чистом Debian есть `python3` и `git`, но **нет** `python3-venv`, `pip`,
`nginx`, `sqlite3`, `ufw`. Установка требует пароля sudo, поэтому выполните сами:

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip nginx sqlite3 ufw git
```

Опционально:

```bash
# PostgreSQL вместо SQLite (план этапа 6; можно отложить)
sudo apt install -y postgresql postgresql-contrib libpq-dev

# HTTPS-сертификат Let's Encrypt (только при наличии домена)
sudo apt install -y certbot python3-certbot-nginx

# Сборка Pillow из исходников (обычно не нужна: есть wheels)
sudo apt install -y build-essential python3-dev libjpeg-dev zlib1g-dev libwebp-dev
```

После установки проверить:

```bash
python3 -m venv --help >/dev/null && echo venv-ok
nginx -v
```

---

## 1. Код на сервере

Вариант А — из Git (сначала закоммитить и запушить изменения с ПК):

```bash
git clone https://github.com/gZEVI-1/TeaLarder.git /home/gzevi/tealarder
```

Вариант Б — скопировать текущее рабочее дерево с ПК (Windows, OpenSSH):

```powershell
scp -r E:\FOLDER\ChS gzevi@debian:/home/gzevi/tealarder
```

> `scp` не умеет исключать папки; `.venv`, `media`, `db.sqlite3` лучше не тащить.
> Удобнее `git push` → `git clone`, либо `rsync` через WSL/Git Bash.

---

## 2. Виртуальное окружение и зависимости

```bash
cd /home/gzevi/tealarder
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

Проверка: `.venv/bin/python -c "import django; print(django.get_version())"`

---

## 3. Переменные окружения

```bash
cp deploy/env.example .env
nano .env
```

Обязательно задать:

- `SECRET_KEY` — сгенерировать: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"`
- `DEBUG=False`
- `ALLOWED_HOSTS=192.168.1.215,localhost,127.0.0.1`
- `TEA_API_USER` / `TEA_API_PASSWORD` — для десктопных клиентов.

---

## 4. База и статика

```bash
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
# опционально, demo-данные:
.venv/bin/python manage.py loaddata Catalog/fixtures/teas.json

.venv/bin/python manage.py collectstatic --noinput
```

`STATIC_ROOT = BASE_DIR / "staticfiles"` уже настроен в `tea_larder/settings.py`.

Проверка конфигурации:

```bash
.venv/bin/python manage.py check --deploy
```

Предупреждения `W004/W008/W012/W016` ожидаемы, пока сайт работает по HTTP
без HSTS/HTTPS. Для LAN это нормально.

---

## 5. Gunicorn (systemd)

```bash
sudo cp deploy/gunicorn.service /etc/systemd/system/tealarder.service
sudo systemctl daemon-reload
sudo systemctl enable --now tealarder
systemctl status tealarder --no-pager
curl -s http://127.0.0.1:8000/ | head
```

Если в юните другой путь/пользователь — поправить `User`, `WorkingDirectory`,
`EnvironmentFile`, `ExecStart`.

Логи: `journalctl -u tealarder -f`.

---

## 6. Nginx

```bash
sudo cp deploy/nginx-tea-larder.conf /etc/nginx/sites-available/tealarder
sudo ln -sf /etc/nginx/sites-available/tealarder /etc/nginx/sites-enabled/tealarder
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

Проверка:

```bash
curl -s -H "Host: 192.168.1.215" http://127.0.0.1/ | head
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1/static/admin/css/base.css
```

---

## 7. Firewall

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

> Порт SSH у `debian` — 22 (доступ через `nas`). Не забудьте `OpenSSH`,
> иначе можно потерять доступ.

---

## 8. Проверка после запуска

- <http://192.168.1.215/> — витрина (каталог карточек).
- <http://192.168.1.215/admin/> — Django Admin.
- <http://192.168.1.215/api/teas/> — API.
- Десктопные клиенты на ПК: задать `TEA_BASE_URL=http://192.168.1.215`
  (переменная окружения или `.env` в корне проекта) — код менять не нужно.

---

## 9. Обновление версии

```bash
cd /home/gzevi/tealarder
# Сервер — не git-копия: обновляем scp/rsync с ПК.
# git pull работает только если сервер клонирован из репозитория.
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
sudo systemctl restart tealarder
```

---

## 10. Что осталось за рамками этого шага

- PostgreSQL: переход с SQLite (этап 6, отдельное решение).
- HTTPS: certbot + домен + `SECURE_SSL_REDIRECT`/`SECURE_COOKIES`.
- Docker-образ и `docker-compose` — этап 7 (`docs/new/Releases.md`).
- Роли `viewer`/`admin`/`superuser` и защита API по правам — этап 7.
- Проброс портов на NAS для внешнего доступа.

---

## 11. Фактическое состояние (2026-12-01)

Развёрнуто на `debian` (`/home/gzevi/tealarder`):

- gunicorn (`tealarder.service`) — 3 воркера, `127.0.0.1:8000`;
- nginx — сайт `tealarder`, статика и медиа раздаются напрямую;
- БД: 101 сорт, 5 изображений галереи;
- `collectstatic` — 158 файлов;
- внешний вход: <https://tea-larder.duckdns.org/> (reverse proxy Synology).

Сделано при доработке:

- `chmod o+x /home/gzevi` — иначе nginx (`www-data`) не мог пройти в каталог
  и статика/медиа отдавали **403**; каталоги `media` приведены к `755`.
- Создан API-пользователь `api` (не staff), его логин/пароль записаны в `.env`
  сервера (`TEA_API_USER` / `TEA_API_PASSWORD`).
- Клиенты на ПК переведены на сервер: `TEA_BASE_URL`, `TEA_API_*`,
  `TEA_CA_BUNDLE=deploy/tealarder-selfsigned.crt`.

Известное ограничение: сертификат **самоподписанный** (CN=tea-larder.duckdns.org).
Клиенты проверяют его по `TEA_CA_BUNDLE`; браузеры пока показывают
предупреждение. Для Let's Encrypt нужен доступный извне порт 80 (сейчас
закрыт) — см. [synology.md](synology.md), § 5.2.

Сервер — не git-репозиторий (скопирован scp). Обновления — `scp`/`rsync`,
либо переклонировать проект и перенести `.env`/`db.sqlite3`/`media`.
