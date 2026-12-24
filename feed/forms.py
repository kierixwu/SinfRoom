from django import forms
from .models import Comment, Post, Story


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