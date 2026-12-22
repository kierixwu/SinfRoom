from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Follow, UserModel


@admin.register(UserModel)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ("SinfRoom akkaunti", {"fields": ("bio", "avatar", "is_private")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("SinfRoom akkaunti", {"fields": ("bio", "avatar", "is_private")}),
    )
    list_display = ("username", "email", "is_private", "is_staff")


admin.site.register(Follow)