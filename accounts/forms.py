from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import UserModel


class RegisterForm(UserCreationForm):
    class Meta:
        model = UserModel
        fields = ("username", "email", "is_private")
        widgets = {
            "username": forms.TextInput(
                attrs={"autocomplete": "username", "placeholder": "@username"}
            ),
            "email": forms.EmailInput(
                attrs={"autocomplete": "email", "placeholder": "email@example.com"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].widget.attrs.update(
            {"autocomplete": "new-password", "placeholder": "Parol"}
        )
        self.fields["password2"].widget.attrs.update(
            {"autocomplete": "new-password", "placeholder": "Parolni qayta kiriting"}
        )