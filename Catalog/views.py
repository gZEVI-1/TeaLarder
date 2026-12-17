from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse

from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticatedOrReadOnly

from PIL import Image

from shared.groups import (
    CATALOG_GROUPS,
    GROUP_LABELS,
    GROUP_TYPES,
    MAIN_TYPES,
    group_for_type,
)

from .forms import TeaUploadForm
from .images import thumb_bytes
from .models import REGIONS, TEA_TYPES, Profile, Tea, TeaImage
from .serializers import TeaImageSerializer, TeaSerializer
from .throttles import WriteRateThrottle
from .uploads import ensure_gallery_capacity, upload_allowed, validate_image_upload

from django.utils import timezone
from datetime import timedelta


# ---------------------------------------------------------------------------
# Сортировка и фильтры витрины
# ---------------------------------------------------------------------------
# Базовая сортировка «в наличии — впереди» не показывается и не подписывается:
# она всегда применяется до критериев пользователя. В критериях оставлены
# только цена, оценка и свежесть (created_at); на сайте поле называется
# «Свежесть». Свежесть — дата добавления сорта, а не дата последнего
# редактирования: правка карточки не должна поднимать её в начало.
#
# (ключ, подпись, иконка, направление по умолчанию)
SORT_OPTIONS = (
    ("created_at", "Свежесть", "refresh", "desc"),
    ("price", "Цена", "tag", "asc"),
    ("mark", "Оценка", "star", "desc"),
)

DEFAULT_SORT = ("created_at", "desc")
MAX_SORTS = 3
SORT_DEFAULTS = {
    key: direction for key, _label, _icon, direction in SORT_OPTIONS
}
SORT_LABELS = {
    key: label for key, label, _icon, _direction in SORT_OPTIONS
}
SORT_ICONS = {
    key: icon for key, _label, icon, _direction in SORT_OPTIONS
}

# Выражение для каждого поля. nulls_last=True прячет пустые значения вниз
# при любом направлении.
SORT_EXPRESSIONS = {
    "created_at": F("created_at"),
    "price": F("price"),
    "mark": F("mark"),
}

REGION_LABELS = dict(REGIONS)
TYPE_LABELS = dict(TEA_TYPES)


def _sort_params(request) -> list[tuple[str, str]]:
    """Разбирает ?sort=price,mark&dir=asc,desc в список критериев.

    Неизвестные поля отбрасываются, повторы — тоже. Пустой список заменяется
    сортировкой по умолчанию; старые ссылки на удалённые поля (название,
    наличие, тип, регион, год) просто открывают каталог по «Свежести».
    """
    raw_keys: list[str] = []
    raw_dirs: list[str] = []
    for value in request.GET.getlist("sort"):
        raw_keys.extend(part.strip() for part in value.split(",") if part.strip())
    for value in request.GET.getlist("dir"):
        raw_dirs.extend(part.strip() for part in value.split(",") if part.strip())

    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for index, key in enumerate(raw_keys):
        if key not in SORT_EXPRESSIONS or key in seen:
            continue
        direction = raw_dirs[index] if index < len(raw_dirs) else SORT_DEFAULTS[key]
        if direction not in ("asc", "desc"):
            direction = SORT_DEFAULTS[key]
        result.append((key, direction))
        seen.add(key)
        if len(result) >= MAX_SORTS:
            break
    return result or [DEFAULT_SORT]


def _filter_params(request) -> dict:
    """Разбирает фильтры витрины, поддерживая несколько значений.

    Один параметр — один вариант, поэтому ``?type=green&type=red`` даёт
    набор из двух типов; старые ссылки с одним ``type=`` работают как раньше.
    """
    available = request.GET.get("available", "").strip().lower() in (
        "1",
        "true",
        "on",
        "yes",
    )

    types = {
        value.strip()
        for value in request.GET.getlist("type")
        if value.strip() in TYPE_LABELS
    }
    group_key = request.GET.get("group", "").strip()
    if group_key not in GROUP_TYPES:
        group_key = ""
    regions = {
        value.strip()
        for value in request.GET.getlist("region")
        if value.strip()
    }
    years: set[int] = set()
    for value in request.GET.getlist("year"):
        raw = value.strip()
        if raw.isdigit():
            years.add(int(raw))
    return {
        "available": available,
        "types": types,
        "group": group_key,
        "regions": regions,
        "years": years,
    }


