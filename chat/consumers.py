import json
import re

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import ChatRoom, DirectChat, Message, RoomReadState
from .services import are_mutual_followers, create_group_room, get_or_create_sinf_room

User = get_user_model()


def _parse_int(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class ClassChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return

        kwargs = self.scope.get("url_route", {}).get("kwargs", {})
        raw_slug = kwargs.get("room_slug") or "sinf"
        self.room_slug = re.sub(r"[^a-zA-Z0-9_-]", "", raw_slug) or "sinf"

        allowed = await self._can_join_room(user, self.room_slug)
        if not allowed:
            await self.close(code=4403)
            return

        self.room_group_name = f"chat_{self.room_slug}"
        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "room_group_name"):
            await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data or "{}")
        except json.JSONDecodeError:
            return

        if not isinstance(data, dict):
            return

        user = self.scope["user"]
        action = data.get("action") or "message"

        if action == "mark_read":
            last_msg_id = _parse_int(data.get("last_message_id"))
            if last_msg_id is None:
                return
            await self._mark_room_read(user, self.room_slug, last_msg_id)
            return

        if action == "create_group":
            name = (data.get("name") or "").strip()
            member_ids = data.get("members") or []
            try:
                room = await self._create_group(user, name, member_ids)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            await self.send(
                text_data=json.dumps(
                    {
                        "type": "room_created",
                        "room_slug": room.slug,
                        "room_name": room.name,
                    }
                )
            )
            return

        if action == "open_dm":
            target_id = _parse_int(data.get("target_user_id"))
            if target_id is None:
                await self.send(
                    text_data=json.dumps(
                        {
                            "type": "error",
                            "code": "invalid_target",
                            "message": "Foydalanuvchi ID noto'g'ri.",
                        }
                    )
                )
                return

            try:
                room = await self._open_dm(user, target_id)
            except ValueError as exc:
                await self.send(
                    text_data=json.dumps(
                        {
                            "type": "error",
                            "code": "not_mutual",
                            "message": str(exc),
                        }
                    )
                )
                return

            await self.send(
                text_data=json.dumps(
                    {
                        "type": "room_created",
                        "room_slug": room.slug,
                        "room_name": room.name,
                    }
                )
            )
            return

        if action == "rename_room":
            target_slug = re.sub(r"[^a-zA-Z0-9_-]", "", (data.get("room_slug") or self.room_slug).strip())
            new_name = (data.get("name") or "").strip()
            try:
                room = await self._rename_room(user, target_slug, new_name)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            payload = {
                "type": "room_updated",
                "room_slug": room.slug,
                "name": room.name,
            }
            await self.channel_layer.group_send(f"chat_{room.slug}", payload)
            if room.slug != self.room_slug:
                await self.send(text_data=json.dumps(payload))
            return

        if action == "delete_room":
            target_slug = re.sub(r"[^a-zA-Z0-9_-]", "", (data.get("room_slug") or self.room_slug).strip())
            try:
                deleted_slug = await self._delete_room(user, target_slug)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            payload = {
                "type": "room_deleted",
                "room_slug": deleted_slug,
            }
            await self.channel_layer.group_send(f"chat_{deleted_slug}", payload)
            if deleted_slug != self.room_slug:
                await self.send(text_data=json.dumps(payload))
            return

        if action == "leave_group":
            target_slug = re.sub(r"[^a-zA-Z0-9_-]", "", (data.get("room_slug") or self.room_slug).strip())
            try:
                left_slug = await self._leave_group(user, target_slug)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            await self.channel_layer.group_discard(f"chat_{left_slug}", self.channel_name)
            await self.send(
                text_data=json.dumps(
                    {
                        "type": "room_left",
                        "room_slug": left_slug,
                    }
                )
            )
            return

        if action == "edit_message":
            msg_id = _parse_int(data.get("message_id"))
            new_text = (data.get("message") or data.get("body") or "").strip()
            if msg_id is None:
                await self.send(text_data=json.dumps({"type": "error", "message": "Xabar ID noto'g'ri."}))
                return

            try:
                msg = await self._edit_message(user, self.room_slug, msg_id, new_text)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "message_edited",
                    "message_id": msg.id,
                    "body": msg.text,
                    "edited_at": msg.edited_at.strftime("%H:%M") if getattr(msg, "edited_at", None) else "",
                },
            )
            return

        if action == "delete_message":
            msg_id = _parse_int(data.get("message_id"))
            if msg_id is None:
                await self.send(text_data=json.dumps({"type": "error", "message": "Xabar ID noto'g'ri."}))
                return

            try:
                deleted_id = await self._delete_message(user, self.room_slug, msg_id)
            except ValueError as exc:
                await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
                return

            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "message_deleted",
                    "message_id": deleted_id,
                },
            )
            return

        text = (data.get("message") or data.get("body") or "").strip()
        if not text:
            return

        try:
            msg = await self._save_message(user, self.room_slug, text)
        except ValueError as exc:
            await self.send(text_data=json.dumps({"type": "error", "message": str(exc)}))
            return

        avatar_url = ""
        if getattr(user, "avatar", None):
            try:
                avatar_url = user.avatar.url
            except Exception:
                avatar_url = ""

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                "type": "chat_message",
                "message_id": msg.id,
                "username": user.username,
                "avatar_url": avatar_url,
                "message": msg.text,
                "created_at": msg.created_at.strftime("%H:%M"),
                "room_slug": self.room_slug,
            },
        )

    async def chat_message(self, event):
        current_user = self.scope.get("user")
        is_mine = bool(
            current_user
            and getattr(current_user, "is_authenticated", False)
            and current_user.username == event["username"]
        )
        await self.send(
            text_data=json.dumps(
                {
                    "type": "message",
                    "message_id": event.get("message_id"),
                    "username": event["username"],
                    "avatar_url": event.get("avatar_url", ""),
                    "body": event["message"],
                    "time": event["created_at"],
                    "room_slug": event.get("room_slug", self.room_slug),
                    "is_mine": is_mine,
                }
            )
        )

    async def room_updated(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_updated",
                    "room_slug": event["room_slug"],
                    "name": event["name"],
                }
            )
        )

    async def room_deleted(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_deleted",
                    "room_slug": event["room_slug"],
                }
            )
        )

    async def room_left(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "room_left",
                    "room_slug": event["room_slug"],
                }
            )
        )

    async def message_edited(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "message_edited",
                    "message_id": event["message_id"],
                    "body": event["body"],
                    "edited_at": event.get("edited_at", ""),
                }
            )
        )

    async def message_deleted(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "type": "message_deleted",
                    "message_id": event["message_id"],
                }
            )
        )

    async def room_event(self, event):
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        out = dict(payload)
        event_type = out.get("type")
        if event_type == "chat_message" and isinstance(out.get("message"), dict):
            msg = dict(out["message"])
            current_user = self.scope.get("user")
            is_mine = bool(
                current_user
                and getattr(current_user, "is_authenticated", False)
                and current_user.username == msg.get("sender")
            )
            msg["is_mine"] = is_mine
            out["type"] = "message"
            out["message"] = msg
        await self.send(text_data=json.dumps(out))

    @database_sync_to_async
    def _can_join_room(self, user, room_slug):
        if room_slug == "sinf":
            get_or_create_sinf_room(user)
            return True
        room = ChatRoom.objects.filter(slug=room_slug).first()
        if not room:
            return False
        if room.room_type == ChatRoom.ROOM_CLASS:
            return True
        return room.members.filter(id=user.id).exists()

    @database_sync_to_async
    def _save_message(self, user, room_slug, text):
        if room_slug == "sinf":
            room = get_or_create_sinf_room(user)
        else:
            room = ChatRoom.objects.filter(slug=room_slug).first()
            if not room:
                raise ValueError("Xona topilmadi.")
            if room.room_type != ChatRoom.ROOM_CLASS and not room.members.filter(id=user.id).exists():
                raise ValueError("Bu xonaga yozish huquqingiz yo'q.")
        return Message.objects.create(room=room, sender=user, text=text)

    @database_sync_to_async
    def _mark_room_read(self, user, room_slug, last_message_id):
        room = (
            get_or_create_sinf_room(user)
            if room_slug == "sinf"
            else ChatRoom.objects.filter(slug=room_slug).first()
        )
        if not room:
            return

        msg = Message.objects.filter(room=room, id=last_message_id).first()
        if not msg:
            msg = Message.objects.filter(room=room).order_by("-id").first()
        if not msg:
            return

        state, _ = RoomReadState.objects.get_or_create(user=user, room=room)
        if not state.last_read_message_id or msg.id > state.last_read_message_id:
            state.last_read_message = msg
            state.save(update_fields=["last_read_message", "updated_at"])

    @database_sync_to_async
    def _create_group(self, user, name, member_ids):
        safe_ids = [parsed for i in member_ids if (parsed := _parse_int(i)) is not None]
        return create_group_room(user, name, safe_ids)

    @database_sync_to_async
    def _open_dm(self, user, target_id):
        target = User.objects.filter(id=target_id).first()
        if not target:
            raise ValueError("Foydalanuvchi topilmadi.")

        low, high = sorted([user, target], key=lambda u: u.id)
        existing_pair = DirectChat.objects.select_related("room").filter(user_low=low, user_high=high).first()
        if existing_pair:
            return existing_pair.room

        if not are_mutual_followers(user, target):
            raise ValueError("Shaxsiy chat faqat o'zaro obuna bo'lgan foydalanuvchilar bilan ochiladi.")

        room, _ = DirectChat.get_or_create_for_users(user, target)
        return room

    @database_sync_to_async
    def _rename_room(self, user, room_slug, new_name):
        if not room_slug or room_slug == "sinf":
            raise ValueError("Sinf chat nomini o'zgartirib bo'lmaydi.")
        if not new_name:
            raise ValueError("Yangi chat nomini kiriting.")

        room = ChatRoom.objects.filter(slug=room_slug).first()
        if not room:
            raise ValueError("Chat topilmadi.")
        if room.room_type != ChatRoom.ROOM_GROUP:
            raise ValueError("Faqat guruh chat nomini tahrirlash mumkin.")
        if room.created_by_id != user.id:
            raise ValueError("Bu guruhni faqat uni yaratgan foydalanuvchi tahrirlay oladi.")

        room.name = new_name[:120]
        room.save(update_fields=["name"])
        return room

    @database_sync_to_async
    def _delete_room(self, user, room_slug):
        if not room_slug or room_slug == "sinf":
            raise ValueError("Sinf chatini o'chirib bo'lmaydi.")

        room = ChatRoom.objects.filter(slug=room_slug).first()
        if not room:
            raise ValueError("Chat topilmadi.")
        if room.room_type == ChatRoom.ROOM_DIRECT:
            raise ValueError("Shaxsiy chatni o'chirib bo'lmaydi.")
        if room.created_by_id != user.id:
            raise ValueError("Bu chatni faqat uni yaratgan foydalanuvchi o'chira oladi.")

        slug = room.slug
        room.delete()
        return slug

    @database_sync_to_async
    def _leave_group(self, user, room_slug):
        if not room_slug or room_slug == "sinf":
            raise ValueError("Sinf chatidan chiqib bo'lmaydi.")

        room = ChatRoom.objects.filter(slug=room_slug).first()
        if not room:
            raise ValueError("Chat topilmadi.")
        if room.room_type != ChatRoom.ROOM_GROUP:
            raise ValueError("Faqat guruhdan chiqish mumkin.")
        if not room.members.filter(id=user.id).exists():
            raise ValueError("Siz bu guruh a'zosi emassiz.")

        room.members.remove(user)

        if room.created_by_id == user.id:
            next_member = room.members.order_by("id").first()
            if next_member:
                room.created_by = next_member
                room.save(update_fields=["created_by"])
            else:
                room.delete()

        return room.slug

    @database_sync_to_async
    def _edit_message(self, user, room_slug, message_id, new_text):
        if not new_text:
            raise ValueError("Xabar matni bo'sh bo'lmasin.")

        room = (
            get_or_create_sinf_room(user)
            if room_slug == "sinf"
            else ChatRoom.objects.filter(slug=room_slug).first()
        )
        if not room:
            raise ValueError("Xona topilmadi.")

        msg = Message.objects.filter(id=message_id, room=room).first()
        if not msg:
            raise ValueError("Xabar topilmadi.")
        if msg.sender_id != user.id:
            raise ValueError("Faqat o'zingiz yozgan xabarni tahrirlashingiz mumkin.")

        msg.text = new_text
        update_fields = ["text"]
        if hasattr(msg, "edited_at"):
            msg.edited_at = timezone.now()
            update_fields.append("edited_at")
        msg.save(update_fields=update_fields)
        return msg

    @database_sync_to_async
    def _delete_message(self, user, room_slug, message_id):
        room = (
            get_or_create_sinf_room(user)
            if room_slug == "sinf"
            else ChatRoom.objects.filter(slug=room_slug).first()
        )
        if not room:
            raise ValueError("Xona topilmadi.")

        msg = Message.objects.filter(id=message_id, room=room).first()
        if not msg:
            raise ValueError("Xabar topilmadi.")
        if msg.sender_id != user.id:
            raise ValueError("Faqat o'zingiz yozgan xabarni o'chirishingiz mumkin.")

        msg_id = msg.id
        msg.delete()
        return msg_id