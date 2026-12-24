from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.db.models import Q

from .forms import RegisterForm
from .models import Follow, UserModel

try:
    from feed.models import Post, Story
except Exception:
    Post = None
    Story = None


def register_view(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect("accounts:profile", username=user.username)
    return render(request, "register.html", {"form": form})


def login_view(request):
    error = None
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect("accounts:profile", username=user.username)
        error = "Username yoki parol noto'g'ri."
    return render(request, "login.html", {"error": error})


@login_required
def logout_view(request):
    if request.method == "POST":
        logout(request)
        return redirect("accounts:login")
    return redirect("accounts:profile", username=request.user.username)


def _media_url(obj, field_name):
    field = getattr(obj, field_name, None)
    if field and getattr(field, "name", None):
        try:
            return field.url
        except Exception:
            return ""
    return ""


@login_required
def profile_view(request, username):
    target = get_object_or_404(UserModel, username=username)
    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    if request.method == "POST":
        if "edit_profile" in request.POST and target == request.user:
            bio = (request.POST.get("bio") or "").strip()
            email = (request.POST.get("email") or "").strip()
            update_fields = []

            if hasattr(target, "bio"):
                target.bio = bio
                update_fields.append("bio")
            if email and hasattr(target, "email"):
                target.email = email
                update_fields.append("email")
            if "avatar" in request.FILES and hasattr(target, "avatar"):
                target.avatar = request.FILES["avatar"]
                update_fields.append("avatar")

            if update_fields:
                target.save(update_fields=update_fields)

            if is_ajax:
                avatar_url = _media_url(target, "avatar")
                return JsonResponse({
                    "ok": True,
                    "bio": getattr(target, "bio", ""),
                    "email": getattr(target, "email", ""),
                    "avatar_url": avatar_url,
                })
            return redirect("accounts:profile", username=username)

        if "privacy" in request.POST and target == request.user:
            target.is_private = not target.is_private
            target.save(update_fields=["is_private"])
        elif "follow" in request.POST and target != request.user:
            obj, created = Follow.objects.get_or_create(
                follower=request.user,
                following=target,
                defaults={"is_accepted": not target.is_private},
            )
            if not created:
                obj.delete()
        return redirect("accounts:profile", username=username)

    follow = Follow.objects.filter(follower=request.user, following=target).first()
    can_view = (
        target == request.user
        or not target.is_private
        or bool(follow and follow.is_accepted)
    )

    followers_count = Follow.objects.filter(following=target, is_accepted=True).count()
    following_count = Follow.objects.filter(follower=target, is_accepted=True).count()

    posts_data = []
    posts_count = 0
    if Post is not None:
        author_field = "author" if any(f.name == "author" for f in Post._meta.fields) else "user"
        qs = Post.objects.filter(**{author_field: target}).order_by("-created_at")
        posts_count = qs.count()
        if can_view:
            for p in qs[:50]:
                image_url = _media_url(p, "image")
                video_url = _media_url(p, "video")
                body_text = getattr(p, "body", "") or ""

                comments_list = []
                comments_mgr = getattr(p, "comments", None)
                if comments_mgr is not None:
                    for c in comments_mgr.all():
                        c_author = getattr(c, "author", None) or getattr(c, "user", None)
                        c_username = getattr(c_author, "username", "user")
                        c_text = getattr(c, "body", None)
                        if c_text is None:
                            c_text = getattr(c, "text", "")
                        c_time = (
                            c.created_at.strftime("%d.%m.%Y %H:%M")
                            if getattr(c, "created_at", None)
                            else ""
                        )
                        comments_list.append({
                            "author": f"@{c_username}",
                            "text": c_text or "",
                            "time": c_time,
                        })

                try:
                    comment_url = reverse("feed:add_comment_ajax", kwargs={"post_id": p.id})
                except NoReverseMatch:
                    comment_url = f"/feed/posts/{p.id}/comment/"

                posts_data.append({
                    "id": p.id,
                    "body": body_text,
                    "image_url": image_url,
                    "video_url": video_url,
                    "comment_url": comment_url,
                    "created_at": p.created_at,
                    "comments_count": len(comments_list),
                    "comments": comments_list,
                })

    story_archives = []
    if request.user.is_authenticated and request.user == target:
        now = timezone.now()
        story_author_field = (
            "author" if any(f.name == "author" for f in Story._meta.fields) else "user"
        )
        stories_qs = Story.objects.filter(**{story_author_field: target}).order_by("-created_at")

        for st in stories_qs:
            expires_at = getattr(st, "expires_at", None)
            if expires_at is not None:
                is_expired = expires_at <= now
            else:
                is_expired = (st.created_at + timedelta(hours=24)) <= now

            story_archives.append({
                "id": st.id,
                "author": f"@{target.username}",
                "date": st.created_at.strftime("%d.%m.%Y %H:%M"),
                "is_expired": is_expired,
                "status_label": "Muddati o'tgan" if is_expired else "Faol",
                "body": getattr(st, "caption", "") or getattr(st, "text", "") or "",
                "image_url": _media_url(st, "image"),
                "video_url": _media_url(st, "video"),
            })

    return render(
        request,
        "profile.html",
        {
            "target": target,
            "follow": follow,
            "can_view": can_view,
            "posts": posts_data,
            "posts_count": posts_count,
            "followers_count": followers_count,
            "following_count": following_count,
            "story_archives": story_archives,
        },
    )


@login_required
def follow_requests_view(request):
    if request.method == "POST":
        follow_id = request.POST.get("follow_id")
        action = request.POST.get("action")
        follow_obj = get_object_or_404(Follow, id=follow_id, following=request.user)

        if action == "accept":
            follow_obj.is_accepted = True
            follow_obj.save(update_fields=["is_accepted"])
            messages.success(request, f"@{follow_obj.follower.username} obunasi qabul qilindi.")
        elif action == "reject":
            username = follow_obj.follower.username
            follow_obj.delete()
            messages.info(request, f"@{username} so‘rovi rad etildi.")

        return redirect("accounts:follow_requests")

    requests_qs = (
        Follow.objects.filter(following=request.user, is_accepted=False)
        .select_related("follower")
        .order_by("-id")
    )
    return render(request, "follow_requests.html", {"requests": requests_qs})


User = get_user_model()

try:
    from posts.models import Post
except ImportError:
    Post = None


@login_required
def search_view(request):
    query = (request.GET.get("q") or "").strip()
    active_tab = request.GET.get("tab", "profiles")  # profiles | posts
    if active_tab not in ("profiles", "posts"):
        active_tab = "profiles"

    profiles_data = []
    posts_data = []

    if query:
        users_qs = UserModel.objects.filter(username__icontains=query).order_by("username")[:50]
        for u in users_qs:
            avatar_url = _media_url(u, "avatar")
            if not avatar_url:
                profile = getattr(u, "profile", None)
                avatar_url = _media_url(profile, "avatar") if profile else ""

            full_name = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
            profiles_data.append({
                "id": u.id,
                "username": u.username,
                "full_name": full_name,
                "is_private": bool(getattr(u, "is_private", False)),
                "avatar_url": avatar_url,
            })

        if Post is not None:
            field_names = {f.name for f in Post._meta.fields}
            text_field = "body" if "body" in field_names else ("caption" if "caption" in field_names else None)

            if text_field:
                posts_qs = (
                    Post.objects.filter(**{f"{text_field}__icontains": query})
                    .order_by("-created_at")[:50]
                )
                for p in posts_qs:
                    author = getattr(p, "author", None) or getattr(p, "user", None)
                    author_username = getattr(author, "username", "user")

                    posts_data.append({
                        "id": p.id,
                        "author_username": author_username,
                        "body": getattr(p, text_field, "") or "",
                        "image_url": _media_url(p, "image"),
                        "video_url": _media_url(p, "video"),
                        "created_at": getattr(p, "created_at", None),
                    })

    return render(
        request,
        "search.html",
        {
            "query": query,
            "active_tab": active_tab,
            "profiles": profiles_data,
            "posts": posts_data,
            "profiles_count": len(profiles_data),
            "posts_count": len(posts_data),
        },
    )