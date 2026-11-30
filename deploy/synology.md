# Synology + Debian VM: подключение и настройка

Практическая шпаргалка под текущую инфраструктуру: DSM 7.4.1, виртуальная
машина Debian 13 в Synology Virtual Machine Manager (VMM).

---

## 1. Что есть сейчас (проверено по SSH)

| Компонент | Адрес | Состояние |
|---|---|---|
| Synology NAS (DSM 7.4.1-90080) | `192.168.1.229`, публично `178.45.44.17` | SSH на `8443`, публично открыты 80 и 443 |
| Debian VM | `192.168.1.215/24`, шлюз `192.168.1.1` | Debian 13, Python 3.13.5, **nginx 1.26**, Docker 29.10, ufw (входящие DROP), `python3-venv`/`pip3`/`sqlite3` уже стоят |
| Твой ПК | `192.168.1.113/24` | другая сеть с **тем же** диапазоном `192.168.1.0/24` |

Важный нюанс: сеть ПК и сеть NAS — разные, но обе `192.168.1.0/24`.
Поэтому `ssh 192.168.1.215` с ПК не работает (пакеты уходят в локальную сеть
ПК). Доступ идёт через `ProxyJump` на NAS — так уже настроено в
`~/.ssh/config`:

```sshconfig
Host nas
    HostName 178.45.44.17
    User gzevi
    Port 8443
    IdentityFile ~/.ssh/id_ed25519

Host debian
    HostName 192.168.1.215
    User gzevi
    Port 22
    ProxyJump nas
    IdentityFile ~/.ssh/id_ed25519
```

Проверка: `ssh debian` — должно пустить без пароля.

---

## 2. Подключение к VM

### Вариант A — как сейчас (ProxyJump через NAS)
```bash
ssh debian
```
Работает откуда угодно, где доступен публичный `178.45.44.17:8443`.

### Вариант B — из локальной сети NAS
С любого устройства в сети `192.168.1.0/24` (рядом с NAS):
```bash
ssh gzevi@192.168.1.215
```

### Вариант C — прямой доступ с ПК через ZeroTier/Tailscale
На ПК уже есть ZeroTier (`10.17.56.202`). Если поставить ZeroTier и на VM,
она получит адрес в той же сети — SSH и веб будут доступны напрямую, без
прыжка и без проброса портов. Удобно для администрирования.

### Усиление SSH (по желанию)
На VM в `/etc/ssh/sshd_config`:
```
PasswordAuthentication no
PermitRootLogin no
```
Затем `sudo systemctl restart ssh`.

---

## 3. Сеть VM в Synology VMM

Сейчас VM в режиме **bridged** (внешняя сеть): у неё LAN-адрес
`192.168.1.215`, шлюз `192.168.1.1` — это правильно, менять не нужно.

Что сделать:

1. **Закрепить IP.** Сейчас адрес выдан по DHCP. Либо:
   - резервирование на роутере `192.168.1.1` (DHCP reservation по MAC VM), либо
   - статический IP в Debian (NetworkManager/netplan).
   Это важно: на `192.168.1.215:80` будет смотреть reverse proxy Synology.
2. **VMM → Virtual Machine → Settings → Network**: адаптер должен быть
   подключён к внешней сети (не «Private»). При bridged проброс портов в VMM
   не нужен.
3. Если когда-нибудь переключите VM на NAT VMM — понадобится
   **VMM → Network → Port Forwarding** (80 → `192.168.1.215:80`).

---

## 4. UFW на VM (сейчас блокирует веб)

Политика по умолчанию — `DROP` для входящих. Порт 22 открыт (SSH работает),
а 80 — нет: с NAS `curl http://192.168.1.215/` не проходит.

```bash
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw reload
sudo ufw status verbose
```

443 на VM не нужен: TLS будет терминировать Synology (см. ниже).

---

## 5. Synology: DDNS, сертификат, reverse proxy

### 5.1. DDNS (имя для доступа)
DSM → **Control Panel → External Access → DDNS → Add** → Synology.
Получите имя вида `tea-larder.synology.me` (или своё).

### 5.2. Сертификат Let's Encrypt
DSM → **Control Panel → Security → Certificate → Add → Add a new certificate
→ Get a certificate from Let's Encrypt** → выбрать DDNS-имя.
Для HTTP-01 порт **80 должен быть проброшен на NAS** (см. 5.5).

> **Текущее состояние (2026-12-01):** на 443 стоит самоподписанный сертификат
> `CN=tea-larder.duckdns.org` (issuer = subject, до 2036). Порт 80 снаружи
> закрыт, поэтому выпустить Let's Encrypt пока нельзя. Клиенты на ПК
> проверяют сертификат по `TEA_CA_BUNDLE=deploy/tealarder-selfsigned.crt`.
> После проброса 80 и выпуска Let's Encrypt — назначить сертификат правилу
> reverse proxy и убрать `TEA_CA_BUNDLE` из `.env`.

