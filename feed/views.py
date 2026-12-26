from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Prefetch
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.timesince import timesince
from django.views.decorators.http import require_POST

from accounts.models import Follow, UserModel
from accounts.views import can_view_profile
from feed.cache import get_or_build, invalidate
from feed.forms import CommentForm, PostForm, StoryForm
from .models import Comment, Post, Story

POSTS_PER_PAGE = 20


def _feed_page(user, page):
    comments = Comment.objects.select_related("author").defer("author__password")
    posts_qs = (
        Post.objects.filter(author_id__in=_allowed_author_ids(user))
        .select_related("author")
        .defer("author__password")  # parol xeshi keshga tushmasin
        .prefetch_related(Prefetch("comments", queryset=comments), "likes")
        .order_by("-created_at", "-id")
    )
    page_obj = Paginator(posts_qs, POSTS_PER_PAGE).get_page(page)
    return {
        "posts": list(page_obj.object_list),
        "prev_page": page_obj.previous_page_number() if page_obj.has_previous() else None,
        "next_page": page_obj.next_page_number() if page_obj.has_next() else None,
    }


def _is_ajax(request):
    return request.headers.get("x-requested-with") == "XMLHttpRequest"


def _post_body_field(post):
    for field_name in ("body", "caption", "text", "content"):
        if hasattr(post, field_name):
            return field_name
    return None


def _comment_text_field(comment_model):
    for field_name in ("body", "text", "content"):
        if any(f.name == field_name for f in comment_model._meta.fields):
            return field_name
    return "body"


def _allowed_author_ids(user):
    if hasattr(Follow, "status"):
        accepted_ids = list(
            Follow.objects.filter(follower=user, status="accepted").values_list("following_id", flat=True)
        )
    else:
        accepted_ids = list(
            Follow.objects.filter(follower=user, is_accepted=True).values_list("following_id", flat=True)
        )
    public_ids = list(UserModel.objects.filter(is_private=False).values_list("id", flat=True))
    return set(accepted_ids + public_ids + [user.id])


@login_required
def feed_home_view(request):
    post_form = PostForm()
    story_form = StoryForm()
    comment_form = CommentForm()

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "create_post":
            post_form = PostForm(request.POST, request.FILES)
            if post_form.is_valid():
                post = post_form.save(commit=False)
                post.author = request.user
                post.save()
                invalidate()
                return redirect("feed:home")

        elif action == "create_story":
            story_form = StoryForm(request.POST, request.FILES)
            if story_form.is_valid():
                story = story_form.save(commit=False)
                story.author = request.user
                story.save()
                invalidate()
                return redirect("feed:home")

        elif action == "like":
            post = get_object_or_404(Post, id=request.POST.get("post_id"))
            if not can_view_profile(post.author, request.user):
                if _is_ajax(request):
                    return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)
                return redirect("feed:home")
            liked = False
            likes_count = 0
            if hasattr(post, "likes"):
                if post.likes.filter(pk=request.user.pk).exists():
                    post.likes.remove(request.user)
                    liked = False
                else:
                    post.likes.add(request.user)
                    liked = True
                likes_count = post.likes.count()
            invalidate()
            if _is_ajax(request):
                return JsonResponse({"ok": True, "liked": liked, "likes_count": likes_count})
            return redirect("feed:home")

        elif action == "comment":
            post = get_object_or_404(Post, id=request.POST.get("post_id"))
            if not can_view_profile(post.author, request.user):
                if _is_ajax(request):
                    return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)
                return redirect("feed:home")
            raw_text = (request.POST.get("text") or request.POST.get("body") or "").strip()
            post_data = request.POST.copy()
            text_field = _comment_text_field(Comment)
            if raw_text and text_field not in post_data:
                post_data[text_field] = raw_text

            comment_form = CommentForm(post_data)
            if comment_form.is_valid():
                comment = comment_form.save(commit=False)
                comment.post = post
                comment.author = request.user
                comment.save()
                invalidate()
                if _is_ajax(request):
                    return JsonResponse({
                        "ok": True,
                        "comment": {
                            "id": comment.id,
                            "author": f"@{request.user.username}",
                            "text": getattr(comment, text_field, raw_text),
                            "time": (
                                comment.created_at.strftime("%d.%m.%Y %H:%M")
                                if getattr(comment, "created_at", None)
                                else "Hozir"
                            ),
                        },
                        "comments_count": post.comments.count() if hasattr(post, "comments") else None,
                    })
            elif _is_ajax(request):
                return JsonResponse({"ok": False, "error": "Izoh noto'g'ri yoki bo'sh."}, status=400)

            return redirect("feed:home")

    allowed_ids = _allowed_author_ids(request.user)
    cutoff = timezone.now() - timedelta(hours=24)

    stories = (
        Story.objects.filter(author_id__in=allowed_ids, created_at__gte=cutoff)
        .select_related("author")
        .prefetch_related("viewers")
        .order_by("author_id", "created_at", "id")
    )

    if hasattr(Follow, "status"):
        following_ids = list(
            Follow.objects.filter(follower=request.user, status="accepted").values_list("following_id", flat=True)
        )
    else:
        following_ids = list(
            Follow.objects.filter(follower=request.user, is_accepted=True).values_list("following_id", flat=True)
        )

    suggested_users = (
        UserModel.objects.exclude(id=request.user.id)
        .exclude(id__in=following_ids)
        .order_by("-date_joined")[:5]
    )

    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1
    feed = get_or_build(request.user.id, page, lambda: _feed_page(request.user, page))

    return render(
        request,
        "home.html",
        {
            "stories": stories,
            **feed,
            "post_form": post_form,
            "story_form": story_form,
            "comment_form": comment_form,
            "suggested_users": suggested_users,
        },
    )


