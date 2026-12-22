from django.urls import path
from . import views

app_name = "chat"

urlpatterns = [
    path("", views.class_chat_view, name="room"),
    path("messages/", views.chat_messages_api, name="messages_api"),
    path("send/", views.chat_send_api, name="send_api"),
    path("messages/<int:msg_id>/edit/", views.edit_message_api, name="edit_message"),
    path("messages/<int:msg_id>/delete/", views.delete_message_api, name="delete_message"),
    path("groups/create/", views.create_group_view, name="create_group"),
    path("groups/<slug:room_slug>/edit/", views.edit_group_view, name="edit_group"),
    path("groups/<slug:room_slug>/leave/", views.leave_group_api, name="leave_group"),
    path("groups/<slug:room_slug>/delete/", views.delete_group_api, name="delete_group"),
    path("dm/start/", views.start_dm_api, name="start_dm"),
]