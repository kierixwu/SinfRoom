import tempfile

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Follow, UserModel
from feed.models import Post

LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "accounts-tests",
    }
}
INMEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class AuthViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = UserModel.objects.create_user(
            username="alice", password="TestPass123!", email="alice@example.com"
        )

    def test_login_page_renders_without_dock(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, "data-theme-toggle")
        self.assertNotContains(response, "lg-dock")

    def test_register_page_renders(self):
        response = self.client.get(reverse("accounts:register"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="password1"')
        self.assertContains(response, 'name="password2"')
        self.assertContains(response, 'autocomplete="username"')
        self.assertNotContains(response, "lg-dock")

    def test_register_creates_user_and_logs_in(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )
        self.assertRedirects(response, reverse("accounts:profile", kwargs={"username": "newbie"}))
        user = UserModel.objects.get(username="newbie")
        self.assertTrue(user.check_password("StrongPass123!"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)

    def test_register_rejects_mismatched_passwords(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "password1": "StrongPass123!",
                "password2": "DifferentPass123!",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserModel.objects.filter(username="newbie").exists())

    def test_login_success_and_logout(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "alice", "password": "TestPass123!"},
        )
        self.assertRedirects(response, reverse("accounts:profile", kwargs={"username": "alice"}))
        self.assertIn("_auth_user_id", self.client.session)

        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_invalid_password_keeps_username(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "alice", "password": "wrong"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Username yoki parol noto")
        self.assertEqual(response.context["username"], "alice")
        self.assertContains(response, 'value="alice"')

    def test_login_rate_limit(self):
        url = reverse("accounts:login")
        for _ in range(5):
            self.client.post(url, {"username": "alice", "password": "wrong"})
        response = self.client.post(url, {"username": "alice", "password": "TestPass123!"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "urinish. 5 daqiqadan keyin")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_protected_pages_redirect_to_login(self):
        for url in [
            reverse("feed:home"),
            reverse("accounts:search"),
            reverse("accounts:follow_requests"),
            reverse("chat:room"),
            reverse("games:lobby"),
        ]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn(reverse("accounts:login"), response["Location"], url)


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class ProfileAndSearchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = UserModel.objects.create_user(
            username="alice", password="TestPass123!", bio="Salom"
        )
        self.bob = UserModel.objects.create_user(
            username="bob", password="TestPass123!", is_private=True
        )
        self.carol = UserModel.objects.create_user(
            username="carol", password="TestPass123!"
        )
        self.public_post = Post.objects.create(author=self.alice, body="Ochiq post")
        self.private_post = Post.objects.create(author=self.bob, body="Maxfiy post")

    def test_private_profile_hidden_for_non_follower(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("accounts:profile", kwargs={"username": "bob"}))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["can_view"])
        self.assertNotContains(response, "Maxfiy post")
        self.assertContains(response, "Bu akkaunt yopiq")

    def test_private_profile_visible_to_accepted_follower(self):
        Follow.objects.create(follower=self.alice, following=self.bob, is_accepted=True)
        self.client.force_login(self.alice)
        response = self.client.get(reverse("accounts:profile", kwargs={"username": "bob"}))
        self.assertTrue(response.context["can_view"])
        self.assertContains(response, "Maxfiy post")

    def test_pending_follow_request_does_not_unlock_private_profile(self):
        Follow.objects.create(follower=self.alice, following=self.bob, is_accepted=False)
        self.client.force_login(self.alice)
        response = self.client.get(reverse("accounts:profile", kwargs={"username": "bob"}))
        self.assertFalse(response.context["can_view"])
        self.assertNotContains(response, "Maxfiy post")

    def test_follow_toggle_private_creates_pending_request(self):
        self.client.force_login(self.alice)
        url = reverse("accounts:profile", kwargs={"username": "bob"})
        self.client.post(url, {"follow": "1"})
        follow = Follow.objects.get(follower=self.alice, following=self.bob)
        self.assertFalse(follow.is_accepted)

        self.client.post(url, {"follow": "1"})
        self.assertFalse(Follow.objects.filter(follower=self.alice, following=self.bob).exists())

    def test_follow_requests_accept_and_reject(self):
        pending = Follow.objects.create(follower=self.carol, following=self.alice, is_accepted=False)
        self.client.force_login(self.alice)
        response = self.client.post(
            reverse("accounts:follow_requests"),
            {"follow_id": pending.id, "action": "accept"},
        )
        self.assertRedirects(response, reverse("accounts:follow_requests"))
        pending.refresh_from_db()
        self.assertTrue(pending.is_accepted)

        pending2 = Follow.objects.create(follower=self.bob, following=self.alice, is_accepted=False)
        self.client.post(
            reverse("accounts:follow_requests"),
            {"follow_id": pending2.id, "action": "reject"},
        )
        self.assertFalse(Follow.objects.filter(id=pending2.id).exists())

    def test_follow_requests_invalid_id_is_ignored(self):
        self.client.force_login(self.alice)
        response = self.client.post(
            reverse("accounts:follow_requests"),
            {"follow_id": "abc", "action": "accept"},
        )
        self.assertRedirects(response, reverse("accounts:follow_requests"))

    def test_search_json_hides_private_posts_until_following(self):
        self.client.force_login(self.alice)
        url = reverse("accounts:search")
        response = self.client.get(url, {"q": "post"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["ok"])
        post_bodies = [p["body"] for p in data["posts"]]
        self.assertIn("Ochiq post", post_bodies)
        self.assertNotIn("Maxfiy post", post_bodies)

        Follow.objects.create(follower=self.alice, following=self.bob, is_accepted=True)
        response = self.client.get(url, {"q": "Maxfiy", "format": "json"})
        post_bodies = [p["body"] for p in response.json()["posts"]]
        self.assertIn("Maxfiy post", post_bodies)

    def test_search_json_user_results_and_follow_state(self):
        Follow.objects.create(follower=self.alice, following=self.bob, is_accepted=False)
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("accounts:search"), {"q": "bob", "format": "json"}
        )
        users = {u["username"]: u for u in response.json()["users"]}
        self.assertIn("bob", users)
        self.assertEqual(users["bob"]["follow_state"], "pending")

    def test_profile_edit_ajax_updates_bio_and_email(self):
        self.client.force_login(self.alice)
        url = reverse("accounts:profile", kwargs={"username": "alice"})
        response = self.client.post(
            url,
            {"edit_profile": "1", "bio": "Yangi bio", "email": "new@example.com"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["bio"], "Yangi bio")
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.bio, "Yangi bio")
        self.assertEqual(self.alice.email, "new@example.com")

    def test_profile_edit_ajax_rejects_invalid_avatar(self):
        self.client.force_login(self.alice)
        url = reverse("accounts:profile", kwargs={"username": "alice"})
        bad_file = SimpleUploadedFile("bad.txt", b"not-image", content_type="text/plain")
        response = self.client.post(
            url,
            {"edit_profile": "1", "bio": "Salom", "avatar": bad_file},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["ok"])
        self.assertIn("formati", response.json()["error"])

    def test_profile_edit_ajax_accepts_valid_avatar(self):
        self.client.force_login(self.alice)
        url = reverse("accounts:profile", kwargs={"username": "alice"})
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                avatar = SimpleUploadedFile("a.png", b"fake-png", content_type="image/png")
                response = self.client.post(
                    url,
                    {"edit_profile": "1", "bio": "Salom", "avatar": avatar},
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.avatar.name.endswith(".png"))
        self.assertTrue(response.json()["avatar_url"].startswith("/media/"))

    def test_other_user_cannot_edit_profile(self):
        self.client.force_login(self.carol)
        url = reverse("accounts:profile", kwargs={"username": "alice"})
        self.client.post(
            url,
            {"edit_profile": "1", "bio": "Hacked", "email": "bad@example.com"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.bio, "Salom")
        self.assertNotEqual(self.alice.email, "bad@example.com")
