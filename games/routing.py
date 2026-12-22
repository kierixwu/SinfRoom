from django.urls import path
from games import consumers

websocket_urlpatterns = [
    path("ws/games/<str:code>/", consumers.GameConsumer.as_asgi()),
]
