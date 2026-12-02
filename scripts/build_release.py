"""Сборка релиза 1.0.0 в releases/1.0.0.

Запуск: .venv\\Scripts\\python.exe scripts\\build_release.py
Артефакты: source, server, desktop + Dockerfile/compose + контрольные суммы.
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
OUT = ROOT / "releases" / VERSION

EXCLUDE_PARTS = {
    ".git",
    ".venv",
    "__pycache__",
    "state",
    "Releases",
    "releases",
    "media",
    "staticfiles",
    "docs/new",
    "docs/old",
}
EXCLUDE_NAMES = {
    ".env",
    "db.sqlite3",
    "*.pyc",
    "*.pyo",
    "*.bak",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".bak", ".log"}

SOURCE_INCLUDE = (
    "manage.py",
    "pyproject.toml",
    "requirements.txt",
    "requirements-desktop.txt",
    "README.md",
    "VERSION",
    "LICENSE",
    "Dockerfile",
    "docker-compose.yml",
    ".env.example",
    ".dockerignore",
    "start-desktop.bat",
    "tea_larder",
    "Catalog",
    "Parser",
    "docs/Instructions",
    "logos-design",
    "deploy",
    "scripts",
)

SERVER_INCLUDE = (
    "manage.py",
    "requirements.txt",
    "VERSION",
    "LICENSE",
    "Dockerfile",
    "docker-compose.yml",
    ".env.example",
    ".dockerignore",
    "tea_larder",
    "Catalog",
    "Parser",
    "tea_groups.py",
    "tea_format.py",
    "docs/Instructions",
    "scripts",
)

DESKTOP_INCLUDE = (
    "desktop_showcase.py",
    "desktop_table.py",
    "tea_client.py",
    "tea_clipboard.py",
    "tea_art.py",
    "tea_brand.py",
    "tea_format.py",
    "tea_groups.py",
    "start-desktop.bat",
    "requirements-desktop.txt",
    "VERSION",
    "LICENSE",
    "logos-design",
)


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_PARTS for part in rel.parts):
        return False
    if path.name in EXCLUDE_NAMES:
        return False
    if path.suffix.lower() in EXCLUDE_SUFFIXES:
        return False
    return True


def add_path(zf: zipfile.ZipFile, path: Path, prefix: str) -> None:
    if path.is_file():
        if included(path):
            zf.write(path, f"{prefix}/{path.relative_to(ROOT).as_posix()}")
        return
    for child in sorted(path.rglob("*")):
        if child.is_file() and included(child):
            zf.write(child, f"{prefix}/{child.relative_to(ROOT).as_posix()}")


def build_zip(name: str, include: tuple[str, ...], prefix: str) -> Path:
    target = OUT / name
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in include:
            path = ROOT / item
            if path.exists():
                add_path(zf, path, prefix)
    return target


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    source = build_zip(
        f"tealarder-{VERSION}-source.zip", SOURCE_INCLUDE, f"tealarder-{VERSION}"
    )
    server = build_zip(
        f"tealarder-{VERSION}-server.zip", SERVER_INCLUDE, f"tealarder-{VERSION}"
    )
    desktop = build_zip(
        f"tealarder-desktop-{VERSION}.zip",
        DESKTOP_INCLUDE,
        f"tealarder-desktop-{VERSION}",
    )

    notes = f"""# Tea Larder {VERSION}

## Артефакты

- `{source.name}` — полный исходный код, Dockerfile, compose, документация.
- `{server.name}` — сервер Django + шаблоны + статика, без desktop-клиентов.
- `{desktop.name}` — desktop_table.py и desktop_showcase.py + общие модули.
- `Dockerfile`, `docker-compose.yml` — серверная установка.
- `tealarder-{VERSION}-docker.tar` — готовый образ (`docker load`).
- `SHA256SUMS.txt` — контрольные суммы.

## Запуск

Docker:

```bash
docker load -i tealarder-{VERSION}-docker.tar
docker run -d --name tealarder -p 8000:8000 \
  -v tealarder_data:/data \
  -e SECRET_KEY=CHANGE-ME -e DEBUG=False \
  -e ALLOWED_HOSTS=localhost,127.0.0.1 \
  -e DEPLOYMENT_MODE=cloud -e SITE_URL=http://localhost:8000 \
  tealarder:{VERSION}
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
"""
    (OUT / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8")
    shutil.copy2(ROOT / "Dockerfile", OUT / "Dockerfile")
    shutil.copy2(ROOT / "docker-compose.yml", OUT / "docker-compose.yml")
    shutil.copy2(ROOT / ".env.example", OUT / ".env.example")

    checks = []
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            checks.append(f"{sha256(path)}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(checks) + "\n", encoding="utf-8")
    print(f"release: {OUT}")
    for line in checks:
        print(line)


if __name__ == "__main__":
    main()