### 5.3. Reverse proxy (главное)

DSM → **Control Panel → Login Portal → Advanced → Reverse Proxy → Create**.

Reverse proxy в Synology выбирает маршрут по **паре «hostname + порт»**: запрос
с этим Host уходит на VM, все остальные Host'ы продолжают обслуживаться как
раньше (Web Station / DSM). Поэтому правило не «забирает» порт целиком.

**Вариант 1 — свой порт (безопасно, 80/443 не трогаем):**

| Поле | Значение |
|---|---|
| Source protocol | `HTTPS` |
| Source hostname | `tea-larder.synology.me` (ваш DDNS) |
| Source port | `8444` |
| Destination protocol | `HTTP` |
| Destination hostname | `192.168.1.215` |
| Destination port | `80` |

Доступ: `https://tea-larder.synology.me:8444/`. Порт 443 остаётся у Web Station,
ничего не ломается. На роутере пробрасывается 8444 → NAS:8444.

**Вариант 2 — на 443 (если 443 свободен или Web Station не нужен):**

| Поле | Значение |
|---|---|
| Source protocol | `HTTPS` |
| Source hostname | `tea-larder.synology.me` |
| Source port | `443` |
| Destination protocol | `HTTP` |
| Destination hostname | `192.168.1.215` |
| Destination port | `80` |

> У Synology DDNS нет поддоменов (`tea.xxx.synology.me` не создать). Поэтому
> два разных сервиса на одном 443 по разным именам не развести — либо свой
> домен, либо отдельный порт.

Дополнительно (Custom Header): `X-Forwarded-Proto` = `https` — чтобы Django
понимал, что снаружи HTTPS. Тогда в `.env` VM включите
`USE_X_FORWARDED_PROTO=True`.

Опционально: HSTS на этом правиле.

