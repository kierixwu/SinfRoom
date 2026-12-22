from django.urls import path, re_path
from chat import consumers

websocket_urlpatterns = [
    re_path(r"^ws/chat/(?P<room_slug>[\w-]+)/$", consumers.ClassChatConsumer.as_asgi()),
]