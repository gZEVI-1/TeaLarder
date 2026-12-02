# Tea Larder 1.0.0

## Артефакты

- `tealarder-1.0.0-source.zip` — полный исходный код, Dockerfile, compose, документация.
- `tealarder-1.0.0-server.zip` — сервер Django + шаблоны + статика, без desktop-клиентов.
- `tealarder-desktop-1.0.0.zip` — desktop_table.py и desktop_showcase.py + общие модули.
- `Dockerfile`, `docker-compose.yml` — серверная установка.
- `tealarder-1.0.0-docker.tar` — готовый образ (`docker load`).
- `SHA256SUMS.txt` — контрольные суммы.

## Запуск

Docker:

```bash
docker load -i tealarder-1.0.0-docker.tar
docker run -d --name tealarder -p 8000:8000   -v tealarder_data:/data   -e SECRET_KEY=CHANGE-ME -e DEBUG=False   -e ALLOWED_HOSTS=localhost,127.0.0.1   -e DEPLOYMENT_MODE=cloud -e SITE_URL=http://localhost:8000   tealarder:1.0.0
```

Или из исходников:

```bash
cp .env.example .env
docker compose up -d --build
```

Сервер без Docker:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/python manage.py migrate
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py runserver
```

Docker:

```bash
cp .env.example .env
docker compose up -d --build
```

Desktop:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-desktop.txt
python desktop_showcase.py
```

## Изменения 1.0.0

- Этап 7: аккаунты, три режима, Google OAuth, TOTP/2FA, публичная витрина.
- Issues: кнопки перехода между окнами, подтверждение смены режима,
  автозапуск локального сервера, пароль для Google-аккаунта, новые
  описания режимов, локальный режим без аккаунта, ссылки GitHub/Boosty,
  перенос онлайн-аккаунта в локальный режим.
- Этап 8: Docker, server/desktop/source-сборки, VERSION 1.0.0.
