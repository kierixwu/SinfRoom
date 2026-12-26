from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.db.models import Q

<<<<<<< HEAD
from feed.forms import validate_media_file
from feed.models import Story
=======
>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
from .forms import RegisterForm
from .models import Follow, UserModel

LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_SECONDS = 300


def _login_rate_limit(request):
    ip = request.META.get("REMOTE_ADDR", "unknown")
    key = f"login_attempts:{ip}"
    attempts = cache.get(key, 0)
    if attempts >= LOGIN_MAX_ATTEMPTS:
        return False
    cache.set(key, attempts + 1, LOGIN_LOCKOUT_SECONDS)
    return True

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
        if not _login_rate_limit(request):
            error = "Juda ko'p urinish. 5 daqiqadan keyin qayta urining."
            return render(request, "login.html", {"error": error})
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            ip = request.META.get("REMOTE_ADDR", "unknown")
            cache.delete(f"login_attempts:{ip}")
            login(request, user)
            return redirect("accounts:profile", username=user.username)
        error = "Username yoki parol noto'g'ri."
        return render(request, "login.html", {"error": error, "username": username})
    return render(request, "login.html", {"error": error})


@login_required
def logout_view(request):
    if request.method == "POST":
        logout(request)
        return redirect("accounts:login")
    return redirect("accounts:profile", username=request.user.username)


