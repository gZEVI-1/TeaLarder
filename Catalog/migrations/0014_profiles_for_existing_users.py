"""Профили для пользователей, созданных до этапа 7."""

import secrets

from django.conf import settings
from django.db import migrations


def create_missing_profiles(apps, schema_editor):
    app_label, model_name = settings.AUTH_USER_MODEL.split(".")
    User = apps.get_model(app_label, model_name)
    Profile = apps.get_model("Catalog", "Profile")

    for user in User.objects.all().iterator():
        if Profile.objects.filter(user_id=user.pk).exists():
            continue
        Profile.objects.create(
            user_id=user.pk,
            public_id=secrets.token_hex(6),
            display_name=(user.username or "")[:80],
        )


def drop_profiles(apps, schema_editor):
    # Обратная миграция не удаляет профили: они могли успеть обрасти данными.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("Catalog", "0013_apitoken_emailcode_profile_tea_owner_tea_source_key_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(create_missing_profiles, drop_profiles),
    ]
