from django.conf import settings
from django.db import models


class GameRoom(models.Model):
    GAME_CHOICES = [
        ("chess", "Shaxmat"),
        ("uno", "UNO"),
        ("mafia", "Mafiya"),
    ]

    code = models.CharField(max_length=12, unique=True)
    game_type = models.CharField(max_length=16, choices=GAME_CHOICES)
    host = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="hosted_rooms",
    )
    players = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="game_rooms",
        blank=True,
    )
    state = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_game_type_display()} ({self.code})"