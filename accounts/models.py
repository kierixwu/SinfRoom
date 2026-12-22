from django.contrib.auth.models import AbstractUser
from django.db import models


class UserModel(AbstractUser):
    bio = models.CharField(max_length=200, blank=True)
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)
    is_private = models.BooleanField(default=False)


class Follow(models.Model):
    follower = models.ForeignKey(UserModel, related_name="following", on_delete=models.CASCADE)
    following = models.ForeignKey(UserModel, related_name="followers", on_delete=models.CASCADE)
    is_accepted = models.BooleanField(default=True)

    class Meta:
        unique_together = ("follower", "following")