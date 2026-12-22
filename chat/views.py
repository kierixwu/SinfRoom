import uuid

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .models import ChatRoom, DirectChat, Message, RoomReadState

User = get_user_model()


def _get_mutual_users(user):
    """O'zaro obuna bo'lgan foydalanuvchilarni qaytaradi."""
    try:
        from accounts.models import Follow

        if hasattr(Follow, "status"):
            following_ids = set(
                Follow.objects.filter(follower=user, status="accepted").values_list("following_id", flat=True)
            )
            follower_ids = set(
                Follow.objects.filter(following=user, status="accepted").values_list("follower_id", flat=True)
            )
        elif hasattr(Follow, "is_accepted"):
            following_ids = set(
                Follow.objects.filter(follower=user, is_accepted=True).values_list("following_id", flat=True)
            )
            follower_ids = set(
                Follow.objects.filter(following=user, is_accepted=True).values_list("follower_id", flat=True)
            )
        else:
            following_ids = set(
                Follow.objects.filter(follower=user).values_list("following_id", flat=True)
            )
            follower_ids = set(
                Follow.objects.filter(following=user).values_list("follower_id", flat=True)
            )

        mutual_ids = following_ids & follower_ids
        return list(User.objects.filter(id__in=mutual_ids).order_by("username"))
    except Exception:
        return []


def _get_or_create_sinf_room(user):
    room, _ = ChatRoom.objects.get_or_create(
        slug="sinf",
        defaults={
            "name": "Sinf Chat",
            "room_type": ChatRoom.ROOM_CLASS,
            "created_by": user,
        },
    )
    return room


def _safe_avatar_url(obj):
    avatar = getattr(obj, "avatar", None)
    if not avatar:
        return ""
    try:
        return avatar.url
    except Exception:
        return ""


def _broadcast_room_event(room_slug, payload):
    channel_layer = get_channel_layer()
    if not channel_layer:
        return
    async_to_sync(channel_layer.group_send)(
        f"chat_{room_slug}",
        {
            "type": "room_event",
            "payload": payload,
        },
    )


@login_required
def class_chat_view(request):
    room_slug = (request.GET.get("room") or "sinf").strip()
    sinf_room = _get_or_create_sinf_room(request.user)

    if room_slug in ("", "sinf", "class"):
        current_room = sinf_room
        room_slug = "sinf"
    else:
        current_room = get_object_or_404(ChatRoom, slug=room_slug)
        if current_room.room_type != ChatRoom.ROOM_CLASS:
            if not current_room.members.filter(id=request.user.id).exists():
                current_room = sinf_room
                room_slug = "sinf"

    group_rooms_qs = (
        ChatRoom.objects.filter(room_type=ChatRoom.ROOM_GROUP, members=request.user)
        .prefetch_related("members")
        .order_by("name")
    )
    group_rooms = []
    for grp in group_rooms_qs:
        grp.is_owner = grp.created_by_id == request.user.id
        group_rooms.append(grp)

    mutual_users_qs = _get_mutual_users(request.user)
    direct_pairs = (
        DirectChat.objects.select_related("room", "user_low", "user_high")
        .filter(Q(user_low=request.user) | Q(user_high=request.user))
    )

    pair_by_other_id = {}
    existing_dm_items = []
    for pair in direct_pairs:
        other = pair.user_high if pair.user_low_id == request.user.id else pair.user_low
        pair_by_other_id[other.id] = pair.room.slug
        existing_dm_items.append({"user": other, "room_slug": pair.room.slug})

    # Avval yaratilgan DM chatlar obuna bekor bo'lsa ham ro'yxatda qoladi
    mutual_users = list(existing_dm_items)
    seen_ids = set(pair_by_other_id.keys())
    for u in mutual_users_qs:
        if u.id not in seen_ids:
            mutual_users.append({"user": u, "room_slug": ""})

    room_name = current_room.name
    room_avatar_url = ""
    if current_room.room_type == ChatRoom.ROOM_DIRECT:
        pair = getattr(current_room, "direct_pair", None)
        if pair:
            other = pair.user_high if pair.user_low_id == request.user.id else pair.user_low
            room_name = f"@{other.username}"
            room_avatar_url = _safe_avatar_url(other)
    elif current_room.room_type == ChatRoom.ROOM_GROUP:
        room_avatar_url = _safe_avatar_url(current_room)

    messages = list(
        Message.objects.filter(room=current_room)
        .select_related("sender")
        .order_by("created_at", "id")[:100]
    )

    read_state = RoomReadState.objects.filter(user=request.user, room=current_room).first()
    last_read_id = read_state.last_read_message_id if read_state else 0

    unread_messages = [
        m for m in messages
        if m.sender_id != request.user.id and (not last_read_id or m.id > last_read_id)
    ]
    unread_count = len(unread_messages)
    first_unread_id = unread_messages[0].id if unread_messages else 0

    search_q = (request.GET.get("q") or "").strip().lstrip("@")
    users_qs = User.objects.exclude(id=request.user.id)
    if search_q:
        users_qs = users_qs.filter(username__icontains=search_q)
    users = list(users_qs.order_by("username"))

    is_group_room = current_room.room_type == ChatRoom.ROOM_GROUP
    is_room_owner = is_group_room and (current_room.created_by_id == request.user.id)

    return render(
        request,
        "room.html",
        {
            "room": {"name": room_name, "code": current_room.slug},
            "rooms": group_rooms,
            "current_room": current_room.slug,
            "room_name": room_name,
            "room_avatar_url": room_avatar_url,
            "is_group_room": is_group_room,
            "is_room_owner": is_room_owner,
            "group_rooms": group_rooms,
            "mutual_users": mutual_users,
            "users": users,
            "messages": messages,
            "last_read_id": last_read_id or 0,
            "unread_count": unread_count,
            "first_unread_id": first_unread_id,
            "active_page": "chat",
        },
    )