def _filters_active(filters: dict) -> int:
    """Сколько значений фильтров выбрано (для бейджа панели)."""
    return (
        int(bool(filters["available"]))
        + len(filters["types"])
        + int(bool(filters["group"]))
        + len(filters["regions"])
        + len(filters["years"])
    )


def _with_filters(filters: dict, **changes) -> dict:
    updated = dict(filters)
    updated.update(changes)
    return updated


def _catalog_url(sorts: list[tuple[str, str]], filters: dict) -> str:
    """Ссылка на витрину с сохранением сортировки и фильтров."""
    params: list[tuple[str, str]] = [
        ("sort", ",".join(key for key, _direction in sorts)),
        ("dir", ",".join(direction for _key, direction in sorts)),
    ]
    if filters["available"]:
        params.append(("available", "1"))
    for code in sorted(filters["types"]):
        params.append(("type", code))
    if filters["group"]:
        params.append(("group", filters["group"]))
    for code in sorted(filters["regions"]):
        params.append(("region", code))
    for year in sorted(filters["years"], reverse=True):
        params.append(("year", str(year)))
    return "?" + urlencode(params)


def _order_teas(queryset, sorts: list[tuple[str, str]]):
    # Базовая сортировка: доступные сорта всегда впереди. Она не показывается
    # в панели и не подписывается в заголовке — просто тихо применяется.
    orders = [F("availability").desc()]
    for key, direction in sorts:
        expression = SORT_EXPRESSIONS[key]
        if direction == "desc":
            orders.append(expression.desc(nulls_last=True))
        else:
            orders.append(expression.asc(nulls_last=True))
    # id — стабильный второй ключ: без него одинаковые значения «прыгают»
    # между запросами, и второй клик по тому же полю выглядит случайным.
    return queryset.order_by(*orders, "id")


def _apply_filters(queryset, filters: dict, exclude: str | None = None):
    if exclude != "available" and filters["available"]:
        queryset = queryset.filter(availability=True)
    if exclude != "type" and filters["types"]:
        queryset = queryset.filter(tea_type__in=filters["types"])
    if exclude != "group" and filters["group"]:
        queryset = queryset.filter(tea_type__in=GROUP_TYPES[filters["group"]])
    if exclude != "region" and filters["regions"]:
        queryset = queryset.filter(place_of_harvest__in=filters["regions"])
    if exclude != "year" and filters["years"]:
        queryset = queryset.filter(year_of_harvest__in=filters["years"])
    return queryset


def _filter_options(filters: dict, base_queryset=None) -> dict:
    """Варианты выпадающих списков с учётом остальных фильтров.

    Для каждого списка применяются все фильтры, кроме его собственного:
    регион не предлагает значения, которые дадут пустой результат при
    выбранном типе/годе/наличии. Повторы схлопываются по коду и подписи.
    """
    base = base_queryset if base_queryset is not None else Tea.objects.all()

    type_counts: dict[str, int] = {}
    type_rows = (
        _apply_filters(base, filters, exclude="type")
        .values("tea_type")
        .annotate(total=Count("id"))
        .order_by()
    )
    for row in type_rows:
        type_counts[row["tea_type"]] = row["total"]

    types = [
        {"key": code, "label": label, "count": type_counts[code]}
        for code, label in TEA_TYPES
        if type_counts.get(code)
    ]
    known_types = {item["key"] for item in types}
    for code in sorted(filters["types"] - known_types):
        types.append(
            {
                "key": code,
                "label": TYPE_LABELS.get(code, code),
                "count": 0,
            }
        )

    region_codes = (
        _apply_filters(base, filters, exclude="region")
        .exclude(place_of_harvest__isnull=True)
        .exclude(place_of_harvest="")
        .values_list("place_of_harvest", flat=True)
        .order_by()
        .distinct()
    )
    region_by_label: dict[str, str] = {}
    for code in region_codes:
        region_by_label.setdefault(REGION_LABELS.get(code, code), code)
    regions = [
        {"code": code, "label": label}
        for label, code in sorted(
            region_by_label.items(), key=lambda item: item[0].casefold()
        )
    ]
    known_regions = {item["code"] for item in regions}
    for code in sorted(filters["regions"] - known_regions):
        regions.append(
            {
                "code": code,
                "label": REGION_LABELS.get(code, code),
            }
        )
    regions.sort(key=lambda item: item["label"].casefold())

    year_values = {
        year
        for year in (
            _apply_filters(base, filters, exclude="year")
            .exclude(year_of_harvest__isnull=True)
            .values_list("year_of_harvest", flat=True)
            .order_by()
            .distinct()
        )
    }
    years = sorted(year_values | filters["years"], reverse=True)

    return {"types": types, "regions": regions, "years": years}


