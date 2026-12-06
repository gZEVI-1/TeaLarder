"""Служебная форма загрузки изображений сорта."""

from django import forms

from .uploads import validate_image_upload


class TeaUploadForm(forms.Form):
    tea_id = forms.IntegerField(
        min_value=1,
        label="ID чая",
        widget=forms.NumberInput(
            attrs={
                "placeholder": "Например, 42",
                "autofocus": True,
                "inputmode": "numeric",
            }
        ),
    )
    photo = forms.ImageField(
        required=False,
        label="Обложка",
        widget=forms.ClearableFileInput(attrs={"accept": "image/*"}),
    )

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if not photo:
            return photo
        return validate_image_upload(photo)
