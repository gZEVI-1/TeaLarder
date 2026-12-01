"""Создать демо-аккаунт с обезличенной копией каталога (этап 7.6)."""

import uuid
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from Catalog.demo_anonymize import (
    DEMO_SHOP,
    anonymize_description,
    anonymize_purchase,
)
from Catalog.models import Profile, Tea, TeaImage


class Command(BaseCommand):
    help = (
        "Клонировать каталог владельца в демо-аккаунт, заменив магазины "
        "и упоминания магазинов в описаниях."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--from",
            dest="source",
            required=True,
            help="E-mail или username аккаунта-источника.",
        )
        parser.add_argument(
            "--email",
            default="demo@tea-larder.local",
            help="E-mail демо-аккаунта.",
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Скопировать только N сортов (0 — все).",
        )
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Удалить прежние демо-сорта и скопировать заново.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только показать, что будет сделано.",
        )

    def handle(self, *args, **options):
        User = get_user_model()
        source_ref = options["source"].strip()
        source = (
            User.objects.filter(email__iexact=source_ref).first()
            or User.objects.filter(username__iexact=source_ref).first()
        )
        if source is None:
            raise CommandError(f"Аккаунт-источник не найден: {source_ref}")

        email = options["email"].strip().lower()
        demo = (
            User.objects.filter(email__iexact=email).first()
            or User.objects.filter(username__iexact=email).first()
        )
        if demo is not None and not getattr(
            getattr(demo, "profile", None), "is_demo", False
        ):
            raise CommandError(
                "Этот e-mail уже занят обычным аккаунтом. Укажите другой "
                "--email или освободите адрес."
            )

        source_teas = Tea.objects.filter(owner=source).order_by("id")
        limit = options["limit"]
        if limit and limit > 0:
            source_teas = source_teas[:limit]
        source_teas = list(source_teas)
        images_count = TeaImage.objects.filter(tea__in=source_teas).count()

        if options["dry_run"]:
            self.stdout.write(
                self.style.WARNING(
                    f"[dry-run] Источник: {source.username}; сортов: "
                    f"{len(source_teas)}; изображений галереи: {images_count}; "
                    f"демо-адрес: {email}. Изменений нет."
                )
            )
            return

        if demo is None:
            demo = User.objects.create_user(username=email, email=email)
            demo.set_unusable_password()
            demo.save(update_fields=["password"])
            self.stdout.write(self.style.SUCCESS(f"Создан демо-аккаунт {email}."))

        profile = Profile.objects.get_or_create(
            user=demo, defaults={"display_name": "Демо"}
        )[0]
        profile.is_demo = True
        profile.plan = "demo"
        profile.role = "viewer"
        profile.showcase_enabled = True
        profile.display_name = "Демо"
        profile.save()

        if options["reset"]:
            deleted = Tea.objects.filter(owner=demo).delete()
            self.stdout.write(f"Удалено прежних демо-записей: {deleted[0]}.")

        replacements = 0
        cloned = 0
        with transaction.atomic():
            for source_tea in source_teas:
                description, replaced = anonymize_description(
                    source_tea.description
                )
                replacements += replaced
                clone = Tea.objects.create(
                    owner=demo,
                    source_key=uuid.uuid4(),
                    availability=source_tea.availability,
                    name=source_tea.name,
                    place_of_purchase=anonymize_purchase(
                        source_tea.place_of_purchase
                    ),
                    description=description,
                    tea_type=source_tea.tea_type,
                    price=source_tea.price,
                    mark=source_tea.mark,
                    year_of_harvest=source_tea.year_of_harvest,
                    place_of_harvest=source_tea.place_of_harvest,
                )
                if source_tea.created_at:
                    Tea.objects.filter(pk=clone.pk).update(
                        created_at=source_tea.created_at
                    )
                if source_tea.photo:
                    self._copy_file(source_tea.photo, clone.photo)
                for image in source_tea.images.all():
                    new_image = TeaImage(tea=clone)
                    self._copy_file(image.image, new_image.image)
                    new_image.save()
                cloned += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Скопировано сортов: {cloned}; замен в описаниях: "
                f"{replacements}; магазины заменены на «{DEMO_SHOP}»."
            )
        )
        self.stdout.write(
            f"Демо: {demo.username} <{demo.email}>; "
            f"публичная ссылка: /u/{profile.public_id}/"
        )
        self.stdout.write(
            "Пароль не задан (вход в демо не нужен). При необходимости: "
            f"manage.py changepassword {demo.username}"
        )

    @staticmethod
    def _copy_file(field_file, target_field):
        with field_file.open("rb") as handle:
            name = f"demo/{uuid.uuid4().hex[:10]}_{Path(field_file.name).name}"
            target_field.save(name, File(handle), save=True)
