from django.urls import path
from games import views

app_name = "games"

urlpatterns = [
    path("", views.lobby_view, name="lobby"),
    path("<str:code>/", views.room_view, name="room"),
]