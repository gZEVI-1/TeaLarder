import re
import secrets
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.core.validators import MinValueValidator, MaxValueValidator


TEA_TYPES= (
    ('white', 'Белый'),
    ('green', 'Зеленый'),
    ('matcha', 'Матча'),
    ('yellow', 'Желтый'),
    ('oolongNF', 'Улун северо-фуцзяньский'),
    ('oolongSF', 'Улун южно-фуцзяньский'),
    ('oolongGD', 'Улун гуаньдунский'),
    ('oolongTW', 'Улун тайваньский'),
    ('oolongGaba', 'Улун габа'),
    ('red', 'Красный'),
    ('black', 'Хэй Ча'),
    ('puerSHU', 'Шу Пуэр'),
    ('puerSHEN', 'Шен Пуэр'),
    ('herbal', 'Травяной'),
    ('flavored', 'Ароматизированный'),
    ('other', 'Другое'),
)

REGIONS = (
    ('China','Китай'),
    ('Anhui','Аньхой'),
    ('Fujian','Фуцзянь'),
    ('Guangdong','Гуандун'),
    ('Guangxi','Гуанси'),
    ('Hainan','Хайнань'),
    ('Hebei','Хэбэй'),
    ('Henan','Хэнань'),
    ('Hubei','Хубэй'),
    ('Hunan','Хунань'),
    ('Jiangsu','Цзянсу'),
    ('Jiangxi','Цзянси'),
    ('Qinghai','Цинхай'),
    ('Shandong','Шаньдун'),
    ('Shanxi','Шаньси'),
    ('Sichuan','Сычуань'),
    ('Taiwan','Тайвань'),
    ('Yunnan','Юньнань'),
    ('Zhejiang','Чжэцзян'),
    
    
    ('Sri Lanka','Шри-Ланка'),

    ('Nepal','Непал'),

    ('Japan','Япония'),
    
    ('India','Индия'),
    ('Assam','Ассам'),

    ('Kenya','Кения'),

    ('Russia','Россия'),

    ('Other','Другое'),
)
class Tea(models.Model):
    id = models.AutoField(unique=True, validators=[MinValueValidator(1), MaxValueValidator(9999)], primary_key=True)
    # Владелец сорта. NULL допустим только в локальном режиме без аккаунта и
    # до переноса существующей базы — см. management-команду claim_catalog.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='teas',
        db_index=True,
    )
    # UUID исходной записи при переносе локальной базы на сервер. Повторный
    # импорт находит сорт по этой паре и не создаёт дубль.
    source_key = models.UUIDField(null=True, blank=True)
    availability = models.BooleanField(default=True)
    name = models.CharField(max_length=200)
    place_of_purchase = models.CharField(max_length=200)# место покупки
    description = models.TextField(blank=True)
    tea_type = models.CharField(max_length=20, choices=TEA_TYPES , default='other')
    price = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(0)], null=True, blank=True)
    mark = models.DecimalField(max_digits=4, decimal_places=1, validators=[MinValueValidator(Decimal(0.0)), MaxValueValidator(Decimal(10.0))], null=True, blank=True)
    year_of_harvest = models.PositiveIntegerField(validators=[MinValueValidator(1900), MaxValueValidator(2100)], null=True, blank=True)
    place_of_harvest = models.CharField(max_length=100, choices=REGIONS, default='China', null=True, blank=True)
    photo = models.ImageField(upload_to='tea_photos/', blank=True, null=True)
    # images = models.ManyToManyField('TeaImage', blank=True, related_name='tea')


    created_at = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)
    

    class Meta:
        # Стабильный порядок обязателен для постраничной выдачи: без него
        # между запросами строки могут повторяться или теряться.
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['owner', 'source_key'],
                condition=Q(source_key__isnull=False, owner__isnull=False),
                name='uniq_tea_owner_source_key',
            ),
        ]

    def __str__(self):
        return f"{self.id} - {self.availability} - {self.tea_type} - {self.name} - {self.place_of_purchase} - {self.year_of_harvest} - {self.price}"

    def save(self, *args, **kwargs):
        # Стабильный ключ записи нужен переносу: по нему сервер и локальная
        # база узнают один и тот же сорт и не создают дубль. Старые записи
        # получают ключ миграцией 0016; новым назначаем сразу.
        if not self.source_key:
            self.source_key = uuid.uuid4()
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = list(
                    dict.fromkeys([*update_fields, "source_key"])
                )
        super().save(*args, **kwargs)

    def is_available(self):
        return self.availability

    @property
    def photo_thumb_url(self) -> str:
        """URL лёгкого превью для сетки каталога (полное фото — в карточке)."""
        if not self.photo:
            return ""
        from django.urls import reverse

        return reverse("tea-photo-thumb", args=[self.pk])

    def get_created_at(self):
        return self.created_at
    # def make_available(self):
    #     self.availability = True
    #     self.save()

    # def make_unavailable(self):
    #     self.availability = False
    #     self.save()

class TeaImage(models.Model):
    tea = models.ForeignKey(Tea, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='tea_images/')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    
    def __str__(self):
        return f"Image for {self.tea.name} - {self.created_at}"


# ---------------------------------------------------------------------------
# Аккаунты и доступ (этап 7)
# ---------------------------------------------------------------------------
#
# Пользователь остаётся стандартным auth.User: смена AUTH_USER_MODEL на
# существующей базе слишком рискованна. Всё, что нужно каталогу, живёт в
# Profile; владение сортами — в Tea.owner.

