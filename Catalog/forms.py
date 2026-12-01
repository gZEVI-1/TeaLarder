"""Служебная форма загрузки изображений сорта."""

from django import forms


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
