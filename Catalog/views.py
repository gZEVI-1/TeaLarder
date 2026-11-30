from django.db.models import F
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, render

from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticatedOrReadOnly

from .models import Tea, TeaImage
from .serializers import TeaImageSerializer, TeaSerializer

from django.utils import timezone
from datetime import timedelta


# ---------------------------------------------------------------------------
# Сортировка витрины
# ---------------------------------------------------------------------------
# Набор полей, подписи, иконки и направление по умолчанию повторяют боковую
# панель desktop_showcase.py и колонки desktop_table.py — каталог во всех
# трёх интерфейсах сортируется одинаково.
#
# (ключ, подпись, иконка, направление по умолчанию)
SORT_OPTIONS = (
    ("created_at", "Сначала новые", "calendar", "desc"),
    ("name", "Название", "leaf", "asc"),
    ("tea_type", "Тип чая", "cup", "asc"),
    ("price", "Цена", "tag", "asc"),
    ("mark", "Оценка", "star", "desc"),
    ("year_of_harvest", "Год сбора", "clock", "desc"),
    ("place_of_harvest", "Регион", "pin", "asc"),
    ("availability", "Наличие", "check", "desc"),
)

DEFAULT_SORT = "created_at"
SORT_DEFAULTS = {
    key: direction for key, _label, _icon, direction in SORT_OPTIONS
}
SORT_LABELS = {
    key: label for key, label, _icon, _direction in SORT_OPTIONS
}

# Выражение для каждого поля. Lower() даёт регистронезависимый порядок для
# кириллицы, nulls_last=True прячет пустые значения вниз при любом направлении —
# ровно как в десктопной таблице.
SORT_EXPRESSIONS = {
    "created_at": F("created_at"),
    "name": Lower("name"),
    "tea_type": Lower("tea_type"),
    "price": F("price"),
    "mark": F("mark"),
    "year_of_harvest": F("year_of_harvest"),
    "place_of_harvest": Lower("place_of_harvest"),
    "availability": F("availability"),
}


def _sort_params(request) -> tuple[str, str]:
    """Разбирает ?sort= и ?dir=, подставляя безопасные значения по умолчанию."""
    key = request.GET.get("sort", DEFAULT_SORT)
    if key not in SORT_EXPRESSIONS:
        key = DEFAULT_SORT
    direction = request.GET.get("dir", SORT_DEFAULTS[key])
    if direction not in ("asc", "desc"):
        direction = SORT_DEFAULTS[key]
    return key, direction


def _order_teas(queryset, key: str, direction: str):
    expression = SORT_EXPRESSIONS[key]
    if direction == "desc":
        order = expression.desc(nulls_last=True)
    else:
        order = expression.asc(nulls_last=True)
    # id — стабильный второй ключ: без него одинаковые значения «прыгают»
    # между запросами, и второй клик по тому же полю выглядит случайным.
    return queryset.order_by(order, "id")


def _sort_links(key: str, direction: str) -> list[dict]:
    """Пункты боковой панели: активный пункт переворачивает направление."""
    links = []
    for option_key, label, icon, default in SORT_OPTIONS:
        active = option_key == key
        if active:
            next_direction = "asc" if direction == "desc" else "desc"
        else:
            next_direction = default
        links.append(
            {
                "key": option_key,
                "label": label,
                "icon": icon,
                "active": active,
                "direction": direction if active else default,
                "url": f"?sort={option_key}&dir={next_direction}",
            }
        )
    return links


class TeaViewSet(viewsets.ModelViewSet):
    # prefetch_related убирает N+1 при сериализации вложенной галереи.
    queryset = Tea.objects.prefetch_related('images').all()
    serializer_class = TeaSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]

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
    pagination_class = None

    def get_queryset(self):
        queryset = TeaImage.objects.select_related('tea').order_by('id')
        tea_id = self.request.query_params.get('tea')
        if tea_id in (None, ''):
            return queryset
        try:
            tea_id = int(tea_id)
        except (TypeError, ValueError):
            return queryset.none()
        return queryset.filter(tea_id=tea_id)


def index_view(request):
    """Витрина: сортируемый список сортов (галерею подтягиваем заранее)."""
    key, direction = _sort_params(request)
    teas = list(
        _order_teas(
            Tea.objects.prefetch_related("images").all(),
            key,
            direction,
        )
    )
    return render(
        request,
        "catalog/index.html",
        {
            "teas": teas,
            "total": len(teas),
            "sort_key": key,
            "sort_reverse": direction == "desc",
            "sort_label": SORT_LABELS[key],
            "sort_options": _sort_links(key, direction),
            "direction_links": {
                "asc": f"?sort={key}&dir=asc",
                "desc": f"?sort={key}&dir=desc",
            },
        },
    )


def detail_view(request, pk):
    """Витрина: детальная страница сорта."""
    tea = get_object_or_404(Tea, pk=pk)
    return render(request, "catalog/tea_detail.html", {"tea": tea})
