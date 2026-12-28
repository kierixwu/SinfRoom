import json

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import UserModel
from chat.models import ChatRoom, DirectChat, Message, RoomReadState

LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "chat-tests",
    }
}
INMEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class ChatViewTests(TestCase):
    def setUp(self):
        self.alice = UserModel.objects.create_user(username="alice", password="TestPass123!")
        self.bob = UserModel.objects.create_user(username="bob", password="TestPass123!")
        self.carol = UserModel.objects.create_user(username="carol", password="TestPass123!")
        self.client.force_login(self.alice)

    def test_chat_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("chat:room"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_chat_page_creates_sinf_room(self):
        response = self.client.get(reverse("chat:room"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ChatRoom.objects.filter(slug="sinf", room_type=ChatRoom.ROOM_CLASS).exists())
        self.assertContains(response, "Sinf Chat")

    def test_send_message_api_creates_message(self):
        response = self.client.post(
            reverse("chat:send_api"),
            data=json.dumps({"room": "sinf", "text": "Salom sinf"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["message"]["text"], "Salom sinf")
        self.assertTrue(data["message"]["is_mine"])
        self.assertEqual(Message.objects.filter(text="Salom sinf").count(), 1)

    def test_send_message_api_validation(self):
        response = self.client.post(
            reverse("chat:send_api"),
            data=json.dumps({"room": "sinf", "text": "   "}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            reverse("chat:send_api"),
            data=json.dumps({"room": "yoq", "text": "Salom"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_messages_api_returns_messages_and_marks_read(self):
        room = ChatRoom.objects.create(name="Sinf Chat", slug="sinf", room_type=ChatRoom.ROOM_CLASS)
        msg = Message.objects.create(room=room, sender=self.bob, text="Yangi xabar")
        response = self.client.get(reverse("chat:messages_api"), {"room": "sinf", "after": 0})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["messages"]), 1)
        self.assertEqual(data["messages"][0]["text"], "Yangi xabar")
        self.assertFalse(data["messages"][0]["is_mine"])
        read_state = RoomReadState.objects.get(user=self.alice, room=room)
        self.assertEqual(read_state.last_read_message_id, msg.id)

    def test_messages_api_rejects_invalid_room_slug(self):
        response = self.client.get(reverse("chat:messages_api"), {"room": "not-a-room"})
        self.assertEqual(response.status_code, 404)

    def test_group_room_falls_back_to_sinf_for_non_member(self):
        group = ChatRoom.objects.create(
            name="Yopiq guruh", slug="yopiq-guruh", room_type=ChatRoom.ROOM_GROUP, created_by=self.bob
        )
        group.members.add(self.bob)
        response = self.client.get(reverse("chat:room"), {"room": group.slug})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["current_room"], "sinf")

    def test_edit_and_delete_message_permissions(self):
        room = ChatRoom.objects.create(name="Sinf Chat", slug="sinf", room_type=ChatRoom.ROOM_CLASS)
        msg = Message.objects.create(room=room, sender=self.alice, text="Asl")
        edit_url = reverse("chat:edit_message", kwargs={"msg_id": msg.id})
        delete_url = reverse("chat:delete_message", kwargs={"msg_id": msg.id})

        self.client.force_login(self.bob)
        response = self.client.post(
            edit_url, data=json.dumps({"text": "Tahrir"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.post(delete_url).status_code, 403)

        self.client.force_login(self.alice)
        response = self.client.post(
            edit_url, data=json.dumps({"text": "Tahrir"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        msg.refresh_from_db()
        self.assertEqual(msg.text, "Tahrir")
        self.assertIsNotNone(msg.edited_at)

        response = self.client.post(delete_url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Message.objects.filter(id=msg.id).exists())

    def test_create_group_adds_members(self):
        response = self.client.post(
            reverse("chat:create_group"),
            {"name": "9-A guruh", "members": [str(self.bob.id)]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        room = ChatRoom.objects.get(slug=response.json()["room_slug"])
        self.assertTrue(room.members.filter(id=self.alice.id).exists())
        self.assertTrue(room.members.filter(id=self.bob.id).exists())
        self.assertFalse(room.members.filter(id=self.carol.id).exists())

    def test_create_group_requires_name(self):
        response = self.client.post(reverse("chat:create_group"), {"name": "  "})
        self.assertEqual(response.status_code, 400)

    def test_edit_group_owner_only(self):
        group = ChatRoom.objects.create(
            name="Guruh", slug="guruh-1", room_type=ChatRoom.ROOM_GROUP, created_by=self.alice
        )
        group.members.add(self.alice, self.bob)
        url = reverse("chat:edit_group", kwargs={"room_slug": group.slug})

        self.client.force_login(self.bob)
        response = self.client.post(url, {"name": "Bob nomi"})
        self.assertEqual(response.status_code, 403)

        self.client.force_login(self.alice)
        response = self.client.post(url, {"name": "Yangi nom"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["room_name"], "Yangi nom")
        group.refresh_from_db()
        self.assertEqual(group.name, "Yangi nom")

    def test_leave_and_delete_group(self):
        group = ChatRoom.objects.create(
            name="Guruh", slug="guruh-2", room_type=ChatRoom.ROOM_GROUP, created_by=self.alice
        )
        group.members.add(self.alice, self.bob)
        leave_url = reverse("chat:leave_group", kwargs={"room_slug": group.slug})
        delete_url = reverse("chat:delete_group", kwargs={"room_slug": group.slug})

        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(delete_url).status_code, 403)

        response = self.client.post(leave_url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(group.members.filter(id=self.bob.id).exists())

        self.client.force_login(self.alice)
        response = self.client.post(delete_url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ChatRoom.objects.filter(id=group.id).exists())

    def test_start_dm_validation_and_reuse(self):
        url = reverse("chat:start_dm")
        response = self.client.post(
            url, data=json.dumps({"user_id": "abc"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            url, data=json.dumps({"user_id": self.alice.id}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

        response = self.client.post(
            url, data=json.dumps({"user_id": self.bob.id}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        slug = response.json()["room_slug"]
        self.assertTrue(DirectChat.objects.exists())

        response = self.client.post(
            url, data=json.dumps({"user_id": self.bob.id}), content_type="application/json"
        )
        self.assertEqual(response.json()["room_slug"], slug)
        self.assertEqual(DirectChat.objects.count(), 1)
