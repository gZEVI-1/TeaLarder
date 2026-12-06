"""Стабильные source_key для переноса без дублей (issue #40).

До этой миграции локальные записи жили с ``source_key = NULL``. Перенос
считал ключ от URL и id, а URL в собранной программе меняется вместе с
портом — поэтому каждый перенос создавал новую запись. Заполняем ключи у
всех существующих сортов: дальше перенос идёт по стабильному UUID.
"""

import uuid

from django.db import migrations


def fill_source_keys(apps, schema_editor):
    Tea = apps.get_model("Catalog", "Tea")
    for tea in Tea.objects.filter(source_key__isnull=True).iterator():
        Tea.objects.filter(pk=tea.pk, source_key__isnull=True).update(
            source_key=uuid.uuid4()
        )


class Migration(migrations.Migration):
    dependencies = [
        ("Catalog", "0015_profile_email_2fa_enabled_alter_emailcode_purpose"),
    ]

    operations = [
        migrations.RunPython(fill_source_keys, migrations.RunPython.noop),
    ]