### 5.4. Firewall DSM
**Control Panel → Security → Firewall**:
- разрешить `443` и/или `8444` (и `80` для Let's Encrypt) снаружи;
- SSH (`8443`) — только с доверенных адресов;
- не открывать наружу `5000/5001`, если не нужен прямой вход в DSM.

### 5.5. Проброс портов на роутере
DSM → **Control Panel → External Access → Router Configuration** (UPnP) или
вручную на роутере:

| Внешний порт | → | Внутренний |
|---|---|---|
| 80/tcp | → | `192.168.1.229:80` (NAS, для сертификата) |
| 443/tcp | → | `192.168.1.229:443` (Web Station / DSM) |
| 8444/tcp | → | `192.168.1.229:8444` (reverse proxy приложения) |

> Если провайдер режет входящие 80/443 (частая практика), используйте
> нестандартный порт вроде 8444 — именно поэтому вариант 1 надёжнее.

### 5.6. Если 80/443 уже заняты (Web Station)

На этой NAS порты 80/443 обслуживает **Web Station** (проверено: на
`http://127.0.0.1/` отдаётся «Hello! Welcome to Synology Web Station!»), а сам
DSM — на 5000/5001. Поэтому:

- **Ничего не ломается**, если добавить reverse proxy на отдельном порту
  (8444) или на 443 с отдельным Host'ом: Web Station продолжит отвечать на
  свои имена, DSM — на 5000/5001.
- **Ломается**, если занять 443 тем же именем, по которому сейчас открывается
  Web Station/DSM, или если на роутере перенаправить 80/443 с NAS на другое
  устройство.
- Если Web Station не нужен — можно отдать 443 приложению (вариант 2).

> Альтернатива без Synology proxy: пробросить 80/443 сразу на
> `192.168.1.215` и поставить certbot на VM. Но тогда сертификатами и
> портами управляете вручную; с Synology проще.

---

## 6. Переменные `.env` на VM под эту схему

```dotenv
SECRET_KEY=<длинный случайный>
DEBUG=False
ALLOWED_HOSTS=192.168.1.215,tea-larder.synology.me,localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=https://tea-larder.synology.me
# только если в reverse proxy добавлен заголовок X-Forwarded-Proto
USE_X_FORWARDED_PROTO=True
TEA_API_USER=admin
TEA_API_PASSWORD=<пароль>
```

---

## 7. Порядок развёртывания на VM (когда разрешишь)

Пакеты уже стоят (nginx, docker, ufw, python3-venv, pip, sqlite3), поэтому:

```bash
# 1. Код
git clone https://github.com/gZEVI-1/TeaLarder.git ~/tealarder
cd ~/tealarder

# 2. Окружение
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# 3. Настройки
cp deploy/env.example .env && nano .env

# 4. БД и статика
.venv/bin/python manage.py migrate
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py collectstatic --noinput

# 5. gunicorn
sudo cp deploy/gunicorn.service /etc/systemd/system/tealarder.service
sudo systemctl daemon-reload
sudo systemctl enable --now tealarder

# 6. nginx (заменить дефолтный сайт)
sudo cp deploy/nginx-tea-larder.conf /etc/nginx/sites-available/tealarder
sudo ln -sf /etc/nginx/sites-available/tealarder /etc/nginx/sites-enabled/tealarder
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx

# 7. Firewall
sudo ufw allow 80/tcp
```

Проверка:
```bash
curl -sI http://127.0.0.1/ | head -3      # на VM
curl -sI http://192.168.1.215/ | head -3  # из LAN NAS
```
Затем снаружи: `https://tea-larder.synology.me/`.

---

## 8. Клиенты на ПК

`BASE_URL` берётся из переменной `TEA_BASE_URL`:

- в LAN NAS: `TEA_BASE_URL=http://192.168.1.215`
- снаружи: `TEA_BASE_URL=https://tea-larder.synology.me`

---

## 9. Несколько проектов на одной VM

`tea-larder.synology.me` — это не «имя сервера», а одна запись DDNS.
На одну VM можно повесить сколько угодно проектов. Вариантов три.

### Вариант A — несколько DDNS-имён Synology (бесплатно)

Control Panel → External Access → DDNS → Add можно добавлять **несколько**
записей, у каждой своё имя:

- `tea-larder.synology.me`
- `notes.synology.me`
- `photos.synology.me`

Все указывают на один публичный IP. Поддомены вида
`tea.tea-larder.synology.me` Synology DDNS **не поддерживает** — только
«соседние» имена `*.synology.me`. Сертификаты: либо один на все имена
(если DSM позволяет несколько доменов в запросе), либо отдельный сертификат
на каждое имя и назначить его своему reverse proxy-правилу.

### Вариант B — свой домен + поддомены (гибко)

`example.com` → A/CNAME на публичный IP (или на DDNS-имя). Дальше любые
поддомены: `tea.example.com`, `notes.example.com`, … Один wildcard-сертификат
`*.example.com` закрывает все. Это самый удобный вариант, если проектов
больше двух.

### Вариант C — одно имя + разные порты (просто)

`tea-larder.synology.me:8444`, `:8445`, … — по порту на проект.
Ничего покупать не нужно, но порт остаётся в URL.

### Как устроено внутри VM

Один nginx на `:80` — общая точка входа, разводит проекты по `Host`:

```nginx
server {
    listen 80;
    server_name tea-larder.synology.me;
    location /static/ { alias /home/gzevi/tealarder/staticfiles/; }
    location /media/  { alias /home/gzevi/tealarder/media/; }
    location /        { proxy_pass http://127.0.0.1:8000; }
}

server {
    listen 80;
    server_name notes.synology.me;
    location /        { proxy_pass http://127.0.0.1:8001; }
}
```

Каждый проект — свой процесс (gunicorn/uvicorn) на своём порту
(`8000`, `8001`, …) и свой venv. Docker тоже подходит: контейнер на проект,
порт наружу, nginx или Synology проксируют по имени.

На Synology — **по одному reverse proxy-правилу на имя**, все ведут на
`192.168.1.215:80`:

| Source hostname | Source port | Destination |
|---|---|---|
| `tea-larder.synology.me` | 443 (или 8444) | `192.168.1.215:80` |
| `notes.synology.me` | 443 | `192.168.1.215:80` |

Важно: Synology должен **сохранять исходный `Host`**, иначе nginx на VM не
различит проекты. Если в правиле Host подменяется — добавьте Custom Header
`Host` = имя проекта. И в `.env` каждого проекта пропишите свой
`ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS`.

---

## 10. Чек-лист

- [ ] IP VM закреплён (резервирование DHCP или статика).
- [ ] `sudo ufw allow 22,80/tcp` на VM.
- [ ] DDNS-имя создано в DSM.
- [ ] Сертификат Let's Encrypt выпущен и назначен.
- [ ] Reverse proxy `443 → 192.168.1.215:80` создан.
- [ ] Проброс 80/443 на NAS проверен.
- [ ] `.env` содержит `ALLOWED_HOSTS` и `CSRF_TRUSTED_ORIGINS` с DDNS-именем.
- [ ] gunicorn и nginx запущены, `systemctl status` зелёный.
- [ ] Витрина, `/admin/`, `/api/teas/` открываются по LAN и по HTTPS.