def can_view_profile(target, viewer):
    """Yopiq (private) profilga kirish ruxsatini tekshiradi."""
    if target == viewer:
        return True
    if not target.is_private:
        return True
    follow = Follow.objects.filter(follower=viewer, following=target, is_accepted=True).first()
    return bool(follow)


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
                avatar = request.FILES["avatar"]
                try:
                    validate_media_file(avatar, is_video=False)
                except ValidationError as exc:
                    if is_ajax:
                        return JsonResponse({"ok": False, "error": exc.messages[0]}, status=400)
                    messages.error(request, exc.messages[0])
                    return redirect("accounts:profile", username=username)
                target.avatar = avatar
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
    can_view = can_view_profile(target, request.user)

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
                    comment_url = f"/posts/{p.id}/comment/"
                try:
                    edit_url = reverse("feed:edit_post_ajax", kwargs={"post_id": p.id})
                except NoReverseMatch:
                    edit_url = f"/posts/{p.id}/edit/"

                posts_data.append({
                    "id": p.id,
                    "body": body_text,
                    "image_url": image_url,
                    "video_url": video_url,
                    "comment_url": comment_url,
                    "edit_url": edit_url,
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

    if request.GET.get("from_search") == "1" and target != request.user:
        key = "search_recent_usernames"
        recent = [u for u in (request.session.get(key) or []) if u != target.username]
        recent.insert(0, target.username)
        request.session[key] = recent[:20]
        request.session.modified = True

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
        if not str(follow_id or "").isdigit():
            return redirect("accounts:follow_requests")
        follow_obj = get_object_or_404(Follow, id=int(follow_id), following=request.user)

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


<<<<<<< HEAD
=======
User = get_user_model()

try:
    from posts.models import Post
except ImportError:
    Post = None


RECENT_SEARCH_SESSION_KEY = "search_recent_usernames"


>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
@login_required
def search_view(request):
    """Search users and posts; returns JSON for AJAX or renders search.html."""
    raw_query = (request.GET.get("q") or "").strip()
    clean_query = raw_query.lstrip("@").strip()
    search_type = (request.GET.get("type") or "all").strip().lower()
    if search_type not in {"all", "users", "posts"}:
        search_type = "all"

<<<<<<< HEAD
    if clean_query:
        users_qs = UserModel.objects.filter(
            Q(username__icontains=clean_query)
            | Q(first_name__icontains=clean_query)
            | Q(last_name__icontains=clean_query)
            | Q(bio__icontains=clean_query)
        ).order_by("username")
=======
    # Sessiyada saqlangan "qidiruv orqali kirilgan profillar"
    recent_usernames = list(request.session.get(RECENT_SEARCH_SESSION_KEY) or [])
    recent_usernames = [u for u in recent_usernames if u and u != request.user.username]

    user_results = []
    post_results = []

    if clean_query:
        users_qs = (
            UserModel.objects.exclude(pk=request.user.pk)
            .filter(
                Q(username__icontains=clean_query)
                | Q(first_name__icontains=clean_query)
                | Q(last_name__icontains=clean_query)
                | Q(bio__icontains=clean_query)
            )
            .order_by("username")
        )
>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
        users_list = list(users_qs[:40])
        lower_q = clean_query.lower()
        users_list.sort(
            key=lambda u: (
                0 if u.username.lower() == lower_q else 1,
                0 if u.username.lower().startswith(lower_q) else 1,
                u.username.lower(),
            )
        )
        users_list = users_list[:24]
<<<<<<< HEAD
    else:
        users_list = list(
            UserModel.objects.exclude(pk=request.user.pk).order_by("-date_joined", "username")[:18]
        )

    user_ids = [u.id for u in users_list]
    follow_map = {
        f.following_id: f.is_accepted
        for f in Follow.objects.filter(follower=request.user, following_id__in=user_ids)
    }
    followers_counts = {
        row["following_id"]: row["total"]
        for row in Follow.objects.filter(following_id__in=user_ids, is_accepted=True)
        .values("following_id")
        .annotate(total=Count("id"))
    }

    user_results = []
    for u in users_list:
        if u.id == request.user.id:
            follow_state = "self"
        elif u.id in follow_map:
            follow_state = "following" if follow_map[u.id] else "pending"
        else:
            follow_state = "none"

        full_name = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
        user_results.append({
            "id": u.id,
            "username": u.username,
            "full_name": full_name,
            "bio": getattr(u, "bio", "") or "",
            "avatar_url": _media_url(u, "avatar"),
            "is_private": bool(getattr(u, "is_private", False)),
            "followers_count": followers_counts.get(u.id, 0),
            "follow_state": follow_state,
            "profile_url": reverse("accounts:profile", kwargs={"username": u.username}),
        })

    post_results = []
    if Post is not None:
        accepted_following_ids = list(
            Follow.objects.filter(follower=request.user, is_accepted=True).values_list("following_id", flat=True)
        )
        public_user_ids = list(UserModel.objects.filter(is_private=False).values_list("id", flat=True))
        allowed_author_ids = set(accepted_following_ids + public_user_ids + [request.user.id])

        posts_qs = (
            Post.objects.filter(author_id__in=allowed_author_ids)
            .select_related("author")
            .prefetch_related("likes", "comments")
            .order_by("-created_at", "-id")
        )
        if clean_query:
            posts_qs = posts_qs.filter(
                Q(body__icontains=clean_query) | Q(author__username__icontains=clean_query)
            )
            posts_slice = posts_qs[:24]
        else:
            posts_slice = posts_qs[:12]

        home_url = reverse("feed:home")
        for p in posts_slice:
            likes_qs = p.likes.all() if hasattr(p, "likes") else []
            likes_count = p.likes.count() if hasattr(p, "likes") else 0
            is_liked = any(u.id == request.user.id for u in likes_qs)
            comments_count = p.comments.count() if hasattr(p, "comments") else 0
            post_results.append({
                "id": p.id,
                "body": getattr(p, "body", "") or "",
                "image_url": _media_url(p, "image"),
                "video_url": _media_url(p, "video"),
                "created_at": p.created_at.strftime("%d.%m.%Y %H:%M") if getattr(p, "created_at", None) else "",
                "author_username": p.author.username,
                "author_avatar_url": _media_url(p.author, "avatar"),
                "author_profile_url": reverse("accounts:profile", kwargs={"username": p.author.username}),
                "likes_count": likes_count,
                "comments_count": comments_count,
                "is_liked": is_liked,
                "post_url": f"{home_url}#post-{p.id}",
=======

        user_ids = [u.id for u in users_list]
        follow_map = {
            f.following_id: f.is_accepted
            for f in Follow.objects.filter(follower=request.user, following_id__in=user_ids)
        }
        followers_counts = {
            row["following_id"]: row["total"]
            for row in Follow.objects.filter(following_id__in=user_ids, is_accepted=True)
            .values("following_id")
            .annotate(total=Count("id"))
        }

        for u in users_list:
            if u.id in follow_map:
                follow_state = "following" if follow_map[u.id] else "pending"
            else:
                follow_state = "none"

            full_name = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
            user_results.append({
                "id": u.id,
                "username": u.username,
                "full_name": full_name,
                "bio": getattr(u, "bio", "") or "",
                "avatar_url": _media_url(u, "avatar"),
                "is_private": bool(getattr(u, "is_private", False)),
                "followers_count": followers_counts.get(u.id, 0),
                "follow_state": follow_state,
                "profile_url": f"{reverse('accounts:profile', kwargs={'username': u.username})}?from_search=1",
            })

        if Post is not None:
            accepted_following_ids = list(
                Follow.objects.filter(follower=request.user, is_accepted=True).values_list("following_id", flat=True)
            )
            public_user_ids = list(UserModel.objects.filter(is_private=False).values_list("id", flat=True))
            allowed_author_ids = set(accepted_following_ids + public_user_ids + [request.user.id])

            posts_qs = (
                Post.objects.filter(author_id__in=allowed_author_ids)
                .select_related("author")
                .prefetch_related("likes", "comments")
                .filter(Q(body__icontains=clean_query) | Q(author__username__icontains=clean_query))
                .order_by("-created_at", "-id")
            )
            home_url = reverse("feed:home")
            for p in posts_qs[:24]:
                likes_qs = p.likes.all() if hasattr(p, "likes") else []
                likes_count = p.likes.count() if hasattr(p, "likes") else 0
                is_liked = any(u.id == request.user.id for u in likes_qs)
                comments_count = p.comments.count() if hasattr(p, "comments") else 0
                post_results.append({
                    "id": p.id,
                    "body": getattr(p, "body", "") or "",
                    "image_url": _media_url(p, "image"),
                    "video_url": _media_url(p, "video"),
                    "created_at": p.created_at.strftime("%d.%m.%Y %H:%M") if getattr(p, "created_at", None) else "",
                    "author_username": p.author.username,
                    "author_avatar_url": _media_url(p.author, "avatar"),
                    "author_profile_url": f"{reverse('accounts:profile', kwargs={'username': p.author.username})}?from_search=1",
                    "likes_count": likes_count,
                    "comments_count": comments_count,
                    "is_liked": is_liked,
                    "post_url": f"{home_url}#post-{p.id}",
                })

    # Faqat qidiruv orqali kirilgan profillar (so'rov bo'sh bo'lganda ko'rsatiladi)
    recent_users = []
    if recent_usernames:
        found_map = {
            u.username: u
            for u in UserModel.objects.exclude(pk=request.user.pk).filter(username__in=recent_usernames[:20])
        }
        ordered_users = [found_map[uname] for uname in recent_usernames if uname in found_map]
        r_ids = [u.id for u in ordered_users]
        r_follow = {
            f.following_id: f.is_accepted
            for f in Follow.objects.filter(follower=request.user, following_id__in=r_ids)
        }
        r_counts = {
            row["following_id"]: row["total"]
            for row in Follow.objects.filter(following_id__in=r_ids, is_accepted=True)
            .values("following_id")
            .annotate(total=Count("id"))
        }
        for u in ordered_users:
            full_name = f"{getattr(u, 'first_name', '')} {getattr(u, 'last_name', '')}".strip()
            recent_users.append({
                "id": u.id,
                "username": u.username,
                "full_name": full_name,
                "bio": getattr(u, "bio", "") or "",
                "avatar_url": _media_url(u, "avatar"),
                "is_private": bool(getattr(u, "is_private", False)),
                "followers_count": r_counts.get(u.id, 0),
                "follow_state": ("following" if r_follow.get(u.id) else "pending") if u.id in r_follow else "none",
                "profile_url": f"{reverse('accounts:profile', kwargs={'username': u.username})}?from_search=1",
>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
            })

    wants_json = (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in (request.headers.get("accept") or "")
        or request.GET.get("format") == "json"
    )
    if wants_json:
        return JsonResponse({
            "ok": True,
            "query": raw_query,
            "clean_query": clean_query,
<<<<<<< HEAD
            "type": search_type,
            "results": user_results,
            "users": user_results,
=======
            "is_searching": bool(clean_query),
            "type": search_type,
            "results": user_results,
            "users": user_results,
            "recent_users": recent_users,
>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
            "posts": post_results,
        })

    return render(
        request,
        "search.html",
        {
            "query": raw_query,
            "clean_query": clean_query,
            "search_type": search_type,
            "is_searching": bool(clean_query),
            "results": user_results,
            "users": user_results,
<<<<<<< HEAD
=======
            "recent_users": recent_users,
>>>>>>> 35dc0d13cba0eddef3eff8f36b4f3d6f7a869d1a
            "posts": post_results,
        },
    )