@login_required
@require_POST
def add_comment_ajax(request, post_id):
    post = get_object_or_404(Post.objects.select_related("author"), pk=post_id)
    if not can_view_profile(post.author, request.user):
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)
    text = (request.POST.get("text") or request.POST.get("body") or "").strip()
    if not text:
        return JsonResponse({"ok": False, "error": "Izoh bo'sh bo'lmasin."}, status=400)
    if len(text) > 1000:
        return JsonResponse({"ok": False, "error": "Izoh juda uzun."}, status=400)

    text_field = _comment_text_field(Comment)
    comment = Comment.objects.create(post=post, author=request.user, **{text_field: text})
    invalidate()

    return JsonResponse({
        "ok": True,
        "comment": {
            "id": comment.id,
            "author": f"@{request.user.username}",
            "text": text,
            "time": (
                comment.created_at.strftime("%d.%m.%Y %H:%M")
                if getattr(comment, "created_at", None)
                else "Hozir"
            ),
        },
        "comments_count": post.comments.count() if hasattr(post, "comments") else None,
    })


@login_required
@require_POST
def edit_post_ajax(request, post_id):
    post = get_object_or_404(Post, pk=post_id)
    owner = getattr(post, "author", None) or getattr(post, "user", None)
    if owner != request.user and not request.user.is_staff:
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)

    body = (request.POST.get("body") or "").strip()
    field_name = _post_body_field(post)
    if field_name:
        setattr(post, field_name, body)
        post.save(update_fields=[field_name])
    invalidate()

    return JsonResponse({"ok": True, "body": body})


@login_required
def story_detail_view(request, story_id):
    story = get_object_or_404(Story.objects.select_related("author"), id=story_id)
    if not can_view_profile(story.author, request.user):
        return JsonResponse({"ok": False, "error": "Ruxsat yo'q."}, status=403)
    is_owner = story.author_id == request.user.id

    cutoff = timezone.now() - timedelta(hours=24)
    author_stories_qs = (
        Story.objects.filter(author=story.author, created_at__gte=cutoff)
        .order_by("created_at", "id")
    )
    author_stories = list(author_stories_qs)
    if not author_stories:
        author_stories = [story]

    author_stories_payload = [
        {
            "id": s.id,
            "video_url": s.video.url if getattr(s, "video", None) else "",
            "image_url": (
                s.image.url
                if getattr(s, "image", None)
                else (s.media.url if getattr(s, "media", None) else "")
            ),
            "caption": getattr(s, "caption", None) or getattr(s, "text", None) or "",
            "time_label": f"{timesince(s.created_at)} oldin" if getattr(s, "created_at", None) else "",
        }
        for s in author_stories
    ]

    viewers = []
    viewers_count = 0

    if is_owner:
        viewers_qs = story.viewers.all()
        viewers = list(viewers_qs)
        viewers_count = viewers_qs.count()
    else:
        story.viewers.add(request.user)

    return render(
        request,
        "story_detail.html",
        {
            "story": story,
            "is_owner": is_owner,
            "viewers": viewers,
            "viewers_count": viewers_count,
            "author_stories_data": author_stories_payload,
        },
    )