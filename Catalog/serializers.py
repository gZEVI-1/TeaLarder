from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.urls import reverse
from rest_framework import serializers

from .models import Tea, TeaImage
from .uploads import ensure_gallery_capacity, validate_image_upload


class TeaImageSerializer(serializers.ModelSerializer):
    image = serializers.ImageField(use_url=True)

    def validate_image(self, image):
        try:
            return validate_image_upload(image)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_tea(self, tea):
        """Нельзя прикрепить изображение к чужому сорту."""
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or user.is_superuser:
            return tea
        if tea.owner_id == user.pk:
            return tea
        if settings.DEPLOYMENT_MODE != "cloud" and tea.owner_id is None:
            return tea
        raise serializers.ValidationError("Сорт недоступен.")

    def validate(self, attrs):
        # Лимит проверяем только при создании: PATCH уже существующей
        # картинки не должен упираться в заполненную галерею.
        if self.instance is None:
            try:
                ensure_gallery_capacity(attrs["tea"])
            except DjangoValidationError as exc:
                raise serializers.ValidationError(exc.messages) from exc
        return attrs

    class Meta:
        model = TeaImage
        fields = ['id', 'tea', 'image', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class TeaSerializer(serializers.ModelSerializer):
    # allow_null=True разрешает очистить фото через PATCH {"photo": null}.
    photo = serializers.ImageField(use_url=True, required=False, allow_null=True)
    # Лёгкое превью для сетки каталога; detail-карточка берёт полный photo.
    photo_thumb = serializers.SerializerMethodField()
    # auto_now_add делает поле нередактируемым, поэтому объявляем явно:
    # без этого действия «дата создания» из десктопной админки не доедут.
    created_at = serializers.DateTimeField(required=False, allow_null=True)
    source_key = serializers.UUIDField(read_only=True)
    images = TeaImageSerializer(many=True, read_only=True)

    def get_photo_thumb(self, obj):
        if not obj.photo:
            return None
        url = reverse("tea-photo-thumb", args=[obj.pk])
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url

    def validate_photo(self, photo):
        if photo in (None, ""):
            return photo
        try:
            return validate_image_upload(photo)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    class Meta:
        model = Tea
        fields = [
            'id',
            'source_key',
            'availability',
            'name',
            'place_of_purchase',
            'description',
            'tea_type',
            'price',
            'mark',
            'year_of_harvest',
            'place_of_harvest',
            'photo',
            'photo_thumb',
            'created_at',
            'updated_at',
            'images',
        ]
        read_only_fields = ['id', 'updated_at']


class TeaImportSerializer(serializers.ModelSerializer):
    """Сорт при переносе локальной базы: обязателен стабильный ключ."""

    source_key = serializers.UUIDField()

    class Meta:
        model = Tea
        fields = [
            'source_key',
            'availability',
            'name',
            'place_of_purchase',
            'description',
            'tea_type',
            'price',
            'mark',
            'year_of_harvest',
            'place_of_harvest',
        ]
        extra_kwargs = {
            'place_of_purchase': {'required': False, 'allow_blank': True},
            'description': {'required': False, 'allow_blank': True},
        }
