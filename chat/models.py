from django.conf import settings
from django.db import models
from django.utils.text import slugify


class ChatRoom(models.Model):
    ROOM_CLASS = "class"
    ROOM_GROUP = "group"
    ROOM_DIRECT = "direct"

    ROOM_TYPES = [
        (ROOM_CLASS, "Class"),
        (ROOM_GROUP, "Group"),
        (ROOM_DIRECT, "Direct"),
    ]

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    avatar = models.ImageField(upload_to="chat_avatars/", blank=True, null=True)
    room_type = models.CharField(max_length=16, choices=ROOM_TYPES, default=ROOM_GROUP)
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="chat_rooms",
        blank=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_chat_rooms",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.slug})"


class DirectChat(models.Model):
    """Ikki foydalanuvchi o'rtasidagi OneToOne shaxsiy chat."""

    user_low = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="direct_chats_low",
    )
    user_high = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="direct_chats_high",
    )
    room = models.OneToOneField(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="direct_pair",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user_low", "user_high"],
                name="unique_direct_chat_pair",
            )
        ]

    @classmethod
    def get_or_create_for_users(cls, user_a, user_b):
        if user_a.id == user_b.id:
            raise ValueError("O'zingiz bilan shaxsiy chat ochib bo'lmaydi.")
        low, high = (user_a, user_b) if user_a.id < user_b.id else (user_b, user_a)
        pair = cls.objects.select_related("room").filter(user_low=low, user_high=high).first()
        if pair:
            return pair.room, False

        slug = slugify(f"dm-{low.id}-{high.id}")
        room, _ = ChatRoom.objects.get_or_create(
            slug=slug,
            defaults={
                "name": f"{low.username} & {high.username}",
                "room_type": ChatRoom.ROOM_DIRECT,
                "created_by": user_a,
            },
        )
        room.members.add(low, high)
        pair = cls.objects.create(user_low=low, user_high=high, room=room)
        return room, True


class Message(models.Model):
    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="messages",
        null=True,
        blank=True,
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_messages",
    )
    text = models.TextField()
    edited_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.sender.username}: {self.text[:30]}"


class RoomReadState(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="room_read_states")
    room = models.ForeignKey(ChatRoom, on_delete=models.CASCADE, related_name="read_states")
    last_read_message = models.ForeignKey(
        Message,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "room")