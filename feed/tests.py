import io
import tempfile
from unittest.mock import patch

from PIL import Image

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Follow, UserModel
from feed.cache import VERSION_KEY, get_or_build, invalidate
from feed.forms import PostForm, StoryForm
from feed.models import Comment, Post, Story

def make_png(name="test.png"):
    buf = io.BytesIO()
    Image.new("RGB", (2, 2), (255, 0, 0)).save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "feed-tests",
    }
}
INMEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class FeedHomeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = UserModel.objects.create_user(username="alice", password="TestPass123!")
        self.bob = UserModel.objects.create_user(
            username="bob", password="TestPass123!", is_private=True
        )
        self.carol = UserModel.objects.create_user(username="carol", password="TestPass123!")
        self.public_post = Post.objects.create(author=self.carol, body="Ommaviy post")
        self.private_post = Post.objects.create(author=self.bob, body="Yopiq post")
        self.alice_post = Post.objects.create(author=self.alice, body="Mening postim")
        self.client.force_login(self.alice)

    def test_home_renders_feed_without_duplicate_ids(self):
        response = self.client.get(reverse("feed:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ommaviy post")
        self.assertContains(response, "Mening postim")
        self.assertNotContains(response, "Yopiq post")
        self.assertContains(response, f'id="comment-body-{self.public_post.id}"')
        self.assertContains(response, f'id="comment-body-{self.alice_post.id}"')
        self.assertNotContains(response, "id_body")

    def test_private_author_post_visible_to_accepted_follower(self):
        Follow.objects.create(follower=self.alice, following=self.bob, is_accepted=True)
        response = self.client.get(reverse("feed:home"))
        self.assertContains(response, "Yopiq post")

    def test_create_post_redirects_and_invalidates_cache(self):
        with patch("feed.views.invalidate") as mocked:
            response = self.client.post(
                reverse("feed:home"),
                {"action": "create_post", "body": "Yangi post"},
            )
        self.assertRedirects(response, reverse("feed:home"))
        self.assertTrue(Post.objects.filter(author=self.alice, body="Yangi post").exists())
        mocked.assert_called_once()

    def test_empty_post_shows_validation_error(self):
        response = self.client.post(
            reverse("feed:home"),
            {"action": "create_post", "body": "   "},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "post yaratib bo")
        self.assertEqual(Post.objects.filter(author=self.alice).count(), 1)

    def test_create_story_requires_media(self):
        response = self.client.post(
            reverse("feed:home"),
            {"action": "create_story", "caption": "Bo'sh story"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "story joylab bo")
        self.assertEqual(Story.objects.count(), 0)

    def test_create_story_with_image_succeeds(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                image = make_png("story.png")
                response = self.client.post(
                    reverse("feed:home"),
                    {"action": "create_story", "caption": "Story", "image": image},
                )
        self.assertRedirects(response, reverse("feed:home"))
        story = Story.objects.get(author=self.alice)
        self.assertEqual(story.caption, "Story")
        self.assertTrue(story.image.name.endswith(".png"))

    def test_like_ajax_toggles_and_hides_private(self):
        with patch("feed.views.invalidate") as mocked:
            response = self.client.post(
                reverse("feed:home"),
                {"action": "like", "post_id": self.public_post.id},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertTrue(data["ok"])
            self.assertTrue(data["liked"])
            self.assertEqual(data["likes_count"], 1)
            self.assertTrue(self.public_post.likes.filter(pk=self.alice.pk).exists())

            response = self.client.post(
                reverse("feed:home"),
                {"action": "like", "post_id": self.public_post.id},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertFalse(response.json()["liked"])
            self.assertEqual(response.json()["likes_count"], 0)

            response = self.client.post(
                reverse("feed:home"),
                {"action": "like", "post_id": self.private_post.id},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(response.status_code, 403)
        self.assertGreaterEqual(mocked.call_count, 2)

    def test_inline_comment_ajax_creates_comment(self):
        with patch("feed.views.invalidate") as mocked:
            response = self.client.post(
                reverse("feed:home"),
                {
                    "action": "comment",
                    "post_id": self.public_post.id,
                    "body": "Ajoyib!",
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["comment"]["text"], "Ajoyib!")
        self.assertEqual(data["comments_count"], 1)
        self.assertEqual(Comment.objects.get(post=self.public_post).body, "Ajoyib!")
        mocked.assert_called_once()

    def test_inline_comment_ajax_rejects_private_post(self):
        response = self.client.post(
            reverse("feed:home"),
            {"action": "comment", "post_id": self.private_post.id, "body": "Ruxsatsiz"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Comment.objects.filter(post=self.private_post).exists())

    def test_home_invalid_page_number_falls_back(self):
        response = self.client.get(reverse("feed:home"), {"page": "abc"})
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("feed:home"), {"page": "-5"})
        self.assertEqual(response.status_code, 200)


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class FeedAjaxEndpointTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = UserModel.objects.create_user(username="alice", password="TestPass123!")
        self.bob = UserModel.objects.create_user(
            username="bob", password="TestPass123!", is_private=True
        )
        self.carol = UserModel.objects.create_user(username="carol", password="TestPass123!")
        self.post = Post.objects.create(author=self.alice, body="Asl matn")
        self.private_post = Post.objects.create(author=self.bob, body="Maxfiy")
        self.client.force_login(self.carol)

    def test_add_comment_ajax_requires_post_and_limits_length(self):
        url = reverse("feed:add_comment_ajax", kwargs={"post_id": self.post.id})
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {"text": "  "}).status_code, 400)
        self.assertEqual(
            self.client.post(url, {"text": "x" * 1001}).status_code, 400
        )
        response = self.client.post(url, {"text": "Zo'r"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["comment"]["text"], "Zo'r")
        self.assertEqual(response.json()["comments_count"], 1)

    def test_add_comment_ajax_blocks_private_post(self):
        url = reverse("feed:add_comment_ajax", kwargs={"post_id": self.private_post.id})
        response = self.client.post(url, {"text": "Ruxsatsiz"})
        self.assertEqual(response.status_code, 403)

    def test_edit_post_ajax_owner_only(self):
        url = reverse("feed:edit_post_ajax", kwargs={"post_id": self.post.id})
        response = self.client.post(url, {"body": "Boshqa matn"})
        self.assertEqual(response.status_code, 403)
        self.post.refresh_from_db()
        self.assertEqual(self.post.body, "Asl matn")

        self.client.force_login(self.alice)
        with patch("feed.views.invalidate") as mocked:
            response = self.client.post(url, {"body": "Tahrirlandi"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["body"], "Tahrirlandi")
        self.post.refresh_from_db()
        self.assertEqual(self.post.body, "Tahrirlandi")
        mocked.assert_called_once()

    def test_story_detail_payload_and_viewer_tracking(self):
        story = Story.objects.create(author=self.alice, caption="Story matni")
        url = reverse("feed:story_detail", kwargs={"story_id": story.id})
        self.client.force_login(self.carol)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["author_stories_data"]), 1)
        self.assertEqual(response.context["author_stories_data"][0]["caption"], "Story matni")
        self.assertContains(response, 'id="author-stories-data"')
        self.assertTrue(story.viewers.filter(pk=self.carol.pk).exists())
        self.assertFalse(response.context["is_owner"])

        self.client.force_login(self.alice)
        response = self.client.get(url)
        self.assertTrue(response.context["is_owner"])
        self.assertEqual(response.context["viewers_count"], 1)

    def test_story_detail_blocks_private_author_for_non_follower(self):
        private_story = Story.objects.create(author=self.bob, caption="Maxfiy story")
        self.client.force_login(self.carol)
        response = self.client.get(
            reverse("feed:story_detail", kwargs={"story_id": private_story.id})
        )
        self.assertEqual(response.status_code, 403)

    def test_feed_cache_helper_versioning(self):
        calls = {"n": 0}

        def build():
            calls["n"] += 1
            return {"value": calls["n"]}

        first = get_or_build(1, 1, build)
        second = get_or_build(1, 1, build)
        self.assertEqual(first, {"value": 1})
        self.assertEqual(second, {"value": 1})
        self.assertEqual(calls["n"], 1)

        version_before = cache.get(VERSION_KEY)
        invalidate()
        version_after = cache.get(VERSION_KEY)
        self.assertNotEqual(version_before, version_after)
        third = get_or_build(1, 1, build)
        self.assertEqual(third, {"value": 2})


class FeedFormValidationTests(TestCase):
    def test_post_form_requires_content(self):
        form = PostForm(data={"body": "   "})
        self.assertFalse(form.is_valid())

    def test_post_form_rejects_bad_media_types(self):
        bad_image = SimpleUploadedFile("bad.txt", b"x", content_type="text/plain")
        form = PostForm(data={"body": "Matn"}, files={"image": bad_image})
        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)

        bad_video = SimpleUploadedFile("bad.exe", b"x", content_type="application/octet-stream")
        form = PostForm(data={"body": "Matn"}, files={"video": bad_video})
        self.assertFalse(form.is_valid())
        self.assertIn("Video formati", str(form.errors))

    def test_story_form_prefers_video_when_both_given(self):
        image = make_png("a.png")
        video = SimpleUploadedFile("a.mp4", b"vid", content_type="video/mp4")
        form = StoryForm(data={"caption": "Ikkalasi"}, files={"image": image, "video": video})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertFalse(form.cleaned_data.get("image"))
        self.assertIsNotNone(form.cleaned_data.get("video"))

    def test_oversized_image_is_rejected(self):
        big = SimpleUploadedFile("big.png", b"x" * (5 * 1024 * 1024 + 1), content_type="image/png")
        form = PostForm(data={"body": "Katta rasm"}, files={"image": big})
        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)
