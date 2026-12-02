# Почта и OAuth: что настроить на сервере

**Актуально на:** 2026-12-02.

## 1. Текущее состояние

- `tea-larder.ru` по WHOIS **свободен**, DNS-записей нет. Пока домен не
  зарегистрирован и не делегирован, внешние письма с
  `noreply@account.tea-larder.ru` не доставляются: Gmail требует SPF или
  DKIM, а для них нужны TXT-записи домена.
- Postfix и OpenDKIM **установлены и настроены** на `debian`:
  `myhostname=mail.account.tea-larder.ru`, `myorigin=account.tea-larder.ru`,
  локальная доставка работает, DKIM-подпись добавляется.
- Django отправляет через `127.0.0.1:25`; `DEFAULT_FROM_EMAIL` —
  `Tea Larder <noreply@account.tea-larder.ru>`. Локальная доставка проверена:
  `status=sent (delivered to mailbox)`.
- Внешняя отправка на Gmail пока отклоняется:
  `550 5.7.26 ... DKIM = did not pass; SPF ... = did not pass` — это ожидаемо
  без DNS-записей домена.
- Google: данный `client_id` — Desktop-клиент, он уже используется десктопом
  через loopback. Для сайта нужен отдельный Web application client.

## 2. Что нужно от домена

Зарегистрировать `tea-larder.ru` у регистратора и делегировать DNS
(например, Cloudflare, reg.ru, nic.ru). Затем добавить:

| Тип | Имя | Значение |
|---|---|---|
| `A` | `account.tea-larder.ru` | `178.45.44.17` |
| `A` | `mail.account.tea-larder.ru` | `178.45.44.17` |
| `MX` | `account.tea-larder.ru` | `10 mail.account.tea-larder.ru.` |
| `TXT` | `account.tea-larder.ru` | `v=spf1 ip4:178.45.44.17 -all` |
| `TXT` | `default._domainkey.account.tea-larder.ru` | `v=DKIM1; k=rsa; p=<публичный ключ>` |
| `TXT` | `_dmarc.account.tea-larder.ru` | `v=DMARC1; p=quarantine; rua=mailto:dmarc@account.tea-larder.ru` |
| `PTR` | `178.45.44.17` | `mail.account.tea-larder.ru` (у провайдера/хостера) |

Без PTR и SPF/DKIM письма будут уходить в спам даже при рабочем SMTP.

## 3. Установка Postfix (нужен root)

```bash
sudo apt update
sudo apt install -y postfix opendkim opendkim-tools mailutils
sudo dpkg-reconfigure postfix     # Internet Site, system mail name: account.tea-larder.ru
```

`/etc/postfix/main.cf` (ключевые строки):

```ini
myhostname = mail.account.tea-larder.ru
mydomain = account.tea-larder.ru
myorigin = $mydomain
inet_interfaces = loopback-only
mydestination = $myhostname, localhost.$mydomain, localhost
mynetworks = 127.0.0.0/8
smtpd_relay_restrictions = permit_mynetworks, reject
smtpd_recipient_restrictions = permit_mynetworks, reject_unauth_destination
```

Ящик/алиас отправителя:

```bash
sudo useradd -r -s /usr/sbin/nologin -d /var/mail/noreply noreply || true
echo "noreply@account.tea-larder.ru noreply" | sudo tee -a /etc/aliases
sudo newaliases
```

DKIM:

```bash
sudo mkdir -p /etc/opendkim/keys/account.tea-larder.ru
sudo opendkim-genkey -b 2048 -d account.tea-larder.ru -s default \
  -D /etc/opendkim/keys/account.tea-larder.ru
sudo chown -R opendkim:opendkim /etc/opendkim/keys/account.tea-larder.ru
sudo cat /etc/opendkim/keys/account.tea-larder.ru/default.txt
```

Публичный ключ из `default.txt` вставить в TXT `default._domainkey`.
Подключить OpenDKIM к Postfix (`smtpd_milters`, `non_smtpd_milters` =
`inet:localhost:8891`, `milter_default_action = accept`).

Перезапуск:

```bash
sudo systemctl restart postfix opendkim
sudo systemctl enable postfix opendkim
```

## 4. Django

В `/home/gzevi/tealarder/.env`:

```dotenv
DEFAULT_FROM_EMAIL=Tea Larder <noreply@account.tea-larder.ru>
EMAIL_HOST=127.0.0.1
EMAIL_PORT=25
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
EMAIL_USE_TLS=False
EMAIL_USE_SSL=False
SITE_URL=https://tea-larder.duckdns.org
```

Перезапуск gunicorn:

```bash
cd /home/gzevi/tealarder
.venv/bin/python manage.py check
PID=$(pgrep -o gunicorn); kill -HUP "$PID"
```

Проверка:

```bash
echo "Tea Larder SMTP test" | mail -s "SMTP test" sergorbachev27@gmail.com
tail -f /var/log/mail.log
```

Или через Django:

```bash
.venv/bin/python manage.py shell -c \
  "from django.core.mail import send_mail; send_mail('test','test','noreply@account.tea-larder.ru',['sergorbachev27@gmail.com'])"
```

## 5. Если свой SMTP не нужен

Достаточно стороннего SMTP-провайдера (Yandex 360, Mail.ru для бизнеса,
Brevo, Mailgun). В `.env`:

```dotenv
EMAIL_HOST=smtp.provider.example
EMAIL_PORT=587
EMAIL_HOST_USER=...
EMAIL_HOST_PASSWORD=...
EMAIL_USE_TLS=True
DEFAULT_FROM_EMAIL=Tea Larder <noreply@account.tea-larder.ru>
```

Домен всё равно должен быть подтверждён у провайдера (SPF/DKIM).

## 6. Google OAuth

Данный `client_id` — **Desktop**-клиент: он принимает loopback
`http://127.0.0.1:<port>/`, и десктоп уже ходит через
`/api/auth/google/desktop/`. Для сайта нужен отдельный клиент типа
**Web application**:

- Authorized redirect URI: `https://tea-larder.duckdns.org/accounts/google/callback/`
- Authorized JavaScript origin: `https://tea-larder.duckdns.org`

После создания Web-клиента добавить в `.env`:

```dotenv
GOOGLE_WEB_CLIENT_ID=...
GOOGLE_WEB_CLIENT_SECRET=...
GOOGLE_REDIRECT_URI=https://tea-larder.duckdns.org/accounts/google/callback/
```

Текущий Desktop-клиент уже прописан:

```dotenv
GOOGLE_CLIENT_ID=683941559652-1sap80l9rbtl1cnermqoblf1ib5tslsu.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=...
```

Без `GOOGLE_WEB_*` кнопка Google на сайте скрыта, а `/api/auth/google/`
отвечает 503; десктопный вход при этом работает.
