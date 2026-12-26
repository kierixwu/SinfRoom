import json
import uuid

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST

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
    try:
        async_to_sync(channel_layer.group_send)(
            f"chat_{room_slug}",
            {
                "type": "room_event",
                "payload": payload,
            },
        )
    except Exception:
        pass


def _resolve_room_for_user(room_slug, user):
    slug = (room_slug or "sinf").strip()
    sinf_room = _get_or_create_sinf_room(user)
    if slug in ("", "sinf", "class"):
        return sinf_room
    room = ChatRoom.objects.filter(slug=slug).first()
    if not room:
        return None
    if room.room_type != ChatRoom.ROOM_CLASS and not room.members.filter(id=user.id).exists():
        return None
    return room


def _serialize_message(msg, request_user):
    created = timezone.localtime(msg.created_at) if msg.created_at else timezone.localtime()
    return {
        "id": msg.id,
        "sender": msg.sender.username,
        "avatar_url": _safe_avatar_url(msg.sender),
        "text": msg.text,
        "time": created.strftime("%H:%M"),
        "edited": bool(msg.edited_at),
        "is_mine": msg.sender_id == request_user.id,
    }


def _parse_json_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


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
        .order_by("-created_at", "-id")[:100]
    )
    messages.reverse()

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
@require_GET
def chat_messages_api(request):
    room_slug = (request.GET.get("room") or "sinf").strip()
    try:
        after_id = max(0, int(request.GET.get("after") or 0))
    except ValueError:
        after_id = 0

    room = _resolve_room_for_user(room_slug, request.user)
    if not room:
        return JsonResponse({"ok": False, "error": "Xona topilmadi."}, status=404)

    qs = (
        Message.objects.filter(room=room, id__gt=after_id)
        .select_related("sender")
        .order_by("created_at", "id")[:100]
    )
    messages_data = [_serialize_message(m, request.user) for m in qs]

    edited_qs = Message.objects.filter(room=room, edited_at__isnull=False).select_related("sender")
    if after_id:
        edited_qs = edited_qs.filter(id__lte=after_id)
    edited_data = [_serialize_message(m, request.user) for m in edited_qs.order_by("-edited_at")[:30]]

    if messages_data:
        last_msg = Message.objects.filter(id=messages_data[-1]["id"]).first()
        if last_msg:
            RoomReadState.objects.update_or_create(
                user=request.user,
                room=room,
                defaults={"last_read_message": last_msg},
            )

    return JsonResponse(
        {
            "ok": True,
            "messages": messages_data,
            "deleted_ids": [],
            "edited_messages": edited_data,
        }
    )


@login_required
@require_POST
def chat_send_api(request):
    payload = _parse_json_body(request)
    room_slug = (payload.get("room") or request.GET.get("room") or "sinf").strip()
    text = (payload.get("text") or request.POST.get("text") or "").strip()

    if not text:
        return JsonResponse({"ok": False, "error": "Xabar bo'sh bo'lmasligi kerak."}, status=400)

    room = _resolve_room_for_user(room_slug, request.user)
    if not room:
        return JsonResponse({"ok": False, "error": "Xona topilmadi."}, status=404)

    msg = Message.objects.create(room=room, sender=request.user, text=text[:4000])
    serialized = _serialize_message(msg, request.user)

    _broadcast_room_event(
        room.slug,
        {
            "type": "chat_message",
            "message": {**serialized, "is_mine": False},
        },
    )

    return JsonResponse({"ok": True, "message": serialized}, status=201)


@login_required
@require_POST
def edit_message_api(request, msg_id):
    msg = get_object_or_404(Message, id=msg_id)
    if msg.sender_id != request.user.id:
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)

    payload = _parse_json_body(request)
    text = (payload.get("text") or request.POST.get("text") or "").strip()
    if not text:
        return JsonResponse({"ok": False, "error": "Matn bo'sh bo'lmasligi kerak."}, status=400)

    msg.text = text[:4000]
    msg.edited_at = timezone.now()
    msg.save(update_fields=["text", "edited_at"])

    serialized = _serialize_message(msg, request.user)
    if msg.room:
        _broadcast_room_event(
            msg.room.slug,
            {
                "type": "message_edited",
                "message": {**serialized, "is_mine": False},
            },
        )

    return JsonResponse({"ok": True, "message": serialized})


@login_required
@require_POST
def delete_message_api(request, msg_id):
    msg = get_object_or_404(Message, id=msg_id)
    if msg.sender_id != request.user.id and not request.user.is_staff:
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)

    room_slug = msg.room.slug if msg.room else "sinf"
    msg.delete()

    _broadcast_room_event(
        room_slug,
        {
            "type": "message_deleted",
            "id": msg_id,
        },
    )

    return JsonResponse({"ok": True, "id": msg_id})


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
    if "avatar" in request.FILES:
        create_kwargs["avatar"] = request.FILES["avatar"]

    room = ChatRoom.objects.create(**create_kwargs)
    room.members.set(User.objects.filter(id__in=member_ids))

    return JsonResponse(
        {
            "ok": True,
            "room_slug": room.slug,
            "slug": room.slug,
            "room_name": room.name,
            "avatar_url": _safe_avatar_url(room),
            "redirect_url": f"/chat/?room={room.slug}",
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


@login_required
@require_POST
def leave_group_api(request, room_slug):
    room = get_object_or_404(ChatRoom, slug=room_slug, room_type=ChatRoom.ROOM_GROUP)
    room.members.remove(request.user)
    return JsonResponse({"ok": True})


@login_required
@require_POST
def delete_group_api(request, room_slug):
    room = get_object_or_404(ChatRoom, slug=room_slug, room_type=ChatRoom.ROOM_GROUP)
    if room.created_by_id != request.user.id and not request.user.is_staff:
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)
    room.delete()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def start_dm_api(request):
    payload = _parse_json_body(request)
    raw_user_id = payload.get("user_id")
    if not str(raw_user_id or "").isdigit():
        return JsonResponse({"ok": False, "error": "user_id noto'g'ri."}, status=400)

    other = get_object_or_404(User, id=int(raw_user_id))
    if other.id == request.user.id:
        return JsonResponse({"ok": False, "error": "O'zingiz bilan DM ochib bo'lmaydi."}, status=400)

    room, _ = DirectChat.get_or_create_for_users(request.user, other)
    return JsonResponse(
        {
            "ok": True,
            "room_slug": room.slug,
            "redirect_url": f"/chat/?room={room.slug}",
        }
    )