def _add_sort(
    sorts: list[tuple[str, str]], key: str
) -> list[tuple[str, str]]:
    """Первый выбранный критерий заменяет сортировку по свежести."""
    item = (key, SORT_DEFAULTS[key])
    if sorts == [DEFAULT_SORT]:
        return [item]
    return sorts + [item]


def _sort_context(sorts: list[tuple[str, str]], filters: dict) -> dict:
    """Активные критерии, доступные для добавления поля и ссылки."""
    active: list[dict] = []
    sort_fields: list[dict] = []
    all_fields: list[dict] = []
    active_keys = {key for key, _direction in sorts}

    for index, (key, direction) in enumerate(sorts):
        toggled = list(sorts)
        toggled[index] = (key, "asc" if direction == "desc" else "desc")
        remaining = sorts[:index] + sorts[index + 1:]
        if not remaining:
            remaining = [DEFAULT_SORT]
        active.append(
            {
                "key": key,
                "label": SORT_LABELS[key],
                "icon": SORT_ICONS[key],
                "direction": direction,
                "reverse": direction == "desc",
                "arrow": "▼" if direction == "desc" else "▲",
                "priority": index + 1,
                "toggle_url": _catalog_url(toggled, filters),
                "remove_url": _catalog_url(remaining, filters),
            }
        )
        all_fields.append(
            {
                "key": key,
                "label": SORT_LABELS[key],
                "icon": SORT_ICONS[key],
                "active": True,
                "direction": direction,
                "url": _catalog_url(toggled, filters),
            }
        )

    can_add = len(sorts) < MAX_SORTS
    for key, label, icon, default_direction in SORT_OPTIONS:
        if key in active_keys:
            continue
        add_url = (
            _catalog_url(_add_sort(sorts, key), filters)
            if can_add
            else ""
        )
        field = {
            "key": key,
            "label": label,
            "icon": icon,
            "active": False,
            "direction": default_direction,
            "url": add_url,
        }
        all_fields.append(field)
        if can_add:
            sort_fields.append(field)

    summary = ", ".join(
        f"{SORT_LABELS[key]} {'▼' if direction == 'desc' else '▲'}"
        for key, direction in sorts
    )
    return {
        "sorts": sorts,
        "sort_criteria": active,
        "sort_fields": sort_fields,
        "sort_options": all_fields,
        "sort_summary": summary,
        "sort_key": sorts[0][0],
        "sort_reverse": sorts[0][1] == "desc",
        "sort_default": sorts == [DEFAULT_SORT],
        "sort_reset_url": _catalog_url([DEFAULT_SORT], filters),
    }


def _filters_summary(filters: dict) -> str:
    parts = []
    if filters["available"]:
        parts.append("в наличии")
    if filters["group"]:
        parts.append(GROUP_LABELS.get(filters["group"], filters["group"]))
    if filters["types"]:
        parts.append(
            ", ".join(
                sorted(
                    (TYPE_LABELS.get(code, code) for code in filters["types"]),
                    key=str.casefold,
                )
            )
        )
    if filters["regions"]:
        parts.append(
            ", ".join(
                sorted(
                    (
                        REGION_LABELS.get(code, code)
                        for code in filters["regions"]
                    ),
                    key=str.casefold,
                )
            )
        )
    if filters["years"]:
        parts.append(
            ", ".join(str(year) for year in sorted(filters["years"], reverse=True))
        )
    return " · ".join(parts)


