from django.contrib.auth.forms import UserCreationForm
from .models import UserModel


class RegisterForm(UserCreationForm):
    class Meta:
        model = UserModel
        fields = ("username", "email", "is_private")