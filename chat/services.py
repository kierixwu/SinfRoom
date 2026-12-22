from django.contrib.auth import get_user_model
from django.utils.text import slugify

from .models import ChatRoom, DirectChat

User = get_user_model()


def get_mutual_users(user):
    """
    O'zaro obuna bo'lgan foydalanuvchilarni qaytaradi.
    Eslatma: accounts ilovangizdagi Follow model nomiga moslang.
    """
    try:
        from accounts.models import Follow

        following_ids = set(
            Follow.objects.filter(follower=user).values_list("following_id", flat=True)
        )
        follower_ids = set(
            Follow.objects.filter(following=user).values_list("follower_id", flat=True)
        )
        mutual_ids = following_ids & follower_ids
        return list(User.objects.filter(id__in=mutual_ids).order_by("username"))
    except Exception:
        # Agar Follow modeli boshqa nomda bo'lsa, vaqtincha bo'sh ro'yxat emas,
        # loyihadagi M2M maydonni shu yerga ulang.
        return []


def are_mutual_followers(user_a, user_b) -> bool:
    if user_a.id == user_b.id:
        return False
    mutual_ids = {u.id for u in get_mutual_users(user_a)}
    return user_b.id in mutual_ids


def get_or_create_sinf_room(user=None):
    room, _ = ChatRoom.objects.get_or_create(
        slug="sinf",
        defaults={
            "name": "Sinf Chat",
            "room_type": ChatRoom.ROOM_CLASS,
            "created_by": user,
        },
    )
    return room


def create_group_room(creator, name: str, member_ids: list[int]):
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Guruh nomi bo'sh bo'lmasin.")

    base_slug = slugify(f"grp-{clean_name}") or "grp"
    slug = base_slug
    idx = 1
    while ChatRoom.objects.filter(slug=slug).exists():
        idx += 1
        slug = f"{base_slug}-{idx}"

    room = ChatRoom.objects.create(
        name=clean_name,
        slug=slug,
        room_type=ChatRoom.ROOM_GROUP,
        created_by=creator,
    )
    members = list(User.objects.filter(id__in=set(member_ids or [])))
    room.members.add(creator, *members)
    return room