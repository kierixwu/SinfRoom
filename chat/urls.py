from django.urls import path
from . import views

app_name = "chat"

urlpatterns = [
    path("", views.class_chat_view, name="room"),
    path("groups/create/", views.create_group_view, name="create_group"),
    path("groups/<slug:room_slug>/edit/", views.edit_group_view, name="edit_group"),
]