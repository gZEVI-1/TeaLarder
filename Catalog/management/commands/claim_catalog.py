"""Привязать существующий каталог к аккаунту владельца (этап 7).

Команда не меняет ID сортов, фотографии и галерею: она только создаёт
пользователя и профиль (если их нет) и проставляет ``Tea.owner`` записям,
у которых владельца ещё нет. Повторный запуск ничего не дублирует.
"""

import getpass
import sys

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from Catalog.models import Profile, Tea, TeaImage


class Command(BaseCommand):
    help = (
        "Создать аккаунт владельца и привязать к нему сорта без владельца. "
        "ID, фото и галерея не меняются."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            required=True,
            help="E-mail владельца; он же станет логином нового аккаунта.",
        )
        parser.add_argument(
            "--name",
            default="",
            help="Отображаемое имя (по умолчанию — часть e-mail до @).",
        )
        parser.add_argument(
            "--password-stdin",
            action="store_true",
            help="Прочитать пароль из stdin (для скриптов).",
        )
        parser.add_argument(
            "--no-input",
            action="store_true",
            help="Не спрашивать пароль: новый аккаунт получит unusable password.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только показать, что будет сделано.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Перепривязать все сорта, включая уже принадлежащие другим.",
        )

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError(f"Некорректный e-mail: {exc.messages[0]}")

        name = options["name"].strip()
        dry_run = options["dry_run"]
        force = options["force"]
        User = get_user_model()

        user = (
            User.objects.filter(email__iexact=email).first()
            or User.objects.filter(username__iexact=email).first()
        )
        user_created = False

        if user is None:
            if dry_run:
                self.stdout.write(
                    self.style.WARNING(
                        f"[dry-run] Будет создан аккаунт {email} и привязаны "
                        f"сорта без владельца."
                    )
                )
                self._print_counts(force)
                return

            password = self._read_password(options)
            user = User.objects.create_user(
                username=email,
                email=email,
                password=password,
            )
            if password is None:
                user.set_unusable_password()
                user.save(update_fields=["password"])
            user_created = True
            self.stdout.write(
                self.style.SUCCESS(f"Создан аккаунт {user.username}.")
            )
        else:
            if not user.email:
                user.email = email
                user.save(update_fields=["email"])
            if force:
                self.stdout.write(
                    self.style.WARNING(
                        "Аккаунт уже существует; --force перепривяжет все сорта."
                    )
                )

        profile, profile_created = Profile.objects.get_or_create(
            user=user,
            defaults={"display_name": name or email.split("@")[0]},
        )
        if name and profile.display_name != name:
            profile.display_name = name
            profile.save(update_fields=["display_name", "updated_at"])

        queryset = Tea.objects.all() if force else Tea.objects.filter(owner__isnull=True)
        total = queryset.count()
        images = TeaImage.objects.filter(tea__in=queryset).count()

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f"[dry-run] Будет привязано сортов: {total}, "
                    f"изображений галереи: {images}. Изменений нет."
                )
            )
            self._print_counts(force)
            return

        with transaction.atomic():
            updated = queryset.update(owner=user)

        self.stdout.write(
            self.style.SUCCESS(
                f"Привязано сортов: {updated}; изображений галереи: {images}."
            )
        )
        self.stdout.write(
            f"Аккаунт: {user.username} <{user.email}>"
            + (" (создан)" if user_created else "")
        )
        self.stdout.write(
            f"Профиль: {'создан' if profile_created else 'существовал'}; "
            f"public_id = {profile.public_id}"
        )
        self.stdout.write(
            f"Публичная ссылка: /u/{profile.public_id}/ "
            f"(витрина {'включена' if profile.showcase_enabled else 'выключена'})"
        )
        if not profile.showcase_enabled:
            self.stdout.write(
                "Витрину можно включить в админке: Профили -> "
                f"{profile.public_id} -> «Открывать публичную витрину»."
            )
        self._print_counts(force)

    def _read_password(self, options):
        if options["no_input"]:
            self.stdout.write(
                self.style.WARNING(
                    "Пароль не задан: аккаунт получит unusable password. "
                    "Задайте его командой manage.py changepassword."
                )
            )
            return None

        if options["password_stdin"]:
            password = sys.stdin.readline().rstrip("\r\n")
            if not password:
                raise CommandError("Пустой пароль в stdin.")
            return password

        if not sys.stdin.isatty():
            raise CommandError(
                "Нет терминала для ввода пароля. Используйте "
                "--password-stdin или --no-input."
            )

        for _attempt in range(3):
            password = getpass.getpass("Пароль владельца: ")
            repeated = getpass.getpass("Повторите пароль: ")
            if password != repeated:
                self.stderr.write("Пароли не совпадают, попробуйте ещё раз.")
                continue
            if len(password) < 8:
                self.stderr.write("Пароль короче 8 символов, попробуйте ещё раз.")
                continue
            return password

        raise CommandError("Не удалось задать пароль за три попытки.")

    def _print_counts(self, force):
        remaining = Tea.objects.filter(owner__isnull=True).count()
        total = Tea.objects.count()
        self.stdout.write(
            f"Всего сортов: {total}; без владельца: {remaining}"
            + ("; режим --force" if force else "")
        )