def _filter_context(
    filters: dict,
    options: dict,
    sorts: list[tuple[str, str]],
) -> dict:
    available_toggle = _with_filters(filters, available=not filters["available"])
    active_filters = _filters_active(filters)
    type_labels = sorted(
        (TYPE_LABELS.get(code, code) for code in filters["types"]),
        key=str.casefold,
    )
    region_labels = sorted(
        (REGION_LABELS.get(code, code) for code in filters["regions"]),
        key=str.casefold,
    )
    year_labels = [str(year) for year in sorted(filters["years"], reverse=True)]
    return {
        "filters": filters,
        "filters_summary": _filters_summary(filters),
        "filter_options": options,
        "filter_labels": {
            "types": type_labels,
            "regions": region_labels,
            "years": year_labels,
        },
        "filter_reset_urls": {
            "types": _catalog_url(sorts, _with_filters(filters, types=set())),
            "regions": _catalog_url(sorts, _with_filters(filters, regions=set())),
            "years": _catalog_url(sorts, _with_filters(filters, years=set())),
        },
        "filters_active": active_filters,
        "available_toggle_url": _catalog_url(sorts, available_toggle),
        "filters_reset_url": _catalog_url(sorts, _filter_params_empty()),
        "sort_param": ",".join(key for key, _direction in sorts),
        "dir_param": ",".join(direction for _key, direction in sorts),
        "panel_active_count": active_filters + int(sorts != [DEFAULT_SORT]),
    }


def _filter_params_empty() -> dict:
    return {
        "available": False,
        "types": set(),
        "group": "",
        "regions": set(),
        "years": set(),
    }


def _reject_demo_write(user) -> None:
    profile = getattr(user, "profile", None)
    if profile is not None and profile.is_demo:
        raise PermissionDenied("Демо-аккаунт доступен только для просмотра.")


