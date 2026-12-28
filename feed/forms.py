import os

from django import forms
from django.core.exceptions import ValidationError
from .models import Comment, Post, Story

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".ogg"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_VIDEO_SIZE = 50 * 1024 * 1024  # 50 MB


def validate_media_file(file, is_video=False):
    if not file:
        return
    ext = os.path.splitext(file.name)[1].lower()
    if is_video:
        if ext not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValidationError("Video formati noto'g'ri.")
        if file.size > MAX_VIDEO_SIZE:
            raise ValidationError("Video hajmi 50 MB dan oshmasligi kerak.")
    else:
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValidationError("Rasm formati noto'g'ri.")
        if file.size > MAX_IMAGE_SIZE:
            raise ValidationError("Rasm hajmi 5 MB dan oshmasligi kerak.")


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = ("body", "image", "video")
        widgets = {
            "body": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "Sinfdoshlaringiz bilan nimani bo'lishasiz?",
                }
            ),
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
            "video": forms.ClearableFileInput(
                attrs={"accept": "video/mp4,video/webm,video/ogg,video/*"}
            ),
        }

    def clean(self):
        cleaned_data = super().clean()
        body = (cleaned_data.get("body") or "").strip()
        image = cleaned_data.get("image")
        video = cleaned_data.get("video")

        cleaned_data["body"] = body

        validate_media_file(image, is_video=False)
        validate_media_file(video, is_video=True)

        if not body and not image and not video:
            raise forms.ValidationError(
                "Bo'sh post yaratib bo'lmaydi: matn, rasm yoki video kiriting."
            )
        return cleaned_data


class StoryForm(forms.ModelForm):
    class Meta:
        model = Story
        fields = ("image", "video", "caption")
        widgets = {
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
            "video": forms.ClearableFileInput(
                attrs={"accept": "video/mp4,video/webm,video/ogg,video/*"}
            ),
        }

    def clean(self):
        cleaned_data = super().clean()
        image = cleaned_data.get("image")
        video = cleaned_data.get("video")
        caption = (cleaned_data.get("caption") or "").strip()

        cleaned_data["caption"] = caption

        validate_media_file(image, is_video=False)
        validate_media_file(video, is_video=True)

        if not image and not video:
            raise forms.ValidationError(
                "Bo'sh story joylab bo'lmaydi: rasm yoki video tanlang."
            )

        # Bir vaqtda ikkalasi kelsa, video ustuvor (yoki modelda ikkalasi ham bo'lsa)
        if image and video:
            cleaned_data["image"] = None

        return cleaned_data


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ("body",)
        widgets = {
            "body": forms.TextInput(attrs={"placeholder": "Izoh yozing..."})
        }