from django.db import transaction
from django.db.models.signals import post_delete, post_save

from accounts.models import Follow, UserModel
from feed.cache import invalidate
from feed.models import Comment, Post


def refresh_feed(sender, update_fields=None, **kwargs):
    # Har bir login last_login ni saqlaydi: bunda kesh o'chmasin
    if update_fields and set(update_fields) == {"last_login"}:
        return
    transaction.on_commit(invalidate)


for model in (Post, Comment, Follow, UserModel):
    post_save.connect(refresh_feed, sender=model, dispatch_uid=f"feed_save_{model.__name__}")
    post_delete.connect(refresh_feed, sender=model, dispatch_uid=f"feed_delete_{model.__name__}")
