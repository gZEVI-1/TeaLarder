"""Формы веб-входа, регистрации и кабинета (этап 7)."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

User = get_user_model()


class LoginForm(forms.Form):
    email = forms.EmailField(
        label="E-mail",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "autocomplete": "email",
                "autofocus": True,
                "placeholder": "you@example.com",
            }
        ),
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "current-password"}
        ),
    )


class RegisterForm(forms.Form):
    email = forms.EmailField(
        label="E-mail",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "autocomplete": "email",
                "autofocus": True,
            }
        ),
    )
    display_name = forms.CharField(
        label="Имя (необязательно)",
        required=False,
        max_length=80,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Если пусто — часть e-mail до @",
            }
        ),
    )
    password1 = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )
    password2 = forms.CharField(
        label="Повторите пароль",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "new-password"}
        ),
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("Аккаунт с таким e-mail уже существует.")
        return email

    def clean(self):
        cleaned = super().clean()
        first = cleaned.get("password1")
        second = cleaned.get("password2")
        if first and second and first != second:
            self.add_error("password2", "Пароли не совпадают.")
        if first and not self.errors:
            try:
                validate_password(first)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned


class VerifyForm(forms.Form):
    email = forms.EmailField(widget=forms.HiddenInput)
    purpose = forms.CharField(widget=forms.HiddenInput, initial="verify")
    code = forms.CharField(
        label="Код из письма",
        max_length=6,
        widget=forms.TextInput(
            attrs={"class": "form-control", "inputmode": "numeric"}
        ),
    )


class TwoFactorLoginForm(forms.Form):
    challenge = forms.CharField(widget=forms.HiddenInput)
    code = forms.CharField(
        label="Код из приложения или из письма",
        max_length=16,
        widget=forms.TextInput(
            attrs={"class": "form-control", "inputmode": "numeric"}
        ),
    )


class EmailTwoFactorForm(forms.Form):
    password = forms.CharField(
        label="Пароль для отключения",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": "current-password"}
        ),
    )


class AccountForm(forms.Form):
    display_name = forms.CharField(
        label="Имя",
        required=False,
        max_length=80,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    public_id = forms.CharField(
        label="Публичный ID",
        max_length=32,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    showcase_enabled = forms.BooleanField(
        label="Публичная витрина",
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )


class TwoFactorConfirmForm(forms.Form):
    code = forms.CharField(
        label="Код из приложения",
        max_length=6,
        widget=forms.TextInput(
            attrs={"class": "form-control", "inputmode": "numeric"}
        ),
    )


class TwoFactorDisableForm(forms.Form):
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )
    code = forms.CharField(
        label="Код 2FA или резервный код",
        max_length=16,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )


class PasswordForm(forms.Form):
    current_password = forms.CharField(
        label="Текущий пароль",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )
    new_password1 = forms.CharField(
        label="Новый пароль",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )
    new_password2 = forms.CharField(
        label="Повторите новый пароль",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )

    def clean(self):
        cleaned = super().clean()
        first = cleaned.get("new_password1")
        second = cleaned.get("new_password2")
        if first and second and first != second:
            self.add_error("new_password2", "Пароли не совпадают.")
        if first and not self.errors:
            try:
                validate_password(first)
            except ValidationError as exc:
                self.add_error("new_password1", exc)
        return cleaned