class TeaViewSet(viewsets.ModelViewSet):
    # prefetch_related убирает N+1 при сериализации вложенной галереи.
    queryset = Tea.objects.prefetch_related('images').all()
    serializer_class = TeaSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    # Чтение не ограничиваем, запись — да: она создаёт записи и файлы.
    throttle_classes = [WriteRateThrottle]

    def get_queryset(self):
        return _visible_teas(self.request.user).prefetch_related('images')

    def perform_create(self, serializer):
        _reject_demo_write(self.request.user)
        # Владельца нельзя подменить через API: он всегда текущий пользователь.
        if self.request.user.is_authenticated:
            serializer.save(owner=self.request.user)
        else:
            serializer.save()

    def perform_update(self, serializer):
        _reject_demo_write(self.request.user)
        serializer.save()

    def perform_destroy(self, instance):
        _reject_demo_write(self.request.user)
        instance.delete()

    @action(detail=False, methods=['get'])
    def available(self, request):
        available_teas = self.get_queryset().filter(availability=True)
        serializer = self.get_serializer(available_teas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def unavailable(self, request):
        unavailable_teas = self.get_queryset().filter(availability=False)
        serializer = self.get_serializer(unavailable_teas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def new(self, request):
        new_teas = self.get_queryset().filter(availability=True, created_at__gte=timezone.now() - timedelta(days=30))
        serializer = self.get_serializer(new_teas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def available_old(self, request):
        old_teas = self.get_queryset().filter(availability=True, created_at__lt=timezone.now() - timedelta(days=90))
        serializer = self.get_serializer(old_teas, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class TeaImageViewSet(viewsets.ModelViewSet):
    """Галерея сорта для десктопной админки (inline TeaImage в Django Admin).

    Список фильтруется по ``?tea=<id>``; создание — multipart с полями
    ``tea`` и ``image``. Пагинация не нужна: изображений у сорта немного.
    """

    serializer_class = TeaImageSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    throttle_classes = [WriteRateThrottle]
    pagination_class = None

    def get_queryset(self):
        queryset = (
            TeaImage.objects.select_related('tea')
            .filter(tea__in=_visible_teas(self.request.user))
            .order_by('id')
        )
        tea_id = self.request.query_params.get('tea')
        if tea_id in (None, ''):
            return queryset
        try:
            tea_id = int(tea_id)
        except (TypeError, ValueError):
            return queryset.none()
        return queryset.filter(tea_id=tea_id)

    def perform_create(self, serializer):
        _reject_demo_write(self.request.user)
        serializer.save()

    def perform_update(self, serializer):
        _reject_demo_write(self.request.user)
        serializer.save()

    def perform_destroy(self, instance):
        _reject_demo_write(self.request.user)
        instance.delete()


def _visible_teas(user):
    """Сорта, которые пользователь вправе видеть в API и админке.

    В облаке чужое не видно никогда. В локальном и серверном режимах
    незанятые записи (до claim_catalog) остаются доступны владельцу
    инсталляции — иначе первый запуск без аккаунта не покажет каталог.
    """
    queryset = Tea.objects.all()
    if settings.DEPLOYMENT_MODE == "cloud":
        # В облаке даже superuser в клиентском API видит только свой каталог:
        # иначе владелец получал бы demo-аккаунт в своей витрине. Полный
        # доступ остаётся в Django Admin.
        if not user.is_authenticated:
            return queryset.none()
        return queryset.filter(owner=user)
    if settings.DEPLOYMENT_MODE == "local":
        # Локальная установка — одна коллекция на машине; отдельные аккаунты
        # здесь нужны для переноса, а не для разделения.
        return queryset
    if user.is_superuser:
        return queryset
    if not user.is_authenticated:
        return queryset
    return queryset.filter(Q(owner=user) | Q(owner__isnull=True))


def _is_catalog_owner(user, public_profile=None):
    """Смотрит ли пользователь свой каталог: только ему показываем загрузку фото."""
    if not user.is_authenticated:
        return False
    if public_profile is None:
        return True
    return user == public_profile.user


def _thumb_tea_or_404(request, pk):
    """Сорт, чьё превью можно показать этому пользователю."""
    tea = get_object_or_404(
        Tea.objects.select_related("owner__profile"), pk=pk
    )
    if _visible_teas(request.user).filter(pk=tea.pk).exists():
        return tea
    owner = tea.owner
    profile = getattr(owner, "profile", None) if owner else None
    if owner and owner.is_active and profile and profile.showcase_enabled:
        return tea
    raise Http404("Фото недоступно.")


def tea_photo_thumb_view(request, pk):
    """Лёгкое превью для сетки каталога; в карточке — полноразмерное фото."""
    tea = _thumb_tea_or_404(request, pk)
    if not tea.photo:
        raise Http404("У сорта нет фото.")
    try:
        data = thumb_bytes(tea, settings.MEDIA_ROOT)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise Http404("Фото повреждено.")
    response = HttpResponse(data, content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=86400"
    response["Content-Length"] = str(len(data))
    return response


def _catalog_context(
    request,
    base_queryset,
    *,
    home_url,
    catalog_url,
    detail_url_name,
    public_profile=None,
):
    """Общий контекст витрины: фильтры, сортировка и ссылки пространства."""
    sorts = _sort_params(request)
    filters = _filter_params(request)
    teas = list(_order_teas(_apply_filters(base_queryset, filters), sorts))
    context = {
        "teas": teas,
        "total": len(teas),
        "home_url": home_url,
        "catalog_url": catalog_url,
        "detail_url_name": detail_url_name,
        "public_profile": public_profile,
        "is_catalog_owner": _is_catalog_owner(request.user, public_profile),
    }
    context.update(_sort_context(sorts, filters))
    context.update(
        _filter_context(
            filters,
            _filter_options(filters, base_queryset),
            sorts,
        )
    )
    return context


def index_view(request):
    """Витрина: фильтры, несколько критериев сортировки, готовая галерея."""
    if settings.DEPLOYMENT_MODE == "cloud":
        demo = (
            Profile.objects.filter(is_demo=True, showcase_enabled=True)
            .select_related("user")
            .first()
        )
        return render(
            request,
            "catalog/landing.html",
            {
                "home_url": "/",
                "catalog_url": "/catalog/",
                "hide_catalog_nav": True,
                "demo_url": f"/u/{demo.public_id}/" if demo else "",
            },
        )
    context = _catalog_context(
        request,
        Tea.objects.prefetch_related("images").all(),
        home_url=reverse("index"),
        catalog_url=reverse("types"),
        detail_url_name="detail",
    )
    return render(request, "catalog/index.html", context)


@lru_cache(maxsize=1)
def _type_images_version() -> str:
    """Метка версии картинок разделов для сброса кеша браузера.

    Имена файлов в ``static/catalog/types`` не меняются, а nginx отдаёт их с
    недельным Cache-Control. После замены снимков старый URL оставался бы в
    кеше браузера, поэтому к ссылке добавляется mtime самой свежей картинки:
    при следующей выкладке метка меняется и браузер берёт файл заново.
    """
    folder = (
        Path(settings.BASE_DIR)
        / "Catalog"
        / "static"
        / "catalog"
        / "types"
    )
    try:
        newest = max(path.stat().st_mtime for path in folder.glob("*.jpg"))
    except (OSError, ValueError):
        return ""
    return str(int(newest))


def _type_image_url(key: str) -> str:
    """URL картинки раздела с меткой версии для сброса кеша."""
    url = static(f"catalog/types/{key}.jpg")
    version = _type_images_version()
    return f"{url}?v={version}" if version else url


def _types_context(base_queryset, *, home_url, catalog_url, public_profile=None):
    stats = {
        key: {"total": 0, "available": 0}
        for key, _label, _types in MAIN_TYPES
    }
    rows = (
        base_queryset.values("tea_type")
        .annotate(
            total=Count("id"),
            available=Count("id", filter=Q(availability=True)),
        )
        .order_by()
    )
    for row in rows:
        group = group_for_type(row["tea_type"])
        bucket = stats.get(group)
        if bucket is None:
            continue
        bucket["total"] += row["total"]
        bucket["available"] += row["available"]

    groups = []
    for key, label, _types in CATALOG_GROUPS:
        data = stats[key]
        if not data["total"]:
            continue
        groups.append(
            {
                "key": key,
                "label": label,
                "image": _type_image_url(key),
                "total": data["total"],
                "available": data["available"],
                "url": f"{home_url}?group={key}",
            }
        )

    total = sum(data["total"] for data in stats.values())
    available = sum(data["available"] for data in stats.values())

    # Восьмой слот обзора — «Все сорта»: карточка-переход к полной витрине.
    # После снятия «Матчи» разделов семь, и она закрывает второй ряд.
    if groups:
        groups.append(
            {
                "key": "all",
                "label": "Все сорта",
                "image": _type_image_url("all"),
                "total": total,
                "available": available,
                "url": home_url,
                "is_all": True,
            }
        )

    return {
        "groups": groups,
        "total": total,
        "available": available,
        "unavailable": total - available,
        "home_url": home_url,
        "catalog_url": catalog_url,
        "public_profile": public_profile,
    }


def types_view(request):
    """Обзор каталога: распределение по основным группам, без конкретных сортов."""
    if settings.DEPLOYMENT_MODE == "cloud":
        if not request.user.is_authenticated:
            return redirect("index")
        base = Tea.objects.filter(owner=request.user)
    else:
        base = Tea.objects.all()
    context = _types_context(
        base,
        home_url=reverse("index"),
        catalog_url=reverse("types"),
    )
    context["is_catalog_owner"] = _is_catalog_owner(request.user)
    return render(request, "catalog/types.html", context)


def _public_profile_or_404(request, public_id):
    profile = get_object_or_404(
        Profile.objects.select_related("user"),
        public_id=public_id,
        user__is_active=True,
    )
    if not profile.showcase_enabled and request.user != profile.user:
        raise Http404("Витрина выключена.")
    return profile


def public_index_view(request, public_id):
    profile = _public_profile_or_404(request, public_id)
    base = Tea.objects.filter(owner=profile.user).prefetch_related("images")
    context = _catalog_context(
        request,
        base,
        home_url=f"/u/{public_id}/",
        catalog_url=f"/u/{public_id}/catalog/",
        detail_url_name="public_detail",
        public_profile=profile,
    )
    return render(request, "catalog/index.html", context)


def public_types_view(request, public_id):
    profile = _public_profile_or_404(request, public_id)
    base = Tea.objects.filter(owner=profile.user)
    context = _types_context(
        base,
        home_url=f"/u/{public_id}/",
        catalog_url=f"/u/{public_id}/catalog/",
        public_profile=profile,
    )
    context["hide_type_stats"] = True
    context["is_catalog_owner"] = _is_catalog_owner(request.user, profile)
    return render(request, "catalog/types.html", context)


@login_required
def upload_view(request):
    """Загрузка обложки и галереи сорта: доступна владельцу каталога."""
    initial = {}
    preset_tea = (request.GET.get("tea") or "").strip()
    if preset_tea.isdigit():
        initial["tea_id"] = int(preset_tea)
    form = TeaUploadForm(
        request.POST or None,
        request.FILES or None,
        initial=initial,
    )
    tea = None
    result = None
    available = _visible_teas(request.user)

    if request.method != "POST" and initial:
        # Из карточки сорта приходит готовый ID: сразу показываем текущую
        # обложку и размер галереи, чтобы не искать номер руками.
        tea = available.filter(pk=initial["tea_id"]).first()

    upload_blocked = request.method == "POST" and not upload_allowed(request.user)
    if upload_blocked:
        form.add_error(
            None,
            "Слишком много загрузок за час. Попробуйте позже.",
        )
    elif request.method == "POST" and form.is_valid():
        tea = available.filter(pk=form.cleaned_data["tea_id"]).first()
        if tea is None:
            form.add_error(
                "tea_id",
                f"Сорт с ID {form.cleaned_data['tea_id']} не найден.",
            )
        else:
            cover = form.cleaned_data.get("photo")
            cover_saved = False
            if cover:
                tea.photo = cover
                tea.save()
                cover_saved = True

            created = 0
            skipped: list[str] = []
            for upload in request.FILES.getlist("images"):
                try:
                    validate_image_upload(upload)
                    ensure_gallery_capacity(tea)
                except forms.ValidationError:
                    skipped.append(upload.name)
                    continue
                TeaImage.objects.create(tea=tea, image=upload)
                created += 1

            result = {
                "cover": cover_saved,
                "created": created,
                "skipped": skipped,
            }

    return render(
        request,
        "catalog/upload.html",
        {
            "form": form,
            "tea": tea,
            "result": result,
            "gallery_count": tea.images.count() if tea else 0,
            "home_url": reverse("index"),
            "catalog_url": reverse("types"),
        },
    )


def detail_view(request, pk):
    """Витрина: детальная страница сорта."""
    if settings.DEPLOYMENT_MODE == "cloud":
        if not request.user.is_authenticated:
            return redirect("index")
        tea = get_object_or_404(Tea, pk=pk, owner=request.user)
    else:
        tea = get_object_or_404(Tea, pk=pk)
    return render(
        request,
        "catalog/tea_detail.html",
        {
            "tea": tea,
            "home_url": reverse("index"),
            "catalog_url": reverse("types"),
            "is_catalog_owner": _is_catalog_owner(request.user),
        },
    )


def public_detail_view(request, public_id, pk):
    profile = _public_profile_or_404(request, public_id)
    tea = get_object_or_404(Tea, pk=pk, owner=profile.user)
    return render(
        request,
        "catalog/tea_detail.html",
        {
            "tea": tea,
            "home_url": f"/u/{public_id}/",
            "catalog_url": f"/u/{public_id}/catalog/",
            "public_profile": profile,
            "is_catalog_owner": _is_catalog_owner(request.user, profile),
        },
    )