# Публичный идентификатор: 12 hex-символов по умолчанию. Владелец может
# заменить его на ник, если тот свободен и не занят служебными путями.
PUBLIC_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,30}[a-z0-9]$")
PUBLIC_ID_MIN = 3
PUBLIC_ID_MAX = 32
RESERVED_PUBLIC_IDS = frozenset({
    "admin", "administrator", "api", "accounts", "auth", "catalog",
    "demo", "static", "media", "upload", "login", "logout", "register",
    "signup", "settings", "profile", "tea", "teas", "u", "health",
    "meta", "support", "help", "about",
})


def generate_public_id() -> str:
    """Случайный публичный ID: 12 hex-символов, без служебных слов."""
    return secrets.token_hex(6)


class Profile(models.Model):
    """Профиль аккаунта: публичная ссылка, роль, витрина, 2FA."""

    ROLE_CHOICES = (
        ("viewer", "Зритель"),
        ("admin", "Администратор"),
    )
    PLAN_CHOICES = (
        ("free", "Бесплатный"),
        ("pro", "Платный"),
        ("demo", "Демо"),
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    public_id = models.CharField(
        max_length=PUBLIC_ID_MAX,
        unique=True,
        default=generate_public_id,
        help_text="Идентификатор в публичной ссылке /u/<public_id>/.",
    )
    display_name = models.CharField(max_length=80, blank=True)
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default="admin")
    showcase_enabled = models.BooleanField(
        default=False,
        help_text="Открывать ли публичную витрину аккаунта без входа.",
    )
    plan = models.CharField(max_length=16, choices=PLAN_CHOICES, default="free")
    is_demo = models.BooleanField(
        default=False,
        help_text="Демо-аккаунт: запись запрещена, данные обезличены.",
    )
    email_verified_at = models.DateTimeField(null=True, blank=True)
    email_2fa_enabled = models.BooleanField(
        default=False,
        help_text="Второй фактор: одноразовый код на e-mail.",
    )
    totp_secret = models.CharField(max_length=64, blank=True)
    totp_enabled = models.BooleanField(default=False)
    recovery_hashes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Профиль"
        verbose_name_plural = "Профили"

    def clean(self):
        super().clean()
        value = (self.public_id or "").strip().lower()
        self.public_id = value
        if not PUBLIC_ID_RE.match(value):
            raise ValidationError(
                {
                    "public_id": (
                        "3–32 символа: латиница в нижнем регистре, цифры, "
                        "дефис и подчёркивание; начинать и заканчивать "
                        "нужно буквой или цифрой."
                    )
                }
            )
        if value in RESERVED_PUBLIC_IDS:
            raise ValidationError(
                {"public_id": "Этот адрес занят служебным разделом сайта."}
            )
        duplicate = (
            Profile.objects.filter(public_id=value)
            .exclude(pk=self.pk)
            .exists()
        )
        if duplicate:
            raise ValidationError(
                {"public_id": "Такой public_id уже занят."}
            )

    def save(self, *args, **kwargs):
        value = (self.public_id or "").strip().lower()
        self.public_id = value or generate_public_id()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.display_name or self.user} ({self.public_id})"


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def _ensure_profile(sender, instance, created, **kwargs):
    """Новому пользователю — профиль; существующим его создаёт миграция."""
    if created:
        Profile.objects.get_or_create(user=instance)


class EmailCode(models.Model):
    """Одноразовый код на почту: подтверждение, сброс, второй фактор."""

    PURPOSE_CHOICES = (
        ("verify", "Подтверждение e-mail"),
        ("reset", "Сброс пароля"),
        ("login", "Вход по коду"),
        ("2fa", "Второй фактор"),
        ("change", "Смена e-mail"),
    )

    email = models.EmailField(db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="email_codes",
    )
    purpose = models.CharField(max_length=16, choices=PURPOSE_CHOICES)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["email", "purpose", "created_at"]),
        ]

    def __str__(self):
        return f"{self.email} · {self.purpose} · {self.created_at:%Y-%m-%d %H:%M}"


class ApiToken(models.Model):
    """Токен десктопа: в базе только хеш, сам токен знает только клиент."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="api_tokens",
    )
    name = models.CharField(max_length=60, default="desktop")
    prefix = models.CharField(max_length=12, db_index=True)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} · {self.name} · {self.prefix}…"


# ---------------------------------------------------------------------------
# Удаление файлов вместе с записями
# ---------------------------------------------------------------------------
#
# Django не удаляет файлы ImageField/FileField при удалении модели: каскад
# работает только в базе. Без этих сигналов после DELETE в media/ остаются
# «осиротевшие» photo и изображения галереи.
#
# on_commit — потому что файл нельзя вернуть, если транзакция откатится.


def _delete_file_on_commit(field_file) -> None:
    if not field_file:
        return
    storage = field_file.storage
    name = field_file.name

    def _remove() -> None:
        try:
            storage.delete(name)
        except Exception:
            # Удаление файла не должно ломать удаление записи.
            pass

    transaction.on_commit(_remove)


@receiver(post_delete, sender=TeaImage)
def _delete_gallery_image_file(sender, instance, **kwargs):
    _delete_file_on_commit(instance.image)


@receiver(post_delete, sender=Tea)
def _delete_tea_photo_file(sender, instance, **kwargs):
    _delete_file_on_commit(instance.photo)