@login_required
@require_POST
def create_group_view(request):
    name = (request.POST.get("name") or "").strip()
    if not name:
        return JsonResponse({"ok": False, "error": "Guruh nomini kiriting."}, status=400)

    raw_members = request.POST.getlist("members")
    member_ids = set()
    for item in raw_members:
        for part in str(item).split(","):
            part = part.strip()
            if part.isdigit():
                member_ids.add(int(part))
    member_ids.add(request.user.id)

    base_slug = slugify(name) or "group"
    slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"

    create_kwargs = {
        "name": name[:120],
        "slug": slug,
        "room_type": ChatRoom.ROOM_GROUP,
        "created_by": request.user,
    }
    if "avatar" in request.FILES and hasattr(ChatRoom, "avatar"):
        create_kwargs["avatar"] = request.FILES["avatar"]

    room = ChatRoom.objects.create(**create_kwargs)
    room.members.set(User.objects.filter(id__in=member_ids))

    return JsonResponse(
        {
            "ok": True,
            "room_slug": room.slug,
            "room_name": room.name,
            "avatar_url": _safe_avatar_url(room),
        }
    )


@login_required
@require_POST
def edit_group_view(request, room_slug):
    room = get_object_or_404(ChatRoom, slug=room_slug, room_type=ChatRoom.ROOM_GROUP)
    if room.created_by_id != request.user.id:
        return JsonResponse(
            {"ok": False, "error": "Faqat guruh yaratuvchisi tahrirlay oladi."},
            status=403,
        )

    name = (request.POST.get("name") or "").strip()
    if not name:
        return JsonResponse({"ok": False, "error": "Guruh nomini kiriting."}, status=400)

    room.name = name[:120]
    update_fields = ["name"]

    if hasattr(room, "avatar"):
        if request.POST.get("remove_avatar") == "1":
            if room.avatar:
                room.avatar.delete(save=False)
            room.avatar = None
            update_fields.append("avatar")
        elif request.FILES.get("avatar"):
            room.avatar = request.FILES["avatar"]
            update_fields.append("avatar")

    room.save(update_fields=update_fields)
    avatar_url = _safe_avatar_url(room)

    _broadcast_room_event(
        room.slug,
        {
            "type": "room_updated",
            "room_slug": room.slug,
            "name": room.name,
            "avatar_url": avatar_url,
        },
    )

    return JsonResponse(
        {
            "ok": True,
            "room_slug": room.slug,
            "room_name": room.name,
            "avatar_url": avatar_url,
        }
    )